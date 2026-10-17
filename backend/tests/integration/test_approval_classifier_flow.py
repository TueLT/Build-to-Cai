"""Bộ duyệt tự động trên PostgreSQL (Spec 054 §7, ADR 014; acceptance 3, 15).

Luồng `_sample`: orchestrator giao 2 agent → đề xuất effect `assign_task` (model scripted `TemplateFlowModel`), bộ duyệt
tự động là bản giả trả kết luận theo kịch bản và ghi lại đầu vào. Không gọi OpenAI/network thật; dữ liệu tổng hợp. Model
scripted không chứng minh chất lượng phán đoán của bộ duyệt thật.
"""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from harness.coordination import runner
from harness.coordination.approval_classifier import CLASSIFIER_ACTOR, ClassifierResult, input_document
from persistence import auto_approvals
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, decisions, notifications, proposals, run_usage, turn_requests
from test_template_platform import CONFIG, MANAGER, ORCH, ORG, TemplateFlowModel, sample  # noqa: F401 — fixture

TOOL_OR_DOC_TEXT = "Đơn xuất trễ ở kho-a tăng trong dữ liệu tổng hợp."  # observation dẫn từ kết quả tool của run


class FakeClassifier:
    """Bộ duyệt giả: trả lần lượt các kết luận đã cho, ghi lại đầu vào (không gọi model)."""

    def __init__(self, *verdicts: str):
        self.verdicts = list(verdicts)
        self.inputs = []

    def classify(self, request):
        self.inputs.append(request)
        verdict = self.verdicts.pop(0)
        return ClassifierResult(verdict=verdict, reason=f"FIXTURE lý do {verdict}", model="FIXTURE-classifier",
                                input_tokens=100, output_tokens=20)


@pytest.fixture
def flow(sample, engine, database_url, monkeypatch):  # noqa: F811 — fixture của test_template_platform
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)

    def start(text: str, classifier: FakeClassifier, *, request_update: dict | None = None):
        monkeypatch.setattr(runner, "approval_classifier", lambda *args, **kwargs: classifier)
        conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
        assert conversation.status_code == 201, conversation.text
        conversation_id = conversation.json()["conversation_id"]
        posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(),
                             json={"target_agent_id": ORCH, "text": text})
        assert posted.status_code == 202, posted.text
        request_id = posted.json()["request_id"]
        if request_update:
            with engine.begin() as conn:
                conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                             .values(**request_update))
        settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100)
        worker = runner.build_worker(engine, cp, settings)
        return worker.poll_once(), conversation_id, request_id, worker

    with postgres_checkpointer(database_url) as cp:
        yield client, headers, start


def _proposal(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(proposals).where(proposals.c.run_id == run_id)).one()


def _counters(engine, request_id):
    with engine.connect() as conn:
        return tuple(conn.execute(select(turn_requests.c.auto_review_blocks,
                                         turn_requests.c.auto_review_consecutive_blocks)
                                  .where(turn_requests.c.request_id == request_id)).one())


def test_auto_mode_classifier_approves_effect_like_requester(flow, engine):
    client, headers, start = flow
    classifier = FakeClassifier("approve")
    processed, conversation_id, request_id, _ = start("Phân tích đơn xuất trễ ở kho-a và giao người rà soát.",
                                                      classifier)
    # Effect chạy như requester duyệt: không có phiếu chờ, run kết thúc với effect applied.
    assert processed.status == "succeeded", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
    assert run["status"] == "succeeded"
    proposal = _proposal(engine, processed.run_id)
    assert proposal.status == "approved"
    assert proposal.auto_review["verdict"] == "approve" and proposal.auto_review["reason"] == "FIXTURE lý do approve"
    with engine.connect() as conn:
        decision = conn.execute(select(decisions).where(decisions.c.proposal_id == proposal.proposal_id)).one()
        audit = conn.execute(select(audit_events).where(
            audit_events.c.resource_id == proposal.proposal_id, audit_events.c.event == "approval.decided")).one()
        asked = conn.execute(select(notifications).where(
            notifications.c.target_ref == proposal.proposal_id, notifications.c.kind == "approval.requested")).all()
        usage = conn.execute(select(run_usage.c.input_tokens).where(run_usage.c.run_id == processed.run_id)).scalar()
    assert (decision.actor_id, decision.on_behalf_of, decision.choice) == (CLASSIFIER_ACTOR, MANAGER, "approve")
    assert (audit.actor_id, audit.subject_id, audit.reason_code) == (CLASSIFIER_ACTOR, MANAGER, "approved_by_classifier")
    assert asked == []  # bộ duyệt đã duyệt: requester không nhận thông báo "cần duyệt"
    assert usage >= 100  # token của bộ duyệt tính vào run (cây run của request)
    effect = client.get(f"/api/v1/approvals/{proposal.proposal_id}/effect", params={"revision": 1},
                        headers=headers()).json()
    assert effect["status"] == "succeeded" and effect["task_ref"]
    approval = client.get(f"/api/v1/approvals/{proposal.proposal_id}", headers=headers()).json()
    assert approval["auto_review"] == {"verdict": "approve", "reason": "FIXTURE lý do approve"}

    # Mục "Đã tự duyệt" trong dòng thời gian, có cấu trúc; không vào history của model.
    items = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers()).json()["items"]
    note = next(item for item in items if item["kind"] == "auto_approval")
    assert note["message_id"] == auto_approvals.auto_approval_message_id(processed.run_id, proposal.proposal_id, 1)
    assert note["text"].startswith("Đã tự duyệt: Rà soát kho-a") and "lý do: FIXTURE lý do approve" in note["text"]
    assert note["auto_approval"]["proposal_id"] == proposal.proposal_id
    assert note["auto_approval"]["reason"] == "FIXTURE lý do approve"
    assert note["auto_approval"]["effect_status"] == "succeeded"  # Spec 081: dòng kết quả theo effect
    assert [item["sequence"] for item in items] == sorted(item["sequence"] for item in items)
    # Review UX 04/10 (#12): mục "Đã tự duyệt" là thẻ của effect → không thêm câu "Đã chuyển việc…" lặp lại.
    assert not any(item["kind"] == "result" and "Đã chuyển việc" in (item["text"] or "") for item in items)

    # Đầu vào bộ duyệt: tin requester + thẻ effect; không có kết quả tool/observation/nguồn.
    (request,) = classifier.inputs
    assert request.requester_messages == ("Phân tích đơn xuất trễ ở kho-a và giao người rà soát.",)
    raw = json.dumps(input_document(request), ensure_ascii=False)
    assert TOOL_OR_DOC_TEXT not in raw and "source_refs" not in raw and "metrics" not in raw
    assert request.card.title == "Rà soát kho-a" and request.card.recipient_label != request.card.recipient_ref


def test_auto_mode_block_goes_to_requester_with_reason_and_counts(flow, engine):
    client, headers, start = flow
    processed, _, request_id, worker = start("Chỉ tìm nguyên nhân đơn xuất trễ, đừng giao việc cho ai.",
                                             FakeClassifier("block"))
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
    assert run["wait_reason"] == "approval"
    approval = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers()).json()
    assert approval["status"] == "pending"
    assert approval["auto_review"] == {"verdict": "block", "reason": "FIXTURE lý do block"}
    assert _counters(engine, request_id) == (1, 1)
    with engine.connect() as conn:
        asked = conn.execute(select(notifications).where(
            notifications.c.target_ref == run["proposal_id"], notifications.c.kind == "approval.requested")).all()
        blocked = conn.execute(select(audit_events.c.actor_id, audit_events.c.subject_id).where(
            audit_events.c.resource_id == run["proposal_id"],
            audit_events.c.event == "approval.classifier_blocked")).all()
    assert len(asked) == 1  # phiếu người duyệt: đúng một thông báo
    assert blocked == [(CLASSIFIER_ACTOR, MANAGER)]

    # Requester vẫn tự duyệt được như `plan_first`.
    decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(), json={
        "proposal_revision": approval["revision"], "expected_version": approval["version"], "choice": "approve"})
    assert decided.status_code == 202, decided.text
    assert worker.resume_decided_runs()[0].status == "succeeded"
    with engine.connect() as conn:
        decision = conn.execute(select(decisions).where(decisions.c.proposal_id == run["proposal_id"])).one()
    assert (decision.actor_id, decision.on_behalf_of) == (MANAGER, None)


def test_no_verdict_goes_to_requester_without_counting_a_block(flow, engine):
    _, _, start = flow
    processed, _, request_id, _ = start("Phân tích đơn xuất trễ ở kho-a.", FakeClassifier("none"))
    assert processed.status == "waiting_human"
    assert _proposal(engine, processed.run_id).auto_review["verdict"] == "none"
    assert _counters(engine, request_id) == (0, 0)


def test_plan_first_never_calls_classifier(flow, engine):
    _, _, start = flow
    classifier = FakeClassifier()
    processed, *_ = start("Phân tích đơn xuất trễ ở kho-a.", classifier, request_update={"approval_mode": "plan_first"})
    assert processed.status == "waiting_human"
    assert classifier.inputs == []
    assert _proposal(engine, processed.run_id).auto_review is None


def test_block_limit_sends_remaining_effects_to_requester(flow, engine):
    _, _, start = flow
    classifier = FakeClassifier()
    processed, _, request_id, _ = start("Phân tích đơn xuất trễ ở kho-a.", classifier,
                                        request_update={"auto_review_consecutive_blocks": 3, "auto_review_blocks": 3})
    assert processed.status == "waiting_human"
    assert classifier.inputs == []
    review = _proposal(engine, processed.run_id).auto_review
    assert review["verdict"] == "limit" and "3 lần liên tiếp" in review["reason"]
    processed, *_ = start("Phân tích đơn xuất trễ ở kho-a.", classifier, request_update={"auto_review_blocks": 20})
    assert classifier.inputs == [] and _proposal(engine, processed.run_id).auto_review["verdict"] == "limit"


def test_always_ask_human_effect_bypasses_classifier(flow, engine, monkeypatch):
    _, _, start = flow
    original = auto_approvals.pinned_effect

    def always_human(conn, run_id, effect_type):
        pinned = original(conn, run_id, effect_type)
        return None if pinned is None else (pinned[0], pinned[1].model_copy(update={"always_ask_human": True}))

    monkeypatch.setattr(auto_approvals, "pinned_effect", always_human)
    classifier = FakeClassifier()
    processed, *_ = start("Phân tích đơn xuất trễ ở kho-a và giao người rà soát.", classifier)
    assert processed.status == "waiting_human"
    assert classifier.inputs == []
    assert _proposal(engine, processed.run_id).auto_review is None
