"""Effect tổng quát + routing theo role trên PostgreSQL (Spec 009 §4, §5; ADR 009 §3).

- `resolve_candidates`: member khả dụng giữ role theo member hiện hành.
- Gate recipient lúc thực thi: người nhận mất role/không khả dụng sau khi duyệt → không tạo task.
- `_sample_b` end-to-end: orchestrator → agent dẫn nhóm (lồng 2 cấp) → specialist → proposal có
  ứng viên → người duyệt → effect tới role ops-lead → task + notification.

Model scripted và dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from api.main import create_app
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, EffectPayload, FinalOutcome, HumanRequestOutcome, ProposalDraft,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import effects, member_profiles, notifications, runs, tasks, template_current
from task_services.platform import PlatformServices
from template.effects import catalog_view, resolve_candidates
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from test_template_platform import (
    CONFIG, MANAGER, ORCH, PEOPLE, REVIEWER, TemplateFlowModel, seed as seed_sample,
)
from tests.db_support import org_plan_first
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
ORG_B = "org-sample-b"
DESK_HEAD, DESK_DEPUTY, OPS_LEAD = "user-b-desk-head", "user-b-desk-deputy", "user-b-ops-lead"
DESK_ORCH, TRIAGE, KB_RESEARCHER = "desk-orchestrator", "triage-lead", "kb-researcher"


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG_B):
        yield


def seed_template(engine, name: str, org_id: str) -> int:
    template = load_template_dir(FIXTURE_TEMPLATES / name)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == org_id)).scalar_one_or_none()
    profiles = bind_people(load_people_file(PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None).version


def set_availability(engine, org_id: str, principal_id: str, availability: str) -> None:
    with engine.begin() as conn:
        version = conn.execute(select(template_current.c.version).where(template_current.c.org_id == org_id)).scalar_one()
        conn.execute(update(member_profiles).where(
            member_profiles.c.org_id == org_id, member_profiles.c.template_version == version,
            member_profiles.c.principal_id == principal_id).values(availability=availability))


@pytest.fixture
def api(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        def headers(user):
            return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}
        yield client, headers


def worker_for(engine, cp, org_id, protocol: str = "decision"):
    """Worker cho test. Mặc định protocol `decision` (Spec 043): các client OpenAI giả dùng helper này trả structured
    output `_Decision`; test protocol native truyền `protocol="native"`."""
    settings = replace(runner.RunnerSettings(CONFIG, org_id, .1, 10, 1000, timedelta(hours=1), 100),
                       model_protocol=protocol)
    return runner.build_worker(engine, cp, settings)


def start_chat(client, headers, user, agent_id, text):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": agent_id}, headers=headers(user))
    assert conversation.status_code == 201, conversation.text
    posted = client.post(f"/api/v1/conversations/{conversation.json()['conversation_id']}/messages",
                         headers=headers(user), json={"target_agent_id": agent_id, "text": text})
    assert posted.status_code == 202, posted.text


def approve(client, headers, user, proposal_id):
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(user)).json()
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(user), json={
        "proposal_revision": view["revision"], "expected_version": view["version"], "choice": "approve"})
    assert decided.status_code == 202, decided.text
    return view


def answer_investigate_gate(client, headers, worker, user, run_id, text):
    """_sample_b bật cổng "có điều tra không?": trả lời wait input rồi cho worker resume."""
    gate = client.get(f"/api/v1/runs/{run_id}", headers=headers(user)).json()
    assert (gate["wait_reason"], gate["wait_id"]) == ("input", f"{run_id}:investigate"), gate
    replied = client.post(f"/api/v1/runs/{run_id}/replies", headers=headers(user),
                          json={"wait_id": gate["wait_id"], "wait_revision": gate["wait_revision"], "text": text})
    assert replied.status_code == 202, replied.text
    return worker.resume_replied_runs()[0]


def test_resolve_candidates_uses_current_available_members(engine):
    seed_sample(engine)
    with engine.connect() as conn:
        assert [c.principal_id for c in resolve_candidates(conn, "org-sample", "reviewer")] == [REVIEWER]
        assert [c.principal_id for c in resolve_candidates(conn, "org-sample", "ops-manager")] == [MANAGER]
        assert resolve_candidates(conn, "org-sample", "ghost-role") == []
        assert resolve_candidates(conn, "org-without-template", "reviewer") == []  # org chưa có Template
    set_availability(engine, "org-sample", REVIEWER, "unavailable")
    with engine.connect() as conn:
        assert resolve_candidates(conn, "org-sample", "reviewer") == []
    set_availability(engine, "org-sample", "user-sample-reviewer-2", "available")
    with engine.connect() as conn:
        assert [c.principal_id for c in resolve_candidates(conn, "org-sample", "reviewer")] == ["user-sample-reviewer-2"]
    seed_sample(engine)  # version mới trả lại availability theo people file


def test_recipient_losing_availability_before_execution_blocks_effect(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_sample(engine)
    TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
    start_chat(client, headers, MANAGER, ORCH, "Phân tích đơn xuất trễ ở kho-a.")
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, "org-sample")
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        # Catalog chỉ mở cho agent được bind; specialist không đề xuất được effect.
        with engine.connect() as conn:
            orchestrator = catalog_view(conn, processed.run_id, ORCH)
            analyst = catalog_view(conn, processed.run_id, "stock-analyst")
        # Tool ghi của routine (Spec 165) cũng là effect (kind "tool") của điều phối.
        assert set(orchestrator.effects) == {"assign_task", "routine_create", "routine_update", "routine_delete"}
        assert analyst.effects == {}
        assert [c.principal_id for c in orchestrator.candidates["assign_task"]] == [REVIEWER]
        plan = next(c for c in TemplateFlowModel.contexts if c.agent_id == ORCH)
        assert [(e.effect_type, [m.principal_id for m in e.candidates]) for e in plan.effects if e.kind != "tool"] == [
            ("assign_task", [REVIEWER])]
        assert plan.effects[0].candidates[0].relations == ["effect_candidate"]

        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
        # Spec 140 §6: run chờ chính người duyệt → danh sách hội thoại báo `approval` kèm phiếu đang chờ.
        pending = next(item for item in client.get("/api/v1/conversations", headers=headers(MANAGER)).json()["items"]
                       if item["waiting_proposal_id"] == run["proposal_id"])
        assert pending["waiting_reason"] == "approval" and pending["waiting_since"] is not None
        proposal = approve(client, headers, MANAGER, run["proposal_id"])
        assert proposal["candidates"] == [REVIEWER]
        # Người nhận không còn khả dụng sau khi được duyệt: gate recipient chặn, không tạo task. Đếm task của người
        # nhận trước đó vì DB test dùng chung trong phiên (file test khác có thể đã giao việc cho người này).
        with engine.connect() as conn:
            reviewer_tasks = conn.execute(select(func.count()).select_from(tasks).where(
                tasks.c.assignee_ref == REVIEWER)).scalar_one()
        set_availability(engine, "org-sample", REVIEWER, "unavailable")
        waiting = worker.resume_decided_runs()[0]
        assert waiting.status == "waiting_human", waiting
        assert client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()["wait_reason"] == "access"
        # Plan UI/UX 14/10 (T5): danh sách hội thoại báo hội thoại đang chờ chính requester cấp quyền.
        listed = client.get("/api/v1/conversations", headers=headers(MANAGER)).json()["items"]
        with engine.connect() as conn:
            conversation_id = conn.execute(select(runs.c.conversation_id).where(
                runs.c.run_id == processed.run_id)).scalar_one()
        mine = next(item for item in listed if item["conversation_id"] == conversation_id)
        assert mine["waiting_reason"] == "access" and mine["waiting_since"] is not None
        assert mine["waiting_proposal_id"] is None
        effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                            params={"revision": proposal["revision"]}, headers=headers(MANAGER)).json()
        assert (effect["status"], effect["reason"], effect["task_ref"]) == ("waiting_access", "recipient_not_eligible", None)
        assert effect["effect_type"] == "assign_task"
        with engine.connect() as conn:
            assert conn.execute(select(func.count()).select_from(tasks).where(
                tasks.c.assignee_ref == REVIEWER)).scalar_one() == reviewer_tasks

        # Khả dụng lại + requester yêu cầu thử lại → cùng effect_key thành công, không cần model.
        set_availability(engine, "org-sample", REVIEWER, "available")
        access = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
        replied = client.post(f"/api/v1/runs/{processed.run_id}/replies", headers=headers(MANAGER),
                              json={"wait_id": access["wait_id"], "wait_revision": access["wait_revision"], "text": "Thử lại"})
        assert replied.status_code == 202, replied.text
        done = worker.resume_replied_runs()[0]
        assert done.status == "succeeded", done
        effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                            params={"revision": proposal["revision"]}, headers=headers(MANAGER)).json()
        assert effect["status"] == "succeeded" and effect["task_ref"]
        with engine.connect() as conn:
            row = conn.execute(select(effects.c.effect_type).where(effects.c.proposal_id == run["proposal_id"])).one()
            task = conn.execute(select(tasks.c.result_payload).where(tasks.c.task_id == effect["task_ref"])).scalar_one()
        assert row.effect_type == "assign_task"
        assert task["effect_payload"]["fields"] == {"due_date": "2026-09-30"}


class SampleBModel:
    """Model scripted cho _sample_b: orchestrator → triage-lead → kb-researcher, effect tới ops-lead."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        type(self).contexts.append(c)

        def delegate(agent_id, key):
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key=key, target_agent_id=agent_id, objective="Điều tra sự cố lặp lại (tổng hợp)",
                allowed_scope_ref="ignored")])
        if c.agent_id == DESK_ORCH and c.phase == "act":
            return delegate(TRIAGE, "triage")
        if c.agent_id == TRIAGE:
            if c.phase == "act":
                return delegate(KB_RESEARCHER, "handbook")
            return FinalOutcome(summary="Đã tra sổ tay qua specialist (tổng hợp).")
        if c.agent_id == KB_RESEARCHER:
            return FinalOutcome(summary="Đã đọc thuật ngữ trong context; chưa cần tra sổ tay.")
        (effect,) = [item for item in c.effects if item.kind != "tool"]
        (candidate,) = effect.candidates
        return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
            action=effect.effect_type, recipient_ref=candidate.principal_id, payload=EffectPayload(
                title="Khắc phục thiết bị lặp lỗi", summary="Kiểm tra lại thiết bị báo lỗi nhiều lần",
                requested_followup="Phân công người khắc phục", fields={"priority": "cao"})))


def test_sample_b_end_to_end_effect_with_role_routing(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    SampleBModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", SampleBModel)
    start_chat(client, headers, DESK_HEAD, DESK_ORCH, "Điều tra sự cố thiết bị lặp lại tuần này.")
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG_B)
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        answer_investigate_gate(client, headers, worker, DESK_HEAD, processed.run_id, "Có")
        assert {c.agent_id for c in SampleBModel.contexts} == {DESK_ORCH, TRIAGE, KB_RESEARCHER}
        # Chỉ orchestrator có effect task; ứng viên là ops-lead (một người, khả dụng). kb-researcher chỉ có effect
        # gọi tool ghi (Spec 022), không có người nhận.
        assert all({e.kind for e in c.effects} <= {"tool"} for c in SampleBModel.contexts if c.agent_id != DESK_ORCH)
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
        view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_HEAD)).json()
        assert (view["action"], view["recipient_ref"], view["candidates"]) == ("request_follow_up", OPS_LEAD, [OPS_LEAD])
        assert view["canonical_payload"]["fields"] == {"priority": "cao"}
        # Người duyệt là người khởi tạo run, không phải người khác cùng role.
        assert client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(DESK_DEPUTY)).status_code in {403, 404}

        approve(client, headers, DESK_HEAD, run["proposal_id"])
        done = worker.resume_decided_runs()[0]
        assert done.status == "succeeded", done
        effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                            params={"revision": view["revision"]}, headers=headers(DESK_HEAD)).json()
        assert effect["status"] == "succeeded" and effect["effect_type"] == "request_follow_up"
        task = client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=headers(OPS_LEAD))
        assert task.status_code == 200, task.text  # assignee đọc task của mình (S2)
        assert client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=headers("user-b-tech-1")).status_code in {403, 404}
        with engine.connect() as conn:
            inbox = conn.execute(select(notifications.c.kind, notifications.c.target_ref).where(
                notifications.c.recipient_id == OPS_LEAD)).all()
        assert ("task.assigned", effect["task_ref"]) in [tuple(row) for row in inbox]
