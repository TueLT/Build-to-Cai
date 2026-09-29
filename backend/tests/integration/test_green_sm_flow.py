"""Template green_sm_fleet end-to-end trên PostgreSQL + HTTP + runner thật + MCP server fleet thật (bản seed đóng băng).

Model scripted (không gọi OpenAI) chỉ để đi đúng đường của platform; không chứng minh chất lượng suy luận của agent:

1. Luồng phân tích (hình dạng K1): quản lý hỏi A01 → A01 giao SONG SONG A02 + A03 trong một lượt → mỗi agent gọi đúng
   tool của mình qua gate `tool.execute` → A01 nhận contract JSON trong kết quả con (nguyên tắc 3) → câu trả lời cite
   nguồn MCP của cả hai tool. Kiểm cô lập: tool/corpus/delegate trong context của từng agent.
2. A01 gọi tool của chính mình (`run_scenario`) chỉ với phương án; tool tự đọc dữ liệu, input chứa số liệu bị từ chối
   trong payload (platform status vẫn ok).
3. Luồng cảnh báo: routine đầu ca của A05 → evaluate_alert_rules → effect canh_bao_doi_xe chờ quản lý duyệt → duyệt →
   task + notification tới role quan-ly-doi-xe.
"""

import json
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, EffectPayload, FinalOutcome, HumanRequestOutcome, Observation, ProposalDraft,
    Report, ToolCallOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, runs, template_current
from task_services.platform import PlatformServices
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.fleet_support import FLEET_TEMPLATE, REPO, fleet_session

CONFIG = REPO / "configs"
PEOPLE = CONFIG / "environments" / "local" / "people.yaml"
ORG = "org-green-sm"
MANAGER = "user-fleet-manager"
A01, A02, A03, A04, A05 = ("gsm-quan-ly-doi-xe", "gsm-tinh-trang-xe", "gsm-ha-tang-sac", "gsm-nhu-cau-khu-vuc",
                           "gsm-noti-bot")
VEHICLE_ARGS = {"scope": "KV02", "at": "2026-12-28T06:00"}
CHARGING_ARGS = {"stations": "KV02", "window": "2026-12-28T05:00/2026-12-28T08:00"}
PLAN = [{"option_id": "A", "actions": [{"vehicle_id": "V002", "action": "bao_duong", "ngay": "2026-12-28",
                                        "xuong_id": "X01"}]}]
SCENARIO_ARGS = {"scenario_id": "test", "plan_version": 1, "scope": "ALL", "time_window": "2026-12-28/2027-01-03",
                 "options": json.dumps(PLAN)}


@pytest.fixture(scope="module")
def fleet(tmp_path_factory):
    directory = tmp_path_factory.mktemp("gsm-flow")
    with fleet_session(directory, call_log=directory / "calls.jsonl") as server:
        yield server, directory / "calls.jsonl"


def seed(engine) -> None:
    template = load_template_dir(FLEET_TEMPLATE)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == ORG)).scalar_one_or_none()
    profiles = bind_people(load_people_file(PEOPLE), template)
    TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None)


def tool_sources(context) -> list[str]:
    """Source MCP ok trong kết quả con và kết quả tool của chính run (để cite)."""
    results = [r for child in context.child_results.values() for r in child.tool_results] + list(context.tool_results)
    return sorted(e.source_ref.source_id for r in results if r.status == "ok" for e in r.evidence)


def contracts_seen(context) -> dict[str, dict]:
    """Contract JSON mà context thấy được qua kết quả tool (của chính run hoặc của run con)."""
    results = [r for child in context.child_results.values() for r in child.tool_results] + list(context.tool_results)
    return {r.tool_id: json.loads(r.evidence[0].excerpt) for r in results if r.status == "ok" and r.evidence}


class FleetModel:
    """Model scripted: chỉ quyết định theo agent + context để đi hết đường platform (dữ liệu tổng hợp)."""

    contexts: list = []

    def __init__(self, *args, **kwargs):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == A01 and "mô phỏng" in c.objective:
            if not c.tool_results:
                return ToolCallOutcome(tool_id="run_scenario", args=SCENARIO_ARGS)
            if len(c.tool_results) == 1:
                bad = dict(SCENARIO_ARGS, options=json.dumps([{"option_id": "A", "actions": [
                    PLAN[0]["actions"][0] | {"odo_km": 239700}]}]))
                return ToolCallOutcome(tool_id="run_scenario", args=bad)
            return FinalOutcome(summary="Đã mô phỏng (test)")
        if c.agent_id == A01:
            if not c.child_results:
                return DelegateOutcome(assignments=[
                    DelegationRequest(delegation_key="xe", target_agent_id=A02, allowed_scope_ref="ignored",
                                      objective="get_vehicle_snapshot scope KV02 tại 2026-12-28T06:00 (test)"),
                    DelegationRequest(delegation_key="sac", target_agent_id=A03, allowed_scope_ref="ignored",
                                      objective="get_charging_snapshot trạm KV02, 05:00–08:00 ngày 28/12 (test)")])
            sources = tool_sources(c)
            vehicle = contracts_seen(c)["get_vehicle_snapshot"]
            ratio = vehicle["readiness_ratio"]
            return FinalOutcome(summary="FleetAssessment (test)", report=Report(observations=[Observation(
                statement=f"Tỷ lệ sẵn sàng {ratio['numerator']}/{ratio['denominator']} (test)", claim_type="observation",
                source_refs=sources)], source_refs=sources))
        if c.agent_id in (A02, A03):
            tool, args = ("get_vehicle_snapshot", VEHICLE_ARGS) if c.agent_id == A02 else \
                ("get_charging_snapshot", CHARGING_ARGS)
            if not c.tool_results:
                return ToolCallOutcome(tool_id=tool, args=args)
            return FinalOutcome(summary=f"Đã gọi {tool} (test)")
        if c.agent_id == A05:
            if not c.tool_results:
                return ToolCallOutcome(tool_id="evaluate_alert_rules", args={"kpi_snapshot_ts": "latest"})
            sources = tool_sources(c)
            evaluation = contracts_seen(c)["evaluate_alert_rules"]
            (effect,) = c.effects
            listing = "; ".join(f"{a['rule_id']} {a['scope']} {a['kpi']}={a['value']}" for a in evaluation["alerts"])
            return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
                action=effect.effect_type, recipient_ref=effect.candidates[0].principal_id, payload=EffectPayload(
                    title="Cảnh báo đầu ca (test)", summary=listing or "không có cảnh báo",
                    observations=[Observation(statement=listing, claim_type="observation", source_refs=sources)],
                    source_refs=sources,
                    fields={"kpi_snapshot_ts": evaluation["kpi_snapshot_ts"], "muc_do": "canh_bao",
                            "rule_ids": ",".join(sorted({a["rule_id"] for a in evaluation["alerts"]}))})))
        raise AssertionError(f"agent không mong đợi: {c.agent_id}")


@pytest.fixture
def stack(engine, database_url, monkeypatch, fleet):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    seed(engine)
    FleetModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", FleetModel)
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100)
    with postgres_checkpointer(database_url) as cp, TestClient(app) as client:
        def headers(user=MANAGER):
            return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}
        yield client, headers, runner.build_worker(engine, cp, settings), fleet[1]


def test_manager_asks_a01_parallel_delegation_to_a02_a03_and_cited_answer(stack, engine):
    client, headers, worker, call_log = stack
    before = len(call_log.read_text(encoding="utf-8").splitlines()) if call_log.exists() else 0
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": A01}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                         json={"target_agent_id": A01, "text": "Vì sao tỷ lệ sẵn sàng đầu ca sáng ở KV02 thấp? (test)"})
    assert posted.status_code == 202, posted.text
    processed = worker.poll_once()
    assert processed.status == "succeeded", processed

    with engine.connect() as conn:
        children = conn.execute(select(assignments.c.target_agent_id, assignments.c.child_run_id).where(
            assignments.c.parent_run_id == processed.run_id)).all()
        child_runs = conn.execute(select(runs.c.agent_id, runs.c.status).where(
            runs.c.parent_run_id == processed.run_id)).all()
        audit = conn.execute(select(audit_events.c.agent_id, audit_events.c.resource_id, audit_events.c.reason_code,
                                    audit_events.c.actor_id).where(
            audit_events.c.event == "tool_call", audit_events.c.org_id == ORG,
            audit_events.c.run_id.in_([c.child_run_id for c in children]))).all()
    # Một lượt delegate hai đích → hai assignment của cùng run cha, dispatch song song.
    assert sorted(c.target_agent_id for c in children) == sorted([A02, A03])
    assert sorted(child_runs) == sorted([(A02, "succeeded"), (A03, "succeeded")])
    assert sorted((a.agent_id, a.resource_id, a.reason_code, a.actor_id) for a in audit) == sorted([
        (A02, "get_vehicle_snapshot", "ok", MANAGER), (A03, "get_charging_snapshot", "ok", MANAGER)])

    by_agent = {}
    for context in FleetModel.contexts:
        by_agent.setdefault(context.agent_id, []).append(context)
    # Cô lập: mỗi agent chỉ thấy tool của mình; A01 chỉ giao được cho A02–A04 và không nạp corpus quy tắc của họ.
    assert [t.tool_id for t in by_agent[A01][0].tools] == ["run_scenario"]
    assert sorted(d.agent_id for d in by_agent[A01][0].delegates) == sorted([A02, A03, A04])
    assert {t.tool_id for t in by_agent[A02][0].tools} == {"get_vehicle_snapshot", "get_maintenance_snapshot",
                                                           "validate_plan_vehicle"}
    assert {t.tool_id for t in by_agent[A03][0].tools} == {"get_charging_snapshot", "validate_plan_charging"}
    a01_corpora = {ref for k in by_agent[A01][0].knowledge_results for ref in k.corpus_refs}
    assert a01_corpora == {"dinh-nghia-trang-thai-xe", "dinh-nghia-kpi", "tham-so-mo-phong"}
    assert {ref for k in by_agent[A03][0].knowledge_results for ref in k.corpus_refs} == {
        "dinh-nghia-trang-thai-xe", "dinh-nghia-kpi", "quy-dinh-tram-sac"}
    assert all(not c.delegates for agent in (A02, A03) for c in by_agent[agent])

    # A01 thấy contract JSON do tool của A02/A03 trả về qua kết quả giao việc (không tự đọc dữ liệu).
    synth = by_agent[A01][-1]
    seen = contracts_seen(synth)
    assert seen["get_vehicle_snapshot"]["contract"] == "VehicleSnapshot"
    assert seen["get_vehicle_snapshot"]["readiness_ratio"]["numerator"] == 3
    assert seen["get_charging_snapshot"]["contract"] == "ChargingSnapshot"
    assert all(len(r.evidence[0].excerpt) <= 8000 and not r.truncated
               for child in synth.child_results.values() for r in child.tool_results)

    history = client.get(f"/api/v1/conversations/{cid}/messages", headers=headers()).json()["items"]
    final = [m for m in history if m["run_id"] == processed.run_id][-1]
    cited = {ref["source_id"].split(":")[1] for ref in final["source_refs"] if ref["provider"] == "mcp"}
    assert cited == {"get_vehicle_snapshot", "get_charging_snapshot"}
    calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()[before:]]
    assert sorted((c["tool"], c["status"]) for c in calls) == [("get_charging_snapshot", "OK"),
                                                              ("get_vehicle_snapshot", "OK")]


def test_a01_runs_scenario_with_plan_only(stack, engine):
    client, headers, worker, _ = stack
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": A01}, headers=headers())
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                         json={"target_agent_id": A01, "text": "Chạy mô phỏng một phương án (test)"})
    assert posted.status_code == 202, posted.text
    processed = worker.poll_once()
    assert processed.status == "succeeded", processed
    last = [c for c in FleetModel.contexts if c.agent_id == A01][-1]
    first, rejected = (json.loads(r.evidence[0].excerpt) for r in last.tool_results)
    assert first["contract"] == "ScenarioComparison" and first["status"] == "OK"
    assert first["options"][0]["option_id"] == "A" and first["baseline"]["tong_thieu_so_voi_can"] > 0
    assert (rejected["status"], rejected["errors"][0]["code"]) == ("NEEDS_INPUT", "business_data_rejected")
    assert [r.status for r in last.tool_results] == ["ok", "ok"]  # lỗi nghiệp vụ nằm trong payload
    with engine.connect() as conn:
        audit = conn.execute(select(audit_events.c.resource_id, audit_events.c.reason_code).where(
            audit_events.c.event == "tool_call", audit_events.c.run_id == processed.run_id)).all()
    assert sorted(audit) == [("run_scenario", "ok"), ("run_scenario", "ok")]


def test_shift_start_routine_a05_alert_effect_needs_manager_approval(stack):
    client, headers, worker, _ = stack
    routine_id = f"routine_tpl_{ORG}__canh-bao-dau-ca-sang"
    triggered = client.post(f"/api/v1/routines/{routine_id}/trigger", headers=headers())
    assert triggered.status_code == 202, triggered.text
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
    assert (run["agent_ref"], run["wait_reason"]) == (A05, "approval")
    proposal = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers()).json()
    assert (proposal["action"], proposal["recipient_ref"], proposal["approver_ref"], proposal["candidates"]) == (
        "canh_bao_doi_xe", MANAGER, MANAGER, [MANAGER])
    fields = proposal["canonical_payload"]["fields"]
    assert fields["kpi_snapshot_ts"] == "2026-12-28T22:00:00+07:00" and fields["rule_ids"] == "R04"
    a05 = [c for c in FleetModel.contexts if c.agent_id == A05]
    assert [t.tool_id for t in a05[0].tools] == ["evaluate_alert_rules"] and not a05[0].delegates
    assert not a05[0].knowledge_results  # A05 không bind corpus: chỉ thấy kpi_snapshot qua tool

    decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(), json={
        "proposal_revision": proposal["revision"], "expected_version": proposal["version"], "choice": "approve"})
    assert decided.status_code == 202, decided.text
    assert worker.resume_decided_runs()[0].status == "succeeded"
    effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect", params={"revision": proposal["revision"]},
                        headers=headers()).json()
    assert effect["status"] == "succeeded" and effect["task_ref"] and effect["effect_type"] == "canh_bao_doi_xe"
    inbox = client.get("/api/v1/notifications", headers=headers()).json()["items"]
    assert any(n["kind"] == "task.assigned" and n["target_ref"] == effect["task_ref"] for n in inbox)
