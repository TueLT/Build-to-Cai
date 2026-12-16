-- =====================================================================================================================
-- Green SM Fleet mock DB — bảng dữ liệu động trên PostgreSQL (Spec 035). Bản port của `fleet_schema.sql` v3 (SQLite,
-- của team AI) do platform viết: cùng tên bảng/cột (SQLite `schema__bang` → PostgreSQL `schema.bang`), kiểu PostgreSQL,
-- ràng buộc của v3, chú thích cột (data dictionary cho `describe_<miền>`).
--
-- Thứ tự chạy (tools/fleet_db/load_postgres.py): 001 (bảng) → 010 (đồng hồ) → 011 (view nhả dữ liệu, role, quyền).
--
-- Nguyên tắc (giữ từ Spec 028):
--   - Bảng chứa CẢ dữ liệu tương lai. Tool của agent chỉ đọc view `api_*` (011) của miền mình; view nhả dữ liệu theo
--     đồng hồ mô phỏng sim.sim_now() (010). View KHÔNG bật security_invoker; role tool không có quyền trên bảng.
--   - Thời gian lưu timestamptz (chuỗi UTC của bộ sinh; riêng maintenance_due.due_at/latest_start bộ sinh ghi giờ địa
--     phương, bộ nạp gắn +07:00); ngày/giờ/ca hiểu theo giờ Việt Nam (Asia/Ho_Chi_Minh).
--   - Bộ đủ: lịch sử D−395…D và 92 ngày tương lai D+1…D+92 (D = 29/09/2026) đều nằm trong bảng, kể cả số thực tế của ngày
--     tương lai; view 011 nhả theo đồng hồ.
--   - 13 danh mục ổn định của v3 (geo, calendar, vehicle_master, thong_so_model, lich_bao_duong, nang_luc_xuong,
--     ho_so_phap_ly, tram_sac, cong_sac, he_so_nhu_cau, quy_tac_canh_bao, tham_so_mo_phong, tieu_chi_danh_gia) KHÔNG nằm
--     ở đây: bộ sinh ghi ra CSV, dữ liệu dùng là Google Sheet trên Drive của org (đọc qua connector Google). View v3 không
--     join danh mục nào nên DB không cần bản sao nội bộ.
--   - Chỉ có taxi điện. Dữ liệu tổng hợp, không có dữ liệu công ty/người thật.
-- =====================================================================================================================

BEGIN;

SET LOCAL client_min_messages = warning;

-- Múi giờ mặc định của database: giờ Việt Nam (có hiệu lực từ kết nối tiếp theo).
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET timezone = %L', current_database(), 'Asia/Ho_Chi_Minh');
END $$;

CREATE SCHEMA raw;        -- dữ liệu nguồn động (log, snapshot, phiên, lệnh…), có dữ liệu tương lai
CREATE SCHEMA derived;    -- dữ liệu phái sinh tính sẵn (KPI, summary, bảo dưỡng đến hạn)
CREATE SCHEMA planning;   -- dữ liệu kế hoạch (năng lực sạc các ngày tới)
CREATE SCHEMA sim;        -- đồng hồ mô phỏng và thông tin bộ dữ liệu (010, 011)

COMMENT ON SCHEMA raw IS 'Dữ liệu nguồn động của bộ sinh v3 (Spec 035), chứa cả dữ liệu tương lai. Không cấp quyền cho tool.';
COMMENT ON SCHEMA derived IS 'Dữ liệu phái sinh tính sẵn của bộ sinh v3 (Spec 035).';
COMMENT ON SCHEMA planning IS 'Dữ liệu kế hoạch của bộ sinh v3 (Spec 035).';
COMMENT ON SCHEMA sim IS 'Đồng hồ mô phỏng và thông tin bộ dữ liệu đã nạp (Spec 028/033).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 1. tinh_trang_xe (A02)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.vehicle_status_log (
    event_id        bigint      PRIMARY KEY,
    vehicle_id      text        NOT NULL,
    ts              timestamptz NOT NULL,
    trang_thai      text        NOT NULL,
    trang_thai_con  text,
    diem_id         text,
    available_at    timestamptz NOT NULL,
    CHECK (available_at >= ts)
);
COMMENT ON TABLE  raw.vehicle_status_log IS 'Log sự kiện. 1 dòng = 1 lần đổi trạng thái của 1 xe. Nguồn trạng thái xe.';
COMMENT ON COLUMN raw.vehicle_status_log.event_id IS 'Mã sự kiện (tăng theo thời gian trong một ngày).';
COMMENT ON COLUMN raw.vehicle_status_log.vehicle_id IS 'Mã xe, TX0001–TX0400 (danh mục xe: Sheet raw__vehicle_master trên Drive).';
COMMENT ON COLUMN raw.vehicle_status_log.ts IS 'Thời điểm đổi trạng thái.';
COMMENT ON COLUMN raw.vehicle_status_log.trang_thai IS 'Trạng thái: SAN_SANG, DANG_CHAY, CHO_SAC, DANG_SAC, SUA_CHUA, KHOA_PHAP_LY… (bộ sinh v3).';
COMMENT ON COLUMN raw.vehicle_status_log.trang_thai_con IS 'Trạng thái con: dang_sua, cho_phu_tung, cho_ban_giao (SUA_CHUA); het_dang_kiem (KHOA_PHAP_LY); xep_hang (CHO_SAC).';
COMMENT ON COLUMN raw.vehicle_status_log.diem_id IS 'Điểm vận hành của xe lúc đổi trạng thái (D01–D12).';
COMMENT ON COLUMN raw.vehicle_status_log.available_at IS 'Lúc hệ thống được biết. = ts, trừ lỗi dữ liệu trễ cài sẵn.';

CREATE TABLE raw.vehicle_live_snapshot (
    vehicle_id        text          NOT NULL,
    ts                timestamptz   NOT NULL,
    diem_id_gan_nhat  text,
    soc_pct           numeric(5,1)  CHECK (soc_pct BETWEEN 0 AND 100),
    odo_km            integer       CHECK (odo_km >= 0),
    available_at      timestamptz   NOT NULL,
    PRIMARY KEY (vehicle_id, ts),
    CHECK (available_at >= ts)
);
COMMENT ON TABLE  raw.vehicle_live_snapshot IS 'Telematics. 1 dòng = 1 xe × 1 mốc (mỗi giờ tròn). Không có trạng thái.';
COMMENT ON COLUMN raw.vehicle_live_snapshot.ts IS 'Mốc đo.';
COMMENT ON COLUMN raw.vehicle_live_snapshot.diem_id_gan_nhat IS 'Điểm vận hành gần nhất (vị trí ở mức điểm).';
COMMENT ON COLUMN raw.vehicle_live_snapshot.soc_pct IS 'Mức pin %, trống = thiếu dữ liệu.';
COMMENT ON COLUMN raw.vehicle_live_snapshot.odo_km IS 'Odometer (km).';
COMMENT ON COLUMN raw.vehicle_live_snapshot.available_at IS 'Lúc bản ghi về hệ thống. > ts = dữ liệu trễ (lỗi cài sẵn).';

CREATE TABLE raw.bien_ban_giao_nhan (
    handover_id    text        PRIMARY KEY,
    vehicle_id     text        NOT NULL,
    diem_id        text        NOT NULL,
    ca             text        NOT NULL,
    loai           text        NOT NULL,
    ts_du_kien     timestamptz NOT NULL,
    ts_thuc_te     timestamptz,
    checklist_dat  boolean,
    loi_phat_hien  text
);
COMMENT ON TABLE  raw.bien_ban_giao_nhan IS 'Biên bản giao nhận xe. 1 dòng = 1 lần giao/nhận xe tại điểm.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.handover_id IS 'Mã biên bản.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.diem_id IS 'Điểm giao nhận.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.ca IS 'Ca giao nhận: sang | chieu | dem.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.loai IS 'giao | nhan.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.ts_du_kien IS 'Giờ giao nhận theo kế hoạch.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.ts_thuc_te IS 'Giờ giao nhận thực tế; trống = chưa giao nhận.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.checklist_dat IS 'Checklist giao nhận đạt hay không.';
COMMENT ON COLUMN raw.bien_ban_giao_nhan.loi_phat_hien IS 'Lỗi/ghi chú phát hiện khi giao nhận.';

CREATE TABLE raw.ton_kho_phu_tung (
    ma_phu_tung     text        NOT NULL,
    available_at    timestamptz NOT NULL,
    ten             text        NOT NULL,
    model_ap_dung   text        NOT NULL,
    ton_kho         integer     NOT NULL CHECK (ton_kho >= 0),
    muc_toi_thieu   integer     NOT NULL CHECK (muc_toi_thieu >= 0),
    lead_time_ngay  integer     NOT NULL CHECK (lead_time_ngay >= 0),
    PRIMARY KEY (ma_phu_tung, available_at)
);
COMMENT ON TABLE  raw.ton_kho_phu_tung IS 'Chỉ thêm, không sửa. 1 dòng = 1 phiên bản tồn kho của 1 mã phụ tùng.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.available_at IS 'Lúc phiên bản này có hiệu lực. View lấy phiên bản mới nhất ≤ sim_now.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.ten IS 'Tên phụ tùng.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.model_ap_dung IS 'Model áp dụng, ALL = mọi model.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.ton_kho IS 'Số lượng tồn kho.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.muc_toi_thieu IS 'Mức tồn tối thiểu.';
COMMENT ON COLUMN raw.ton_kho_phu_tung.lead_time_ngay IS 'Số ngày chờ hàng về.';

CREATE TABLE raw.lenh_sua_chua (
    wo_id            text        NOT NULL,
    available_at     timestamptz NOT NULL,
    vehicle_id       text        NOT NULL,
    loai             text        NOT NULL,
    xuong_id         text        NOT NULL,
    ts_vao           timestamptz NOT NULL,
    trang_thai_con   text        NOT NULL,
    ma_phu_tung      text,
    ts_du_kien_xong  timestamptz,
    ts_hoan_thanh    timestamptz,
    mo_ta            text,
    PRIMARY KEY (wo_id, available_at),
    CHECK (available_at >= ts_vao),
    CHECK ((trang_thai_con = 'hoan_thanh') = (ts_hoan_thanh IS NOT NULL))
);
COMMENT ON TABLE  raw.lenh_sua_chua IS 'Chỉ thêm, không sửa. 1 dòng = 1 phiên bản của lệnh sửa chữa; mỗi lần đổi trạng thái thêm 1 dòng.';
COMMENT ON COLUMN raw.lenh_sua_chua.wo_id IS 'Mã lệnh sửa chữa.';
COMMENT ON COLUMN raw.lenh_sua_chua.loai IS 'kiem_tra_2_tuan | sua_chua (bộ sinh v3).';
COMMENT ON COLUMN raw.lenh_sua_chua.xuong_id IS 'Xưởng X01–X04 (danh mục: Sheet raw__nang_luc_xuong trên Drive).';
COMMENT ON COLUMN raw.lenh_sua_chua.ts_vao IS 'Lúc xe vào xưởng.';
COMMENT ON COLUMN raw.lenh_sua_chua.trang_thai_con IS 'Trạng thái lệnh ở phiên bản này: dang_sua | cho_phu_tung | cho_ban_giao | hoan_thanh.';
COMMENT ON COLUMN raw.lenh_sua_chua.ma_phu_tung IS 'Mã phụ tùng đang chờ (khi cho_phu_tung); tham chiếu ton_kho_phu_tung.';
COMMENT ON COLUMN raw.lenh_sua_chua.ts_du_kien_xong IS 'Dự kiến xong.';
COMMENT ON COLUMN raw.lenh_sua_chua.ts_hoan_thanh IS 'Chỉ có ở phiên bản hoan_thanh.';
COMMENT ON COLUMN raw.lenh_sua_chua.mo_ta IS 'Mô tả để hiển thị; không dùng để tính.';

CREATE TABLE derived.maintenance_due (
    vehicle_id      text          NOT NULL,
    as_of           timestamptz   NOT NULL,
    hang_muc        text          NOT NULL,
    due_at          timestamptz   NOT NULL,
    latest_start    timestamptz   NOT NULL,
    duration_hours  numeric(5,1)  NOT NULL CHECK (duration_hours > 0),
    xuong_id        text          NOT NULL,
    can_defer       boolean       NOT NULL,
    PRIMARY KEY (vehicle_id, hang_muc)
);
COMMENT ON TABLE  derived.maintenance_due IS 'Tính sẵn. 1 dòng = 1 xe × 1 hạng mục bảo dưỡng/đăng kiểm sắp đến hạn, tại mốc as_of.';
COMMENT ON COLUMN derived.maintenance_due.as_of IS 'Mốc tính (lúc bảng được công bố).';
COMMENT ON COLUMN derived.maintenance_due.hang_muc IS 'Hạng mục: bao_duong_dinh_ky | dang_kiem… (Sheet raw__lich_bao_duong trên Drive).';
COMMENT ON COLUMN derived.maintenance_due.due_at IS 'Hạn phải xong (bộ sinh ghi theo giờ Việt Nam).';
COMMENT ON COLUMN derived.maintenance_due.latest_start IS 'Muộn nhất phải vào xưởng để kịp hạn (bộ sinh ghi theo giờ Việt Nam).';
COMMENT ON COLUMN derived.maintenance_due.duration_hours IS 'Số giờ xe nằm xưởng cho hạng mục.';
COMMENT ON COLUMN derived.maintenance_due.xuong_id IS 'Xưởng dự kiến.';
COMMENT ON COLUMN derived.maintenance_due.can_defer IS 'Dời lịch được hay không (đăng kiểm: không).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 2. ha_tang_sac (A03)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.cong_sac_status_log (
    port_id       text        NOT NULL,
    ts            timestamptz NOT NULL,
    trang_thai    text        NOT NULL,
    available_at  timestamptz NOT NULL,
    PRIMARY KEY (port_id, ts),
    CHECK (available_at >= ts)
);
COMMENT ON TABLE  raw.cong_sac_status_log IS 'Log sự kiện. 1 dòng = 1 lần cổng sạc đổi tình trạng. Cổng chưa có dòng nào = đang hoạt động.';
COMMENT ON COLUMN raw.cong_sac_status_log.port_id IS 'Mã cổng P01–P60 (danh mục: Sheet raw__cong_sac trên Drive).';
COMMENT ON COLUMN raw.cong_sac_status_log.ts IS 'Lúc đổi tình trạng.';
COMMENT ON COLUMN raw.cong_sac_status_log.trang_thai IS 'hoat_dong | loi.';

CREATE TABLE raw.phien_sac (
    session_id   text          PRIMARY KEY,
    vehicle_id   text          NOT NULL,
    station_id   text          NOT NULL,
    port_id      text          NOT NULL,
    ts_den       timestamptz   NOT NULL,
    ts_bat_dau   timestamptz   NOT NULL,
    ts_ket_thuc  timestamptz   NOT NULL,
    ts_roi_tram  timestamptz   NOT NULL,
    kwh          numeric(6,1)  NOT NULL,
    CHECK (ts_den <= ts_bat_dau AND ts_bat_dau < ts_ket_thuc AND ts_ket_thuc <= ts_roi_tram)
);
COMMENT ON TABLE  raw.phien_sac IS '1 dòng = 1 phiên sạc.';
COMMENT ON COLUMN raw.phien_sac.station_id IS 'Trạm ST01–ST08 (danh mục: Sheet raw__tram_sac trên Drive).';
COMMENT ON COLUMN raw.phien_sac.ts_den IS 'Xe đến trạm. Chờ = ts_bat_dau − ts_den.';
COMMENT ON COLUMN raw.phien_sac.ts_bat_dau IS 'Bắt đầu sạc.';
COMMENT ON COLUMN raw.phien_sac.ts_ket_thuc IS 'Kết thúc sạc.';
COMMENT ON COLUMN raw.phien_sac.ts_roi_tram IS 'Xe rời trạm. Đỗ quá giờ = ts_roi_tram − ts_ket_thuc.';
COMMENT ON COLUMN raw.phien_sac.kwh IS 'Điện năng đã sạc (kWh).';

CREATE TABLE planning.charging_capacity (
    station_id        text     NOT NULL,
    ngay              date     NOT NULL,
    gio               smallint NOT NULL CHECK (gio BETWEEN 0 AND 23),
    so_cong_san_sang  integer  NOT NULL CHECK (so_cong_san_sang >= 0),
    luot_den_nen      integer  NOT NULL CHECK (luot_den_nen >= 0),
    phut_phuc_vu      integer  NOT NULL CHECK (phut_phuc_vu > 0),
    PRIMARY KEY (station_id, ngay, gio)
);
COMMENT ON TABLE  planning.charging_capacity IS 'Kế hoạch năng lực sạc 92 ngày sau ngày cuối lịch sử. 1 dòng = 1 trạm × 1 giờ.';
COMMENT ON COLUMN planning.charging_capacity.ngay IS 'Ngày (giờ VN).';
COMMENT ON COLUMN planning.charging_capacity.gio IS 'Giờ trong ngày 0–23 (giờ VN).';
COMMENT ON COLUMN planning.charging_capacity.so_cong_san_sang IS 'Số cổng dự kiến sẵn sàng.';
COMMENT ON COLUMN planning.charging_capacity.luot_den_nen IS 'Lượt xe đến nền (không tính tải thêm của phương án).';
COMMENT ON COLUMN planning.charging_capacity.phut_phuc_vu IS 'Số phút phục vụ một lượt.';

-- ---------------------------------------------------------------------------------------------------------------------
-- 3. nhu_cau_khu_vuc (A04)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.nhu_cau_theo_gio (
    diem_id              text     NOT NULL,
    ngay                 date     NOT NULL,
    gio                  smallint NOT NULL CHECK (gio BETWEEN 0 AND 23),
    loai_xe              text     NOT NULL,
    so_chuyen_du_bao     integer  NOT NULL CHECK (so_chuyen_du_bao >= 0),
    so_chuyen_thuc_te    integer  CHECK (so_chuyen_thuc_te >= 0),
    so_yeu_cau_that_bai  integer  CHECK (so_yeu_cau_that_bai >= 0),
    PRIMARY KEY (diem_id, ngay, gio, loai_xe)
);
COMMENT ON TABLE  raw.nhu_cau_theo_gio IS '1 dòng = 1 điểm × 1 giờ × 1 loại xe. Có cả 92 ngày tương lai: dự báo biết trước, số thực tế nhả khi giờ kết thúc.';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.diem_id IS 'Điểm vận hành D01–D12 (Sheet raw__geo trên Drive).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.ngay IS 'Ngày (giờ VN).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.gio IS 'Giờ trong ngày 0–23 (giờ VN).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.loai_xe IS 'Loại xe (taxi).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_chuyen_du_bao IS 'Số chuyến dự báo.';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_chuyen_thuc_te IS 'Số chuyến phục vụ được; trống = chưa biết (giờ chưa kết thúc).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_yeu_cau_that_bai IS 'Số yêu cầu gọi xe thất bại; trống = chưa biết.';

CREATE TABLE raw.tai_xe_san_sang (
    diem_id            text    NOT NULL,
    ngay               date    NOT NULL,
    ca                 text    NOT NULL,
    loai_xe            text    NOT NULL,
    so_tai_xe_dang_ky  integer NOT NULL CHECK (so_tai_xe_dang_ky >= 0),
    so_tai_xe_thuc_te  integer CHECK (so_tai_xe_thuc_te >= 0),
    PRIMARY KEY (diem_id, ngay, ca, loai_xe)
);
COMMENT ON TABLE  raw.tai_xe_san_sang IS '1 dòng = 1 điểm × 1 ca × 1 loại xe. Chỉ số tổng, không có thông tin cá nhân.';
COMMENT ON COLUMN raw.tai_xe_san_sang.ca IS 'sang 06–14 | chieu 14–22 | dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca).';
COMMENT ON COLUMN raw.tai_xe_san_sang.so_tai_xe_dang_ky IS 'Số tài xế đăng ký; biết trước, có cả ngày tương lai.';
COMMENT ON COLUMN raw.tai_xe_san_sang.so_tai_xe_thuc_te IS 'Số tài xế thực tế; trống = chưa biết (ca chưa kết thúc).';

CREATE TABLE raw.ke_hoach_phan_bo (
    diem_id          text    NOT NULL,
    ca               text    NOT NULL,
    loai_xe          text    NOT NULL,
    so_xe_muc_tieu   integer NOT NULL CHECK (so_xe_muc_tieu >= 0),
    so_xe_toi_thieu  integer NOT NULL CHECK (so_xe_toi_thieu >= 0),
    PRIMARY KEY (diem_id, ca, loai_xe),
    CHECK (so_xe_muc_tieu >= so_xe_toi_thieu)
);
COMMENT ON TABLE  raw.ke_hoach_phan_bo IS 'Kế hoạch phân bổ xe. 1 dòng = 1 điểm × 1 ca × 1 loại xe.';
COMMENT ON COLUMN raw.ke_hoach_phan_bo.so_xe_muc_tieu IS 'Số xe mục tiêu của ca.';
COMMENT ON COLUMN raw.ke_hoach_phan_bo.so_xe_toi_thieu IS 'Số xe tối thiểu (ràng buộc cứng).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 4. derived — KPI và summary
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE derived.kpi_snapshot (
    ts        timestamptz  NOT NULL,
    pham_vi   text         NOT NULL,
    scope_id  text         NOT NULL,
    ca        text         NOT NULL,
    kpi       text         NOT NULL,
    gia_tri   numeric(10,2) NOT NULL,
    PRIMARY KEY (ts, pham_vi, scope_id, kpi)
);
COMMENT ON TABLE  derived.kpi_snapshot IS 'Bảng KPI chung (cảnh báo đầu ca, đối chiếu cung/cầu). Snapshot đầu mỗi ca lúc 06:00, 14:00, 22:00 (giờ VN), mỗi ngày; cấp điểm và cấp khu vực. Tỷ lệ theo % (0–100).';
COMMENT ON COLUMN derived.kpi_snapshot.ts IS 'Mốc snapshot.';
COMMENT ON COLUMN derived.kpi_snapshot.pham_vi IS 'diem | khu_vuc. Luôn lọc theo pham_vi.';
COMMENT ON COLUMN derived.kpi_snapshot.scope_id IS 'diem_id khi pham_vi = diem; khu_vuc_id khi pham_vi = khu_vuc.';
COMMENT ON COLUMN derived.kpi_snapshot.ca IS 'Ca bắt đầu tại snapshot: sang (06:00) | chieu (14:00) | dem (22:00). ty_le_dap_ung_nhu_cau là của ca vừa kết thúc.';
COMMENT ON COLUMN derived.kpi_snapshot.kpi IS 'ty_le_san_sang, so_xe_san_sang, so_xe_sua_chua, so_xe_cho_phu_tung, so_xe_bao_duong, so_xe_cho_sac, so_xe_khoa_phap_ly, ty_le_dap_ung_nhu_cau.';
COMMENT ON COLUMN derived.kpi_snapshot.gia_tri IS 'Giá trị KPI.';

CREATE TABLE derived.summary_tram_theo_gio (
    station_id         text         NOT NULL,
    ngay               date         NOT NULL,
    gio                smallint     NOT NULL,
    so_cong_hoat_dong  integer      NOT NULL,
    ty_le_lap_day      numeric(5,1) NOT NULL,
    so_xe_cho          integer      NOT NULL,
    phut_cho_tb        numeric(6,1),
    PRIMARY KEY (station_id, ngay, gio)
);
COMMENT ON TABLE  derived.summary_tram_theo_gio IS 'Tổng hợp trạm sạc theo giờ. 1 dòng = 1 trạm × 1 giờ.';
COMMENT ON COLUMN derived.summary_tram_theo_gio.ngay IS 'Ngày (giờ VN).';
COMMENT ON COLUMN derived.summary_tram_theo_gio.gio IS 'Giờ trong ngày 0–23 (giờ VN).';
COMMENT ON COLUMN derived.summary_tram_theo_gio.so_cong_hoat_dong IS 'Số cổng hoạt động trong giờ.';
COMMENT ON COLUMN derived.summary_tram_theo_gio.ty_le_lap_day IS 'Tỷ lệ lấp đầy cổng (%).';
COMMENT ON COLUMN derived.summary_tram_theo_gio.so_xe_cho IS 'Số xe phải chờ.';
COMMENT ON COLUMN derived.summary_tram_theo_gio.phut_cho_tb IS 'Phút chờ trung bình; trống = không có phiên.';

CREATE TABLE derived.summary_cung_cau_ngay (
    diem_id              text         NOT NULL,
    ngay                 date         NOT NULL,
    ca                   text         NOT NULL,
    so_xe_can            integer      NOT NULL,
    so_tai_xe            integer,
    so_chuyen            integer,
    so_yeu_cau_that_bai  integer,
    ty_le_dap_ung        numeric(5,1),
    PRIMARY KEY (diem_id, ngay, ca)
);
COMMENT ON TABLE  derived.summary_cung_cau_ngay IS 'Tổng hợp cung–cầu theo điểm × ca. Có cả 92 ngày tương lai: so_xe_can biết trước, số thực tế nhả khi ca kết thúc.';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.ca IS 'sang | chieu | dem (ca đêm thuộc ngày bắt đầu ca).';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.so_xe_can IS 'Số xe cần của ca (từ dự báo).';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.so_tai_xe IS 'Số tài xế thực tế; trống = chưa biết.';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.so_chuyen IS 'Số chuyến phục vụ; trống = chưa biết.';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.so_yeu_cau_that_bai IS 'Số yêu cầu thất bại; trống = chưa biết.';
COMMENT ON COLUMN derived.summary_cung_cau_ngay.ty_le_dap_ung IS 'so_chuyen / (so_chuyen + so_yeu_cau_that_bai) × 100; trống = chưa biết.';

-- ---------------------------------------------------------------------------------------------------------------------
-- 5. Index (của v3 + index cho điều kiện nhả dữ liệu)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE INDEX ON raw.vehicle_status_log (vehicle_id, ts, event_id);
CREATE INDEX ON raw.vehicle_status_log (ts);
CREATE INDEX ON raw.vehicle_live_snapshot (available_at);
CREATE INDEX ON raw.vehicle_live_snapshot (ts);
CREATE INDEX ON raw.lenh_sua_chua (vehicle_id, available_at);
CREATE INDEX ON raw.lenh_sua_chua (wo_id, available_at DESC);
CREATE INDEX ON raw.ton_kho_phu_tung (ma_phu_tung, available_at DESC);
CREATE INDEX ON raw.phien_sac (ts_den);
CREATE INDEX ON raw.nhu_cau_theo_gio (ngay, gio);
CREATE INDEX ON derived.summary_tram_theo_gio (ngay, gio);
CREATE INDEX ON derived.kpi_snapshot (pham_vi, scope_id, ts);

COMMIT;
