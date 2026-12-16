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
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SEED = 250929
END = date(2026, 9, 29)
START = END - timedelta(days=395)
HORIZON_DAYS = 92  # future days already stored in raw; the PostgreSQL views release them by the simulated clock
PLAN_DAYS = 7  # planning window of use case 5.2 counted from END
FORECAST_END = END + timedelta(days=HORIZON_DAYS)
PLAN_END = END + timedelta(days=PLAN_DAYS)
DAYS = (END - START).days + 1  # history up to END
TOTAL_DAYS = (FORECAST_END - START).days + 1
FIXED_EVENT_DAYS = {date(2026, 10, 1)}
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


def utc_at(moment: datetime) -> str:
    return (moment - timedelta(hours=7)).strftime("%Y-%m-%d %H:%M:%S")


def local(day: date, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day) + timedelta(hours=hour, minutes=minute)


# KPI snapshots are written at the start of each shift (06:00, 14:00, 22:00 local).
KPI_HOURS = (("sang", 6), ("chieu", 14), ("dem", 22))
ALERT_PREVIOUS = utc(END - timedelta(days=1), 6)
ALERT_CURRENT = utc(END, 6)
READY_STATES = ("SAN_SANG", "DANG_CHAY", "DANG_SAC")


@dataclass(frozen=True)
class Outage:
    """A vehicle is out of service in `state` from `start` until `end` (local time), then SAN_SANG.

    For waiting_charge outages, `charge` = (station, port, begin, finish, session_id, kwh): the vehicle
    queues from `start`, charges from `begin` until `finish` and leaves the station at `end`.
    """
    vehicle: int
    start: datetime
    end: datetime
    state: str
    substate: str | None
    charge: tuple | None = None

    def covers(self, moment: datetime) -> bool:
        return self.start <= moment <= self.end


@dataclass(frozen=True)
class PortFault:
    station: int
    ports: tuple[int, ...]
    start: datetime
    end: datetime

    def overlaps(self, begin: datetime, finish: datetime) -> bool:
        return self.start < finish and self.end > begin


@dataclass(frozen=True)
class DemandShock:
    """Unforecast demand surge and driver shortfall in one region; forecasts stay unchanged."""
    day: date
    region: int
    hours: tuple[int, ...]
    demand_factor: float
    driver_factor: float
    name: str


@dataclass(frozen=True)
class Episode:
    """A scheduled incident with its cross-domain evidence; `expected_rules` is checked by verify."""
    code: str
    title: str
    start: datetime
    end: datetime
    expected_rules: tuple[str, ...]
    outages: tuple[Outage, ...] = ()
    port_faults: tuple[PortFault, ...] = ()
    demand_shocks: tuple[DemandShock, ...] = ()
    workshop: str | None = None
    part: str | None = None
    part_arrives: datetime | None = None
    handover_due: datetime | None = None


def by_vehicle(outages: list[Outage]) -> dict[int, list[Outage]]:
    grouped: dict[int, list[Outage]] = defaultdict(list)
    for outage in outages:
        grouped[outage.vehicle].append(outage)
    for vehicle, items in grouped.items():
        items.sort(key=lambda item: item.start)
        for before, after in zip(items, items[1:]):
            assert before.end < after.start, f"overlapping outages for vehicle {vehicle}"
    return grouped


def day_rng(day: date) -> random.Random:
    # One stream per calendar day: adding or removing days never shifts the data of other days.
    return random.Random(f"{SEED}:{day.isoformat()}")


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


def calendar_row(day: date, event: bool, holiday: bool, weekend: bool, rainy: bool,
                 event_name: str | None = None) -> tuple:
    event = event or event_name is not None
    kind = "su_kien" if event else ("le" if holiday else ("cuoi_tuan" if weekend else "thuong"))
    return (
        day.isoformat(), day.isoweekday(), kind,
        (event_name or "Sự kiện cộng đồng tổng hợp") if event else None, int(rainy),
    )


def daily_data(db: sqlite3.Connection, references: dict[str, list[tuple]], day: date, day_no: int, rng: random.Random) -> None:
    ds = day.isoformat()
    weekend = day.weekday() >= 5
    holiday = (day.month, day.day) in ((1, 1), (4, 30), (5, 1), (9, 2))
    rainy_season = day.month in (5, 6, 7, 8, 9, 10)
    rainy = rng.random() < (.32 if rainy_season else .10)
    event = rng.random() < .035 or day in FIXED_EVENT_DAYS
    shocks = {shock.region: shock for shock in DEMAND_SHOCKS if shock.day == day}
    shock_name = next((shock.name for shock in shocks.values()), None)
    references["raw__calendar"].append(calendar_row(day, event, holiday, weekend, rainy, shock_name))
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
            shock = shocks.get(region)
            if shock and shift == shift_for_hour(shock.hours[0]):
                actual_driver = max(6, round(actual_driver * shock.driver_factor))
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
            if region in shocks and hour in shocks[region].hours:
                requests = round(requests * shocks[region].demand_factor)
            capacity = max(5, driver_by_shift[shift_for_hour(hour)][1] + rng.choice(JITTER) - (1 if rainy else 0))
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
    day_start = local(day)
    next_day = day_start + timedelta(days=1)
    for i in range(400):
        vid = f"TX{i + 1:04}"
        point = f"D{i % 12 + 1:02}"
        port_number = i % 60 + 1
        station_number = (port_number - 1) // 8 + 1
        outages = [o for o in OUTAGES.get(i, ()) if o.start < next_day and o.end >= day_start]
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
            # Random draws happen even when an outage cancels the session, so other vehicles keep their data.
            wait = 8 + rng.choice(JITTER)
            duration = 43 + rng.choice(JITTER)
            window = (local(day, charge_hour), local(day, charge_hour + 1, 10))
            clash = any(o.start <= window[1] and o.end >= window[0] or o.charge for o in outages) or any(
                fault.station == station_number and port_number in fault.ports and fault.overlaps(*window)
                for fault in PORT_FAULTS
            )
            if not clash:
                # Routine arrivals at hh:05: a routine queue never straddles a KPI snapshot (hh:00).
                arrival = utc(day, charge_hour, 5)
                begin = utc(day, charge_hour, 5 + wait)
                finish = utc(day, charge_hour, 5 + wait + duration)
                departure = utc(day, charge_hour, 5 + wait + duration + 10)
                sessions.append((
                    f"S{day_no:03}{i + 1:04}", vid, f"ST{station_number:02}", f"P{port_number:02}",
                    arrival, begin, finish, departure, round(30 + (i % 12) * .8, 1),
                ))
                charging_by_station_hour.setdefault((station_number, charge_hour), []).append(wait)
                state_changes += [
                    (charge_hour, 5, "CHO_SAC", "xep_hang"),
                    (charge_hour, 5 + wait, "DANG_SAC", None),
                    (charge_hour + 1, 0, "SAN_SANG", None),
                ]
        state_changes = [
            change for change in state_changes
            if not any(o.covers(local(day, change[0], change[1])) for o in outages)
        ]
        for o in outages:
            if o.start >= day_start:
                state_changes.append((o.start.hour, o.start.minute, o.state, o.substate))
            if o.charge:
                station, port, begin_at, finish_at, session_id, kwh = o.charge
                if day_start <= begin_at < next_day:
                    state_changes.append((begin_at.hour, begin_at.minute, "DANG_SAC", None))
                if o.start >= day_start:
                    sessions.append((
                        session_id, vid, station, port, utc_at(o.start), utc_at(begin_at),
                        utc_at(finish_at), utc_at(o.end), kwh,
                    ))
                    wait_minutes = int((begin_at - o.start).total_seconds() // 60)
                    charging_by_station_hour.setdefault((int(station[2:]), o.start.hour), []).append(wait_minutes)
            if o.end < next_day:
                state_changes.append((o.end.hour, o.end.minute, "SAN_SANG", None))
        state_changes.sort(key=lambda change: (change[0], change[1]))
        assert len(state_changes) <= 10, (vid, day)
        for n, (hour, minute, state, substate) in enumerate(state_changes):
            ts = utc(day, hour, minute)
            available = utc(day, hour + 2, minute) if day_no % 31 == 0 and i == 0 and n == 0 else ts
            status.append((day_no * 4000 + i * 10 + n + 1, vid, ts, state, substate, point, available))
        base_odo = 12000 + i * 31 + day_no * 150
        for hour in range(24):
            ts = utc(day, hour)
            base_soc = max(11, 83 - ((hour - charge_hour) % 24) * 2.5) if charging else max(12, 75 - hour * 1.8)
            soc = round(min(100, max(0, base_soc + rng.choice(JITTER))), 1)
            available = utc(day, hour + 3) if DAYS - 8 <= day_no < DAYS and i == 2 and hour == 9 else ts
            odo = base_odo + hour * 6 + rng.choice(JITTER)
            if (i, ts) in SNAPSHOT_OVERRIDES:
                soc, odo = SNAPSHOT_OVERRIDES[(i, ts)]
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
        locked = any(
            o.state == "KHOA_PHAP_LY" and o.start.date() - timedelta(days=2) <= day <= o.end.date()
            for o in OUTAGES.get(i, ())
        )
        if (day_no == 0 or day_no % 180 == i % 180) and not locked:  # a locked vehicle renews only when re-inspected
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
        stock = []
        for i in range(30):
            part = f"MP{i + 1:03}"
            on_hand = max(0, 20 + (i * 7 + day_no) % 30 + rng.choice(JITTER))
            if any(first <= day < last for first, last in PART_SHORTAGES.get(part, ())):
                on_hand = 0
            stock.append((part, utc(day, 5), f"Phụ tùng tổng hợp {i + 1:03}", "ALL", on_hand, 10, 5))
        put(db, "raw__ton_kho_phu_tung", stock)
    if day == END - timedelta(days=8):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i + 1:02}", utc(day, 8), "loi", utc(day, 8)) for i in range(16, 19)
        ))
    if day == END - timedelta(days=6):
        put(db, "raw__cong_sac_status_log", (
            (f"P{i + 1:02}", utc(day, 9), "hoat_dong", utc(day, 9)) for i in range(16, 19)
        ))
    for fault in PORT_FAULTS:
        for moment, state in ((fault.start, "loi"), (fault.end, "hoat_dong")):
            if moment.date() == day:
                put(db, "raw__cong_sac_status_log", (
                    (f"P{port:02}", utc_at(moment), state, utc_at(moment)) for port in fault.ports
                ))
    charge_summary = []
    for station in range(1, 9):
        for hour in range(24):
            active = (4 if station == 8 else 8) - (3 if faulty and station == 3 else 0) - sum(
                len(fault.ports) for fault in PORT_FAULTS
                if fault.station == station and fault.overlaps(local(day, hour), local(day, hour + 1))
            )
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

    # Future demand, drivers and calendar come from daily_data (actuals are released by the clock);
    # only the planned charging capacity is a separate plan, covering the whole horizon.
    charging_capacity = []
    for offset in range(1, HORIZON_DAYS + 1):
        ds = (END + timedelta(days=offset)).isoformat()
        for station in range(1, 9):
            for hour in range(24):
                ports = 4 if station == 8 else 8
                charging_capacity.append((f"ST{station:02}", ds, hour, ports, 2, 60))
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


MVP_REPAIR_DONE = local(END, 18)
MVP_PART_ARRIVES = local(END + timedelta(days=17), 12)
MVP_REINSPECTED = local(END + timedelta(days=3), 12)
MVP_REASON = {"dang_sua": "repair", "cho_phu_tung": "waiting_part", "cho_ban_giao": "late_handover"}


def mvp_outages() -> list[Outage]:
    """Use case 5.1: 60 vehicles out at ALERT_PREVIOUS, 100 at ALERT_CURRENT; every vehicle recovers later."""
    two_days_before, day_before = END - timedelta(days=2), END - timedelta(days=1)
    outages = []
    for i in range(300, 330):
        opened = two_days_before if i < 315 else day_before
        outages.append(Outage(i, local(opened, 8), MVP_REPAIR_DONE, "SUA_CHUA", "dang_sua"))
    for i in range(330, 355):
        opened = two_days_before if i < 340 else day_before
        outages.append(Outage(i, local(opened, 8), MVP_PART_ARRIVES, "SUA_CHUA", "cho_phu_tung"))
    for i in range(355, 365):
        opened = two_days_before if i < 360 else day_before
        outages.append(Outage(i, local(opened, 8), MVP_REPAIR_DONE, "SUA_CHUA", "cho_ban_giao"))
    for i in range(365, 375):
        expiry = END - timedelta(days=2 if i < 370 else 1)
        outages.append(Outage(
            i, local(expiry + timedelta(days=1)), MVP_REINSPECTED, "KHOA_PHAP_LY", "het_dang_kiem",
        ))
    for offset, i in enumerate(range(375, 400)):
        kwh = round(28 + offset * .3, 1)
        # Morning before the alert: a long queue at the vehicle's usual station.
        port = i % 60 + 1
        begin = local(day_before, 6, 10 + offset % 11)
        finish = begin + timedelta(minutes=45)
        outages.append(Outage(
            i, local(day_before, 5, 20 + offset % 5), finish + timedelta(minutes=10), "CHO_SAC", "xep_hang",
            (f"ST{(port - 1) // 8 + 1:02}", f"P{port:02}", begin, finish, f"MVP-CP{offset + 1:03}", kwh),
        ))
        # Alert morning: 25 vehicles queue at ST03 while three of its ports are down.
        wait = 40 + offset % 11
        outages.append(Outage(
            i, local(END, 5, offset % 5), local(END, 7, 30 + wait), "CHO_SAC", "xep_hang",
            ("ST03", f"P{17 + offset % 5:02}", local(END, 6, 20 + wait), local(END, 7, 20 + wait),
             f"MVP-CS{offset + 1:03}", kwh),
        ))
    return outages


def mvp_snapshot_overrides() -> dict[tuple[int, str], tuple[float | None, int]]:
    overrides = {}
    for as_of, current in ((ALERT_PREVIOUS, False), (ALERT_CURRENT, True)):
        for i in range(400):
            soc = 12 + i % 7 if incident_reason(i, current) == "waiting_charge" else 35 + i % 50
            if current and i in (301, 302):
                soc = None
            odo = 71_800 + i if current and i < 36 else 71_300 + i * 31
            overrides[(i, as_of)] = (soc, odo)
    return overrides


def vehicle_pool(point: int) -> list[int]:
    """Vehicles of point D{point+1} untouched by use cases 5.1 (TX0301–TX0400) and 5.2 (TX0001–TX0042)."""
    return [i for i in range(48, 300) if i % 12 == point]


def future_episodes() -> list[Episode]:
    """Incidents inside D+1…D+92 so a clock-driven demo meets every alert rule (R01–R08)."""
    def day(month: int, day_of_month: int) -> date:
        return date(2026, month, day_of_month)

    # E1 — three ST05 ports fail overnight; 12 KV02 vehicles queue through the morning snapshot.
    e1_day = day(10, 13)
    working_ports = (34, 36, 38, 39, 40)
    e1_vehicles = vehicle_pool(4)[:3] + vehicle_pool(5)[:6] + vehicle_pool(6)[:3]
    e1_outages = []
    for n, i in enumerate(e1_vehicles):
        begin = local(e1_day, 6, 20) + timedelta(minutes=55 * (n // len(working_ports)))
        finish = begin + timedelta(minutes=45)
        e1_outages.append(Outage(
            i, local(e1_day, 4, 30 + n * 5), finish + timedelta(minutes=10), "CHO_SAC", "xep_hang",
            ("ST05", f"P{working_ports[n % len(working_ports)]:02}", begin, finish, f"E1-CS{n + 1:03}",
             round(30 + n * .5, 1)),
        ))
    e1 = Episode(
        "E1", "Lỗi 3 cổng sạc ST05, xe KV02 xếp hàng đầu ca sáng", local(e1_day, 3), local(e1_day, 10),
        ("R05", "R01"), outages=tuple(e1_outages),
        port_faults=(PortFault(5, (33, 35, 37), local(e1_day, 3), local(e1_day, 10)),),
    )

    # E2 — part MP007 runs out at workshop X01; KV01 vehicles pile up for days, then recover.
    waves = {  # point -> [(entry day, vehicles entering at 08:00)]
        0: [(day(11, 2), 2), (day(11, 3), 5)],
        1: [(day(11, 2), 2), (day(11, 3), 4), (day(11, 4), 3)],  # 6 out (R01) then 9 out (R02)
        2: [(day(11, 2), 2), (day(11, 3), 1)],
        3: [(day(11, 2), 2), (day(11, 3), 1)],
    }
    e2_outages = []
    for point, entries in waves.items():
        pool = iter(vehicle_pool(point))
        for k, entry in enumerate(entry for entry, count in entries for _ in range(count)):
            done = local(day(11, 8), 16) if k % 2 == 0 else local(day(11, 9), 12)
            e2_outages.append(Outage(next(pool), local(entry, 8), done, "SUA_CHUA", "cho_phu_tung"))
    e2 = Episode(
        "E2", "Hết phụ tùng MP007 ở xưởng X01, xe KV01 nằm chờ", local(day(11, 2), 8), local(day(11, 9), 12),
        ("R04", "R01", "R02", "R03"), outages=tuple(e2_outages),
        workshop="X01", part="MP007", part_arrives=local(day(11, 8), 10),
    )

    # E3 — festival evenings in KV03: unforecast demand and missing drivers, worse on day two.
    festival = "Lễ hội tổng hợp Long Biên"
    evening = (17, 18, 19, 20, 21)
    e3 = Episode(
        "E3", "Lễ hội Long Biên: nhu cầu tối tăng vọt, thiếu tài xế KV03", local(day(11, 20), 14),
        local(day(11, 21), 22), ("R06", "R07"),
        demand_shocks=(
            DemandShock(day(11, 20), 2, evening, 1.35, .8, festival),
            DemandShock(day(11, 21), 2, evening, 1.45, .75, festival),
        ),
    )

    # E4 — four vehicles miss their inspection; D11 also waits for handovers from workshop X03.
    e4_day = day(12, 10)
    locked = [vehicle_pool(1)[-1], vehicle_pool(2)[-1], vehicle_pool(10)[-1], vehicle_pool(10)[-2]]
    late = vehicle_pool(10)[-6:-2]
    e4 = Episode(
        "E4", "Xe hết hạn đăng kiểm và chậm bàn giao từ xưởng X03", local(e4_day), local(day(12, 12), 12),
        ("R08", "R01"),
        outages=tuple(
            [Outage(i, local(e4_day), local(day(12, 12), 12), "KHOA_PHAP_LY", "het_dang_kiem") for i in locked]
            + [Outage(i, local(e4_day, 8), local(day(12, 11), 18), "SUA_CHUA", "cho_ban_giao") for i in late]
        ),
        workshop="X03", handover_due=local(e4_day, 18),
    )
    return [e1, e2, e3, e4]


EPISODES = future_episodes()
MVP_OUTAGES = mvp_outages()
OUTAGES = by_vehicle(MVP_OUTAGES + [outage for episode in EPISODES for outage in episode.outages])
PORT_FAULTS = [fault for episode in EPISODES for fault in episode.port_faults]
DEMAND_SHOCKS = [shock for episode in EPISODES for shock in episode.demand_shocks]
SNAPSHOT_OVERRIDES = mvp_snapshot_overrides()
PART_SHORTAGES = defaultdict(list, {"MP001": [(END - timedelta(days=1), MVP_PART_ARRIVES.date())]})
for _episode in EPISODES:
    if _episode.part:
        PART_SHORTAGES[_episode.part].append((_episode.start.date(), _episode.part_arrives.date()))


def inject_episode_evidence(db: sqlite3.Connection, references: dict[str, list[tuple]], episode: Episode) -> None:
    """Work orders, handovers, legal records and stock that let A01 trace the cause of an episode."""
    orders, handovers = [], []
    for outage in episode.outages:
        i = outage.vehicle
        vid = f"TX{i + 1:04}"
        opened, done = utc_at(outage.start), utc_at(outage.end)
        if outage.state == "SUA_CHUA":
            part = episode.part if outage.substate == "cho_phu_tung" else None
            expected = utc_at(episode.part_arrives + timedelta(hours=6)) if part else utc_at(episode.handover_due)
            kind = "kiem_tra_2_tuan" if outage.substate == "cho_ban_giao" else "sua_chua"
            head = (vid, kind, episode.workshop, opened)
            wid = f"{episode.code}-WO{i + 1:04}"
            orders += [
                (wid, opened, *head, outage.substate, part, expected, None, episode.title),
                (wid, done, *head, "hoan_thanh", part, expected, done, "Đã hoàn tất"),
            ]
            if outage.substate == "cho_ban_giao":
                handovers.append((
                    f"{episode.code}-HO{i + 1:04}", vid, f"D{i % 12 + 1:02}",
                    shift_for_hour(episode.handover_due.hour), "nhan", utc_at(episode.handover_due), done, 1,
                    "Xe đã xong nhưng chưa bàn giao",
                ))
        elif outage.state == "KHOA_PHAP_LY":
            expiry = outage.start.date() - timedelta(days=1)
            renewed = outage.end.date()
            references["raw__ho_so_phap_ly"] += [
                (vid, utc(expiry), expiry.isoformat(), (expiry + timedelta(days=120)).isoformat(),
                 (expiry + timedelta(days=130)).isoformat(), f"PH{i + 1:04}",
                 (expiry + timedelta(days=135)).isoformat(), 1, 1),
                (vid, done, (renewed + timedelta(days=365)).isoformat(), (expiry + timedelta(days=120)).isoformat(),
                 (expiry + timedelta(days=130)).isoformat(), f"PH{i + 1:04}",
                 (expiry + timedelta(days=135)).isoformat(), 1, 1),
            ]
    put(db, "raw__lenh_sua_chua", orders)
    put(db, "raw__bien_ban_giao_nhan", handovers)
    if episode.part:
        name = f"Phụ tùng tổng hợp {episode.part[2:]}"
        lead = (episode.part_arrives - episode.start).days
        put(db, "raw__ton_kho_phu_tung", [
            (episode.part, utc_at(episode.start), name, "ALL", 0, 10, lead),
            (episode.part, utc_at(episode.part_arrives), name, "ALL", 30, 10, 5),
        ])


def inject_mvp_cases(db: sqlite3.Connection, references: dict[str, list[tuple]]) -> None:
    """Evidence rows of use case 5.1/5.2; vehicle states and sessions come from MVP_OUTAGES in daily_data."""
    orders, handovers = [], []
    for outage in MVP_OUTAGES:
        if outage.state != "SUA_CHUA":
            continue
        i, substate = outage.vehicle, outage.substate
        vid = f"TX{i + 1:04}"
        opened = utc_at(outage.start)
        expected = utc_at(MVP_PART_ARRIVES) if substate == "cho_phu_tung" else utc(END, 18)
        head = (vid, "kiem_tra_2_tuan" if substate == "cho_ban_giao" else "sua_chua", f"X{i % 4 + 1:02}", opened)
        part = "MP001" if substate == "cho_phu_tung" else None
        note = f"Tình huống tổng hợp {MVP_REASON[substate]}"
        wid = f"MVP-WO{i + 1:04}"
        done = utc_at(outage.end)
        orders += [
            (wid, opened, *head, substate, part, expected, None, note),
            (wid, ALERT_CURRENT, *head, substate, part, expected, None, note),
            (wid, done, *head, "hoan_thanh", part, expected, done, "Đã hoàn tất"),
        ]
        if substate == "cho_ban_giao":
            handovers.append((
                f"MVP-HO{i + 1:04}", vid, f"D{i % 12 + 1:02}", "sang", "nhan",
                utc(END, 5), done, 1, "Xe đã xong nhưng chưa bàn giao",
            ))
    put(db, "raw__lenh_sua_chua", orders)
    put(db, "raw__bien_ban_giao_nhan", handovers)

    put(db, "raw__ton_kho_phu_tung", [
        ("MP001", ALERT_CURRENT, "Phụ tùng tổng hợp 001", "ALL", 0, 10, 17),
        ("MP001", utc_at(MVP_PART_ARRIVES - timedelta(hours=2)), "Phụ tùng tổng hợp 001", "ALL", 30, 10, 17),
    ])

    for i in range(365, 375):
        expiry = END - timedelta(days=2 if i < 370 else 1)
        references["raw__ho_so_phap_ly"] += [
            (
                f"TX{i + 1:04}", utc(expiry), expiry.isoformat(),
                (END + timedelta(days=330)).isoformat(), (END + timedelta(days=340)).isoformat(),
                f"PH{i + 1:04}", (END + timedelta(days=345)).isoformat(), 1, 1,
            ),
            (
                f"TX{i + 1:04}", utc_at(MVP_REINSPECTED), (MVP_REINSPECTED.date() + timedelta(days=365)).isoformat(),
                (END + timedelta(days=330)).isoformat(), (END + timedelta(days=340)).isoformat(),
                f"PH{i + 1:04}", (END + timedelta(days=345)).isoformat(), 1, 1,
            ),
        ]
    for i in range(36, 42):
        references["raw__ho_so_phap_ly"].append((
            f"TX{i + 1:04}", ALERT_CURRENT, (END + timedelta(days=3)).isoformat(),
            (END + timedelta(days=330)).isoformat(), (END + timedelta(days=340)).isoformat(),
            f"PH{i + 1:04}", (END + timedelta(days=345)).isoformat(), 1, 1,
        ))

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


KPI_NAMES = (
    "ty_le_san_sang", "so_xe_san_sang", "so_xe_sua_chua", "so_xe_cho_phu_tung",
    "so_xe_bao_duong", "so_xe_cho_sac", "so_xe_khoa_phap_ly", "ty_le_dap_ung_nhu_cau",
)


def build_kpi_snapshots(db: sqlite3.Connection) -> None:
    """KPI job at 06:00/14:00/22:00 local: fleet states at the snapshot, service level of the shift just ended."""
    points = [f"D{p + 1:02}" for p in range(12)]
    scopes = [("diem", point, [point]) for point in points] + [
        ("khu_vuc", f"KV{r + 1:02}", points[r * 4:r * 4 + 4]) for r in range(3)
    ]
    vehicles_by_point = defaultdict(list)
    for i in range(400):
        vehicles_by_point[f"D{i % 12 + 1:02}"].append(f"TX{i + 1:04}")
    supply = {
        (point, day, shift): (served, failed)
        for point, day, shift, served, failed in db.execute(
            "SELECT diem_id,ngay,ca,so_chuyen,so_yeu_cau_that_bai FROM derived__summary_cung_cau_ngay"
        )
    }
    state = {vehicle: ("SAN_SANG", None) for members in vehicles_by_point.values() for vehicle in members}
    events = db.execute(
        "SELECT ts,vehicle_id,trang_thai,trang_thai_con FROM raw__vehicle_status_log ORDER BY ts,event_id"
    )
    pending = next(events, None)
    rows = []
    for day_no in range(TOTAL_DAYS):
        day = START + timedelta(days=day_no)
        for shift, hour in KPI_HOURS:
            ts = utc(day, hour)
            while pending is not None and pending[0] <= ts:
                state[pending[1]] = (pending[2], pending[3])
                pending = next(events, None)
            ended = {"sang": (day - timedelta(days=1), "dem"), "chieu": (day, "sang"), "dem": (day, "chieu")}[shift]
            for scope_type, scope_id, members in scopes:
                current = [state[vehicle] for point in members for vehicle in vehicles_by_point[point]]
                count = Counter(value[0] for value in current)
                ready = sum(count[name] for name in READY_STATES)
                values = {
                    "ty_le_san_sang": round(100 * ready / len(current), 2),
                    "so_xe_san_sang": ready,
                    "so_xe_sua_chua": count["SUA_CHUA"],
                    "so_xe_cho_phu_tung": sum(1 for value in current if value == ("SUA_CHUA", "cho_phu_tung")),
                    "so_xe_bao_duong": count["BAO_DUONG"],
                    "so_xe_cho_sac": count["CHO_SAC"],
                    "so_xe_khoa_phap_ly": count["KHOA_PHAP_LY"],
                }
                served_failed = [supply.get((point, ended[0].isoformat(), ended[1])) for point in members]
                if all(served_failed):
                    served = sum(value[0] for value in served_failed)
                    total = served + sum(value[1] for value in served_failed)
                    values["ty_le_dap_ung_nhu_cau"] = round(100 * served / total, 1) if total else 100.0
                rows += [(ts, scope_type, scope_id, shift, kpi, value) for kpi, value in values.items()]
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
    try:
        db.executescript(schema)
        for day_no in range(TOTAL_DAYS):
            day = START + timedelta(days=day_no)
            daily_data(db, references, day, day_no, day_rng(day))
            if day_no % 10 == 9:
                db.commit()
                print(f"{day_no + 1}/{TOTAL_DAYS} days", flush=True)
        planning_data(db, references, random.Random(f"{SEED}:planning"))
        inject_mvp_cases(db, references)
        for episode in EPISODES:
            inject_episode_evidence(db, references, episode)
        db.commit()
        build_kpi_snapshots(db)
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
