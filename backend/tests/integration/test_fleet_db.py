"""DB mock đội xe + connector fleet-db trên PostgreSQL thật (Spec 028 acceptance 1–3, Spec 035), dữ liệu = slice của bộ
sinh 21/09–14/10/2026 (8 ngày trước tình huống MVP 29/09, rồi 15 ngày "tương lai" gồm đợt E1 13/10).

1. Dựng lại: smoke test 002 đạt; cùng seed + cùng khoảng ngày → cùng digest; schema SQLite lệch → dừng và liệt kê chỗ
   lệch; slice bắt đầu giữa một đợt xe ngừng → lỗi. maintenance_due.due_at/latest_start nạp theo giờ VN.
2. Đồng hồ: frozen → export đúng dữ liệu tới mốc (số thực tế của giờ chưa kết thúc để trống); accelerated → gọi cách
   nhau có thêm dữ liệu; real theo giờ thật, không vượt hết dữ liệu (báo quality_flag). Dữ liệu tương lai (đợt E1, bằng
   chứng E2/E4 nằm sẵn trong bảng) chỉ hiện khi đồng hồ tới.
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
from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest
from psycopg import sql

from integrations.mcp_client import McpSettings, McpTarget, call_tool, remote_error_code, remote_error_message
from tests.fleet_support import (
    SLICE_FROM, SLICE_TO, fleet_db_name, load_fleet_db_server, load_fleet_db_tools, set_clock,
)

server_module = load_fleet_db_server()
lp = load_fleet_db_tools()
TOKEN = "test-fleet-db-integration"
VN = timezone(timedelta(hours=7))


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
    assert clock[2] == datetime(2026, 10, 15, tzinfo=VN)  # hết ngày cuối của slice (giờ VN)
    assert smoke_rows == 0
    counts = built["result"]["digest"]["tables"]
    days = (SLICE_TO - SLICE_FROM).days + 1
    # Telematics mỗi giờ tròn; nhu cầu mỗi giờ (cả số thực tế của ngày tương lai, view nhả theo đồng hồ); KPI 3 snapshot
    # mỗi ngày × 15 phạm vi (12 điểm + 3 khu vực) × 8 KPI, trừ ty_le_dap_ung_nhu_cau ở snapshot đầu tiên (ca đêm trước
    # ngày đầu không có trong slice); kế hoạch sạc đủ 92 ngày tương lai × 8 trạm × 24 giờ.
    assert counts["raw.vehicle_live_snapshot"]["rows"] == 400 * 24 * days
    assert counts["raw.nhu_cau_theo_gio"]["rows"] == 12 * 24 * days
    assert counts["derived.kpi_snapshot"]["rows"] == 3 * days * 15 * 8 - 15
    assert counts["planning.charging_capacity"]["rows"] == 92 * 8 * 24
    with lp.connect(built["admin_url"], autocommit=True) as conn:
        conn.execute("SET TIME ZONE 'Asia/Ho_Chi_Minh'")
        due = conn.execute("SELECT due_at, latest_start FROM derived.maintenance_due WHERE vehicle_id = 'TX0001' "
                           "AND hang_muc = 'bao_duong_dinh_ky'").fetchone()
    # Bộ sinh ghi hai cột này theo giờ địa phương ("2026-10-02 18:00:00") → nạp là 18:00 giờ VN, không phải UTC.
    assert due == (datetime(2026, 10, 2, 18, tzinfo=VN), datetime(2026, 10, 1, 14, tzinfo=VN))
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
        # Slice bắt đầu giữa đợt xe ngừng của tình huống MVP (từ 27/09) → KPI sẽ lệch bộ đủ → từ chối.
        with pytest.raises(lp.FleetDbError, match="nằm giữa đợt ngừng"):
            lp.build_sqlite(tmp_path / "fleet-crossing.sqlite", date(2026, 9, 29), date(2026, 9, 29),
                            progress=lambda _m: None)
        lite_path = tmp_path / "fleet-mismatch.sqlite"
        lp.build_sqlite(lite_path, SLICE_FROM, SLICE_FROM, progress=lambda _m: None)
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
    demand, meta = export(server, "fleet_export_demand", view="nhu_cau_theo_gio", time_from="2026-09-29",
                          time_to="2026-09-29", filters='{"diem_id": ["D01"]}')
    assert meta["sim_now"] == "2026-09-29T09:30:00+07:00" and meta["clock_mode"] == "frozen"
    assert [int(row["gio"]) for row in demand] == list(range(24))  # dự báo luôn thấy, sắp theo giờ
    assert all(row["so_chuyen_thuc_te"] != "" for row in demand if int(row["gio"]) < 9)
    assert all(row["so_chuyen_thuc_te"] == "" and row["so_yeu_cau_that_bai"] == "" for row in demand
               if int(row["gio"]) >= 9)  # giờ 9 kết thúc lúc 10:00 → chưa biết
    assert meta["rows"] == 24 and meta["truncated"] is False and meta["quality_flag"] == "ok"
    assert meta["time_filter"] == {"column": "ngay", "from": "2026-09-29", "to": "2026-09-29"}

    drivers, _ = export(server, "fleet_export_demand", view="tai_xe_san_sang", time_from="2026-09-28",
                        time_to="2026-09-29", filters='{"diem_id": "D01"}')
    known = {(row["ngay"], row["ca"]): row["so_tai_xe_thuc_te"] != "" for row in drivers}
    assert known[("2026-09-28", "dem")] and not known[("2026-09-29", "sang")]  # ca đêm 28 kết thúc 06:00 ngày 29

    status, meta = export(server, "fleet_export_vehicles", view="vehicle_status_log", time_from="2026-09-29",
                          time_to="2026-09-29")
    assert status and max(row["ts"] for row in status) <= "2026-09-29T09:30:00+07:00"
    assert meta["data_as_of"] == max(row["ts"] for row in status)
    kpi, meta = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-28", time_to="2026-09-29")
    assert max(row["ts"] for row in kpi) == "2026-09-29T06:00:00+07:00" == meta["data_as_of"]
    assert {row["ts"][11:16] for row in kpi} == {"06:00", "14:00", "22:00"}  # snapshot đầu mỗi ca
    assert {row["pham_vi"] for row in kpi} == {"diem", "khu_vuc"}
    assert "Khung thời gian vượt sim_now: phần sau sim_now chưa có dữ liệu." in meta["limitations"]
    sessions, _ = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-09-29 09:00",
                         time_to="2026-09-29 09:30")
    running = [row for row in sessions if row["ts_ket_thuc"] == ""]
    assert all(row["ts_den"] <= "2026-09-29T09:30:00+07:00" for row in sessions)
    assert all(row["ts_roi_tram"] == "" and row["kwh"] == "" for row in running)
    # Tình huống MVP (06:00): hàng chờ ở ST03 — xe đến 05:00, bắt đầu sạc 07:00+ → lúc 06:30 mốc bắt đầu còn trống.
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 06:30+07")
    queue, _ = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-09-29 04:00",
                      time_to="2026-09-29 06:30", filters='{"station_id": "ST03"}')
    waiting = [row for row in queue if row["session_id"].startswith("MVP-")]
    assert len(waiting) == 25 and all(row["ts_bat_dau"] == "" for row in waiting)
    due, meta = export(server, "fleet_export_vehicles", view="maintenance_due")
    assert meta["rows"] == 42 and {row["hang_muc"] for row in due} == {"bao_duong_dinh_ky", "dang_kiem"}
    first = next(row for row in due if row["vehicle_id"] == "TX0001")
    assert (first["due_at"], first["latest_start"]) == ("2026-10-02T18:00:00+07:00", "2026-10-01T14:00:00+07:00")
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 05:59+07")
    _, meta = export(server, "fleet_export_vehicles", view="maintenance_due")
    assert meta["rows"] == 0  # as_of 06:00 chưa tới


def test_accelerated_clock_adds_data_between_calls_and_real_clock_stops_at_data_end(fleet):
    built, server, _ = fleet
    # 1 giây thật = 10 phút mô phỏng; snapshot KPI 06:00 "đến" sau khoảng 2 giây.
    set_clock(built["admin_url"], mode="accelerated", at="2026-09-29 05:40+07", speed=600)
    first, meta_first = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-29",
                               time_to="2026-09-29")
    assert meta_first["clock_mode"] == "accelerated" and meta_first["sim_now"] < "2026-09-29T06:00:00+07:00"
    # Spec 052 A2: đồng hồ accelerated không khai phiên bản dữ liệu (dữ liệu "đến" giữa hai lời gọi).
    assert not (call(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-29",
                     time_to="2026-09-29").meta or {}).get("data_version")
    time.sleep(3.6)
    second, meta_second = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-29",
                                 time_to="2026-09-29")
    assert "2026-09-29T06:00:00+07:00" < meta_second["sim_now"] < "2026-09-29T14:00:00+07:00"
    assert len(first) == 0 and len(second) == 15 * 8  # snapshot 06:00: (12 điểm + 3 khu vực) × 8 KPI

    # Real: theo giờ thật; quá hết dữ liệu (data_end) → đồng hồ dừng ở data_end, báo quality_flag. Đặt tạm data_end
    # trước giờ thật để thử trần, không phụ thuộc ngày chạy test.
    set_clock(built["admin_url"], mode="real")
    with lp.connect(built["admin_url"], autocommit=True) as conn:
        original_end = conn.execute("SELECT data_end FROM sim.clock_control").fetchone()[0]
        mode, sim_now, raw_now, data_end, clamped, now = conn.execute(
            "SELECT mode, sim_now, raw_now, data_end, clamped, now() FROM sim.clock_status()").fetchone()
        assert mode == "real" and abs((raw_now - now).total_seconds()) < 1
        assert clamped == (now > data_end) and sim_now == min(raw_now, data_end)
        conn.execute("UPDATE sim.clock_control SET data_end = now() - interval '1 day'")
    try:
        with lp.connect(built["admin_url"], autocommit=True) as conn:
            sim_now, data_end, clamped = conn.execute(
                "SELECT sim_now, data_end, clamped FROM sim.clock_status()").fetchone()
        assert clamped and sim_now == data_end
        _, meta = export(server, "fleet_export_demand", view="ke_hoach_phan_bo")
        assert meta["quality_flag"] == "clock_at_data_end" and "hết dữ liệu" in meta["limitations"][0]
    finally:
        with lp.connect(built["admin_url"], autocommit=True) as conn:
            conn.execute("UPDATE sim.clock_control SET data_end = %s", (original_end,))


def visible(built, domain: str, query: str):
    """Kết quả một truy vấn trên view `api_*`, chạy bằng role của miền (quy tắc nhả dữ liệu do PostgreSQL áp)."""
    with psycopg.connect(built["urls"][domain]) as conn:
        return conn.execute(query).fetchone()[0]


def test_future_rows_stay_hidden_until_the_clock_reaches_them(fleet):
    """Bộ sinh ghi sẵn ngày tương lai (đợt E1 13/10: 3 cổng ST05 lỗi 03:00–10:00, 12 xe KV02 xếp hàng từ 04:30, bắt đầu
    sạc từ 06:20) và bằng chứng của E2 (lệnh sửa chữa, tồn kho MP007 từ 02/11) và E4 (biên bản 10/12); view chỉ nhả khi
    đồng hồ tới."""
    built, server, _ = fleet
    with lp.connect(built["admin_url"], autocommit=True) as conn:
        raw = conn.execute(
            "SELECT (SELECT count(*) FROM raw.phien_sac WHERE session_id LIKE 'E1-%'), "
            "(SELECT count(*) FROM raw.lenh_sua_chua WHERE wo_id LIKE 'E2-%'), "
            "(SELECT count(*) FROM raw.bien_ban_giao_nhan WHERE handover_id LIKE 'E4-%'), "
            "(SELECT count(*) FROM raw.ton_kho_phu_tung WHERE ma_phu_tung = 'MP007' AND ton_kho = 0)").fetchone()
    assert raw == (12, 2 * 22, 4, 1)  # dữ liệu tương lai nằm sẵn trong bảng (E2: 22 xe × 2 phiên bản lệnh)

    # Trước đợt E1 (02:59): chưa có lỗi cổng, phiên, KPI của ngày; dự báo thấy, số thực tế chỉ tới giờ đã kết thúc.
    set_clock(built["admin_url"], mode="frozen", at="2026-10-13 02:59+07")
    ports, meta = export(server, "fleet_export_charging", view="cong_sac_status_log", time_from="2026-10-13",
                         time_to="2026-10-13")
    assert ports == [] and meta["sim_now"] == "2026-10-13T02:59:00+07:00"
    sessions, _ = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-10-13",
                         time_to="2026-10-13", filters='{"station_id": "ST05"}')
    assert not [row for row in sessions if row["session_id"].startswith("E1-")]
    kpi, _ = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-10-13", time_to="2026-10-13")
    assert kpi == []
    demand, _ = export(server, "fleet_export_demand", view="nhu_cau_theo_gio", time_from="2026-10-13",
                       time_to="2026-10-13", filters='{"diem_id": "D06"}')
    assert len(demand) == 24 and all(row["so_chuyen_du_bao"] != "" for row in demand)
    assert [int(row["gio"]) for row in demand if row["so_chuyen_thuc_te"] != ""] == [0, 1]
    supply, _ = export(server, "fleet_export_demand", view="summary_cung_cau_ngay", time_from="2026-10-13",
                       time_to="2026-10-14", filters='{"diem_id": "D06"}')
    assert len(supply) == 6 and all(row["so_xe_can"] != "" and row["ty_le_dap_ung"] == "" for row in supply)
    drivers, _ = export(server, "fleet_export_demand", view="tai_xe_san_sang", time_from="2026-10-14",
                        time_to="2026-10-14", filters='{"diem_id": "D06"}')
    assert len(drivers) == 3 and all(row["so_tai_xe_dang_ky"] != "" and row["so_tai_xe_thuc_te"] == ""
                                     for row in drivers)
    plan, _ = export(server, "fleet_export_charging", view="planning_capacity", time_from="2026-12-30",
                     time_to="2026-12-30")
    assert len(plan) == 8 * 24  # kế hoạch sạc tới hết 92 ngày tương lai: luôn thấy
    assert visible(built, "tinh_trang_xe", "SELECT count(*) FROM api_tinh_trang_xe.lenh_sua_chua "
                                           "WHERE wo_id LIKE 'E2-%'") == 0
    assert visible(built, "tinh_trang_xe", "SELECT count(*) FROM api_tinh_trang_xe.bien_ban_giao_nhan "
                                           "WHERE handover_id LIKE 'E4-%'") == 0
    assert visible(built, "tinh_trang_xe", "SELECT ton_kho FROM api_tinh_trang_xe.ton_kho_phu_tung "
                                           "WHERE ma_phu_tung = 'MP007'") > 0  # phiên bản hết hàng (02/11) chưa tới

    # Đầu ca sáng 13/10 (06:00): 3 cổng lỗi từ 03:00; 12 xe đã đến, chưa bắt đầu sạc; snapshot KPI 06:00 thấy hàng chờ.
    set_clock(built["admin_url"], mode="frozen", at="2026-10-13 06:00+07")
    ports, _ = export(server, "fleet_export_charging", view="cong_sac_status_log", time_from="2026-10-13",
                      time_to="2026-10-13")
    assert sorted((row["port_id"], row["ts"], row["trang_thai"]) for row in ports) == [
        (port, "2026-10-13T03:00:00+07:00", "loi") for port in ("P33", "P35", "P37")]
    sessions, _ = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-10-13",
                         time_to="2026-10-13", filters='{"station_id": "ST05"}')
    queued = [row for row in sessions if row["session_id"].startswith("E1-")]
    assert len(queued) == 12 and all(row["ts_bat_dau"] == "" and row["kwh"] == "" for row in queued)
    kpi, _ = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-10-12", time_to="2026-10-13",
                    filters='{"scope_id": "KV02", "kpi": "so_xe_cho_sac"}')
    waiting = {row["ts"]: float(row["gia_tri"]) for row in kpi}
    assert waiting["2026-10-13T06:00:00+07:00"] >= 12 > waiting["2026-10-12T06:00:00+07:00"]
    stations, _ = export(server, "fleet_export_charging", view="summary_tram_theo_gio", time_from="2026-10-13",
                         time_to="2026-10-13", filters='{"station_id": "ST05"}')
    assert [int(row["gio"]) for row in stations] == list(range(6))  # giờ 6 chưa kết thúc
    assert int(stations[-1]["so_cong_hoat_dong"]) == 5

    # Sau đợt (12:00): cổng hoạt động lại lúc 10:00; mọi phiên E1 đã xong, có kWh.
    set_clock(built["admin_url"], mode="frozen", at="2026-10-13 12:00+07")
    ports, _ = export(server, "fleet_export_charging", view="cong_sac_status_log", time_from="2026-10-13",
                      time_to="2026-10-13")
    assert sorted(row["trang_thai"] for row in ports) == ["hoat_dong"] * 3 + ["loi"] * 3
    sessions, _ = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-10-13",
                         time_to="2026-10-13", filters='{"station_id": "ST05"}')
    done = [row for row in sessions if row["session_id"].startswith("E1-")]
    assert len(done) == 12 and all(row["kwh"] != "" and row["ts_roi_tram"] != "" for row in done)
    # Không vượt trần: đồng hồ quá ngày cuối của slice dừng ở data_end.
    set_clock(built["admin_url"], mode="frozen", at="2026-10-20 08:00+07")
    _, meta = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-10-14", time_to="2026-10-20")
    assert meta["sim_now"] == "2026-10-15T00:00:00+07:00" and meta["quality_flag"] == "clock_at_data_end"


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
    assert error_code(server, "fleet_export_vehicles", view="api_ha_tang_sac.phien_sac", time_from="2026-09-29",
                      time_to="2026-09-29") == "unknown_view"


def test_describe_filters_limits_and_truncation(fleet):
    built, server, small = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    described = call(server, "fleet_describe_vehicles")
    body = json.loads(described.content[0].text)
    assert body["sim_now"] == "2026-09-29T09:30:00+07:00" and body["dataset"]["kind"] == "slice"
    views = {item["view"]: item for item in body["views"]}
    assert len(views) == 7 and views["vehicle_status_log"]["window_required"] is True
    # View ảo trạng thái tại mốc: mỗi xe một dòng (400 xe có trạng thái tới sim_now), cột của view nguồn.
    assert views["vehicle_status_asof"]["as_of"] == {"source_view": "vehicle_status_log", "key": "vehicle_id",
                                                     "moment": "time_to"}
    assert views["vehicle_status_asof"]["rows_visible"] == 400 and views["vehicle_status_asof"]["window_required"] is False
    assert views["maintenance_due"]["rows_visible"] == 42 and "hint" in body
    assert views["bien_ban_giao_nhan"]["rows_visible"] == 10  # tình huống MVP: ts_du_kien 05:00
    # Spec 032 §4: từ điển dữ liệu của miền đi theo connector (tools/fleet_db/dictionary), bỏ chú thích HTML đầu file.
    assert body["dictionary"].startswith("# Từ điển dữ liệu") and "vehicle_status_log" in body["dictionary"]
    assert "<!--" not in body["dictionary"]
    kpi = json.loads(call(server, "fleet_describe_kpi").content[0].text)
    assert "kpi_snapshot" in kpi["dictionary"] and "tinh_trang_xe" not in kpi["dictionary"].split("\n")[0]
    detail = json.loads(call(server, "fleet_describe_vehicles", view="vehicle_live_snapshot").content[0].text)
    columns = {column["name"]: column for column in detail["views"][0]["columns"]}
    assert columns["soc_pct"]["type"] == "numeric(5,1)" and "pin" in columns["soc_pct"]["comment"]

    rows, meta = export(server, "fleet_export_vehicles", view="vehicle_live_snapshot", time_from="2026-09-29",
                        time_to="2026-09-29 09:00", filters='{"vehicle_id": ["TX0001", "TX0013"]}',
                        columns="vehicle_id,ts,soc_pct")
    # Spec 052 A1: cột khung đã áp luôn đi kèm (kể cả khi chọn cột).
    assert set(rows[0]) == {"vehicle_id", "ts", "soc_pct", "time_from", "time_to"}
    assert {row["vehicle_id"] for row in rows} == {"TX0001", "TX0013"}
    # 00:00…09:00 mỗi giờ: 10 mốc mỗi xe.
    assert meta["rows"] == 20 and meta["filters"] == {"vehicle_id": ["TX0001", "TX0013"]}
    rows, meta = export(server, "fleet_export_vehicles", view="vehicle_live_snapshot", time_from="2026-09-29",
                        time_to="2026-09-29", limit=5)
    assert len(rows) == 5 and meta["truncated"] is True and meta["truncated_reason"] == "row_limit"
    result = call(small, "fleet_export_vehicles", view="vehicle_live_snapshot", time_from="2026-09-29",
                  time_to="2026-09-29")
    assert len(result.content[0].text.encode("utf-8")) <= 2000
    assert result.structured_content["truncated_reason"] == "byte_limit"
    assert "thu hẹp" in result.structured_content["limitations"][-1]
    assert error_code(server, "fleet_export_demand", view="ke_hoach_phan_bo", filters='{"khong_co": 1}') == \
        "unknown_column"
    assert error_code(server, "fleet_export_demand", view="ke_hoach_phan_bo", columns="diem_id,khong_co") == \
        "unknown_column"
    assert error_code(server, "fleet_export_demand", view="nhu_cau_theo_gio", time_from="2026-09-29",
                      time_to="2026-09-29", filters='{"gio": "abc"}') == "invalid_filters"
    # Cột sai: lỗi kèm danh sách cột hợp lệ của đúng view (model tự sửa, không đoán lại).
    wrong = call(server, "fleet_export_vehicles", view="lenh_sua_chua", columns="wo_id,nguyen_nhan")
    message = remote_error_message(wrong)
    assert remote_error_code(wrong) == "unknown_column" and "nguyen_nhan" in message
    assert "trang_thai_con" in message and "ma_phu_tung" in message


def test_state_as_of_uses_full_history_and_matches_kpi_snapshot(fleet):
    """AB-03: trạng thái tại mốc = lần đổi trạng thái gần nhất ≤ mốc trên toàn lịch sử (không chỉ khung 24 giờ), khớp
    snapshot KPI tính sẵn (cùng quy tắc: sẵn sàng = SAN_SANG, DANG_CHAY, DANG_SAC; mẫu số = mọi xe của phạm vi)."""
    built, server, _ = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 09:30+07")
    points = ["D01", "D02", "D03", "D04"]
    rows, meta = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-09-29 06:00",
                        filters=json.dumps({"diem_id": points}))
    assert meta["as_of"] == "2026-09-29T06:00:00+07:00" and meta["view"] == "vehicle_status_asof"
    assert meta["rows"] == len(rows) == len({row["vehicle_id"] for row in rows})
    # Spec 052 A1: mốc đã áp nằm ở mọi dòng (cột `as_of`), file tự mô tả; hai mốc → hai giá trị khác nhau.
    assert {row["as_of"] for row in rows} == {"2026-09-29T06:00:00+07:00"}
    earlier, earlier_meta = export(server, "fleet_export_vehicles", view="vehicle_status_asof",
                                   time_to="2026-09-28 06:00", filters=json.dumps({"diem_id": points}))
    assert {row["as_of"] for row in earlier} == {earlier_meta["as_of"]} == {"2026-09-28T06:00:00+07:00"}
    # Spec 052 A2: đồng hồ frozen → khai phiên bản dữ liệu (sim_now + digest) trong `_meta`; cùng args → cùng kết quả.
    first = call(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-09-29 06:00",
                 filters=json.dumps({"diem_id": points}))
    again = call(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-09-29 06:00",
                 filters=json.dumps({"diem_id": points}))
    assert first.meta["data_version"] == again.meta["data_version"]
    assert first.meta["data_version"].startswith("2026-09-29T09:30:00+07:00|")
    assert first.content[0].text == again.content[0].text
    described = [call(server, "fleet_describe_vehicles", view="vehicle_status_asof") for _ in range(2)]
    assert described[0].content[0].text == described[1].content[0].text
    assert described[0].meta["data_version"] == first.meta["data_version"]
    assert all(row["ts"] <= "2026-09-29T06:00:00+07:00" for row in rows)
    # Có xe đổi trạng thái lần cuối trước khung 24 giờ: dựng từ log 28/09 06:00–29/09 06:00 sẽ mất các xe này.
    assert any(row["ts"] < "2026-09-28T06:00:00+07:00" for row in rows)
    window, _ = export(server, "fleet_export_vehicles", view="vehicle_status_log", time_from="2026-09-28 06:00",
                       time_to="2026-09-29 06:00", filters=json.dumps({"diem_id": points}))
    assert len({row["vehicle_id"] for row in window}) < len(rows)
    # View có khung thời gian: khung đã áp ở mọi dòng.
    assert {(row["time_from"], row["time_to"]) for row in window} == {
        ("2026-09-28T06:00:00+07:00", "2026-09-29T06:00:00+07:00")}

    kpi, _ = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-29 06:00", time_to="2026-09-29 06:00",
                    filters='{"pham_vi": "khu_vuc", "scope_id": "KV01"}')
    snapshot = {row["kpi"]: float(row["gia_tri"]) for row in kpi}
    state = [(row["trang_thai"], row["trang_thai_con"]) for row in rows]
    ready = sum(1 for status, _ in state if status in {"SAN_SANG", "DANG_CHAY", "DANG_SAC"})
    assert ready == snapshot["so_xe_san_sang"]
    assert round(100 * ready / len(rows), 2) == snapshot["ty_le_san_sang"]
    assert sum(1 for status, _ in state if status == "SUA_CHUA") == snapshot["so_xe_sua_chua"]
    assert state.count(("SUA_CHUA", "cho_phu_tung")) == snapshot["so_xe_cho_phu_tung"]
    assert sum(1 for status, _ in state if status == "CHO_SAC") == snapshot["so_xe_cho_sac"]
    assert sum(1 for status, _ in state if status == "KHOA_PHAP_LY") == snapshot["so_xe_khoa_phap_ly"]

    # filters áp lên trạng thái tại mốc (không lên log); time_from bị bỏ qua; mốc sau sim_now tính tại sim_now.
    repairing, meta = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_from="2026-09-01",
                             time_to="2026-09-29 06:00", filters=json.dumps({"diem_id": points, "trang_thai": "SUA_CHUA"}))
    assert len(repairing) == snapshot["so_xe_sua_chua"] and "time_from bỏ qua" in meta["limitations"][-1]
    _, meta = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-10-05")
    assert meta["as_of"] == "2026-09-29T09:30:00+07:00" and meta["rows"] == 400
    assert any("sau sim_now" in item for item in meta["limitations"])
    # Mốc chỉ có ngày = hết ngày đó (không tính 00:00 hôm sau).
    _, meta = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-09-28")
    assert meta["time_filter"] == {"column": "ts", "as_of_exclusive": "2026-09-29T00:00:00+07:00"}
