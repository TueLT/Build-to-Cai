"""DB mock đội xe + connector fleet-db trên PostgreSQL thật (Spec 028 acceptance 1–3, Spec 033 bộ sinh v3), dữ liệu =
slice nhỏ của bộ sinh (+ dự báo và tình huống MVP).

1. Dựng lại: smoke test 002 đạt; cùng seed + cùng khoảng ngày → cùng digest (lần hai sinh lại, không dùng cache); schema
   SQLite lệch → dừng và liệt kê chỗ lệch.
2. Đồng hồ: frozen → export đúng dữ liệu tới mốc (số thực tế của giờ chưa kết thúc để trống); accelerated → gọi cách
   nhau có thêm dữ liệu; real theo giờ thật, không vượt hết dữ liệu (báo quality_flag).
3. Cô lập: role của miền tình trạng xe bị PostgreSQL từ chối khi đọc view miền khác và raw; tool không nhận view ngoài
   miền; A05 không đọc được view của A02.
4. Tool qua MCP: describe có chú thích cột + sim_now; export CSV + structuredContent; trần dòng/byte → truncated + gợi ý;
   filters sai cột/kiểu → lỗi có cấu trúc.
"""

import csv
import io
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg import sql

from integrations.mcp_client import McpSettings, McpTarget, call_tool, remote_error_code
from tests.fleet_support import (
    SLICE_FROM, SLICE_TO, fleet_db_name, load_fleet_db_server, load_fleet_db_tools, set_clock,
)

server_module = load_fleet_db_server()
lp = load_fleet_db_tools()
TOKEN = "test-fleet-db-integration"


@pytest.fixture(scope="module")
def fleet(fleet_test_db):
    running = server_module.start_in_thread(token=TOKEN, urls=fleet_test_db["urls"])
    small = server_module.start_in_thread(token=TOKEN, urls=fleet_test_db["urls"], max_bytes=2000)
    yield fleet_test_db, running, small
    running.stop()
    small.stop()


def call(server, tool: str, **args):
    target = McpTarget(url=server.url, origin=server.origin, host="127.0.0.1", port=server.port,
                       headers={"Authorization": f"Bearer {TOKEN}"})
    return call_tool(target, McpSettings.from_env(), tool, args)


def export(server, tool: str, **args) -> tuple[list[dict], dict]:
    result = call(server, tool, **args)
    assert not result.is_error, result.content[0].text
    rows = list(csv.DictReader(io.StringIO(result.content[0].text)))
    return rows, result.structured_content


def error_code(server, tool: str, **args) -> str:
    result = call(server, tool, **args)
    assert result.is_error
    return remote_error_code(result)


def test_rebuild_passes_smoke_test_and_is_deterministic(fleet, database_url, tmp_path):
    built, _, _ = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    with lp.connect(built["admin_url"], autocommit=True) as conn:
        notices = lp.run_smoke_test(conn)
        info = conn.execute("SELECT kind, first_day, last_day, digest FROM sim.dataset_info").fetchone()
        clock = conn.execute("SELECT mode, frozen_at, data_end FROM sim.clock_control").fetchone()
        smoke_rows = conn.execute("SELECT count(*) FROM raw.phien_sac WHERE session_id LIKE 'SMOKE%'").fetchone()[0]
    assert notices[-1] == "SMOKE TEST: TAT CA DAT" and len(notices) == 11
    assert info == ("slice", SLICE_FROM, SLICE_TO, built["result"]["digest"]["digest"])
    # 002 chạy trong transaction rồi ROLLBACK: đồng hồ, trần dữ liệu và dữ liệu giữ nguyên.
    assert clock[0] == "frozen" and clock[1].isoformat().startswith("2026-09-29T09:30")
    assert clock[2] == datetime(2026, 9, 30, tzinfo=timezone(timedelta(hours=7)))  # hết ngày cuối của slice (giờ VN)
    assert smoke_rows == 0
    counts = built["result"]["digest"]["tables"]
    days, forecast_days, mvp_moments = (SLICE_TO - SLICE_FROM).days + 1, 7, 2
    # Telematics mỗi giờ + mốc cảnh báo MVP 06:05 của hai ngày cuối; nhu cầu có thêm 7 ngày dự báo; KPI 8 ngày × 15
    # phạm vi (12 điểm + 3 khu vực) × 8 KPI (tình huống MVP, không phụ thuộc slice).
    assert counts["raw.vehicle_live_snapshot"]["rows"] == 400 * (24 * days + mvp_moments)
    assert counts["raw.nhu_cau_theo_gio"]["rows"] == 12 * 24 * (days + forecast_days)
    assert counts["derived.kpi_snapshot"]["rows"] == 8 * 15 * 8
    assert set(counts) == {f"raw.{name}" for name in (
        "vehicle_status_log", "vehicle_live_snapshot", "bien_ban_giao_nhan", "ton_kho_phu_tung", "lenh_sua_chua",
        "cong_sac_status_log", "phien_sac", "nhu_cau_theo_gio", "tai_xe_san_sang", "ke_hoach_phan_bo")} | {
        "derived.maintenance_due", "derived.kpi_snapshot", "derived.summary_tram_theo_gio",
        "derived.summary_cung_cau_ngay", "planning.charging_capacity"}

    # Dựng lần hai (database khác, cùng slice) → cùng digest; schema lệch → lỗi liệt kê chỗ lệch, không nạp.
    plain = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    other = fleet_db_name(plain) + "_again"
    with lp.connect(plain, autocommit=True) as admin:
        if lp.database_exists(admin, other):
            lp.drop_database(admin, other)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(other)))
    try:
        url = lp.with_database(plain, other)
        again = lp.build_database(url, first_day=SLICE_FROM, last_day=SLICE_TO, progress=lambda _m: None)
        assert again["digest"] == built["result"]["digest"]
        lite_path = tmp_path / "fleet-mismatch.sqlite"
        lp.build_sqlite(lite_path, SLICE_FROM, SLICE_TO, progress=lambda _m: None, cache_dir=lp.SLICE_CACHE)
        with sqlite3.connect(lite_path) as lite:
            lite.execute("ALTER TABLE raw__phien_sac ADD COLUMN thoi_tiet TEXT")
            lite.execute("ALTER TABLE raw__cong_sac_status_log RENAME COLUMN trang_thai TO tinh_trang")
        with lp.connect(url) as conn, pytest.raises(lp.FleetDbError) as error:
            lp.load_sqlite(lite_path, conn, progress=lambda _m: None)
        message = str(error.value)
        assert "cột raw.phien_sac.thoi_tiet: có trong SQLite, không có trong PostgreSQL" in message
        assert "cột raw.cong_sac_status_log.trang_thai: có trong PostgreSQL, không có trong SQLite" in message
        assert "cột raw.cong_sac_status_log.tinh_trang: có trong SQLite, không có trong PostgreSQL" in message
    finally:
        with lp.connect(plain, autocommit=True) as admin:
            lp.drop_database(admin, other)


def test_frozen_clock_releases_only_known_data(fleet):
    built, server, _ = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    demand, meta = export(server, "export_nhu_cau_khu_vuc", view="nhu_cau_theo_gio", time_from="2026-09-29",
                          time_to="2026-09-29", filters='{"diem_id": ["D01"]}')
    assert meta["sim_now"] == "2026-09-29T09:30:00+07:00" and meta["clock_mode"] == "frozen"
    assert [int(row["gio"]) for row in demand] == list(range(24))  # dự báo luôn thấy, sắp theo giờ
    assert all(row["so_chuyen_thuc_te"] != "" for row in demand if int(row["gio"]) < 9)
    assert all(row["so_chuyen_thuc_te"] == "" and row["so_yeu_cau_that_bai"] == "" for row in demand
               if int(row["gio"]) >= 9)  # giờ 9 kết thúc lúc 10:00 → chưa biết
    assert meta["rows"] == 24 and meta["truncated"] is False and meta["quality_flag"] == "ok"
    assert meta["time_filter"] == {"column": "ngay", "from": "2026-09-29", "to": "2026-09-29"}

    drivers, _ = export(server, "export_nhu_cau_khu_vuc", view="tai_xe_san_sang", time_from="2026-09-28",
                        time_to="2026-09-29", filters='{"diem_id": "D01"}')
    known = {(row["ngay"], row["ca"]): row["so_tai_xe_thuc_te"] != "" for row in drivers}
    assert known[("2026-09-28", "dem")] and not known[("2026-09-29", "sang")]  # ca đêm 28 kết thúc 06:00 ngày 29

    status, meta = export(server, "export_tinh_trang_xe", view="vehicle_status_log", time_from="2026-09-29",
                          time_to="2026-09-29")
    assert status and max(row["ts"] for row in status) <= "2026-09-29T09:30:00+07:00"
    assert meta["data_as_of"] == max(row["ts"] for row in status)
    kpi, meta = export(server, "export_kpi", view="kpi_snapshot", time_from="2026-09-28", time_to="2026-09-29")
    assert max(row["ts"] for row in kpi) == "2026-09-29T06:05:00+07:00" == meta["data_as_of"]
    assert {row["pham_vi"] for row in kpi} == {"diem", "khu_vuc"}
    assert "Khung thời gian vượt sim_now: phần sau sim_now chưa có dữ liệu." in meta["limitations"]
    sessions, _ = export(server, "export_ha_tang_sac", view="phien_sac", time_from="2026-09-29 09:00",
                         time_to="2026-09-29 09:30")
    running = [row for row in sessions if row["ts_ket_thuc"] == ""]
    assert all(row["ts_den"] <= "2026-09-29T09:30:00+07:00" for row in sessions)
    assert all(row["ts_roi_tram"] == "" and row["kwh"] == "" for row in running)
    # Tình huống MVP (06:05): hàng chờ ở ST03 — xe đến 05:00, bắt đầu sạc 07:00+ → lúc 06:30 mốc bắt đầu còn trống.
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 06:30+07")
    queue, _ = export(server, "export_ha_tang_sac", view="phien_sac", time_from="2026-09-29 04:00",
                      time_to="2026-09-29 06:30", filters='{"station_id": "ST03"}')
    waiting = [row for row in queue if row["session_id"].startswith("MVP-")]
    assert len(waiting) == 25 and all(row["ts_bat_dau"] == "" for row in waiting)
    due, meta = export(server, "export_tinh_trang_xe", view="maintenance_due")
    assert meta["rows"] == 42 and {row["hang_muc"] for row in due} == {"bao_duong_dinh_ky", "dang_kiem"}
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 06:00+07")
    _, meta = export(server, "export_tinh_trang_xe", view="maintenance_due")
    assert meta["rows"] == 0  # as_of 06:05 chưa tới


def test_accelerated_clock_adds_data_between_calls_and_real_clock_stops_at_data_end(fleet):
    built, server, _ = fleet
    # 1 giây thật = 10 phút mô phỏng; snapshot KPI 06:05 "đến" sau khoảng 2,5 giây.
    set_clock(built["admin_url"], mode="accelerated", at="2026-09-29 05:40+07", speed=600)
    first, meta_first = export(server, "export_kpi", view="kpi_snapshot", time_from="2026-09-29",
                               time_to="2026-09-29")
    assert meta_first["clock_mode"] == "accelerated" and meta_first["sim_now"] < "2026-09-29T06:05:00+07:00"
    time.sleep(3.6)
    second, meta_second = export(server, "export_kpi", view="kpi_snapshot", time_from="2026-09-29",
                                 time_to="2026-09-29")
    assert meta_second["sim_now"] > "2026-09-29T06:05:00+07:00"
    assert len(first) == 0 and len(second) == 15 * 8  # snapshot 06:05: (12 điểm + 3 khu vực) × 8 KPI

    # Real: giờ thật (sau hết dữ liệu của slice) → đồng hồ dừng ở data_end, báo quality_flag.
    set_clock(built["admin_url"], mode="real")
    with lp.connect(built["admin_url"], autocommit=True) as conn:
        mode, sim_now, raw_now, data_end, clamped, now = conn.execute(
            "SELECT mode, sim_now, raw_now, data_end, clamped, now() FROM sim.clock_status()").fetchone()
    assert mode == "real" and abs((raw_now - now).total_seconds()) < 1
    assert clamped and sim_now == data_end
    _, meta = export(server, "export_nhu_cau_khu_vuc", view="ke_hoach_phan_bo")
    assert meta["quality_flag"] == "clock_at_data_end" and "hết dữ liệu" in meta["limitations"][0]


def test_isolation_is_enforced_by_postgres_roles(fleet):
    built, server, _ = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    a02 = server_module.DOMAINS["tinh_trang_xe"]
    # Bỏ qua danh mục view của server: role fleet_tool_a02 đọc view miền sạc → PostgreSQL từ chối.
    forged = server_module.Domain("tinh_trang_xe", "A02", a02.role, a02.url_env, (
        server_module.ViewSpec("api_ha_tang_sac.phien_sac", "ts_den", window_required=True),
        server_module.ViewSpec("api_nhu_cau_khu_vuc.nhu_cau_theo_gio", "ngay", True, window_required=True)))
    db = server_module.Database({"tinh_trang_xe": built["urls"]["tinh_trang_xe"]})
    for view in ("phien_sac", "nhu_cau_theo_gio"):
        with pytest.raises(server_module.ToolError) as error:
            server_module.export(db, forged, view, "2026-09-29", "2026-09-29")
        assert error.value.code == "permission_denied"
    for domain, target in (("tinh_trang_xe", "raw.vehicle_status_log"), ("kpi", "api_tinh_trang_xe.vehicle_status_log"),
                           ("nhu_cau_khu_vuc", "api_noti_bot.kpi_snapshot"), ("ha_tang_sac", "planning.charging_capacity")):
        with psycopg.connect(built["urls"][domain]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(*target.split("."))))
    # Không role tool nào được đọc raw hay sửa đồng hồ.
    for domain in built["urls"]:
        with psycopg.connect(built["urls"][domain]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE sim.clock_control SET mode = 'real'")
    # Qua MCP: view ngoài miền bị từ chối trước khi chạm DB.
    assert error_code(server, "export_tinh_trang_xe", view="api_ha_tang_sac.phien_sac", time_from="2026-09-29",
                      time_to="2026-09-29") == "unknown_view"


def test_describe_filters_limits_and_truncation(fleet):
    built, server, small = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    described = call(server, "describe_tinh_trang_xe")
    body = json.loads(described.content[0].text)
    assert body["sim_now"] == "2026-09-29T09:30:00+07:00" and body["dataset"]["kind"] == "slice"
    views = {item["view"]: item for item in body["views"]}
    assert len(views) == 6 and views["vehicle_status_log"]["window_required"] is True
    assert views["maintenance_due"]["rows_visible"] == 42 and "hint" in body
    assert views["bien_ban_giao_nhan"]["rows_visible"] == 10  # tình huống MVP: ts_du_kien 05:00
    # Spec 032 §4: từ điển dữ liệu của miền đi theo connector (tools/fleet_db/dictionary), bỏ chú thích HTML đầu file.
    assert body["dictionary"].startswith("# Từ điển dữ liệu") and "vehicle_status_log" in body["dictionary"]
    assert "<!--" not in body["dictionary"]
    kpi = json.loads(call(server, "describe_kpi").content[0].text)
    assert "kpi_snapshot" in kpi["dictionary"] and "tinh_trang_xe" not in kpi["dictionary"].split("\n")[0]
    detail = json.loads(call(server, "describe_tinh_trang_xe", view="vehicle_live_snapshot").content[0].text)
    columns = {column["name"]: column for column in detail["views"][0]["columns"]}
    assert columns["soc_pct"]["type"] == "numeric(5,1)" and "pin" in columns["soc_pct"]["comment"]

    rows, meta = export(server, "export_tinh_trang_xe", view="vehicle_live_snapshot", time_from="2026-09-29",
                        time_to="2026-09-29 09:00", filters='{"vehicle_id": ["TX0001", "TX0013"]}',
                        columns="vehicle_id,ts,soc_pct")
    assert set(rows[0]) == {"vehicle_id", "ts", "soc_pct"} and {row["vehicle_id"] for row in rows} == {"TX0001", "TX0013"}
    # 00:00…09:00 mỗi giờ (10 mốc) + mốc cảnh báo MVP 06:05 → 11 mốc mỗi xe.
    assert meta["rows"] == 22 and meta["filters"] == {"vehicle_id": ["TX0001", "TX0013"]}
    rows, meta = export(server, "export_tinh_trang_xe", view="vehicle_live_snapshot", time_from="2026-09-29",
                        time_to="2026-09-29", limit=5)
    assert len(rows) == 5 and meta["truncated"] is True and meta["truncated_reason"] == "row_limit"
    result = call(small, "export_tinh_trang_xe", view="vehicle_live_snapshot", time_from="2026-09-29",
                  time_to="2026-09-29")
    assert len(result.content[0].text.encode("utf-8")) <= 2000
    assert result.structured_content["truncated_reason"] == "byte_limit"
    assert "thu hẹp" in result.structured_content["limitations"][-1]
    assert error_code(server, "export_nhu_cau_khu_vuc", view="ke_hoach_phan_bo", filters='{"khong_co": 1}') == \
        "unknown_column"
    assert error_code(server, "export_nhu_cau_khu_vuc", view="ke_hoach_phan_bo", columns="diem_id,khong_co") == \
        "unknown_column"
    assert error_code(server, "export_nhu_cau_khu_vuc", view="nhu_cau_theo_gio", time_from="2026-09-29",
                      time_to="2026-09-29", filters='{"gio": "abc"}') == "invalid_filters"
