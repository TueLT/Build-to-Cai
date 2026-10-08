"""Catalog effect, payload_schema và routing theo role (Spec 009 §4, §5; ADR 009 §3).

Phần thuần: kiểm proposal theo catalog; phần graph: coordinator hỏi requester thay vì đoán
người nhận, ghi ứng viên vào proposal và từ chối proposal sai catalog.
"""

import pytest

import test_harness_topology as topo
from domain.payload_schema import schema_issues, validate_instance
from harness.runtime.effects import Candidate, EffectCatalogView, EffectSpec, check_effect_proposal
from harness.runtime.types import DecisionInput, EffectPayload, HumanRequestOutcome, ProposalDraft

SCHEMA = {
    "type": "object",
    "required": ["title", "summary", "priority"],
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string", "minLength": 1},
        "summary": {"type": "string", "minLength": 1},
        "priority": {"type": "string", "enum": ["thap", "cao"]},
        "due_date": {"type": "string", "format": "date"},
        "count": {"type": "integer", "minimum": 1},
    },
}
REQUESTER = "FIXTURE_initiator"
A = Candidate("user-a", "Người A")
B = Candidate("user-b", "Người B")


def view(candidates=(A,), *, bound=True, requester=REQUESTER):
    spec = EffectSpec("assign_task", "reviewer", SCHEMA, "Giao việc rà soát")
    return EffectCatalogView(
        requester_id=requester,
        known_effect_types=frozenset({"assign_task", "other_effect"}),
        effects={"assign_task": spec} if bound else {},
        candidates={"assign_task": tuple(candidates)} if bound else {},
    )


def draft(*, action="assign_task", recipient="user-a", **fields):
    return ProposalDraft(action=action, recipient_ref=recipient, payload=EffectPayload(
        title="Rà soát", summary="Kiểm tra", fields={"priority": "cao"} | fields))


# --- payload_schema (tập con JSON Schema) ---


def test_schema_subset_rejects_unsupported_keywords_and_shapes():
    assert schema_issues(SCHEMA) == []
    issues = schema_issues({"type": "object", "oneOf": [], "properties": {
        "a": {"type": "array"}, "b": {"type": "string", "pattern": "x"}, "c": {"type": "integer", "minLength": 1}},
        "required": ["missing"], "additionalProperties": {"type": "string"}})
    assert "keyword 'oneOf' không được hỗ trợ" in issues
    assert any("properties.a.type" in item for item in issues)
    assert "properties.b: keyword 'pattern' không được hỗ trợ" in issues
    assert any("properties.c.minLength" in item for item in issues)
    assert "required 'missing' không có trong properties" in issues
    assert "additionalProperties chỉ nhận true/false" in issues


@pytest.mark.parametrize(("instance", "expected"), [
    ({"title": "t", "summary": "s", "priority": "cao"}, []),
    ({"title": "t", "summary": "s"}, ["thiếu field bắt buộc 'priority'"]),
    ({"title": "t", "summary": "s", "priority": "gap"}, ["field 'priority' phải thuộc ['thap', 'cao']"]),
    ({"title": "", "summary": "s", "priority": "cao"}, ["field 'title' ngắn hơn 1 ký tự"]),
    ({"title": "t", "summary": "s", "priority": "cao", "extra": "x"}, ["field 'extra' không có trong payload_schema"]),
    ({"title": "t", "summary": "s", "priority": "cao", "due_date": "30/09/2026"}, ["field 'due_date' phải là ngày dạng YYYY-MM-DD"]),
    ({"title": "t", "summary": "s", "priority": "cao", "count": 0}, ["field 'count' nhỏ hơn 1"]),
    ({"title": "t", "summary": "s", "priority": "cao", "count": True}, ["field 'count' phải có kiểu integer"]),
])
def test_validate_instance(instance, expected):
    assert validate_instance(SCHEMA, instance) == expected


# --- check_effect_proposal ---


def test_without_catalog_every_proposal_is_refused():
    # Run không pin Template: không có catalog, không effect nào hợp lệ (fail closed).
    assert check_effect_proposal(draft(), None).kind == "repair"
    assert check_effect_proposal(draft(action="create_task"), None).kind == "repair"


@pytest.mark.parametrize(("proposal", "catalog", "message"), [
    (draft(action="ghost_effect"), view(), "không có trong catalog effect"),
    (draft(action="create_task"), view(), "không có trong catalog effect"),
    (draft(action="other_effect"), view(), "agent không được bind effect 'other_effect'"),
    (draft(), view(bound=False), "agent không được bind effect 'assign_task'"),
    (draft(priority="gap"), view(), "payload không hợp lệ theo payload_schema: field 'priority'"),
    (draft(recipient="user-x"), view(), "recipient_ref phải là ứng viên duy nhất user-a"),
])
def test_invalid_proposal_goes_back_to_model(proposal, catalog, message):
    check = check_effect_proposal(proposal, catalog)
    assert check.kind == "repair" and message in check.message


def test_single_candidate_is_recorded():
    check = check_effect_proposal(draft(), view())
    assert (check.kind, check.candidates) == ("ok", ("user-a",))


def test_no_candidate_asks_requester():
    check = check_effect_proposal(draft(), view(()))
    assert check.kind == "ask" and "role reviewer" in check.message


def test_multiple_candidates_require_requester_choice():
    catalog = view((A, B))
    asked = check_effect_proposal(draft(recipient="user-b"), catalog)
    assert asked.kind == "ask" and "Người A (user-a)" in asked.message and "Người B (user-b)" in asked.message
    # Người ngoài danh sách khi có nhiều ứng viên: vẫn hỏi, không đoán.
    assert check_effect_proposal(draft(recipient="user-x"), catalog).kind == "ask"
    # Câu trả lời của người khác không phải lựa chọn của requester.
    other = [{"author_ref": "someone-else", "text": "Giao cho Người B"}]
    assert check_effect_proposal(draft(recipient="user-b"), catalog, other).kind == "ask"
    chosen = [{"author_ref": REQUESTER, "text": "Giao cho người b nhé"}]
    ok = check_effect_proposal(draft(recipient="user-b"), catalog, chosen)
    assert (ok.kind, ok.candidates) == ("ok", ("user-a", "user-b"))
    # Requester chọn B mà model điền A: harness đặt lại recipient_ref theo lựa chọn của requester.
    fixed = check_effect_proposal(draft(recipient="user-a"), catalog, chosen)
    assert (fixed.kind, fixed.recipient_ref) == ("ok", "user-b")


def test_named_candidate_is_resolved_even_when_model_omits_recipient():
    catalog = view((A, B))
    named = [{"author_ref": REQUESTER, "text": "Giao cho user-b kiểm tra giúp"}]
    for recipient in ("user-b", "user-a", "user-x", ""):
        check = check_effect_proposal(draft(recipient=recipient), catalog, named)
        assert (check.kind, check.recipient_ref) == ("ok", "user-b")


def test_candidate_can_be_named_by_position():
    boss = Candidate("user-c", "Anh C", "Trưởng xưởng kỹ thuật")
    catalog = view((A, boss))
    history = [{"author_ref": REQUESTER, "text": "Giao cho trưởng xưởng kỹ thuật nhé"}]
    check = check_effect_proposal(draft(recipient="user-c"), catalog, history)
    assert (check.kind, check.recipient_ref) == ("ok", "user-c")
    # "xưởng" một mình không khớp chức danh đầy đủ: không đoán, hỏi lại.
    vague = [{"author_ref": REQUESTER, "text": "Giao cho xưởng"}]
    assert check_effect_proposal(draft(recipient="user-c"), catalog, vague).kind == "ask"


def test_only_latest_requester_turn_counts_and_ambiguity_still_asks():
    catalog = view((A, B))
    both = [{"author_ref": REQUESTER, "text": "Người A hay Người B đều được"}]
    assert check_effect_proposal(draft(recipient="user-a"), catalog, both).kind == "ask"
    # Lượt cũ nêu B nhưng lượt mới nhất không nêu ai và model điền A: lượt cũ không chọn thay cho yêu cầu hiện tại.
    stale = [{"author_ref": REQUESTER, "text": "Lần trước giao Người B"},
             {"author_ref": REQUESTER, "text": "Giao việc mới cho xưởng"}]
    assert check_effect_proposal(draft(recipient="user-a"), catalog, stale).kind == "ask"


# --- Graph coordinator ---


class Catalog:
    def __init__(self, catalog):
        self.catalog = catalog
        self.calls = []

    def view(self, run_id, agent_id):
        self.calls.append((run_id, agent_id))
        return self.catalog


def propose(recipient="user-b", action="assign_task", **fields):
    return lambda _ctx: HumanRequestOutcome(wait_reason="approval", report=topo.fixture_report(), proposal=draft(
        action=action, recipient=recipient, **fields).model_copy(update={"payload": draft(**fields).payload.model_copy(
            update={"observations": [topo.FIXTURE_OBSERVATION], "source_refs": [topo.FIXTURE_METRIC_SOURCE.source_id]})}))


def test_graph_asks_requester_then_records_candidates_on_proposal():
    catalog = Catalog(view((A, B), requester=topo.FIXTURE_INITIATOR))
    h = topo.make_harness({(topo.COORDINATOR, "synthesize"): propose(), (topo.COORDINATOR, "act"): lambda ctx: (
        propose()(ctx) if ctx.history else topo.plan_delegate(ctx))}, effect_catalog=catalog)
    waiting = topo.run_to_approval(h)
    assert waiting.status == "waiting_human" and waiting.wait_reason == "input"
    assert "Bạn muốn giao việc cho ai" in waiting.output["question"] and waiting.proposal is None
    assert catalog.calls and catalog.calls[0][1] == topo.COORDINATOR

    replied = h.coordinator.reply(waiting.run_id, wait_id=waiting.wait_id, wait_revision=waiting.wait_revision,
                                  actor_id=topo.FIXTURE_INITIATOR, text="Giao cho user-b")
    assert replied.status == "waiting_human" and replied.wait_reason == "approval"
    assert replied.proposal["recipient_ref"] == "user-b" and replied.proposal["candidates"] == ["user-a", "user-b"]
    done = h.coordinator.decide(replied.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert done.output["effect"] == "applied"
    (request,) = h.effect.calls
    assert (request.effect_type, request.recipient_ref) == ("assign_task", "user-b")
    assert request.effect_key.endswith(":assign_task")


def test_graph_rejects_proposal_outside_catalog_after_one_repair():
    catalog = Catalog(view(requester=topo.FIXTURE_INITIATOR))
    bad = propose(action="create_task", recipient="user-a")
    h = topo.make_harness({(topo.COORDINATOR, "synthesize"): bad, (topo.COORDINATOR, "repair"): bad},
                          effect_catalog=catalog)
    done = topo.run_to_approval(h)
    # AB-14: hết lượt sửa → lượt cuối không tool, run succeeded với kết quả một phần (không đề xuất, không effect).
    assert done.status == "succeeded" and done.output["partial"]["reason"] == "model_output_invalid"
    assert h.model.phases(topo.COORDINATOR) == ["act", "synthesize", "repair", "finalize"]
    final = h.model.calls[-1]
    assert "vẫn vi phạm" in final.feedback and "create_task" in final.feedback
    assert done.proposal is None and not h.effect.calls


def test_graph_repair_can_fix_schema_violation():
    catalog = Catalog(view(requester=topo.FIXTURE_INITIATOR))
    h = topo.make_harness({(topo.COORDINATOR, "synthesize"): propose(recipient="user-a", priority="gap"),
                           (topo.COORDINATOR, "repair"): propose(recipient="user-a")}, effect_catalog=catalog)
    waiting = topo.run_to_approval(h)
    repair = next(c for c in h.model.calls if c.phase == "repair")
    assert "payload_schema" in repair.feedback
    assert waiting.wait_reason == "approval" and waiting.proposal["candidates"] == ["user-a"]
