"""Dời ngày DB mock đội xe (`tools/fleet_db/shift_dates.py`, `npm run fleet:db:shift-to-today`) trên PostgreSQL thật,
database riêng `<database test>_fleet_shift` (slice 21–30/09/2026 của bộ sinh; không dùng chung database fleet của phiên
vì test đổi dữ liệu).

- Dời +7 ngày: mọi cột thời gian dữ liệu + trần dữ liệu + khoảng ngày của bộ dữ liệu dời đúng 7 ngày; đồng hồ frozen
  vẫn ở cùng khoảnh khắc tình huống (06:10 ngày tình huống); khóa chính/index dựng lại đủ; digest dời ngược = digest lúc
  nạp (verify).
- Chạy lại cùng ngày → không đổi gì. Một phiên giữ transaction đọc → hết lock timeout, báo phiên giữ khóa, không đổi gì.
- `--to 2026-09-29` → đúng dữ liệu gốc (digest thô bằng lúc nạp).
"""

import importlib
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest
from psycopg import sql

from tests.fleet_support import load_fleet_db_tools, set_clock

lp = load_fleet_db_tools()
shift_dates = importlib.import_module("shift_dates")
VN = timezone(timedelta(hours=7))


@pytest.fixture(scope="module")
def shift_db(database_url):
    plain = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    name = lp.urlsplit(plain).path.lstrip("/") + "_fleet_shift"
    with lp.connect(plain, autocommit=True) as admin:
        if lp.database_exists(admin, name):
            lp.drop_database(admin, name)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    url = lp.with_database(plain, name)
    built = lp.build_database(url, first_day=date(2026, 9, 21), last_day=date(2026, 9, 30), progress=lambda _m: None)
    yield {"plain": plain, "name": name, "url": url, "digest": built["digest"]["digest"]}
    with lp.connect(plain, autocommit=True) as admin:
        lp.drop_database(admin, name)


def snapshot(url: str) -> dict:
    with lp.connect(url, autocommit=True) as conn:
        conn.execute("SET TIME ZONE 'Asia/Ho_Chi_Minh'")
        state = {
            "clock": conn.execute("SELECT mode, frozen_at, data_end FROM sim.clock_control").fetchone(),
            "info": conn.execute("SELECT first_day, last_day FROM sim.dataset_info").fetchone(),
            "kpi": conn.execute("SELECT max(ts) FROM api_noti_bot.kpi_snapshot").fetchone()[0],
            "demand": conn.execute("SELECT min(ngay), max(ngay) FROM raw.nhu_cau_theo_gio").fetchone(),
            "due": conn.execute("SELECT due_at FROM derived.maintenance_due WHERE vehicle_id = 'TX0001' "
                                "AND hang_muc = 'bao_duong_dinh_ky'").fetchone()[0],
            "indexes": conn.execute("SELECT count(*) FROM pg_indexes WHERE schemaname IN ('raw', 'derived', 'planning')"
                                    ).fetchone()[0],
            "pkeys": conn.execute("SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
                                  "WHERE c.contype = 'p' AND n.nspname IN ('raw', 'derived', 'planning')").fetchone()[0],
            "shift": lp.shifted_days(conn),
        }
        state["raw_digest"] = lp.dataset_digest(conn)["digest"]
        state["digest"] = lp.dataset_digest(conn, state["shift"])["digest"]
    return state


def run(monkeypatch, tmp_path, db, *args: str) -> int:
    monkeypatch.setenv("CAI_FLEET_DB_ADMIN_URL", db["plain"])
    monkeypatch.setenv("CAI_FLEET_DB_NAME", db["name"])
    monkeypatch.setenv("CAI_FLEET_DB_REFERENCE_DIR", str(tmp_path / "reference"))
    monkeypatch.setenv("CAI_FLEET_DB_REFERENCE_SHIFTED_DIR", str(tmp_path / "shifted"))
    return shift_dates.main([*args, "--yes"])


def test_shift_moves_every_date_keeps_frozen_moment_and_restores_exactly(shift_db, monkeypatch, tmp_path, capsys):
    set_clock(shift_db["url"], mode="frozen", at="2026-09-29 06:10+07")
    before = snapshot(shift_db["url"])
    assert before["shift"] == 0 and before["digest"] == before["raw_digest"] == shift_db["digest"]
    assert before["kpi"] == datetime(2026, 9, 29, 6, tzinfo=VN)

    assert run(monkeypatch, tmp_path, shift_db, "--to", "2026-10-06") == 0
    out = capsys.readouterr().out
    assert "ngày tình huống 06/10/2026 (dời +7 ngày" in out and "sim_now 2026-10-06 06:10:00" in out
    after = snapshot(shift_db["url"])
    week = timedelta(days=7)
    assert after["clock"] == ("frozen", before["clock"][1] + week, before["clock"][2] + week)
    assert after["info"] == tuple(day + week for day in before["info"])
    assert after["demand"] == tuple(day + week for day in before["demand"])
    assert after["kpi"] == datetime(2026, 10, 6, 6, tzinfo=VN)  # snapshot tình huống MVP thấy tại đồng hồ đã dời
    assert after["due"] == before["due"] + week
    assert (after["indexes"], after["pkeys"]) == (before["indexes"], before["pkeys"])
    assert after["shift"] == 7 and after["raw_digest"] != before["raw_digest"]
    assert after["digest"] == shift_db["digest"]  # verify: dời ngược = digest lúc nạp

    # Chạy lại cùng ngày: không đổi gì.
    assert run(monkeypatch, tmp_path, shift_db, "--to", "2026-10-06") == 0
    assert "không đổi DB" in capsys.readouterr().out
    assert snapshot(shift_db["url"])["raw_digest"] == after["raw_digest"]

    # Phiên khác giữ transaction đọc bảng dữ liệu → hết lock timeout, báo phiên đó, không đổi gì.
    with psycopg.connect(shift_db["url"]) as holder:
        holder.execute("SELECT count(*) FROM raw.vehicle_status_log").fetchone()
        assert run(monkeypatch, tmp_path, shift_db, "--to", "2026-10-20", "--lock-timeout", "1") == 1
        err = capsys.readouterr().err
        assert "không lấy được khóa trong 1 s" in err and "idle in transaction" in err
        holder.rollback()
    assert snapshot(shift_db["url"])["raw_digest"] == after["raw_digest"]

    # Về ngày gốc: đúng dữ liệu đã nạp.
    assert run(monkeypatch, tmp_path, shift_db, "--to", "2026-09-29") == 0
    restored = snapshot(shift_db["url"])
    assert restored["raw_digest"] == shift_db["digest"] and restored["shift"] == 0
    assert (restored["clock"], restored["info"], restored["kpi"]) == (before["clock"], before["info"], before["kpi"])
