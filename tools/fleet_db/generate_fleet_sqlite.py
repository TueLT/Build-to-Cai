"""Generate deterministic synthetic fleet data for MVP use cases 5.1 and 5.2.

Frequently changing records are stored in SQLite. Stable catalogs and rules are
written as CSV files. All data is synthetic; timestamps are UTC while date/hour
columns use Asia/Ho_Chi_Minh.
"""
from __future__ import annotations

import argparse
import csv
import io
import math
import random
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 250929
END = date(2026, 9, 29)
START = END - timedelta(days=395)
FORECAST_END = END + timedelta(days=7)
DAYS = (END - START).days + 1
ALERT_PREVIOUS = None
ALERT_CURRENT = None
MODELS = [
    ("VF e34", "taxi", 5, 42.0, 285, 120, 40, 0.160, "gia_dinh"),
    ("VF 5 Plus", "taxi", 5, 37.2, 300, 120, 34, 0.145, "gia_dinh"),
    ("Limo Green", "taxi", 7, 60.1, 450, 120, 30, 0.175, "gia_dinh"),
    ("VF 8", "taxi", 5, 87.7, 400, 160, 38, 0.210, "gia_dinh"),
]
MODEL_BY_VEHICLE = [MODELS[0][0]] * 160 + [MODELS[1][0]] * 140 + [MODELS[2][0]] * 60 + [MODELS[3][0]] * 40
SHIFTS = (("sang", 6, 14), ("chieu", 14, 22), ("dem", 22, 30))
JITTER = (-3, -2, 0, 2, 3)
CAUSES = ("repair", "waiting_part", "late_handover", "expired_inspection", "waiting_charge")
REFERENCE_COLUMNS = {
    "raw__geo": ("diem_id", "ten_diem", "khu_vuc_id", "ten_khu_vuc", "vung_id", "suc_chua_bai", "lat", "lon"),
    "raw__calendar": ("ngay", "thu", "loai_ngay", "su_kien", "thoi_tiet_xau"),
    "raw__thong_so_model": (
        "model", "loai_xe", "so_cho", "dung_luong_pin_kwh", "tam_hoat_dong_km",
        "cong_suat_sac_toi_da_kw", "phut_sac_10_70", "kwh_per_km", "nguon_thong_so",
    ),
    "raw__vehicle_master": (
        "vehicle_id", "bien_so", "loai_xe", "model", "dich_vu", "nam_sx",
        "diem_goc_id", "ngay_khai_thac", "trang_thai_tai_san",
    ),
    "raw__lich_bao_duong": (
        "model", "hang_muc", "loai", "chu_ky_km", "chu_ky_ngay",
        "gio_xu_ly", "max_defer_days", "mo_ta",
    ),
    "raw__nang_luc_xuong": (
        "xuong_id", "ten", "loai", "khu_vuc_id", "so_khoang",
        "cong_suat_xe_ngay", "gio_mo", "gio_dong", "ngay_lam_viec",
    ),
    "raw__ho_so_phap_ly": (
        "vehicle_id", "available_at", "han_dang_kiem", "han_bh_tnds",
        "han_bh_vat_chat", "so_phu_hieu", "han_phu_hieu",
        "gsht_hoat_dong", "camera_hoat_dong",
    ),
    "raw__tram_sac": (
        "station_id", "ten", "khu_vuc_id", "lat", "lon",
        "don_vi_van_hanh", "gio_mo", "gio_dong",
    ),
    "raw__cong_sac": (
        "port_id", "station_id", "loai", "chuan_ket_noi", "cong_suat_kw",
    ),
    "raw__he_so_nhu_cau": ("loai_ngay", "khung_gio", "he_so", "nguon"),
    "raw__quy_tac_canh_bao": (
        "rule_id", "kpi", "pham_vi", "loai_dieu_kien", "chieu",
        "gia_tri_nguong", "bien_do_toi_thieu", "muc_do", "nhac_lai_sau_ca", "bat",
    ),
    "sim__tham_so_mo_phong": ("tham_so", "gia_tri", "don_vi", "nguon"),
    "sim__tieu_chi_danh_gia": (
        "tieu_chi_id", "ten", "tang", "cach_do", "nguong", "trong_so", "nguon", "criteria_version",
    ),
}


def utc(day: date, hour: int = 0, minute: int = 0) -> str:
    return (datetime(day.year, day.month, day.day) + timedelta(hours=hour - 7, minutes=minute)).strftime("%Y-%m-%d %H:%M:%S")


ALERT_PREVIOUS = utc(END - timedelta(days=1), 6, 5)
ALERT_CURRENT = utc(END, 6, 5)


def put(db: sqlite3.Connection, table: str, rows) -> None:
    rows = list(rows)
    if rows:
        db.executemany("INSERT INTO " + table + " VALUES (" + ",".join("?" * len(rows[0])) + ")", rows)


def reference_data() -> dict[str, list[tuple]]:
    regions = ("Cầu Giấy", "Hà Đông", "Long Biên")
    point_names = (
        "Dịch Vọng", "Nghĩa Tân", "Mai Dịch", "Yên Hòa",
        "Văn Quán", "Mộ Lao", "Kiến Hưng", "La Khê",
        "Ngọc Lâm", "Việt Hưng", "Thạch Bàn", "Sài Đồng",
    )
    geo = []
    for i, name in enumerate(point_names):
        region = i // 4
        geo.append((
            f"D{i + 1:02}", name, f"KV{region + 1:02}", regions[region], "HN",
            40, round(21.05 - region * .015 + (i % 4) * .003, 5),
            round(105.79 + region * .025 + (i % 4) * .004, 5),
        ))
    alert_rules = [
        ("R01", "ty_le_san_sang", "diem", "nguong", "duoi", 85, None, "canh_bao", 3, 1),
        ("R02", "ty_le_san_sang", "diem", "nguong", "duoi", 75, None, "khan", 1, 1),
        ("R03", "ty_le_san_sang", "khu_vuc", "so_voi_tb_7_ngay", "giam_hon", 10, None, "canh_bao", 3, 1),
        ("R04", "so_xe_cho_phu_tung", "khu_vuc", "so_voi_tb_7_ngay", "tang_hon", 50, 3, "canh_bao", 3, 1),
        ("R05", "so_xe_cho_sac", "diem", "so_voi_tb_7_ngay", "tang_hon", 50, 3, "canh_bao", 1, 1),
        ("R06", "ty_le_dap_ung_nhu_cau", "diem", "nguong", "duoi", 90, None, "canh_bao", 3, 1),
        ("R07", "ty_le_dap_ung_nhu_cau", "diem", "nguong", "duoi", 80, None, "khan", 1, 1),
        ("R08", "so_xe_khoa_phap_ly", "khu_vuc", "nguong", "tu", 1, None, "canh_bao", 3, 1),
    ]
    criteria = [
        ("T1", "Không khai thác xe quá hạn pháp lý", "tuyet_doi", "so_xe_vi_pham", 0, None, "tu_dinh_nghia", "v1"),
        ("C1", "Đủ xe tối thiểu theo điểm và ca", "cung", "xe_ca_thieu", 0, None, "tu_dinh_nghia", "v1"),
        ("C2", "Không vượt năng lực xưởng", "cung", "xe_vuot_cong_suat", 0, None, "tu_dinh_nghia", "v1"),
        ("C3", "Không dời quá hạn cho phép", "cung", "ngay_qua_han", 0, None, "tu_dinh_nghia", "v1"),
        ("M1", "Chuyến bị mất ước tính", "mem", "so_chuyen", None, 40, "gia_dinh", "v1"),
        ("M2", "Chờ sạc vượt ngưỡng", "mem", "phut_xe", 20, 20, "gia_dinh", "v1"),
        ("M3", "Độ trễ bảo dưỡng", "mem", "ngay_xe", None, 20, "gia_dinh", "v1"),
        ("M4", "Chi phí điều chuyển", "mem", "km", None, 10, "gia_dinh", "v1"),
        ("M5", "Số lượt vào xưởng", "mem", "luot", None, 10, "gia_dinh", "v1"),
    ]
    return {
        "raw__geo": geo,
        "raw__calendar": [],
        "raw__thong_so_model": MODELS,
        "raw__vehicle_master": [
            (
                f"TX{i + 1:04}", f"29A-{i + 1:05}", "taxi", MODEL_BY_VEHICLE[i],
                "limo" if MODEL_BY_VEHICLE[i] == "Limo Green" else "tieu_chuan",
                2023 + i % 3, f"D{i % 12 + 1:02}",
                date(2023 + i % 3, 4 + i % 8, 1 + i % 20).isoformat(), "dang_su_dung",
            )
            for i in range(400)
        ],
        "raw__lich_bao_duong": [
            (
                model, "bao_duong_dinh_ky", "theo_hang",
                12000 if model == "VF e34" else 15000, 365, 4, 3,
                "Kiểm tra và bảo dưỡng định kỳ",
            )
            for model, *_ in MODELS
        ] + [
            ("ALL", "kiem_tra_2_tuan", "kiem_tra_noi_bo", None, 14, 1, 2, "Kiểm tra nội bộ hai tuần"),
            ("ALL", "dang_kiem", "dang_kiem", None, None, 4, 0, "Đăng kiểm định kỳ"),
        ],
        "raw__nang_luc_xuong": [
            (
                f"X{i + 1:02}", f"Xưởng tổng hợp {i + 1:02}", "noi_bo",
                f"KV{min(i, 2) + 1:02}", 6, 6, "08:00", "18:00", "[1,2,3,4,5,6]",
            )
            for i in range(4)
        ],
        "raw__ho_so_phap_ly": [],
        "raw__tram_sac": [
            (
                f"ST{i + 1:02}", f"Trạm sạc tổng hợp {i + 1:02}", f"KV{i % 3 + 1:02}",
                round(21.04 + i * .004, 5), round(105.80 + i * .006, 5),
                "v_green", "00:00", "24:00",
            )
            for i in range(8)
        ],
        "raw__cong_sac": [
            (
                f"P{i + 1:02}", f"ST{i // 8 + 1:02}", "oto_dc", "CCS2",
                120 if i % 3 == 0 else 60,
            )
            for i in range(60)
        ],
        "raw__he_so_nhu_cau": [
            ("thuong", "cao_diem", 1.20, "gia_dinh"),
            ("thuong", "thap_diem", 0.85, "gia_dinh"),
            ("cuoi_tuan", "cao_diem", 1.10, "gia_dinh"),
            ("cuoi_tuan", "thap_diem", 0.90, "gia_dinh"),
            ("le", "cao_diem", 1.35, "gia_dinh"),
            ("le", "thap_diem", 1.05, "gia_dinh"),
        ],
        "raw__quy_tac_canh_bao": alert_rules,
        "sim__tham_so_mo_phong": [
            ("km_ngay_mac_dinh_taxi", 250, "km", "gia_dinh"),
            ("chuyen_per_xe_gio_taxi", 2, "chuyen", "gia_dinh"),
            ("soc_di_sac_pct", 20, "pct", "gia_dinh"),
            ("soc_muc_tieu_sac_pct", 80, "pct", "gia_dinh"),
            ("toc_do_dieu_chuyen_kmh", 25, "km_h", "gia_dinh"),
            ("buoc_mo_phong_gio", 1, "gio", "tu_dinh_nghia"),
            ("so_vong_dieu_chinh_toi_da", 3, "vong", "tu_dinh_nghia"),
        ],
        "sim__tieu_chi_danh_gia": criteria,
    }


def write_reference_csvs(references: dict[str, list[tuple]], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, columns in REFERENCE_COLUMNS.items():
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(references[name])
        content = ("\ufeff" + buffer.getvalue()).encode("utf-8")
        target = directory / f"{name}.csv"
        if target.exists() and target.read_bytes() != content:
            raise FileExistsError(f"Existing CSV differs: {target}")
        if not target.exists():
            target.write_bytes(content)


def shift_for_hour(hour: int) -> str:
    if 6 <= hour < 14:
        return "sang"
    if 14 <= hour < 22:
        return "chieu"
    return "dem"


def calendar_row(day: date, event: bool, holiday: bool, weekend: bool, rainy: bool) -> tuple:
    kind = "su_kien" if event else ("le" if holiday else ("cuoi_tuan" if weekend else "thuong"))
    return (
        day.isoformat(), day.isoweekday(), kind,
        "Sự kiện cộng đồng tổng hợp" if event else None, int(rainy),
    )


def daily_data(db: sqlite3.Connection, references: dict[str, list[tuple]], day: date, day_no: int, rng: random.Random) -> None:
    ds = day.isoformat()
    weekend = day.weekday() >= 5
    holiday = (day.month, day.day) in ((1, 1), (4, 30), (5, 1), (9, 2))
    rainy_season = day.month in (5, 6, 7, 8, 9, 10)
    rainy = rng.random() < (.32 if rainy_season else .10)
    event = rng.random() < .035
    references["raw__calendar"].append(calendar_row(day, event, holiday, weekend, rainy))
    seasonality = 1 + .075 * math.sin(2 * math.pi * (day.timetuple().tm_yday - 110) / 365.25)
    day_factor = seasonality * rng.uniform(.96, 1.04) * (rng.uniform(1.07, 1.15) if rainy else 1)
    event_region = rng.randrange(3) if event else None
    peak = [3, 2, 2, 2, 3, 5, 10, 17, 18, 13, 9, 10, 13, 14, 12, 10, 12, 19, 21, 17, 12, 8, 6, 4]

    demand, drivers, supply_summary = [], [], []
    for p in range(12):
        point = f"D{p + 1:02}"
        region = p // 4
        driver_by_shift = {}
        point_rows = []
        for shift, _, _ in SHIFTS:
            registered = (20 if shift == "dem" else 30) + (p % 4)
            absent = rng.choice((1, 2, 3, 4)) + (rng.choice((0, 1, 2)) if rainy else 0)
            actual_driver = max(6, registered - absent + rng.choice(JITTER))
            driver_by_shift[shift] = (registered, actual_driver)
            drivers.append((point, ds, shift, "taxi", registered, actual_driver))
        for hour in range(24):
            base = peak[hour] * (1 + (p % 4) * .12)
            if weekend:
                base *= .85 if hour < 12 else 1.12
            if holiday:
                base *= 1.15
            event_factor = rng.uniform(1.28, 1.48) if event and region == event_region and hour in (18, 19, 20, 21) else 1
            forecast = max(0, round(base * day_factor * event_factor))
            requests = max(0, forecast + rng.choice(JITTER))
            capacity = max(5, driver_by_shift[shift_for_hour(hour)][1] + rng.choice(JITTER) - (1 if rainy else 0))
            if rng.random() < .001:
                capacity = max(4, capacity - rng.randint(5, 10))
            served = min(requests, capacity)
            row = (point, ds, hour, "taxi", forecast, served, requests - served)
            demand.append(row)
            point_rows.append(row)
        for shift, begin, finish in SHIFTS:
            hours = {hour % 24 for hour in range(begin, finish)}
            selected = [row for row in point_rows if row[2] in hours]
            served = sum(row[5] for row in selected)
            failed = sum(row[6] for row in selected)
            total = served + failed
            required = max(math.ceil(row[4] / 2) for row in selected)
            ratio = round(100 * served / total, 1) if total else 100.0
            supply_summary.append((point, ds, shift, required, driver_by_shift[shift][1], served, failed, ratio))
    put(db, "raw__nhu_cau_theo_gio", demand)
    put(db, "raw__tai_xe_san_sang", drivers)
    put(db, "derived__summary_cung_cau_ngay", supply_summary)

    status, snapshots, sessions, works = [], [], [], []
    charging_by_station_hour: dict[tuple[int, int], list[int]] = {}
    faulty = END - timedelta(days=8) <= day < END - timedelta(days=6)
    for i in range(400):
        vid = f"TX{i + 1:04}"
        point = f"D{i % 12 + 1:02}"
        port_number = i % 60 + 1
        station_number = (port_number - 1) // 8 + 1
        charging = (i + day_no) % 2 == 0 and not (faulty and 17 <= port_number <= 19)
        charge_hour = max(0, min(20, (i // 60) * 3 + rng.choice((-1, 0, 1))))
        state_changes = [
            (0, 0, "SAN_SANG", None),
            (6 + rng.choice((-1, 0, 1)), 0, "DANG_CHAY", None),
            (14 + rng.choice((-1, 0, 1)), 0, "SAN_SANG", None),
            (17 + rng.choice((-1, 0, 1)), 0, "DANG_CHAY", None),
            (22 + rng.choice((-1, 0, 1)), 0, "SAN_SANG", None),
        ]
        if charging:
            wait = 8 + rng.choice(JITTER)
            duration = 43 + rng.choice(JITTER)
            arrival = utc(day, charge_hour)
            begin = utc(day, charge_hour, wait)
            finish = utc(day, charge_hour, wait + duration)
            departure = utc(day, charge_hour, wait + duration + 10)
            sessions.append((
                f"S{day_no:03}{i + 1:04}", vid, f"ST{station_number:02}", f"P{port_number:02}",
                arrival, begin, finish, departure, round(30 + (i % 12) * .8, 1),
            ))
            charging_by_station_hour.setdefault((station_number, charge_hour), []).append(wait)
            state_changes += [
                (charge_hour, 0, "CHO_SAC", "xep_hang"),
                (charge_hour, wait, "DANG_SAC", None),
                (charge_hour + 1, 0, "SAN_SANG", None),
            ]
        for n, (hour, minute, state, substate) in enumerate(sorted(state_changes)):
            ts = utc(day, hour, minute)
            available = utc(day, hour + 2, minute) if day_no % 31 == 0 and i == 0 and n == 0 else ts
            status.append((day_no * 4000 + i * 10 + n + 1, vid, ts, state, substate, point, available))
        base_odo = 12000 + i * 31 + day_no * 150
        for hour in range(24):
            ts = utc(day, hour)
            base_soc = max(11, 83 - ((hour - charge_hour) % 24) * 2.5) if charging else max(12, 75 - hour * 1.8)
            soc = round(min(100, max(0, base_soc + rng.choice(JITTER))), 1)
            available = utc(day, hour + 3) if day_no >= DAYS - 8 and i == 2 and hour == 9 else ts
            odo = base_odo + hour * 6 + rng.choice(JITTER)
            snapshots.append((vid, ts, point, soc, odo, available))
        if day_no % 14 == i % 14:
            start = utc(day, 8)
            wid = f"WO{day_no:03}{i + 1:04}"
            workshop = f"X{i % 4 + 1:02}"
            works.extend((
                (
                    wid, start, vid, "kiem_tra_2_tuan", workshop, start, "dang_sua",
                    None, utc(day, 11), None, "Kiểm tra nội bộ tổng hợp",
                ),
                (
                    wid, utc(day, 11), vid, "kiem_tra_2_tuan", workshop, start, "hoan_thanh",
                    None, utc(day, 11), utc(day, 11), "Đã hoàn tất kiểm tra",
                ),
            ))
        if day_no == 0 or day_no % 180 == i % 180:
            references["raw__ho_so_phap_ly"].append((
                vid, utc(day, 7), (day + timedelta(days=360)).isoformat(),
                (day + timedelta(days=330)).isoformat(), (day + timedelta(days=340)).isoformat(),
                f"PH{i + 1:04}", (day + timedelta(days=345)).isoformat(), 1, 1,
            ))
    put(db, "raw__vehicle_status_log", status)
    put(db, "raw__vehicle_live_snapshot", snapshots)
    put(db, "raw__phien_sac", sessions)
    put(db, "raw__lenh_sua_chua", works)

    if day_no == 0 or day_no % 7 == 0:
        put(db, "raw__ton_kho_phu_tung", (
            (
                f"MP{i + 1:03}", utc(day, 5), f"Phụ tùng tổng hợp {i + 1:03}", "ALL",
                max(0, 20 + (i * 7 + day_no) % 30 + rng.choice(JITTER)), 10, 5,
            )
            for i in range(30)
        ))
    if day == END - timedelta(days=8):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i + 1:02}", utc(day, 8), "loi", utc(day, 8)) for i in range(16, 19)
        ))
    if day == END - timedelta(days=6):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i + 1:02}", utc(day, 9), "hoat_dong", utc(day, 9)) for i in range(16, 19)
        ))
    charge_summary = []
    for station in range(1, 9):
        active = (4 if station == 8 else 8) - (3 if faulty and station == 3 else 0)
        for hour in range(24):
            waits = charging_by_station_hour.get((station, hour), [])
            occupied = min(active, len(waits))
            charge_summary.append((
                f"ST{station:02}", ds, hour, active, round(100 * occupied / active, 1),
                max(0, len(waits) - active), round(sum(waits) / len(waits), 1) if waits else None,
            ))
    put(db, "derived__summary_tram_theo_gio", charge_summary)


def planning_data(db: sqlite3.Connection, references: dict[str, list[tuple]], rng: random.Random) -> None:
    allocation = []
    for p in range(12):
        point = f"D{p + 1:02}"
        for shift, _, _ in SHIFTS:
            target = 26 if shift != "dem" else 20
            minimum = 24 if shift != "dem" else 18
            allocation.append((point, shift, "taxi", target, minimum))
    put(db, "raw__ke_hoach_phan_bo", allocation)

    demand, drivers, summaries, charging_capacity = [], [], [], []
    for offset in range(1, (FORECAST_END - END).days + 1):
        day = END + timedelta(days=offset)
        ds = day.isoformat()
        weekend = day.weekday() >= 5
        holiday = (day.month, day.day) in ((1, 1), (4, 30), (5, 1), (9, 2))
        event = day == date(2026, 10, 1)
        references["raw__calendar"].append(calendar_row(day, event, holiday, weekend, False))
        for p in range(12):
            point = f"D{p + 1:02}"
            point_rows = []
            for hour in range(24):
                peak = 48 if 8 <= hour < 12 or 14 <= hour < 18 else 36
                if event and 14 <= hour < 20:
                    peak = 52
                forecast = peak + (p % 3) * 2
                row = (point, ds, hour, "taxi", forecast, None, None)
                demand.append(row)
                point_rows.append(row)
            for shift, begin, finish in SHIFTS:
                hours = {hour % 24 for hour in range(begin, finish)}
                required = max(math.ceil(row[4] / 2) for row in point_rows if row[2] in hours)
                registered = 26 if shift != "dem" else 20
                drivers.append((point, ds, shift, "taxi", registered, None))
                summaries.append((point, ds, shift, required, None, None, None, None))
        for station in range(1, 9):
            for hour in range(24):
                ports = 4 if station == 8 else 8
                charging_capacity.append((f"ST{station:02}", ds, hour, ports, 2, 60))
    put(db, "raw__nhu_cau_theo_gio", demand)
    put(db, "raw__tai_xe_san_sang", drivers)
    put(db, "derived__summary_cung_cau_ngay", summaries)
    put(db, "planning__charging_capacity", charging_capacity)


def incident_reason(index: int, current: bool) -> str | None:
    groups = {
        "repair": set(range(300, 330)) if current else set(range(300, 315)),
        "waiting_part": set(range(330, 355)) if current else set(range(330, 340)),
        "late_handover": set(range(355, 365)) if current else set(range(355, 360)),
        "expired_inspection": set(range(365, 375)) if current else set(range(365, 370)),
        "waiting_charge": set(range(375, 400)),
    }
    for reason, indices in groups.items():
        if index in indices:
            return reason
    return None


def status_for_reason(reason: str | None) -> tuple[str, str | None]:
    return {
        None: ("SAN_SANG", None),
        "repair": ("SUA_CHUA", "dang_sua"),
        "waiting_part": ("SUA_CHUA", "cho_phu_tung"),
        "late_handover": ("SUA_CHUA", "cho_ban_giao"),
        "expired_inspection": ("KHOA_PHAP_LY", "het_dang_kiem"),
        "waiting_charge": ("CHO_SAC", "xep_hang"),
    }[reason]


def inject_mvp_cases(db: sqlite3.Connection, references: dict[str, list[tuple]]) -> None:
    statuses, snapshots, orders, handovers = [], [], [], []
    for i in range(400):
        vid = f"TX{i + 1:04}"
        point = f"D{i % 12 + 1:02}"
        old_reason = incident_reason(i, False)
        new_reason = incident_reason(i, True)
        for seq, (as_of, reason) in enumerate(((ALERT_PREVIOUS, old_reason), (ALERT_CURRENT, new_reason))):
            state, substate = status_for_reason(reason)
            statuses.append((9_000_000 + seq * 1000 + i, vid, as_of, state, substate, point, as_of))
            soc = 12 + i % 7 if reason == "waiting_charge" else 35 + i % 50
            if as_of == ALERT_CURRENT and i in (301, 302):
                soc = None
            odo = 71_800 + i if as_of == ALERT_CURRENT and i < 36 else 71_300 + i * 31
            snapshots.append((vid, as_of, point, soc, odo, as_of))
        if new_reason in ("repair", "waiting_part", "late_handover"):
            opened = utc(END - timedelta(days=2 if old_reason == new_reason else 1), 8)
            expected = utc(END, 18) if new_reason in ("repair", "late_handover") else utc(END + timedelta(days=17), 12)
            orders.append((
                f"MVP-WO{i + 1:04}", ALERT_CURRENT, vid,
                "sua_chua" if new_reason != "late_handover" else "kiem_tra_2_tuan",
                f"X{i % 4 + 1:02}", opened,
                {"repair": "dang_sua", "waiting_part": "cho_phu_tung", "late_handover": "cho_ban_giao"}[new_reason],
                "MP001" if new_reason == "waiting_part" else None,
                expected, None, f"Tình huống tổng hợp {new_reason}",
            ))
        if new_reason == "late_handover":
            handovers.append((
                f"MVP-HO{i + 1:04}", vid, point, "sang", "nhan",
                utc(END, 5), None, 1, "Xe đã xong nhưng chưa bàn giao",
            ))
    put(db, "raw__vehicle_status_log", statuses)
    put(db, "raw__vehicle_live_snapshot", snapshots)
    put(db, "raw__lenh_sua_chua", orders)
    put(db, "raw__bien_ban_giao_nhan", handovers)

    put(db, "raw__ton_kho_phu_tung", [
        ("MP001", ALERT_CURRENT, "Phụ tùng tổng hợp 001", "ALL", 0, 10, 17),
    ])

    for i in range(365, 375):
        expiry = END - timedelta(days=2 if i < 370 else 1)
        references["raw__ho_so_phap_ly"].append((
            f"TX{i + 1:04}", ALERT_CURRENT, expiry.isoformat(),
            (END + timedelta(days=330)).isoformat(), (END + timedelta(days=340)).isoformat(),
            f"PH{i + 1:04}", (END + timedelta(days=345)).isoformat(), 1, 1,
        ))
    for i in range(36, 42):
        references["raw__ho_so_phap_ly"].append((
            f"TX{i + 1:04}", ALERT_CURRENT, (END + timedelta(days=3)).isoformat(),
            (END + timedelta(days=330)).isoformat(), (END + timedelta(days=340)).isoformat(),
            f"PH{i + 1:04}", (END + timedelta(days=345)).isoformat(), 1, 1,
        ))

    sessions = []
    for offset, i in enumerate(range(375, 400)):
        arrival = utc(END, 5, offset % 5)
        wait = 40 + offset % 11
        begin = utc(END, 6, 20 + wait)
        finish = utc(END, 7, 20 + wait)
        leave = utc(END, 7, 30 + wait)
        port = 17 + offset % 5
        sessions.append((
            f"MVP-CS{offset + 1:03}", f"TX{i + 1:04}", "ST03", f"P{port:02}",
            arrival, begin, finish, leave, round(28 + offset * .3, 1),
        ))
    put(db, "raw__phien_sac", sessions)
    put(db, "raw__cong_sac_status_log", [
        (f"P{port:02}", utc(END, 5, 30), "loi", utc(END, 5, 30)) for port in (17, 18, 19)
    ] + [
        (f"P{port:02}", utc(END, 10), "hoat_dong", utc(END, 10)) for port in (17, 18, 19)
    ])
    db.execute(
        """UPDATE derived__summary_tram_theo_gio
           SET so_cong_hoat_dong=5,ty_le_lap_day=100,so_xe_cho=25,phut_cho_tb=45
           WHERE station_id='ST03' AND ngay=? AND gio=6""",
        (END.isoformat(),),
    )

    maintenance = [
        (
            f"TX{i + 1:04}", ALERT_CURRENT, "bao_duong_dinh_ky",
            f"{(END + timedelta(days=3)).isoformat()} 18:00:00",
            f"{(END + timedelta(days=2)).isoformat()} 14:00:00",
            4, f"X{i % 4 + 1:02}", 1,
        )
        for i in range(36)
    ] + [
        (
            f"TX{i + 1:04}", ALERT_CURRENT, "dang_kiem",
            f"{(END + timedelta(days=3)).isoformat()} 18:00:00",
            f"{(END + timedelta(days=3)).isoformat()} 14:00:00",
            4, f"X{i % 4 + 1:02}", 0,
        )
        for i in range(36, 42)
    ]
    put(db, "derived__maintenance_due", maintenance)
    build_kpi_snapshots(db)


def build_kpi_snapshots(db: sqlite3.Connection) -> None:
    rows = []
    for offset in range(7, -1, -1):
        day = END - timedelta(days=offset)
        ts = utc(day, 6, 5)
        if offset == 1:
            current = False
            reason_by_vehicle = {i: incident_reason(i, False) for i in range(400)}
        elif offset == 0:
            current = True
            reason_by_vehicle = {i: incident_reason(i, True) for i in range(400)}
        else:
            current = None
            reason_by_vehicle = {i: ("waiting_part" if i in range(330, 336) else None) for i in range(400)}
        by_point: dict[str, list[str | None]] = defaultdict(list)
        for i, reason in reason_by_vehicle.items():
            by_point[f"D{i % 12 + 1:02}"].append(reason)
        for point, reasons in by_point.items():
            total = len(reasons)
            counts = Counter(reasons)
            available = counts[None]
            values = {
                "ty_le_san_sang": round(100 * available / total, 2),
                "so_xe_san_sang": available,
                "so_xe_sua_chua": counts["repair"] + counts["waiting_part"] + counts["late_handover"],
                "so_xe_cho_phu_tung": counts["waiting_part"],
                "so_xe_bao_duong": 0,
                "so_xe_cho_sac": counts["waiting_charge"],
                "so_xe_khoa_phap_ly": counts["expired_inspection"],
                "ty_le_dap_ung_nhu_cau": 96 if current is not True else 92,
            }
            for kpi, value in values.items():
                rows.append((ts, "diem", point, "sang", kpi, value))
        for region in range(3):
            points = [f"D{i:02}" for i in range(region * 4 + 1, region * 4 + 5)]
            reasons = [reason for point in points for reason in by_point[point]]
            total = len(reasons)
            counts = Counter(reasons)
            available = counts[None]
            values = {
                "ty_le_san_sang": round(100 * available / total, 2),
                "so_xe_san_sang": available,
                "so_xe_sua_chua": counts["repair"] + counts["waiting_part"] + counts["late_handover"],
                "so_xe_cho_phu_tung": counts["waiting_part"],
                "so_xe_bao_duong": 0,
                "so_xe_cho_sac": counts["waiting_charge"],
                "so_xe_khoa_phap_ly": counts["expired_inspection"],
                "ty_le_dap_ung_nhu_cau": 96 if current is not True else 92,
            }
            for kpi, value in values.items():
                rows.append((ts, "khu_vuc", f"KV{region + 1:02}", "sang", kpi, value))
    put(db, "derived__kpi_snapshot", rows)


def generate(path: Path, reference_dir: Path) -> None:
    if path.exists():
        raise SystemExit(f"Output exists: {path}; choose another path or move it first")
    sql = (ROOT / "fleet_schema.sql").read_text(encoding="utf-8-sig")
    schema, indexes = sql.split("CREATE INDEX idx_status_vehicle_ts", 1)
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("PRAGMA cache_size=-65536")
    references = reference_data()
    rng = random.Random(SEED)
    try:
        db.executescript(schema)
        for day_no in range(DAYS):
            daily_data(db, references, START + timedelta(days=day_no), day_no, rng)
            if day_no % 10 == 9:
                db.commit()
                print(f"{day_no + 1}/{DAYS} historical days", flush=True)
        planning_data(db, references, rng)
        inject_mvp_cases(db, references)
        db.commit()
        db.executescript("CREATE INDEX idx_status_vehicle_ts" + indexes)
        db.execute("ANALYZE")
        db.execute("PRAGMA optimize")
        db.commit()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        write_reference_csvs(references, reference_dir)
        print(f"Created {path} ({path.stat().st_size / 1048576:.1f} MiB)")
        print(f"Reference CSV: {reference_dir}")
        print(f"MVP alerts: {ALERT_PREVIOUS} -> {ALERT_CURRENT} UTC")
    except BaseException:
        db.close()
        path.unlink(missing_ok=True)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "green_sm_fleet_mock.sqlite")
    parser.add_argument("--reference-dir", type=Path, default=ROOT / "reference")
    args = parser.parse_args()
    generate(args.output, args.reference_dir)
