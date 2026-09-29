"""Chín tool tất định của MCP server fleet (spec v3 §3.1, contract §6). Không LLM, không ghi dữ liệu.

Mỗi hàm nhận `Dataset` + tham số của tool, trả chuỗi JSON (≤ 7.500 ký tự, `fleet_contracts.finalize`). Lỗi nghiệp vụ (thiếu
dữ liệu, id không tồn tại, tham số sai) nằm trong payload (`status`, `errors`); exception chỉ dành cho lỗi kỹ thuật.
Mỗi tool chỉ đọc folder của agent sở hữu (§7.2), trừ `run_scenario` (đọc nhiều miền để mô phỏng) và các kiểm khóa
tham chiếu được ghi rõ trong `limitations`.
"""

import math
import re
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

from fleet_contracts import envelope, evidence_ref, finalize, worst_quality
from fleet_data import (
    Dataset, calendar, demand_factor, diems_of_area, geo, iso, parse_date, parse_num, parse_ts, parse_window, pct,
    resolve_scope, round_half_up, shift_hours, shift_range, split_pct, vehicles,
)
from fleet_rules import (
    INTERNAL_CHECK_DAYS, PRIORITY, STALE_HOURS, VEHICLE_RULE_VERSION, due_items, is_true, latest_data_ts, latest_live,
    legal_deadline, minutes, open_orders, percentile, port_status, ports_of, stations, vehicle_state,
    workshop_free_slots, workshops,
)

VEHICLE_FILE = "tinh_trang_xe/"
TOP_N_MAX = 25


def _top_n(value: int | None) -> int:
    return max(1, min(int(value or 10), TOP_N_MAX))


def _failed(contract: str, ds: Dataset | None, rule_version: str, message: str, code: str = "invalid_input",
            status: str = "NEEDS_INPUT", body: dict[str, Any] | None = None) -> str:
    payload = envelope(contract, status=status, data_as_of=None, quality_flag="ok", rule_version=rule_version,
                       dataset=ds, errors=[{"code": code, "message": message}], body=body)
    return finalize(payload)


def _parse_at(ds: Dataset, value: str) -> datetime:
    text = (value or "").strip()
    return latest_data_ts(ds) if text in {"", "latest"} else parse_ts(text)


# =====================================================================================================
# 1. evaluate_alert_rules (A05) — chỉ đọc 00_shared/kpi_snapshot + noti_bot/quy_tac_canh_bao
# =====================================================================================================

ALERT_RULE_VERSION = "canh-bao-v1 (quy_tac_canh_bao; cooldown tính lại từ lịch sử kpi_snapshot — D15 mặc định)"


def _kpi_rows(ds: Dataset) -> dict[datetime, list[dict[str, str]]]:
    grouped: dict[datetime, list] = {}
    for row in ds.rows("kpi_snapshot"):
        grouped.setdefault(parse_ts(row["ts"]), []).append(row)
    return dict(sorted(grouped.items()))


def _rule_values(ds: Dataset, rows: list[dict[str, str]], rule: dict[str, str]) -> dict[str, float]:
    """Giá trị KPI theo phạm vi của quy tắc: điểm → giá trị của điểm; khu vực → tổng (số xe) hoặc trung bình (%)."""
    by_diem = {row["diem_id"]: parse_num(row["gia_tri"]) for row in rows if row["kpi"] == rule["kpi"]}
    by_diem = {key: value for key, value in by_diem.items() if value is not None}
    if rule["pham_vi"] == "diem":
        return {f"diem:{key}": value for key, value in sorted(by_diem.items())}
    values = {}
    for area, diems in sorted(diems_of_area(ds).items()):
        present = [by_diem[diem] for diem in diems if diem in by_diem]
        if not present:
            continue
        values[f"khu_vuc:{area}"] = (sum(present) if rule["kpi"].startswith("so_")
                                     else round_half_up(sum(present) / len(present), 1))
    return values


def _condition(rule: dict[str, str], value: float, reference: float | None) -> bool:
    threshold = parse_num(rule["gia_tri_nguong"]) or 0.0
    direction = rule.get("chieu", "").strip()
    if rule["loai_dieu_kien"] == "so_voi_tb_7_ngay":
        return reference is not None and (reference - value) > threshold
    if direction == "duoi":
        return value < threshold
    if direction == "tu":
        return value >= threshold
    if direction == "tren":
        return value > threshold
    return False


def evaluate_alert_rules(ds: Dataset, kpi_snapshot_ts: str) -> str:
    contract = "AlertEvaluation"
    snapshots = _kpi_rows(ds)
    available = [iso(ts) for ts in snapshots]
    if not snapshots:
        return _failed(contract, ds, ALERT_RULE_VERSION, "kpi_snapshot rỗng", code="no_kpi_snapshot",
                       status="PARTIAL")
    try:
        target = max(snapshots) if (kpi_snapshot_ts or "").strip() in {"", "latest"} else parse_ts(kpi_snapshot_ts)
    except ValueError as error:
        return _failed(contract, ds, ALERT_RULE_VERSION, str(error), body={"snapshots_available": available})
    if target not in snapshots:
        return _failed(contract, ds, ALERT_RULE_VERSION, f"không có kpi_snapshot tại {kpi_snapshot_ts}",
                       code="snapshot_not_found", body={"snapshots_available": available})
    rules = [rule for rule in ds.rows("quy_tac_canh_bao") if is_true(rule.get("bat", ""))]
    last_fired: dict[tuple[str, str], datetime] = {}
    alerts, suppressed, not_evaluated, evidence = [], [], {}, []
    limitations: list[str] = []
    for ts, rows in snapshots.items():
        if ts > target:
            break
        for rule in rules:
            values = _rule_values(ds, rows, rule)
            if not values:
                if ts == target:
                    not_evaluated[rule["rule_id"]] = f"kpi_snapshot không có {rule['kpi']} tại mốc này"
                continue
            if rule["loai_dieu_kien"] == "so_voi_tb_7_ngay":
                history = [other for other in snapshots if other < ts and other.time() == ts.time()
                           and (ts - other) <= timedelta(days=7)]
                if len(history) < 7:
                    if ts == target:
                        not_evaluated[rule["rule_id"]] = (f"cần 7 ngày lịch sử cùng giờ, dữ liệu có {len(history)} "
                                                          "ngày; không đánh giá (không đoán)")
                    continue
            for scope, value in values.items():
                reference = None
                if rule["loai_dieu_kien"] == "so_voi_tb_7_ngay":
                    past = [v for other in history for key, v in _rule_values(ds, snapshots[other], rule).items()
                            if key == scope]
                    reference = sum(past) / len(past) if past else None
                if not _condition(rule, value, reference):
                    continue
                key = (rule["rule_id"], scope)
                cooldown = timedelta(minutes=parse_num(rule.get("cooldown_phut", "")) or 0)
                previous = last_fired.get(key)
                blocked = previous is not None and ts - previous < cooldown
                if not blocked:
                    last_fired[key] = ts
                if ts != target:
                    continue
                item = {"rule_id": rule["rule_id"], "scope": scope, "kpi": rule["kpi"], "value": value,
                        "threshold": parse_num(rule["gia_tri_nguong"]), "chieu": rule.get("chieu", ""),
                        "severity": rule.get("muc_do", ""), "role_nhan": rule.get("role_nhan", "")}
                if blocked:
                    suppressed.append({**item, "last_alert_ts": iso(previous),
                                       "cooldown_phut": parse_num(rule.get("cooldown_phut", ""))})
                else:
                    alerts.append(item)
                    evidence.append({"source_file": "00_shared/kpi_snapshot.csv",
                                     "record_id": f"{ts:%Y-%m-%d %H:%M}|{scope}|{rule['kpi']}", "observed_at": iso(ts)})
    if any(rule["pham_vi"] == "khu_vuc" and not rule["kpi"].startswith("so_") for rule in rules):
        limitations.append("KPI tỷ lệ ở phạm vi khu vực = trung bình không trọng số của các điểm (kpi_snapshot chỉ "
                           "có giá trị theo điểm)")
    if not_evaluated:
        limitations.append("Có quy tắc không đánh giá được, xem not_evaluated")
    limitations.append("Chống gửi lặp: cooldown tính lại từ lịch sử kpi_snapshot trong dữ liệu, không dùng lịch sử "
                       "cảnh báo đã gửi thật (D15)")
    status = "PARTIAL" if not_evaluated else "OK"
    payload = envelope(contract, status=status, data_as_of=iso(target),
                       quality_flag="partial_missing" if not_evaluated else "ok", rule_version=ALERT_RULE_VERSION,
                       dataset=ds, limitations=limitations, evidence=evidence, body={
                           "kpi_snapshot_ts": iso(target), "alerts": alerts, "suppressed": suppressed,
                           "not_evaluated": [{"rule_id": key, "reason": value} for key, value in not_evaluated.items()],
                           "rules_enabled": [rule["rule_id"] for rule in rules],
                           "snapshots_available": available})
    return finalize(payload, ["suppressed", "alerts", "snapshots_available"], "đánh giá từng mốc kpi_snapshot_ts")


# =====================================================================================================
# 2. get_vehicle_snapshot (A02)
# =====================================================================================================


def _parse_filter(value: str) -> tuple[str, str]:
    text = (value or "").strip()
    if not text:
        return "", ""
    if text in {"chua_san_sang", "khong_san_sang"}:
        return "chua_san_sang", ""
    match = re.fullmatch(r"(trang_thai|soc_duoi|vehicle_id|loai_xe|xuong_id|loai)\s*[=:]\s*(.+)", text)
    if not match:
        raise ValueError("filter hợp lệ: rỗng, chua_san_sang, trang_thai=<TRẠNG_THÁI>, soc_duoi=<số>, "
                         "vehicle_id=<V001,V002>, loai_xe=taxi|xe_may")
    return match.group(1), match.group(2).strip()


def _vehicle_ids(value: str) -> list[str]:
    return [item.strip().upper() for item in re.split(r"[,;\s]+", value) if item.strip()]


def get_vehicle_snapshot(ds: Dataset, scope: str, at: str = "", filter: str = "", top_n: int = 10) -> str:  # noqa: A002
    contract = "VehicleSnapshot"
    try:
        moment = _parse_at(ds, at)
        kind, argument = _parse_filter(filter)
    except ValueError as error:
        return _failed(contract, ds, VEHICLE_RULE_VERSION, str(error))
    resolved = resolve_scope(ds, scope)
    errors = list(resolved.errors)
    if not resolved.diems:
        return _failed(contract, ds, VEHICLE_RULE_VERSION, "scope không có điểm hợp lệ", code="unknown_scope",
                       body={"scope": scope})
    fleet = vehicles(ds)
    ids = sorted(vid for vid, row in fleet.items() if row["diem_goc_id"] in resolved.diems)
    if kind == "vehicle_id":
        wanted = _vehicle_ids(argument)
        for vid in wanted:
            if vid not in fleet:
                errors.append({"code": "vehicle_not_found", "vehicle_id": vid,
                               "message": f"{vid} không có trong vehicle_master"})
        ids = [vid for vid in ids if vid in wanted]
    if kind == "loai_xe":
        ids = [vid for vid in ids if fleet[vid]["loai_xe"] == argument]
    states = [vehicle_state(ds, vid, moment) for vid in ids]
    if kind == "trang_thai":
        states = [s for s in states if s.state == argument.upper()]
    if kind == "soc_duoi":
        try:
            limit = float(argument)
        except ValueError:
            return _failed(contract, ds, VEHICLE_RULE_VERSION, "soc_duoi phải là số")
        states = [s for s in states if s.soc_pct is not None and s.soc_pct < limit]
    counted = [s for s in states if not s.excluded]
    ready = [s for s in counted if s.ready]
    unknown = [s for s in counted if s.state == "CHUA_RO"]
    not_ready = [s for s in counted if not s.ready]
    groups: dict[tuple[int, str], list[str]] = {}
    for s in not_ready:
        label = s.state + (f"/{s.sub_state}" if s.state in {"SUA_CHUA", "KHOA_PHAP_LY"} and s.sub_state else "")
        if s.state == "CHUA_RO":
            label = "CHUA_RO/du_lieu_cu_hoac_mat_ket_noi"
        groups.setdefault((PRIORITY.get(s.state, 9), label), []).append(s.vehicle_id)
    ordered = sorted(groups.items(), key=lambda item: (item[0][0], -len(item[1]), item[0][1]))
    shares = split_pct([len(members) for _, members in ordered])
    cause = [{"nhom": label, "uu_tien": priority, "so_xe": len(members), "ty_trong_pct": share,
              "vehicle_ids": members} for ((priority, label), members), share in zip(ordered, shares, strict=True)]
    soc_values = [s for s in counted if s.soc_pct is not None]
    buckets = Counter("<30" if s.soc_pct < 30 else "30-49" if s.soc_pct < 50 else "50-79" if s.soc_pct < 80 else ">=80"
                      for s in soc_values)
    soc_missing = [s.vehicle_id for s in counted if s.soc_missing or (s.live_ts is None)]
    stale = [s for s in states if s.stale]
    inconsistent = [s for s in states if s.inconsistent]
    locks = [{"vehicle_id": s.vehicle_id, "trang_thai_con": s.sub_state} for s in states if s.state == "KHOA_PHAP_LY"]
    expiring = []
    for s in states:
        for column, label in (("han_dang_kiem", "dang_kiem"), ("han_bh_tnds", "bh_tnds"), ("han_phu_hieu", "phu_hieu")):
            deadline = legal_deadline(ds, s.vehicle_id, column)
            if deadline is not None and moment.date() <= deadline <= moment.date() + timedelta(days=30):
                expiring.append({"vehicle_id": s.vehicle_id, "loai": label, "han": deadline.isoformat()})
    by_diem = []
    for diem in resolved.diems:
        members = [s for s in counted if s.diem_goc == diem]
        if members or kind == "":
            n_ready = sum(1 for s in members if s.ready)
            by_diem.append({"diem_id": diem, "mau_so": len(members), "san_sang": n_ready,
                            "chua_ro": sum(1 for s in members if s.state == "CHUA_RO"), "pct": pct(n_ready, len(members))})
    ranked = sorted(states, key=lambda s: (s.ready, PRIORITY.get(s.state, 9),
                                           s.soc_pct if s.soc_pct is not None else -1, s.vehicle_id))
    if kind == "chua_san_sang":
        ranked = [s for s in ranked if not s.ready]
    highlights = [{"vehicle_id": s.vehicle_id, "trang_thai": s.state, "trang_thai_con": s.sub_state,
                   "soc_pct": s.soc_pct, "diem_id": s.diem_goc, "diem_gan_nhat": s.diem_gan_nhat,
                   "loai_xe": s.loai_xe} for s in ranked[:_top_n(top_n)]]
    limitations = []
    flags = []
    if stale:
        flags.append("stale")
        limitations.append(f"{len(stale)} xe có dữ liệu live cũ hơn {STALE_HOURS} giờ so với mốc; trạng thái vận hành "
                           f"ghi CHUA_RO, không tính là sẵn sàng: " + ", ".join(
                               f"{s.vehicle_id} (live cuối {s.live_ts:%Y-%m-%d %H:%M})" if s.live_ts else s.vehicle_id
                               for s in stale))
    if soc_missing:
        flags.append("partial_missing")
        limitations.append("Thiếu SoC: " + ", ".join(soc_missing) + " (không tính vào soc_buckets)")
    if inconsistent:
        flags.append("inconsistent")
        limitations.append("Log trạng thái và snapshot live lệch nhóm sẵn sàng: " + "; ".join(
            f"{s.vehicle_id} {s.inconsistent}" for s in inconsistent))
    if unknown:
        limitations.append("readiness_ratio tính CHUA_RO là chưa sẵn sàng; pct_if_unknown_excluded bỏ các xe này khỏi "
                           "mẫu số")
    data_stamps = [s.event_ts for s in states if s.event_ts] + [s.live_ts for s in states if s.live_ts]
    evidence = []
    for s in not_ready[:4]:
        if s.event_ref and s.source == "log":
            evidence.append(evidence_ref(VEHICLE_FILE + "vehicle_status_log.csv", s.event_ref, iso(s.event_ts)))
        elif s.source == "phap_ly":
            evidence.append(evidence_ref(VEHICLE_FILE + "ho_so_phap_ly.csv", s.vehicle_id, None))
        elif s.live_ts:
            evidence.append(evidence_ref(VEHICLE_FILE + "vehicle_live_snapshot.csv", f"{s.vehicle_id}@{s.live_ts:%H:%M}",
                                         iso(s.live_ts)))
    status = "NEEDS_INPUT" if not states and errors else "PARTIAL" if (stale or soc_missing or errors) else "OK"
    denominator = len(counted)
    body = {
        "scope": {"input": scope or "ALL", "diem_ids": resolved.diems}, "at": iso(moment), "filter": filter or "",
        "total": len(states),
        "counts_by_state": dict(sorted(Counter(s.state for s in states).items(), key=lambda kv: PRIORITY.get(kv[0], 9))),
        "readiness_ratio": {"numerator": len(ready), "denominator": denominator, "pct": pct(len(ready), denominator),
                            "excluded_ngung_khai_thac": len(states) - len(counted), "unknown_state": len(unknown),
                            "pct_if_unknown_excluded": pct(len(ready), denominator - len(unknown)),
                            "cong_thuc": "(SAN_SANG+DANG_CHAY+DANG_SAC)/(tổng−NGUNG_KHAI_THAC)"},
        "cause_breakdown": cause, "cause_breakdown_total_pct": round_half_up(sum(item["ty_trong_pct"] for item in cause), 1),
        "cause_basis": "xe chưa sẵn sàng trong mẫu số, mỗi xe một trạng thái theo thứ tự ưu tiên §5.1",
        "by_diem": by_diem,
        "soc_buckets": {key: buckets.get(key, 0) for key in ("<30", "30-49", "50-79", ">=80")} | {"thieu": len(soc_missing)},
        "legal_locks": locks, "legal_expiring_30d": expiring, "highlights": highlights,
    }
    payload = envelope(contract, status=status, data_as_of=iso(max(data_stamps)) if data_stamps else None,
                       quality_flag=worst_quality(flags), rule_version=VEHICLE_RULE_VERSION, dataset=ds,
                       limitations=limitations, errors=errors, evidence=evidence, body=body)
    return finalize(payload, ["highlights", "legal_expiring_30d", "by_diem", "cause_breakdown[].vehicle_ids"],
                    "thu hẹp scope, dùng filter hoặc top_n nhỏ hơn")


# =====================================================================================================
# 3. get_charging_snapshot (A03) — phía cung, không SoC, không danh sách xe
# =====================================================================================================

CHARGING_RULE_VERSION = ("ha-tang-sac-v1 (quy_dinh_tram; nghẽn = lấp đầy ≥90% và có xe chờ; phí đỗ quá giờ "
                         "1.000đ/phút sau 10 phút, trạm v_green)")
OVERSTAY_FREE_MINUTES = 10
OVERSTAY_FEE_VND = 1000


def _resolve_stations(ds: Dataset, value: str) -> tuple[list[str], list[dict[str, str]]]:
    all_stations = stations(ds)
    tokens = [token.strip().upper() for token in re.split(r"[,;\s]+", value or "") if token.strip()]
    if not tokens or tokens == ["ALL"]:
        return sorted(all_stations), []
    chosen, errors = [], []
    points = geo(ds)
    for token in tokens:
        if token in all_stations:
            chosen.append(token)
            continue
        area = points[token]["khu_vuc_id"] if token in points else token
        matched = [sid for sid, row in all_stations.items() if row["khu_vuc_id"] == area]
        if matched:
            chosen += matched
        else:
            errors.append({"code": "unknown_station", "value": token,
                           "message": f"không có trạm/khu vực/điểm {token}; trạm hiện có: {', '.join(sorted(all_stations))}"})
    return sorted(set(chosen)), errors


def _latest_charging_day(ds: Dataset) -> date:
    stamps = [parse_ts(row["ts_den"]) for row in ds.rows("phien_sac")]
    stamps += [parse_date(row["ngay"]) and datetime.combine(parse_date(row["ngay"]), datetime.min.time())
               for row in ds.rows("summary_tram_theo_gio")]
    return max(stamp for stamp in stamps if stamp).date()


def get_charging_snapshot(ds: Dataset, stations_arg: str, window: str = "") -> str:
    contract = "ChargingSnapshot"
    try:
        span = parse_window(window) if (window or "").strip() else parse_window(_latest_charging_day(ds).isoformat())
    except ValueError as error:
        return _failed(contract, ds, CHARGING_RULE_VERSION, str(error))
    chosen, errors = _resolve_stations(ds, stations_arg)
    if not chosen:
        return _failed(contract, ds, CHARGING_RULE_VERSION, "không có trạm hợp lệ", code="unknown_station")
    fleet = vehicles(ds)
    sessions = list(ds.rows("phien_sac"))
    flags_ref: list[str] = []
    for row in sessions:
        in_span = span.start <= parse_ts(row["ts_den"]) < span.end
        if in_span and row["station_id"] in chosen and row.get("vehicle_id") and row["vehicle_id"] not in fleet:
            flags_ref.append("inconsistent")
            errors.append({"code": "vehicle_not_found", "session_id": row["session_id"], "vehicle_id": row["vehicle_id"],
                           "message": "phiên sạc tham chiếu vehicle_id không có trong danh mục xe; vẫn tính vào số "
                                      "liệu trạm"})
    result, limitations, evidence, stamps = [], [], [], []
    flags = flags_ref
    for sid in chosen:
        station = stations(ds)[sid]
        ports = ports_of(ds, sid)
        down, active_kw, total_kw = [], 0.0, 0.0
        for port in ports:
            state, code, since = port_status(ds, port["port_id"], span.end - timedelta(seconds=1))
            kw = parse_num(port["cong_suat_kw"]) or 0.0
            total_kw += kw
            if state == "hoat_dong":
                active_kw += kw
            else:
                down.append({"port_id": port["port_id"], "loai": port["loai"], "trang_thai": state, "ma_loi": code,
                             "tu": iso(since)})
                evidence.append(evidence_ref("ha_tang_sac/cong_sac_status_log.csv", f"{port['port_id']}@{since:%Y-%m-%d %H:%M}",
                                             iso(since)))
                stamps.append(since)
        dc_total = sum(1 for port in ports if port["loai"].startswith("oto"))
        dc_down = sum(1 for item in down if item["loai"].startswith("oto"))
        in_window = []
        for row in sessions:
            if row["station_id"] != sid:
                continue
            arrived = parse_ts(row["ts_den"])
            if span.start <= arrived < span.end:
                in_window.append(row)
        waits, overstays, fees = [], [], 0.0
        for row in in_window:
            arrived, began = parse_ts(row["ts_den"]), parse_ts(row["ts_bat_dau"])
            ended, left = parse_ts(row["ts_ket_thuc"]), parse_ts(row["ts_roi_tram"])
            waits.append(minutes(began - arrived))
            extra = max(0.0, minutes(left - ended) - OVERSTAY_FREE_MINUTES)
            overstays.append(extra)
            if station["don_vi_van_hanh"] == "v_green":
                fees += extra * OVERSTAY_FEE_VND
            stamps.append(left)
        hours = []
        for row in ds.rows("summary_tram_theo_gio"):
            if row["station_id"] != sid:
                continue
            moment = datetime.combine(parse_date(row["ngay"]), datetime.min.time()) + timedelta(hours=int(row["gio"]))
            if span.start <= moment < span.end:
                hours.append({"ngay": row["ngay"], "gio": int(row["gio"]), "cong_hoat_dong": parse_num(row["so_cong_hoat_dong"]),
                              "lap_day_pct": parse_num(row["ty_le_lap_day"]), "xe_cho": parse_num(row["so_xe_cho"]),
                              "phut_cho_tb": parse_num(row["phut_cho_tb"]), "kwh": parse_num(row["kwh"])})
                stamps.append(moment)
        bottleneck = [f"{item['ngay']} {item['gio']:02d}h" for item in hours
                      if (item["lap_day_pct"] or 0) >= 90 and (item["xe_cho"] or 0) > 0]
        if not hours and not in_window:
            flags.append("partial_missing")
            limitations.append(f"{sid}: không có dữ liệu giờ/phiên sạc trong khung; không coi là năng lực chắc chắn")
        wait_stats = {"so_phien": len(waits), "tb_phut": round_half_up(sum(waits) / len(waits), 1) if waits else None,
                      "p90_phut": percentile(waits, 90), "max_phut": max(waits) if waits else None}
        result.append({
            "station_id": sid, "ten": station["ten"], "khu_vuc_id": station["khu_vuc_id"],
            "don_vi_van_hanh": station["don_vi_van_hanh"], "gio_mo": station["gio_mo"], "gio_dong": station["gio_dong"],
            "ports_total": len(ports), "ports_active": len(ports) - len(down), "ports_down": down,
            "oto_dc_ac": {"tong": dc_total, "loi_hoac_bao_tri": dc_down,
                          "ty_le_loi_pct": pct(dc_down, dc_total)},
            "capacity_kw": {"hoat_dong": round_half_up(active_kw, 1), "tong": round_half_up(total_kw, 1)},
            "occupancy_by_hour": hours, "wait_stats": wait_stats,
            "overstay_stats": {"so_phien_qua_gio": sum(1 for value in overstays if value > 0),
                               "tong_phut_qua_gio": round_half_up(sum(overstays), 1), "phi_uoc_tinh_vnd": int(fees)},
            "bottleneck_hours": bottleneck,
        })
        evidence += [evidence_ref("ha_tang_sac/phien_sac.csv", row["session_id"], iso(parse_ts(row["ts_den"])))
                     for row in sorted(in_window, key=lambda r: -minutes(parse_ts(r["ts_bat_dau"]) - parse_ts(r["ts_den"])))[:2]]
    limitations.append("Cổng không có dòng log được coi là hoat_dong từ đầu kỳ (quy_dinh_tram §3); trạng thái cổng "
                       "lấy tại cuối khung")
    if any(err["code"] == "vehicle_not_found" for err in errors):
        limitations.append("Kiểm vehicle_id của phiên sạc với danh mục xe là kiểm khóa tham chiếu; tool không trả "
                           "thông tin xe")
    status = "PARTIAL" if "partial_missing" in flags or any(e["code"] == "unknown_station" for e in errors) else "OK"
    payload = envelope(contract, status=status, data_as_of=iso(max(stamps)) if stamps else None,
                       quality_flag=worst_quality(flags), rule_version=CHARGING_RULE_VERSION, dataset=ds,
                       limitations=limitations, errors=errors, evidence=evidence,
                       body={"window": span.label, "stations": result})
    return finalize(payload, ["stations[].occupancy_by_hour", "stations"], "thu hẹp stations hoặc window")


# =====================================================================================================
# 4. get_regional_demand (A04) — dữ liệu tổng hợp, không dữ liệu cá nhân tài xế
# =====================================================================================================

DEMAND_RULE_VERSION = ("nhu-cau-v1 (xe cần = ceil(so_xe_muc_tieu × hệ số ca); hệ số ca = lớn nhất trong các giờ; "
                       "dự báo = số dự báo × hệ số; không ML)")
DAY_TYPES = ("thuong", "cuoi_tuan", "le", "su_kien")


def get_regional_demand(ds: Dataset, areas: str, window: str, day_type: str = "") -> str:
    contract = "RegionalDemand"
    if day_type and day_type not in DAY_TYPES:
        return _failed(contract, ds, DEMAND_RULE_VERSION, f"day_type phải thuộc {', '.join(DAY_TYPES)} hoặc để trống")
    try:
        span = parse_window(window)
    except ValueError as error:
        return _failed(contract, ds, DEMAND_RULE_VERSION, str(error))
    resolved = resolve_scope(ds, areas)
    errors = list(resolved.errors)
    if not resolved.diems:
        return _failed(contract, ds, DEMAND_RULE_VERSION, "areas không có điểm hợp lệ", code="unknown_scope")
    plan = {(row["diem_id"], row["ca"], row["loai_xe"]): row for row in ds.rows("ke_hoach_phan_bo")}
    drivers = {(row["diem_id"], parse_date(row["ngay"]), row["ca"], row["loai_xe"]): row
               for row in ds.rows("tai_xe_san_sang")}
    summary = {(row["diem_id"], parse_date(row["ngay"]), row["ca"]): row for row in ds.rows("summary_cung_cau_ngay")}
    required, supply, hourly, fulfillment = [], [], [], []
    limitations, flags, evidence, stamps = [], [], [], []
    missing_calendar, missing_drivers = set(), 0
    for day, shift in span.shifts():
        try:
            factor, basis = demand_factor(ds, day, shift_hours(shift), day_type or None)
        except ValueError:
            missing_calendar.add(day.isoformat())
            continue
        by_diem = {}
        for diem in resolved.diems:
            cells = {}
            for kind in ("taxi", "xe_may"):
                target = plan.get((diem, shift, kind))
                if target is None:
                    continue
                need = math.ceil((parse_num(target["so_xe_muc_tieu"]) or 0) * factor - 1e-9)
                cells[kind] = [need, int(parse_num(target["so_xe_toi_thieu"]) or 0)]
                driver = drivers.get((diem, day, shift, kind))
                if driver is None:
                    missing_drivers += 1
                    continue
                registered, present = parse_num(driver["so_tai_xe_dang_ky"]), parse_num(driver["so_tai_xe_thuc_te"])
                supply.append({"diem_id": diem, "ngay": day.isoformat(), "ca": shift, "loai_xe": kind,
                               "dang_ky": registered, "thuc_te": present,
                               "thieu_so_voi_xe_can": max(0, need - int(present or 0))})
                if present is not None and registered and present < registered:
                    evidence.append(evidence_ref("nhu_cau_khu_vuc/tai_xe_san_sang.csv", f"{diem}|{day}|{shift}|{kind}",
                                                 iso(shift_range(day, shift)[0])))
            by_diem[diem] = cells
            day_summary = summary.get((diem, day, shift))
            if day_summary:
                trips = parse_num(day_summary["so_chuyen"]) or 0
                fails = parse_num(day_summary["so_yeu_cau_that_bai"]) or 0
                fulfillment.append({"diem_id": diem, "ngay": day.isoformat(), "ca": shift, "so_chuyen": trips,
                                    "that_bai": fails, "pct": pct(trips, trips + fails)})
                stamps.append(shift_range(day, shift)[0])
        cal = calendar(ds).get(day) or {}
        required.append({"ngay": day.isoformat(), "ca": shift, "he_so": factor, "co_so": basis,
                         "loai_ngay": day_type or cal.get("loai_ngay", ""), "su_kien": cal.get("su_kien", ""),
                         "theo_diem": by_diem})
    for row in ds.rows("nhu_cau_theo_gio"):
        if row["diem_id"] not in resolved.diems:
            continue
        moment = datetime.combine(parse_date(row["ngay"]), datetime.min.time()) + timedelta(hours=int(row["gio"]))
        if not (span.start <= moment < span.end):
            continue
        try:
            factor, _ = demand_factor(ds, moment.date(), [moment.hour], day_type or None)
        except ValueError:
            factor = None
        forecast = parse_num(row["so_chuyen_du_bao"])
        actual, fails = parse_num(row["so_chuyen_thuc_te"]), parse_num(row["so_yeu_cau_that_bai"])
        adjusted = round_half_up(forecast * factor, 1) if forecast is not None and factor else None
        hourly.append({"diem_id": row["diem_id"], "ngay": row["ngay"], "gio": int(row["gio"]), "loai_xe": row["loai_xe"],
                       "du_bao": forecast, "he_so": factor, "du_bao_da_ap_he_so": adjusted, "thuc_te": actual,
                       "that_bai": fails, "cho_khach_tb_phut": parse_num(row["thoi_gian_cho_khach_tb_phut"])})
        if actual is not None:
            stamps.append(moment)
        if fails:
            evidence.append(evidence_ref("nhu_cau_khu_vuc/nhu_cau_theo_gio.csv",
                                         f"{row['diem_id']}|{row['ngay']}|{row['gio']}|{row['loai_xe']}", iso(moment)))
    hourly.sort(key=lambda item: (-(item["that_bai"] or 0), item["ngay"], item["gio"], item["diem_id"], item["loai_xe"]))
    uncertainty = ["Dự báo theo giờ = số dự báo có sẵn × hệ số (rules_he_so_nhu_cau); không có mô hình ML",
                   "Xe cần theo ca = ceil(so_xe_muc_tieu × hệ số lớn nhất trong các giờ của ca); tối thiểu = "
                   "so_xe_toi_thieu (ke_hoach_phan_bo)"]
    if missing_calendar:
        flags.append("partial_missing")
        limitations.append("calendar thiếu ngày " + ", ".join(sorted(missing_calendar)) + "; không tính hệ số")
    if missing_drivers:
        flags.append("partial_missing")
        limitations.append(f"Thiếu dữ liệu tài xế cho {missing_drivers} tổ hợp điểm×ca×loại xe (thường là ngày tương "
                           "lai); không tạo số giả")
    if not hourly:
        limitations.append("Không có dòng nhu cầu theo giờ trong khung (nhu_cau_theo_gio chỉ có một số giờ)")
    status = "NEEDS_INPUT" if not required else "PARTIAL" if flags or errors else "OK"
    payload = envelope(contract, status=status, data_as_of=iso(max(stamps)) if stamps else None,
                       quality_flag=worst_quality(flags), rule_version=DEMAND_RULE_VERSION, dataset=ds,
                       limitations=limitations, errors=errors, evidence=evidence, body={
                           "areas": {"input": areas or "ALL", "diem_ids": resolved.diems}, "window": span.label,
                           "day_type": day_type or "theo calendar",
                           "required_vehicles_format": "theo_diem.<diem>.<loai_xe> = [xe_can_sau_he_so, toi_thieu]",
                           "required_vehicles": required, "driver_supply": supply, "failed_requests": hourly,
                           "fulfillment_ratio": fulfillment,
                           "fulfillment_formula": "so_chuyen/(so_chuyen+that_bai), theo summary_cung_cau_ngay",
                           "uncertainty": uncertainty})
    return finalize(payload, ["required_vehicles", "failed_requests", "driver_supply", "fulfillment_ratio"],
                    "thu hẹp areas hoặc window (một ngày/một ca)")


# =====================================================================================================
# 5. get_maintenance_snapshot (A02)
# =====================================================================================================

MAINTENANCE_RULE_VERSION = (f"bao-duong-v1 (§5.3: km hoặc tháng, mốc nào trước; kiểm tra nội bộ {INTERNAL_CHECK_DAYS} "
                            "ngày chỉ với xe có lịch sử; km/ngày taxi 250, xe_may 45 — D05; suất xưởng = công suất × "
                            "khoang trống/số khoang)")


def _maintenance_window(ds: Dataset, window: str):
    if (window or "").strip():
        return parse_window(window)
    start = latest_data_ts(ds).date()
    return parse_window(f"{start}/{start + timedelta(days=6)}")


def get_maintenance_snapshot(ds: Dataset, scope: str, window: str = "", filter: str = "",  # noqa: A002
                             top_n: int = 10) -> str:
    contract = "MaintenanceSnapshot"
    try:
        span = _maintenance_window(ds, window)
        kind, argument = _parse_filter(filter)
    except ValueError as error:
        return _failed(contract, ds, MAINTENANCE_RULE_VERSION, str(error))
    resolved = resolve_scope(ds, scope)
    errors = list(resolved.errors)
    if not resolved.diems:
        return _failed(contract, ds, MAINTENANCE_RULE_VERSION, "scope không có điểm hợp lệ", code="unknown_scope")
    fleet = vehicles(ds)
    ids = sorted(vid for vid, row in fleet.items() if row["diem_goc_id"] in resolved.diems)
    if kind == "vehicle_id":
        wanted = _vehicle_ids(argument)
        errors += [{"code": "vehicle_not_found", "vehicle_id": vid, "message": f"{vid} không có trong vehicle_master"}
                   for vid in wanted if vid not in fleet]
        ids = [vid for vid in ids if vid in wanted]
    if kind == "loai_xe":
        ids = [vid for vid in ids if fleet[vid]["loai_xe"] == argument]
    first_day, last_day = span.dates()[0], span.dates()[-1]
    # Trạng thái nền (odometer, lệnh xưởng mở) lấy tại mốc dữ liệu mới nhất không sau cửa sổ.
    reference = min(span.end - timedelta(seconds=1), latest_data_ts(ds))
    orders = open_orders(ds, reference)
    due, deferrable, notes_count, stale_odo, limitations = [], [], Counter(), [], []
    stamps = []
    for vid in ids:
        state = vehicle_state(ds, vid, reference, use_telematics=False)
        live = latest_live(ds, vid, reference)
        odo = parse_num(live[1]["odo_km"]) if live and live[1].get("odo_km") else None
        if live:
            stamps.append(live[0])
            if reference - live[0] > timedelta(hours=STALE_HOURS):
                stale_odo.append(f"{vid} ({live[0]:%Y-%m-%d %H:%M})")
        items, notes = due_items(ds, vid, odo, first_day)
        for note in notes:
            notes_count[note] += 1
        in_window = [item for item in items if item.due_date <= last_day]
        if kind == "loai" and argument in {"km", "thang", "noi_bo"}:
            in_window = [item for item in in_window if item.basis == argument]
        if not in_window:
            continue
        earliest = min(item.due_date for item in in_window)
        entry = {"vehicle_id": vid, "diem_id": fleet[vid]["diem_goc_id"], "model": fleet[vid]["model"],
                 "trang_thai_hien_tai": state.state, "odo_km": odo,
                 "hang_muc": [{"ten": item.hang_muc, "co_so": item.basis, "den_han": item.due_date.isoformat(),
                               "con_lai_km": None if item.remaining_km is None else round_half_up(item.remaining_km)}
                              for item in sorted(in_window, key=lambda i: (i.due_date, i.hang_muc))],
                 "den_han_som_nhat": earliest.isoformat(),
                 "gio_xu_ly": round_half_up(sum(item.hours for item in in_window), 1)}
        due.append(entry)
        legal_limit = legal_deadline(ds, vid, "han_dang_kiem")
        limit = earliest if legal_limit is None else min(earliest, legal_limit)
        deferrable.append({"vehicle_id": vid, "max_defer_days": max(0, (limit - first_day).days),
                           "gioi_han_boi": "phap_ly" if legal_limit is not None and legal_limit < earliest else
                           next(item.basis for item in in_window if item.due_date == earliest)})
    due.sort(key=lambda entry: (entry["den_han_som_nhat"], entry["vehicle_id"]))
    deferrable.sort(key=lambda entry: (entry["max_defer_days"], entry["vehicle_id"]))
    legal_expiring = []
    for vid in ids:
        for column, label in (("han_dang_kiem", "dang_kiem"), ("han_bh_tnds", "bh_tnds"), ("han_phu_hieu", "phu_hieu")):
            deadline = legal_deadline(ds, vid, column)
            if deadline is not None and first_day <= deadline <= last_day + timedelta(days=30):
                legal_expiring.append({"vehicle_id": vid, "loai": label, "han": deadline.isoformat(),
                                       "trong_window": deadline <= last_day})
    legal_expiring.sort(key=lambda item: (item["han"], item["vehicle_id"]))
    in_workshop = [{"wo_id": order.wo_id, "vehicle_id": order.vehicle_id, "xuong_id": order.xuong_id,
                    "trang_thai_con": order.trang_thai_con, "ma_phu_tung": order.ma_phu_tung or None,
                    "vao_xuong": order.ts_vao.date().isoformat(),
                    "du_kien_xong": order.expected_done.isoformat() if order.expected_done else None}
                   for order in orders if order.vehicle_id in ids or kind == "xuong_id"]
    parts = {}
    stock = {row["ma_phu_tung"]: row for row in ds.rows("ton_kho_phu_tung")}
    for order in orders:
        if order.trang_thai_con != "cho_phu_tung" or not order.ma_phu_tung or order.vehicle_id not in ids:
            continue
        item = stock.get(order.ma_phu_tung, {})
        entry = parts.setdefault(order.ma_phu_tung, {
            "ma_phu_tung": order.ma_phu_tung, "ten": item.get("ten"), "so_xe": 0, "vehicle_ids": [],
            "ton_kho": parse_num(item.get("ton_kho", "")), "muc_toi_thieu": parse_num(item.get("muc_toi_thieu", "")),
            "lead_time_ngay": parse_num(item.get("lead_time_ngay", "")), "cap_nhat": item.get("ngay_cap_nhat"),
            "du_kien_xong_muon_nhat": None})
        entry["so_xe"] += 1
        entry["vehicle_ids"].append(order.vehicle_id)
        if order.expected_done:
            latest = entry["du_kien_xong_muon_nhat"]
            entry["du_kien_xong_muon_nhat"] = max(latest or "", order.expected_done.isoformat())
    capacity = []
    for xid in sorted(workshops(ds)):
        if kind == "xuong_id" and xid != argument.upper():
            continue
        row = workshops(ds)[xid]
        slots = {day.isoformat(): workshop_free_slots(ds, xid, day, orders) for day in span.dates()}
        capacity.append({"xuong_id": xid, "ten": row["ten"], "loai": row["loai"], "khu_vuc_id": row["khu_vuc_id"],
                         "so_khoang": int(parse_num(row["so_khoang"]) or 0),
                         "cong_suat_xe_ngay": int(parse_num(row["cong_suat_xe_ngay"]) or 0),
                         "gio": f"{row['gio_mo']}-{row['gio_dong']}",
                         "khoang_dang_chiem_toi_da": max(item["khoang_dang_chiem"] for item in slots.values()),
                         "suat_con_trong_theo_ngay": {day: item["suat_con_trong"] for day, item in slots.items()}})
    for note, count in sorted(notes_count.items()):
        limitations.append(f"{count} xe: {note}")
    if stale_odo:
        limitations.append("Odometer lấy từ snapshot live cũ: " + ", ".join(stale_odo))
    limitations.append("Ngày đến hạn theo km là ước tính (km còn lại ÷ km/ngày giả định D05); mốc km đã qua coi như đã "
                       "làm; suất xưởng không tính lịch hẹn chưa ghi trong lenh_sua_chua")
    top = _top_n(top_n)
    evidence = [evidence_ref(VEHICLE_FILE + "lenh_sua_chua.csv", order.wo_id, iso(order.ts_vao)) for order in orders[:3]]
    evidence += [evidence_ref(VEHICLE_FILE + "ho_so_phap_ly.csv", item["vehicle_id"], None)
                 for item in legal_expiring if item["trong_window"]][:2]
    status = "PARTIAL" if errors else "OK"
    flags = ["stale"] if stale_odo else []
    payload = envelope(contract, status=status, data_as_of=iso(max(stamps)) if stamps else None,
                       quality_flag=worst_quality(flags), rule_version=MAINTENANCE_RULE_VERSION, dataset=ds,
                       limitations=limitations, errors=errors, evidence=evidence, body={
                           "scope": {"input": scope or "ALL", "diem_ids": resolved.diems}, "window": span.label,
                           "due_count": len(due), "due_highlights": due[:top], "legal_expiring": legal_expiring,
                           "in_workshop": in_workshop, "parts_wait": list(parts.values()),
                           "workshop_capacity_by_day": capacity, "deferrable": deferrable[:top]})
    return finalize(payload, ["in_workshop", "deferrable", "legal_expiring", "due_highlights"],
                    "thu hẹp scope/window hoặc dùng filter=xuong_id=… / vehicle_id=…")
