"""Verify the fleet CSV/SQLite dataset against MVP use cases 5.1 and 5.2."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from contextlib import closing
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from generate_fleet_sqlite import (
    ALERT_CURRENT,
    ALERT_PREVIOUS,
    DAYS,
    END,
    EPISODES,
    FORECAST_END,
    HORIZON_DAYS,
    PLAN_DAYS,
    PLAN_END,
    REFERENCE_COLUMNS,
    START,
    TOTAL_DAYS,
    utc,
    utc_at,
)

ROOT = Path(__file__).resolve().parent
DYNAMIC_TABLES = {
    "raw__vehicle_status_log",
    "raw__vehicle_live_snapshot",
    "raw__bien_ban_giao_nhan",
    "raw__ton_kho_phu_tung",
    "raw__lenh_sua_chua",
    "derived__maintenance_due",
    "raw__cong_sac_status_log",
    "raw__phien_sac",
    "planning__charging_capacity",
    "raw__nhu_cau_theo_gio",
    "raw__tai_xe_san_sang",
    "raw__ke_hoach_phan_bo",
    "derived__kpi_snapshot",
    "derived__summary_tram_theo_gio",
    "derived__summary_cung_cau_ngay",
}
READY_STATES = {"SAN_SANG", "DANG_CHAY", "DANG_SAC"}


def read_csv(directory: Path, name: str) -> list[dict[str, str]]:
    with (directory / f"{name}.csv").open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == REFERENCE_COLUMNS[name], name
        return list(reader)


def latest_states(db: sqlite3.Connection, as_of: str) -> dict[str, tuple[str, str | None]]:
    rows = db.execute(
        """
        SELECT s.vehicle_id,s.trang_thai,s.trang_thai_con
        FROM raw__vehicle_status_log AS s
        JOIN (
          SELECT vehicle_id,MAX(ts) AS ts
          FROM raw__vehicle_status_log
          WHERE ts<=? AND available_at<=?
          GROUP BY vehicle_id
        ) AS latest ON latest.vehicle_id=s.vehicle_id AND latest.ts=s.ts
        WHERE s.available_at<=?
        """,
        (as_of, as_of, as_of),
    )
    return {vehicle_id: (state, substate) for vehicle_id, state, substate in rows}


def cause(state: str, substate: str | None) -> str | None:
    if state in READY_STATES:
        return None
    if state == "SUA_CHUA":
        return {
            "dang_sua": "repair",
            "cho_phu_tung": "waiting_part",
            "cho_ban_giao": "late_handover",
        }.get(substate, "unknown")
    if state == "KHOA_PHAP_LY":
        return "expired_inspection"
    if state == "CHO_SAC":
        return "waiting_charge"
    return "unknown"


def evaluate_plan(
    db: sqlite3.Connection,
    states: dict[str, tuple[str, str | None]],
    appointments: list[dict],
    charging_plan: list[dict],
    reference_dir: Path,
) -> dict:
    due = {
        row[0]: {
            "duration": row[1],
            "workshop": row[2],
            "latest_start": datetime.fromisoformat(row[3]),
        }
        for row in db.execute(
            """SELECT vehicle_id,duration_hours,xuong_id,latest_start
               FROM derived__maintenance_due
               WHERE hang_muc='bao_duong_dinh_ky'"""
        )
    }
    point_by_vehicle = {
        row[0]: row[1]
        for row in db.execute(
            """SELECT s.vehicle_id,s.diem_id_gan_nhat
               FROM raw__vehicle_live_snapshot AS s
               WHERE s.ts=?""",
            (ALERT_CURRENT,),
        )
    }
    available_by_point = Counter(
        point_by_vehicle[vehicle_id]
        for vehicle_id, (state, _) in states.items()
        if state in READY_STATES
    )
    active_maintenance: dict[tuple[str, int], set[str]] = defaultdict(set)
    workshop_hour = Counter()
    workshop_day = Counter()
    for row in appointments:
        candidate = due[row["vehicle_id"]]
        start = datetime.fromisoformat(f'{row["date"]}T{row["start_hour"]:02}:00:00')
        assert start <= candidate["latest_start"]
        for hour in range(row["start_hour"], row["start_hour"] + int(candidate["duration"])):
            active_maintenance[(row["date"], hour)].add(row["vehicle_id"])
            workshop_hour[(candidate["workshop"], row["date"], hour)] += 1
        workshop_day[(candidate["workshop"], row["date"])] += 1

    workshops = {
        row["xuong_id"]: row
        for row in read_csv(reference_dir, "raw__nang_luc_xuong")
    }
    max_bay_overflow = max(
        (
            count - int(workshops[workshop]["so_khoang"])
            for (workshop, _, _), count in workshop_hour.items()
        ),
        default=0,
    )
    daily_workshop_overflow = sum(
        max(0, count - int(workshops[workshop]["cong_suat_xe_ngay"]))
        for (workshop, _), count in workshop_day.items()
    )

    extra = Counter((row["station_id"], row["date"], row["hour"]) for row in charging_plan)
    arriving_vehicles: dict[tuple[str, str, int], list[str]] = defaultdict(list)
    for row in charging_plan:
        arriving_vehicles[(row["station_id"], row["date"], row["hour"])].append(row["vehicle_id"])
    queues: dict[str, list[str | None]] = defaultdict(list)
    charging_active: dict[tuple[str, int], set[str]] = defaultdict(set)
    max_queue = 0
    for station, day, hour, ports, baseline, _ in db.execute(
        """SELECT station_id,ngay,gio,so_cong_san_sang,luot_den_nen,phut_phuc_vu
           FROM planning__charging_capacity WHERE ngay<=? ORDER BY ngay,gio,station_id""",
        (PLAN_END.isoformat(),),
    ):
        queue = queues[station]
        queue.extend([None] * baseline)
        queue.extend(arriving_vehicles[(station, day, hour)])
        charging_active[(day, hour)].update(vehicle for vehicle in queue if vehicle is not None)
        del queue[:ports]
        max_queue = max(max_queue, len(queue))
    assert not any(vehicle is not None for queue in queues.values() for vehicle in queue)

    minimum_by_point_shift = {
        (row[0], row[1]): row[2]
        for row in db.execute(
            """SELECT diem_id,ca,so_xe_toi_thieu
               FROM raw__ke_hoach_phan_bo WHERE loai_xe='taxi'"""
        )
    }
    shortage_by_region = Counter()
    for day, hour in db.execute(
        """SELECT DISTINCT ngay,gio FROM raw__nhu_cau_theo_gio
           WHERE ngay>? AND ngay<=? ORDER BY ngay,gio""",
        (END.isoformat(), PLAN_END.isoformat()),
    ):
        shift = "sang" if 6 <= hour < 14 else ("chieu" if 14 <= hour < 22 else "dem")
        for point in [f"D{i:02}" for i in range(1, 13)]:
            unavailable = {
                vehicle
                for vehicle in active_maintenance[(day, hour)] | charging_active[(day, hour)]
                if point_by_vehicle[vehicle] == point
            }
            ready = available_by_point[point] - len(unavailable)
            minimum = minimum_by_point_shift[(point, shift)]
            region = f"KV{(int(point[1:]) - 1) // 4 + 1:02}"
            shortage_by_region[region] += max(0, minimum - ready)

    return {
        "shortage_vehicle_hours": sum(shortage_by_region.values()),
        "shortage_vehicle_hours_by_region": dict(sorted(shortage_by_region.items())),
        "max_bay_overflow": max(0, max_bay_overflow),
        "daily_workshop_overflow": daily_workshop_overflow,
        "max_charging_queue": max_queue,
    }


def replay_alert_rules(db: sqlite3.Connection, rules: list[dict[str, str]]) -> list[dict]:
    """Reference evaluation of raw__quy_tac_canh_bao over every KPI snapshot.

    so_voi_tb_7_ngay compares with the mean of the same scope/KPI at the same time on the 7 previous days (all 7
    required). A continuing violation is re-sent every `nhac_lai_sau_ca` snapshots and suppressed in between; a
    'khan' rule that starts while a 'canh_bao' rule on the same KPI and scope was active is 'nang_hon'.
    """
    series: dict[tuple[str, str, str], dict[str, float]] = defaultdict(dict)
    for ts, scope_type, scope_id, kpi, value in db.execute(
        "SELECT ts,pham_vi,scope_id,kpi,gia_tri FROM derived__kpi_snapshot"
    ):
        series[(scope_type, scope_id, kpi)][ts] = value
    active_rules = [rule for rule in rules if rule["bat"] == "1"]
    streak: dict[tuple[str, str], int] = defaultdict(int)
    active_before: set[tuple[str, str]] = set()
    alerts = []
    for ts in sorted({ts for values in series.values() for ts in values}):
        moment = datetime.fromisoformat(ts)
        week = [(moment - timedelta(days=k)).strftime("%Y-%m-%d %H:%M:%S") for k in range(1, 8)]
        active_now = set()
        for rule in active_rules:
            threshold = float(rule["gia_tri_nguong"])
            for (scope_type, scope_id, kpi), values in series.items():
                if scope_type != rule["pham_vi"] or kpi != rule["kpi"] or ts not in values:
                    continue
                value = values[ts]
                if rule["loai_dieu_kien"] == "nguong":
                    hit = value < threshold if rule["chieu"] == "duoi" else value >= threshold
                else:
                    history = [values.get(day) for day in week]
                    if None in history:
                        continue
                    average = sum(history) / 7
                    if rule["chieu"] == "giam_hon":
                        hit = average > 0 and (average - value) / average * 100 > threshold
                    else:
                        delta = value - average
                        hit = delta >= float(rule["bien_do_toi_thieu"] or 0) and (
                            average == 0 or delta / average * 100 > threshold
                        )
                if not hit:
                    continue
                key = (rule["rule_id"], scope_id)
                active_now.add(key)
                count = streak[key] if key in active_before else 0
                if count == 0:
                    escalated = rule["muc_do"] == "khan" and any(
                        (other["rule_id"], scope_id) in active_before
                        for other in active_rules
                        if other["kpi"] == rule["kpi"] and other["pham_vi"] == rule["pham_vi"]
                        and other["muc_do"] != "khan"
                    )
                    kind = "nang_hon" if escalated else "moi"
                else:
                    kind = "nhac_lai" if count % int(rule["nhac_lai_sau_ca"]) == 0 else "suppressed"
                streak[key] = count + 1
                alerts.append({"ts": ts, "rule_id": rule["rule_id"], "scope": scope_id, "value": value, "kind": kind})
        active_before = active_now
    return alerts


def sample_plans(vehicle_ids: list[str]) -> dict[str, tuple[list[dict], list[dict]]]:
    plans = {}
    concentrated_maintenance = [
        {"vehicle_id": vehicle_id, "date": "2026-09-30", "start_hour": 8}
        for vehicle_id in vehicle_ids
    ]
    concentrated_charging = [
        {"vehicle_id": vehicle_id, "station_id": "ST03", "date": "2026-09-30", "hour": 18}
        for vehicle_id in vehicle_ids
    ]
    staggered_maintenance, staggered_charging = [], []
    stations = [f"ST{i:02}" for i in range(1, 9)]
    waves = (("2026-09-30", 8, 12), ("2026-09-30", 13, 17), ("2026-10-01", 8, 12))
    for index, vehicle_id in enumerate(vehicle_ids):
        day, start_hour, charge_hour = waves[index // 12]
        staggered_maintenance.append(
            {"vehicle_id": vehicle_id, "date": day, "start_hour": start_hour}
        )
        staggered_charging.append(
            {
                "vehicle_id": vehicle_id,
                "station_id": stations[index % 8],
                "date": day,
                "hour": charge_hour,
            }
        )
    plans["concentrated"] = (concentrated_maintenance, concentrated_charging)
    plans["staggered"] = (staggered_maintenance, staggered_charging)
    return plans


def verify(database: Path, reference_dir: Path) -> None:
    with closing(sqlite3.connect(f"file:{database.resolve().as_posix()}?mode=ro", uri=True)) as db:
        def one(sql: str, params=()):
            return db.execute(sql, params).fetchone()[0]

        assert one("PRAGMA integrity_check") == "ok"
        assert one("PRAGMA user_version") == 3
        tables = {
            name
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        # sqlite_stat1/stat4 depend on the SQLite build that ran ANALYZE.
        assert {name for name in tables if not name.startswith("sqlite_")} == DYNAMIC_TABLES, tables
        assert one(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='view' AND name LIKE 'api_%'"
        ) == 15

        references = {name: read_csv(reference_dir, name) for name in REFERENCE_COLUMNS}
        assert len(references["raw__geo"]) == 12
        assert len(references["raw__vehicle_master"]) == 400
        assert len(references["raw__tram_sac"]) == 8
        assert len(references["raw__cong_sac"]) == 60
        assert len(references["raw__calendar"]) == TOTAL_DAYS
        assert len(references["raw__quy_tac_canh_bao"]) == 8
        assert len(references["sim__tieu_chi_danh_gia"]) == 9
        assert sum(
            int(row["trong_so"])
            for row in references["sim__tieu_chi_danh_gia"]
            if row["tang"] == "mem"
        ) == 100

        assert one("SELECT MIN(ngay) FROM raw__nhu_cau_theo_gio") == START.isoformat()
        assert one("SELECT MAX(ngay) FROM raw__nhu_cau_theo_gio") == FORECAST_END.isoformat()
        assert one(
            "SELECT COUNT(*) FROM raw__nhu_cau_theo_gio WHERE ngay<=?",
            (END.isoformat(),),
        ) == 12 * DAYS * 24
        assert one(
            """SELECT COUNT(*) FROM raw__nhu_cau_theo_gio
               WHERE so_chuyen_thuc_te IS NULL OR so_yeu_cau_that_bai IS NULL"""
        ) == 0
        assert one(
            "SELECT COUNT(*) FROM raw__nhu_cau_theo_gio WHERE ngay>?",
            (END.isoformat(),),
        ) == 12 * HORIZON_DAYS * 24
        assert one("SELECT COUNT(*) FROM planning__charging_capacity") == 8 * HORIZON_DAYS * 24
        assert one("SELECT COUNT(*) FROM raw__ke_hoach_phan_bo") == 12 * 3

        vehicles = {row["vehicle_id"] for row in references["raw__vehicle_master"]}
        points = {row["diem_id"] for row in references["raw__geo"]}
        stations = {row["station_id"] for row in references["raw__tram_sac"]}
        ports = {row["port_id"] for row in references["raw__cong_sac"]}
        workshops = {row["xuong_id"] for row in references["raw__nang_luc_xuong"]}
        assert {
            row[0] for row in db.execute("SELECT DISTINCT vehicle_id FROM raw__vehicle_status_log")
        } <= vehicles
        assert {
            row[0] for row in db.execute("SELECT DISTINCT diem_id FROM raw__nhu_cau_theo_gio")
        } == points
        assert {
            row[0] for row in db.execute("SELECT DISTINCT station_id FROM planning__charging_capacity")
        } == stations
        assert {
            row[0] for row in db.execute("SELECT DISTINCT port_id FROM raw__phien_sac")
        } <= ports
        assert {
            row[0] for row in db.execute("SELECT DISTINCT xuong_id FROM raw__lenh_sua_chua")
        } <= workshops

        # Use case 5.1: the alert and all five causes are evidenced by CSV/SQLite.
        previous_states = latest_states(db, ALERT_PREVIOUS)
        current_states = latest_states(db, ALERT_CURRENT)
        assert len(previous_states) == len(current_states) == 400
        previous_causes = Counter(cause(*value) for value in previous_states.values())
        current_causes = Counter(cause(*value) for value in current_states.values())
        assert previous_causes == {
            None: 340,
            "repair": 15,
            "waiting_part": 10,
            "late_handover": 5,
            "expired_inspection": 5,
            "waiting_charge": 25,
        }
        assert current_causes == {
            None: 300,
            "repair": 30,
            "waiting_part": 25,
            "late_handover": 10,
            "expired_inspection": 10,
            "waiting_charge": 25,
        }
        cause_pct = {
            key: round(100 * value / 100, 1)
            for key, value in current_causes.items()
            if key is not None
        }
        assert sum(cause_pct.values()) == 100
        assert one(
            "SELECT COUNT(*) FROM raw__vehicle_live_snapshot WHERE ts=? AND soc_pct IS NULL",
            (ALERT_CURRENT,),
        ) == 2
        order_counts = dict(
            db.execute(
                """SELECT trang_thai_con,COUNT(*) FROM raw__lenh_sua_chua AS x
                   WHERE wo_id LIKE 'MVP-WO%' AND available_at=(
                     SELECT MAX(y.available_at) FROM raw__lenh_sua_chua AS y
                     WHERE y.wo_id=x.wo_id AND y.available_at<=?)
                   GROUP BY trang_thai_con""",
                (ALERT_CURRENT,),
            )
        )
        assert order_counts == {"cho_ban_giao": 10, "cho_phu_tung": 25, "dang_sua": 30}
        assert one(
            """SELECT ton_kho FROM raw__ton_kho_phu_tung
               WHERE ma_phu_tung='MP001' AND available_at<=?
               ORDER BY available_at DESC LIMIT 1""",
            (ALERT_CURRENT,),
        ) == 0
        assert one(
            """SELECT COUNT(*) FROM raw__bien_ban_giao_nhan
               WHERE ts_du_kien<? AND (ts_thuc_te IS NULL OR ts_thuc_te>?)""",
            (ALERT_CURRENT, ALERT_CURRENT),
        ) == 10
        assert one(
            """SELECT COUNT(*) FROM raw__phien_sac
               WHERE session_id LIKE 'MVP-CS%'
                 AND (julianday(ts_bat_dau)-julianday(ts_den))*1440>=40"""
        ) == 25
        assert one(
            """SELECT so_xe_cho FROM derived__summary_tram_theo_gio
               WHERE station_id='ST03' AND ngay=? AND gio=6""",
            (END.isoformat(),),
        ) == 25
        assert one(
            """SELECT COUNT(*) FROM (
                 SELECT port_id,trang_thai FROM raw__cong_sac_status_log AS x
                 WHERE ts=(SELECT MAX(y.ts) FROM raw__cong_sac_status_log AS y
                           WHERE y.port_id=x.port_id AND y.ts<=?)
               ) WHERE trang_thai='loi'""",
            (ALERT_CURRENT,),
        ) == 3

        latest_legal = {}
        for row in references["raw__ho_so_phap_ly"]:
            if row["available_at"] > ALERT_CURRENT:
                continue
            current = latest_legal.get(row["vehicle_id"])
            if current is None or row["available_at"] > current["available_at"]:
                latest_legal[row["vehicle_id"]] = row
        assert sum(
            row["han_dang_kiem"] < END.isoformat() for row in latest_legal.values()
        ) == 10
        assert sum(
            END.isoformat() <= row["han_dang_kiem"] <= (END + timedelta(days=3)).isoformat()
            for row in latest_legal.values()
        ) == 6

        previous_ready = sum(
            row[0]
            for row in db.execute(
                """SELECT gia_tri FROM derived__kpi_snapshot
                   WHERE ts=? AND pham_vi='khu_vuc' AND kpi='so_xe_san_sang'""",
                (ALERT_PREVIOUS,),
            )
        )
        current_ready = sum(
            row[0]
            for row in db.execute(
                """SELECT gia_tri FROM derived__kpi_snapshot
                   WHERE ts=? AND pham_vi='khu_vuc' AND kpi='so_xe_san_sang'""",
                (ALERT_CURRENT,),
            )
        )
        assert (previous_ready, current_ready) == (340, 300)
        assert one("SELECT COUNT(DISTINCT ts) FROM derived__kpi_snapshot") == 3 * TOTAL_DAYS

        # Use case 5.2: future demand, drivers, workshop/charging capacity and deadlines.
        assert one(
            "SELECT COUNT(*) FROM derived__maintenance_due WHERE hang_muc='bao_duong_dinh_ky'"
        ) == 36
        assert one(
            "SELECT COUNT(*) FROM derived__maintenance_due WHERE hang_muc='dang_kiem'"
        ) == 6
        assert one(
            """SELECT COUNT(*) FROM raw__tai_xe_san_sang
               WHERE ngay>? AND ngay<=? AND so_tai_xe_dang_ky IS NOT NULL AND so_tai_xe_thuc_te IS NOT NULL""",
            (END.isoformat(), PLAN_END.isoformat()),
        ) == 12 * PLAN_DAYS * 3
        assert one(
            """SELECT COUNT(DISTINCT ngay) FROM raw__nhu_cau_theo_gio
               WHERE ngay>? AND ngay<=? AND so_chuyen_du_bao>0""",
            (END.isoformat(), PLAN_END.isoformat()),
        ) == PLAN_DAYS

        due_vehicles = [
            row[0]
            for row in db.execute(
                """SELECT vehicle_id FROM derived__maintenance_due
                   WHERE hang_muc='bao_duong_dinh_ky' ORDER BY vehicle_id"""
            )
        ]
        plans = sample_plans(due_vehicles)
        outcomes = {
            name: evaluate_plan(db, current_states, appointments, charging, reference_dir)
            for name, (appointments, charging) in plans.items()
        }
        assert outcomes["concentrated"] == {
            "shortage_vehicle_hours": 150,
            "shortage_vehicle_hours_by_region": {"KV01": 46, "KV02": 50, "KV03": 54},
            "max_bay_overflow": 3,
            "daily_workshop_overflow": 12,
            "max_charging_queue": 30,
        }
        assert outcomes["staggered"] == {
            "shortage_vehicle_hours": 0,
            "shortage_vehicle_hours_by_region": {"KV01": 0, "KV02": 0, "KV03": 0},
            "max_bay_overflow": 0,
            "daily_workshop_overflow": 0,
            "max_charging_queue": 0,
        }
        assert outcomes == {
            name: evaluate_plan(db, current_states, appointments, charging, reference_dir)
            for name, (appointments, charging) in plans.items()
        }

        # KPI snapshots are recomputable from the status log (history, alert mornings and far future).
        for as_of in (
            utc(START + timedelta(days=100), 22), ALERT_PREVIOUS, ALERT_CURRENT,
            utc(END + timedelta(days=30), 14), utc(FORECAST_END, 6),
        ):
            states = latest_states(db, as_of)
            recount = Counter()
            for vehicle_id, (state, _) in states.items():
                region = f"KV{(int(vehicle_id[2:]) - 1) % 12 // 4 + 1:02}"
                recount[region] += state in READY_STATES
            snapshot = dict(db.execute(
                """SELECT scope_id,gia_tri FROM derived__kpi_snapshot
                   WHERE ts=? AND pham_vi='khu_vuc' AND kpi='so_xe_san_sang'""",
                (as_of,),
            ))
            assert snapshot == {region: float(count) for region, count in recount.items()}, (as_of, snapshot, recount)

        # Every scheduled legal lock is backed by an expired inspection in the latest legal record.
        for outage in (o for episode in EPISODES for o in episode.outages if o.state == "KHOA_PHAP_LY"):
            as_of = utc_at(outage.start + timedelta(hours=6))
            records = [
                row for row in references["raw__ho_so_phap_ly"]
                if row["vehicle_id"] == f"TX{outage.vehicle + 1:04}" and row["available_at"] <= as_of
            ]
            latest = max(records, key=lambda row: row["available_at"])
            assert latest["han_dang_kiem"] < outage.start.date().isoformat(), (outage, latest)

        # Alert rules over D+1…D+92: every rule is reachable, each scheduled episode raises its rules, and
        # alerts outside episodes only come from demand days the calendar explains.
        alerts = replay_alert_rules(db, references["raw__quy_tac_canh_bao"])
        future_start = utc(END + timedelta(days=1))
        future = [alert for alert in alerts if alert["ts"] >= future_start]
        sent = [alert for alert in future if alert["kind"] != "suppressed"]
        assert {alert["rule_id"] for alert in sent} == {rule["rule_id"] for rule in references["raw__quy_tac_canh_bao"]}
        assert {alert["kind"] for alert in future} == {"moi", "nang_hon", "nhac_lai", "suppressed"}
        windows = {
            episode.code: (utc_at(episode.start), utc_at(episode.end + timedelta(days=1)))
            for episode in EPISODES
        }
        episode_rules = {}
        for episode in EPISODES:
            first, last = windows[episode.code]
            episode_rules[episode.code] = sorted({a["rule_id"] for a in sent if first <= a["ts"] <= last})
            assert set(episode.expected_rules) <= set(episode_rules[episode.code]), (episode.code, episode_rules)
        calendar = {row["ngay"]: row for row in references["raw__calendar"]}
        mvp_tail = utc(END + timedelta(days=5))
        background = []
        for alert in sent:
            if alert["ts"] < mvp_tail or any(first <= alert["ts"] <= last for first, last in windows.values()):
                continue
            moment = datetime.fromisoformat(alert["ts"]) + timedelta(hours=7)
            shift_day = (moment - timedelta(days=1) if moment.hour == 6 else moment).date().isoformat()
            explained = calendar[shift_day]["thoi_tiet_xau"] == "1" or calendar[shift_day]["loai_ngay"] != "thuong"
            assert alert["rule_id"] in ("R06", "R07") and explained, (alert, calendar[shift_day])
            background.append(shift_day)

        # Historical summaries remain internally consistent.
        for day in (START.isoformat(), END.isoformat(), FORECAST_END.isoformat()):
            hourly = one(
                """SELECT SUM(so_chuyen_thuc_te) FROM raw__nhu_cau_theo_gio
                   WHERE ngay=?""",
                (day,),
            )
            summary = one(
                """SELECT SUM(so_chuyen) FROM derived__summary_cung_cau_ngay
                   WHERE ngay=?""",
                (day,),
            )
            assert hourly == summary, (day, hourly, summary)

        print(json.dumps(
            {
                "status": "PASS",
                "tables": len(DYNAMIC_TABLES),
                "api_views": 15,
                "reference_csv": len(REFERENCE_COLUMNS),
                "use_case_5_1": {
                    "ready_rate_pct": [85, 75],
                    "unavailable_causes_pct": cause_pct,
                    "unverified_soc_vehicles": 2,
                },
                "future_alerts": {
                    "episodes": episode_rules,
                    "kinds": dict(sorted(Counter(alert["kind"] for alert in future).items())),
                    "background_days": sorted(set(background)),
                },
                "use_case_5_2": {
                    "maintenance_due": 36,
                    "inspection_due": 6,
                    "plan_outcomes": outcomes,
                },
            },
            ensure_ascii=False,
            indent=2,
        ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "green_sm_fleet_mock.sqlite")
    parser.add_argument("--reference-dir", type=Path, default=ROOT / "reference")
    args = parser.parse_args()
    verify(args.db, args.reference_dir)
