"""Quy tắc duyệt và sửa bản nháp (Spec 167): phần thuần, không DB.

- `rule_route` (§2): Hỏi trước có phạm vi thắng; Tự cho phép chỉ hạ đường `human` khi effect không bị chặn hạ.
- `rule_limit` (§2, ranh giới cứng): mã `rule_block` của bước 3 hoặc Template khai `approval: human`.
- Bộ duyệt giả `RuleOnlyApprovalClassifier` (§4) và biến bật nó chỉ ở local/test.
- `editable_fields` / `apply_edits` (§6): chỉ trường chữ, giữ kiểu, kiểm lại theo `payload_schema`.
"""

import json
from types import SimpleNamespace

import pytest

from domain.canonical import proposal_content_digest
from harness.coordination.approval_classifier import (
    ClassifierResult, EffectCard, RuleInput, RuleOnlyApprovalClassifier, classifier_input, input_document,
)
from runtime_config import ConfigurationError, scripted_approval_reviewer
from template import approval_edits
from template.approval_edits import EditRejected, apply_edits, editable_fields
from template.approval_rules import EffectKey, Rule, rule_limit, rule_route
from template.model import Effect
from tests.template_fixtures import load_template_dir
from tests.unit.test_template_loader import TEMPLATES

KEY = EffectKey(agent_id="writer", action="send_email", connector_id="gmail")


@pytest.fixture(scope="module")
def sample():
    template = load_template_dir(TEMPLATES / "_sample")
    effect = next(item for item in template.effects if item.effect_type == "assign_task")
    return template, effect


def rule(behavior: str, *, rule_id: str = "r", owner: str = "requester", **scope) -> Rule:
    return Rule(rule_id=rule_id, behavior=behavior, text=f"{behavior} {scope}", owner=owner, **scope)


# --- §2 khớp phạm vi và đường duyệt ---


def test_scoped_rule_matches_only_when_every_declared_field_equals():
    assert rule("allow_auto", agent_id="writer").matches(KEY)
    assert rule("allow_auto", agent_id="writer", action="send_email", connector_id="gmail").matches(KEY)
    assert not rule("allow_auto", agent_id="writer", action="post").matches(KEY)
    assert not rule("allow_auto", connector_id="drive").matches(KEY)
    # Không phạm vi: chỉ là câu chữ cho bộ duyệt tự động, không "khớp".
    assert not rule("allow_auto").matches(KEY)


def test_ask_first_with_matching_scope_sends_to_human_even_on_auto_base():
    ask = rule("ask_first", rule_id="ask", action="send_email")
    decision = rule_route("auto", limited=False, rules=[rule("allow_auto", agent_id="writer"), ask], key=KEY)
    assert decision.route == "human" and decision.ask_rule == ask
    # Hỏi trước thắng cả khi effect bị chặn hạ.
    assert rule_route("human", limited=True, rules=[ask], key=KEY).ask_rule == ask


def test_auto_base_keeps_classifier_with_relevant_rules_only():
    unscoped = rule("ask_first", rule_id="text")
    matching = rule("allow_auto", rule_id="match", connector_id="gmail")
    other = rule("allow_auto", rule_id="other", connector_id="drive")
    decision = rule_route("auto", limited=False, rules=[unscoped, matching, other], key=KEY)
    assert decision.route == "auto" and decision.ask_rule is None
    assert [item.rule_id for item in decision.rules] == ["text", "match"]


def test_human_base_lowered_only_by_allow_rule_when_not_limited():
    allow = rule("allow_auto", agent_id="writer")
    assert rule_route("human", limited=False, rules=[allow], key=KEY).route == "rules_only"
    assert rule_route("human", limited=True, rules=[allow], key=KEY).route == "human"
    assert rule_route("human", limited=False, rules=[rule("ask_first")], key=KEY).route == "human"
    assert rule_route("human", limited=False, rules=[], key=KEY).route == "human"
    # Quy tắc có phạm vi không khớp không hạ được đường.
    assert rule_route("human", limited=False, rules=[rule("allow_auto", agent_id="other")], key=KEY).route == "human"
    # Tự cho phép không phạm vi (chỉ câu chữ) vẫn đưa tới bộ duyệt, bộ duyệt quyết định theo câu.
    assert rule_route("human", limited=False, rules=[rule("allow_auto")], key=KEY).route == "rules_only"


def test_rule_limit_adds_template_human_on_top_of_step_3_codes(sample):
    template, effect = sample
    assert rule_limit(template, effect.model_copy(update={"approval": "human"})) == "template_human"
    assert rule_limit(template, effect.model_copy(update={"always_ask_human": True})) == "template_always_human"
    assert rule_limit(template, effect.model_copy(update={"approval": None})) is None
    assert rule_limit(template, effect) is None  # fixture khai `approval: auto`
    # Effect tool không đọc được binding: chặn (fail closed, mã của bước 3).
    assert rule_limit(None, Effect(effect_type="write", kind="tool", tool="missing_tool")) == "unknown_tool"


# --- §4 bộ duyệt ---


CARD = EffectCard(action="send_email", kind="tool", description="Gửi email", recipient_ref="org", recipient_label="Org",
                  title="", summary="", fields={"body": "Xin chào"}, requested_followup="", preview=None,
                  justification="")


def _rules(*items: tuple[str, bool]) -> tuple[RuleInput, ...]:
    return tuple(RuleInput(behavior=behavior, text=f"{behavior} rule", owner="requester", matches_scope=scoped)
                 for behavior, scoped in items)


def test_rules_and_mode_are_in_the_classifier_document():
    request = classifier_input(["gửi giúp tôi"], CARD, rules=_rules(("allow_auto", True)), mode="rules_only")
    document = input_document(request)
    assert document["mode"] == "rules_only"
    assert document["rules"] == [{"behavior": "allow_auto", "text": "allow_auto rule", "owner": "requester",
                                  "matches_scope": True}]
    assert json.loads(json.dumps(document, ensure_ascii=False)) == document
    assert "rules" not in input_document(classifier_input([], CARD))  # không quy tắc: đầu vào như trước


def test_scripted_rule_reviewer_approves_only_a_matching_allow_rule_without_ask_rules():
    reviewer = RuleOnlyApprovalClassifier()
    assert reviewer.rules_only is True

    def verdict(*items):
        result = reviewer.classify(classifier_input([], CARD, rules=_rules(*items), mode="rules_only"))
        assert isinstance(result, ClassifierResult)
        return result.verdict

    assert verdict(("allow_auto", True)) == "approve"
    assert verdict(("allow_auto", False)) == "ask"
    assert verdict(("allow_auto", True), ("ask_first", False)) == "ask"
    assert verdict() == "ask"


def test_scripted_reviewer_env_only_in_local_and_test(monkeypatch):
    monkeypatch.delenv("CAI_SCRIPTED_APPROVAL_REVIEWER", raising=False)
    assert scripted_approval_reviewer() is False
    monkeypatch.setenv("CAI_SCRIPTED_APPROVAL_REVIEWER", "rules")
    monkeypatch.setenv("CAI_ENV", "test")
    assert scripted_approval_reviewer() is True
    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(ConfigurationError):
        scripted_approval_reviewer()
    monkeypatch.setenv("CAI_ENV", "local")
    monkeypatch.setenv("CAI_SCRIPTED_APPROVAL_REVIEWER", "approve-all")
    with pytest.raises(ConfigurationError):
        scripted_approval_reviewer()


# --- §6 sửa bản nháp ---


PAYLOAD = {"title": "Rà soát kho-a", "summary": "Kiểm tra đơn xuất trễ", "requested_followup": "",
           "observations": [], "hypotheses": [], "limitations": [], "source_refs": [],
           "fields": {"due_date": "2026-10-30"}}


def _edit(sample, edits, payload=PAYLOAD):
    template, effect = sample
    return apply_edits(template, effect, action="assign_task", recipient_ref="user-sample-reviewer", payload=payload,
                       edits=edits)


def test_task_effect_text_fields_are_editable(sample):
    fields = {item.path: item for item in editable_fields(*sample, PAYLOAD)}
    assert list(fields) == ["title", "summary", "requested_followup", "fields.due_date"]
    assert fields["title"].multiline is False and fields["summary"].multiline is True
    # Trường có `format` trong payload_schema (ngày) một dòng.
    assert fields["fields.due_date"].multiline is False
    assert fields["summary"].value == "Kiểm tra đơn xuất trễ"


def test_edit_rebuilds_payload_and_digest(sample):
    payload, digest, paths = _edit(sample, {"title": "Rà soát kho-a gấp", "summary": "Kiểm tra đơn xuất trễ"})
    assert paths == ["title"]
    assert payload["title"] == "Rà soát kho-a gấp" and payload["fields"] == {"due_date": "2026-10-30"}
    assert digest == proposal_content_digest(action="assign_task", recipient_ref="user-sample-reviewer",
                                             canonical_payload=payload)
    assert PAYLOAD["title"] == "Rà soát kho-a"  # bản gốc không đổi


def test_unchanged_edit_is_a_plain_approval(sample):
    assert _edit(sample, {"title": PAYLOAD["title"]}) is None
    assert _edit(sample, {}) is None


@pytest.mark.parametrize(("edits", "message"), [
    ({"recipient_ref": "user-x"}, "không sửa được"),
    ({"source_refs": "x"}, "không sửa được"),
    ({"title": "x" * 301}, "dài quá 300"),
    ({"summary": ""}, "không hợp lệ"),
    ({"fields.due_date": "ngày mai"}, "không hợp lệ"),
])
def test_invalid_edits_are_rejected(sample, edits, message):
    with pytest.raises(EditRejected, match=message):
        _edit(sample, edits)


def test_tool_effect_edits_string_arguments_except_attendees(monkeypatch):
    effect = Effect(effect_type="create_event", kind="tool", tool="calendar_create_event", attendee_field="attendees")
    schema = {"type": "object", "properties": {"summary": {"type": "string", "title": "Tiêu đề"},
                                               "attendees": {"type": "string"}, "count": {"type": "integer"}}}
    monkeypatch.setattr(approval_edits, "write_tool", lambda template, tool_id: (SimpleNamespace(), None, None))
    monkeypatch.setattr(approval_edits, "effect_spec", lambda effect, template: SimpleNamespace(payload_schema=schema))
    payload = {**PAYLOAD, "fields": {"summary": "Họp", "attendees": '["a@x.vn"]', "count": 2}}
    template = SimpleNamespace()
    fields = editable_fields(template, effect, payload)
    assert [(item.path, item.label) for item in fields] == [("fields.summary", "Tiêu đề")]
    with pytest.raises(EditRejected, match="không sửa được"):
        apply_edits(template, effect, action="create_event", recipient_ref="org", payload=payload,
                    edits={"fields.attendees": '["b@y.vn"]'})
    edited, _, paths = apply_edits(template, effect, action="create_event", recipient_ref="org", payload=payload,
                                   edits={"fields.summary": "Họp tuần"})
    assert paths == ["fields.summary"] and edited["fields"] == {"summary": "Họp tuần", "attendees": '["a@x.vn"]',
                                                                "count": 2}


def test_platform_effects_are_not_editable():
    effect = Effect(effect_type="routine_create", kind="tool", tool="routine_create")
    assert editable_fields(SimpleNamespace(), effect, {**PAYLOAD, "fields": {"task_content": "x"}}) == []
    assert editable_fields(None, effect, PAYLOAD) == []
