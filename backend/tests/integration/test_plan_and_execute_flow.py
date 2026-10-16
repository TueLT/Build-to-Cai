"""Kế hoạch của run — plan & execute (Spec 042) qua runner thật + PostgreSQL + HTTP, Template `_sample`.

sample-orchestrator bind tool `plan_update` (Spec 062 sửa đổi 10/10/2026) gọi tool → run dừng ở wait approval (proposal
`plan.approval`, notification, message ở hội thoại) → requester sửa rồi duyệt / yêu cầu lập lại / từ chối qua endpoint approval hiện có →
worker resume: giao việc theo kế hoạch đã duyệt, tiến độ theo bước (`GET /runs/{id}/plan`), thẻ giao việc trỏ bước.
Agent không bind tool `plan_update` giữ nguyên hành vi.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, MetricQuery, PlanProposalOutcome, PlanStep, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, decisions, messages, run_plans
from tests.template_fixtures import load_template_dir
from test_effect_routing import api, start_chat, worker_for  # noqa: F401  (fixture `api`)
from test_template_platform import ANALYST, MANAGER, ORCH, READER, REPO, REVIEWER, seed as seed_sample
from tests.db_support import set_approval_mode
from tests.template_fixtures import FIXTURE_TEMPLATES

ORG = "org-sample"


def _plan() -> PlanProposalOutcome:
    return PlanProposalOutcome(
        title="Rà soát đơn xuất trễ (tổng hợp)", scope="Kho mẫu, tuần mẫu",
        steps=[PlanStep(step_id="so-lieu", title="Đọc số liệu đơn xuất trễ", agent_ref=ANALYST,
                        expected_output="Số đơn trễ theo kho"),
               PlanStep(step_id="quy-dinh", title="Đối chiếu quy định tồn kho", agent_ref=READER,
                        expected_output="Điều khoản liên quan"),
               PlanStep(step_id="tong-hop", title="Tổng hợp và khuyến nghị")],
        assumptions=["Dữ liệu mẫu tổng hợp"], open_questions=["Có cần so với tuần trước không?"])


class PlanModel:
    """Orchestrator lập kế hoạch (khi bind tool `plan_update`), rồi giao việc theo các bước của kế hoạch đã duyệt."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == ANALYST:
            if c.metrics_results:
                return FinalOutcome(summary="Đã đọc số liệu tổng hợp")
            return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10",
                dimensions={"kho": ["kho-a"]}))
        if c.agent_id == READER:
            return FinalOutcome(summary="Đã đối chiếu quy định (tổng hợp)")
        if c.child_results:
            return FinalOutcome(summary="Tổng hợp theo kế hoạch (tổng hợp)")
        if c.planning is not None and (c.plan is None or c.plan.status == "revising"):
            return _plan()
        steps = [step for step in c.plan.steps] if c.plan is not None else [
            PlanStep(step_id="a", title="x", agent_ref=ANALYST), PlanStep(step_id="b", title="y", agent_ref=READER)]
        return DelegateOutcome(assignments=[
            DelegationRequest(delegation_key=step.step_id, target_agent_id=step.agent_ref,
                              objective=f"Việc của bước: {step.title}", allowed_scope_ref="ignored",
                              plan_step_id=step.step_id if c.plan is not None else None)
            for step in steps if step.agent_ref])


def _template(planning: bool):
    """`planning` = sample-orchestrator bind built-in tool `plan_update` (Spec 062 sửa đổi 10/10/2026; `_sample` khai sẵn tool)."""
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    if not planning:
        return template
    agents = tuple(agent.model_copy(update={"tools": (*agent.tools, "plan_update")})
                   if agent.member_id == ORCH else agent for agent in template.agents)
    return template.model_copy(update={"agents": agents})


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, request):
    """Luồng duyệt kế hoạch của Spec 042 = chế độ `plan_first` của requester (Spec 054)."""
    client, headers = api
    seed_sample(engine, _template(getattr(request, "param", True)))
    PlanModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", PlanModel)
    set_approval_mode(engine, ORG, MANAGER, "plan_first")
    try:
        with postgres_checkpointer(database_url) as cp:
            yield client, headers, worker_for(engine, cp, ORG)
    finally:
        set_approval_mode(engine, ORG, MANAGER, None)


def _start(client, headers, worker):
    start_chat(client, headers, MANAGER, ORCH, "Rà soát đơn xuất trễ và đối chiếu quy định (tổng hợp).")
    processed = worker.poll_once()
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    return processed, run


def _decide(client, headers, proposal_id, choice, comment=None, plan=None, user=MANAGER):
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(user)).json()
    body = {"proposal_revision": view["revision"], "expected_version": view["version"], "choice": choice}
    if comment:
        body["comment"] = comment
    if plan is not None:
        body["plan"] = plan
    return client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(user), json=body)


def _assignments(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(assignments).where(assignments.c.parent_run_id == run_id)).all()


def test_plan_edit_approve_then_execute_with_step_progress(flow, engine):
    client, headers, worker = flow
    processed, run = _start(client, headers, worker)
    run_id = processed.run_id
    assert processed.status == "waiting_human" and run["wait_reason"] == "approval" and run["has_plan"]
    assert run["proposal_id"] == f"{run_id}:plan" and _assignments(engine, run_id) == []

    plan = client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(MANAGER)).json()
    assert plan["status"] == "proposed" and plan["approved"] is None
    assert [step["agent_ref"] for step in plan["pending"]["steps"]] == [ANALYST, READER, None]
    pending = plan["pending_decision"]
    assert pending["can_decide"] and pending["approver_ref"] == MANAGER and pending["revision"] == 1
    assert pending["allowed_agents"] == [ORCH, ANALYST, READER]
    # Người không đọc được hội thoại không đọc được kế hoạch; approval là kind `plan`.
    assert client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(REVIEWER)).status_code in {403, 404}
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
    assert view["kind"] == "plan" and view["action"] == "plan.approval" and view["plan"]["title"] == _plan().title
    with engine.connect() as conn:
        texts = conn.execute(select(messages.c.text).where(messages.c.run_id == run_id)).scalars().all()
    # Spec 054 §6: tin kế hoạch dùng tên hiển thị của agent trong registry, không agent_id.
    plan_text = next(text for text in texts if "đề xuất kế hoạch" in text)
    assert plan_text.startswith("Điều phối rà soát kho đề xuất kế hoạch")
    assert "1. Đọc số liệu đơn xuất trễ — Phân tích số liệu kho" in plan_text
    assert ANALYST not in plan_text and ORCH not in plan_text

    # Bản sửa có agent ngoài danh sách được phép → 422, không ghi decision.
    bad = {"title": "Sửa sai", "steps": [{"step_id": "x", "title": "Việc", "agent_ref": "agent-khong-co"}]}
    rejected = _decide(client, headers, run["proposal_id"], "approve", plan=bad)
    assert rejected.status_code == 422 and rejected.json()["code"] == "invalid_plan_edit"
    assert _decide(client, headers, run["proposal_id"], "reject", plan=bad).status_code == 422

    # Người duyệt bỏ bước đối chiếu quy định và đổi tiêu đề: bản sửa là kế hoạch được duyệt.
    edited = {"title": "Chỉ đọc số liệu (người duyệt sửa)", "scope": "Kho mẫu",
              "steps": [{"step_id": "so-lieu", "title": "Đọc số liệu đơn xuất trễ kho-a", "agent_ref": ANALYST,
                         "expected_output": "Số đơn trễ"},
                        {"step_id": "tong-hop", "title": "Tổng hợp", "agent_ref": None}],
              "assumptions": ["Chỉ kho-a"], "open_questions": []}
    decided = _decide(client, headers, run["proposal_id"], "approve", comment="Bỏ phần quy định", plan=edited)
    assert decided.status_code == 202, decided.text
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "succeeded"
    (assignment,) = _assignments(engine, run_id)
    assert assignment.target_agent_id == ANALYST  # chỉ bước còn lại sau khi sửa được giao

    done = client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(MANAGER)).json()
    approved = done["approved"]
    assert done["status"] == "approved" and approved["edited"] and approved["title"] == edited["title"]
    assert [(s["step_id"], s["status"], s["attempts"]) for s in approved["steps"]] == [
        ("so-lieu", "done", 1), ("tong-hop", "done", 0)]
    assert approved["steps"][0]["thread_ids"] == [assignment.assignment_id]
    assert [(d["choice"], d["actor_ref"], d["edited"]) for d in done["decisions"]] == [("approve", MANAGER, True)]
    conversation = client.get(f"/api/v1/runs/{run_id}", headers=headers(MANAGER)).json()
    threads = client.get(f"/api/v1/conversations/{_conversation_of(engine, run_id)}/threads",
                         headers=headers(MANAGER)).json()["items"]
    assert conversation["status"] == "succeeded"
    assert threads[0]["plan_step"] == {"step_id": "so-lieu", "number": 1, "title": "Đọc số liệu đơn xuất trễ kho-a",
                                       "removed": False}
    assert approved["removed_steps"] == []  # Spec 062 (D6): bản duyệt đầu tiên chưa bỏ bước nào
    # Spec 062 (D22): chưa có bản trước; bản người duyệt sửa giữ giờ của bản agent gửi.
    assert done["history"] == [] and approved["created_at"]
    synthesized = [c for c in PlanModel.contexts if c.agent_id == ORCH][-1]
    assert synthesized.plan.edited and [s.status for s in synthesized.plan.steps] == ["done", "in_progress"]
    with engine.connect() as conn:
        audit = [tuple(row) for row in conn.execute(select(audit_events.c.event, audit_events.c.actor_id).where(
            audit_events.c.run_id == run_id)).all()]
        payload = conn.execute(select(decisions.c.payload).where(decisions.c.proposal_id == run["proposal_id"])).scalar()
    assert ("plan.edited", MANAGER) in audit and ("plan.proposed", ORCH) in audit and ("plan.approved", ORCH) in audit
    assert payload["plan"]["title"] == edited["title"]


def _conversation_of(engine, run_id):
    from persistence.schema import runs
    with engine.connect() as conn:
        return conn.execute(select(runs.c.conversation_id).where(runs.c.run_id == run_id)).scalar_one()


def test_plan_reject_with_reason_revises_then_reject_stops(flow, engine):
    client, headers, worker = flow
    processed, run = _start(client, headers, worker)
    run_id = processed.run_id
    assert _decide(client, headers, run["proposal_id"], "revise", "Thêm bước so với tuần trước").status_code == 202
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "waiting_human"
    again = client.get(f"/api/v1/runs/{run_id}", headers=headers(MANAGER)).json()
    assert (again["wait_reason"], again["wait_revision"]) == ("approval", 2)
    revised_ctx = [c for c in PlanModel.contexts if c.agent_id == ORCH and c.phase == "plan_decided"][-1]
    assert "Thêm bước so với tuần trước" in revised_ctx.feedback
    plan = client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(MANAGER)).json()
    assert plan["status"] == "proposed" and plan["pending"]["revision"] == 2
    assert [d["choice"] for d in plan["decisions"]] == ["revise"]

    assert _decide(client, headers, run["proposal_id"], "reject", "Không cần làm").status_code == 202
    (stopped,) = worker.resume_decided_runs()
    assert stopped.status == "succeeded" and _assignments(engine, run_id) == []
    final = client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(MANAGER)).json()
    assert final["status"] == "rejected" and final["pending_decision"] is None
    with engine.connect() as conn:
        status = conn.execute(select(run_plans.c.status).where(run_plans.c.run_id == run_id)).scalar_one()
        texts = conn.execute(select(messages.c.text).where(messages.c.run_id == run_id)).scalars().all()
    assert status == "rejected" and any("từ chối kế hoạch" in text for text in texts)


@pytest.mark.parametrize("flow", [False], indirect=True)
def test_agent_without_planning_is_unchanged(flow, engine):
    client, headers, worker = flow
    processed, run = _start(client, headers, worker)
    assert processed.status == "succeeded" and not run["has_plan"]
    assert {row.target_agent_id for row in _assignments(engine, processed.run_id)} == {ANALYST, READER}
    assert client.get(f"/api/v1/runs/{processed.run_id}/plan", headers=headers(MANAGER)).status_code == 404
    assert all(c.planning is None and c.plan is None for c in PlanModel.contexts)


# --- Spec 054 §2: chế độ duyệt Tự động (mặc định của người dùng) ---


@pytest.fixture
def auto_flow(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_sample(engine, _template(True))
    PlanModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", PlanModel)
    set_approval_mode(engine, ORG, MANAGER, None)  # chưa chọn = `auto`
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG)


def test_auto_mode_applies_plan_without_proposal_and_publishes_plan_event(auto_flow, engine):
    from persistence.schema import outbox_events, proposals, turn_requests

    client, headers, worker = auto_flow
    processed, run = _start(client, headers, worker)
    run_id = processed.run_id
    # Kế hoạch tự áp dụng: không có phiếu duyệt kế hoạch, việc giao theo bước chạy ngay trong cùng lượt worker.
    assert processed.status == "succeeded" and run["has_plan"]
    assert {row.target_agent_id for row in _assignments(engine, run_id)} == {ANALYST, READER}
    plan = client.get(f"/api/v1/runs/{run_id}/plan", headers=headers(MANAGER)).json()
    assert plan["status"] == "approved" and plan["pending_decision"] is None
    assert (plan["approved"]["revision"], plan["approved"]["approval"]) == (1, "auto")
    assert [s["status"] for s in plan["approved"]["steps"]] == ["done", "done", "done"]
    first = [c for c in PlanModel.contexts if c.agent_id == ORCH][0]
    assert first.approval_mode == "auto" and first.planning.approval == "auto"
    with engine.connect() as conn:
        mode = conn.execute(select(turn_requests.c.approval_mode).where(turn_requests.c.run_id == run_id)).scalar_one()
        plan_proposals = conn.execute(select(proposals.c.proposal_id).where(
            proposals.c.run_id == run_id, proposals.c.action == "plan.approval")).all()
        audit = [row.event for row in conn.execute(select(audit_events.c.event).where(
            audit_events.c.run_id == run_id, audit_events.c.event.like("plan.%"))).all()]
        events = conn.execute(select(outbox_events.c.payload, outbox_events.c.aggregate_version).where(
            outbox_events.c.event_type == "run.plan_updated", outbox_events.c.aggregate_id == run_id)
            .order_by(outbox_events.c.aggregate_version)).all()
        texts = conn.execute(select(messages.c.text).where(messages.c.run_id == run_id)).scalars().all()
    assert mode == "auto" and plan_proposals == []
    assert audit == ["plan.auto_applied"]  # không có `plan.proposed`/quyết định của con người
    assert events and events[0].payload == {"run_id": run_id, "root_run_id": run_id, "revision": 1,
                                            "status": "approved", "approval": "auto"}
    assert [event.aggregate_version for event in events] == list(range(1, len(events) + 1))
    assert not any("đề xuất kế hoạch" in text for text in texts)


def test_changing_mode_mid_request_keeps_pinned_mode_and_pending_plan(flow, engine):
    """Acceptance 5: đổi chế độ khi request đang chờ không đổi `turn_requests.approval_mode` và không tự duyệt phiếu."""
    from persistence.schema import turn_requests

    client, headers, worker = flow
    processed, run = _start(client, headers, worker)
    assert (processed.status, run["wait_reason"]) == ("waiting_human", "approval")
    current = client.get("/api/v1/me/preferences", headers=headers(MANAGER)).json()
    assert current["approval_mode"] == "plan_first"
    changed = client.put("/api/v1/me/preferences", headers=headers(MANAGER),
                         json={"approval_mode": "auto", "expected_version": current["version"]})
    assert changed.status_code == 200, changed.text
    assert worker.resume_decided_runs() == []
    still = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert (still["status"], still["wait_reason"]) == ("waiting_human", "approval")
    with engine.connect() as conn:
        mode = conn.execute(select(turn_requests.c.approval_mode).where(
            turn_requests.c.run_id == processed.run_id)).scalar_one()
    assert mode == "plan_first"
    assert client.get(f"/api/v1/runs/{processed.run_id}/plan", headers=headers(MANAGER)).json()["status"] == "proposed"


def test_auto_applied_plan_is_saved_before_the_graph_segment_ends(auto_flow, engine, monkeypatch):
    """Sửa đổi Spec 062 12/10/2026 (F5): bản tự áp dụng được lưu ngay trong `record_plan` (thẻ kế hoạch + event
    `run.plan_updated` tới web liền), không đợi đoạn graph dừng; `created_at` theo giờ database (F6)."""
    client, headers, worker = auto_flow
    seen: list = []
    decide = PlanModel.decide

    def watching(self, c):
        if c.agent_id == ORCH and c.plan is not None and not c.child_results:
            with engine.connect() as conn:  # lượt model ngay sau `record_plan`, cùng đoạn graph
                seen.append(conn.execute(select(run_plans.c.status, run_plans.c.plan).where(
                    run_plans.c.run_id == c.run_id)).first())
        return decide(self, c)

    monkeypatch.setattr(PlanModel, "decide", watching)
    processed, _ = _start(client, headers, worker)
    assert seen and seen[0] is not None and seen[0].status == "approved"
    stored = seen[0].plan["approved"]
    assert stored["approval"] == "auto" and stored["created_at"]
    with engine.connect() as conn:
        final = conn.execute(select(run_plans.c.plan).where(run_plans.c.run_id == processed.run_id)).scalar_one()
    assert final["approved"]["created_at"] == stored["created_at"]  # lưu lại sau đoạn graph không đổi bản


def test_plan_reason_note_stays_before_plan_when_db_clock_steps_back(auto_flow, engine, monkeypatch):
    """F6 (live 12/10/2026): câu model viết kèm `plan_update` (`msg:<run>:progress:<n>`) được ghi trước bản kế hoạch, nhưng
    đồng hồ database bị chỉnh lùi giữa hai lần ghi (đồng hồ container local chạy nhanh rồi bị kéo lùi ~1,7 s) → giờ câu
    muộn hơn giờ bản kế hoạch và web xếp câu sau thẻ. Mô phỏng: đẩy giờ câu lên 2 s ngay sau khi ghi. `created_at` của bản
    kế hoạch phải không sớm hơn câu của chính lượt đó."""
    from datetime import datetime

    from sqlalchemy import text as sql

    from harness.runtime.progress import publish_model_text
    from persistence.run_activity import PgRunActivity

    client, headers, worker = auto_flow
    decide = PlanModel.decide
    reason = "Tôi lập kế hoạch đọc số liệu và đối chiếu quy định trước khi giao việc."

    def with_reason(self, c):
        outcome = decide(self, c)
        if isinstance(outcome, PlanProposalOutcome):
            publish_model_text(reason)
        return outcome

    noted = PgRunActivity.progress_noted

    def clock_steps_back(self, **kwargs):
        noted(self, **kwargs)
        with engine.begin() as conn:
            conn.execute(sql("UPDATE messages SET created_at = created_at + interval '2 seconds' "
                             "WHERE message_id = :id"),
                         {"id": f"msg:{kwargs['run_id']}:progress:{kwargs['step_no']}"})

    monkeypatch.setattr(PlanModel, "decide", with_reason)
    monkeypatch.setattr(PgRunActivity, "progress_noted", clock_steps_back)
    processed, _ = _start(client, headers, worker)
    with engine.connect() as conn:
        notes = conn.execute(select(messages.c.message_id, messages.c.text, messages.c.created_at).where(
            messages.c.run_id == processed.run_id, messages.c.message_id.like(f"msg:{processed.run_id}:progress:%"))
            .order_by(messages.c.sequence)).all()
        plan = conn.execute(select(run_plans.c.plan).where(run_plans.c.run_id == processed.run_id)).scalar_one()
    (note,) = [row for row in notes if row.text == reason]
    created = datetime.fromisoformat(plan["approved"]["created_at"].replace("Z", "+00:00"))
    assert created > note.created_at  # web xếp theo giờ (ms): câu lý do đứng trước thẻ kế hoạch
