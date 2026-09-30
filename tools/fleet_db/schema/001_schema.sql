-- =====================================================================================================================
-- Green SM Fleet — mock data trên PostgreSQL (Spec 025)
--
-- Tạo: schema, 19 bảng nguồn (raw), 3 bảng phái sinh (derived), 2 bảng hệ thống (sim), view nhả dữ liệu theo thời gian
-- (api_*), role và quyền, index, chú thích cột (dùng làm data dictionary).
--
-- Cách chạy (database trống, bằng user sở hữu schema):
--   psql -v ON_ERROR_STOP=1 -d fleet_mock -f tools/mcp_fleet/db/001_schema.sql
--
-- Nguyên tắc:
--   - raw chứa CẢ dữ liệu tương lai. Chỉ simulator ghi, chỉ view đọc.
--   - Tool của agent chỉ đọc view trong schema api_* của mình. View KHÔNG bật security_invoker, nên đọc được raw bằng
--     quyền của người sở hữu view, còn role tool thì không có quyền trên raw.
--   - Đồng hồ: sim.sim_now() = sim_clock.frozen_at nếu có (test), ngược lại now() (chạy thật, 1:1).
--   - Thời gian lưu bằng timestamptz; ngày/giờ/ca được hiểu theo giờ Việt Nam (Asia/Ho_Chi_Minh).
--   - Chỉ có taxi điện. Thời tiết KHÔNG có trong dữ liệu (FD24).
-- =====================================================================================================================

BEGIN;

SET LOCAL client_min_messages = warning;

-- Múi giờ mặc định của database: giờ Việt Nam (có hiệu lực từ kết nối tiếp theo).
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET timezone = %L', current_database(), 'Asia/Ho_Chi_Minh');
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- 0. Schema
-- ---------------------------------------------------------------------------------------------------------------------
CREATE SCHEMA raw;                  -- 19 bảng nguồn, có dữ liệu tương lai
CREATE SCHEMA derived;              -- 3 bảng phái sinh do job ghi
CREATE SCHEMA sim;                  -- đồng hồ, checkpoint simulator, hàm tiện ích
CREATE SCHEMA api_shared;           -- view dùng chung
CREATE SCHEMA api_tinh_trang_xe;    -- view của A02
CREATE SCHEMA api_ha_tang_sac;      -- view của A03
CREATE SCHEMA api_nhu_cau_khu_vuc;  -- view của A04

COMMENT ON SCHEMA raw IS 'Bảng nguồn mock (Spec 025 mục 4), chứa cả dữ liệu tương lai. Không cấp quyền cho tool.';
COMMENT ON SCHEMA derived IS 'Bảng phái sinh do job KPI/summary ghi (Spec 025 mục 5).';
COMMENT ON SCHEMA sim IS 'Đồng hồ mô phỏng, checkpoint simulator và hàm thời gian (Spec 025 mục 6).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 1. Hệ thống: đồng hồ và hàm thời gian
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE sim.sim_clock (
    id                  boolean     PRIMARY KEY DEFAULT true CHECK (id),
    frozen_at           timestamptz,
    seed                bigint      NOT NULL,
    template_version    text        NOT NULL,
    quy_tac_sinh_version text       NOT NULL,
    updated_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE  sim.sim_clock IS 'Một dòng duy nhất. frozen_at NULL = chạy theo giờ thật; có giá trị = đóng băng cho test.';
COMMENT ON COLUMN sim.sim_clock.frozen_at IS 'Mốc đóng băng. Chỉ role fleet_test được sửa.';
COMMENT ON COLUMN sim.sim_clock.seed IS 'Seed của bộ dữ liệu đang nạp.';
COMMENT ON COLUMN sim.sim_clock.template_version IS 'Phiên bản bộ dữ liệu (ghi vào dataset.version của contract).';
COMMENT ON COLUMN sim.sim_clock.quy_tac_sinh_version IS 'Phiên bản sim_quy_tac_sinh.yaml đã dùng để sinh dữ liệu.';

CREATE TABLE sim.sim_state (
    sim_hour    timestamptz PRIMARY KEY,
    state       jsonb       NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE  sim.sim_state IS 'Checkpoint trạng thái simulator (SoC, odometer, trạng thái xe, lệnh mở, cổng lỗi, tồn kho...) để job gia hạn chạy tiếp.';
COMMENT ON COLUMN sim.sim_state.sim_hour IS 'Giờ mô phỏng cuối cùng đã sinh.';

-- Đồng hồ hiện hành. STABLE: tính một lần mỗi câu truy vấn, nên index trên available_at vẫn dùng được.
CREATE FUNCTION sim.sim_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$
    SELECT COALESCE((SELECT frozen_at FROM sim.sim_clock WHERE id), now())
$$;

-- Thời điểm kết thúc một giờ (ngày + giờ theo giờ Việt Nam).
CREATE FUNCTION sim.gio_ket_thuc(p_ngay date, p_gio smallint) RETURNS timestamptz
LANGUAGE sql IMMUTABLE AS $$
    SELECT ((p_ngay + (p_gio + 1) * interval '1 hour') AT TIME ZONE 'Asia/Ho_Chi_Minh')
$$;

-- Thời điểm kết thúc một ca. sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca).
CREATE FUNCTION sim.ca_ket_thuc(p_ngay date, p_ca text) RETURNS timestamptz
LANGUAGE sql IMMUTABLE AS $$
    SELECT ((p_ngay + CASE p_ca WHEN 'sang' THEN interval '14 hour'
                                WHEN 'chieu' THEN interval '22 hour'
                                WHEN 'dem' THEN interval '30 hour' END) AT TIME ZONE 'Asia/Ho_Chi_Minh')
$$;

-- ---------------------------------------------------------------------------------------------------------------------
-- 2. raw — dùng chung
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.geo (
    diem_id      text PRIMARY KEY,
    ten_diem     text NOT NULL,
    khu_vuc_id   text NOT NULL,
    ten_khu_vuc  text NOT NULL,
    lat          numeric(8,5) NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon          numeric(8,5) NOT NULL CHECK (lon BETWEEN -180 AND 180)
);
COMMENT ON TABLE  raw.geo IS 'Tĩnh. 1 dòng = 1 điểm vận hành. 12 dòng (D01–D12), 3 khu vực.';
COMMENT ON COLUMN raw.geo.diem_id IS 'Mã điểm vận hành, D01–D12.';
COMMENT ON COLUMN raw.geo.ten_diem IS 'Tên địa bàn của điểm.';
COMMENT ON COLUMN raw.geo.khu_vuc_id IS 'Mã khu vực, KV01–KV03.';
COMMENT ON COLUMN raw.geo.ten_khu_vuc IS 'Tên khu vực (Cầu Giấy, Hà Đông, Long Biên).';
COMMENT ON COLUMN raw.geo.lat IS 'Vĩ độ, dấu chấm thập phân. Dùng tính km điều chuyển (M4).';
COMMENT ON COLUMN raw.geo.lon IS 'Kinh độ, dấu chấm thập phân.';

CREATE TABLE raw.calendar (
    ngay       date PRIMARY KEY,
    loai_ngay  text NOT NULL CHECK (loai_ngay IN ('thuong', 'cuoi_tuan', 'le', 'su_kien')),
    su_kien    text,
    CHECK ((loai_ngay = 'su_kien') = (su_kien IS NOT NULL))
);
COMMENT ON TABLE  raw.calendar IS 'Tĩnh, gia hạn hằng ngày. 1 dòng = 1 ngày, từ D−395 đến D+92. Không có cột thời tiết (FD24).';
COMMENT ON COLUMN raw.calendar.loai_ngay IS 'thuong | cuoi_tuan | le (ngày lễ thật, Tết Âm lịch tính bằng thư viện) | su_kien (giả lập).';
COMMENT ON COLUMN raw.calendar.su_kien IS 'Tên sự kiện giả lập; chỉ có khi loai_ngay = su_kien.';

-- ---------------------------------------------------------------------------------------------------------------------
-- 3. raw — tinh_trang_xe (A02)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.thong_so_model (
    model             text PRIMARY KEY,
    tam_hoat_dong_km  integer NOT NULL CHECK (tam_hoat_dong_km > 0),
    phut_sac_10_70    integer NOT NULL CHECK (phut_sac_10_70 > 0),
    nguon_thong_so    text    NOT NULL CHECK (nguon_thong_so IN ('research', 'gia_dinh'))
);
COMMENT ON TABLE  raw.thong_so_model IS 'Tĩnh. 1 dòng = 1 model taxi. 4 dòng: VF e34, VF 5 Plus, VF 8, Limo Green.';
COMMENT ON COLUMN raw.thong_so_model.tam_hoat_dong_km IS 'Tầm hoạt động khi đầy pin (km). Dùng tính SoC tụt theo km.';
COMMENT ON COLUMN raw.thong_so_model.phut_sac_10_70 IS 'Số phút sạc nhanh từ 10% lên 70%.';
COMMENT ON COLUMN raw.thong_so_model.nguon_thong_so IS 'research (có nguồn) | gia_dinh.';

CREATE TABLE raw.vehicle_master (
    vehicle_id      text PRIMARY KEY,
    loai_xe         text NOT NULL DEFAULT 'taxi' CHECK (loai_xe = 'taxi'),
    model           text NOT NULL REFERENCES raw.thong_so_model (model),
    diem_goc_id     text NOT NULL REFERENCES raw.geo (diem_id),
    ngay_khai_thac  date NOT NULL
);
COMMENT ON TABLE  raw.vehicle_master IS 'Tĩnh. 1 dòng = 1 xe. 400 taxi (TX0001–TX0400).';
COMMENT ON COLUMN raw.vehicle_master.loai_xe IS 'Luôn là taxi; giữ cột để mở rộng (bỏ CHECK khi thêm loại xe).';
COMMENT ON COLUMN raw.vehicle_master.diem_goc_id IS 'Điểm vận hành gốc của xe.';
COMMENT ON COLUMN raw.vehicle_master.ngay_khai_thac IS 'Ngày đưa vào khai thác, theo lô mua xe. Mốc bảo dưỡng theo ngày khi xe chưa có lệnh bảo dưỡng.';

CREATE TABLE raw.vehicle_status_log (
    event_id        bigint      PRIMARY KEY,
    vehicle_id      text        NOT NULL REFERENCES raw.vehicle_master (vehicle_id),
    ts              timestamptz NOT NULL,
    trang_thai      text        NOT NULL CHECK (trang_thai IN (
                        'NGUNG_KHAI_THAC', 'KHOA_PHAP_LY', 'SUA_CHUA', 'BAO_DUONG', 'CHO_SAC',
                        'DANG_SAC', 'DIEU_CHUYEN', 'SAN_SANG', 'DANG_CHAY')),
    trang_thai_con  text        CHECK (trang_thai_con IN (
                        'cho_chan_doan', 'cho_phu_tung', 'dang_sua', 'cho_ban_giao',
                        'het_dang_kiem', 'het_bao_hiem', 'het_phu_hieu')),
    diem_id         text        NOT NULL REFERENCES raw.geo (diem_id),
    available_at    timestamptz NOT NULL,
    CHECK (available_at >= ts),
    CHECK (trang_thai_con IS NULL
           OR (trang_thai = 'SUA_CHUA' AND trang_thai_con IN ('cho_chan_doan', 'cho_phu_tung', 'dang_sua', 'cho_ban_giao'))
           OR (trang_thai = 'KHOA_PHAP_LY' AND trang_thai_con IN ('het_dang_kiem', 'het_bao_hiem', 'het_phu_hieu')))
);
COMMENT ON TABLE  raw.vehicle_status_log IS 'Log sự kiện. 1 dòng = 1 lần đổi trạng thái. Nguồn trạng thái xe DUY NHẤT (FD20). ~1,5 triệu dòng.';
COMMENT ON COLUMN raw.vehicle_status_log.ts IS 'Thời điểm đổi trạng thái.';
COMMENT ON COLUMN raw.vehicle_status_log.trang_thai IS '9 trạng thái của spec v3 mục 5.1 (thứ tự ưu tiên áp trong tool).';
COMMENT ON COLUMN raw.vehicle_status_log.trang_thai_con IS 'Chỉ có với SUA_CHUA hoặc KHOA_PHAP_LY.';
COMMENT ON COLUMN raw.vehicle_status_log.diem_id IS 'Điểm của xe tại thời điểm đổi trạng thái.';
COMMENT ON COLUMN raw.vehicle_status_log.available_at IS 'Lúc hệ thống được biết. = ts, trừ lỗi dữ liệu trễ cài sẵn.';

CREATE TABLE raw.vehicle_live_snapshot (
    vehicle_id        text          NOT NULL REFERENCES raw.vehicle_master (vehicle_id),
    ts                timestamptz   NOT NULL,
    diem_id_gan_nhat  text          NOT NULL REFERENCES raw.geo (diem_id),
    soc_pct           numeric(5,1)  CHECK (soc_pct BETWEEN 0 AND 100),
    odo_km            integer       NOT NULL CHECK (odo_km >= 0),
    available_at      timestamptz   NOT NULL,
    PRIMARY KEY (vehicle_id, ts),
    CHECK (available_at >= ts)
);
COMMENT ON TABLE  raw.vehicle_live_snapshot IS 'Telematics mỗi giờ. 1 dòng = 1 xe × 1 giờ. KHÔNG có trạng thái. ~4,7 triệu dòng.';
COMMENT ON COLUMN raw.vehicle_live_snapshot.diem_id_gan_nhat IS 'Điểm vận hành gần nhất (vị trí ở mức điểm).';
COMMENT ON COLUMN raw.vehicle_live_snapshot.soc_pct IS 'Mức pin %, NULL = thiếu dữ liệu (lỗi cài sẵn → quality_flag partial_missing).';
COMMENT ON COLUMN raw.vehicle_live_snapshot.odo_km IS 'Odometer, luôn tăng.';
COMMENT ON COLUMN raw.vehicle_live_snapshot.available_at IS 'Lúc bản ghi về hệ thống. > ts = dữ liệu trễ (lỗi cài sẵn).';

CREATE TABLE raw.lich_bao_duong (
    model        text         NOT NULL,
    hang_muc     text         NOT NULL,
    loai         text         NOT NULL CHECK (loai IN ('theo_hang', 'kiem_tra_noi_bo', 'dang_kiem')),
    chu_ky_km    integer      CHECK (chu_ky_km > 0),
    chu_ky_ngay  integer      CHECK (chu_ky_ngay > 0),
    gio_xu_ly    numeric(4,1) NOT NULL CHECK (gio_xu_ly > 0),
    mo_ta        text         NOT NULL,
    PRIMARY KEY (model, hang_muc),
    CHECK (loai = 'dang_kiem' OR chu_ky_km IS NOT NULL OR chu_ky_ngay IS NOT NULL)
);
COMMENT ON TABLE  raw.lich_bao_duong IS 'Tĩnh. 1 dòng = 1 model × 1 hạng mục. model = ALL cho quy tắc áp mọi model.';
COMMENT ON COLUMN raw.lich_bao_duong.model IS 'Tên model trong thong_so_model, hoặc ALL.';
COMMENT ON COLUMN raw.lich_bao_duong.hang_muc IS 'Tên hạng mục ngắn (code đang dùng).';
COMMENT ON COLUMN raw.lich_bao_duong.loai IS 'theo_hang | kiem_tra_noi_bo (14 ngày) | dang_kiem (hạn lấy từ ho_so_phap_ly).';
COMMENT ON COLUMN raw.lich_bao_duong.chu_ky_km IS 'Chu kỳ theo km, mốc nào đến trước thì làm.';
COMMENT ON COLUMN raw.lich_bao_duong.chu_ky_ngay IS 'Chu kỳ theo ngày (thay chu_ky_thang cũ).';
COMMENT ON COLUMN raw.lich_bao_duong.gio_xu_ly IS 'Số giờ xe nằm xưởng cho hạng mục.';
COMMENT ON COLUMN raw.lich_bao_duong.mo_ta IS 'Mô tả hạng mục cho báo cáo. Tool không đọc để tính.';

CREATE TABLE raw.nang_luc_xuong (
    xuong_id           text       PRIMARY KEY,
    khu_vuc_id         text       NOT NULL,
    so_khoang          integer    NOT NULL CHECK (so_khoang > 0),
    cong_suat_xe_ngay  integer    NOT NULL CHECK (cong_suat_xe_ngay > 0),
    gio_mo             time       NOT NULL,
    gio_dong           time       NOT NULL,
    ngay_lam_viec      smallint[] NOT NULL CHECK (cardinality(ngay_lam_viec) > 0
                                                  AND ngay_lam_viec <@ ARRAY[1,2,3,4,5,6,7]::smallint[]),
    CHECK (gio_dong > gio_mo)
);
COMMENT ON TABLE  raw.nang_luc_xuong IS 'Tĩnh. 1 dòng = 1 xưởng. 4 xưởng (X01–X04).';
COMMENT ON COLUMN raw.nang_luc_xuong.so_khoang IS 'Số xe nằm trong xưởng cùng lúc.';
COMMENT ON COLUMN raw.nang_luc_xuong.cong_suat_xe_ngay IS 'Số xe nhận mỗi ngày (ràng buộc C2).';
COMMENT ON COLUMN raw.nang_luc_xuong.ngay_lam_viec IS 'Ngày làm việc theo ISO (1 = thứ Hai ... 7 = Chủ nhật).';

CREATE TABLE raw.ton_kho_phu_tung (
    ma_phu_tung     text        NOT NULL,
    available_at    timestamptz NOT NULL,
    ten             text        NOT NULL,
    ton_kho         integer     NOT NULL CHECK (ton_kho >= 0),
    lead_time_ngay  integer     NOT NULL CHECK (lead_time_ngay >= 0),
    PRIMARY KEY (ma_phu_tung, available_at)
);
COMMENT ON TABLE  raw.ton_kho_phu_tung IS 'Chỉ thêm, không sửa. 1 dòng = 1 phiên bản tồn kho của 1 mã (~30 mã).';
COMMENT ON COLUMN raw.ton_kho_phu_tung.available_at IS 'Lúc phiên bản này có hiệu lực. View lấy phiên bản mới nhất ≤ sim_now().';
COMMENT ON COLUMN raw.ton_kho_phu_tung.lead_time_ngay IS 'Số ngày chờ hàng về. Bình thường 3–7; K1 14–21.';

CREATE TABLE raw.lenh_sua_chua (
    wo_id              text        NOT NULL,
    available_at       timestamptz NOT NULL,
    vehicle_id         text        NOT NULL,  -- cố ý không FK: có một dòng lỗi cài sẵn với vehicle_id không tồn tại
    loai               text        NOT NULL CHECK (loai IN ('dinh_ky_km', 'kiem_tra_2_tuan', 'sua_chua')),
    xuong_id           text        NOT NULL REFERENCES raw.nang_luc_xuong (xuong_id),
    ts_vao             timestamptz NOT NULL,
    trang_thai_con     text        NOT NULL CHECK (trang_thai_con IN (
                           'cho_chan_doan', 'cho_phu_tung', 'dang_sua', 'cho_ban_giao', 'hoan_thanh')),
    ma_phu_tung        text,
    ngay_du_kien_xong  date,
    ts_hoan_thanh      timestamptz,
    mo_ta              text        NOT NULL,
    PRIMARY KEY (wo_id, available_at),
    CHECK (available_at >= ts_vao),
    CHECK ((trang_thai_con = 'hoan_thanh') = (ts_hoan_thanh IS NOT NULL)),
    CHECK (trang_thai_con <> 'cho_phu_tung' OR ma_phu_tung IS NOT NULL)
);
COMMENT ON TABLE  raw.lenh_sua_chua IS 'Chỉ thêm, không sửa. 1 dòng = 1 phiên bản của lệnh; mỗi lần đổi trạng thái thêm 1 dòng. ~50.000 dòng.';
COMMENT ON COLUMN raw.lenh_sua_chua.vehicle_id IS 'Không FK vì có lỗi cài sẵn (vehicle_id không tồn tại → tool báo trong errors).';
COMMENT ON COLUMN raw.lenh_sua_chua.loai IS 'dinh_ky_km | kiem_tra_2_tuan | sua_chua.';
COMMENT ON COLUMN raw.lenh_sua_chua.trang_thai_con IS 'Trạng thái của lệnh ở phiên bản này.';
COMMENT ON COLUMN raw.lenh_sua_chua.ma_phu_tung IS 'Bắt buộc khi cho_phu_tung; tham chiếu ton_kho_phu_tung.ma_phu_tung.';
COMMENT ON COLUMN raw.lenh_sua_chua.ts_hoan_thanh IS 'Chỉ có ở phiên bản hoan_thanh.';
COMMENT ON COLUMN raw.lenh_sua_chua.mo_ta IS 'Lấy từ thu_vien_mo_ta.yaml. Chỉ để hiển thị, tool không đọc để tính.';

CREATE TABLE raw.ho_so_phap_ly (
    vehicle_id     text        NOT NULL REFERENCES raw.vehicle_master (vehicle_id),
    available_at   timestamptz NOT NULL,
    han_dang_kiem  date        NOT NULL,
    han_bh_tnds    date        NOT NULL,
    han_phu_hieu   date        NOT NULL,
    PRIMARY KEY (vehicle_id, available_at)
);
COMMENT ON TABLE  raw.ho_so_phap_ly IS 'Chỉ thêm, không sửa. 1 dòng = 1 phiên bản hồ sơ; mỗi lần gia hạn thêm 1 dòng.';
COMMENT ON COLUMN raw.ho_so_phap_ly.han_dang_kiem IS 'Hạn đăng kiểm (Thông tư 47/2024: đầu 24 tháng, sau 12 tháng với xe ≤ 5 năm).';
COMMENT ON COLUMN raw.ho_so_phap_ly.han_bh_tnds IS 'Hạn bảo hiểm TNDS bắt buộc (gia hạn theo lô hợp đồng).';
COMMENT ON COLUMN raw.ho_so_phap_ly.han_phu_hieu IS 'Hạn phù hiệu XE TAXI.';

-- ---------------------------------------------------------------------------------------------------------------------
-- 4. raw — ha_tang_sac (A03)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.tram_sac (
    station_id  text PRIMARY KEY,
    ten         text NOT NULL,
    khu_vuc_id  text NOT NULL,
    gio_mo      time NOT NULL,
    gio_dong    time NOT NULL,
    CHECK (gio_dong > gio_mo)
);
COMMENT ON TABLE  raw.tram_sac IS 'Tĩnh. 1 dòng = 1 trạm. 8 trạm (ST01–ST08).';
COMMENT ON COLUMN raw.tram_sac.gio_mo IS 'Giờ mở. Trạm 24/7: gio_mo 00:00, gio_dong 24:00.';

CREATE TABLE raw.cong_sac (
    port_id       text    PRIMARY KEY,
    station_id    text    NOT NULL REFERENCES raw.tram_sac (station_id),
    cong_suat_kw  integer NOT NULL CHECK (cong_suat_kw > 0)
);
COMMENT ON TABLE  raw.cong_sac IS 'Tĩnh. 1 dòng = 1 cổng sạc ô tô (~60 cổng).';
COMMENT ON COLUMN raw.cong_sac.cong_suat_kw IS 'Công suất cổng (60 hoặc 120 kW).';

CREATE TABLE raw.cong_sac_status_log (
    port_id       text        NOT NULL REFERENCES raw.cong_sac (port_id),
    ts            timestamptz NOT NULL,
    trang_thai    text        NOT NULL CHECK (trang_thai IN ('hoat_dong', 'loi')),
    available_at  timestamptz NOT NULL,
    PRIMARY KEY (port_id, ts),
    CHECK (available_at >= ts)
);
COMMENT ON TABLE  raw.cong_sac_status_log IS 'Log sự kiện. 1 dòng = 1 lần cổng đổi tình trạng. Cổng chưa có dòng nào = đang hoạt động.';
COMMENT ON COLUMN raw.cong_sac_status_log.trang_thai IS 'hoat_dong | loi.';

CREATE TABLE raw.phien_sac (
    session_id   text        PRIMARY KEY,
    port_id      text        NOT NULL REFERENCES raw.cong_sac (port_id),
    ts_den       timestamptz NOT NULL,
    ts_bat_dau   timestamptz NOT NULL,
    ts_ket_thuc  timestamptz NOT NULL,
    ts_roi_tram  timestamptz NOT NULL,
    CHECK (ts_den <= ts_bat_dau AND ts_bat_dau < ts_ket_thuc AND ts_ket_thuc <= ts_roi_tram)
);
COMMENT ON TABLE  raw.phien_sac IS '1 dòng = 1 phiên sạc (~300.000). Không có vehicle_id, không có SoC (A03 tách khỏi thực thể xe).';
COMMENT ON COLUMN raw.phien_sac.ts_den IS 'Xe đến trạm. Chờ = ts_bat_dau − ts_den.';
COMMENT ON COLUMN raw.phien_sac.ts_roi_tram IS 'Xe rời trạm. Đỗ quá giờ = ts_roi_tram − ts_ket_thuc (miễn phí 10 phút).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 5. raw — nhu_cau_khu_vuc (A04)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE raw.nhu_cau_theo_gio (
    diem_id               text         NOT NULL REFERENCES raw.geo (diem_id),
    ngay                  date         NOT NULL,
    gio                   smallint     NOT NULL CHECK (gio BETWEEN 0 AND 23),
    so_chuyen_du_bao      numeric(6,1) NOT NULL CHECK (so_chuyen_du_bao >= 0),
    so_chuyen_thuc_te     integer      CHECK (so_chuyen_thuc_te >= 0),
    so_yeu_cau_that_bai   integer      CHECK (so_yeu_cau_that_bai >= 0),
    PRIMARY KEY (diem_id, ngay, gio)
);
COMMENT ON TABLE  raw.nhu_cau_theo_gio IS '1 dòng = 1 điểm × 1 giờ (~140.000). Thực tế chỉ hiện qua view khi giờ đã kết thúc.';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_chuyen_du_bao IS 'Dự báo NỀN: giờ, loại điểm, thứ, mùa, lễ; không gồm thời tiết, không nhân hệ số sự kiện.';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_chuyen_thuc_te IS '= min(nhu cầu thật, xe khai thác được × chuyến/xe/giờ).';
COMMENT ON COLUMN raw.nhu_cau_theo_gio.so_yeu_cau_that_bai IS '= nhu cầu thật − thực tế.';

CREATE TABLE raw.tai_xe_san_sang (
    diem_id            text    NOT NULL REFERENCES raw.geo (diem_id),
    ngay               date    NOT NULL,
    ca                 text    NOT NULL CHECK (ca IN ('sang', 'chieu', 'dem')),
    so_tai_xe_dang_ky  integer NOT NULL CHECK (so_tai_xe_dang_ky >= 0),
    so_tai_xe_thuc_te  integer CHECK (so_tai_xe_thuc_te >= 0),
    PRIMARY KEY (diem_id, ngay, ca)
);
COMMENT ON TABLE  raw.tai_xe_san_sang IS '1 dòng = 1 điểm × 1 ca (~17.500). Chỉ số tổng, không có thông tin cá nhân.';
COMMENT ON COLUMN raw.tai_xe_san_sang.so_tai_xe_dang_ky IS 'Biết trước, có cả ngày tương lai.';
COMMENT ON COLUMN raw.tai_xe_san_sang.so_tai_xe_thuc_te IS 'Chỉ hiện qua view khi ca đã kết thúc.';

CREATE TABLE raw.ke_hoach_phan_bo (
    diem_id          text    NOT NULL REFERENCES raw.geo (diem_id),
    ca               text    NOT NULL CHECK (ca IN ('sang', 'chieu', 'dem')),
    so_xe_muc_tieu   integer NOT NULL CHECK (so_xe_muc_tieu >= 0),
    so_xe_toi_thieu  integer NOT NULL CHECK (so_xe_toi_thieu >= 0),
    PRIMARY KEY (diem_id, ca),
    CHECK (so_xe_toi_thieu <= so_xe_muc_tieu)
);
COMMENT ON TABLE  raw.ke_hoach_phan_bo IS 'Tĩnh. 1 dòng = 1 điểm × 1 ca (36 dòng).';
COMMENT ON COLUMN raw.ke_hoach_phan_bo.so_xe_muc_tieu IS 'Số xe cần = ceil(so_xe_muc_tieu × hệ số nhu cầu lớn nhất của ca).';
COMMENT ON COLUMN raw.ke_hoach_phan_bo.so_xe_toi_thieu IS 'Ràng buộc cứng C1.';

CREATE TABLE raw.he_so_nhu_cau (
    loai_ngay  text         NOT NULL CHECK (loai_ngay IN ('thuong', 'cuoi_tuan', 'le', 'su_kien')),
    khung_gio  text         NOT NULL CHECK (khung_gio ~ '^(tat_ca|([01][0-9]|2[0-3])-([01][0-9]|2[0-4]))$'),
    he_so      numeric(4,2) NOT NULL CHECK (he_so > 0),
    PRIMARY KEY (loai_ngay, khung_gio)
);
COMMENT ON TABLE  raw.he_so_nhu_cau IS 'Tĩnh. Hệ số nhân lên dự báo nền. Không có chiều thời tiết (FD24).';
COMMENT ON COLUMN raw.he_so_nhu_cau.khung_gio IS 'tat_ca hoặc HH-HH (ví dụ 20-23).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 6. derived — bảng phái sinh (job ghi)
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE derived.kpi_snapshot (
    ts        timestamptz  NOT NULL,
    pham_vi   text         NOT NULL CHECK (pham_vi IN ('diem', 'khu_vuc')),
    scope_id  text         NOT NULL,
    ca        text         NOT NULL CHECK (ca IN ('sang', 'chieu', 'dem')),
    kpi       text         NOT NULL CHECK (kpi IN ('ty_le_san_sang', 'so_xe_cho_phu_tung', 'so_xe_cho_sac',
                                                   'ty_le_dap_ung_nhu_cau', 'so_xe_khoa_phap_ly')),
    gia_tri   numeric(8,2) NOT NULL,
    PRIMARY KEY (ts, pham_vi, scope_id, kpi)
);
COMMENT ON TABLE  derived.kpi_snapshot IS 'Job KPI ghi lúc 06:00, 14:00, 22:00; cấp điểm và cấp khu vực. Tỷ lệ theo % (0–100).';
COMMENT ON COLUMN derived.kpi_snapshot.scope_id IS 'diem_id khi pham_vi = diem; khu_vuc_id khi pham_vi = khu_vuc. Luôn lọc theo pham_vi.';

CREATE TABLE derived.summary_tram_theo_gio (
    station_id         text         NOT NULL,
    ngay               date         NOT NULL,
    gio                smallint     NOT NULL CHECK (gio BETWEEN 0 AND 23),
    so_cong_hoat_dong  integer      NOT NULL CHECK (so_cong_hoat_dong >= 0),
    ty_le_lap_day      numeric(5,1) NOT NULL CHECK (ty_le_lap_day BETWEEN 0 AND 100),
    so_xe_cho          integer      NOT NULL CHECK (so_xe_cho >= 0),
    phut_cho_tb        numeric(6,1) CHECK (phut_cho_tb >= 0),
    PRIMARY KEY (station_id, ngay, gio)
);
COMMENT ON TABLE  derived.summary_tram_theo_gio IS 'Job ghi mỗi giờ. Thiếu dòng của giờ trước = trạm bị coi là dữ liệu cũ (nhịp báo sống).';

CREATE TABLE derived.summary_cung_cau_ngay (
    diem_id              text         NOT NULL,
    ngay                 date         NOT NULL,
    ca                   text         NOT NULL CHECK (ca IN ('sang', 'chieu', 'dem')),
    so_xe_can            integer      NOT NULL CHECK (so_xe_can >= 0),
    so_tai_xe            integer      NOT NULL CHECK (so_tai_xe >= 0),
    so_chuyen            integer      NOT NULL CHECK (so_chuyen >= 0),
    so_yeu_cau_that_bai  integer      NOT NULL CHECK (so_yeu_cau_that_bai >= 0),
    ty_le_dap_ung        numeric(5,1) CHECK (ty_le_dap_ung BETWEEN 0 AND 100),
    PRIMARY KEY (diem_id, ngay, ca)
);
COMMENT ON TABLE  derived.summary_cung_cau_ngay IS 'Job ghi khi hết ca. ty_le_dap_ung = so_chuyen / (so_chuyen + so_yeu_cau_that_bai).';

-- ---------------------------------------------------------------------------------------------------------------------
-- 7. Index
-- ---------------------------------------------------------------------------------------------------------------------
CREATE INDEX ON raw.vehicle_status_log (available_at);
CREATE INDEX ON raw.vehicle_status_log (vehicle_id, ts);
CREATE INDEX ON raw.vehicle_live_snapshot (available_at);
CREATE INDEX ON raw.vehicle_live_snapshot (ts);
CREATE INDEX ON raw.lenh_sua_chua (wo_id, available_at DESC);
CREATE INDEX ON raw.lenh_sua_chua (vehicle_id);
CREATE INDEX ON raw.ton_kho_phu_tung (ma_phu_tung, available_at DESC);
CREATE INDEX ON raw.ho_so_phap_ly (vehicle_id, available_at DESC);
CREATE INDEX ON raw.cong_sac_status_log (available_at);
CREATE INDEX ON raw.phien_sac (port_id, ts_den);
CREATE INDEX ON raw.phien_sac (ts_den);
CREATE INDEX ON raw.nhu_cau_theo_gio (ngay);
CREATE INDEX ON derived.kpi_snapshot (pham_vi, scope_id, ts);

-- ---------------------------------------------------------------------------------------------------------------------
-- 8. View — nhả dữ liệu theo sim_now() (Spec 025 mục 3)
-- ---------------------------------------------------------------------------------------------------------------------
-- Dùng chung
CREATE VIEW api_shared.geo AS SELECT * FROM raw.geo;
CREATE VIEW api_shared.calendar AS SELECT * FROM raw.calendar;
CREATE VIEW api_shared.kpi_snapshot AS
    SELECT * FROM derived.kpi_snapshot WHERE ts <= sim.sim_now();

-- A02 tinh_trang_xe
CREATE VIEW api_tinh_trang_xe.vehicle_master AS SELECT * FROM raw.vehicle_master;
CREATE VIEW api_tinh_trang_xe.thong_so_model AS SELECT * FROM raw.thong_so_model;
CREATE VIEW api_tinh_trang_xe.lich_bao_duong AS SELECT * FROM raw.lich_bao_duong;
CREATE VIEW api_tinh_trang_xe.nang_luc_xuong AS SELECT * FROM raw.nang_luc_xuong;

CREATE VIEW api_tinh_trang_xe.vehicle_status_log AS
    SELECT event_id, vehicle_id, ts, trang_thai, trang_thai_con, diem_id
    FROM raw.vehicle_status_log
    WHERE available_at <= sim.sim_now();

CREATE VIEW api_tinh_trang_xe.vehicle_live_snapshot AS
    SELECT vehicle_id, ts, diem_id_gan_nhat, soc_pct, odo_km
    FROM raw.vehicle_live_snapshot
    WHERE available_at <= sim.sim_now();

CREATE VIEW api_tinh_trang_xe.lenh_sua_chua AS
    SELECT DISTINCT ON (wo_id)
           wo_id, vehicle_id, loai, xuong_id, ts_vao, trang_thai_con, ma_phu_tung,
           ngay_du_kien_xong, ts_hoan_thanh, mo_ta, available_at AS cap_nhat_luc
    FROM raw.lenh_sua_chua
    WHERE available_at <= sim.sim_now()
    ORDER BY wo_id, available_at DESC;

CREATE VIEW api_tinh_trang_xe.ton_kho_phu_tung AS
    SELECT DISTINCT ON (ma_phu_tung)
           ma_phu_tung, ten, ton_kho, lead_time_ngay, available_at AS cap_nhat_luc
    FROM raw.ton_kho_phu_tung
    WHERE available_at <= sim.sim_now()
    ORDER BY ma_phu_tung, available_at DESC;

CREATE VIEW api_tinh_trang_xe.ho_so_phap_ly AS
    SELECT DISTINCT ON (vehicle_id)
           vehicle_id, han_dang_kiem, han_bh_tnds, han_phu_hieu, available_at AS cap_nhat_luc
    FROM raw.ho_so_phap_ly
    WHERE available_at <= sim.sim_now()
    ORDER BY vehicle_id, available_at DESC;

-- A03 ha_tang_sac
CREATE VIEW api_ha_tang_sac.tram_sac AS SELECT * FROM raw.tram_sac;
CREATE VIEW api_ha_tang_sac.cong_sac AS SELECT * FROM raw.cong_sac;

CREATE VIEW api_ha_tang_sac.cong_sac_status_log AS
    SELECT port_id, ts, trang_thai
    FROM raw.cong_sac_status_log
    WHERE available_at <= sim.sim_now();

CREATE VIEW api_ha_tang_sac.phien_sac AS
    SELECT session_id, port_id, ts_den,
           CASE WHEN ts_bat_dau  <= sim.sim_now() THEN ts_bat_dau  END AS ts_bat_dau,
           CASE WHEN ts_ket_thuc <= sim.sim_now() THEN ts_ket_thuc END AS ts_ket_thuc,
           CASE WHEN ts_roi_tram <= sim.sim_now() THEN ts_roi_tram END AS ts_roi_tram
    FROM raw.phien_sac
    WHERE ts_den <= sim.sim_now();

CREATE VIEW api_ha_tang_sac.summary_tram_theo_gio AS
    SELECT * FROM derived.summary_tram_theo_gio
    WHERE sim.gio_ket_thuc(ngay, gio) <= sim.sim_now();

-- A04 nhu_cau_khu_vuc
CREATE VIEW api_nhu_cau_khu_vuc.ke_hoach_phan_bo AS SELECT * FROM raw.ke_hoach_phan_bo;
CREATE VIEW api_nhu_cau_khu_vuc.he_so_nhu_cau AS SELECT * FROM raw.he_so_nhu_cau;

CREATE VIEW api_nhu_cau_khu_vuc.nhu_cau_theo_gio AS
    SELECT diem_id, ngay, gio, so_chuyen_du_bao,
           CASE WHEN sim.gio_ket_thuc(ngay, gio) <= sim.sim_now() THEN so_chuyen_thuc_te END   AS so_chuyen_thuc_te,
           CASE WHEN sim.gio_ket_thuc(ngay, gio) <= sim.sim_now() THEN so_yeu_cau_that_bai END AS so_yeu_cau_that_bai
    FROM raw.nhu_cau_theo_gio;

CREATE VIEW api_nhu_cau_khu_vuc.tai_xe_san_sang AS
    SELECT diem_id, ngay, ca, so_tai_xe_dang_ky,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN so_tai_xe_thuc_te END AS so_tai_xe_thuc_te
    FROM raw.tai_xe_san_sang;

CREATE VIEW api_nhu_cau_khu_vuc.summary_cung_cau_ngay AS
    SELECT * FROM derived.summary_cung_cau_ngay
    WHERE sim.ca_ket_thuc(ngay, ca) <= sim.sim_now();

-- ---------------------------------------------------------------------------------------------------------------------
-- 9. Role và quyền
--    Role NOLOGIN; gán cho user đăng nhập của MCP server / job / test bằng GRANT <role> TO <user>.
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY[
        'fleet_sim',            -- simulator + job: ghi raw, derived, sim_state
        'fleet_tool_a02',       -- tool của A02
        'fleet_tool_a03',       -- tool của A03
        'fleet_tool_a04',       -- tool của A04
        'fleet_tool_a05',       -- tool của A05 (chỉ kpi_snapshot)
        'fleet_tool_scenario',  -- run_scenario: đọc mọi api_*
        'fleet_test'            -- bộ test: được sửa đồng hồ
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON SCHEMA raw, derived FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

-- Simulator và job
GRANT USAGE ON SCHEMA raw, derived, sim TO fleet_sim;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA raw, derived TO fleet_sim;
GRANT SELECT, INSERT, UPDATE, DELETE ON sim.sim_state TO fleet_sim;
GRANT SELECT, INSERT, UPDATE ON sim.sim_clock TO fleet_sim;

-- Đồng hồ: mọi role tool đọc được (sim_now() chạy bằng quyền người gọi); chỉ test được sửa
GRANT USAGE ON SCHEMA sim TO fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05, fleet_tool_scenario, fleet_test;
GRANT SELECT ON sim.sim_clock TO fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05, fleet_tool_scenario, fleet_test;
GRANT UPDATE (frozen_at, updated_at) ON sim.sim_clock TO fleet_test;

-- A02–A04: schema của mình + dùng chung
GRANT USAGE ON SCHEMA api_shared, api_tinh_trang_xe TO fleet_tool_a02;
GRANT SELECT ON ALL TABLES IN SCHEMA api_shared, api_tinh_trang_xe TO fleet_tool_a02;

GRANT USAGE ON SCHEMA api_shared, api_ha_tang_sac TO fleet_tool_a03;
GRANT SELECT ON ALL TABLES IN SCHEMA api_shared, api_ha_tang_sac TO fleet_tool_a03;

GRANT USAGE ON SCHEMA api_shared, api_nhu_cau_khu_vuc TO fleet_tool_a04;
GRANT SELECT ON ALL TABLES IN SCHEMA api_shared, api_nhu_cau_khu_vuc TO fleet_tool_a04;

-- A05: chỉ kpi_snapshot
GRANT USAGE ON SCHEMA api_shared TO fleet_tool_a05;
GRANT SELECT ON api_shared.kpi_snapshot TO fleet_tool_a05;

-- run_scenario: đọc mọi view (vẫn không đọc raw)
GRANT USAGE ON SCHEMA api_shared, api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc TO fleet_tool_scenario;
GRANT SELECT ON ALL TABLES IN SCHEMA api_shared, api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc
    TO fleet_tool_scenario;

-- Bộ test đọc view như tool
GRANT USAGE ON SCHEMA api_shared, api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc TO fleet_test;
GRANT SELECT ON ALL TABLES IN SCHEMA api_shared, api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc TO fleet_test;

COMMIT;
