"""`run_scenario` (A01) và ba tool `validate_plan_*` (A02, A03, A04) — spec v3 §4.2, §6.2.

`run_scenario` nhận CHỈ phương án (danh sách hành động), tự đọc mock data theo `scope` + `time_window` (§1.2 nguyên
tắc 5) và trả `ScenarioComparison`. Input chứa trường ngoài schema phương án (số liệu, SoC, odometer...) bị từ chối.
Mô hình mô phỏng là bản đơn giản nhất đọc được từ seed (ghi trong `limitations` và `sim_model`); tham số lấy từ
`orchestrator/sim_tham_so_mo_phong.md`, tiêu chí từ `orchestrator/sim_tieu_chi_danh_gia.csv` (D04, D06, D10).
"""

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from fleet_contracts import envelope, evidence_ref, finalize
from fleet_data import (
    SHIFT_ORDER, SHIFTS, Dataset, demand_factor, geo, iso, parse_date, parse_num, parse_ts, parse_window, resolve_scope,
    round_half_up, shift_hours, vehicles,
)
from fleet_rules import (
    KM_PER_DAY, due_items, latest_data_ts, latest_live, legal_deadline, legal_locks, minutes, open_orders,
    order_blocks_day, port_status, ports_of, shift_overlaps_hours, stations, workshop_free_slots, workshops,
)

ACTIONS = ("bao_duong", "dang_kiem", "dieu_chuyen")
OPTION_KEYS = {"option_id", "ten", "actions"}
ACTION_KEYS = {"vehicle_id", "action", "ngay", "xuong_id", "diem_id"}
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,24}$")
MAX_OPTIONS = 4
MAX_ACTIONS = 40
MAX_INPUT_CHARS = 6000
INSPECTION_HOURS = ("07:00", "17:00")  # đăng kiểm ngoài xưởng: giả định giờ trung tâm đăng kiểm
SCENARIO_RULE_VERSION = "mo-phong-v1 (cung theo điểm×ca×loại xe; xưởng; pháp lý; hàng chờ sạc tỷ lệ theo số xe)"
VALIDATION_RULE_VERSION = "xac-nhan-v1"
VEHICLE_FILE_PREFIX = "tinh_trang_xe/"


class InputRejected(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# --- Tham số và tiêu chí ---


def sim_params(ds: Dataset) -> dict[str, Any]:
    """Đọc `sim_tham_so_mo_phong.md` (khối key: value lồng một cấp, có comment `#`)."""
    def build():
        params: dict[str, Any] = {}
        section = None
        for raw in ds.docs["sim_tham_so_mo_phong"].splitlines():
            line = raw.split("#", 1)[0].rstrip()
            match = re.match(r"^(\s*)([a-z0-9_]+):\s*(.*)$", line)
            if not match:
                continue
            indent, key, value = match.groups()
            value = value.strip().strip('"')
            if not value:
                section = key
                params[key] = {}
                continue
            number = None
            try:
                number = parse_num(value)
            except ValueError:
                pass
            if number is not None and number.is_integer() and "." not in value and "," not in value:
                number = int(number)
            parsed = number if number is not None else value
            if indent and section:
                params[section][key] = parsed
            else:
                section = None
                params[key] = parsed
        return params
    return ds.cached("sim_params", build)


def criteria(ds: Dataset) -> list[dict[str, Any]]:
    rows = []
    for row in ds.rows("sim_tieu_chi_danh_gia"):
        target = row["muc_tieu"].strip()
        match = re.fullmatch(r"(>=|<=|>|<)?\s*([0-9.,]+)", target)
        op, value = (match.group(1) or "=", parse_num(match.group(2))) if match else ("?", None)
        rows.append({"kpi": row["kpi"], "pham_vi": row["pham_vi"], "op": op, "muc_tieu": value,
                     "trong_so": parse_num(row.get("trong_so", "")), "loai": row.get("loai_rang_buoc", "mem")})
    return rows


# --- Parse phương án ---


@dataclass
class Action:
    vehicle_id: str
    action: str
    day: date
    xuong_id: str | None = None
    diem_id: str | None = None


@dataclass
class Option:
    option_id: str
    label: str
    actions: list[Action]
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _json_list(text: str, name: str) -> Any:
    if len(text or "") > MAX_INPUT_CHARS:
        raise InputRejected("input_too_large", f"{name} vượt {MAX_INPUT_CHARS} ký tự")
    try:
        return json.loads(text or "")
    except ValueError as error:
        raise InputRejected("invalid_json", f"{name} không phải JSON hợp lệ: {error.msg}") from None


def _check_keys(item: Any, allowed: set[str], where: str) -> None:
    if not isinstance(item, dict):
        raise InputRejected("invalid_structure", f"{where} phải là object")
    extra = sorted(set(item) - allowed)
    if extra:
        raise InputRejected("business_data_rejected",
                            f"{where} có trường ngoài schema phương án: {', '.join(extra)}. run_scenario tự đọc dữ liệu; "
                            f"chỉ truyền {', '.join(sorted(allowed))}")
    for key, value in item.items():
        if key == "actions":
            continue
        if not isinstance(value, str):
            raise InputRejected("business_data_rejected", f"{where}.{key} phải là chuỗi (mã/ngày), không nhận số liệu")


def parse_actions(raw: Any, where: str) -> list[Action]:
    if not isinstance(raw, list):
        raise InputRejected("invalid_structure", f"{where} phải là danh sách hành động")
    if len(raw) > MAX_ACTIONS:
        raise InputRejected("input_too_large", f"{where} tối đa {MAX_ACTIONS} hành động")
    actions = []
    for index, item in enumerate(raw):
        label = f"{where}[{index}]"
        _check_keys(item, ACTION_KEYS, label)
        for key in ("vehicle_id", "action", "ngay"):
            if not item.get(key):
                raise InputRejected("invalid_structure", f"{label} thiếu {key}")
        if item["action"] not in ACTIONS:
            raise InputRejected("invalid_structure", f"{label}.action phải thuộc {', '.join(ACTIONS)}")
        for key in ("vehicle_id", "xuong_id", "diem_id"):
            if item.get(key) and not ID_RE.match(item[key]):
                raise InputRejected("invalid_structure", f"{label}.{key} không phải mã hợp lệ")
        try:
            day = date.fromisoformat(item["ngay"])
        except ValueError:
            raise InputRejected("invalid_structure", f"{label}.ngay phải là YYYY-MM-DD") from None
        actions.append(Action(item["vehicle_id"].upper(), item["action"], day,
                              (item.get("xuong_id") or "").upper() or None, (item.get("diem_id") or "").upper() or None))
    return actions


def parse_options(text: str) -> list[Option]:
    raw = _json_list(text, "options")
    if isinstance(raw, dict):
        raw = raw.get("options") if set(raw) == {"options"} else [raw]
    if not isinstance(raw, list) or not raw:
        raise InputRejected("invalid_structure", "options phải là danh sách phương án (JSON), ít nhất 1")
    if len(raw) > MAX_OPTIONS:
        raise InputRejected("input_too_large", f"tối đa {MAX_OPTIONS} phương án mỗi lần")
    options, seen = [], set()
    for index, item in enumerate(raw):
        _check_keys(item, OPTION_KEYS, f"options[{index}]")
        option_id = (item.get("option_id") or chr(ord("A") + index)).strip()
        if not ID_RE.match(option_id) or option_id in seen:
            raise InputRejected("invalid_structure", f"options[{index}].option_id trùng hoặc không hợp lệ")
        seen.add(option_id)
        options.append(Option(option_id, (item.get("ten") or "")[:60],
                               parse_actions(item.get("actions", []), f"options[{index}].actions")))
    return options


# --- Mô phỏng ---


@dataclass
class World:
    """Trạng thái nền đọc từ mock (không phụ thuộc phương án)."""

    ds: Dataset
    days: list[date]
    diems: list[str]
    start: datetime
    fleet: dict[str, dict[str, str]]
    orders: list
    km_per_day: dict[str, float]
    home: dict[str, str]


def _world(ds: Dataset, diems: list[str], days: list[date]) -> World:
    params = sim_params(ds)
    km = {key: float(value) for key, value in (params.get("km_ngay_theo_loai_xe") or {}).items()} or dict(KM_PER_DAY)
    start = datetime.combine(days[0], datetime.min.time()).replace(hour=6)
    fleet = {vid: row for vid, row in vehicles(ds).items() if row.get("trang_thai_tai_san") != "thanh_ly"}
    # Trạng thái nền (lệnh xưởng mở, odometer) lấy tại mốc dữ liệu mới nhất.
    return World(ds, days, diems, start, fleet, open_orders(ds, latest_data_ts(ds)), km,
                 {vid: row["diem_goc_id"] for vid, row in fleet.items()})


def _action_shifts(ds: Dataset, action: Action) -> set[str]:
    if action.action == "dieu_chuyen":
        return set()
    if action.action == "bao_duong" and action.xuong_id in workshops(ds):
        row = workshops(ds)[action.xuong_id]
        hours = (row["gio_mo"], row["gio_dong"])
    else:
        hours = INSPECTION_HOURS
    return {shift for shift, start in SHIFTS if shift_overlaps_hours(start, *hours)}


def simulate(world: World, actions: list[Action]) -> dict[str, Any]:
    ds = world.ds
    plan = {(row["diem_id"], row["ca"], row["loai_xe"]): row for row in ds.rows("ke_hoach_phan_bo")}
    home = dict(world.home)
    moves = sorted((a for a in actions if a.action == "dieu_chuyen" and a.diem_id), key=lambda a: a.day)
    busy: dict[tuple[str, date], set[str]] = {}
    for action in actions:
        busy.setdefault((action.vehicle_id, action.day), set()).update(_action_shifts(ds, action))
    inspections = {}
    for action in actions:
        if action.action == "dang_kiem":
            inspections.setdefault(action.vehicle_id, []).append(action.day)

    def available(vid: str, day: date, shift: str) -> bool:
        if any(order.vehicle_id == vid and order_blocks_day(order, day) for order in world.orders):
            return False
        vehicle = world.fleet[vid]
        for sub_state, deadline in legal_locks(ds, vehicle, day):
            if sub_state == "het_dang_kiem" and any(done <= day for done in inspections.get(vid, [])):
                continue
            return False
        return shift not in busy.get((vid, day), set())

    shortage, total_short, below_min, supply_by_area = [], 0, 0, {}
    required_total, served_total = 0, 0
    for day in world.days:
        for vid, target in [(m.vehicle_id, m.diem_id) for m in moves if m.day == day]:
            if vid in home:
                home[vid] = target
        for shift, _ in SHIFTS:
            hours = shift_hours(shift)
            factor, _ = demand_factor(ds, day, hours)
            counts: dict[tuple[str, str], int] = {}
            for vid, diem in home.items():
                if available(vid, day, shift):
                    counts[(diem, world.fleet[vid]["loai_xe"])] = counts.get((diem, world.fleet[vid]["loai_xe"]), 0) + 1
            for diem in sorted(geo(ds)):
                area = geo(ds)[diem]["khu_vuc_id"]
                fleet_here = sum(1 for vid, d in home.items() if d == diem)
                ready_here = sum(counts.get((diem, kind), 0) for kind in ("taxi", "xe_may"))
                supply_by_area.setdefault(area, []).append((ready_here, fleet_here))
                if diem not in world.diems:
                    continue
                for kind in ("taxi", "xe_may"):
                    row = plan.get((diem, shift, kind))
                    if row is None:
                        continue
                    target = math.ceil((parse_num(row["so_xe_muc_tieu"]) or 0) * factor - 1e-9)
                    minimum = int(parse_num(row["so_xe_toi_thieu"]) or 0)
                    have = counts.get((diem, kind), 0)
                    required_total += target
                    served_total += min(have, target)
                    gap = max(0, target - have)
                    total_short += gap
                    if have < minimum:
                        below_min += 1
                    shortage.append({"ngay": day.isoformat(), "ca": shift, "diem_id": diem, "loai_xe": kind,
                                     "co": have, "can": target, "toi_thieu": minimum, "he_so": factor,
                                     "thieu": gap, "duoi_toi_thieu": have < minimum})
    # Xưởng
    overload, total_over, bookings = [], 0, {}
    for action in actions:
        if action.action == "bao_duong" and action.xuong_id:
            bookings[(action.xuong_id, action.day)] = bookings.get((action.xuong_id, action.day), 0) + 1
    for (xid, day), booked in sorted(bookings.items()):
        if xid not in workshops(ds):
            continue
        free = workshop_free_slots(ds, xid, day, world.orders)["suat_con_trong"]
        if booked > free:
            overload.append({"xuong_id": xid, "ngay": day.isoformat(), "dat": booked, "suat_con_trong": free,
                             "vuot": booked - free})
            total_over += booked - free
    readiness = {area: round_half_up(100 * sum(r for r, _ in items) / max(1, sum(f for _, f in items)), 1)
                 for area, items in sorted(supply_by_area.items())}
    return {"cells": shortage, "tong_thieu": total_short, "ca_duoi_toi_thieu": below_min,
            "dap_ung_proxy": round_half_up(100 * served_total / required_total, 1) if required_total else None,
            "overload": overload, "tong_vuot_xuong": total_over, "readiness_by_area": readiness}


def shortage_view(option_sim: dict[str, Any], baseline_sim: dict[str, Any], limit: int = 6) -> list[dict[str, Any]]:
    """Ô thiếu xe, ưu tiên ô do phương án làm tệ hơn baseline (co_baseline > co), rồi ô thiếu nhiều nhất."""
    before = {(i["ngay"], i["ca"], i["diem_id"], i["loai_xe"]): i["co"] for i in baseline_sim["cells"]}
    rows = []
    for item in option_sim["cells"]:
        if item["thieu"] <= 0:
            continue
        co_baseline = before.get((item["ngay"], item["ca"], item["diem_id"], item["loai_xe"]), item["co"])
        rows.append({**item, "co_baseline": co_baseline})
    rows.sort(key=lambda i: (-(i["co_baseline"] - i["co"]), -i["thieu"], not i["duoi_toi_thieu"], i["ngay"],
                             SHIFT_ORDER[i["ca"]], i["diem_id"], i["loai_xe"]))
    return rows[:limit]


def _hard_constraints(world: World, actions: list[Action]) -> dict[str, list[str]]:
    ds, last = world.ds, world.days[-1]
    serviced = {}
    for action in actions:
        if action.action == "bao_duong":
            serviced.setdefault(action.vehicle_id, []).append(action.day)
    inspected = {}
    for action in actions:
        if action.action == "dang_kiem":
            inspected.setdefault(action.vehicle_id, []).append(action.day)
    overdue, legal, internal = [], [], []
    for vid in sorted(world.fleet):
        if world.fleet[vid]["diem_goc_id"] not in world.diems:
            continue
        live = latest_live(ds, vid, latest_data_ts(ds))
        odo = parse_num(live[1]["odo_km"]) if live and live[1].get("odo_km") else None
        items, _ = due_items(ds, vid, odo, world.days[0], world.km_per_day)
        for item in items:
            if item.due_date > last:
                continue
            if any(o.vehicle_id == vid and order_blocks_day(o, item.due_date) for o in world.orders):
                continue  # xe đang nằm xưởng vào ngày đến hạn: không khai thác, bảo dưỡng gộp khi sửa
            covered = any(day <= item.due_date for day in serviced.get(vid, []))
            if not covered:
                (internal if item.basis == "noi_bo" else overdue).append(vid)
        expiry = legal_deadline(ds, vid, "han_dang_kiem")
        if expiry is not None and world.days[0] <= expiry < last:
            if not any(day <= expiry for day in inspected.get(vid, [])):
                legal.append(vid)
    return {"so_xe_qua_han_bao_duong": sorted(set(overdue)),
            "so_xe_het_han_phap_ly_dang_khai_thac": sorted(set(legal)),
            "kiem_tra_noi_bo_qua_han": sorted(set(internal) - set(overdue))}


def _charging_baseline(ds: Dataset) -> dict[str, dict[str, Any]]:
    """Mỗi trạm: chờ trung bình của các phiên ngày gần nhất có phiên, và số cổng ô tô đang hoạt động."""
    base = {}
    for sid, station in sorted(stations(ds).items()):
        sessions = [row for row in ds.rows("phien_sac") if row["station_id"] == sid]
        latest_day = max((parse_ts(row["ts_den"]).date() for row in sessions), default=None)
        waits = [minutes(parse_ts(row["ts_bat_dau"]) - parse_ts(row["ts_den"])) for row in sessions
                 if latest_day and parse_ts(row["ts_den"]).date() == latest_day]
        at = latest_data_ts(ds)
        car_ports = [port for port in ports_of(ds, sid) if port["loai"].startswith("oto")]
        active = sum(1 for port in car_ports if port_status(ds, port["port_id"], at)[0] == "hoat_dong")
        base[sid] = {"khu_vuc_id": station["khu_vuc_id"], "ngay_lich_su": latest_day.isoformat() if latest_day else None,
                     "phut_cho_tb_lich_su": round_half_up(sum(waits) / len(waits), 1) if waits else None,
                     "cong_oto_hoat_dong": active, "cong_oto_tong": len(car_ports)}
    return base


def _charging_forecast(ds: Dataset, base: dict, baseline_sim: dict, option_sim: dict) -> list[dict[str, Any]]:
    forecast = []
    for sid, info in base.items():
        area = info["khu_vuc_id"]
        before, after = baseline_sim["readiness_by_area"].get(area), option_sim["readiness_by_area"].get(area)
        ratio = (after / before) if before else 1.0
        wait = info["phut_cho_tb_lich_su"]
        forecast.append({"station_id": sid, "khu_vuc_id": area, "cong_oto": f"{info['cong_oto_hoat_dong']}/"
                         f"{info['cong_oto_tong']}", "phut_cho_tb_lich_su": wait,
                         "phut_cho_tb_du_bao": None if wait is None else round_half_up(wait * ratio, 1)})
    return forecast


def _attain(op: str, value: float | None, target: float | None) -> float:
    if value is None or target is None:
        return 0.0
    if op in (">=", ">"):
        return min(1.0, value / target) if target else 1.0
    if op in ("<=", "<"):
        return 1.0 if value <= target else (target / value if value else 1.0)
    return 1.0 / (1.0 + max(0.0, value - target))


def _score(ds: Dataset, sim: dict, charging: list[dict], hard: dict) -> tuple[float, dict, list[dict], list[str]]:
    metrics = {"ty_le_dap_ung_nhu_cau": sim["dap_ung_proxy"],
               "ty_le_san_sang": min(sim["readiness_by_area"].values()) if sim["readiness_by_area"] else None,
               "phut_cho_sac_tb": max((item["phut_cho_tb_du_bao"] or 0) for item in charging) if charging else None,
               "so_xe_vuot_nang_luc_xuong": sim["tong_vuot_xuong"],
               "so_xe_qua_han_bao_duong": len(hard["so_xe_qua_han_bao_duong"]),
               "so_xe_het_han_phap_ly_dang_khai_thac": len(hard["so_xe_het_han_phap_ly_dang_khai_thac"])}
    weighted, weights, breakdown, violations, unsupported = 0.0, 0.0, {}, [], []
    for rule in criteria(ds):
        value = metrics.get(rule["kpi"])
        if rule["kpi"] not in metrics:
            unsupported.append(rule["kpi"])
            continue
        if rule["loai"] == "cung":
            ok = value is not None and _attain(rule["op"], value, rule["muc_tieu"]) >= 1.0
            if not ok:
                violations.append({"kpi": rule["kpi"], "gia_tri": value, "muc_tieu": rule["muc_tieu"],
                                   "vehicle_ids": hard.get(rule["kpi"], [])})
            continue
        attained = _attain(rule["op"], value, rule["muc_tieu"])
        weight = rule["trong_so"] or 0.0
        weighted += weight * attained
        weights += weight
        breakdown[rule["kpi"]] = {"gia_tri": value, "muc_tieu": f"{rule['op']}{rule['muc_tieu']}",
                                  "dat": round_half_up(attained, 3), "trong_so": weight}
    return round_half_up(100 * weighted / weights, 1) if weights else 0.0, breakdown, violations, unsupported


def _validate_option(world: World, option: Option) -> None:
    ds = world.ds
    seen = set()
    for action in option.actions:
        key = (action.vehicle_id, action.action, action.day)
        if key in seen:
            option.warnings.append(f"hành động trùng {action.vehicle_id} {action.action} {action.day}, tính một lần")
        seen.add(key)
        if action.vehicle_id not in vehicles(ds):
            option.errors.append({"code": "vehicle_not_found", "vehicle_id": action.vehicle_id})
        if action.day not in world.days:
            option.errors.append({"code": "date_outside_window", "ngay": action.day.isoformat()})
        if action.action == "bao_duong" and action.xuong_id not in workshops(ds):
            option.errors.append({"code": "unknown_workshop", "xuong_id": action.xuong_id or ""})
        if action.action == "dieu_chuyen" and action.diem_id not in geo(ds):
            option.errors.append({"code": "unknown_diem", "diem_id": action.diem_id or ""})
        if action.vehicle_id in vehicles(ds) and any(o.vehicle_id == action.vehicle_id and order_blocks_day(o, action.day)
                                                     for o in world.orders):
            option.warnings.append(f"{action.vehicle_id} đang có lệnh xưởng mở vào {action.day}")
    option.actions = [a for i, a in enumerate(option.actions)
                      if (a.vehicle_id, a.action, a.day) not in {(b.vehicle_id, b.action, b.day)
                                                                  for b in option.actions[:i]}]


def run_scenario(ds: Dataset, scenario_id: str, plan_version: int, scope: str, time_window: str, options: str,
                 sim_params_version: str = "") -> str:
    contract = "ScenarioComparison"
    head = {"scenario_id": scenario_id, "plan_version": plan_version}
    try:
        span = parse_window(time_window)
        parsed = parse_options(options)
    except InputRejected as error:
        payload = envelope(contract, status="NEEDS_INPUT", data_as_of=None, quality_flag="ok",
                           rule_version=SCENARIO_RULE_VERSION, dataset=ds,
                           errors=[{"code": error.code, "message": str(error)}], body=head)
        return finalize(payload)
    except ValueError as error:
        payload = envelope(contract, status="NEEDS_INPUT", data_as_of=None, quality_flag="ok",
                           rule_version=SCENARIO_RULE_VERSION, dataset=ds,
                           errors=[{"code": "invalid_time_window", "message": str(error)}], body=head)
        return finalize(payload)
    days = span.dates()
    if len(days) > 14:
        payload = envelope(contract, status="NEEDS_INPUT", data_as_of=None, quality_flag="ok",
                           rule_version=SCENARIO_RULE_VERSION, dataset=ds,
                           errors=[{"code": "window_too_long", "message": "time_window tối đa 14 ngày"}], body=head)
        return finalize(payload)
    resolved = resolve_scope(ds, scope)
    if not resolved.diems:
        payload = envelope(contract, status="NEEDS_INPUT", data_as_of=None, quality_flag="ok",
                           rule_version=SCENARIO_RULE_VERSION, dataset=ds, errors=resolved.errors, body=head)
        return finalize(payload)
    params = sim_params(ds)
    version = str(params.get("sim_params_version", ""))
    limitations = []
    if sim_params_version and sim_params_version != version:
        limitations.append(f"sim_params_version yêu cầu {sim_params_version} khác bản trong dữ liệu {version}; đã "
                           f"dùng {version}")
    world = _world(ds, resolved.diems, days)
    missing_days = [day.isoformat() for day in days if day not in {parse_date(r["ngay"]) for r in ds.rows("calendar")}]
    if missing_days:
        payload = envelope(contract, status="NEEDS_INPUT", data_as_of=None, quality_flag="partial_missing",
                           rule_version=SCENARIO_RULE_VERSION, dataset=ds,
                           errors=[{"code": "calendar_missing", "message": "calendar thiếu ngày " + ", ".join(missing_days)}],
                           body=head)
        return finalize(payload)
    baseline = simulate(world, [])
    base_charging = _charging_baseline(ds)
    baseline_charging = _charging_forecast(ds, base_charging, baseline, baseline)
    baseline_hard = _hard_constraints(world, [])
    base_score, _, base_violations, unsupported = _score(ds, baseline, baseline_charging, baseline_hard)
    results = []
    for option in parsed:
        _validate_option(world, option)
        if option.errors:
            results.append({"option_id": option.option_id, "ten": option.label, "valid": False,
                            "errors": option.errors[:6], "canh_bao": option.warnings[:4]})
            continue
        sim = simulate(world, option.actions)
        charging = _charging_forecast(ds, base_charging, baseline, sim)
        hard = _hard_constraints(world, option.actions)
        score, breakdown, violations, _ = _score(ds, sim, charging, hard)
        results.append({
            "option_id": option.option_id, "ten": option.label, "valid": True, "feasible": not violations,
            "score": score, "so_hanh_dong": len(option.actions),
            "hard_constraint_violations": violations,
            "thieu_xe": {"tong_thieu_so_voi_can": sim["tong_thieu"], "delta_so_voi_baseline":
                         sim["tong_thieu"] - baseline["tong_thieu"], "so_o_duoi_toi_thieu": sim["ca_duoi_toi_thieu"],
                         "delta_duoi_toi_thieu": sim["ca_duoi_toi_thieu"] - baseline["ca_duoi_toi_thieu"]},
            "shortage_by_diem_ca": shortage_view(sim, baseline),
            "workshop_overload": sim["overload"],
            "charging_queue_forecast": charging,
            "kiem_tra_noi_bo_qua_han": hard["kiem_tra_noi_bo_qua_han"],
            "score_breakdown": breakdown, "canh_bao": option.warnings[:4]})
    ranked = sorted((r for r in results if r["valid"]), key=lambda r: (not r["feasible"], -r["score"], r["option_id"]))
    for rank, item in enumerate(ranked, 1):
        item["rank"] = rank
    recommended = next((r["option_id"] for r in ranked if r["feasible"]), None)
    limitations += [
        "Cung = xe có điểm gốc trong điểm×ca, trừ xe đang trong lệnh xưởng mở (tới hết ngay_du_kien_xong), khóa pháp lý, "
        "và xe có hành động trong ca giao giờ mở cửa xưởng (bao_duong) hoặc 07:00–17:00 (dang_kiem ngoài xưởng)",
        "Cần = ceil(so_xe_muc_tieu × hệ số nhu cầu lớn nhất của ca); tối thiểu = so_xe_toi_thieu (ke_hoach_phan_bo); "
        "dap_ung_proxy = tổng min(có, cần)/tổng cần — chưa tính tài xế",
        "Hàng chờ sạc: chờ trung bình lịch sử của trạm × (tỷ lệ xe khả dụng khu vực phương án/baseline); chưa mô phỏng "
        "SoC từng xe",
        "Hạn bảo dưỡng theo km dùng km_ngay_theo_loai_xe của tham số mô phỏng; bao_duong vào hoặc trước ngày đến hạn "
        "được coi là đáp ứng mọi hạng mục đến hạn của xe (gộp); đăng kiểm chỉ gia hạn khi có hành động dang_kiem",
        "Kiểm tra nội bộ 14 ngày chỉ báo (kiem_tra_noi_bo_qua_han), không tính là ràng buộc cứng (D05)",
    ]
    if unsupported:
        limitations.append("Tiêu chí chưa hỗ trợ trong mô phỏng: " + ", ".join(unsupported))
    status = "OK" if all(r["valid"] for r in results) else "PARTIAL"
    evidence = [evidence_ref("orchestrator/sim_tham_so_mo_phong.md", f"sim_params_version={version}", None),
                evidence_ref("orchestrator/sim_tieu_chi_danh_gia.csv", "tieu_chi", None)]
    payload = envelope(contract, status=status, data_as_of=iso(latest_data_ts(ds)), quality_flag="ok",
                       rule_version=SCENARIO_RULE_VERSION, dataset=ds, limitations=limitations, evidence=evidence, body={
                           **head, "scope": {"input": scope or "ALL", "diem_ids": resolved.diems},
                           "time_window": span.label, "sim_params_version": version,
                           "so_vong_dieu_chinh_toi_da": params.get("so_vong_dieu_chinh_toi_da"),
                           "baseline": {"mo_ta": "không hành động", "score": base_score,
                                        "tong_thieu_so_voi_can": baseline["tong_thieu"],
                                        "so_o_duoi_toi_thieu": baseline["ca_duoi_toi_thieu"],
                                        "hard_constraint_violations": [{"kpi": v["kpi"], "vehicle_ids": v["vehicle_ids"]}
                                                                       for v in base_violations]},
                           "options": results, "recommended_option": recommended,
                           "recommended_basis": "phương án khả thi (không vi phạm ràng buộc cứng) có điểm cao nhất; "
                                                "null nếu không có phương án khả thi"})
    return finalize(payload, ["options[].shortage_by_diem_ca", "options[].charging_queue_forecast",
                              "options[].canh_bao", "options[].workshop_overload"], "giảm số phương án mỗi lần gọi")


# =====================================================================================================
# validate_plan_* (vòng xác nhận): mỗi agent kiểm phần phương án thuộc trục chuyên môn của mình
# =====================================================================================================


def _validation(contract_agent: str, ds: Dataset, plan_id: str, version: int, verdict: str | None,
                reasons: list[dict[str, str]], evidence: list[dict], *, status: str = "OK",
                errors: list[dict] | None = None, limitations: list[str] | None = None, rule_version: str) -> str:
    payload = envelope("PlanValidationResult", status=status, data_as_of=iso(latest_data_ts(ds)), quality_flag="ok",
                       rule_version=rule_version, dataset=ds, limitations=limitations, errors=errors,
                       evidence=evidence, body={"plan_id": plan_id, "version": version, "agent_id": contract_agent,
                                                "verdict": verdict, "reasons": reasons})
    return finalize(payload, ["reasons"], "gửi plan_part nhỏ hơn")


def _verdict(reasons: list[dict[str, str]]) -> str:
    kinds = {reason["muc"] for reason in reasons}
    return "VETO" if "VETO" in kinds else "OK_WITH_NOTE" if kinds else "OK"


def _plan_items(text: str, key: str = "actions") -> list:
    raw = _json_list(text, "plan_part")
    if isinstance(raw, dict):
        raw = raw.get(key, raw.get("items"))
    if not isinstance(raw, list) or not raw:
        raise InputRejected("invalid_structure", f"plan_part phải là danh sách (hoặc object có '{key}')")
    return raw


VEHICLE_VALIDATION_VERSION = VALIDATION_RULE_VERSION + " tinh-trang-xe (lệnh xưởng mở, suất xưởng, hạn km/tháng, hạn đăng kiểm)"


def validate_plan_vehicle(ds: Dataset, plan_id: str, version: int, plan_part: str) -> str:
    agent = "tinh-trang-xe"
    try:
        actions = parse_actions(_plan_items(plan_part), "plan_part")
    except InputRejected as error:
        return _validation(agent, ds, plan_id, version, None, [], [], status="NEEDS_INPUT",
                           errors=[{"code": error.code, "message": str(error)}], rule_version=VEHICLE_VALIDATION_VERSION)
    reasons, evidence = [], []
    at = latest_data_ts(ds)
    orders = open_orders(ds, at)
    bookings: dict[tuple[str, date], int] = {}
    for action in actions:
        if action.action == "bao_duong" and action.xuong_id:
            bookings[(action.xuong_id, action.day)] = bookings.get((action.xuong_id, action.day), 0) + 1
    fleet = vehicles(ds)
    days = sorted({action.day for action in actions})
    for action in actions:
        vid = action.vehicle_id
        if vid not in fleet:
            reasons.append({"muc": "VETO", "vehicle_id": vid, "ly_do": "vehicle_id không tồn tại"})
            continue
        blocking = [o for o in orders if o.vehicle_id == vid and order_blocks_day(o, action.day)]
        if blocking:
            reasons.append({"muc": "VETO", "vehicle_id": vid, "ly_do": f"xe đang ở lệnh {blocking[0].wo_id} "
                            f"({blocking[0].trang_thai_con}) tới {blocking[0].expected_done}"})
            evidence.append(evidence_ref(VEHICLE_FILE_PREFIX + "lenh_sua_chua.csv", blocking[0].wo_id, iso(blocking[0].ts_vao)))
        live = latest_live(ds, vid, at)
        odo = parse_num(live[1]["odo_km"]) if live and live[1].get("odo_km") else None
        items, _ = due_items(ds, vid, odo, at.date())
        if action.action == "bao_duong":
            if action.xuong_id not in workshops(ds):
                reasons.append({"muc": "VETO", "vehicle_id": vid, "ly_do": f"xưởng {action.xuong_id} không tồn tại"})
                continue
            theo_hang = [item for item in items if item.basis != "noi_bo"]
            overdue = [item for item in theo_hang if item.due_date < action.day]
            if overdue:
                first = min(overdue, key=lambda item: item.due_date)
                reasons.append({"muc": "VETO", "vehicle_id": vid, "ly_do": f"bảo dưỡng {action.day} sau ngày đến hạn "
                                f"ước tính {first.due_date} ({first.hang_muc}, theo {first.basis})"})
            elif not [item for item in theo_hang if item.due_date <= action.day + timedelta(days=14)]:
                reasons.append({"muc": "NOTE", "vehicle_id": vid, "ly_do": "chưa đến hạn bảo dưỡng trong 14 ngày sau "
                                "ngày dự kiến (bảo dưỡng sớm)"})
            internal = [item for item in items if item.basis == "noi_bo" and item.due_date < action.day]
            if internal:
                reasons.append({"muc": "NOTE", "vehicle_id": vid, "ly_do": f"kiểm tra nội bộ đến hạn {internal[0].due_date}"
                                " trước ngày dự kiến"})
        if action.action == "dang_kiem":
            expiry = legal_deadline(ds, vid, "han_dang_kiem")
            if expiry is None:
                reasons.append({"muc": "NOTE", "vehicle_id": vid, "ly_do": "xe không có hạn đăng kiểm trong hồ sơ "
                                "(không áp dụng)"})
            elif action.day > expiry:
                reasons.append({"muc": "VETO", "vehicle_id": vid, "ly_do": f"đăng kiểm {action.day} sau hạn {expiry}"})
                evidence.append(evidence_ref(VEHICLE_FILE_PREFIX + "ho_so_phap_ly.csv", vid, None))
    same_vehicle = {}
    for action in actions:
        if action.action in {"bao_duong", "dang_kiem"}:
            same_vehicle.setdefault(action.vehicle_id, set()).add(action.day)
    for vid, dates in sorted(same_vehicle.items()):
        kinds = {a.action for a in actions if a.vehicle_id == vid}
        if {"bao_duong", "dang_kiem"} <= kinds and len(dates) > 1:
            reasons.append({"muc": "NOTE", "vehicle_id": vid, "ly_do": "bảo dưỡng và đăng kiểm khác ngày; xe rời vận "
                            "hành hai lần"})
    for (xid, day), booked in sorted(bookings.items()):
        if xid not in workshops(ds):
            continue
        free = workshop_free_slots(ds, xid, day, orders)
        if booked > free["suat_con_trong"]:
            reasons.append({"muc": "VETO", "xuong_id": xid, "ly_do": f"{day}: đặt {booked} xe, còn "
                            f"{free['suat_con_trong']} suất ({free['khoang_dang_chiem']}/{free['so_khoang']} khoang "
                            "đang có xe)"})
    if days:
        planned = {action.vehicle_id for action in actions}
        missing = []
        for vid in sorted(fleet):
            live = latest_live(ds, vid, at)
            odo = parse_num(live[1]["odo_km"]) if live and live[1].get("odo_km") else None
            items, _ = due_items(ds, vid, odo, at.date())
            if vid in planned or any(o.vehicle_id == vid and order_blocks_day(o, days[-1]) for o in orders):
                continue
            if any(item.basis != "noi_bo" and item.due_date <= days[-1] for item in items):
                missing.append(vid)
        if missing:
            reasons.append({"muc": "NOTE", "ly_do": f"xe đến hạn tới {days[-1]} chưa có trong plan_part: "
                            + ", ".join(missing)})
    return _validation(agent, ds, plan_id, version, _verdict(reasons), reasons, evidence,
                       limitations=["Ngày đến hạn theo km là ước tính (km/ngày giả định D05)",
                                    "Chỉ kiểm phần phương án gửi tới (plan_part), không thấy dữ liệu miền khác"],
                       rule_version=VEHICLE_VALIDATION_VERSION)


CHARGING_VALIDATION_VERSION = (VALIDATION_RULE_VERSION + " ha-tang-sac (VETO: trạm đóng cửa cả ca, hoặc thêm xe vào trạm "
                               "đang nghẽn có ≥30% cổng ô tô lỗi)")
CHARGING_KEYS = {"station_id", "khu_vuc_id", "diem_id", "ngay", "ca", "so_xe_sac_them"}
BOTTLENECK_PORT_DOWN_PCT = 30


def validate_plan_charging(ds: Dataset, plan_id: str, version: int, plan_part: str) -> str:
    agent = "ha-tang-sac"
    try:
        items = _plan_items(plan_part, "items")
        for index, item in enumerate(items):
            if isinstance(item, dict) and ({"vehicle_id", "soc_pct", "soc"} & set(item)):
                raise InputRejected("vehicle_data_rejected", f"plan_part[{index}]: HA_TANG_SAC không nhận danh sách xe "
                                    "hay SoC; gửi tải sạc theo trạm/khu vực × ngày × ca (so_xe_sac_them)")
            if not isinstance(item, dict) or set(item) - CHARGING_KEYS:
                raise InputRejected("invalid_structure", f"plan_part[{index}] chỉ nhận {', '.join(sorted(CHARGING_KEYS))}")
    except InputRejected as error:
        return _validation(agent, ds, plan_id, version, None, [], [], status="NEEDS_INPUT",
                           errors=[{"code": error.code, "message": str(error)}], rule_version=CHARGING_VALIDATION_VERSION)
    reasons, evidence, limitations = [], [], []
    points = geo(ds)
    for item in items:
        target = str(item.get("station_id") or item.get("khu_vuc_id") or item.get("diem_id") or "").upper()
        area = points[target]["khu_vuc_id"] if target in points else target
        chosen = [target] if target in stations(ds) else [sid for sid, row in stations(ds).items() if row["khu_vuc_id"] == area]
        try:
            day = date.fromisoformat(str(item.get("ngay", "")))
        except ValueError:
            reasons.append({"muc": "VETO", "ly_do": f"ngày không hợp lệ: {item.get('ngay')}"})
            continue
        shift = item.get("ca") or ""
        shift_list = [shift] if shift in dict(SHIFTS) else [name for name, _ in SHIFTS]
        extra = item.get("so_xe_sac_them", 0)
        extra = extra if isinstance(extra, (int, float)) else 0
        if not chosen:
            reasons.append({"muc": "VETO", "ly_do": f"không có trạm cho {target}"})
            continue
        for sid in chosen:
            station = stations(ds)[sid]
            car_ports = [p for p in ports_of(ds, sid) if p["loai"].startswith("oto")]
            end = datetime.combine(day, datetime.min.time()) + timedelta(days=1) - timedelta(seconds=1)
            down = [p["port_id"] for p in car_ports if port_status(ds, p["port_id"], min(end, latest_data_ts(ds)))[0] != "hoat_dong"]
            down_pct = 100 * len(down) / len(car_ports) if car_ports else 0
            for name in shift_list:
                start_hour = dict(SHIFTS)[name]
                if not shift_overlaps_hours(start_hour, station["gio_mo"], station["gio_dong"]):
                    reasons.append({"muc": "VETO", "station_id": sid, "ly_do": f"trạm đóng cửa cả ca {name}"})
                    continue
                hours = shift_hours(name)
                history = [row for row in ds.rows("summary_tram_theo_gio")
                           if row["station_id"] == sid and int(row["gio"]) in hours]
                congested = [f"{row['ngay']} {int(row['gio']):02d}h" for row in history
                             if (parse_num(row["ty_le_lap_day"]) or 0) >= 90 and (parse_num(row["so_xe_cho"]) or 0) > 0]
                if congested and extra > 0 and down_pct >= BOTTLENECK_PORT_DOWN_PCT:
                    reasons.append({"muc": "VETO", "station_id": sid, "ly_do": f"thêm {extra} xe vào ca {name} ngày {day}: "
                                    f"trạm đã nghẽn ({', '.join(congested[:3])}) và {len(down)}/{len(car_ports)} cổng "
                                    "ô tô lỗi/bảo trì"})
                elif congested:
                    reasons.append({"muc": "NOTE", "station_id": sid, "ly_do": f"lịch sử nghẽn giờ {', '.join(congested[:3])}"})
                elif down:
                    reasons.append({"muc": "NOTE", "station_id": sid, "ly_do": f"{len(down)}/{len(car_ports)} cổng ô tô "
                                    f"lỗi/bảo trì: {', '.join(down)}"})
                if not history:
                    limitations.append(f"{sid}: không có dữ liệu theo giờ cho ca {name}")
                if not (station["gio_mo"] == "00:00" and station["gio_dong"] in {"23:59", "24:00"}) and name == "dem":
                    reasons.append({"muc": "NOTE", "station_id": sid, "ly_do": f"trạm chỉ mở {station['gio_mo']}–"
                                    f"{station['gio_dong']}, không phục vụ trọn ca đêm"})
            if down:
                evidence.append(evidence_ref("ha_tang_sac/cong_sac_status_log.csv", down[0], None))
    unique = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)
    return _validation(agent, ds, plan_id, version, _verdict(unique), unique, evidence,
                       limitations=list(dict.fromkeys(limitations)) + [
                           "Không nhận và không suy luận SoC; tải sạc thêm do A01 ước tính và gửi"],
                       rule_version=CHARGING_VALIDATION_VERSION)


DEMAND_VALIDATION_VERSION = (VALIDATION_RULE_VERSION + " nhu-cau (VETO: số xe còn lại < so_xe_toi_thieu; NOTE: < số xe cần "
                             "sau hệ số)")
DEMAND_KEYS = {"diem_id", "ngay", "ca", "loai_xe", "so_xe_rut", "so_xe_con_lai"}


def validate_plan_demand(ds: Dataset, plan_id: str, version: int, plan_part: str) -> str:
    agent = "nhu-cau-khu-vuc"
    try:
        items = _plan_items(plan_part, "items")
        for index, item in enumerate(items):
            if not isinstance(item, dict) or set(item) - DEMAND_KEYS or not item.get("diem_id") or not item.get("ngay"):
                raise InputRejected("invalid_structure", f"plan_part[{index}] cần diem_id, ngay và chỉ nhận "
                                    f"{', '.join(sorted(DEMAND_KEYS))}")
    except InputRejected as error:
        return _validation(agent, ds, plan_id, version, None, [], [], status="NEEDS_INPUT",
                           errors=[{"code": error.code, "message": str(error)}], rule_version=DEMAND_VALIDATION_VERSION)
    plan = {(row["diem_id"], row["ca"], row["loai_xe"]): row for row in ds.rows("ke_hoach_phan_bo")}
    reasons, limitations, evidence = [], [], []
    for item in items:
        diem = str(item["diem_id"]).upper()
        if diem not in geo(ds):
            reasons.append({"muc": "VETO", "diem_id": diem, "ly_do": "điểm không tồn tại"})
            continue
        try:
            day = date.fromisoformat(str(item["ngay"]))
        except ValueError:
            reasons.append({"muc": "VETO", "diem_id": diem, "ly_do": f"ngày không hợp lệ: {item['ngay']}"})
            continue
        shifts = [item["ca"]] if item.get("ca") in dict(SHIFTS) else [name for name, _ in SHIFTS]
        kinds = [item["loai_xe"]] if item.get("loai_xe") in {"taxi", "xe_may"} else ["taxi", "xe_may"]
        withdrawn = item.get("so_xe_rut", 0) if isinstance(item.get("so_xe_rut", 0), (int, float)) else 0
        remaining = item.get("so_xe_con_lai")
        for name in shifts:
            try:
                factor, basis = demand_factor(ds, day, shift_hours(name))
            except ValueError:
                reasons.append({"muc": "NOTE", "diem_id": diem, "ly_do": f"calendar không có {day}; không kiểm được hệ số"})
                continue
            for kind in kinds:
                row = plan.get((diem, name, kind))
                if row is None:
                    continue
                need = math.ceil((parse_num(row["so_xe_muc_tieu"]) or 0) * factor - 1e-9)
                minimum = int(parse_num(row["so_xe_toi_thieu"]) or 0)
                where = f"{diem} {day} ca {name} {kind}"
                if isinstance(remaining, (int, float)):
                    if remaining < minimum:
                        reasons.append({"muc": "VETO", "diem_id": diem, "ly_do": f"{where}: còn {remaining} xe < tối thiểu "
                                        f"{minimum}"})
                    elif remaining < need:
                        reasons.append({"muc": "NOTE", "diem_id": diem, "ly_do": f"{where}: còn {remaining} xe < cần {need} "
                                        f"(hệ số {factor})"})
                elif withdrawn and factor > 1.0:
                    reasons.append({"muc": "NOTE", "diem_id": diem, "ly_do": f"{where}: rút {withdrawn} xe trong khung "
                                    f"hệ số {factor} ({basis}); gửi so_xe_con_lai để kiểm tối thiểu"})
        ref = evidence_ref("nhu_cau_khu_vuc/ke_hoach_phan_bo.csv", diem, None)
        if ref not in evidence:
            evidence.append(ref)
    limitations.append("Không biết số xe thực có (dữ liệu của TINH_TRANG_XE); kiểm dựa trên so_xe_con_lai do A01 gửi")
    return _validation(agent, ds, plan_id, version, _verdict(reasons), reasons, evidence[:3], limitations=limitations,
                       rule_version=DEMAND_VALIDATION_VERSION)
