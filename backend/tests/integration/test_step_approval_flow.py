"""Agent xin duyệt một bước (Phase H) qua runner thật + PostgreSQL + HTTP, Template `_sample`.

sample-orchestrator trả outcome `step_approval` kèm hành động giao stock-analyst → run dừng ở wait
approval → proposal `step.approval` (digest, notification, audit) → requester quyết định qua endpoint
approval hiện có → worker resume: duyệt thì chạy đúng hành động; từ chối thì không giao việc; yêu cầu
sửa thì ghi chú tới agent và lần xin sau là revision mới.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, MetricQuery, StepApprovalOutcome, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, audit_events, messages, notifications, proposals
from test_effect_routing import api, start_chat, worker_for  # noqa: F401  (fixture `api`)
from test_template_platform import ANALYST, MANAGER, ORCH, REVIEWER, seed as seed_sample

ORG = "org-sample"


def _delegate(objective: str) -> DelegateOutcome:
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key="metrics", target_agent_id=ANALYST,
                                                          objective=objective, allowed_scope_ref="ignored")])


class StepModel:
    """Orchestrator xin duyệt trước khi giao stock-analyst; phản ứng với quyết định theo feedback."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == ANALYST:
            if c.metrics_results:
                return FinalOutcome(summary="Đã đọc số liệu tổng hợp")
            return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10", dimensions={"kho": ["kho-a"]}))
        if c.phase == "act":
            return StepApprovalOutcome(description="Giao stock-analyst đọc đơn xuất trễ mọi kho",
                                       reason="Phạm vi yêu cầu chưa rõ (tổng hợp)",
                                       action=_delegate("Đọc đơn xuất trễ mọi kho"))
        if c.phase == "step_decided" and "yêu cầu sửa" in (c.feedback or ""):
            return StepApprovalOutcome(description="Giao stock-analyst đọc đơn xuất trễ kho-a",
                                       reason="Đã thu hẹp theo ghi chú", action=_delegate("Đọc đơn xuất trễ kho-a"))
        return FinalOutcome(summary="Kết thúc theo quyết định của người duyệt (tổng hợp)")


@pytest.fixture
def flow(api, engine, database_url, monkeypatch):
    client, headers = api
    seed_sample(engine)
    StepModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", StepModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG)


def _start(client, headers, worker):
    start_chat(client, headers, MANAGER, ORCH, "Rà soát đơn xuất trễ (tổng hợp).")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(MANAGER)).json()
    assert (run["wait_reason"], run["proposal_id"]) == ("approval", f"{processed.run_id}:step:1")
    return processed.run_id, run


def _decide(client, headers, proposal_id, choice, comment=None):
    view = client.get(f"/api/v1/approvals/{proposal_id}", headers=headers(MANAGER)).json()
    body = {"proposal_revision": view["revision"], "expected_version": view["version"], "choice": choice}
    if comment:
        body["comment"] = comment
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=headers(MANAGER), json=body)
    assert decided.status_code == 202, decided.text
    return view


def _assignments(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(assignments).where(assignments.c.parent_run_id == run_id)).all()


def test_agent_step_approval_approve_runs_the_described_action(flow, engine):
    client, headers, worker = flow
    run_id, run = _start(client, headers, worker)
    assert _assignments(engine, run_id) == []  # chưa giao việc trước khi được duyệt

    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
    assert (view["kind"], view["action"], view["recipient_ref"], view["approver_ref"]) == (
        "step", "step.approval", ORCH, MANAGER)
    step = view["step"]
    assert (step["origin"], step["agent_ref"], step["description"]) == (
        "agent_request", ORCH, "Giao stock-analyst đọc đơn xuất trễ mọi kho")
    assert step["action"]["assignments"][0]["target_agent_id"] == ANALYST
    assert view["canonical_payload"]["action"] == step["action"] and len(view["content_digest"]) == 64
    # Người khác không đọc/duyệt được; requester được notification approval.
    assert client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(REVIEWER)).status_code in {403, 404}
    with engine.connect() as conn:
        kinds = conn.execute(select(notifications.c.kind).where(notifications.c.recipient_id == MANAGER,
                                                                notifications.c.target_ref == run["proposal_id"])).scalars().all()
        question = conn.execute(select(messages.c.text).where(messages.c.run_id == run_id)).scalars().all()
    assert kinds == ["approval.requested"]
    assert any("xin duyệt" in text and "Phạm vi yêu cầu chưa rõ" in text for text in question)

    _decide(client, headers, run["proposal_id"], "approve")
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "succeeded"
    (assignment,) = _assignments(engine, run_id)
    assert (assignment.target_agent_id, assignment.objective) == (ANALYST, "Đọc đơn xuất trễ mọi kho")
    # Được duyệt thì chạy đúng hành động: orchestrator không có lượt model nào giữa quyết định và giao việc.
    orchestrator_phases = [c.phase for c in StepModel.contexts if c.agent_id == ORCH]
    assert orchestrator_phases == ["act", "synthesize"]
    with engine.connect() as conn:
        audit = conn.execute(select(audit_events.c.event, audit_events.c.decision).where(
            audit_events.c.resource_id == run["proposal_id"])).all()
    assert ("approval.decided", "approve") in [tuple(row) for row in audit]


def test_agent_step_rejected_is_not_performed(flow, engine):
    client, headers, worker = flow
    run_id, run = _start(client, headers, worker)
    _decide(client, headers, run["proposal_id"], "reject", "Không cần đọc số liệu lúc này")
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "succeeded" and _assignments(engine, run_id) == []
    decided = next(c for c in StepModel.contexts if c.phase == "step_decided")
    assert "từ chối" in decided.feedback and "Không cần đọc số liệu lúc này" in decided.feedback
    assert not any(c.agent_id == ANALYST for c in StepModel.contexts)


def test_agent_step_revise_sends_comment_and_new_revision(flow, engine):
    client, headers, worker = flow
    run_id, run = _start(client, headers, worker)
    _decide(client, headers, run["proposal_id"], "revise", "Chỉ kho-a thôi")
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "waiting_human" and _assignments(engine, run_id) == []
    decided = next(c for c in StepModel.contexts if c.phase == "step_decided")
    assert "Chỉ kho-a thôi" in decided.feedback

    again = client.get(f"/api/v1/runs/{run_id}", headers=headers(MANAGER)).json()
    assert (again["proposal_id"], again["wait_revision"]) == (run["proposal_id"], 2)
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
    assert (view["revision"], view["kind"], view["step"]["description"]) == (
        2, "step", "Giao stock-analyst đọc đơn xuất trễ kho-a")
    with engine.connect() as conn:
        statuses = dict(conn.execute(select(proposals.c.revision, proposals.c.status).where(
            proposals.c.proposal_id == run["proposal_id"])).all())
    assert statuses == {1: "superseded", 2: "pending"}
    _decide(client, headers, run["proposal_id"], "approve")
    assert worker.resume_decided_runs()[0].status == "succeeded"
    (assignment,) = _assignments(engine, run_id)
    assert assignment.objective == "Đọc đơn xuất trễ kho-a"


def test_step_approval_text_follows_the_requesters_account_language(flow, engine, request):
    """Spec 140 §8e (E2): requester chọn tiếng Anh thì tiêu đề phiếu và câu xin duyệt trong hội thoại là tiếng Anh, cả ở
    lượt đầu (`poll_once`) lẫn lượt resume (`resume_decided_runs`); feedback cho model giữ tiếng Việt."""
    from sqlalchemy import update

    from persistence.schema import user_preferences
    from persistence.user_preferences import load_preferences, save_preferences

    client, headers, worker = flow
    with engine.begin() as conn:
        save_preferences(conn, ORG, MANAGER, current=load_preferences(conn, ORG, MANAGER), locale="en")

    def reset():
        with engine.begin() as conn:
            conn.execute(update(user_preferences).where(user_preferences.c.org_id == ORG,
                                                        user_preferences.c.principal_id == MANAGER).values(locale=None))
    request.addfinalizer(reset)

    run_id, run = _start(client, headers, worker)
    view = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(MANAGER)).json()
    assert view["canonical_payload"]["title"] == f"Approve a step by {ORCH}"
    _decide(client, headers, run["proposal_id"], "revise", "Chỉ kho-a thôi")
    assert worker.resume_decided_runs()[0].status == "waiting_human"
    decided = next(c for c in StepModel.contexts if c.phase == "step_decided")
    assert "yêu cầu sửa" in decided.feedback
    with engine.connect() as conn:
        texts = conn.execute(select(messages.c.text).where(messages.c.run_id == run_id)
                             .order_by(messages.c.sequence)).scalars().all()
    questions = [text for text in texts if "asks for approval before this step" in text]
    assert len(questions) == 2 and "Reason: Đã thu hẹp theo ghi chú" in questions[1]
    assert not any("xin duyệt trước khi làm bước" in text for text in texts)
