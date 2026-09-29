"""Quy tắc nghiệp vụ tất định dùng chung (spec v3 §5): trạng thái xe, KPI sẵn sàng, bảo dưỡng, xưởng, cổng sạc.

Mọi hằng số/tham số quy tắc nằm ở đây và được trả trong `rule_version`/`limitations` của contract. Các giá trị
còn mở (D05, D08) là mặc định kỹ thuật để quan sát hành vi agent, không phải quyết định nghiệp vụ.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fleet_data import Dataset, parse_bool, parse_date, parse_num, parse_ts, vehicles

# §5.1: thứ tự ưu tiên (số nhỏ = ưu tiên cao). CHUA_RO = dữ liệu cũ/mất kết nối (không mặc định là sẵn sàng).
PRIORITY = {"NGUNG_KHAI_THAC": 1, "KHOA_PHAP_LY": 2, "SUA_CHUA": 3, "BAO_DUONG": 4, "CHO_SAC": 5,
            "DANG_SAC": 6, "DIEU_CHUYEN": 7, "SAN_SANG": 8, "DANG_CHAY": 8, "CHUA_RO": 9}
READY_STATES = frozenset({"SAN_SANG", "DANG_CHAY", "DANG_SAC"})
# Trạng thái do telematics/điều phối báo (ưu tiên ≥ 5): cần dữ liệu live còn mới mới tin được.
TELEMATICS_STATES = frozenset({"CHO_SAC", "DANG_SAC", "DIEU_CHUYEN", "SAN_SANG", "DANG_CHAY"})
# D08 (mặc định kỹ thuật): snapshot live cũ hơn ngưỡng này → dữ liệu cũ, trạng thái vận hành CHUA_RO.
STALE_HOURS = 2
# D05 (giả định, trùng sim_tham_so_mo_phong v0.1): km/ngày để ước tính ngày đến hạn theo km.
KM_PER_DAY = {"taxi": 250, "xe_may": 45}
INTERNAL_CHECK_DAYS = 14
VEHICLE_RULE_VERSION = "tinh-trang-xe-v1 (spec v3 §5.1–5.4; stale>2h→CHUA_RO; km/ngày taxi 250, xe_may 45)"


def add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    last = [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31,
            30, 31][month - 1]
    return date(year, month, min(day.day, last))


# --- Trạng thái xe tại một thời điểm ---


@dataclass
class VehicleState:
    vehicle_id: str
    diem_goc: str
    loai_xe: str
    model: str
    state: str
    sub_state: str
    source: str  # log | phap_ly | tai_san | telematics_cu | khong_co_log
    event_ref: str | None
    event_ts: datetime | None
    live_ts: datetime | None
    soc_pct: float | None
    odo_km: float | None
    diem_gan_nhat: str | None
    stale: bool
    soc_missing: bool
    inconsistent: str | None

    @property
    def ready(self) -> bool:
        return self.state in READY_STATES

    @property
    def excluded(self) -> bool:
        return self.state == "NGUNG_KHAI_THAC"


def legal_locks(ds: Dataset, vehicle: dict[str, str], day: date) -> list[tuple[str, date]]:
    """Khóa pháp lý tại ngày `day` (rules_phap_ly §4): (trạng thái con, hạn đã qua)."""
    record = next((row for row in ds.rows("ho_so_phap_ly") if row["vehicle_id"] == vehicle["vehicle_id"]), None)
    if record is None:
        return []
    locks = []
    checks = [("het_dang_kiem", "han_dang_kiem"), ("het_bao_hiem", "han_bh_tnds")]
    if vehicle["loai_xe"] == "taxi":
        checks.append(("het_phu_hieu", "han_phu_hieu"))
    for sub_state, column in checks:
        deadline = parse_date(record.get(column, ""))
        if deadline is not None and deadline < day:
            locks.append((sub_state, deadline))
    return locks


def legal_record(ds: Dataset, vehicle_id: str) -> dict[str, str] | None:
    return ds.cached("legal", lambda: {row["vehicle_id"]: row for row in ds.rows("ho_so_phap_ly")}).get(vehicle_id)


def _events_by_vehicle(ds: Dataset) -> dict[str, list[tuple[datetime, dict[str, str]]]]:
    def build():
        grouped: dict[str, list] = {}
        for row in ds.rows("vehicle_status_log"):
            grouped.setdefault(row["vehicle_id"], []).append((parse_ts(row["ts"]), row))
        for items in grouped.values():
            items.sort(key=lambda item: (item[0], item[1]["event_id"]))
        return grouped
    return ds.cached("events", build)


def _live_by_vehicle(ds: Dataset) -> dict[str, list[tuple[datetime, dict[str, str]]]]:
    def build():
        grouped: dict[str, list] = {}
        for row in ds.rows("vehicle_live_snapshot"):
            grouped.setdefault(row["vehicle_id"], []).append((parse_ts(row["ts"]), row))
        for items in grouped.values():
            items.sort(key=lambda item: item[0])
        return grouped
    return ds.cached("live", build)


def latest_live(ds: Dataset, vehicle_id: str, at: datetime) -> tuple[datetime, dict[str, str]] | None:
    items = [item for item in _live_by_vehicle(ds).get(vehicle_id, []) if item[0] <= at]
    return items[-1] if items else None


def latest_data_ts(ds: Dataset) -> datetime:
    """Mốc dữ liệu mới nhất = đợt snapshot live (telematics) mới nhất; không có live thì log trạng thái."""
    stamps = [ts for items in _live_by_vehicle(ds).values() for ts, _ in items]
    return max(stamps or [ts for items in _events_by_vehicle(ds).values() for ts, _ in items])


def _ready_class(state: str) -> str:
    return "ready" if state in READY_STATES else state


def vehicle_state(ds: Dataset, vehicle_id: str, at: datetime, *, use_telematics: bool = True) -> VehicleState:
    """Trạng thái duy nhất của xe tại `at` (§5.1). `use_telematics=False` = cách job KPI tính (chỉ log + pháp lý)."""
    vehicle = vehicles(ds)[vehicle_id]
    candidates: list[tuple[int, str, str, str, str | None, datetime | None]] = []
    if vehicle.get("trang_thai_tai_san") == "thanh_ly":
        candidates.append((PRIORITY["NGUNG_KHAI_THAC"], "NGUNG_KHAI_THAC", "thanh_ly", "tai_san", None, None))
    for sub_state, deadline in legal_locks(ds, vehicle, at.date()):
        candidates.append((PRIORITY["KHOA_PHAP_LY"], "KHOA_PHAP_LY", sub_state, "phap_ly", f"han={deadline}", None))
    events = [item for item in _events_by_vehicle(ds).get(vehicle_id, []) if item[0] <= at]
    if events:
        ts, event = events[-1]
        state = event["trang_thai"].strip().upper()
        candidates.append((PRIORITY.get(state, 9), state, event.get("trang_thai_con", ""), "log", event["event_id"], ts))
    live = latest_live(ds, vehicle_id, at)
    live_ts, live_row = (live if live else (None, None))
    stale = live_ts is None or (at - live_ts) > timedelta(hours=STALE_HOURS)
    soc = None
    soc_missing = False
    if live_row is not None:
        try:
            soc = parse_num(live_row.get("soc_pct", ""))
        except ValueError:
            soc = None
        soc_missing = soc is None
    odo = parse_num(live_row["odo_km"]) if live_row is not None and live_row.get("odo_km") else None
    if candidates:
        candidates.sort(key=lambda item: item[0])
        _, state, sub_state, source, ref, event_ts = candidates[0]
    else:
        state, sub_state, source, ref, event_ts = "CHUA_RO", "khong_co_log", "khong_co_log", None, None
    inconsistent = None
    if use_telematics:
        if state in TELEMATICS_STATES and stale:
            last = live_ts.strftime("%Y-%m-%d %H:%M") if live_ts else "không có"
            state, sub_state, source = "CHUA_RO", f"du_lieu_cu (live cuối {last})", "telematics_cu"
        elif (live_row is not None and not stale and state in TELEMATICS_STATES
              and (event_ts is None or live_ts >= event_ts)):
            live_state = live_row.get("trang_thai", "").strip().upper()
            if live_state and _ready_class(live_state) != _ready_class(state):
                inconsistent = f"log={state}, live={live_state}"
    return VehicleState(
        vehicle_id=vehicle_id, diem_goc=vehicle["diem_goc_id"], loai_xe=vehicle["loai_xe"], model=vehicle["model"],
        state=state, sub_state=sub_state or "", source=source, event_ref=ref, event_ts=event_ts,
        live_ts=live_ts, soc_pct=soc, odo_km=odo, diem_gan_nhat=live_row.get("diem_id_gan_nhat") if live_row else None,
        stale=bool(stale and use_telematics), soc_missing=soc_missing, inconsistent=inconsistent)


# --- Bảo dưỡng (§5.3) ---


def maintenance_rules(ds: Dataset, model: str) -> list[dict[str, str]]:
    return [row for row in ds.rows("rules_lich_bao_duong") if row["model"] in (model, "ALL")]


def completed_orders(ds: Dataset, vehicle_id: str, kind: str) -> list[date]:
    days = []
    for row in ds.rows("lenh_sua_chua"):
        if row["vehicle_id"] == vehicle_id and row["loai"] == kind and row.get("ts_hoan_thanh"):
            days.append(parse_ts(row["ts_hoan_thanh"]).date())
    return sorted(days)


@dataclass
class DueItem:
    hang_muc: str
    basis: str  # km | thang | noi_bo
    due_date: date
    remaining_km: float | None
    hours: float


def due_items(ds: Dataset, vehicle_id: str, odo_km: float | None, from_day: date,
              km_per_day: dict[str, float] | None = None) -> tuple[list[DueItem], list[str]]:
    """Mốc đến hạn tiếp theo của từng hạng mục (theo km hoặc tháng, mốc nào trước; kiểm tra nội bộ 14 ngày).

    Mốc km = bội số kế tiếp của `chu_ky_km` (xe đã qua mốc cũ coi như đã làm). Mốc tháng = kỷ niệm kế tiếp tính từ
    lệnh `dinh_ky_km` hoàn thành gần nhất, không có thì từ `ngay_khai_thac`. Kiểm tra nội bộ chỉ tính cho xe có lịch sử
    lệnh `kiem_tra_2_tuan`. Trả (hạng mục, ghi chú hạn chế).
    """
    vehicle = vehicles(ds)[vehicle_id]
    per_day = (km_per_day or KM_PER_DAY).get(vehicle["loai_xe"], KM_PER_DAY["taxi"])
    items: list[DueItem] = []
    notes: list[str] = []
    service_days = completed_orders(ds, vehicle_id, "dinh_ky_km")
    anchor = service_days[-1] if service_days else parse_date(vehicle.get("ngay_khai_thac", ""))
    for rule in maintenance_rules(ds, vehicle["model"]):
        hours = parse_num(rule.get("gio_xu_ly", "")) or 0.0
        if rule["loai"] == "kiem_tra_noi_bo":
            checks = completed_orders(ds, vehicle_id, "kiem_tra_2_tuan")
            if not checks:
                notes.append("không có lịch sử kiểm tra nội bộ 14 ngày")
                continue
            items.append(DueItem(rule["hang_muc"], "noi_bo", checks[-1] + timedelta(days=INTERNAL_CHECK_DAYS), None,
                                 hours))
            continue
        candidates: list[tuple[date, str, float | None]] = []
        cycle_km = parse_num(rule.get("chu_ky_km", ""))
        if cycle_km and odo_km is not None:
            next_km = math.floor(odo_km / cycle_km + 1) * cycle_km
            remaining = next_km - odo_km
            candidates.append((from_day + timedelta(days=math.floor(remaining / per_day)), "km", remaining))
        elif cycle_km:
            notes.append("thiếu odometer, không ước tính được mốc km")
        cycle_months = parse_num(rule.get("chu_ky_thang", ""))
        if cycle_months and anchor is not None and cycle_months >= 1:
            step, due = int(cycle_months), anchor
            while due < from_day:
                due = add_months(due, step)
            candidates.append((due, "thang", None))
        if candidates:
            due, basis, remaining = min(candidates, key=lambda item: item[0])
            km_remaining = next((item[2] for item in candidates if item[1] == "km"), None)
            items.append(DueItem(rule["hang_muc"], basis, due, km_remaining, hours))
    return items, notes


# --- Xưởng ---


@dataclass
class OpenOrder:
    wo_id: str
    vehicle_id: str
    xuong_id: str
    loai: str
    trang_thai_con: str
    ma_phu_tung: str
    ts_vao: datetime
    expected_done: date | None


def open_orders(ds: Dataset, at: datetime) -> list[OpenOrder]:
    orders = []
    for row in ds.rows("lenh_sua_chua"):
        entered = parse_ts(row["ts_vao"])
        done = parse_ts(row["ts_hoan_thanh"]) if row.get("ts_hoan_thanh") else None
        if entered > at or (done is not None and done <= at) or row.get("trang_thai_con") == "hoan_thanh":
            continue
        orders.append(OpenOrder(row["wo_id"], row["vehicle_id"], row["xuong_id"], row["loai"],
                                row.get("trang_thai_con", ""), row.get("ma_phu_tung", ""), entered,
                                parse_date(row.get("ngay_du_kien_xong", ""))))
    return sorted(orders, key=lambda order: order.wo_id)


def order_blocks_day(order: OpenOrder, day: date) -> bool:
    """Xe của lệnh mở nằm xưởng từ ngày vào tới hết `ngay_du_kien_xong` (không có ETA → tới hết cửa sổ)."""
    return order.ts_vao.date() <= day and (order.expected_done is None or day <= order.expected_done)


def workshops(ds: Dataset) -> dict[str, dict[str, str]]:
    return ds.cached("workshops", lambda: {row["xuong_id"]: row for row in ds.rows("nang_luc_xuong")})


def workshop_free_slots(ds: Dataset, xuong_id: str, day: date, orders: list[OpenOrder]) -> dict[str, float]:
    """Suất còn nhận/ngày = công suất × (khoang trống / số khoang), làm tròn xuống; khoang bị chiếm bởi lệnh mở."""
    row = workshops(ds)[xuong_id]
    bays = int(parse_num(row["so_khoang"]) or 0)
    capacity = int(parse_num(row["cong_suat_xe_ngay"]) or 0)
    occupied = sum(1 for order in orders if order.xuong_id == xuong_id and order_blocks_day(order, day))
    free_bays = max(0, bays - occupied)
    slots = math.floor(capacity * free_bays / bays) if bays else 0
    return {"so_khoang": bays, "cong_suat_xe_ngay": capacity, "khoang_dang_chiem": occupied, "suat_con_trong": slots}


def shift_overlaps_hours(shift_start: int, open_at: str, close_at: str) -> bool:
    open_hour = int(open_at.split(":")[0]) + int(open_at.split(":")[1]) / 60
    close_hour = int(close_at.split(":")[0]) + int(close_at.split(":")[1]) / 60
    start, end = shift_start, shift_start + 8
    if end <= 24:
        return start < close_hour and end > open_hour
    return start < close_hour or (end - 24) > open_hour


# --- Cổng sạc ---


def port_status(ds: Dataset, port_id: str, at: datetime) -> tuple[str, str, datetime | None]:
    """Trạng thái cổng tại `at` = dòng log gần nhất có ts ≤ at; không có dòng → hoat_dong (quy_dinh_tram §3)."""
    rows = sorted(((parse_ts(row["ts"]), row) for row in ds.rows("cong_sac_status_log") if row["port_id"] == port_id),
                  key=lambda item: item[0])
    current = [item for item in rows if item[0] <= at]
    if not current:
        return "hoat_dong", "", None
    ts, row = current[-1]
    return row["trang_thai"], row.get("ma_loi", ""), ts


def ports_of(ds: Dataset, station_id: str) -> list[dict[str, str]]:
    return [row for row in ds.rows("cong_sac") if row["station_id"] == station_id]


def stations(ds: Dataset) -> dict[str, dict[str, str]]:
    return ds.cached("stations", lambda: {row["station_id"]: row for row in ds.rows("tram_sac")})


def minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60


def percentile(values: list[float], q: float) -> float | None:
    """P-q theo nearest-rank (tất định, không nội suy)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[rank - 1]


def legal_deadline(ds: Dataset, vehicle_id: str, column: str) -> date | None:
    record = legal_record(ds, vehicle_id)
    return parse_date(record.get(column, "")) if record else None


def is_true(value: str) -> bool:
    try:
        return bool(parse_bool(value))
    except ValueError:
        return False
