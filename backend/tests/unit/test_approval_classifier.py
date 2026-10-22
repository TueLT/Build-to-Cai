"""Bộ duyệt tự động (Spec 054 §7, ADR 014): phần thuần + hook trong orchestrator, với port/model giả.

Mọi dữ liệu là FIXTURE tổng hợp; model scripted không chứng minh chất lượng phán đoán của bộ duyệt thật.
"""

import json
from types import SimpleNamespace

import pytest

import test_harness_topology as topo
from harness.coordination.approval_classifier import (
    MAX_CONSECUTIVE_BLOCKS, MAX_TOTAL_BLOCKS, AutoReview, ClassifierInput, OpenAIApprovalClassifier, action_label,
    classifier_input, effect_card, input_document, is_effect_proposal, limit_reason, review_route,
)
from template.model import Effect

EFFECT = {"proposal_id": "run_1:proposal", "revision": 1, "action": "assign_task"}
PAYLOAD = {
    "title": "FIXTURE giao rà soát",
    "summary": "FIXTURE cần rà soát cổng 04. Chi tiết số liệu bên dưới.",
    "fields": {"due_date": "2000-01-02"},
    "requested_followup": "FIXTURE rà soát trong ca",
    "observations": [{"statement": "FIXTURE_OBSERVATION_FROM_TOOL", "source_refs": ["FIXTURE_SRC_1"]}],
    "hypotheses": [{"statement": "FIXTURE_HYPOTHESIS_FROM_DOC", "basis": "FIXTURE_DOC_BASIS"}],
    "limitations": ["FIXTURE_LIMITATION"],
    "source_refs": ["FIXTURE_SRC_1"],
}


# --- Đường xét và ngưỡng ---


@pytest.mark.parametrize("action", ["step.approval", "plan.approval", "assignment.human_task"])
def test_platform_approvals_never_reach_classifier(action):
    proposal = {**EFFECT, "action": action}
    assert not is_effect_proposal(proposal)
    assert review_route(proposal, mode="auto", approval="auto") == "human"


def test_plan_first_never_calls_classifier():
    assert review_route(EFFECT, mode="plan_first", approval="auto") == "human"
    assert review_route(EFFECT, mode=None, approval="auto") == "human"  # không biết chế độ: người duyệt


def test_human_route_and_unknown_effect_bypass_classifier():
    assert review_route(EFFECT, mode="auto", approval="human") == "human"
    assert review_route(EFFECT, mode="auto", approval=None) == "human"
    assert review_route(EFFECT, mode="auto", approval="auto") == "classify"


def test_three_consecutive_or_twenty_total_blocks_send_rest_to_human():
    assert (MAX_CONSECUTIVE_BLOCKS, MAX_TOTAL_BLOCKS) == (3, 20)
    assert limit_reason(2, 19) is None
    assert "3 lần liên tiếp" in limit_reason(3, 3)
    assert "20 lần" in limit_reason(0, 20)
    assert review_route(EFFECT, mode="auto", approval="auto", consecutive_blocks=3, total_blocks=3) == "limit"
    assert review_route(EFFECT, mode="auto", approval="auto", consecutive_blocks=0, total_blocks=20) == "limit"
    assert review_route(EFFECT, mode="auto", approval="auto", consecutive_blocks=2, total_blocks=19) == "classify"
    # Đường `human` thắng ngưỡng: vẫn là người duyệt, không ghi "limit".
    assert review_route(EFFECT, mode="auto", approval="human", consecutive_blocks=3) == "human"


# --- Đầu vào: không có kết quả tool / tài liệu ---


def test_classifier_input_excludes_tool_results_and_documents():
    preview = {"status": "ok", "name": "FIXTURE sheet", "warnings": ["FIXTURE_WARNING_FROM_SERVER"],
               "blocked": None, "changes": [{"cell": "A1", "before": "1", "after": "2", "kind": "FIXTURE_KIND"}],
               "changes_total": 1}
    card = effect_card(action="ghi_sheet", kind="tool", description="FIXTURE ghi kế hoạch", recipient_ref="tool:t",
                       recipient_label="tool t", payload=PAYLOAD, preview=preview)
    document = input_document(classifier_input(["FIXTURE tìm nguyên nhân", "FIXTURE đừng giao việc cho ai"], card))
    raw = json.dumps(document, ensure_ascii=False)
    for leaked in ("FIXTURE_OBSERVATION_FROM_TOOL", "FIXTURE_HYPOTHESIS_FROM_DOC", "FIXTURE_DOC_BASIS",
                   "FIXTURE_SRC_1", "FIXTURE_LIMITATION", "FIXTURE_WARNING_FROM_SERVER", "FIXTURE_KIND"):
        assert leaked not in raw
    assert set(document) == {"requester_messages", "effect", "agent_justification"}
    assert document["requester_messages"] == ["FIXTURE tìm nguyên nhân", "FIXTURE đừng giao việc cho ai"]
    effect = document["effect"]
    assert (effect["title"], effect["fields"], effect["requested_followup"]) == (
        "FIXTURE giao rà soát", {"due_date": "2000-01-02"}, "FIXTURE rà soát trong ca")
    assert effect["recipient"] == {"ref": "tool:t", "display_name": "tool t"}
    assert effect["preview"]["changes"] == [{"cell": "A1", "before": "1", "after": "2"}]
    assert document["agent_justification"] == "FIXTURE cần rà soát cổng 04."
    assert action_label(card) == "FIXTURE giao rà soát (FIXTURE ghi kế hoạch → tool t)"


def test_classifier_input_keeps_recent_requester_messages_only():
    card = effect_card(action="a", kind="task", description="", recipient_ref="u", recipient_label="U", payload=PAYLOAD)
    request = classifier_input([f"tin {i}" for i in range(30)] + ["   "], card)
    assert request.requester_messages[0] == "tin 10" and len(request.requester_messages) == 20


# --- Lời gọi model (client giả, không gọi OpenAI) ---


class FakeResponses:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def parse(self, **request):
        self.calls.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _client(*outcomes):
    return SimpleNamespace(responses=FakeResponses(outcomes))


def _response(decision: str | None, reason: str = "FIXTURE lý do"):
    from harness.coordination.approval_classifier import _VerdictOutput

    parsed = _VerdictOutput(decision=decision, reason=reason) if decision else None
    usage = SimpleNamespace(input_tokens=120, output_tokens=30, input_tokens_details=SimpleNamespace(cached_tokens=20))
    return SimpleNamespace(output_parsed=parsed, usage=usage)


BINDING = SimpleNamespace(model="FIXTURE-model", reasoning_effort="high")


def _request() -> ClassifierInput:
    card = effect_card(action="a", kind="task", description="", recipient_ref="u", recipient_label="U", payload=PAYLOAD)
    return classifier_input(["FIXTURE yêu cầu"], card)


def test_openai_classifier_returns_structured_verdict_and_usage():
    client = _client(_response("approve", "FIXTURE đúng yêu cầu"))
    result = OpenAIApprovalClassifier(client, BINDING, max_output_tokens=500, request_timeout_seconds=5).classify(
        _request())
    assert (result.verdict, result.reason, result.model) == ("approve", "FIXTURE đúng yêu cầu", "FIXTURE-model")
    assert (result.input_tokens, result.output_tokens, result.cached_input_tokens) == (120, 30, 20)
    call = client.responses.calls[0]
    assert call["model"] == "FIXTURE-model" and call["reasoning"] == {"effort": "high"}
    sent = json.loads(call["input"][0]["content"])
    assert sent["requester_messages"] == ["FIXTURE yêu cầu"]
    assert "FIXTURE_OBSERVATION_FROM_TOOL" not in call["input"][0]["content"]


def test_openai_classifier_without_verdict_or_on_error_is_no_verdict():
    classifier = OpenAIApprovalClassifier(_client(RuntimeError("FIXTURE provider down"), _response(None)), BINDING,
                                          max_output_tokens=500, request_timeout_seconds=5)
    assert classifier.classify(_request()).verdict == "none"
    assert classifier.classify(_request()).verdict == "none"


def test_openai_classifier_drops_rejected_reasoning_effort():
    client = _client(RuntimeError("Unsupported parameter: reasoning.effort"), _response("block"))
    result = OpenAIApprovalClassifier(client, BINDING, max_output_tokens=500, request_timeout_seconds=5).classify(
        _request())
    assert result.verdict == "block"
    assert "reasoning" in client.responses.calls[0] and "reasoning" not in client.responses.calls[1]


# --- Template: always_ask_human ---


def _effect(**extra):
    return Effect.model_validate({"effect_type": "giao_viec", "recipient_role": "r", "requires_approval": True,
                                  "payload_schema": {"type": "object", "required": ["title", "summary"], "properties": {
                                      "title": {"type": "string"}, "summary": {"type": "string"}}}, **extra})


def test_always_ask_human_defaults_false_and_is_not_serialized():
    assert _effect().always_ask_human is False
    assert "always_ask_human" not in _effect().model_dump(mode="json")
    assert _effect(always_ask_human=True).model_dump(mode="json")["always_ask_human"] is True
    with pytest.raises(ValueError):
        _effect(always_ask_human="có lẽ")


def test_approval_override_is_optional_and_not_serialized_when_absent():
    """Spec 091 §3: `approval` (human | auto) không khai thì không ghi (digest Template cũ không đổi)."""
    assert _effect().approval is None and "approval" not in _effect().model_dump(mode="json")
    assert _effect(approval="auto").model_dump(mode="json")["approval"] == "auto"
    with pytest.raises(ValueError):
        _effect(approval="never")
    # `requires_approval` tùy chọn, mặc định true (vẫn ghi để nội dung Template cũ không đổi).
    plain = Effect.model_validate({"effect_type": "x", "recipient_role": "r", "payload_schema": {
        "type": "object", "required": ["title", "summary"], "properties": {
            "title": {"type": "string"}, "summary": {"type": "string"}}}})
    assert plain.requires_approval is True and plain.model_dump(mode="json")["requires_approval"] is True


# --- Hook trong orchestrator ---


class FakeAutoApprover:
    def __init__(self, verdict: str):
        self.verdict = verdict
        self.reviewed: list[dict] = []

    def review(self, run, proposal):
        self.reviewed.append(proposal)
        if not is_effect_proposal(proposal):
            return None
        return AutoReview(approved=self.verdict == "approve", verdict=self.verdict, reason=f"FIXTURE {self.verdict}")


class Proposals:
    def __init__(self):
        self.recorded: list[dict] = []

    def record_proposal(self, run, proposal):
        self.recorded.append(proposal)


def _harness(approver):
    h = topo.make_harness(proposals=Proposals())
    h.coordinator._auto_approver = approver
    return h


def test_classifier_approve_applies_effect_without_waiting_for_human():
    approver = FakeAutoApprover("approve")
    h = _harness(approver)
    parent = topo.run_to_approval(h)
    assert parent.status == "succeeded", parent
    assert parent.output["effect"] == "applied"
    assert len(h.effect.calls) == 1 and h.effect.calls[0].effect_type == topo.FIXTURE_EFFECT
    assert parent.last_decision == {"choice": "approve", "proposal_revision": 1, "comment": "FIXTURE approve",
                                    "plan": None, "effect_payload": None}
    assert parent.proposal["proposal_id"] == f"{parent.run_id}:proposal"
    assert [p["action"] for p in approver.reviewed] == [topo.FIXTURE_EFFECT]


@pytest.mark.parametrize("verdict", ["block", "none", "limit"])
def test_classifier_block_or_no_verdict_waits_for_requester(verdict):
    h = _harness(FakeAutoApprover(verdict))
    parent = topo.run_to_approval(h)
    assert (parent.status, parent.wait_reason) == ("waiting_human", "approval")
    assert h.effect.calls == []
    assert h.coordinator._proposals.recorded[0]["proposal_id"] == parent.proposal["proposal_id"]
