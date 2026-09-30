-- =====================================================================================================================
-- Green SM Fleet — smoke test cho 001_schema.sql (Spec 025)
--
-- Kiểm tra: view nhả dữ liệu đúng theo đồng hồ, và phân quyền theo agent.
-- Chạy SAU 001_schema.sql. Toàn bộ nằm trong một transaction và ROLLBACK ở cuối: không để lại dữ liệu.
-- Dùng khóa có tiền tố SMOKE_ nên chạy được cả trên database đã có dữ liệu.
--
-- Cần chạy bằng superuser, hoặc user đã được GRANT các role fleet_tool_a02, fleet_tool_a05, fleet_tool_scenario,
-- fleet_test (để SET ROLE).
--   psql -v ON_ERROR_STOP=1 -d fleet_mock -f tools/mcp_fleet/db/002_smoke_test.sql
-- Kết quả đạt: dòng NOTICE cuối cùng "SMOKE TEST: TAT CA DAT". Có lỗi thì script dừng tại kiểm tra hỏng.
-- =====================================================================================================================

BEGIN;
SET LOCAL timezone = 'Asia/Ho_Chi_Minh';

-- ---------------------------------------------------------------------------------------------------------------------
-- Dữ liệu mẫu
-- ---------------------------------------------------------------------------------------------------------------------
INSERT INTO sim.sim_clock (id, seed, template_version, quy_tac_sinh_version)
VALUES (true, 0, 'smoke', 'smoke')
ON CONFLICT (id) DO NOTHING;

INSERT INTO raw.geo VALUES ('SMOKE_D01', 'Điểm thử', 'SMOKE_KV', 'Khu vực thử', 21.03680, 105.79000);
INSERT INTO raw.thong_so_model VALUES ('SMOKE_MODEL', 300, 35, 'gia_dinh');
INSERT INTO raw.vehicle_master VALUES ('SMOKE_TX1', 'taxi', 'SMOKE_MODEL', 'SMOKE_D01', '2024-01-10');
INSERT INTO raw.nang_luc_xuong VALUES ('SMOKE_X1', 'SMOKE_KV', 6, 4, '08:00', '18:00', '{1,2,3,4,5,6}');

-- Một lệnh sửa chữa có 3 phiên bản
INSERT INTO raw.lenh_sua_chua VALUES
  ('SMOKE_WO1', '2026-09-29 08:00', 'SMOKE_TX1', 'sua_chua', 'SMOKE_X1', '2026-09-29 08:00',
   'cho_chan_doan', NULL, NULL, NULL, 'Kiểm tra tiếng kêu phanh'),
  ('SMOKE_WO1', '2026-09-29 10:30', 'SMOKE_TX1', 'sua_chua', 'SMOKE_X1', '2026-09-29 08:00',
   'cho_phu_tung', 'MP-102', '2026-10-13', NULL, 'Chờ má phanh MP-102'),
  ('SMOKE_WO1', '2026-10-13 09:00', 'SMOKE_TX1', 'sua_chua', 'SMOKE_X1', '2026-09-29 08:00',
   'hoan_thanh', 'MP-102', '2026-10-13', '2026-10-13 09:00', 'Đã thay má phanh');

INSERT INTO raw.tram_sac VALUES ('SMOKE_ST1', 'Trạm thử', 'SMOKE_KV', '00:00', '24:00');
INSERT INTO raw.cong_sac VALUES ('SMOKE_P1', 'SMOKE_ST1', 120);
INSERT INTO raw.phien_sac VALUES
  ('SMOKE_S1', 'SMOKE_P1', '2026-09-29 06:10', '2026-09-29 06:35', '2026-09-29 07:10', '2026-09-29 07:15');

INSERT INTO raw.nhu_cau_theo_gio VALUES ('SMOKE_D01', '2026-09-29', 9, 20.0, 18, 2);
INSERT INTO raw.tai_xe_san_sang VALUES ('SMOKE_D01', '2026-09-29', 'dem', 4, 1);

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 1–5: nhả dữ liệu theo đồng hồ
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE v_text text; v_ts timestamptz; v_int integer;
BEGIN
    -- 1. Lệnh sửa chữa: chỉ thấy phiên bản đã tới available_at
    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 09:00+07' WHERE id;
    SELECT trang_thai_con INTO v_text FROM api_tinh_trang_xe.lenh_sua_chua WHERE wo_id = 'SMOKE_WO1';
    IF v_text IS DISTINCT FROM 'cho_chan_doan' THEN RAISE EXCEPTION 'KT1a hong: 09:00 phai la cho_chan_doan, nhan %', v_text; END IF;

    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 11:00+07' WHERE id;
    SELECT trang_thai_con, ts_hoan_thanh INTO v_text, v_ts FROM api_tinh_trang_xe.lenh_sua_chua WHERE wo_id = 'SMOKE_WO1';
    IF v_text IS DISTINCT FROM 'cho_phu_tung' OR v_ts IS NOT NULL THEN
        RAISE EXCEPTION 'KT1b hong: 11:00 phai la cho_phu_tung va chua co ts_hoan_thanh'; END IF;
    RAISE NOTICE 'KT1 dat: lenh sua chua nha dung phien ban';

    -- 2. Phiên sạc đang diễn ra: ẩn giờ kết thúc và giờ rời trạm
    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 06:50+07' WHERE id;
    SELECT ts_ket_thuc INTO v_ts FROM api_ha_tang_sac.phien_sac WHERE session_id = 'SMOKE_S1';
    IF v_ts IS NOT NULL THEN RAISE EXCEPTION 'KT2 hong: 06:50 chua duoc thay ts_ket_thuc'; END IF;
    RAISE NOTICE 'KT2 dat: phien sac dang dien ra an moc tuong lai';

    -- 3. Nhu cầu: số thực tế của khung 9h chỉ hiện từ 10:00
    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 09:30+07' WHERE id;
    SELECT so_chuyen_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio WHERE diem_id = 'SMOKE_D01';
    IF v_int IS NOT NULL THEN RAISE EXCEPTION 'KT3a hong: 09:30 chua duoc thay so thuc te'; END IF;
    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 10:00+07' WHERE id;
    SELECT so_chuyen_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio WHERE diem_id = 'SMOKE_D01';
    IF v_int IS DISTINCT FROM 18 THEN RAISE EXCEPTION 'KT3b hong: 10:00 phai thay 18, nhan %', v_int; END IF;
    RAISE NOTICE 'KT3 dat: so thuc te hien khi gio ket thuc';

    -- 4. Tài xế ca đêm: số thực tế chỉ hiện từ 06:00 hôm sau
    UPDATE sim.sim_clock SET frozen_at = '2026-09-30 05:59+07' WHERE id;
    SELECT so_tai_xe_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.tai_xe_san_sang WHERE diem_id = 'SMOKE_D01';
    IF v_int IS NOT NULL THEN RAISE EXCEPTION 'KT4a hong: 05:59 chua duoc thay tai xe thuc te ca dem'; END IF;
    UPDATE sim.sim_clock SET frozen_at = '2026-09-30 06:00+07' WHERE id;
    SELECT so_tai_xe_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.tai_xe_san_sang WHERE diem_id = 'SMOKE_D01';
    IF v_int IS DISTINCT FROM 1 THEN RAISE EXCEPTION 'KT4b hong: 06:00 phai thay 1, nhan %', v_int; END IF;
    RAISE NOTICE 'KT4 dat: tai xe thuc te hien khi ca ket thuc';

    -- 5. Không đóng băng: đồng hồ = now()
    UPDATE sim.sim_clock SET frozen_at = NULL WHERE id;
    IF abs(extract(epoch FROM sim.sim_now() - now())) > 1 THEN RAISE EXCEPTION 'KT5 hong: sim_now() phai bang now()'; END IF;
    RAISE NOTICE 'KT5 dat: frozen_at NULL thi chay theo gio that';
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 6: ràng buộc chặn dữ liệu sai
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
BEGIN
    BEGIN
        INSERT INTO raw.vehicle_status_log VALUES
          (-1, 'SMOKE_TX1', '2026-09-29 08:00', 'SAN_SANG', 'cho_phu_tung', 'SMOKE_D01', '2026-09-29 08:00');
        RAISE EXCEPTION 'KT6 hong: SAN_SANG kem cho_phu_tung phai bi chan';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'KT6 dat: rang buoc trang_thai_con hoat dong';
    END;
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 7–9: phân quyền theo agent
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
BEGIN
    -- 7. A02 đọc được view của mình và geo
    EXECUTE 'SET LOCAL ROLE fleet_tool_a02';
    PERFORM count(*) FROM api_tinh_trang_xe.lenh_sua_chua;
    PERFORM count(*) FROM api_shared.geo;
    EXECUTE 'RESET ROLE';

    -- 8a. A02 không đọc được raw
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_tool_a02';
        PERFORM count(*) FROM raw.lenh_sua_chua;
        RAISE EXCEPTION 'KT8a hong: A02 doc duoc raw';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    -- 8b. A02 không đọc được view của A03
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_tool_a02';
        PERFORM count(*) FROM api_ha_tang_sac.phien_sac;
        RAISE EXCEPTION 'KT8b hong: A02 doc duoc view cua A03';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    -- 8c. A05 không đọc được geo (chỉ kpi_snapshot)
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_tool_a05';
        PERFORM count(*) FROM api_shared.geo;
        RAISE EXCEPTION 'KT8c hong: A05 doc duoc geo';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    -- 9. Tool không được sửa đồng hồ
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_tool_a02';
        UPDATE sim.sim_clock SET frozen_at = now() WHERE id;
        RAISE EXCEPTION 'KT9 hong: tool sua duoc dong ho';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'KT7-9 dat: phan quyen theo agent dung';
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 10–12: run_scenario, role test, available_at
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
BEGIN
    -- 10. run_scenario đọc được view của mọi agent nhưng không đọc raw
    EXECUTE 'SET LOCAL ROLE fleet_tool_scenario';
    PERFORM count(*) FROM api_tinh_trang_xe.lenh_sua_chua;
    PERFORM count(*) FROM api_ha_tang_sac.phien_sac;
    PERFORM count(*) FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio;
    EXECUTE 'RESET ROLE';
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_tool_scenario';
        PERFORM count(*) FROM raw.phien_sac;
        RAISE EXCEPTION 'KT10 hong: run_scenario doc duoc raw';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'KT10 dat: run_scenario doc moi view, khong doc raw';

    -- 11. Role test được sửa đồng hồ
    EXECUTE 'SET LOCAL ROLE fleet_test';
    UPDATE sim.sim_clock SET frozen_at = '2026-09-29 12:00+07', updated_at = now() WHERE id;
    EXECUTE 'RESET ROLE';
    RAISE NOTICE 'KT11 dat: role test sua duoc dong ho';

    -- 12. available_at không được sớm hơn ts
    BEGIN
        INSERT INTO raw.vehicle_status_log VALUES
          (-2, 'SMOKE_TX1', '2026-09-29 08:00', 'SAN_SANG', NULL, 'SMOKE_D01', '2026-09-29 07:00');
        RAISE EXCEPTION 'KT12 hong: available_at som hon ts phai bi chan';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'KT12 dat: available_at khong som hon ts';
    END;

    RAISE NOTICE 'SMOKE TEST: TAT CA DAT';
END $$;

ROLLBACK;
