"""Template green_sm_fleet end-to-end (Spec 028 acceptance 4) trên PostgreSQL + HTTP + runner thật + MCP server fleet-db
thật + DB mock đội xe (slice của bộ sinh, đồng hồ đóng băng).

Model port OpenAI thật + backend Code Interpreter thật, nhưng client OpenAI là bản giả trong bộ nhớ
(`tests.sandbox_support`): không gọi OpenAI. Kịch bản lượt model chỉ để đi đúng đường của platform; không chứng minh
chất lượng suy luận của agent (cần quan sát với model thật):

1. Luồng phân tích (hình dạng câu hỏi tỷ lệ sẵn sàng thấp ở một khu vực tại mốc đóng băng): quản lý hỏi A01 → A01 trình
   kế hoạch (Spec 042) → quản lý duyệt → A01 giao SONG SONG A02 + A03 theo các bước → mỗi agent export đúng miền của mình (`result: file`, model chỉ thấy tóm tắt + meta sim_now) →
   chạy code trong sandbox → trả báo cáo có công thức, cite `sandbox:` → A01 tổng hợp (chạy code trên số con trả) và
   trả lời cite nguồn sandbox của con. Kiểm cô lập tool/corpus theo agent, file trong container theo run.
2. Luồng cảnh báo: routine đầu ca của A05 → fleet_export_kpi → sandbox đánh giá quy tắc → effect fleet_send_alert chờ quản lý
   duyệt → duyệt → task + notification tới role quan-ly-doi-xe.
"""

import json
import uuid

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.openai_model import _Decision
from harness.runtime.types import DelegationRequest
from persistence.blobs import default_blob_store
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, run_files, runs
from tests.fleet_support import FLEET_TEMPLATE, fleet_db_session, set_clock, REPO
from tests.sandbox_support import FakeOpenAI, FakeResponse, code_call, container_of, request_context, request_text
from test_effect_routing import api, approve, worker_for  # noqa: F401  (fixture `api`)
from template.store import TemplateStore
from persistence.schema import template_current
from tests.template_fixtures import load_template_dir

# A01 bind 15 skill (tách scheduling-meetings/scheduling-routines) → cap tổng skill phải như .env local (16000);
# khớp CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS trong test_green_sm_template và .env.
import os as _os
_os.environ.setdefault("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", "16000")

# Người của org-green-sm ở file riêng (kịch bản đội xe); people.yaml dùng chung chỉ chứa người mẫu không kịch bản.
FLEET_PEOPLE = REPO / "configs" / "environments" / "local" / "people-green-sm.yaml"
from template.people import bind_people, load_people_file
from tests.db_support import org_plan_first

ORG = "org-green-sm"
MANAGER = "user-fleet-manager"
A01, A02, A03, A04, A05 = ("gsm-quan-ly-doi-xe", "gsm-tinh-trang-xe", "gsm-ha-tang-sac", "gsm-nhu-cau-khu-vuc",
                           "gsm-noti-bot")
FROZEN = "2026-09-29T06:10:00+07:00"  # ngay sau mốc cảnh báo MVP 06:00 của bộ sinh (Spec 035)
KPI_TS = "2026-09-29T06:00:00+07:00"
KV02_POINTS = ["D05", "D06", "D07", "D08"]  # khu vực thử (dữ liệu tổng hợp): 4 điểm của KV02 trong geo
STATUS_ARGS = {"view": "vehicle_status_log", "time_from": "2026-09-28 06:10", "time_to": "2026-09-29 06:10",
               "filters": json.dumps({"diem_id": KV02_POINTS})}
CHARGING_ARGS = {"view": "phien_sac", "time_from": "2026-09-29 04:10", "time_to": "2026-09-29 06:10"}
KPI_ARGS = {"view": "kpi_snapshot", "time_from": "2026-09-21 06:10", "time_to": "2026-09-29 06:10"}


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG):
        yield


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


def report(statement: str, refs: list[str], claim_type: str = "observation") -> dict:
    return {"observations": [{"statement": statement, "claim_type": claim_type, "source_refs": refs,
                              "metric_id": None, "formula_ref": None}],
            "hypotheses": [], "limitations": ["Phân tích thăm dò trong sandbox trên dữ liệu mock."],
            "recommended_action": None, "source_refs": refs}


def summaries(context: dict, tool_id: str) -> list[dict]:
    """Tóm tắt file (JSON trong evidence) của các lần gọi `tool_id` mà context thấy."""
    return [json.loads(item["excerpt"]) for result in context.get("tool_results", []) if result["tool_id"] == tool_id
            for item in result["evidence"]]


class Script:
    """Lượt model theo agent + trạng thái context; ghi lại request của từng lượt."""

    def __init__(self, client: FakeOpenAI) -> None:
        self.client = client
        self.requests: list[tuple[str, dict]] = []
        tag = uuid.uuid4().hex[:8]
        self.calls = {agent: f"ci_{agent}_{tag}" for agent in (A01, A02, A03, A05)}

    def __call__(self, request):
        context = request_context(request)
        agent = context["agent_id"]
        self.requests.append((agent, request))
        container = container_of(request)
        own = {result["tool_id"] for result in context.get("tool_results", [])}
        if agent == A01:
            if not context.get("child_results") and not context.get("plan"):
                # Spec 042 / 062: A01 bind tool `plan_update` — trình kế hoạch (thẻ bước) trước khi giao việc cho nhiều agent.
                return FakeResponse(output_parsed=decision(outcome_kind="plan_proposal", summary=None,
                    plan_title="Tìm nguyên nhân tỷ lệ sẵn sàng thấp (test)", plan_scope=f"Khu vực thử, mốc {FROZEN}",
                    plan_steps=[
                        {"step_id": "xe", "title": "Tỷ lệ sẵn sàng và phân rã nguyên nhân", "agent_ref": A02,
                         "expected_output": "tử số, mẫu số, phân rã 100%"},
                        {"step_id": "sac", "title": "Trạm sạc: cổng lỗi, thời gian chờ", "agent_ref": A03,
                         "expected_output": "cổng lỗi, chờ TB/P90"},
                        {"step_id": "tong-hop", "title": "Đối chiếu và kết luận", "agent_ref": None,
                         "expected_output": "FleetAssessment"}],
                    plan_assumptions=["Dữ liệu mock (test)"], plan_open_questions=[]))
            if not context.get("child_results"):
                return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                    DelegationRequest(delegation_key="xe", target_agent_id=A02, allowed_scope_ref="ignored",
                                      plan_step_id="xe",
                                      objective=f"Tỷ lệ sẵn sàng khu vực thử tại {FROZEN}: tử số, mẫu số, phân rã "
                                                "nguyên nhân tổng 100%, sim_now/data_as_of (test)"),
                    DelegationRequest(delegation_key="sac", target_agent_id=A03, allowed_scope_ref="ignored",
                                      plan_step_id="sac",
                                      objective=f"Trạm sạc khu vực thử, khung 2 giờ trước {FROZEN}: cổng lỗi, chờ TB/P90 "
                                                "(test)")]))
            # Spec 050: model thấy handle nguồn của con và cite bằng handle (port quy đổi về source_id).
            child_refs = sorted({item["source"] for child in context["child_results"].values()
                                 for result in child["tool_results"] if result["tool_id"] == "sandbox_run"
                                 for item in result["evidence"]})
            return FakeResponse(
                output_parsed=decision(summary="FleetAssessment (test)", report=report(
                    "Tỷ lệ sẵn sàng khu vực thử = xe sẵn sàng / (tổng − ngừng khai thác) theo A02; nguyên nhân chính "
                    "theo phân rã của A02, hạ tầng sạc theo A03 (thăm dò, test)", child_refs + ["sandbox:turn-1"])),
                output=[code_call(self.calls[A01], container, "sum([san_sang]) / sum([mau_so])", logs="0.6")])
        if agent in (A02, A03):
            tool, args = ("fleet_export_vehicles", STATUS_ARGS) if agent == A02 else ("fleet_export_charging",
                                                                                      CHARGING_ARGS)
            if tool not in own:
                return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id=tool,
                                                           tool_args_json=json.dumps(args), summary=None))
            meta = summaries(context, tool)[0]["meta"]
            statement = (f"Tỷ lệ sẵn sàng = (SAN_SANG + DANG_CHAY + DANG_SAC) / (tổng xe − NGUNG_KHAI_THAC), tại "
                         f"sim_now {meta['sim_now']}, data_as_of {meta['data_as_of']} (test)") if agent == A02 else (
                f"Chờ = ts_bat_dau − ts_den, sim_now {meta['sim_now']} (test)")
            return FakeResponse(output_parsed=decision(summary="Đã tính (test).", report=report(
                statement, ["sandbox:turn-1"], claim_type="metric")),
                output=[code_call(self.calls[agent], container, "df = pd.read_csv(glob.glob('/mnt/data/*.csv')[0])",
                                  logs="ok")])
        if agent == A05:
            if "fleet_export_kpi" not in own:
                return FakeResponse(output_parsed=decision(outcome_kind="tool_call", tool_id="fleet_export_kpi",
                                                           tool_args_json=json.dumps(KPI_ARGS), summary=None))
            meta = summaries(context, "fleet_export_kpi")[0]["meta"]
            (effect,) = context["effects"]
            refs = ["sandbox:turn-1"]
            return FakeResponse(
                output_parsed=decision(outcome_kind="human_request", wait_reason="approval", summary=None, proposal={
                    "action": effect["effect_type"], "recipient_ref": effect["candidates"][0]["principal_id"],
                    "payload": {
                        "title": "Cảnh báo đầu ca (test)", "summary": "R01 điểm thử 55 < 60 (test)",
                        "observations": [{"statement": "R01 điểm thử 55 < 60 (test)", "claim_type": "metric",
                                          "source_refs": refs, "metric_id": None, "formula_ref": None}],
                        "hypotheses": [], "limitations": [], "requested_followup": "", "source_refs": refs,
                        "fields": [{"name": "kpi_snapshot_ts", "value": meta["data_as_of"]},
                                   {"name": "muc_do", "value": "canh_bao"}, {"name": "rule_ids", "value": "R01"}]}}),
                output=[code_call(self.calls[A05], container, "danh_gia(kpi)", logs="alerts: R01")])
        raise AssertionError(f"agent không mong đợi: {agent}")


@pytest.fixture(scope="module")
def fleet(tmp_path_factory, fleet_test_db):
    directory = tmp_path_factory.mktemp("gsm-flow")
    with fleet_db_session(directory, urls=fleet_test_db["urls"], call_log=directory / "calls.jsonl") as server:
        yield server, fleet_test_db, directory / "calls.jsonl"


def seed_fleet_plan_required(engine) -> int:
    """Template GSM với A01 bind tool `plan_update` + skill planning-work (Spec 062 sửa đổi 10/10/2026; giữ cố định cho test dù
    Template thật đổi cấu hình): luồng kế hoạch Spec 042 trên nội dung GSM."""
    template = load_template_dir(FLEET_TEMPLATE)
    agents = {agent.member_id: agent for agent in template.agents}
    assert "plan_update" in agents[A01].tools and "planning-work" in agents[A01].skills
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG)).scalar_one_or_none()
    profiles = bind_people(load_people_file(FLEET_PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None).version


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, fleet):  # noqa: F811
    client_api, headers = api
    _, built, call_log = fleet
    set_clock(built["admin_url"], mode="frozen", at=FROZEN)
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    seed_fleet_plan_required(engine)
    fake = FakeOpenAI()
    script = Script(fake)
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    with postgres_checkpointer(database_url) as cp:
        yield client_api, headers, worker_for(engine, cp, ORG), fake, script, call_log


# Tool Google đọc (Spec 032), khai một lần cho mọi agent; thư mục theo `connector_scopes` của agent (Spec 039).
DRIVE = {"drive_search", "drive_list", "drive_read", "sheets_describe", "sheets_read"}


def by_agent(script: Script) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for agent, request in script.requests:
        grouped.setdefault(agent, []).append(request)
    return grouped


def test_k1_style_question_a01_delegates_exports_sandbox_and_cites(flow, engine):
    client, headers, worker, fake, script, call_log = flow
    before = len(call_log.read_text(encoding="utf-8").splitlines()) if call_log.exists() else 0
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": A01}, headers=headers(MANAGER))
    assert conversation.status_code == 201, conversation.text
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(MANAGER), json={
        "target_agent_id": A01, "text": "Vì sao tỷ lệ sẵn sàng đầu ca sáng nay ở Hà Đông thấp? (test)"})
    assert posted.status_code == 202, posted.text
    processed = worker.poll_once()
    # Spec 042: A01 trình kế hoạch; chưa giao việc trước khi quản lý duyệt.
    assert processed.status == "waiting_human", processed
    plan_run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert plan_run["has_plan"] and plan_run["proposal_id"] == f"{processed.run_id}:plan"
    with engine.connect() as conn:
        assert conn.execute(select(assignments.c.assignment_id).where(
            assignments.c.parent_run_id == processed.run_id)).first() is None
    approve(client, headers, MANAGER, plan_run["proposal_id"])
    (processed,) = worker.resume_decided_runs()
    if processed.status == "waiting_children":
        processed = worker.resume_completed_assignments()[0]
    assert processed.status == "succeeded", processed
    root = processed.run_id
    progress = client.get(f"/api/v1/runs/{root}/plan", headers=headers(MANAGER)).json()["approved"]["steps"]
    assert [(step["step_id"], step["status"]) for step in progress] == [
        ("xe", "done"), ("sac", "done"), ("tong-hop", "done")]

    with engine.connect() as conn:
        children = dict(conn.execute(select(assignments.c.target_agent_id, assignments.c.child_run_id).where(
            assignments.c.parent_run_id == root)).all())
        statuses = dict(conn.execute(select(runs.c.agent_id, runs.c.status).where(runs.c.parent_run_id == root)).all())
        audit = conn.execute(select(audit_events.c.agent_id, audit_events.c.resource_id, audit_events.c.reason_code,
                                    audit_events.c.actor_id).where(
            audit_events.c.event == "tool_call", audit_events.c.org_id == ORG,
            audit_events.c.run_id.in_(list(children.values())))).all()
        files = conn.execute(select(run_files.c.run_id, run_files.c.tool_id, run_files.c.name, run_files.c.row_count,
                                    run_files.c.columns, run_files.c.org_id, run_files.c.digest, run_files.c.origin,
                                    run_files.c.args).where(
            run_files.c.root_run_id == root)).all()
    assert set(children) == {A02, A03} and statuses == {A02: "succeeded", A03: "succeeded"}
    assert sorted((a.agent_id, a.resource_id, a.reason_code, a.actor_id) for a in audit) == sorted([
        (A02, "fleet_export_vehicles", "ok", MANAGER), (A03, "fleet_export_charging", "ok", MANAGER)])

    # File của run: CSV đầy đủ của export, mỗi agent file của mình; dữ liệu tới mốc đóng băng.
    # Spec 052 B1: dòng file mang args của lời gọi; `.meta.json` (origin meta) đi cạnh mỗi file.
    exported = {row.tool_id: row for row in files if row.origin == "tool_call"}
    status_file = exported["fleet_export_vehicles"]
    assert status_file.args and {row.name for row in files if row.origin == "meta"} == {
        f"{row.name}.meta.json" for row in exported.values()}
    assert status_file.run_id == children[A02] and status_file.columns[:3] == ["event_id", "vehicle_id", "ts"]
    text = default_blob_store().get(status_file.org_id, status_file.digest).decode()  # Spec 064: byte trong kho blob
    lines = [line.split(",") for line in text.splitlines()[1:]]
    assert status_file.row_count > 0 and max(line[2] for line in lines) <= FROZEN
    assert {line[5] for line in lines} <= set(KV02_POINTS)
    assert exported["fleet_export_charging"].run_id == children[A03]

    grouped = by_agent(script)
    # Cô lập: tool và corpus theo agent; A01 không có tool xuất dữ liệu (chỉ spec dashboard dựng sẵn, Spec 067 §2).
    tools = {agent: {tool["tool_id"] for tool in request_context(requests[0]).get("tools", [])}
             for agent, requests in grouped.items()}
    # sandbox_run là tool hosted của provider, không nằm trong danh sách tool connector. Tool Drive (Spec 032) theo
    # thư mục của agent; tool ghi Sheet không bao giờ nằm trong danh sách (chỉ qua effect).
    # Spec 057 (sửa 05/10): A01 đặt lịch họp — đọc lịch cá nhân của requester (tool connector) + calendar_find_free_slots
    # (tool platform, không nằm trong danh sách tool connector).
    assert tools[A01] == DRIVE | {"calendar_list_events", "fleet_get_dashboard"}
    # Spec 028 (bổ sung 07/10/2026): agent chuyên môn có thêm tool chỉ số của miền mình.
    assert tools[A02] == {"fleet_describe_vehicles", "fleet_export_vehicles", "fleet_get_readiness",
                          "fleet_list_unready_vehicles"} | DRIVE
    assert tools[A03] == {"fleet_describe_charging", "fleet_export_charging", "fleet_get_station_metrics"} | DRIVE
    # Org chưa kết nối Google: corpus Drive pending, context ghi rõ chưa nạp; run vẫn chạy hết (Spec 032 §1). Chỉ corpus
    # full_context (quy định chung) nạp đầu run; quy định phòng ban là `indexed`: chỉ nằm trong danh sách corpus của
    # knowledge_search, mỗi agent đúng corpus của mình.
    first_a02 = request_context(grouped[A02][0])
    # Spec 050: full_context là {corpus, sections}; thẻ outline (Spec 053) giữ corpus_refs.
    corpora = {(item.get("corpus") or ", ".join(item["corpus_refs"]),): item
               for item in first_a02.get("knowledge_results", [])}
    assert set(corpora) == {("gsm-quy-dinh-chung",)}
    assert all(item["status"] == "error" and "chưa nạp (pending)" in item["limitations"][0] for item in corpora.values())
    assert {item["corpus_id"] for item in first_a02["corpora"]} == {"gsm-doi-xe", "gsm-ky-thuat"}
    assert {item["corpus_id"] for item in request_context(grouped[A03][0])["corpora"]} == {"gsm-tram-sac"}
    assert {item["corpus_id"] for item in request_context(grouped[A01][0])["corpora"]} == {"gsm-ke-hoach"}
    assert all(container_of(requests[-1]) for requests in grouped.values())  # mọi agent có sandbox
    # Model của A02 chỉ thấy tóm tắt + meta (sim_now, data_as_of), không thấy nội dung CSV.
    second = request_context(grouped[A02][1])
    (summary,) = summaries(second, "fleet_export_vehicles")
    assert summary["meta"]["sim_now"] == FROZEN and summary["meta"]["clock_mode"] == "frozen"
    assert summary["meta"]["view"] == "api_tinh_trang_xe.vehicle_status_log" and summary["meta"]["truncated"] is False
    assert summary["meta"]["data_as_of"] <= FROZEN and summary["rows"] == status_file.row_count
    assert "TX0" not in request_text(grouped[A02][1])
    # Container của A02 chỉ có file của A02; A01 (tổng hợp) thấy file con đã trả về (Spec 024 §2).
    a02_files = fake.container_file_names(container_of(grouped[A02][-1]))
    assert a02_files == {status_file.name, f"{status_file.name}.meta.json"}
    assert fake.container_file_names(container_of(grouped[A01][-1])) == {row.name for row in files}

    # Câu trả lời cite nguồn sandbox của con + lần chạy code của A01; có công thức.
    history = client.get(f"/api/v1/conversations/{cid}/messages", headers=headers(MANAGER)).json()["items"]
    final = [m for m in history if m["run_id"] == root][-1]
    cited = {ref["source_id"] for ref in final["source_refs"] if ref["provider"] == "sandbox"}
    # Retest 04/10: tin mang cả nguồn chính A01 cite trong report (lần chạy code của A01), không chỉ nguồn của con.
    assert cited == {f"sandbox:{script.calls[A02]}", f"sandbox:{script.calls[A03]}", f"sandbox:{script.calls[A01]}"}
    with engine.connect() as conn:
        output = conn.execute(select(runs.c.output).where(runs.c.run_id == root)).scalar_one()
    observation = output["report"]["observations"][0]
    assert "tổng − ngừng khai thác" in observation["statement"]
    assert f"sandbox:{script.calls[A01]}" in observation["source_refs"]
    # Spec 041: lượt tổng hợp của A01 nhận kết quả con cô đọng (summary, report, citation, evidence nguồn đã cite cắt
    # ngắn; nguồn khác chỉ còn handle trong uncited_sources — Spec 050); `assignments.result` (lineage, kiểm nguồn,
    # trao đổi) giữ evidence thô.
    with engine.connect() as conn:
        stored = conn.execute(select(assignments.c.result).where(assignments.c.parent_run_id == root)).scalars().all()
    synthesis = request_context(grouped[A01][-1])["child_results"]
    raw_chars = sum(len(json.dumps(item, ensure_ascii=False)) for item in stored)
    seen_chars = len(json.dumps(synthesis, ensure_ascii=False))
    assert seen_chars < raw_chars
    def ids(results):  # noqa: E306
        return {item["source_ref"]["source_id"] for result in results for field in ("tool_results", "knowledge_results")
                for entry in result[field] for item in entry["evidence"]}
    def handles(results):  # noqa: E306 — view (Spec 050): nguồn đã cite trong evidence, nguồn khác ở uncited_sources
        return {item["source"] for result in results for field in ("tool_results", "knowledge_results")
                for entry in result.get(field, []) for item in entry["evidence"]} | {
            handle for result in results for handle in result.get("uncited_sources", [])}
    # Mọi nguồn của nhánh con vẫn có trong context (kiểm quyền, cite) dưới dạng handle.
    assert len(handles(synthesis.values())) == len(ids(stored))
    assert all(handle.startswith("S") for handle in handles(synthesis.values()))
    assert all(item["report"] for item in synthesis.values())  # report của con (claim + công thức) tới A01
    calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()[before:]]
    assert sorted((c["tool"], c["status"], c["sim_now"]) for c in calls) == [
        ("fleet_export_charging", "ok", FROZEN), ("fleet_export_vehicles", "ok", FROZEN)]


def test_shift_start_routine_a05_evaluates_in_sandbox_and_needs_manager_approval(flow):
    client, headers, worker, fake, script, _ = flow
    routine_id = f"routine_tpl_{ORG}__canh-bao-dau-ca-sang"
    triggered = client.post(f"/api/v1/routines/{routine_id}/trigger", headers=headers(MANAGER))
    assert triggered.status_code == 202, triggered.text
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert (run["agent_ref"], run["wait_reason"]) == (A05, "approval")
    proposal = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
    assert (proposal["action"], proposal["recipient_ref"], proposal["approver_ref"]) == (
        "fleet_send_alert", MANAGER, MANAGER)
    fields = proposal["canonical_payload"]["fields"]
    assert fields["kpi_snapshot_ts"] == KPI_TS and fields["rule_ids"] == "R01"
    a05 = by_agent(script)[A05]
    first = request_context(a05[0])
    assert {tool["tool_id"] for tool in first.get("tools", [])} == {"fleet_describe_kpi", "fleet_export_kpi"} | DRIVE
    assert not first.get("delegates")
    (summary,) = summaries(request_context(a05[1]), "fleet_export_kpi")
    assert summary["meta"]["view"] == "api_noti_bot.kpi_snapshot" and summary["columns"][:2] == ["ts", "pham_vi"]
    # Snapshot 06:00/14:00/22:00 trong khung: 21/9 14:00 và 22:00, 22–28/9 mỗi ngày 3, 29/9 06:00 → 24 mốc ×
    # (12 điểm + 3 khu vực) × 8 KPI.
    assert summary["rows"] == 24 * 15 * 8

    decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(MANAGER), json={
        "proposal_revision": proposal["revision"], "expected_version": proposal["version"], "choice": "approve"})
    assert decided.status_code == 202, decided.text
    assert worker.resume_decided_runs()[0].status == "succeeded"
    effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": proposal["revision"]},
                        headers=headers(MANAGER)).json()
    assert effect["status"] == "succeeded" and effect["task_ref"] and effect["effect_type"] == "fleet_send_alert"
    inbox = client.get("/api/v1/notifications", headers=headers(MANAGER)).json()["items"]
    assert any(n["kind"] == "task.assigned" and n["target_ref"] == effect["task_ref"] for n in inbox)


# --- Spec 043/046: cùng luồng phân tích ở protocol native (function calling gốc, input chỉ nối thêm) ---


class NativeScript:
    """Lượt model native: A01 trình kế hoạch rồi giao việc, A02 gọi SONG SONG describe + export (hai function_call một
    response), A03 export; lượt cuối của mỗi agent chạy code trong sandbox và gọi final_answer."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict]] = []
        tag = uuid.uuid4().hex[:8]
        self.calls = {agent: f"ci_{agent}_{tag}" for agent in (A01, A02, A03)}
        self.seq = 0

    def call(self, name: str, args: dict):
        from tests.sandbox_support import function_call
        self.seq += 1
        return function_call(name, args, f"call_{self.seq}")

    def __call__(self, request):
        from harness.runtime.transcript import check_transcript
        from tests.sandbox_support import native_response

        assert "text_format" not in request
        check_transcript({"entries": [{"i": item} for item in request["input"]]}, request["tools"])
        context = request_context(request)
        agent = context["agent_id"]
        self.requests.append((agent, request))
        container = container_of(request)
        own = {result["tool_id"] for result in context.get("tool_results", [])}
        if agent == A01:
            if not context.get("child_results") and not context.get("plan"):
                return native_response(self.call("plan_update", {
                    "title": "Tìm nguyên nhân tỷ lệ sẵn sàng thấp (test)", "scope": f"Khu vực thử, mốc {FROZEN}",
                    "steps": [{"step_id": "xe", "title": "Tỷ lệ sẵn sàng", "agent_ref": A02, "expected_output": "tỷ lệ"},
                              {"step_id": "sac", "title": "Trạm sạc", "agent_ref": A03, "expected_output": "cổng lỗi"},
                              {"step_id": "tong-hop", "title": "Kết luận", "agent_ref": None,
                               "expected_output": "FleetAssessment"}],
                    "assumptions": ["Dữ liệu mock (test)"], "open_questions": []}))
            if not context.get("child_results"):
                return native_response(self.call("delegate", {"assignments": [
                    {"delegation_key": "xe", "target_agent_id": A02, "input_refs": [], "plan_step_id": "xe",
                     "objective": f"Tỷ lệ sẵn sàng khu vực thử tại {FROZEN}: tử số, mẫu số, phân rã nguyên nhân (test)"},
                    {"delegation_key": "sac", "target_agent_id": A03, "input_refs": [], "plan_step_id": "sac",
                     "objective": f"Trạm sạc khu vực thử, khung 2 giờ trước {FROZEN} (test)"}]}))
            # Spec 050: model thấy handle nguồn của con và cite bằng handle (port quy đổi về source_id).
            child_refs = sorted({item["source"] for child in context["child_results"].values()
                                 for result in child["tool_results"] if result["tool_id"] == "sandbox_run"
                                 for item in result["evidence"]})
            return native_response(
                self.call("final_answer", {"summary": "FleetAssessment (test)", "report": report(
                    "Tỷ lệ sẵn sàng khu vực thử theo A02, hạ tầng sạc theo A03 (thăm dò, test)",
                    child_refs + ["sandbox:turn-1"])}),
                code=[code_call(self.calls[A01], container, "sum([san_sang]) / sum([mau_so])", logs="0.6")])
        tool, args = ("fleet_export_vehicles", STATUS_ARGS) if agent == A02 else ("fleet_export_charging", CHARGING_ARGS)
        if tool not in own:
            calls = [self.call(tool, args)]
            if agent == A02:  # hai lời gọi độc lập trong cùng một response
                calls.insert(0, self.call("fleet_describe_vehicles", {"view": "vehicle_status_log"}))
            return native_response(*calls)
        meta = summaries(context, tool)[0]["meta"]
        return native_response(
            self.call("final_answer", {"summary": "Đã tính (test).", "report": report(
                f"Chỉ số tại sim_now {meta['sim_now']} (test)", ["sandbox:turn-1"], claim_type="metric")}),
            code=[code_call(self.calls[agent], container, "df = pd.read_csv(glob.glob('/mnt/data/*.csv')[0])",
                            logs="ok")])


def test_native_protocol_parallel_tools_sandbox_whole_run_append_only_and_citations(api, engine, database_url,  # noqa: F811
                                                                                     monkeypatch, fleet):
    client, headers = api
    _, built, call_log = fleet
    set_clock(built["admin_url"], mode="frozen", at=FROZEN)
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    monkeypatch.setenv("CAI_SANDBOX_FILE_RETENTION_HOURS", "0")
    seed_fleet_plan_required(engine)
    fake = FakeOpenAI()
    script = NativeScript()
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": A01}, headers=headers(MANAGER))
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(MANAGER), json={
        "target_agent_id": A01, "text": "Vì sao tỷ lệ sẵn sàng đầu ca sáng nay ở Hà Đông thấp? (test native)"})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG, protocol="native")
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed  # kế hoạch chờ duyệt (plan_update)
        plan_run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
        approve(client, headers, MANAGER, plan_run["proposal_id"])
        (processed,) = worker.resume_decided_runs()
        if processed.status == "waiting_children":
            processed = worker.resume_completed_assignments()[0]
    assert processed.status == "succeeded", processed
    root = processed.run_id
    with engine.connect() as conn:
        children = dict(conn.execute(select(assignments.c.target_agent_id, assignments.c.child_run_id).where(
            assignments.c.parent_run_id == root)).all())
        audit = conn.execute(select(audit_events.c.agent_id, audit_events.c.resource_id, audit_events.c.reason_code)
                             .where(audit_events.c.event == "tool_call", audit_events.c.org_id == ORG,
                                    audit_events.c.run_id.in_(list(children.values())))).all()
    # Mỗi lời gọi song song qua gate riêng (audit tool_call cho từng lời gọi).
    assert sorted((a.agent_id, a.resource_id, a.reason_code) for a in audit) == sorted([
        (A02, "fleet_describe_vehicles", "ok"), (A02, "fleet_export_vehicles", "ok"), (A03, "fleet_export_charging", "ok")])
    grouped = by_agent(script)
    # Một response hai lời gọi = một lượt model: A02 chỉ có 2 lượt (song song, rồi kết quả).
    assert len(grouped[A02]) == 2
    first_a02, second_a02 = grouped[A02]
    added = second_a02["input"][len(first_a02["input"]):]
    assert [item["name"] for item in added if item.get("type") == "function_call"] == [
        "fleet_describe_vehicles", "fleet_export_vehicles"]
    assert [item.get("type") for item in added[:4]] == ["function_call", "function_call", "function_call_output",
                                                        "function_call_output"]
    # Spec 046: mỗi lượt của cùng agent bắt đầu bằng nguyên văn input lượt trước; instructions không đổi.
    for requests in grouped.values():
        for before, after in zip(requests, requests[1:]):
            assert after["input"][: len(before["input"])] == before["input"]
            assert after["instructions"] == before["instructions"]
    # Sandbox gắn suốt run (kể cả lượt đầu của A01 khi chưa có file), danh sách tool không đổi giữa các lượt.
    first_a01, last_a01 = grouped[A01][0], grouped[A01][-1]
    assert container_of(first_a01) and first_a01["tools"][:-1] == last_a01["tools"][:-1]
    assert [tool["type"] for tool in first_a01["tools"]][-1] == "code_interpreter"
    history = client.get(f"/api/v1/conversations/{cid}/messages", headers=headers(MANAGER)).json()["items"]
    final = [m for m in history if m["run_id"] == root][-1]
    cited = {ref["source_id"] for ref in final["source_refs"] if ref["provider"] == "sandbox"}
    # Retest 04/10: tin mang cả nguồn chính A01 cite trong report (lần chạy code của A01), không chỉ nguồn của con.
    assert cited == {f"sandbox:{script.calls[A02]}", f"sandbox:{script.calls[A03]}", f"sandbox:{script.calls[A01]}"}
    # Sửa đổi Spec 050: nguồn cho người đọc theo Template (tiêu đề/loại ở tools.yaml `source`, không ở core) — một báo
    # cáo mỗi agent con, describe là tra cứu, export nằm dưới phép tính của con, tiêu đề không có ID.
    reports = {ref["agent_id"]: ref for ref in final["source_refs"] if ref["source_kind"] == "agent_report"}
    assert set(reports) == {A02, A03} and all(ref["title"].startswith("Báo cáo của ") for ref in reports.values())
    (describe,) = [ref for ref in final["source_refs"] if ref["source_id"].startswith("mcp:fleet_describe_vehicles:")]
    assert (describe["source_kind"], describe["title"]) == ("lookup", "Danh mục dữ liệu tình trạng xe")
    assert describe["source_id"] in reports[A02]["derived_from"]
    status_export = next(ref for ref in final["source_refs"]
                         if ref["source_id"].startswith("mcp:fleet_export_vehicles:"))
    assert status_export["source_kind"] == "data"
    assert status_export["title"].startswith("Nhật ký trạng thái xe · D05 · D06 · D07 · D08")
    a02_calc = next(ref for ref in final["source_refs"] if ref["source_id"] == f"sandbox:{script.calls[A02]}")
    assert a02_calc["derived_from"] == [status_export["source_id"]]
    assert a02_calc["title"].startswith("Phép tính trên Nhật ký trạng thái xe")
    assert a02_calc["source_id"] in reports[A02]["derived_from"]
    assert all("mcp:" not in (ref["title"] or "") and "ci_" not in (ref["title"] or "") for ref in final["source_refs"])
