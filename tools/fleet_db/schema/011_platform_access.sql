-- =====================================================================================================================
-- Green SM Fleet mock DB — view nhả dữ liệu theo đồng hồ, role và quyền (Spec 028 §1, §3; Spec 035). Chạy SAU 010.
--
-- 1. View api_<miền>.<bảng>: cùng tên view của fleet_schema.sql v3 (`api_<miền>__<bảng>` → `api_<miền>.<bảng>`), cùng
--    cột; thêm quy tắc nhả dữ liệu theo sim.sim_now() (v3 trên SQLite là SELECT thuần). View không bật
--    security_invoker: đọc bảng bằng quyền chủ view, role tool không có quyền trên raw/derived/planning.
-- 2. Role nhóm (NOLOGIN) và quyền: mỗi miền một role, chỉ đọc view của miền mình.
-- 3. Chú thích view/cột = chú thích bảng/cột cùng tên của bảng nguồn (tool describe_* đọc từ view).
-- 4. sim.dataset_info: bộ dữ liệu đã nạp (full | slice, khoảng ngày, digest, kết quả kiểm tra SQLite của team AI) — bộ
--    nạp ghi, verify đọc.
--
-- Dữ liệu tương lai: bộ đủ chứa sẵn 92 ngày sau ngày cuối lịch sử (bộ sinh của team AI); mọi view dưới đây nhả chúng
-- theo cùng quy tắc như dữ liệu quá khứ khi đồng hồ chạy tới (sim.data_end = hết ngày cuối đã nạp).
-- =====================================================================================================================

BEGIN;

SET LOCAL client_min_messages = warning;

CREATE SCHEMA api_tinh_trang_xe;    -- A02
CREATE SCHEMA api_ha_tang_sac;      -- A03
CREATE SCHEMA api_nhu_cau_khu_vuc;  -- A04
CREATE SCHEMA api_noti_bot;         -- A05 (bảng KPI chung)

-- ---------------------------------------------------------------------------------------------------------------------
-- 1. View
-- ---------------------------------------------------------------------------------------------------------------------
-- A02 tinh_trang_xe
CREATE VIEW api_tinh_trang_xe.vehicle_status_log AS
    SELECT event_id, vehicle_id, ts, trang_thai, trang_thai_con, diem_id
    FROM raw.vehicle_status_log
    WHERE available_at <= sim.sim_now();

CREATE VIEW api_tinh_trang_xe.vehicle_live_snapshot AS
    SELECT vehicle_id, ts, diem_id_gan_nhat, soc_pct, odo_km
    FROM raw.vehicle_live_snapshot
    WHERE available_at <= sim.sim_now();

-- Biên bản hiện khi tới giờ giao nhận dự kiến; kết quả giao nhận (giờ thực tế, checklist, lỗi) hiện khi đã giao nhận.
CREATE VIEW api_tinh_trang_xe.bien_ban_giao_nhan AS
    SELECT handover_id, vehicle_id, diem_id, ca, loai, ts_du_kien,
           CASE WHEN ts_thuc_te <= sim.sim_now() THEN ts_thuc_te END AS ts_thuc_te,
           CASE WHEN ts_thuc_te IS NULL OR ts_thuc_te <= sim.sim_now() THEN checklist_dat END AS checklist_dat,
           CASE WHEN ts_thuc_te IS NULL OR ts_thuc_te <= sim.sim_now() THEN loi_phat_hien END AS loi_phat_hien
    FROM raw.bien_ban_giao_nhan
    WHERE ts_du_kien <= sim.sim_now();

CREATE VIEW api_tinh_trang_xe.lenh_sua_chua AS
    SELECT DISTINCT ON (wo_id)
           wo_id, vehicle_id, loai, xuong_id, ts_vao, trang_thai_con, ma_phu_tung,
           ts_du_kien_xong, ts_hoan_thanh, mo_ta, available_at AS cap_nhat_luc
    FROM raw.lenh_sua_chua
    WHERE available_at <= sim.sim_now()
    ORDER BY wo_id, available_at DESC;

CREATE VIEW api_tinh_trang_xe.ton_kho_phu_tung AS
    SELECT DISTINCT ON (ma_phu_tung)
           ma_phu_tung, ten, model_ap_dung, ton_kho, muc_toi_thieu, lead_time_ngay, available_at AS cap_nhat_luc
    FROM raw.ton_kho_phu_tung
    WHERE available_at <= sim.sim_now()
    ORDER BY ma_phu_tung, available_at DESC;

CREATE VIEW api_tinh_trang_xe.maintenance_due AS
    SELECT vehicle_id, as_of, hang_muc, due_at, latest_start, duration_hours, xuong_id, can_defer
    FROM derived.maintenance_due
    WHERE as_of <= sim.sim_now();

-- A03 ha_tang_sac
CREATE VIEW api_ha_tang_sac.cong_sac_status_log AS
    SELECT port_id, ts, trang_thai
    FROM raw.cong_sac_status_log
    WHERE available_at <= sim.sim_now();

CREATE VIEW api_ha_tang_sac.phien_sac AS
    SELECT session_id, vehicle_id, station_id, port_id, ts_den,
           CASE WHEN ts_bat_dau  <= sim.sim_now() THEN ts_bat_dau  END AS ts_bat_dau,
           CASE WHEN ts_ket_thuc <= sim.sim_now() THEN ts_ket_thuc END AS ts_ket_thuc,
           CASE WHEN ts_roi_tram <= sim.sim_now() THEN ts_roi_tram END AS ts_roi_tram,
           CASE WHEN ts_ket_thuc <= sim.sim_now() THEN kwh END AS kwh
    FROM raw.phien_sac
    WHERE ts_den <= sim.sim_now();

CREATE VIEW api_ha_tang_sac.summary_tram_theo_gio AS
    SELECT station_id, ngay, gio, so_cong_hoat_dong, ty_le_lap_day, so_xe_cho, phut_cho_tb
    FROM derived.summary_tram_theo_gio
    WHERE sim.gio_ket_thuc(ngay, gio) <= sim.sim_now();

-- Kế hoạch: biết trước, luôn thấy.
CREATE VIEW api_ha_tang_sac.planning_capacity AS
    SELECT station_id, ngay, gio, so_cong_san_sang, luot_den_nen, phut_phuc_vu
    FROM planning.charging_capacity;

-- A04 nhu_cau_khu_vuc
CREATE VIEW api_nhu_cau_khu_vuc.nhu_cau_theo_gio AS
    SELECT diem_id, ngay, gio, loai_xe, so_chuyen_du_bao,
           CASE WHEN sim.gio_ket_thuc(ngay, gio) <= sim.sim_now() THEN so_chuyen_thuc_te END   AS so_chuyen_thuc_te,
           CASE WHEN sim.gio_ket_thuc(ngay, gio) <= sim.sim_now() THEN so_yeu_cau_that_bai END AS so_yeu_cau_that_bai
    FROM raw.nhu_cau_theo_gio;

CREATE VIEW api_nhu_cau_khu_vuc.tai_xe_san_sang AS
    SELECT diem_id, ngay, ca, loai_xe, so_tai_xe_dang_ky,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN so_tai_xe_thuc_te END AS so_tai_xe_thuc_te
    FROM raw.tai_xe_san_sang;

CREATE VIEW api_nhu_cau_khu_vuc.ke_hoach_phan_bo AS
    SELECT diem_id, ca, loai_xe, so_xe_muc_tieu, so_xe_toi_thieu
    FROM raw.ke_hoach_phan_bo;

-- so_xe_can (từ dự báo) luôn thấy, cả ngày tương lai; số thực tế chỉ khi ca đã kết thúc.
CREATE VIEW api_nhu_cau_khu_vuc.summary_cung_cau_ngay AS
    SELECT diem_id, ngay, ca, so_xe_can,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN so_tai_xe END           AS so_tai_xe,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN so_chuyen END           AS so_chuyen,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN so_yeu_cau_that_bai END AS so_yeu_cau_that_bai,
           CASE WHEN sim.ca_ket_thuc(ngay, ca) <= sim.sim_now() THEN ty_le_dap_ung END       AS ty_le_dap_ung
    FROM derived.summary_cung_cau_ngay;

-- A05 noti_bot
CREATE VIEW api_noti_bot.kpi_snapshot AS
    SELECT ts, pham_vi, scope_id, ca, kpi, gia_tri
    FROM derived.kpi_snapshot
    WHERE ts <= sim.sim_now();

-- ---------------------------------------------------------------------------------------------------------------------
-- 2. Role và quyền. Role NOLOGIN; user đăng nhập local do load_postgres.py tạo (GRANT <role> TO <user>).
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY[
        'fleet_sim',       -- simulator/job sau này: ghi raw, derived, planning
        'fleet_tool_a02',  -- tool miền tinh_trang_xe
        'fleet_tool_a03',  -- tool miền ha_tang_sac
        'fleet_tool_a04',  -- tool miền nhu_cau_khu_vuc
        'fleet_tool_a05',  -- tool miền kpi (api_noti_bot)
        'fleet_test'       -- CLI đồng hồ, kiểm thử: đọc mọi view, sửa đồng hồ
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END $$;

REVOKE ALL ON SCHEMA raw, derived, planning FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA raw, derived, planning, sim TO fleet_sim;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA raw, derived, planning TO fleet_sim;

-- Đồng hồ: hàm chạy bằng quyền người gọi → role đọc view phải đọc được clock_control. Chỉ fleet_test sửa đồng hồ;
-- data_end do bộ nạp (chủ database) đặt.
GRANT USAGE ON SCHEMA sim TO fleet_sim, fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05, fleet_test;
GRANT SELECT ON sim.clock_control TO fleet_sim, fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05, fleet_test;
GRANT UPDATE (mode, frozen_at, anchor_sim, anchor_wall, speed, updated_at) ON sim.clock_control TO fleet_test;

GRANT USAGE ON SCHEMA api_tinh_trang_xe TO fleet_tool_a02;
GRANT SELECT ON ALL TABLES IN SCHEMA api_tinh_trang_xe TO fleet_tool_a02;
GRANT USAGE ON SCHEMA api_ha_tang_sac TO fleet_tool_a03;
GRANT SELECT ON ALL TABLES IN SCHEMA api_ha_tang_sac TO fleet_tool_a03;
GRANT USAGE ON SCHEMA api_nhu_cau_khu_vuc TO fleet_tool_a04;
GRANT SELECT ON ALL TABLES IN SCHEMA api_nhu_cau_khu_vuc TO fleet_tool_a04;
GRANT USAGE ON SCHEMA api_noti_bot TO fleet_tool_a05;
GRANT SELECT ON ALL TABLES IN SCHEMA api_noti_bot TO fleet_tool_a05;

GRANT USAGE ON SCHEMA api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc, api_noti_bot TO fleet_test;
GRANT SELECT ON ALL TABLES IN SCHEMA api_tinh_trang_xe, api_ha_tang_sac, api_nhu_cau_khu_vuc, api_noti_bot TO fleet_test;

-- ---------------------------------------------------------------------------------------------------------------------
-- 3. Chú thích view (data dictionary)
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE
    v record;
    c record;
BEGIN
    -- Mỗi view api_* đọc đúng một bảng raw/derived/planning.
    FOR v IN
        SELECT DISTINCT view_cls.oid AS view_oid, vn.nspname AS view_schema, view_cls.relname AS view_name,
               src.oid AS src_oid
        FROM pg_class view_cls
        JOIN pg_namespace vn ON vn.oid = view_cls.relnamespace
        JOIN pg_rewrite r ON r.ev_class = view_cls.oid
        JOIN pg_depend d ON d.objid = r.oid AND d.classid = 'pg_rewrite'::regclass
                        AND d.refclassid = 'pg_class'::regclass
        JOIN pg_class src ON src.oid = d.refobjid AND src.relkind = 'r'
        JOIN pg_namespace sn ON sn.oid = src.relnamespace AND sn.nspname IN ('raw', 'derived', 'planning')
        WHERE view_cls.relkind = 'v' AND vn.nspname LIKE 'api\_%'
    LOOP
        IF obj_description(v.src_oid, 'pg_class') IS NOT NULL THEN
            EXECUTE format('COMMENT ON VIEW %I.%I IS %L', v.view_schema, v.view_name,
                           obj_description(v.src_oid, 'pg_class'));
        END IF;
        FOR c IN
            SELECT a.attname, col_description(v.src_oid, sa.attnum) AS note
            FROM pg_attribute a
            JOIN pg_attribute sa ON sa.attrelid = v.src_oid AND sa.attname = a.attname AND NOT sa.attisdropped
            WHERE a.attrelid = v.view_oid AND a.attnum > 0 AND NOT a.attisdropped
              AND col_description(v.src_oid, sa.attnum) IS NOT NULL
        LOOP
            EXECUTE format('COMMENT ON COLUMN %I.%I.%I IS %L', v.view_schema, v.view_name, c.attname, c.note);
        END LOOP;
        IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = v.view_oid AND attname = 'cap_nhat_luc') THEN
            EXECUTE format('COMMENT ON COLUMN %I.%I.cap_nhat_luc IS %L', v.view_schema, v.view_name,
                           'available_at của phiên bản mới nhất đã công bố tới sim_now (lúc hệ thống biết phiên bản này).');
        END IF;
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- 4. Bộ dữ liệu đã nạp
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE sim.dataset_info (
    id                 boolean     PRIMARY KEY DEFAULT true CHECK (id),
    kind               text        NOT NULL CHECK (kind IN ('full', 'slice')),
    first_day          date        NOT NULL,
    last_day           date        NOT NULL,
    generator_sha256   text        NOT NULL,
    digest             text,
    sqlite_verify      jsonb,
    loaded_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE sim.dataset_info IS 'Bộ dữ liệu đã nạp (Spec 035): full = lịch sử D−395…D + 92 ngày tương lai D+1…D+92 (view nhả theo đồng hồ); slice = khoảng ngày cho test.';
COMMENT ON COLUMN sim.dataset_info.sqlite_verify IS 'Kết quả verify_fleet_sqlite.py (team AI) trên SQLite bộ đủ lúc setup; NULL với slice.';

GRANT SELECT ON sim.dataset_info TO fleet_sim, fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05, fleet_test;

COMMIT;
