-- =====================================================================================================================
-- Green SM Fleet mock DB — smoke test (Spec 028/033). Chạy SAU 001 + 010 + 011 (npm run fleet:db:verify).
--
-- Kiểm tra: view nhả dữ liệu đúng theo đồng hồ mô phỏng (sim.clock_control), ràng buộc, phân quyền theo miền.
-- Toàn bộ nằm trong một transaction và ROLLBACK ở cuối: không để lại dữ liệu, đồng hồ giữ nguyên. Khóa có tiền tố
-- SMOKE_ nên chạy được trên database đã có dữ liệu. Cần superuser hoặc user được GRANT các role fleet_* (SET ROLE).
-- Kết quả đạt: NOTICE cuối cùng "SMOKE TEST: TAT CA DAT". Có lỗi thì script dừng tại kiểm tra hỏng.
-- =====================================================================================================================

BEGIN;
SET LOCAL timezone = 'Asia/Ho_Chi_Minh';
UPDATE sim.clock_control SET data_end = NULL WHERE id;

-- ---------------------------------------------------------------------------------------------------------------------
-- Dữ liệu mẫu
-- ---------------------------------------------------------------------------------------------------------------------
-- Lệnh sửa chữa 3 phiên bản
INSERT INTO raw.lenh_sua_chua VALUES
  ('SMOKE_WO1', '2026-09-29 08:00', 'SMOKE_TX1', 'sua_chua', 'X01', '2026-09-29 08:00',
   'dang_sua', NULL, '2026-09-29 18:00', NULL, 'Kiểm tra phanh (smoke)'),
  ('SMOKE_WO1', '2026-09-29 10:30', 'SMOKE_TX1', 'sua_chua', 'X01', '2026-09-29 08:00',
   'cho_phu_tung', 'SMOKE_MP1', '2026-10-13 12:00', NULL, 'Chờ phụ tùng (smoke)'),
  ('SMOKE_WO1', '2026-10-13 09:00', 'SMOKE_TX1', 'sua_chua', 'X01', '2026-09-29 08:00',
   'hoan_thanh', 'SMOKE_MP1', '2026-10-13 12:00', '2026-10-13 09:00', 'Đã xong (smoke)');
INSERT INTO raw.vehicle_status_log VALUES
  (-10, 'SMOKE_TX1', '2026-09-29 08:00', 'SUA_CHUA', 'dang_sua', 'SMOKE_D01', '2026-09-29 08:00'),
  (-11, 'SMOKE_TX1', '2026-09-29 09:00', 'SAN_SANG', NULL, 'SMOKE_D01', '2026-09-29 11:00');  -- đến trễ
INSERT INTO raw.bien_ban_giao_nhan VALUES
  ('SMOKE_HO1', 'SMOKE_TX1', 'SMOKE_D01', 'sang', 'nhan', '2026-09-29 07:00', '2026-09-29 07:40', false, 'Trầy (smoke)');
INSERT INTO derived.maintenance_due VALUES
  ('SMOKE_TX1', '2026-09-29 06:05', 'bao_duong_dinh_ky', '2026-10-02 18:00', '2026-10-01 14:00', 4, 'X01', true);
INSERT INTO raw.phien_sac VALUES
  ('SMOKE_S1', 'SMOKE_TX1', 'SMOKE_ST1', 'SMOKE_P1', '2026-09-29 06:10', '2026-09-29 06:35', '2026-09-29 07:10',
   '2026-09-29 07:15', 30.5);
INSERT INTO derived.summary_tram_theo_gio VALUES ('SMOKE_ST1', '2026-09-29', 6, 8, 50, 0, 3.5);
INSERT INTO planning.charging_capacity VALUES ('SMOKE_ST1', '2026-10-05', 9, 8, 2, 60);
INSERT INTO raw.nhu_cau_theo_gio VALUES ('SMOKE_D01', '2026-09-29', 9, 'taxi', 20, 18, 2);
INSERT INTO raw.tai_xe_san_sang VALUES ('SMOKE_D01', '2026-09-29', 'dem', 'taxi', 4, 1);
INSERT INTO derived.summary_cung_cau_ngay VALUES ('SMOKE_D01', '2026-09-29', 'dem', 12, 1, 30, 2, 93.8);
INSERT INTO derived.kpi_snapshot VALUES ('2026-09-29 06:05', 'diem', 'SMOKE_D01', 'sang', 'ty_le_san_sang', 80);

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 1–7: nhả dữ liệu theo đồng hồ
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE v_text text; v_ts timestamptz; v_int integer; v_bool boolean; v_num numeric;
BEGIN
    -- 1. Lệnh sửa chữa: chỉ thấy phiên bản đã tới available_at; log trạng thái đến trễ chỉ hiện từ available_at
    UPDATE sim.clock_control SET mode = 'frozen', frozen_at = '2026-09-29 09:30+07' WHERE id;
    SELECT trang_thai_con INTO v_text FROM api_tinh_trang_xe.lenh_sua_chua WHERE wo_id = 'SMOKE_WO1';
    IF v_text IS DISTINCT FROM 'dang_sua' THEN RAISE EXCEPTION 'KT1a hong: 09:30 phai la dang_sua, nhan %', v_text; END IF;
    SELECT count(*) INTO v_int FROM api_tinh_trang_xe.vehicle_status_log WHERE vehicle_id = 'SMOKE_TX1';
    IF v_int <> 1 THEN RAISE EXCEPTION 'KT1b hong: 09:30 chi thay 1 dong log (dong 09:00 den tre), nhan %', v_int; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 11:00+07' WHERE id;
    SELECT trang_thai_con, ts_hoan_thanh INTO v_text, v_ts FROM api_tinh_trang_xe.lenh_sua_chua WHERE wo_id = 'SMOKE_WO1';
    IF v_text IS DISTINCT FROM 'cho_phu_tung' OR v_ts IS NOT NULL THEN
        RAISE EXCEPTION 'KT1c hong: 11:00 phai la cho_phu_tung va chua co ts_hoan_thanh'; END IF;
    SELECT count(*) INTO v_int FROM api_tinh_trang_xe.vehicle_status_log WHERE vehicle_id = 'SMOKE_TX1';
    IF v_int <> 2 THEN RAISE EXCEPTION 'KT1d hong: 11:00 phai thay 2 dong log, nhan %', v_int; END IF;
    RAISE NOTICE 'KT1 dat: phien ban lenh sua chua va log den tre nha dung';

    -- 2. Biên bản giao nhận: hiện từ ts_du_kien; kết quả giao nhận chỉ hiện khi đã giao nhận
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 06:59+07' WHERE id;
    PERFORM 1 FROM api_tinh_trang_xe.bien_ban_giao_nhan WHERE handover_id = 'SMOKE_HO1';
    IF FOUND THEN RAISE EXCEPTION 'KT2a hong: 06:59 chua duoc thay bien ban'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 07:20+07' WHERE id;
    SELECT ts_thuc_te, checklist_dat INTO v_ts, v_bool FROM api_tinh_trang_xe.bien_ban_giao_nhan WHERE handover_id = 'SMOKE_HO1';
    IF NOT FOUND OR v_ts IS NOT NULL OR v_bool IS NOT NULL THEN
        RAISE EXCEPTION 'KT2b hong: 07:20 thay bien ban nhung chua thay ket qua giao nhan'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 07:40+07' WHERE id;
    SELECT checklist_dat INTO v_bool FROM api_tinh_trang_xe.bien_ban_giao_nhan WHERE handover_id = 'SMOKE_HO1';
    IF v_bool IS DISTINCT FROM false THEN RAISE EXCEPTION 'KT2c hong: 07:40 phai thay checklist_dat = false'; END IF;
    RAISE NOTICE 'KT2 dat: bien ban giao nhan nha dung';

    -- 3. Bảo dưỡng đến hạn và KPI: hiện từ as_of / ts
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 06:04+07' WHERE id;
    PERFORM 1 FROM api_tinh_trang_xe.maintenance_due WHERE vehicle_id = 'SMOKE_TX1';
    IF FOUND THEN RAISE EXCEPTION 'KT3a hong: 06:04 chua duoc thay maintenance_due'; END IF;
    PERFORM 1 FROM api_noti_bot.kpi_snapshot WHERE scope_id = 'SMOKE_D01';
    IF FOUND THEN RAISE EXCEPTION 'KT3b hong: 06:04 chua duoc thay kpi_snapshot 06:05'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 06:05+07' WHERE id;
    PERFORM 1 FROM api_tinh_trang_xe.maintenance_due WHERE vehicle_id = 'SMOKE_TX1';
    IF NOT FOUND THEN RAISE EXCEPTION 'KT3c hong: 06:05 phai thay maintenance_due'; END IF;
    PERFORM 1 FROM api_noti_bot.kpi_snapshot WHERE scope_id = 'SMOKE_D01';
    IF NOT FOUND THEN RAISE EXCEPTION 'KT3d hong: 06:05 phai thay kpi_snapshot'; END IF;
    RAISE NOTICE 'KT3 dat: maintenance_due va kpi_snapshot nha theo moc';

    -- 4. Phiên sạc đang diễn ra: ẩn mốc tương lai và kWh; summary trạm chỉ hiện khi giờ kết thúc; kế hoạch luôn thấy
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 06:50+07' WHERE id;
    SELECT ts_ket_thuc, kwh INTO v_ts, v_num FROM api_ha_tang_sac.phien_sac WHERE session_id = 'SMOKE_S1';
    IF v_ts IS NOT NULL OR v_num IS NOT NULL THEN RAISE EXCEPTION 'KT4a hong: 06:50 chua duoc thay ts_ket_thuc/kwh'; END IF;
    PERFORM 1 FROM api_ha_tang_sac.summary_tram_theo_gio WHERE station_id = 'SMOKE_ST1';
    IF FOUND THEN RAISE EXCEPTION 'KT4b hong: 06:50 chua duoc thay summary gio 6'; END IF;
    PERFORM 1 FROM api_ha_tang_sac.planning_capacity WHERE station_id = 'SMOKE_ST1';
    IF NOT FOUND THEN RAISE EXCEPTION 'KT4c hong: ke hoach nang luc sac phai luon thay'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 07:10+07' WHERE id;
    SELECT kwh INTO v_num FROM api_ha_tang_sac.phien_sac WHERE session_id = 'SMOKE_S1';
    IF v_num IS DISTINCT FROM 30.5 THEN RAISE EXCEPTION 'KT4d hong: 07:10 phai thay kwh 30.5'; END IF;
    PERFORM 1 FROM api_ha_tang_sac.summary_tram_theo_gio WHERE station_id = 'SMOKE_ST1';
    IF NOT FOUND THEN RAISE EXCEPTION 'KT4e hong: 07:10 phai thay summary gio 6'; END IF;
    RAISE NOTICE 'KT4 dat: phien sac, summary tram, ke hoach sac nha dung';

    -- 5. Nhu cầu: dự báo luôn thấy; số thực tế của khung 9h chỉ hiện từ 10:00
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 09:30+07' WHERE id;
    SELECT so_chuyen_du_bao, so_chuyen_thuc_te INTO v_num, v_int FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio
        WHERE diem_id = 'SMOKE_D01';
    IF v_num IS DISTINCT FROM 20 OR v_int IS NOT NULL THEN RAISE EXCEPTION 'KT5a hong: 09:30 thay du bao, chua thay thuc te'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-29 10:00+07' WHERE id;
    SELECT so_chuyen_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio WHERE diem_id = 'SMOKE_D01';
    IF v_int IS DISTINCT FROM 18 THEN RAISE EXCEPTION 'KT5b hong: 10:00 phai thay 18, nhan %', v_int; END IF;
    RAISE NOTICE 'KT5 dat: so thuc te hien khi gio ket thuc';

    -- 6. Ca đêm: tài xế thực tế và summary cung–cầu chỉ hiện từ 06:00 hôm sau; so_xe_can luôn thấy
    UPDATE sim.clock_control SET frozen_at = '2026-09-30 05:59+07' WHERE id;
    SELECT so_tai_xe_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.tai_xe_san_sang WHERE diem_id = 'SMOKE_D01';
    IF v_int IS NOT NULL THEN RAISE EXCEPTION 'KT6a hong: 05:59 chua duoc thay tai xe thuc te ca dem'; END IF;
    SELECT so_xe_can, ty_le_dap_ung INTO v_int, v_num FROM api_nhu_cau_khu_vuc.summary_cung_cau_ngay WHERE diem_id = 'SMOKE_D01';
    IF v_int IS DISTINCT FROM 12 OR v_num IS NOT NULL THEN RAISE EXCEPTION 'KT6b hong: 05:59 thay so_xe_can, chua thay ty_le'; END IF;
    UPDATE sim.clock_control SET frozen_at = '2026-09-30 06:00+07' WHERE id;
    SELECT so_tai_xe_thuc_te INTO v_int FROM api_nhu_cau_khu_vuc.tai_xe_san_sang WHERE diem_id = 'SMOKE_D01';
    IF v_int IS DISTINCT FROM 1 THEN RAISE EXCEPTION 'KT6c hong: 06:00 phai thay 1, nhan %', v_int; END IF;
    SELECT ty_le_dap_ung INTO v_num FROM api_nhu_cau_khu_vuc.summary_cung_cau_ngay WHERE diem_id = 'SMOKE_D01';
    IF v_num IS DISTINCT FROM 93.8 THEN RAISE EXCEPTION 'KT6d hong: 06:00 phai thay ty_le 93.8'; END IF;
    RAISE NOTICE 'KT6 dat: so thuc te cua ca hien khi ca ket thuc';

    -- 7. Real = giờ thật; trần data_end chặn đồng hồ
    UPDATE sim.clock_control SET mode = 'real', frozen_at = NULL WHERE id;
    IF abs(extract(epoch FROM sim.sim_now() - now())) > 1 THEN RAISE EXCEPTION 'KT7a hong: real phai bang now()'; END IF;
    UPDATE sim.clock_control SET data_end = '2026-09-30 00:00+07' WHERE id;
    IF sim.sim_now() <> '2026-09-30 00:00+07'::timestamptz AND now() > '2026-09-30 00:00+07'::timestamptz THEN
        RAISE EXCEPTION 'KT7b hong: sim_now phai dung o data_end'; END IF;
    UPDATE sim.clock_control SET data_end = NULL WHERE id;
    RAISE NOTICE 'KT7 dat: real theo gio that, tran data_end';
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 8: ràng buộc
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
BEGIN
    BEGIN
        INSERT INTO raw.vehicle_status_log VALUES
          (-2, 'SMOKE_TX1', '2026-09-29 08:00', 'SAN_SANG', NULL, 'SMOKE_D01', '2026-09-29 07:00');
        RAISE EXCEPTION 'KT8a hong: available_at som hon ts phai bi chan';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO raw.lenh_sua_chua VALUES ('SMOKE_WO2', '2026-09-29 08:00', 'SMOKE_TX1', 'sua_chua', 'X01',
            '2026-09-29 08:00', 'hoan_thanh', NULL, NULL, NULL, NULL);
        RAISE EXCEPTION 'KT8b hong: hoan_thanh thieu ts_hoan_thanh phai bi chan';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    RAISE NOTICE 'KT8 dat: rang buoc hoat dong';
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- Kiểm tra 9–10: phân quyền theo miền, đồng hồ
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE
    r record;
BEGIN
    -- 9. Mỗi role đọc view của mình; bị từ chối ở view miền khác và bảng nguồn
    FOR r IN SELECT * FROM (VALUES
        ('fleet_tool_a02', 'api_tinh_trang_xe.lenh_sua_chua', 'api_ha_tang_sac.phien_sac'),
        ('fleet_tool_a03', 'api_ha_tang_sac.phien_sac', 'api_nhu_cau_khu_vuc.nhu_cau_theo_gio'),
        ('fleet_tool_a04', 'api_nhu_cau_khu_vuc.nhu_cau_theo_gio', 'api_noti_bot.kpi_snapshot'),
        ('fleet_tool_a05', 'api_noti_bot.kpi_snapshot', 'api_tinh_trang_xe.vehicle_status_log')
    ) AS t(role_name, allowed, denied) LOOP
        EXECUTE format('SET LOCAL ROLE %I', r.role_name);
        EXECUTE format('SELECT count(*) FROM %s', r.allowed);
        EXECUTE 'RESET ROLE';
        BEGIN
            EXECUTE format('SET LOCAL ROLE %I', r.role_name);
            EXECUTE format('SELECT count(*) FROM %s', r.denied);
            RAISE EXCEPTION 'KT9 hong: % doc duoc %', r.role_name, r.denied;
        EXCEPTION WHEN insufficient_privilege THEN NULL;
        END;
        BEGIN
            EXECUTE format('SET LOCAL ROLE %I', r.role_name);
            PERFORM count(*) FROM raw.vehicle_status_log;
            RAISE EXCEPTION 'KT9 hong: % doc duoc raw', r.role_name;
        EXCEPTION WHEN insufficient_privilege THEN NULL;
        END;
        BEGIN
            EXECUTE format('SET LOCAL ROLE %I', r.role_name);
            UPDATE sim.clock_control SET mode = 'real' WHERE id;
            RAISE EXCEPTION 'KT9 hong: % sua duoc dong ho', r.role_name;
        EXCEPTION WHEN insufficient_privilege THEN NULL;
        END;
        EXECUTE 'RESET ROLE';
    END LOOP;
    RAISE NOTICE 'KT9 dat: phan quyen theo mien dung';

    -- 10. Role test sửa được đồng hồ, không sửa được data_end
    EXECUTE 'SET LOCAL ROLE fleet_test';
    UPDATE sim.clock_control SET mode = 'frozen', frozen_at = '2026-09-29 12:00+07', updated_at = now() WHERE id;
    EXECUTE 'RESET ROLE';
    BEGIN
        EXECUTE 'SET LOCAL ROLE fleet_test';
        UPDATE sim.clock_control SET data_end = NULL WHERE id;
        RAISE EXCEPTION 'KT10 hong: role test sua duoc data_end';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;
    EXECUTE 'RESET ROLE';
    RAISE NOTICE 'KT10 dat: role test sua duoc dong ho, khong sua data_end';

    RAISE NOTICE 'SMOKE TEST: TAT CA DAT';
END $$;

ROLLBACK;
