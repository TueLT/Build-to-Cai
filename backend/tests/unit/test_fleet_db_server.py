"""MCP server fleet-db (Spec 028 §3, Spec 035) và bộ nạp DB mock đội xe (§1) — phần không cần PostgreSQL.

Server chạy trong thread không có kết nối DB (như khi chưa `fleet:db:setup`): kiểm danh sách tool qua client MCP của cAI
(bearer, chỉ đọc, inputSchema phẳng), lỗi có cấu trúc, kiểm tham số trước khi chạm DB (view ngoài miền, bắt buộc khung
thời gian, filters JSON), điều kiện thời gian, danh mục view khớp 011 và bộ sinh v3, phát hiện schema SQLite ↔ PostgreSQL
lệch. Phần chạy trên PostgreSQL thật: tests/integration/test_fleet_db.py.
"""

import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone

import httpx2
import pytest
from mcp.types import CallToolResult, TextContent

from domain.payload_schema import schema_issues
from integrations.mcp_client import (
    REMOTE_MESSAGE_MAX_CHARS, McpSettings, McpTarget, call_tool, list_tools, remote_error_code, remote_error_message,
)
from tests.fleet_support import FLEET_DB_DIR, FLEET_TEMPLATE, load_fleet_db_server, load_fleet_db_tools

server_module = load_fleet_db_server()
lp = load_fleet_db_tools()
VN = timezone(timedelta(hours=7))
DOMAINS = ("tinh_trang_xe", "ha_tang_sac", "nhu_cau_khu_vuc", "kpi")


@pytest.fixture(scope="module")
def server():
    running = server_module.start_in_thread(token="test-fleet-db-token", urls={})
    yield running
    running.stop()


def target(server, token="test-fleet-db-token") -> McpTarget:
    return McpTarget(url=server.url, origin=server.origin, host="127.0.0.1", port=server.port,
                     headers={"Authorization": f"Bearer {token}"})


METRIC_TOOLS = {"fleet_get_readiness": "tinh_trang_xe", "fleet_list_unready_vehicles": "tinh_trang_xe",
                "fleet_get_station_metrics": "ha_tang_sac", "fleet_get_demand_fulfillment": "nhu_cau_khu_vuc",
                # Spec 067 §2 (sửa 13/10/2026): spec dashboard từ bảng KPI, miền kpi.
                "fleet_get_dashboard": "kpi"}


def test_tools_are_per_domain_read_only_and_flat(server):
    tools = {tool.name: tool for tool in list_tools(target(server), McpSettings.from_env())}
    # Spec 063: `fleet_<verb>_<miền tiếng Anh>`; khóa miền (tên schema/role DB) giữ nguyên.
    assert set(tools) == {f"fleet_{kind}_{server_module.TOOL_SLUGS[domain]}" for kind in ("describe", "export")
                          for domain in DOMAINS} | set(METRIC_TOOLS)
    assert server_module.TOOL_SLUGS == {"tinh_trang_xe": "vehicles", "ha_tang_sac": "charging",
                                        "nhu_cau_khu_vuc": "demand", "kpi": "kpi"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False
        properties = tool.input_schema["properties"]
        assert all(spec.get("type") in {"string", "integer", "number", "boolean"} and "default" not in spec
                   for spec in properties.values())
        # inputSchema nằm trong tập con cAI nhận (pin lúc seed): không keyword ngoài tập con, không tham số bắt buộc mới.
        assert not schema_issues(tool.input_schema), (tool.name, schema_issues(tool.input_schema))
    for name, domain in METRIC_TOOLS.items():
        assert tools[name].description.startswith(server_module.DOMAINS[domain].agent)
        assert not tools[name].input_schema.get("required")
    export = tools["fleet_export_vehicles"].input_schema
    assert export["required"] == ["view"]
    assert set(export["properties"]) == {"view", "time_from", "time_to", "filters", "columns", "limit"}
    assert "required" not in tools["fleet_describe_kpi"].input_schema or not tools["fleet_describe_kpi"].input_schema["required"]


def test_bearer_required(server):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert httpx2.post(server.url, json=body).status_code == 401
    assert httpx2.post(server.url, json=body, headers={"Authorization": "Bearer sai"}).status_code == 401


def test_errors_are_structured_and_arguments_checked_before_db(server):
    settings = McpSettings.from_env()

    def code(tool, args):
        result = call_tool(target(server), settings, tool, args)
        assert result.is_error
        return remote_error_code(result)

    # Không có URL DB (chưa setup) → database_unavailable, server không chết.
    assert code("fleet_export_demand", {"view": "ke_hoach_phan_bo"}) == "database_unavailable"
    assert code("fleet_describe_kpi", {}) == "database_unavailable"
    # Kiểm tham số không cần DB.
    assert code("fleet_export_vehicles", {"view": "phien_sac"}) == "unknown_view"
    assert code("fleet_export_vehicles", {"view": "api_ha_tang_sac.phien_sac"}) == "unknown_view"
    assert code("fleet_export_vehicles", {"view": "vehicle_status_log"}) == "time_window_required"
    assert code("fleet_export_vehicles", {"view": "vehicle_status_log", "time_from": "2026-09-29"}) == \
        "time_window_required"
    assert code("fleet_export_kpi", {"view": "kpi_snapshot", "time_from": "29/09/2026", "time_to": "2026-09-29"}) == \
        "invalid_time"
    assert code("fleet_export_kpi", {"view": "kpi_snapshot", "time_from": "2026-09-29", "time_to": "2026-09-28"}) == \
        "invalid_time"
    assert code("fleet_export_demand", {"view": "ke_hoach_phan_bo", "filters": "diem_id=D01"}) == "invalid_filters"
    assert code("fleet_export_demand", {"view": "ke_hoach_phan_bo", "filters": '{"diem_id": {"$ne": 1}}'}) == \
        "invalid_filters"
    # Danh mục ổn định (geo, calendar…) là Google Sheet trên Drive, không còn là view của fleet-db (Spec 035).
    assert code("fleet_export_vehicles", {"view": "vehicle_master"}) == "unknown_view"
    # View ảo trạng thái tại mốc: bắt buộc time_to (mốc), kiểm trước khi chạm DB.
    assert code("fleet_export_vehicles", {"view": "vehicle_status_asof", "time_from": "2026-09-28"}) == \
        "time_window_required"
    # Lỗi kèm lời giải thích để model tự sửa: view sai → liệt kê view hợp lệ (gồm view ảo).
    result = call_tool(target(server), settings, "fleet_export_vehicles", {"view": "vehicle_master"})
    message = remote_error_message(result)
    assert "vehicle_status_log" in message and "vehicle_status_asof" in message


def test_remote_error_message_is_one_capped_line():
    def result(text):
        return CallToolResult(content=[TextContent(type="text", text=text)], isError=True)

    body = json.dumps({"error": {"code": "unknown_column", "message": "cột sai\n\x1bcột: a, b" + "x" * 900}})
    message = remote_error_message(result(body))
    assert message.startswith("cột sai cột: a, b") and "\n" not in message and "\x1b" not in message
    assert len(message) == REMOTE_MESSAGE_MAX_CHARS and message.endswith("…")
    assert remote_error_message(result("không phải JSON")) is None
    assert remote_error_message(result('{"error": {"code": "x"}}')) is None


def test_filters_parse_to_equality_lists_only():
    parse = server_module.parse_filters
    assert parse("") == {}
    assert parse(None) == {}
    assert parse({"diem_id": ["D01"]}) == {"diem_id": ["D01"]}  # gọi trực tiếp với object (không qua cAI)
    assert parse('{"diem_id": ["D01", "D02"], "gio": 7, "bat": true, "trang_thai_con": null}') == {
        "diem_id": ["D01", "D02"], "gio": ["7"], "bat": ["true"], "trang_thai_con": None}
    for bad in ('["D01"]', '{"a": []}', '{"a": [[1]]}', '{"a": {"b": 1}}', "không phải json"):
        with pytest.raises(server_module.ToolError) as error:
            parse(bad)
        assert error.value.code == "invalid_filters"
    with pytest.raises(server_module.ToolError):
        parse(json.dumps({f"c{i}": 1 for i in range(server_module.MAX_FILTER_KEYS + 1)}))


def test_time_window_semantics():
    moment = server_module.parse_moment
    day = moment("2026-09-29", "time_to")
    assert day.date_only and day.value == datetime(2026, 9, 29, tzinfo=VN)
    assert moment("2026-09-29 06:00", "x").value == datetime(2026, 9, 29, 6, tzinfo=VN)
    assert moment("2026-09-28T23:00:00Z", "x").value == datetime(2026, 9, 29, 6, tzinfo=VN)
    assert moment("  ", "x") is None
    spec = server_module.DOMAINS["tinh_trang_xe"].views[0]
    assert spec.short == "vehicle_status_log"
    # Ngày trọn vẹn: mốc cuối chỉ có ngày → < 0:00 hôm sau; mốc có giờ → tính cả mốc.
    _, params, applied = server_module.time_conditions(spec, moment("2026-09-28", "a"), day)
    assert params == [datetime(2026, 9, 28, tzinfo=VN), datetime(2026, 9, 30, tzinfo=VN)]
    assert applied["to_exclusive"] == "2026-09-30T00:00:00+07:00"
    _, params, applied = server_module.time_conditions(spec, None, moment("2026-09-29 06:00", "b"))
    assert params == [datetime(2026, 9, 29, 6, tzinfo=VN)] and applied["to"] == "2026-09-29T06:00:00+07:00"
    daily = server_module.DOMAINS["nhu_cau_khu_vuc"].views[0]
    assert daily.short == "nhu_cau_theo_gio"
    _, params, _ = server_module.time_conditions(daily, moment("2026-09-28 23:00", "a"), day)
    assert params == [date(2026, 9, 28), date(2026, 9, 29)]


def test_view_catalog_covers_every_api_view_once_and_matches_generator_views():
    """Danh mục view của server = view api_* của 011 = view `api_<miền>__<bảng>` của fleet_schema.sql v3 (Spec 035)."""
    sql = (FLEET_DB_DIR / "schema" / "011_platform_access.sql").read_text(encoding="utf-8")
    platform_views = set(re.findall(r"CREATE VIEW (api_\w+\.\w+)", sql))
    lite = (FLEET_DB_DIR / "fleet_schema.sql").read_text(encoding="utf-8-sig")
    generator_views = {name.replace("__", ".", 1) for name in re.findall(r"CREATE VIEW (api_\w+)", lite)}
    catalog = [spec.name for domain in server_module.DOMAINS.values() for spec in domain.views]
    assert len(catalog) == len(set(catalog)) == 15
    assert set(catalog) == platform_views == generator_views
    # Mỗi miền chỉ có view trong schema của role miền đó.
    schemas = {key: {spec.name.split(".")[0] for spec in domain.views} for key, domain in server_module.DOMAINS.items()}
    assert schemas == {"tinh_trang_xe": {"api_tinh_trang_xe"}, "ha_tang_sac": {"api_ha_tang_sac"},
                       "nhu_cau_khu_vuc": {"api_nhu_cau_khu_vuc"}, "kpi": {"api_noti_bot"}}
    roles = {domain.role for domain in server_module.DOMAINS.values()}
    assert roles == {"fleet_tool_a02", "fleet_tool_a03", "fleet_tool_a04", "fleet_tool_a05"}
    assert {role for role in roles} <= set(lp.LOGINS)
    # Mọi view có cột thời gian thì có quy tắc nhả dữ liệu; view tĩnh duy nhất là kế hoạch phân bổ.
    static = [spec.short for domain in server_module.DOMAINS.values() for spec in domain.views if spec.time_column is None]
    assert static == ["ke_hoach_phan_bo"]


def test_schema_mismatches_are_listed_not_guessed():
    pg = {"raw.geo": [lp.PgColumn("diem_id", "text"), lp.PgColumn("lat", "numeric")],
          "raw.calendar": [lp.PgColumn("ngay", "date")]}
    lite = {"raw.geo": ["diem_id", "latitude"], "raw.thoi_tiet": ["ngay"]}
    assert lp.schema_mismatches(lite, pg) == [
        "bảng raw.calendar: có trong PostgreSQL (001), không có trong SQLite",
        "bảng raw.thoi_tiet: có trong SQLite, không có trong PostgreSQL (001)",
        "cột raw.geo.lat: có trong PostgreSQL, không có trong SQLite",
        "cột raw.geo.latitude: có trong SQLite, không có trong PostgreSQL"]
    assert lp.schema_mismatches({"raw.geo": ["lat", "diem_id"]}, {"raw.geo": pg["raw.geo"]}) == []


def test_generator_tables_match_team_schema_by_name(tmp_path):
    """Bộ sinh SQLite của team AI và 001_schema.sql cùng bảng/cột (so tên, không cần PostgreSQL)."""
    db = sqlite3.connect(tmp_path / "schema.sqlite")
    schema = (FLEET_DB_DIR / "fleet_schema.sql").read_text(encoding="utf-8-sig").split("CREATE INDEX", 1)[0]
    db.executescript(schema)
    sqlite_side = lp.sqlite_tables(db)
    db.close()
    sql = (FLEET_DB_DIR / "schema" / "001_schema.sql").read_text(encoding="utf-8")
    pg_side = {}
    for table, body in re.findall(r"CREATE TABLE (\w+\.\w+) \((.*?)\n\);", sql, re.S):
        columns = [match.group(1) for match in re.finditer(r"^\s{4}(\w+)\s+\w", body, re.M)
                   if match.group(1) not in {"PRIMARY", "CHECK", "UNIQUE"}]
        pg_side[table] = [lp.PgColumn(name, "") for name in columns]
    assert lp.schema_mismatches(sqlite_side, pg_side) == []


def test_loader_covers_generator_horizon_and_local_time_columns():
    """Bộ đủ = lịch sử + 92 ngày tương lai; due_at/latest_start của maintenance_due (bộ sinh ghi giờ địa phương) nạp kèm
    +07:00; mỗi lần nạp bộ sinh là một module riêng (slice thay daily_data không lan sang lần khác)."""
    generator = lp.load_generator()
    assert lp.day_range(generator) == (date(2025, 8, 30), date(2026, 12, 30))
    assert (generator.END, generator.HORIZON_DAYS) == (date(2026, 9, 29), 92)
    other = lp.load_generator()
    other.daily_data = None
    assert generator.daily_data is not None and other is not generator
    lite = (FLEET_DB_DIR / "fleet_schema.sql").read_text(encoding="utf-8-sig")
    maintenance = re.search(r"CREATE TABLE derived__maintenance_due\((.*?)\);", lite, re.S).group(1)
    assert set(lp.LOCAL_TIME_COLUMNS) == {"derived.maintenance_due"}
    assert all(f"{column} TEXT" in maintenance for column in lp.LOCAL_TIME_COLUMNS["derived.maintenance_due"])
    convert = lp._converter("timestamp with time zone", local_time=True)
    assert convert("2026-10-02 18:00:00") == "2026-10-02 18:00:00+07:00" and convert(None) is None
    assert lp._converter("timestamp with time zone") is None
    summary = lp.describe_sqlite_verify({"status": "PASS", "tables": 15, "api_views": 15, "reference_csv": 13,
                                         "future_alerts": {"episodes": {"E1": ["R01", "R05"]}, "kinds": {"moi": 3},
                                                           "background_days": ["2026-10-01"]}})
    assert summary[0] == "PASS: 15 bảng, 15 view, 13 CSV danh mục" and "E1" in summary[1]


def test_urls_and_credentials_helpers(tmp_path, monkeypatch):
    url = lp.with_database("postgresql://cai:pw@127.0.0.1:5433/postgres", "fleet_mock", role="fleet_tool_a02")
    assert url == "postgresql://cai:pw@127.0.0.1:5433/fleet_mock?options=-c%20role%3Dfleet_tool_a02"
    assert lp.with_database("postgresql://cai:pw@h:1/x", "y", user="u", password="a/b") == "postgresql://u:a%2Fb@h:1/y"
    credentials = tmp_path / "credentials.env"
    credentials.write_text("# chú thích\nCAI_FLEET_DB_URL_A02=postgresql://u:p@h/db\nCAI_FLEET_DB_URL_A03=\n",
                           encoding="utf-8")
    monkeypatch.setenv("CAI_FLEET_DB_CREDENTIALS_FILE", str(credentials))
    monkeypatch.setenv("CAI_FLEET_DB_URL_A05", "postgresql://env/db")
    assert server_module.urls_from_env() == {"tinh_trang_xe": "postgresql://u:p@h/db", "kpi": "postgresql://env/db"}
    monkeypatch.setenv("CAI_FLEET_DB_NAME", "Bad-Name")
    with pytest.raises(lp.FleetDbError):
        lp.db_name()
    monkeypatch.setenv("CAI_SANDBOX_MAX_FILE_BYTES", "0")
    with pytest.raises(ValueError):
        server_module.max_file_bytes_from_env()


# --- Spec 052 A: export tự mô tả, phiên bản dữ liệu ---


def _clock(mode: str, digest: str | None = "abcdef0123456789"):
    dataset = {"kind": "v3", "first_day": "2026-09-01", "last_day": "2026-09-30", "digest": digest} if digest else None
    return server_module.Clock(mode, datetime(2026, 9, 29, 6, 10, tzinfo=VN), None, False, dataset)


def test_data_version_only_declared_under_frozen_clock():
    assert _clock("frozen").data_version() == "2026-09-29T06:10:00+07:00|abcdef0123456789"
    assert _clock("accelerated").data_version() is None and _clock("real").data_version() is None
    assert _clock("frozen", digest=None).data_version() is None
    payload = {"clock_mode": "frozen", "sim_now": "2026-09-29T06:10:00+07:00", "dataset": {"digest": "abc"}}
    assert server_module.describe_data_version(payload) == "2026-09-29T06:10:00+07:00|abc"
    assert server_module.describe_data_version({**payload, "clock_mode": "accelerated"}) is None


class _Cursor:
    def __init__(self, rows):
        self.rows = rows
        self.itersize = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params):
        pass

    def __iter__(self):
        return iter(self.rows)


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def cursor(self, name):
        return _Cursor(self.rows)


def test_csv_carries_applied_moment_columns_on_every_row():
    chosen = [server_module.Column("vehicle_id", "text", None), server_module.Column("trang_thai", "text", None)]
    rows = [("X1", "san_sang"), ("X2", "sua_chua")]
    result = server_module._stream_csv(_Conn(rows), None, [], chosen, row_limit=10, max_bytes=10_000,
                                       time_column=None, cutoff="", extra=[("as_of", "2026-09-28T06:00:00+07:00")])
    lines = result.text.strip().splitlines()
    assert lines[0] == "vehicle_id,trang_thai,as_of"
    assert lines[1:] == ["X1,san_sang,2026-09-28T06:00:00+07:00", "X2,sua_chua,2026-09-28T06:00:00+07:00"]
    window = server_module._stream_csv(_Conn(rows[:1]), None, [], chosen, row_limit=10, max_bytes=10_000,
                                       time_column=None, cutoff="",
                                       extra=[("time_from", "2026-09-28"), ("time_to", ""), ("vehicle_id", "x")])
    assert window.text.splitlines() == ["vehicle_id,trang_thai,time_from,time_to", "X1,san_sang,2026-09-28,"]


# --- Tool chỉ số (Spec 028, bổ sung 07/10/2026) ---


def test_metric_tools_check_arguments_before_db(server):
    settings = McpSettings.from_env()

    def code(tool, args):
        result = call_tool(target(server), settings, tool, args)
        assert result.is_error
        return remote_error_code(result)

    # Tham số sai → lỗi có cấu trúc trước khi chạm DB; tham số đúng nhưng chưa có URL DB → database_unavailable.
    assert code("fleet_get_readiness", {"moc": "29/09/2026"}) == "invalid_time"
    assert code("fleet_get_readiness", {"nhom_diem": "khu vực 1"}) == "invalid_argument"
    assert code("fleet_get_readiness", {"nhom_diem": '{"Nhóm": []}'}) == "invalid_argument"
    assert code("fleet_list_unready_vehicles", {"diem_id": "D01,'x'--"}) == "invalid_argument"
    assert code("fleet_get_demand_fulfillment", {"ca": "toi"}) == "invalid_argument"
    assert code("fleet_get_station_metrics", {"moc": "2026-13-01"}) == "invalid_time"
    assert code("fleet_get_dashboard", {"ngay": "29/09/2026"}) == "invalid_time"
    for tool in METRIC_TOOLS:
        assert code(tool, {}) == "database_unavailable"


def test_scope_arguments_parse_to_id_lists_and_groups():
    ids, groups = server_module.parse_ids, server_module.parse_groups
    assert ids("", "x") == [] and ids(None, "x") == []
    assert ids("A1, B2;C3  A1", "x") == ["A1", "B2", "C3"]
    assert ids('["A1", "B2"]', "x") == ["A1", "B2"]
    assert groups('{"Nhóm 1": ["A1", "A2"], "Nhóm 2": "B1,B2"}') == {"Nhóm 1": ["A1", "A2"], "Nhóm 2": ["B1", "B2"]}
    assert groups({"G": ["A1"]}) == {"G": ["A1"]} and groups("") == {}
    for bad in ('["A1"]', '{"G": {"x": 1}}', '{"": ["A1"]}', "không phải json"):
        with pytest.raises(server_module.ToolError) as error:
            groups(bad)
        assert error.value.code == "invalid_argument"
    with pytest.raises(server_module.ToolError):
        ids("A1,'B2'", "x")


def test_readiness_follows_skill_definition_and_breakdown_sums_to_100():
    """Skill computing-vehicle-metrics: sẵn sàng = SAN_SANG, DANG_CHAY, DANG_SAC; CHO_SAC và mọi trạng thái khác là chưa sẵn
    sàng; mẫu số = mọi xe; phân rã theo (trang_thai, trang_thai_con), tỷ trọng tổng đúng 100."""
    def rows(*states):
        return [{"vehicle_id": f"V{i}", "diem_id": "P1", "trang_thai": status, "trang_thai_con": sub,
                 "ts": datetime(2026, 1, 1, tzinfo=VN)} for i, (status, sub) in enumerate(states)]

    now = rows(("SAN_SANG", None), ("DANG_CHAY", None), ("DANG_SAC", None), ("CHO_SAC", "q"), ("SUA_CHUA", "a"),
               ("SUA_CHUA", "a"), ("SUA_CHUA", "b"), ("LA", None))
    metric = server_module.readiness(now)
    assert (metric["tong_xe"], metric["so_xe_san_sang"], metric["so_xe_chua_san_sang"]) == (8, 3, 5)
    assert metric["ty_le_san_sang"] == 37.5
    breakdown = metric["phan_ra_chua_san_sang"]
    assert breakdown[0] == {"trang_thai": "SUA_CHUA", "trang_thai_con": "a", "nhan": "Sửa chữa – a", "so_xe": 2,
                            "ty_trong": 40.0}
    # Artifact hiện `nhan` (Spec 068 §8.0): tên đọc được, không phải mã trạng thái.
    assert server_module.status_label("SUA_CHUA", "cho_phu_tung") == "Sửa chữa – chờ phụ tùng"
    assert server_module.status_label("CHO_SAC", "xep_hang") == "Chờ sạc"
    assert server_module.status_label("LA", None) == "La"
    assert {(item["trang_thai"], item["trang_thai_con"]) for item in breakdown} == {
        ("SUA_CHUA", "a"), ("SUA_CHUA", "b"), ("CHO_SAC", "q"), ("LA", None)}
    assert round(sum(item["ty_trong"] for item in breakdown), 1) == 100.0
    # Làm tròn theo phần dư lớn nhất: 1/3 + 1/3 + 1/3 vẫn tổng 100,0.
    assert sum(server_module._shares([1, 1, 1])) == 100.0 and server_module._shares([]) == []
    assert server_module.readiness([])["ty_le_san_sang"] is None
    before = server_module.readiness(rows(("SAN_SANG", None), ("SUA_CHUA", "a"), ("CHO_SAC", "q")))
    change = server_module.readiness_change(metric, before)
    assert change["so_xe_chua_san_sang"] == 3 and change["ty_le_san_sang_diem_phan_tram"] == round(37.5 - 33.33, 2)
    assert {"trang_thai": "SUA_CHUA", "trang_thai_con": "a", "moc": 2, "moc_so_sanh": 1, "chenh": 1} in change["theo_nhom"]
    assert [item["chenh"] for item in change["theo_nhom"]] == [1, 1, 1, 0]  # tăng nhiều nhất đứng trước
    assert sum(item["chenh"] for item in change["theo_nhom"]) == change["so_xe_chua_san_sang"]


def test_shift_hours_follow_the_dictionary():
    day = date(2026, 9, 28)
    shift = server_module._shift_of
    assert [shift(day, day, hour) for hour in (5, 6, 13, 14, 21, 22, 23)] == [
        None, "sang", "sang", "chieu", "chieu", "dem", "dem"]
    nxt = day + timedelta(days=1)
    assert [shift(day, nxt, hour) for hour in (0, 5, 6)] == ["dem", "dem", None]  # ca đêm kết thúc 06:00 hôm sau
    assert server_module._p90([5.0, 1.0, 9.0, 3.0]) == 9.0 and server_module._p90([]) is None


def test_conventions_come_from_the_server_constants():
    """`quy_uoc` của describe (cần PostgreSQL nên kiểm `conventions()` trực tiếp): sinh từ hằng số, không chép số."""
    sm = server_module
    common = sm.conventions("nhu_cau_khu_vuc")
    assert set(common) == {"mui_gio_du_lieu", "ca", "gio_moi_ca"}  # miền nhu cầu: không thêm quy tắc nghiệp vụ
    assert common["mui_gio_du_lieu"] == "Asia/Ho_Chi_Minh" and sm.VN.utcoffset(None) == timedelta(hours=7)
    assert common["ca"] == [
        {"ca": name, "bat_dau": f"{begin % 24:02d}:00", "ket_thuc": f"{end % 24:02d}:00", "sang_ngay_hom_sau": end > 24}
        for name, (begin, end) in sm.SHIFTS.items()]
    assert [shift["ca"] for shift in common["ca"]] == ["sang", "chieu", "dem"]
    assert common["ca"][-1] == {"ca": "dem", "bat_dau": "22:00", "ket_thuc": "06:00", "sang_ngay_hom_sau": True}
    assert common["gio_moi_ca"] == 8 and all(end - begin == common["gio_moi_ca"] for begin, end in sm.SHIFTS.values())

    for key in DOMAINS:  # mọi miền có phần chung
        assert {k: sm.conventions(key)[k] for k in common} == common
    assert sm.conventions("tinh_trang_xe")["trang_thai_san_sang"] == list(sm.READY_STATUSES)
    charging = sm.conventions("ha_tang_sac")
    assert charging["nghen"] == {"lap_day_toi_thieu_pct": sm.CONGESTED_FILL, "can_co_xe_cho": True}
    assert charging["phut_mien_tru_do_qua_gio"] == sm.OVERSTAY_GRACE_MINUTES == 10 and charging["p90"] == "nearest-rank"
    assert sm.conventions("kpi")["gio_snapshot"] == ["06:00", "14:00", "22:00"]
    assert sm.conventions("kpi")["gio_snapshot"] == [f"{begin % 24:02d}:00" for begin, _ in sm.SHIFTS.values()]
    json.dumps({key: sm.conventions(key) for key in DOMAINS})  # tuần tự hóa được


def test_shift_texts_are_generated_from_shifts():
    sm = server_module
    assert sm.shift_hours_text() == "sang 06–14, chieu 14–22, dem 22–06 hôm sau"
    assert sm.shift_ends_text("dem") == "06:00 hôm sau" and sm.shift_starts_text() == "06:00, 14:00, 22:00"
    assert sm.DOMAINS["kpi"].views[0].release.endswith("(snapshot đầu mỗi ca: 06:00, 14:00, 22:00).")


# --- Tool dashboard (Spec 067 §2, Spec 068 §8.2) ---


def _morning_rows(day: date, points: dict, areas: dict) -> list[dict]:
    ts = datetime(day.year, day.month, day.day, 6, tzinfo=VN)
    return [{"ts": ts, "pham_vi": level, "scope_id": scope, "kpi": kpi, "gia_tri": value}
            for level, scopes in (("diem", points), ("khu_vuc", areas)) for scope, values in scopes.items()
            for kpi, value in values.items()]


def _scope(ready: int, repair: int = 0, parts: int = 0, charging: int = 0, locked: int = 0,
           demand: float | None = None) -> dict:
    values = {"so_xe_san_sang": ready, "so_xe_sua_chua": repair, "so_xe_cho_phu_tung": parts, "so_xe_bao_duong": 0,
              "so_xe_cho_sac": charging, "so_xe_khoa_phap_ly": locked,
              "ty_le_san_sang": round(100 * ready / (ready + repair + charging + locked), 2)}
    return values | ({"ty_le_dap_ung_nhu_cau": demand} if demand is not None else {})


def test_dashboard_data_weights_fleet_totals_and_shapes_the_json_the_card_binds_to():
    """Toàn đội = cộng cấp điểm, tỷ lệ = Σ sẵn sàng / Σ tổng xe (không trung bình tỷ lệ); khu vực giữ nguyên số của
    snapshot; so sánh 06:00 hôm trước; đáp ứng = khu vực thấp nhất (snapshot không có số chuyến nên không có toàn đội);
    lý do chia hết xe chưa sẵn sàng; xu hướng 7 ngày."""
    day = date(2026, 9, 29)
    # P1: 9/10 xe sẵn sàng, P2: 15/30 → trung bình tỷ lệ 70 %, đúng là 24/40 = 60 %.
    rows = _morning_rows(day, {"P1": _scope(9, repair=1, parts=1), "P2": _scope(15, repair=5, charging=8, locked=2)},
                         {"A": _scope(9, repair=1, parts=1, demand=97.5),
                          "B": _scope(15, repair=5, charging=8, locked=2, demand=91.0)})
    rows += _morning_rows(day - timedelta(days=1), {"P1": _scope(10), "P2": _scope(20, charging=10)},
                          {"A": _scope(10, demand=99.0), "B": _scope(20, charging=10, demand=93.5)})
    index = server_module.snapshot_index(rows)
    at = datetime(2026, 9, 29, 6, tzinfo=VN)
    body, notes = server_module.dashboard_data(index, at)
    assert notes == [] and "spec" not in body  # JSON dữ liệu, không còn spec trình bày
    assert (body["data_as_of"], body["snapshot_so_sanh"]) == ("2026-09-29T06:00:00+07:00", "2026-09-28T06:00:00+07:00")
    assert body["moc"] == {"tong_xe": 40, "so_xe_san_sang": 24, "so_xe_sua_chua": 6, "so_xe_bao_duong": 0,
                           "so_xe_cho_sac": 8, "so_xe_khoa_phap_ly": 2, "so_xe_cho_phu_tung": 1, "ty_le_san_sang": 60.0}
    assert body["so_sanh"]["ty_le_san_sang"] == 75.0 and body["so_sanh"]["so_xe_cho_sac"] == 10
    assert body["dap_ung"] == {"ty_le": 91.0, "so_sanh": 93.5, "nhan": "thấp nhất: B; ca đêm qua"}
    assert body["khu_vuc"][1] == {"id": "B", "tong_xe": 30, "so_xe_san_sang": 15, "ty_le_san_sang": 50.0,
                                  "ty_le_dap_ung_nhu_cau": 91.0}
    assert [area["id"] for area in body["khu_vuc"]] == ["A", "B"]
    # Lý do chia hết xe chưa sẵn sàng: chờ phụ tùng, sửa chữa khác, chờ sạc, bảo dưỡng, khóa pháp lý.
    assert [(item["nhan"], item["so_xe"]) for item in body["ly_do"]] == [
        ("Sửa chữa – chờ phụ tùng", 1), ("Sửa chữa – khác", 5), ("Chờ sạc", 8), ("Bảo dưỡng", 0), ("Khóa pháp lý", 2)]
    assert sum(item["so_xe"] for item in body["ly_do"]) == body["moc"]["tong_xe"] - body["moc"]["so_xe_san_sang"]
    trend = body["xu_huong"]
    assert trend["ngay"] == [f"{d:02d}/09" for d in range(23, 30)]
    assert trend["toan_doi"] == [None] * 5 + [75.0, 60.0]
    assert trend["khu_vuc"][0] == {"id": "A", "values": [None] * 5 + [100.0, 90.0]}

    # Thiếu snapshot hôm trước → không so sánh, có ghi chú; tổng xe suy từ trạng thái lệch tỷ lệ của dòng → ghi chú.
    odd = _morning_rows(day, {"P1": {**_scope(9, repair=1), "ty_le_san_sang": 75.0}}, {})
    body, notes = server_module.dashboard_data(server_module.snapshot_index(odd), at)
    assert body["so_sanh"] is None and body["snapshot_so_sanh"] is None
    assert body["dap_ung"] is None and body["khu_vuc"] == [] and body["xu_huong"]["khu_vuc"] == []
    assert any("06:00 ngày 28/09/2026" in note for note in notes) and any("P1" in note for note in notes)
    assert any("đáp ứng nhu cầu" in note for note in notes)


def test_dashboard_with_equal_demand_across_areas_says_so():
    day = date(2026, 9, 29)
    rows = _morning_rows(day, {"P1": _scope(9, repair=1)}, {"A": _scope(9, repair=1, demand=100.0),
                                                           "B": _scope(9, repair=1, demand=100.0)})
    body, _ = server_module.dashboard_data(server_module.snapshot_index(rows), datetime(2026, 9, 29, 6, tzinfo=VN))
    assert body["dap_ung"]["nhan"] == "mọi khu vực bằng nhau; ca đêm qua" and body["dap_ung"]["so_sanh"] is None


def test_dashboard_json_stays_under_the_tool_output_cap_on_a_realistic_fixture():
    """Kết quả vào context phải không bị cắt: ≤ CAI_MCP_MAX_OUTPUT_CHARS mặc định (8000) và ≤ 20 000 ký tự mỗi nguồn
    của thẻ (Spec 068 §7.1). Fixture cỡ dữ liệu demo: 12 điểm, 3 khu vực, 8 snapshot (hôm nay + 7 ngày trước)."""
    from integrations.mcp_client import DEFAULT_MAX_OUTPUT_CHARS
    from harness.runtime.types import ARTIFACT_SOURCE_MAX_CHARS

    day = date(2026, 9, 29)
    rows = []
    for offset in range(8):
        points = {f"D{n:02d}": _scope(30 - offset % 3, repair=2, parts=1, charging=3 + offset % 2, locked=1,
                                      demand=96.0 - n % 3) for n in range(1, 13)}
        areas = {f"KV0{k}": _scope(120 - offset, repair=8, parts=3, charging=12, locked=4, demand=97.5 - k)
                 for k in (1, 2, 3)}
        rows += _morning_rows(day - timedelta(days=offset), points, areas)
    body, notes = server_module.dashboard_data(server_module.snapshot_index(rows), datetime(2026, 9, 29, 6, tzinfo=VN))
    clock = server_module.Clock(mode="frozen", sim_now=datetime(2026, 9, 29, 6, 10, tzinfo=VN), data_end=None,
                                clamped=False, dataset={"kind": "demo", "first_day": "2026-08-01",
                                                        "last_day": "2026-09-29", "digest": "a" * 64})
    payload = {"connector": "fleet-db", "domain": "kpi", "tool": "fleet_get_dashboard", **clock.meta(), **body,
               "quality_flag": "ok", "limitations": notes, "dataset": clock.dataset}
    result = server_module._metric_result(server_module.Metric(payload, clock.data_version()))
    text = result.content[0].text
    assert json.loads(text)["moc"]["tong_xe"] > 0
    assert len(text) <= int(DEFAULT_MAX_OUTPUT_CHARS) and len(text) <= ARTIFACT_SOURCE_MAX_CHARS
    assert len(text) < 4000  # chừa chỗ: nhiều khu vực hơn demo vẫn không chạm trần
