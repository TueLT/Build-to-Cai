PRAGMA foreign_keys=ON;
PRAGMA user_version=3;
-- Du lieu dong nam trong SQLite; danh muc va quy tac on dinh nam trong reference/*.csv.

-- TINH_TRANG_XE
CREATE TABLE raw__vehicle_status_log(
  event_id INTEGER PRIMARY KEY, vehicle_id TEXT NOT NULL, ts TEXT NOT NULL,
  trang_thai TEXT NOT NULL, trang_thai_con TEXT, diem_id TEXT,
  available_at TEXT NOT NULL CHECK(available_at>=ts)
);
CREATE TABLE raw__vehicle_live_snapshot(
  vehicle_id TEXT NOT NULL, ts TEXT NOT NULL, diem_id_gan_nhat TEXT,
  soc_pct REAL CHECK(soc_pct BETWEEN 0 AND 100), odo_km INTEGER CHECK(odo_km>=0),
  available_at TEXT NOT NULL CHECK(available_at>=ts),
  PRIMARY KEY(vehicle_id,ts)
) WITHOUT ROWID;
CREATE TABLE raw__bien_ban_giao_nhan(
  handover_id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL, diem_id TEXT NOT NULL,
  ca TEXT NOT NULL, loai TEXT NOT NULL, ts_du_kien TEXT NOT NULL,
  ts_thuc_te TEXT, checklist_dat INTEGER, loi_phat_hien TEXT
);
CREATE TABLE raw__ton_kho_phu_tung(
  ma_phu_tung TEXT NOT NULL, available_at TEXT NOT NULL, ten TEXT NOT NULL,
  model_ap_dung TEXT NOT NULL, ton_kho INTEGER NOT NULL CHECK(ton_kho>=0),
  muc_toi_thieu INTEGER NOT NULL CHECK(muc_toi_thieu>=0),
  lead_time_ngay INTEGER NOT NULL CHECK(lead_time_ngay>=0),
  PRIMARY KEY(ma_phu_tung,available_at)
) WITHOUT ROWID;
CREATE TABLE raw__lenh_sua_chua(
  wo_id TEXT NOT NULL, available_at TEXT NOT NULL, vehicle_id TEXT NOT NULL,
  loai TEXT NOT NULL, xuong_id TEXT NOT NULL, ts_vao TEXT NOT NULL,
  trang_thai_con TEXT NOT NULL, ma_phu_tung TEXT, ts_du_kien_xong TEXT,
  ts_hoan_thanh TEXT, mo_ta TEXT,
  PRIMARY KEY(wo_id,available_at),
  CHECK(available_at>=ts_vao),
  CHECK((trang_thai_con='hoan_thanh')=(ts_hoan_thanh IS NOT NULL))
) WITHOUT ROWID;
CREATE TABLE derived__maintenance_due(
  vehicle_id TEXT NOT NULL, as_of TEXT NOT NULL, hang_muc TEXT NOT NULL,
  due_at TEXT NOT NULL, latest_start TEXT NOT NULL,
  duration_hours REAL NOT NULL CHECK(duration_hours>0), xuong_id TEXT NOT NULL,
  can_defer INTEGER NOT NULL CHECK(can_defer IN (0,1)),
  PRIMARY KEY(vehicle_id,hang_muc)
) WITHOUT ROWID;

-- HA_TANG_SAC
CREATE TABLE raw__cong_sac_status_log(
  port_id TEXT NOT NULL, ts TEXT NOT NULL, trang_thai TEXT NOT NULL,
  available_at TEXT NOT NULL CHECK(available_at>=ts),
  PRIMARY KEY(port_id,ts)
) WITHOUT ROWID;
CREATE TABLE raw__phien_sac(
  session_id TEXT PRIMARY KEY, vehicle_id TEXT NOT NULL, station_id TEXT NOT NULL,
  port_id TEXT NOT NULL, ts_den TEXT NOT NULL, ts_bat_dau TEXT NOT NULL,
  ts_ket_thuc TEXT NOT NULL, ts_roi_tram TEXT NOT NULL, kwh REAL NOT NULL,
  CHECK(ts_den<=ts_bat_dau AND ts_bat_dau<ts_ket_thuc AND ts_ket_thuc<=ts_roi_tram)
);
CREATE TABLE planning__charging_capacity(
  station_id TEXT NOT NULL, ngay TEXT NOT NULL,
  gio INTEGER NOT NULL CHECK(gio BETWEEN 0 AND 23),
  so_cong_san_sang INTEGER NOT NULL CHECK(so_cong_san_sang>=0),
  luot_den_nen INTEGER NOT NULL CHECK(luot_den_nen>=0),
  phut_phuc_vu INTEGER NOT NULL CHECK(phut_phuc_vu>0),
  PRIMARY KEY(station_id,ngay,gio)
) WITHOUT ROWID;

-- NHU_CAU_KHU_VUC
CREATE TABLE raw__nhu_cau_theo_gio(
  diem_id TEXT NOT NULL, ngay TEXT NOT NULL,
  gio INTEGER NOT NULL CHECK(gio BETWEEN 0 AND 23), loai_xe TEXT NOT NULL,
  so_chuyen_du_bao INTEGER NOT NULL CHECK(so_chuyen_du_bao>=0),
  so_chuyen_thuc_te INTEGER CHECK(so_chuyen_thuc_te>=0),
  so_yeu_cau_that_bai INTEGER CHECK(so_yeu_cau_that_bai>=0),
  PRIMARY KEY(diem_id,ngay,gio,loai_xe)
) WITHOUT ROWID;
CREATE TABLE raw__tai_xe_san_sang(
  diem_id TEXT NOT NULL, ngay TEXT NOT NULL, ca TEXT NOT NULL, loai_xe TEXT NOT NULL,
  so_tai_xe_dang_ky INTEGER NOT NULL CHECK(so_tai_xe_dang_ky>=0),
  so_tai_xe_thuc_te INTEGER CHECK(so_tai_xe_thuc_te>=0),
  PRIMARY KEY(diem_id,ngay,ca,loai_xe)
) WITHOUT ROWID;
CREATE TABLE raw__ke_hoach_phan_bo(
  diem_id TEXT NOT NULL, ca TEXT NOT NULL, loai_xe TEXT NOT NULL,
  so_xe_muc_tieu INTEGER NOT NULL CHECK(so_xe_muc_tieu>=0),
  so_xe_toi_thieu INTEGER NOT NULL CHECK(so_xe_toi_thieu>=0),
  PRIMARY KEY(diem_id,ca,loai_xe),
  CHECK(so_xe_muc_tieu>=so_xe_toi_thieu)
) WITHOUT ROWID;

-- Dung chung cho NOTI_BOT va doi chieu cung/cau
CREATE TABLE derived__kpi_snapshot(
  ts TEXT NOT NULL, pham_vi TEXT NOT NULL, scope_id TEXT NOT NULL,
  ca TEXT NOT NULL, kpi TEXT NOT NULL, gia_tri REAL NOT NULL,
  PRIMARY KEY(ts,pham_vi,scope_id,kpi)
) WITHOUT ROWID;
CREATE TABLE derived__summary_tram_theo_gio(
  station_id TEXT NOT NULL, ngay TEXT NOT NULL, gio INTEGER NOT NULL,
  so_cong_hoat_dong INTEGER NOT NULL, ty_le_lap_day REAL NOT NULL,
  so_xe_cho INTEGER NOT NULL, phut_cho_tb REAL,
  PRIMARY KEY(station_id,ngay,gio)
) WITHOUT ROWID;
CREATE TABLE derived__summary_cung_cau_ngay(
  diem_id TEXT NOT NULL, ngay TEXT NOT NULL, ca TEXT NOT NULL,
  so_xe_can INTEGER NOT NULL, so_tai_xe INTEGER,
  so_chuyen INTEGER, so_yeu_cau_that_bai INTEGER, ty_le_dap_ung REAL,
  PRIMARY KEY(diem_id,ngay,ca)
) WITHOUT ROWID;

CREATE VIEW api_tinh_trang_xe__vehicle_status_log AS
  SELECT event_id,vehicle_id,ts,trang_thai,trang_thai_con,diem_id FROM raw__vehicle_status_log;
CREATE VIEW api_tinh_trang_xe__vehicle_live_snapshot AS
  SELECT vehicle_id,ts,diem_id_gan_nhat,soc_pct,odo_km FROM raw__vehicle_live_snapshot;
CREATE VIEW api_tinh_trang_xe__bien_ban_giao_nhan AS SELECT * FROM raw__bien_ban_giao_nhan;
CREATE VIEW api_tinh_trang_xe__lenh_sua_chua AS
  SELECT wo_id,vehicle_id,loai,xuong_id,ts_vao,trang_thai_con,ma_phu_tung,
         ts_du_kien_xong,ts_hoan_thanh,mo_ta,available_at AS cap_nhat_luc
  FROM raw__lenh_sua_chua AS x
  WHERE available_at=(SELECT MAX(y.available_at) FROM raw__lenh_sua_chua AS y WHERE y.wo_id=x.wo_id);
CREATE VIEW api_tinh_trang_xe__ton_kho_phu_tung AS
  SELECT ma_phu_tung,ten,model_ap_dung,ton_kho,muc_toi_thieu,lead_time_ngay,
         available_at AS cap_nhat_luc
  FROM raw__ton_kho_phu_tung AS x
  WHERE available_at=(SELECT MAX(y.available_at) FROM raw__ton_kho_phu_tung AS y WHERE y.ma_phu_tung=x.ma_phu_tung);
CREATE VIEW api_tinh_trang_xe__maintenance_due AS SELECT * FROM derived__maintenance_due;

CREATE VIEW api_ha_tang_sac__cong_sac_status_log AS
  SELECT port_id,ts,trang_thai FROM raw__cong_sac_status_log;
CREATE VIEW api_ha_tang_sac__phien_sac AS SELECT * FROM raw__phien_sac;
CREATE VIEW api_ha_tang_sac__summary_tram_theo_gio AS SELECT * FROM derived__summary_tram_theo_gio;
CREATE VIEW api_ha_tang_sac__planning_capacity AS SELECT * FROM planning__charging_capacity;

CREATE VIEW api_nhu_cau_khu_vuc__nhu_cau_theo_gio AS SELECT * FROM raw__nhu_cau_theo_gio;
CREATE VIEW api_nhu_cau_khu_vuc__tai_xe_san_sang AS SELECT * FROM raw__tai_xe_san_sang;
CREATE VIEW api_nhu_cau_khu_vuc__ke_hoach_phan_bo AS SELECT * FROM raw__ke_hoach_phan_bo;
CREATE VIEW api_nhu_cau_khu_vuc__summary_cung_cau_ngay AS SELECT * FROM derived__summary_cung_cau_ngay;

CREATE VIEW api_noti_bot__kpi_snapshot AS SELECT * FROM derived__kpi_snapshot;

CREATE INDEX idx_status_vehicle_ts ON raw__vehicle_status_log(vehicle_id,ts,event_id);
CREATE INDEX idx_snapshot_available ON raw__vehicle_live_snapshot(available_at);
CREATE INDEX idx_work_order_vehicle ON raw__lenh_sua_chua(vehicle_id,available_at);
CREATE INDEX idx_session_arrival ON raw__phien_sac(ts_den);
CREATE INDEX idx_demand_day_hour ON raw__nhu_cau_theo_gio(ngay,gio);
CREATE INDEX idx_station_day_hour ON derived__summary_tram_theo_gio(ngay,gio);
CREATE INDEX idx_kpi_scope_time ON derived__kpi_snapshot(pham_vi,scope_id,ts);
