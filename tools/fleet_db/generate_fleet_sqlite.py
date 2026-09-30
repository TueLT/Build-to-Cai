"""Generate an offline, synthetic fleet SQLite file from fleet_schema.sql.

All timestamp strings are UTC; local dates and shift/hour keys are Hanoi time.
No external packages or services are required.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 250929
ORIGIN = date(2026, 9, 29)
START = ORIGIN - timedelta(days=395)
END = ORIGIN + timedelta(days=92)
DAYS = (END - START).days + 1
MODELS = [("VF e34", 285, 40, "gia_dinh"), ("VF 5 Plus", 300, 34, "gia_dinh"),
          ("Limo Green", 450, 30, "gia_dinh"), ("VF 8", 400, 38, "gia_dinh")]
MODEL_BY_VEHICLE = [MODELS[0][0]] * 160 + [MODELS[1][0]] * 140 + [MODELS[2][0]] * 60 + [MODELS[3][0]] * 40
SHIFTS = (("sang", 6, 14), ("chieu", 14, 22), ("dem", 22, 30))
KPI = ("ty_le_san_sang", "so_xe_cho_phu_tung", "so_xe_cho_sac",
       "ty_le_dap_ung_nhu_cau", "so_xe_khoa_phap_ly")


def utc(day: date, hour=0, minute=0):
    return (datetime(day.year, day.month, day.day) + timedelta(hours=hour - 7, minutes=minute)).strftime("%Y-%m-%d %H:%M:%S")


def put(db, table, rows):
    rows = list(rows)
    if rows:
        db.executemany("INSERT INTO " + table + " VALUES (" + ",".join("?" * len(rows[0])) + ")", rows)


def static_data(db):
    regions = ("Cầu Giấy", "Hà Đông", "Long Biên")
    point_names = ("Dịch Vọng", "Nghĩa Tân", "Mai Dịch", "Yên Hòa",
                   "Văn Quán", "Mộ Lao", "Kiến Hưng", "La Khê",
                   "Ngọc Lâm", "Việt Hưng", "Thạch Bàn", "Sài Đồng")
    geo = []
    for i, name in enumerate(point_names):
        region = i // 4
        geo.append((f"D{i+1:02}", name, f"KV{region+1:02}", regions[region],
                    round(21.05 - region * .015 + (i % 4) * .003, 5),
                    round(105.79 + region * .025 + (i % 4) * .004, 5)))
    put(db, "raw__geo", geo)
    put(db, "raw__thong_so_model", MODELS)
    put(db, "raw__vehicle_master", (
        (f"TX{i+1:04}", "taxi", MODEL_BY_VEHICLE[i], f"D{i%12+1:02}",
         (date(2023 + (i % 3), 4 + i % 8, 1 + i % 20)).isoformat())
        for i in range(400)))
    put(db, "raw__lich_bao_duong", [
        (m, "bao_duong_dinh_ky", "theo_hang", 12000 if m == "VF e34" else 15000, 365, 4, "Kiểm tra và bảo dưỡng định kỳ")
        for m, *_ in MODELS] + [
        ("ALL", "kiem_tra_2_tuan", "kiem_tra_noi_bo", None, 14, 1, "Kiểm tra nội bộ hai tuần"),
        ("ALL", "dang_kiem", "dang_kiem", None, None, 4, "Đăng kiểm định kỳ")])
    put(db, "raw__nang_luc_xuong", (
        (f"X{i+1:02}", f"KV{min(i,2)+1:02}", 7 if i < 3 else 5, 6 if i < 3 else 4,
         "08:00", "18:00", "[1,2,3,4,5,6]") for i in range(4)))
    put(db, "raw__tram_sac", (
        (f"ST{i+1:02}", f"Trạm sạc tổng hợp {i+1:02}", f"KV{i%3+1:02}", "00:00", "24:00")
        for i in range(8)))
    put(db, "raw__cong_sac", (
        (f"P{i+1:02}", f"ST{i//8+1:02}", 120 if i % 3 == 0 else 60)
        for i in range(60)))
    put(db, "raw__ke_hoach_phan_bo", (
        (f"D{i+1:02}", shift, target, max(2, int(target*.7)))
        for i in range(12) for shift, target in (("sang", 24), ("chieu", 26), ("dem", 12))))
    put(db, "raw__he_so_nhu_cau", [
        ("thuong", "tat_ca", 1.0), ("cuoi_tuan", "tat_ca", .9),
        ("le", "tat_ca", 1.15), ("su_kien", "tat_ca", 1.5),
        ("thuong", "07-09", 1.25), ("thuong", "17-20", 1.35)])
    put(db, "sim__sim_clock", [(1, None, SEED, "fleet-sqlite-1", "synthetic-1", utc(ORIGIN, 0))])


def daily_data(db, day: date, day_no: int):
    ds = day.isoformat()
    weekend = day.weekday() >= 5
    event = day.day in (7, 21) or day == ORIGIN + timedelta(days=10)
    holiday = (day.month, day.day) in ((1, 1), (4, 30), (5, 1), (9, 2))
    kind = "su_kien" if event else ("le" if holiday else ("cuoi_tuan" if weekend else "thuong"))
    name = "Sự kiện cộng đồng tổng hợp" if event else None
    put(db, "raw__calendar", [(ds, kind, name)])
    rainy = day.month in (5, 6, 7, 8, 9, 10) and day_no % 9 in (0, 1)
    peak = [3, 2, 2, 2, 3, 5, 10, 17, 18, 13, 9, 10,
            13, 14, 12, 10, 12, 19, 21, 17, 12, 8, 6, 4]
    demand, drivers, supply_summary, charge_summary, kpis = [], [], [], [], []
    for p in range(12):
        point = f"D{p+1:02}"
        region = p // 4
        for shift, begin, finish in SHIFTS:
            registered = (19 if shift == "dem" else 29) + (p % 4)
            absent = 2 + (day_no + p) % 2 + (2 if rainy else 0)
            if day == ORIGIN - timedelta(days=5) and p == 0 and shift == "dem":
                absent += 10
            actual_driver = max(0, registered - absent)
            drivers.append((point, ds, shift, registered, actual_driver))
            supply_summary.append((point, ds, shift, 12 if shift == "dem" else 24,
                                   actual_driver, 0, 0, 0.0))
        for h in range(24):
            base = peak[h] * (1 + (p % 4) * .12)
            if weekend:
                base *= .85 if h < 12 else 1.12
            if holiday:
                base *= 1.15
            forecast = round(base, 1)
            actual_need = int(round(base * (1.28 if rainy else 1) *
                                    (1.55 if event and region == day_no % 3 and h in (19, 20, 21) else 1)))
            capacity = 19 if h < 6 else (27 if h < 22 else 15)
            if day == ORIGIN - timedelta(days=5) and p == 0 and h >= 22:
                capacity = 7
            served = min(actual_need, capacity)
            demand.append((point, ds, h, forecast, served, actual_need-served))
    put(db, "raw__nhu_cau_theo_gio", demand)
    put(db, "raw__tai_xe_san_sang", drivers)

    for p in range(12):
        point = f"D{p+1:02}"
        for shift, begin, finish in SHIFTS:
            hours = [h % 24 for h in range(begin, finish)]
            served = sum(row[4] for row in demand if row[0] == point and row[2] in hours)
            failed = sum(row[5] for row in demand if row[0] == point and row[2] in hours)
            actual_driver = next(row[4] for row in drivers if row[0] == point and row[2] == shift)
            ratio = round(100*served/(served+failed), 1) if served+failed else 100
            supply_summary.append((point, ds, shift, 12 if shift == "dem" else 24,
                                   actual_driver, served, failed, ratio))
    put(db, "derived__summary_cung_cau_ngay", supply_summary[36:])

    status, snapshots, sessions, port_log, works, legal = [], [], [], [], [], []
    for i in range(400):
        vid = f"TX{i+1:04}"
        point = f"D{i%12+1:02}"
        # A vehicle charges every other day; port slots are spread over 24 h.
        charging = (i + day_no) % 2 == 0
        charge_hour = (i // 60) * 3
        state_changes = [(0, "SAN_SANG", None), (6, "DANG_CHAY", None),
                         (14, "SAN_SANG", None), (17, "DANG_CHAY", None),
                         (22, "SAN_SANG", None)]
        if charging:
            state_changes += [(charge_hour, "CHO_SAC", None),
                              (charge_hour, "DANG_SAC", None),
                              (charge_hour+1, "SAN_SANG", None)]
            port = f"P{i%60+1:02}"
            arrival = utc(day, charge_hour, 0)
            begin = utc(day, charge_hour, 10)
            finish = utc(day, charge_hour, 55)
            departure = utc(day, charge_hour+1, 5)
            sessions.append((f"S{day_no:03}{i+1:04}", port, arrival, begin, finish, departure))
        # Event ordering is determined by timestamp, not insertion order.
        for n, (h, state, sub) in enumerate(sorted(state_changes, key=lambda x: (x[0], x[1]))):
            ts = utc(day, h, 10 if state == "DANG_SAC" else 0)
            available = utc(day, h+2, 10) if day_no % 31 == 0 and i == 0 and n == 0 else ts
            status.append((day_no*4000+i*10+n+1, vid, ts, state, sub, point, available))
        base_odo = 12000 + i*31 + day_no*150
        for h in range(24):
            ts = utc(day, h)
            # Realistic range plus explicit missing and late telemetry cases.
            soc = round(max(11, 83 - ((h - charge_hour) % 24)*2.5), 1) if charging else round(max(12, 75 - h*1.8), 1)
            if day_no >= 388 and i == 1 and h == 9:
                soc = None
            available = utc(day, h+3) if day_no >= 388 and i == 2 and h == 9 else ts
            snapshots.append((vid, ts, point, soc, base_odo + h*6, available))
        if day_no % 14 == i % 14:
            start = utc(day, 8)
            wid = f"WO{day_no:03}{i+1:04}"
            workshop = f"X{i%4+1:02}"
            works.extend(((wid, start, vid, "kiem_tra_2_tuan", workshop, start,
                           "dang_sua", None, None, None, "Kiểm tra nội bộ tổng hợp"),
                          (wid, utc(day, 11), vid, "kiem_tra_2_tuan", workshop, start,
                           "hoan_thanh", None, ds, utc(day, 11), "Đã hoàn tất kiểm tra")))
        if day_no == 0 or day_no % 180 == i % 180:
            legal.append((vid, utc(day, 7), (day+timedelta(days=360)).isoformat(),
                          (day+timedelta(days=330)).isoformat(),
                          (day+timedelta(days=345)).isoformat()))
    put(db, "raw__vehicle_status_log", status)
    put(db, "raw__vehicle_live_snapshot", snapshots)
    put(db, "raw__phien_sac", sessions)
    put(db, "raw__lenh_sua_chua", works)
    put(db, "raw__ho_so_phap_ly", legal)

    if day_no == 0 or day_no % 7 == 0:
        put(db, "raw__ton_kho_phu_tung", (
            (f"MP{i+1:03}", utc(day, 5), f"Phụ tùng tổng hợp {i+1:03}",
             max(0, 20 + (i*7+day_no)%30 - (12 if ORIGIN-timedelta(days=20) <= day <= ORIGIN-timedelta(days=10) and i < 5 else 0)),
             17 if ORIGIN-timedelta(days=20) <= day <= ORIGIN-timedelta(days=10) and i < 5 else 5)
            for i in range(30)))
    if day == ORIGIN - timedelta(days=8):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i+1:02}", utc(day, 8), "loi", utc(day, 8)) for i in range(16, 19)))
    if day == ORIGIN - timedelta(days=6):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i+1:02}", utc(day, 9), "hoat_dong", utc(day, 9)) for i in range(16, 19)))

    for station in range(8):
        sid = f"ST{station+1:02}"
        faulty = station == 2 and ORIGIN-timedelta(days=8) <= day < ORIGIN-timedelta(days=6)
        for h in range(24):
            # One missing hourly row models a stale station summary.
            if day == ORIGIN-timedelta(days=3) and station == 7 and h == 14:
                continue
            active = 5 if faulty else (8 if station < 7 else 4)
            occupied = min(active, 2 + (h%8) + (1 if h in (13,14,21,22) else 0))
            charge_summary.append((sid, ds, h, active, round(100*occupied/active, 1),
                                   max(0, occupied-active+1), 8.0 if occupied < active else 17.0))
    put(db, "derived__summary_tram_theo_gio", charge_summary)
    for h, shift in ((6, "dem"), (14, "sang"), (22, "chieu")):
        ts = utc(day, h)
        for scope_type, count in (("diem", 12), ("khu_vuc", 3)):
            for index in range(count):
                scope = f"D{index+1:02}" if scope_type == "diem" else f"KV{index+1:02}"
                region = index//4 if scope_type == "diem" else index
                ratio = 86 - (6 if rainy else 0) - (4 if region == 1 and ORIGIN-timedelta(days=20) <= day <= ORIGIN-timedelta(days=10) else 0)
                values = (ratio, 4 if region == 1 and ORIGIN-timedelta(days=20) <= day <= ORIGIN-timedelta(days=10) else 1,
                          6 if region == 2 and ORIGIN-timedelta(days=8) <= day <= ORIGIN-timedelta(days=6) else 2,
                          85 if rainy else 94, 1 if day >= ORIGIN+timedelta(days=10) and region == 0 else 0)
                for kpi, value in zip(KPI, values):
                    kpis.append((ts, scope_type, scope, shift, kpi, value))
    put(db, "derived__kpi_snapshot", kpis)


def generate(path: Path):
    if path.exists():
        raise SystemExit(f"Output exists: {path}; choose another path or move it first")
    sql = (ROOT / "fleet_schema.sql").read_text(encoding="utf-8-sig")
    schema, indexes = sql.split("CREATE INDEX idx_status_available", 1)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("PRAGMA cache_size=-65536")
    try:
        db.executescript(schema)
        static_data(db)
        db.commit()
        for day_no in range(DAYS):
            day = START + timedelta(days=day_no)
            daily_data(db, day, day_no)
            if day_no % 10 == 9:
                db.commit()
                print(f"{day_no+1}/{DAYS} days", flush=True)
        db.commit()
        db.executescript("CREATE INDEX idx_status_available" + indexes)
        db.execute("ANALYZE")
        db.execute("PRAGMA optimize")
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        print(f"Created {path} ({path.stat().st_size / 1048576:.1f} MiB)")
    except BaseException:
        db.close()
        path.unlink(missing_ok=True)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "green_sm_fleet_mock.sqlite")
    args = parser.parse_args()
    generate(args.output)
