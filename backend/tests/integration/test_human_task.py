"""Human task, cổng điều tra, member API và Template summary trên PostgreSQL (Spec 009 phase E).

`_sample_b` qua runner thật + HTTP: desk-orchestrator hỏi requester có điều tra không → giao
triage-lead → triage-lead giao song song kb-researcher (agent) và kỹ thuật viên (người) → người
nhận gửi kết quả qua `POST /tasks/{id}/result` → worker resume run → effect tới ops-lead.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.coordination.orchestrator import HUMAN_TASK_ACTION
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, EffectPayload, FinalOutcome, HumanRequestOutcome, ProposalDraft,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgRunStore
from persistence.schema import assignments, notifications, outbox_events, runs, tasks
from tests.template_fixtures import load_template_dir
from template.policy import build_template_policy
from template.repository import current_pin, load_members
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_DEPUTY, DESK_HEAD, DESK_ORCH, KB_RESEARCHER, OPS_LEAD, ORG_B, TRIAGE, answer_investigate_gate, api,
    approve, seed_template, start_chat, worker_for,
)
from tests.db_support import org_plan_first

TECH, TECH_OFF = "user-b-tech-1", "user-b-tech-2"
REPO_TEMPLATES = FIXTURE_TEMPLATES


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG_B):
        yield


class HumanTaskModel:
    """triage-lead giao kb-researcher + kỹ thuật viên (chọn trong task_candidate); orchestrator đề xuất effect."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        type(self).contexts.append(c)

        def request(target, key):
            return DelegationRequest(delegation_key=key, target_agent_id=target, allowed_scope_ref="ignored",
                                     objective="Kiểm tra máy in mạng tại chỗ (tổng hợp)")
        if c.agent_id == DESK_ORCH and c.phase == "act":
            return DelegateOutcome(assignments=[request(TRIAGE, "triage")])
        if c.agent_id == TRIAGE and c.phase == "act":
            techs = [m.principal_id for m in c.members if "task_candidate" in m.relations]
            return DelegateOutcome(assignments=[request(KB_RESEARCHER, "handbook"),
                                                *(request(tech, f"field-{tech}") for tech in techs)])
        if c.agent_id == TRIAGE:
            human = [r.human_result for r in c.child_results.values() if r.human_result is not None]
            return FinalOutcome(summary="Kết quả hiện trường: " + "; ".join(f"{h.outcome} - {h.summary}" for h in human))
        if c.agent_id == KB_RESEARCHER:
            return FinalOutcome(summary="Đã đọc thuật ngữ trong context (tổng hợp).")
        (effect,) = [item for item in c.effects if item.kind != "tool"]
        (candidate,) = effect.candidates
        return HumanRequestOutcome(wait_reason="approval", proposal=ProposalDraft(
            action=effect.effect_type, recipient_ref=candidate.principal_id, payload=EffectPayload(
                title="Khắc phục máy in lặp lỗi", summary="Tổng hợp kết quả kiểm tra hiện trường",
                requested_followup="Phân công khắc phục", fields={"priority": "cao"})))


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    HumanTaskModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", HumanTaskModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)


def start_investigation(client, headers, worker, requester):
    start_chat(client, headers, requester, DESK_ORCH, "Điều tra máy in mạng mất kết nối lặp lại.")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    resumed = answer_investigate_gate(client, headers, worker, requester, processed.run_id, "Có")
    return processed.run_id, resumed


def triage_run(client, headers, user, root_run_id):
    (child_id,) = client.get(f"/api/v1/runs/{root_run_id}", headers=headers(user)).json()["child_refs"]
    return child_id


def human_assignment(engine, parent_run_id):
    with engine.connect() as conn:
        return conn.execute(select(assignments).where(assignments.c.parent_run_id == parent_run_id,
                                                      assignments.c.assignee_kind == "user")).one()


def submit(client, headers, user, task_id, outcome="done", summary="Đã kiểm tra: máy in đổi IP sau khi khởi động lại", key=None):
    return client.post(f"/api/v1/tasks/{task_id}/result", json={"outcome": outcome, "summary": summary, "refs": ["anh-1"]},
                       headers={**headers(user), **({"Idempotency-Key": key} if key else {})})


def test_human_task_happy_path_resumes_run_and_reaches_effect(flow, engine):
    client, headers, worker = flow
    root_id, resumed = start_investigation(client, headers, worker, DESK_HEAD)
    assert resumed.status == "waiting_children"
    triage_id = triage_run(client, headers, DESK_HEAD, root_id)
    plan = next(c for c in HumanTaskModel.contexts if c.agent_id == TRIAGE and c.phase == "act")
    # Chỉ kỹ thuật viên khả dụng là task_candidate (tech-2 unavailable).
    assert [m.principal_id for m in plan.members if "task_candidate" in m.relations] == [TECH]

    row = human_assignment(engine, triage_id)
    # Requester trong chuỗi (tech-1 → ops-lead → desk-head): giao thẳng, không cần duyệt.
    assert (row.status, row.target_agent_id, row.child_run_id) == ("dispatched", TECH, None) and row.task_id
    task_id = row.task_id
    task = client.get(f"/api/v1/tasks/{task_id}", headers=headers(TECH))
    assert task.status_code == 200, task.text
    body = task.json()
    assert (body["assignee_kind"], body["source_run_id"], body["requester_ref"], body["status"]) == (
        "user", triage_id, DESK_HEAD, "open")
    # Requester cũng là owner của task để đọc (owner rule mở rộng).
    assert client.get(f"/api/v1/tasks/{task_id}", headers=headers(DESK_HEAD)).status_code == 200
    assert client.get(f"/api/v1/tasks/{task_id}", headers=headers(OPS_LEAD)).status_code in {403, 404}
    assert any(item["task_id"] == task_id and item["assignee_kind"] == "user"
               for item in client.get("/api/v1/tasks", headers=headers(DESK_HEAD)).json()["items"])
    with engine.connect() as conn:
        inbox = conn.execute(select(notifications.c.kind).where(notifications.c.recipient_id == TECH,
                                                                notifications.c.target_ref == task_id)).scalars().all()
    assert inbox == ["task.assigned"]
    # Run chờ người như chờ child: agent sibling đã xong, kết quả người chưa có.
    assert client.get(f"/api/v1/runs/{triage_id}", headers=headers(DESK_HEAD)).json()["status"] == "waiting_children"
    assert worker.resume_human_results() == []

    # Chỉ assignee gửi được kết quả.
    assert submit(client, headers, DESK_HEAD, task_id).status_code == 403
    assert submit(client, headers, OPS_LEAD, task_id).status_code in {403, 404}
    key = uuid.uuid4().hex
    first = submit(client, headers, TECH, task_id, key=key)
    assert first.status_code == 202, first.text
    assert (first.json()["status"], first.json()["outcome"], first.json()["processing_status"]) == ("completed", "done", "accepted")
    # Replay cùng key + payload trả lại receipt cũ; cùng key khác payload là conflict; gửi lần hai bị từ chối.
    replay = submit(client, headers, TECH, task_id, key=key)
    assert replay.status_code == 202 and replay.json() == first.json()
    assert submit(client, headers, TECH, task_id, summary="khác", key=key).status_code == 409
    assert submit(client, headers, TECH, task_id).status_code == 409

    done = [p for p in worker.resume_human_results() if p.run_id == triage_id]
    assert done and done[0].status == "succeeded"
    assert worker.resume_human_results() == []  # không giao lại kết quả
    synth = next(c for c in HumanTaskModel.contexts if c.agent_id == TRIAGE and c.phase == "synthesize")
    (human,) = [r for r in synth.child_results.values() if r.human_result is not None]
    assert (human.assignee_kind, human.human_result.outcome, human.human_result.refs) == ("user", "done", ["anh-1"])
    orchestrator = next(c for c in HumanTaskModel.contexts if c.agent_id == DESK_ORCH and c.phase == "synthesize")
    assert any("máy in đổi IP" in (r.summary or "") for r in orchestrator.child_results.values())

    root = client.get(f"/api/v1/runs/{root_id}", headers=headers(DESK_HEAD)).json()
    assert (root["status"], root["wait_reason"]) == ("waiting_human", "approval")
    approve(client, headers, DESK_HEAD, root["proposal_id"])
    finished = [p for p in worker.resume_decided_runs() if p.run_id == root_id]
    assert finished and finished[0].status == "succeeded"
    view = client.get(f"/api/v1/tasks/{task_id}", headers=headers(DESK_HEAD)).json()
    assert view["status"] == "completed" and view["human_result"]["outcome"] == "done"
    with engine.connect() as conn:
        events = conn.execute(select(outbox_events.c.payload).where(
            outbox_events.c.event_type == "assignment.completed", outbox_events.c.aggregate_id == row.assignment_id)).scalars().all()
    assert len(events) == 1 and events[0]["task_id"] == task_id and events[0]["assignee_kind"] == "user"

    # Task do effect đã duyệt tạo cho ops-lead (không có assignment, không run nào chờ): người nhận vẫn gửi kết quả
    # để đóng việc, một lần.
    with engine.connect() as conn:
        effect_task_id = conn.execute(select(tasks.c.task_id).where(
            tasks.c.assignee_ref == OPS_LEAD, tasks.c.source_run_id == root_id)).scalar_one()
    assert submit(client, headers, DESK_HEAD, effect_task_id).status_code == 403
    closed = submit(client, headers, OPS_LEAD, effect_task_id, summary="Đã khắc phục máy in")
    assert closed.status_code == 202, closed.text
    assert (closed.json()["status"], closed.json()["outcome"]) == ("completed", "done")
    assert submit(client, headers, OPS_LEAD, effect_task_id).status_code == 409
    effect_view = client.get(f"/api/v1/tasks/{effect_task_id}", headers=headers(OPS_LEAD)).json()
    assert effect_view["status"] == "completed" and effect_view["human_result"]["summary"] == "Đã khắc phục máy in"


def test_outside_chain_assignment_requires_approval_before_task(flow, engine):
    client, headers, worker = flow
    root_id, _ = start_investigation(client, headers, worker, DESK_DEPUTY)
    triage_id = triage_run(client, headers, DESK_DEPUTY, root_id)
    row = human_assignment(engine, triage_id)
    assert (row.status, row.task_id) == ("pending_approval", None)
    with engine.connect() as conn:
        assert conn.execute(select(tasks.c.task_id).where(tasks.c.source_run_id == triage_id)).first() is None
    triage = client.get(f"/api/v1/runs/{triage_id}", headers=headers(DESK_DEPUTY)).json()
    assert (triage["status"], triage["wait_reason"]) == ("waiting_human", "approval")
    view = approve(client, headers, DESK_DEPUTY, triage["proposal_id"])
    assert (view["action"], view["recipient_ref"], view["approver_ref"]) == (HUMAN_TASK_ACTION, TECH, DESK_DEPUTY)

    resumed = [p for p in worker.resume_decided_runs() if p.run_id == triage_id]
    assert resumed and resumed[0].status == "waiting_children"
    row = human_assignment(engine, triage_id)
    assert row.status == "dispatched" and row.task_id
    assert client.get(f"/api/v1/tasks/{row.task_id}", headers=headers(TECH)).json()["source_run_id"] == triage_id


def test_policy_approval_rule_on_task_create_routes_to_approval(flow, engine, monkeypatch):
    """Approval rule của policy trên `task.create` được tôn trọng ở đường chính: người nhận trong chuỗi
    (bình thường giao thẳng) vẫn phải qua proposal duyệt giao việc trước khi có task (gap 4)."""
    from governance.auth.policy import ApprovalRule, PolicyDocument
    from template.repository import TemplatePolicyRepository

    original = TemplatePolicyRepository.current_policy

    def with_rule(self, org_id):
        policy = original(self, org_id)
        return PolicyDocument(org_id=policy.org_id, grants=policy.grants, approval_rules=(
            ApprovalRule(rule_id="approve-field-task", action="task.create", resource_id=TECH),))
    monkeypatch.setattr(TemplatePolicyRepository, "current_policy", with_rule)

    client, headers, worker = flow
    root_id, _ = start_investigation(client, headers, worker, DESK_HEAD)
    triage_id = triage_run(client, headers, DESK_HEAD, root_id)
    row = human_assignment(engine, triage_id)
    assert (row.status, row.task_id) == ("pending_approval", None)
    triage = client.get(f"/api/v1/runs/{triage_id}", headers=headers(DESK_HEAD)).json()
    assert (triage["status"], triage["wait_reason"]) == ("waiting_human", "approval")
    view = approve(client, headers, DESK_HEAD, triage["proposal_id"])
    assert (view["action"], view["recipient_ref"]) == (HUMAN_TASK_ACTION, TECH)
    resumed = [p for p in worker.resume_decided_runs() if p.run_id == triage_id]
    assert resumed and resumed[0].status == "waiting_children"
    assert human_assignment(engine, triage_id).status == "dispatched"


def test_requester_cancel_delivers_cannot_do(flow, engine):
    client, headers, worker = flow
    root_id, _ = start_investigation(client, headers, worker, DESK_HEAD)
    triage_id = triage_run(client, headers, DESK_HEAD, root_id)
    task_id = human_assignment(engine, triage_id).task_id
    # Chỉ requester hủy được.
    denied = client.post(f"/api/v1/tasks/{task_id}/cancel", json={}, headers=headers(TECH))
    assert denied.status_code == 403
    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel", json={"reason": "Đã tự xử lý"}, headers=headers(DESK_HEAD))
    assert cancelled.status_code == 202, cancelled.text
    assert (cancelled.json()["status"], cancelled.json()["outcome"]) == ("cancelled", "cannot_do")
    assert submit(client, headers, TECH, task_id).status_code == 409  # đã đóng

    done = [p for p in worker.resume_human_results() if p.run_id == triage_id]
    assert done and done[0].status == "succeeded"
    synth = next(c for c in HumanTaskModel.contexts if c.agent_id == TRIAGE and c.phase == "synthesize")
    (human,) = [r.human_result for r in synth.child_results.values() if r.human_result is not None]
    assert (human.outcome, human.reason) == ("cannot_do", "cancelled_by_requester") and "Đã tự xử lý" in human.summary
    assert client.get(f"/api/v1/runs/{root_id}", headers=headers(DESK_HEAD)).json()["wait_reason"] == "approval"


def test_parent_run_failure_cancels_open_human_task(flow, engine):
    """Run giao việc dừng (failed): task còn mở bị hủy, người nhận được báo, run không chờ nữa."""
    client, headers, worker = flow
    root_id, _ = start_investigation(client, headers, worker, DESK_HEAD)
    triage_id = triage_run(client, headers, DESK_HEAD, root_id)
    task_id = human_assignment(engine, triage_id).task_id
    assert client.get(f"/api/v1/tasks/{task_id}", headers=headers(TECH)).json()["status"] == "open"

    PgRunStore(engine).update(triage_id, status="failed", wait_reason=None, wait_id=None, wait_revision=None,
                              failure={"code": "execution_failed", "message": "Lỗi thực thi (test)"})

    row = human_assignment(engine, triage_id)
    assert row.status == "completed"
    assert (row.result["human_result"]["outcome"], row.result["human_result"]["reason"]) == ("cannot_do", "parent_run_ended")
    view = client.get(f"/api/v1/tasks/{task_id}", headers=headers(TECH)).json()
    assert view["status"] == "cancelled"
    assert (view["human_result"]["outcome"], view["human_result"]["reason"]) == ("cannot_do", "parent_run_ended")
    inbox = client.get("/api/v1/notifications", headers=headers(TECH)).json()["items"]
    assert [n["kind"] for n in inbox if n["target_ref"] == task_id] == ["task.assigned", "task.cancelled"]
    assert submit(client, headers, TECH, task_id).status_code == 409  # đã đóng, không gửi kết quả được
    assert [p for p in worker.resume_human_results() if p.run_id == triage_id] == []
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.status).where(runs.c.run_id == triage_id)).scalar_one() == "failed"
        events = conn.execute(select(outbox_events.c.event_type).where(
            outbox_events.c.aggregate_id == row.assignment_id)).scalars().all()
    assert events == ["assignment.completed"]
    # Idempotent: cập nhật lại run đã failed không tạo notification/kết quả thứ hai.
    PgRunStore(engine).update(triage_id, status="failed")
    again = client.get("/api/v1/notifications", headers=headers(TECH)).json()["items"]
    assert [n["kind"] for n in again if n["target_ref"] == task_id] == ["task.assigned", "task.cancelled"]


def test_coordinator_inheriting_assign_permission_cannot_assign_without_own_rule(flow, engine, monkeypatch):
    """desk-orchestrator kế thừa `task.create` tới field-tech từ triage-lead (delegate) nhưng không có
    interaction rule của chính mình: giao thẳng cho kỹ thuật viên bị từ chối, không tạo task."""
    client, headers, worker = flow
    with engine.connect() as conn:
        pin = current_pin(conn, ORG_B)
        members = load_members(conn, ORG_B, pin.version)
    policy = build_template_policy(load_template_dir(REPO_TEMPLATES / "_sample_b"), template_digest=pin.digest,
                                   members=members)
    assert any(g.principal_id == DESK_ORCH and g.action.value == "task.create" and g.resource_id == TECH
               for g in policy.grants), "tiền đề: quyền giao việc được kế thừa từ delegate"

    def direct_to_tech(self, c):
        type(self).contexts.append(c)
        return DelegateOutcome(assignments=[DelegationRequest(
            delegation_key="field", target_agent_id=TECH, allowed_scope_ref="ignored",
            objective="Kiểm tra máy in tại chỗ (tổng hợp)")])
    monkeypatch.setattr(HumanTaskModel, "decide", direct_to_tech)
    root_id, resumed = start_investigation(client, headers, worker, DESK_HEAD)
    assert resumed.status == "failed"
    assert PgRunStore(engine).get(root_id).failure["code"] == "delegation_not_allowed"
    with engine.connect() as conn:
        assert conn.execute(select(tasks.c.task_id).where(tasks.c.source_run_id == root_id)).first() is None
        assert conn.execute(select(assignments.c.assignment_id).where(
            assignments.c.parent_run_id == root_id, assignments.c.assignee_kind == "user")).first() is None


def test_investigate_gate_no_ends_run_without_delegation(flow, engine):
    client, headers, worker = flow
    start_chat(client, headers, DESK_HEAD, DESK_ORCH, "Có nên điều tra máy in không?")
    processed = worker.poll_once()
    done = answer_investigate_gate(client, headers, worker, DESK_HEAD, processed.run_id, "Không, để sau")
    assert done.status == "succeeded"
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["status"] == "succeeded" and run["child_refs"] == []
    with engine.connect() as conn:
        assert conn.execute(select(assignments).where(assignments.c.parent_run_id == processed.run_id)).first() is None
    assert {c.agent_id for c in HumanTaskModel.contexts} == {DESK_ORCH}


# --- Member API và Template summary ---


def test_members_directory_visible_to_org_and_agent_details_need_agent_read(api, engine):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    seed_template(engine, "_sample", "org-sample")
    listed = client.get("/api/v1/members", headers=headers(TECH))
    assert listed.status_code == 200, listed.text
    members = {item["member_id"]: item for item in listed.json()["items"]}
    assert {DESK_HEAD, DESK_DEPUTY, OPS_LEAD, TECH, TECH_OFF, DESK_ORCH, TRIAGE, KB_RESEARCHER} <= set(members)
    assert members[TECH_OFF]["availability"] == "unavailable" and members[TECH]["reports_to"] == OPS_LEAD
    # Kỹ thuật viên thấy danh bạ agent nhưng không thấy instructions/model/tools.
    assert all(members[agent]["agent"] is None for agent in (DESK_ORCH, TRIAGE, KB_RESEARCHER))
    assert members[TRIAGE]["supervisor_ref"] == DESK_HEAD

    head = {item["member_id"]: item for item in client.get("/api/v1/members?kind=agent", headers=headers(DESK_HEAD)).json()["items"]}
    assert set(head) == {DESK_ORCH, TRIAGE, KB_RESEARCHER}
    assert head[DESK_ORCH]["agent"]["effects"] == ["request_follow_up"]  # role grant agent.read + người giám sát
    assert head[TRIAGE]["agent"]["delegate_ids"] == [KB_RESEARCHER]  # desk-head giám sát triage-lead
    assert head[KB_RESEARCHER]["agent"] is None  # người giám sát là phó quản lý
    deputy = client.get(f"/api/v1/members/{KB_RESEARCHER}", headers=headers(DESK_DEPUTY)).json()
    assert deputy["agent"]["tools"] == ["knowledge_search", "ticket_lookup"]

    techs = client.get("/api/v1/members?role=field-tech", headers=headers(TECH)).json()["items"]
    assert [item["member_id"] for item in techs] == [TECH, TECH_OFF]
    page = client.get("/api/v1/members?limit=2", headers=headers(TECH)).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = client.get(f"/api/v1/members?limit=100&cursor={page['next_cursor']}", headers=headers(TECH)).json()
    assert not {item["member_id"] for item in page["items"]} & {item["member_id"] for item in rest["items"]}
    # Member của org khác không lộ qua org này.
    assert client.get(f"/api/v1/members/{TECH}", headers=headers("user-sample-manager")).status_code == 404
    assert client.get("/api/v1/members/ghost", headers=headers(TECH)).status_code == 404


def test_template_summary_is_filtered_by_permission(api, engine):
    client, headers = api
    seed_template(engine, "_sample_b", ORG_B)
    tech = client.get("/api/v1/templates/current", headers=headers(TECH))
    assert tech.status_code == 200, tech.text
    body = tech.json()
    assert body["template_id"] == "_sample_b" and body["investigate_gate"] is True
    assert {role["role_id"] for role in body["roles"]} == {"desk-manager", "ops-lead", "field-tech", "org-admin"}
    assert [c["corpus_id"] for c in body["corpora"]] == ["service-glossary"]  # chỉ là reader của glossary
    assert body["effects"] == []
    assert all(agent["details"] is None for agent in body["agents"])

    head = client.get("/api/v1/templates/current", headers=headers(DESK_HEAD)).json()
    assert {c["corpus_id"] for c in head["corpora"]} == {"service-handbook", "service-glossary"}
    # Effect task + effect gọi tool ghi của kb-researcher (Spec 022; desk-manager chạy được kb-researcher).
    assert [(e["effect_type"], e["kind"]) for e in head["effects"]] == [
        ("request_follow_up", "task"), ("update_ticket_status", "tool")]
    details = {agent["member_id"]: agent["details"] for agent in head["agents"]}
    assert details[DESK_ORCH] is not None and details[KB_RESEARCHER] is None
    # Tool (Spec 012 §7): tool bind cho agent requester thấy, kèm risk tier; không URL/credential.
    tools = {tool["tool_id"]: tool for tool in head["tools"]}
    assert tools["ticket_lookup"] == {"tool_id": "ticket_lookup", "description": tools["ticket_lookup"]["description"],
                                      "connector": "mcp", "remote_tool": "lookup_ticket", "risk_tier": "R", "builtin": False,
                                      "connector_id": None, "connector_name": None, "connector_description": None}
    assert "knowledge_search" not in tools  # Spec 176: tool kho tri thức đã ngừng, version cũ còn binding cũng không hiện
    assert "127.0.0.1" not in str(head["tools"]) and body["tools"] == []
    # Người nhận effect thấy effect gửi tới role của mình.
    ops = client.get("/api/v1/templates/current", headers=headers(OPS_LEAD)).json()
    assert [e["effect_type"] for e in ops["effects"]] == ["request_follow_up"]
    # Org chưa có Template trả 409 template_not_configured: xem test_template_platform.


def test_template_assign_to_role_rule_requires_approval_inside_chain(flow, engine):
    """Approval rule `assign_to_role` của Template (Phase H) là sàn: kỹ thuật viên trong chuỗi của
    requester (bình thường giao thẳng) vẫn phải được duyệt trước khi có task."""
    from template.loader import check_template
    from template.model import AssignToRoleApproval
    from template.people import bind_people, load_people_file
    from template.repository import policy_repository
    from template.store import TemplateStore
    from test_effect_routing import PEOPLE

    base = load_template_dir(REPO_TEMPLATES / "_sample_b")
    rules = base.rules.model_copy(update={"approval_rules": (AssignToRoleApproval(kind="assign_to_role", role="field-tech"),)})
    template = check_template(base.model_copy(update={"rules": rules}))
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=True)
    try:
        policy = policy_repository(engine).current_policy(ORG_B)
        assert {(rule.action.value, rule.resource_id) for rule in policy.approval_rules} == {
            ("task.create", TECH), ("task.create", TECH_OFF)}

        client, headers, worker = flow
        root_id, _ = start_investigation(client, headers, worker, DESK_HEAD)
        triage_id = triage_run(client, headers, DESK_HEAD, root_id)
        row = human_assignment(engine, triage_id)
        assert (row.status, row.task_id) == ("pending_approval", None)
        with engine.connect() as conn:
            assert conn.execute(select(tasks.c.task_id).where(tasks.c.source_run_id == triage_id)).first() is None
        triage = client.get(f"/api/v1/runs/{triage_id}", headers=headers(DESK_HEAD)).json()
        assert (triage["status"], triage["wait_reason"]) == ("waiting_human", "approval")
        view = approve(client, headers, DESK_HEAD, triage["proposal_id"])
        assert (view["kind"], view["action"], view["recipient_ref"], view["approver_ref"]) == (
            "assignment", HUMAN_TASK_ACTION, TECH, DESK_HEAD)
        resumed = [p for p in worker.resume_decided_runs() if p.run_id == triage_id]
        assert resumed and resumed[0].status == "waiting_children"
        assert human_assignment(engine, triage_id).status == "dispatched"
    finally:
        seed_template(engine, "_sample_b", ORG_B)


def test_clear_conversations_removes_human_task_and_its_notification(flow, engine, database_url, monkeypatch):
    """Issue #110: xóa hội thoại phải xóa cả task (task gốc + việc giao cho người, chỉ nối bằng `source_run_id`) và
    thông báo của nó; trước đây task đã duyệt ở lần test trước còn lại, lần test sau người nhận thấy việc "đã duyệt"."""
    from scripts import clear_conversations

    client, headers, worker = flow
    root_id, _ = start_investigation(client, headers, worker, DESK_HEAD)
    triage_id = triage_run(client, headers, DESK_HEAD, root_id)
    task_id = human_assignment(engine, triage_id).task_id
    assert submit(client, headers, TECH, task_id).status_code == 202
    with engine.connect() as conn:
        conversation_id, root_task_id = conn.execute(select(runs.c.conversation_id, runs.c.task_id).where(
            runs.c.run_id == root_id)).one()
        # Task khác (hội thoại khác) không bị đụng.
        others = set(conn.execute(select(tasks.c.task_id).where(tasks.c.org_id == ORG_B)).scalars()) - {task_id, root_task_id}
    assert root_task_id

    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    assert clear_conversations.main(["--conversation", conversation_id, "--yes", "--force"]) == 0

    with engine.connect() as conn:
        left = set(conn.execute(select(tasks.c.task_id).where(tasks.c.org_id == ORG_B)).scalars())
        assert task_id not in left and root_task_id not in left
        assert others <= left
        assert conn.execute(select(runs.c.run_id).where(runs.c.conversation_id == conversation_id)).first() is None
        assert conn.execute(select(notifications.c.notification_id).where(
            notifications.c.target_ref.in_([task_id, root_task_id, root_id, triage_id]))).first() is None
