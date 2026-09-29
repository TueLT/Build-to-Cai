"""MCP server fleet (tools/mcp_fleet) trên bản seed đóng băng: 9 tool tất định của Template green_sm_fleet.

Kiểm contract chung (§6.1), trần 8.000 ký tự, tất định, quy tắc nghiệp vụ (§5), lỗi dữ liệu cài có chủ đích (README seed
§4), tổng tỷ trọng nguyên nhân 100%, `run_scenario` từ chối số liệu, job KPI tái tạo `kpi_snapshot`, và server qua client
MCP + egress guard của cAI (bearer, chỉ đọc, inputSchema phẳng). Số liệu kỳ vọng lấy từ bản seed; không gọi model.
"""

import json
import shutil
from datetime import date

import httpx2
import pytest

from domain.payload_schema import schema_issues
from integrations.mcp_client import McpSettings, call_tool, list_tools, resolve_server, result_text, tool_annotations
from template.connectors import McpParams
from tests.fleet_support import FLEET_DIR, FLEET_TOKEN_ENV, fleet_session, load_fleet

load_fleet()
import fleet_contracts  # noqa: E402 — cần sys.path của load_fleet
import fleet_data  # noqa: E402
import fleet_scenario  # noqa: E402
import fleet_tools  # noqa: E402
import kpi_job  # noqa: E402

DS = fleet_data.load_dataset(fleet_data.FIXTURE_DIR, "fixture")
COMMON = {"contract", "status", "data_as_of", "quality_flag", "rule_version", "limitations", "errors", "evidence",
          "truncated"}
STATUSES = {"OK", "PARTIAL", "NEEDS_INPUT", "FAILED"}
QUALITY = {"ok", "stale", "partial_missing", "inconsistent"}
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)


def action(vehicle, kind, day, workshop=None):
    item = {"vehicle_id": vehicle, "action": kind, "ngay": day}
    return item | ({"xuong_id": workshop} if workshop else {})


EARLY = {"option_id": "A", "actions": [
    action("V002", "bao_duong", "2026-12-28", "X01"), action("V006", "bao_duong", "2026-12-28", "X01"),
    action("V006", "dang_kiem", "2026-12-28"), action("V001", "bao_duong", "2026-12-29", "X01"),
    action("V001", "dang_kiem", "2026-12-29"), action("V003", "bao_duong", "2026-12-29", "X01"),
    action("V018", "bao_duong", "2026-12-29", "X03"), action("V007", "bao_duong", "2026-12-30", "X01")]}
LATE_X02 = {"option_id": "B", "actions": [action(v, "bao_duong", "2026-12-31", "X02")
                                          for v in ("V001", "V002", "V003", "V006", "V018")]}
OPTIONS = json.dumps([EARLY, LATE_X02])

CALLS = {
    "alert_06": lambda: fleet_tools.evaluate_alert_rules(DS, "2026-12-28T06:00"),
    "alert_latest": lambda: fleet_tools.evaluate_alert_rules(DS, "latest"),
    "alert_missing": lambda: fleet_tools.evaluate_alert_rules(DS, "2026-12-20T06:00"),
    "vehicle_k1": lambda: fleet_tools.get_vehicle_snapshot(DS, "KV02", "2026-12-28T06:00"),
    "vehicle_k3": lambda: fleet_tools.get_vehicle_snapshot(DS, "KV03", "2026-12-28T06:00"),
    "vehicle_all_latest": lambda: fleet_tools.get_vehicle_snapshot(DS, "ALL"),
    "vehicle_bad_scope": lambda: fleet_tools.get_vehicle_snapshot(DS, "KV99"),
    "charging_k3": lambda: fleet_tools.get_charging_snapshot(DS, "ST02", "2026-12-28T05:00/2026-12-28T08:00"),
    "charging_all": lambda: fleet_tools.get_charging_snapshot(DS, "ALL", "2026-12-27/2026-12-28"),
    "demand_k4": lambda: fleet_tools.get_regional_demand(DS, "D01", "2026-12-28 dem"),
    "demand_holiday": lambda: fleet_tools.get_regional_demand(DS, "ALL", "2026-12-31/2027-01-01"),
    "demand_bad_window": lambda: fleet_tools.get_regional_demand(DS, "ALL", "tuần sau"),
    "maintenance_k2": lambda: fleet_tools.get_maintenance_snapshot(DS, "ALL", "2026-12-28/2027-01-03"),
    "scenario_k2": lambda: fleet_scenario.run_scenario(DS, "k2", 1, "ALL", "2026-12-28/2027-01-03", OPTIONS),
    "validate_vehicle": lambda: fleet_scenario.validate_plan_vehicle(DS, "k2", 1, json.dumps(LATE_X02["actions"])),
    "validate_charging": lambda: fleet_scenario.validate_plan_charging(DS, "k2", 1, json.dumps(
        [{"station_id": "ST02", "ngay": "2026-12-31", "ca": "sang", "so_xe_sac_them": 2}])),
    "validate_demand": lambda: fleet_scenario.validate_plan_demand(DS, "k2", 1, json.dumps(
        [{"diem_id": "D01", "ngay": "2026-12-29", "ca": "sang", "loai_xe": "taxi", "so_xe_rut": 2, "so_xe_con_lai": 1}])),
}


def payload(name):
    return json.loads(CALLS[name]())


@pytest.mark.parametrize("name", sorted(CALLS))
def test_every_contract_has_common_fields_fits_and_is_deterministic(name):
    first, second = CALLS[name](), CALLS[name]()
    assert first == second  # cùng input + cùng dữ liệu → cùng output
    assert len(first) <= fleet_contracts.MAX_CHARS < 8000
    body = json.loads(first)
    assert COMMON <= set(body)
    assert body["status"] in STATUSES and body["quality_flag"] in QUALITY
    assert isinstance(body["limitations"], list) and isinstance(body["errors"], list)
    assert body["dataset"] == {"source": "fixture", "version": DS.version}
    for ref in body["evidence"]:
        assert set(ref) == {"source_file", "record_id", "observed_at"}


def test_bad_inputs_are_business_errors_in_payload():
    for name in ("alert_missing", "vehicle_bad_scope", "demand_bad_window"):
        body = payload(name)
        assert body["status"] == "NEEDS_INPUT" and body["errors"], name
    assert payload("alert_missing")["snapshots_available"] == ["2026-12-28T06:00:00+07:00", "2026-12-28T22:00:00+07:00"]


# --- A05: quy tắc cảnh báo ---


def test_alerts_at_morning_and_cooldown_at_night():
    morning = payload("alert_06")
    fired = {(item["rule_id"], item["scope"]) for item in morning["alerts"]}
    assert fired == {("R01", "diem:D03"), ("R01", "diem:D04"), ("R01", "diem:D05"), ("R03", "diem:D05"),
                     ("R05", "khu_vuc:KV02")}
    assert [item["rule_id"] for item in morning["not_evaluated"]] == ["R02"]  # thiếu 7 ngày lịch sử: không đoán
    assert morning["status"] == "PARTIAL" and morning["quality_flag"] == "partial_missing"
    night = payload("alert_latest")
    assert night["kpi_snapshot_ts"] == "2026-12-28T22:00:00+07:00"
    assert [(item["rule_id"], item["scope"], item["value"]) for item in night["alerts"]] == [("R04", "diem:D01", 62.0)]
    assert {(item["rule_id"], item["scope"]) for item in night["suppressed"]} == {
        ("R01", "diem:D03"), ("R01", "diem:D04"), ("R05", "khu_vuc:KV02")}
    assert all(item["last_alert_ts"] == "2026-12-28T06:00:00+07:00" for item in night["suppressed"])


# --- A02: tình trạng xe ---


def test_vehicle_snapshot_readiness_and_cause_breakdown():
    body = payload("vehicle_k1")
    ratio = body["readiness_ratio"]
    assert (ratio["numerator"], ratio["denominator"], ratio["pct"]) == (3, 8, 37.5)
    assert [(c["nhom"], c["so_xe"], c["ty_trong_pct"]) for c in body["cause_breakdown"]] == [
        ("KHOA_PHAP_LY/het_bao_hiem", 1, 20.0), ("SUA_CHUA/cho_phu_tung", 3, 60.0), ("SUA_CHUA/dang_sua", 1, 20.0)]
    assert body["cause_breakdown_total_pct"] == 100.0
    assert {item["diem_id"]: item["pct"] for item in body["by_diem"]} == {"D03": 50.0, "D04": 25.0}
    assert body["legal_locks"] == [{"vehicle_id": "V015", "trang_thai_con": "het_bao_hiem"}]
    assert body["status"] == "OK" and body["quality_flag"] == "ok"


@pytest.mark.parametrize("scope", ["ALL", "KV01", "KV02", "KV03", "D01", "D02", "D03", "D04", "D05", "D06"])
@pytest.mark.parametrize("at", ["2026-12-28T06:00", "2026-12-28T12:00", "2026-12-28T22:00", ""])
def test_cause_breakdown_always_sums_to_100(scope, at):
    body = json.loads(fleet_tools.get_vehicle_snapshot(DS, scope, at))
    ratio = body["readiness_ratio"]
    not_ready = ratio["denominator"] - ratio["numerator"]
    assert sum(item["so_xe"] for item in body["cause_breakdown"]) == not_ready
    assert body["cause_breakdown_total_pct"] == (100.0 if not_ready else 0.0)
    assert round(sum(item["ty_trong_pct"] for item in body["cause_breakdown"]), 1) == body["cause_breakdown_total_pct"]


def test_stale_telematics_is_unknown_not_ready():
    body = json.loads(fleet_tools.get_vehicle_snapshot(DS, "D03", "2026-12-28T22:00"))
    assert body["quality_flag"] == "stale" and body["status"] == "PARTIAL"
    assert body["counts_by_state"]["CHUA_RO"] == 1
    ratio = body["readiness_ratio"]
    assert (ratio["numerator"], ratio["denominator"], ratio["unknown_state"], ratio["pct_if_unknown_excluded"]) == \
        (1, 4, 1, 33.3)
    assert any("V013" in text and "13:40" in text for text in body["limitations"])


def test_missing_soc_is_partial_and_not_in_buckets():
    body = payload("vehicle_k3")
    assert body["quality_flag"] == "partial_missing"
    assert body["soc_buckets"]["thieu"] == 1 and sum(body["soc_buckets"].values()) == 7
    assert any("V024" in text for text in body["limitations"])
    assert [(c["nhom"], c["so_xe"]) for c in body["cause_breakdown"]] == [("CHO_SAC", 2)]


def test_unknown_vehicle_id_is_reported_without_breaking_result():
    body = json.loads(fleet_tools.get_vehicle_snapshot(DS, "ALL", "2026-12-28T06:00", "vehicle_id=V001,V099"))
    assert [e["vehicle_id"] for e in body["errors"]] == ["V099"]
    assert body["total"] == 1 and body["highlights"][0]["vehicle_id"] == "V001"


def test_maintenance_due_legal_parts_and_workshop_capacity():
    body = payload("maintenance_k2")
    due = {item["vehicle_id"]: item for item in body["due_highlights"]}
    assert {"V001", "V002", "V003", "V006", "V018"} <= set(due)
    assert any(h["co_so"] == "noi_bo" and h["den_han"] == "2026-12-28" for h in due["V002"]["hang_muc"])
    assert [(i["vehicle_id"], i["han"]) for i in body["legal_expiring"] if i["loai"] == "dang_kiem"] == [
        ("V001", "2027-01-02"), ("V006", "2027-01-02")]
    capacity = {item["xuong_id"]: item for item in body["workshop_capacity_by_day"]}
    assert capacity["X02"]["suat_con_trong_theo_ngay"]["2026-12-31"] == 0  # 3/3 khoang đang có xe chờ phụ tùng
    assert capacity["X01"]["suat_con_trong_theo_ngay"]["2026-12-29"] == 8
    assert {p["ma_phu_tung"]: p["so_xe"] for p in body["parts_wait"]} == {
        "PT-BRK-E34": 1, "PT-AC-VF5": 1, "PT-BMS-E34": 1}
    assert body["truncated"] is False


# --- A03: hạ tầng sạc ---


def test_charging_snapshot_supply_side_only():
    text = CALLS["charging_k3"]()
    body = json.loads(text)
    (station,) = body["stations"]
    assert [p["port_id"] for p in station["ports_down"]] == ["P0203", "P0205"]
    assert station["oto_dc_ac"] == {"tong": 6, "loi_hoac_bao_tri": 2, "ty_le_loi_pct": 33.3}
    assert station["wait_stats"] == {"so_phien": 3, "tb_phut": 61.7, "p90_phut": 95.0, "max_phut": 95.0}
    assert station["bottleneck_hours"] == ["2026-12-28 05h", "2026-12-28 06h", "2026-12-28 07h"]
    assert "soc" not in text.lower() and '"vehicle_id"' not in text  # không SoC, không danh sách xe


def test_charging_unknown_vehicle_reference_is_error_not_failure():
    body = payload("charging_all")
    assert [(e["code"], e["session_id"]) for e in body["errors"]] == [("vehicle_not_found", "S-1011")]
    assert body["quality_flag"] == "inconsistent" and len(body["stations"]) == 3


# --- A04: nhu cầu ---


def test_demand_driver_shortage_and_fulfillment():
    body = payload("demand_k4")
    (row,) = body["required_vehicles"]
    assert row["theo_diem"]["D01"] == {"taxi": [3, 2], "xe_may": [1, 1]} and row["he_so"] == 1.0
    taxi = next(item for item in body["driver_supply"] if item["loai_xe"] == "taxi")
    assert (taxi["dang_ky"], taxi["thuc_te"]) == (4.0, 1.0)
    assert body["fulfillment_ratio"] == [{"diem_id": "D01", "ngay": "2026-12-28", "ca": "dem", "so_chuyen": 52.0,
                                          "that_bai": 32.0, "pct": 61.9}]


def test_demand_holiday_factors_and_no_fake_driver_forecast():
    body = payload("demand_holiday")
    factors = {(r["ngay"], r["ca"]): r["he_so"] for r in body["required_vehicles"]}
    assert factors[("2026-12-31", "sang")] == 1.0 and factors[("2026-12-31", "dem")] == 1.6
    assert factors[("2027-01-01", "sang")] == 1.3
    assert body["driver_supply"] == [] and body["status"] == "PARTIAL"
    forecast = next(r for r in body["failed_requests"] if (r["diem_id"], r["ngay"], r["gio"]) == ("D01", "2026-12-31", 22))
    assert (forecast["du_bao"], forecast["du_bao_da_ap_he_so"], forecast["thuc_te"]) == (22.0, 35.2, None)


# --- A01: run_scenario và vòng xác nhận ---


def test_run_scenario_compares_options_from_plan_only():
    body = payload("scenario_k2")
    options = {item["option_id"]: item for item in body["options"]}
    assert body["so_vong_dieu_chinh_toi_da"] == 3 and body["sim_params_version"] == "v0.1"
    assert options["A"]["feasible"] is True and options["A"]["rank"] == 1 and body["recommended_option"] == "A"
    late = options["B"]
    assert late["feasible"] is False and late["workshop_overload"] == [
        {"xuong_id": "X02", "ngay": "2026-12-31", "dat": 5, "suat_con_trong": 0, "vuot": 5}]
    violated = {v["kpi"]: v["vehicle_ids"] for v in late["hard_constraint_violations"]}
    assert violated["so_xe_het_han_phap_ly_dang_khai_thac"] == ["V001", "V006"]
    assert late["thieu_xe"]["delta_so_voi_baseline"] > 0
    assert body["baseline"]["hard_constraint_violations"]


@pytest.mark.parametrize("options", [
    json.dumps([{"option_id": "A", "actions": [action("V001", "bao_duong", "2026-12-29", "X01") | {"odo_km": 251050}]}]),
    json.dumps([{"option_id": "A", "actions": [action("V001", "bao_duong", "2026-12-29", "X01")], "soc": {"V001": 90}}]),
    json.dumps([{"option_id": "A", "actions": [{"vehicle_id": "V001", "action": "bao_duong", "ngay": 3}]}]),
    "không phải json",
])
def test_run_scenario_rejects_business_data(options):
    body = json.loads(fleet_scenario.run_scenario(DS, "k2", 1, "ALL", "2026-12-28/2027-01-03", options))
    assert body["status"] == "NEEDS_INPUT" and body["errors"][0]["code"] in {
        "business_data_rejected", "invalid_json", "invalid_structure"}
    assert "options" not in body


def test_run_scenario_marks_invalid_option_without_breaking_others():
    options = json.dumps([EARLY, {"option_id": "C", "actions": [action("V099", "bao_duong", "2026-12-30", "X01")]}])
    body = json.loads(fleet_scenario.run_scenario(DS, "k2", 2, "ALL", "2026-12-28/2027-01-03", options))
    result = {item["option_id"]: item for item in body["options"]}
    assert result["C"]["valid"] is False and result["C"]["errors"] == [{"code": "vehicle_not_found", "vehicle_id": "V099"}]
    assert result["A"]["valid"] is True and body["status"] == "PARTIAL"


def test_validation_verdicts():
    vehicle = payload("validate_vehicle")
    assert vehicle["verdict"] == "VETO" and vehicle["agent_id"] == "tinh-trang-xe"
    assert any(r.get("xuong_id") == "X02" and r["muc"] == "VETO" for r in vehicle["reasons"])
    assert payload("validate_charging")["verdict"] == "VETO"
    rejected = json.loads(fleet_scenario.validate_plan_charging(DS, "k2", 1, json.dumps([{"vehicle_id": "V018",
                                                                                            "soc_pct": 20}])))
    assert rejected["status"] == "NEEDS_INPUT" and rejected["verdict"] is None
    demand = payload("validate_demand")
    assert demand["verdict"] == "VETO" and "tối thiểu 3" in demand["reasons"][0]["ly_do"]
    ok = json.loads(fleet_scenario.validate_plan_demand(DS, "k2", 1, json.dumps(
        [{"diem_id": "D02", "ngay": "2026-12-28", "ca": "sang", "loai_xe": "taxi", "so_xe_rut": 1, "so_xe_con_lai": 3}])))
    assert ok["verdict"] == "OK"


# --- Phong bì, dữ liệu, job KPI ---


def test_finalize_truncates_lists_under_cap():
    body = fleet_contracts.envelope("VehicleSnapshot", status="OK", data_as_of=None, quality_flag="ok",
                                    rule_version="t", dataset=DS, body={"highlights": [{"x": "y" * 200}] * 200})
    text = fleet_contracts.finalize(body, ["highlights"], "thu hẹp scope")
    parsed = json.loads(text)
    assert len(text) <= fleet_contracts.MAX_CHARS and parsed["truncated"] is True
    assert 0 < len(parsed["highlights"]) < 200 and "thu hẹp scope" in parsed["limitations"][0]


def test_locale_numbers_windows_and_percent_split():
    assert fleet_data.parse_num("1,25") == 1.25 and fleet_data.parse_num("21.0") == 21.0
    assert fleet_data.parse_num("") is None
    window = fleet_data.parse_window("2026-12-28 dem")
    assert window.shifts() == [(date(2026, 12, 28), "dem")]
    assert [s for _, s in fleet_data.parse_window("2026-12-31").shifts()] == ["sang", "chieu", "dem"]
    with pytest.raises(ValueError):
        fleet_data.parse_window("2026-12-31/2026-12-01")
    assert fleet_data.split_pct([1, 1, 1]) == [33.4, 33.3, 33.3]


def test_kpi_job_reproduces_seed_kpi_snapshot():
    rows = kpi_job.compute(DS, kpi_job.default_moments(DS))
    report = kpi_job.compare(DS, rows)
    assert (len(report["matched"]), report["differ"], report["missing_in_job"]) == (48, [], [])
    assert {name.split("|")[2] for name in report["only_in_job"]} == {
        "so_xe_san_sang", "so_xe_sua_chua", "so_xe_bao_duong", "so_xe_khoa_phap_ly"}


def test_kpi_job_refuses_to_write_into_frozen_seed(capsys):
    assert kpi_job.main(["--data-dir", str(fleet_data.FIXTURE_DIR), "--write"]) == 1


def test_data_dir_falls_back_to_frozen_seed_and_reloads_on_change(tmp_path):
    root, source, notes = fleet_data.resolve_data_dir(tmp_path / "khong-co")
    assert (root, source) == (fleet_data.FIXTURE_DIR, "fixture") and notes
    synced = tmp_path / "fleet_data"
    shutil.copytree(fleet_data.FIXTURE_DIR, synced)
    provider = fleet_data.DatasetProvider(synced)
    first = provider.get()
    assert first.source == "sync" and first.version == DS.version
    kpi = synced / "00_shared" / "kpi_snapshot.csv"
    kpi.write_text(kpi.read_text(encoding="utf-8").replace("D01,sang,ty_le_san_sang,100", "D01,sang,ty_le_san_sang,40"),
                   encoding="utf-8")
    second = provider.get()
    assert second.version != first.version
    alerts = json.loads(fleet_tools.evaluate_alert_rules(second, "2026-12-28T06:00"))["alerts"]
    assert ("R01", "diem:D01") in {(item["rule_id"], item["scope"]) for item in alerts}


# --- Server qua client MCP của cAI ---


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    directory = tmp_path_factory.mktemp("fleet")
    with fleet_session(directory, call_log=directory / "calls.jsonl") as server:
        yield server, directory / "calls.jsonl"


def target(tool):
    params = McpParams(server_ref="directory:fleet", remote_tool=tool, risk_tier="R", auth_ref=f"env:{FLEET_TOKEN_ENV}")
    return resolve_server(params, environment="test")


def test_server_exposes_nine_read_only_tools_with_flat_schemas(fleet):
    tools = {tool.name: tool for tool in list_tools(target("get_vehicle_snapshot"), SETTINGS)}
    assert set(tools) == {"evaluate_alert_rules", "get_vehicle_snapshot", "get_charging_snapshot", "get_regional_demand",
                          "get_maintenance_snapshot", "run_scenario", "validate_plan_vehicle", "validate_plan_charging",
                          "validate_plan_demand"}
    for tool in tools.values():
        annotations = tool_annotations(tool)
        assert annotations["readOnlyHint"] is True and annotations["destructiveHint"] is False
        assert schema_issues(tool.input_schema) == [], tool.name  # tập con cAI nhận (phẳng, scalar, không default)
    assert set(tools["get_vehicle_snapshot"].input_schema["required"]) == {"scope"}
    assert set(tools["run_scenario"].input_schema["required"]) == {"scenario_id", "plan_version", "scope",
                                                                     "time_window", "options"}


def test_server_call_through_platform_client_and_call_log(fleet):
    _, log = fleet
    result = call_tool(target("get_vehicle_snapshot"), SETTINGS, "get_vehicle_snapshot",
                       {"scope": "KV02", "at": "2026-12-28T06:00"})
    text, _ = result_text(result)
    assert not result.is_error and len(text) <= 8000
    assert json.loads(text) == payload("vehicle_k1")
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert record["tool"] == "get_vehicle_snapshot" and record["args"]["scope"] == "KV02"
    assert record["chars"] == len(text) and record["status"] == "OK" and "duration_ms" in record


def test_server_requires_shared_bearer(fleet):
    server, _ = fleet
    response = httpx2.post(server.url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                           headers={"Accept": "application/json, text/event-stream"})
    assert response.status_code == 401
    wrong = httpx2.post(server.url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                        headers={"Authorization": "Bearer sai", "Accept": "application/json, text/event-stream"})
    assert wrong.status_code == 401


def test_server_refuses_to_start_without_token(monkeypatch):
    monkeypatch.delenv(FLEET_TOKEN_ENV, raising=False)
    with pytest.raises(RuntimeError):
        load_fleet().FleetServer(data_dir=FLEET_DIR / "fixtures" / "seed")
