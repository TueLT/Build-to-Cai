"""Ticket + trợ lý quản trị (Spec 065), phần không cần DB: số `T-n`, cắt trích đoạn, đối số tool, dựng thay đổi/diff của
`template_update`, đề xuất effect (luôn người duyệt), `trace_read` chỉ trả cấu trúc."""

import json

import pytest
from pydantic import ValidationError

from harness.runtime.native_protocol import BUILTIN_FUNCTIONS
from harness.runtime.template_update_effect import (
    template_update_args_from_fields, template_update_effect_spec, template_update_proposal, ticket_refs,
)
from harness.runtime.types import PLATFORM_EFFECT_TOOL_IDS, PLATFORM_QUERY_TOOL_IDS, ToolRequestOutcome
from task_services import ticket_tools
from task_services.template_update import UpdateError, _apply_change, _diff, parse_fields, version_note
from task_services.tickets import CUT_MARK, EXCERPT_PART_MAX_CHARS, TicketError, cut, parse_ticket_ref, ticket_ref
from template.effects import builtin_effect
from template.model import Template


def test_ticket_refs_parse_and_format():
    assert ticket_ref(3) == "T-3"
    assert [parse_ticket_ref(value) for value in ("T-3", "t-3", "#3", " 3 ", "T- 12")] == [3, 3, 3, 3, 12]
    for bad in ("", None, "T-0", "abc", "T-3a", "#-1"):
        with pytest.raises(TicketError):
            parse_ticket_ref(bad)
    assert ticket_refs(["T-3", "3", "#5", "t-3", "x", "0"]) == ["T-3", "T-5"]


def test_excerpt_parts_are_cut_with_a_marker():
    short, cut_short = cut("  câu hỏi  ")
    assert (short, cut_short) == ("câu hỏi", False)
    long_text, was_cut = cut("a" * (EXCERPT_PART_MAX_CHARS + 50))
    assert was_cut and len(long_text) == EXCERPT_PART_MAX_CHARS and long_text.endswith(CUT_MARK)
    assert cut(None) == ("", False)


def test_ticket_tool_args_are_validated_per_tool():
    assert PLATFORM_QUERY_TOOL_IDS == {"ticket_create", "ticket_list", "ticket_read", "ticket_comment",
                                       "ticket_update_status", "template_read", "trace_read"}
    ToolRequestOutcome(tool="ticket_list", platform_query={})
    ToolRequestOutcome(tool="ticket_create", platform_query={"title": "Sai ca", "type": "wrong_answer",
                                                             "description": "x", "excerpt_from": "previous"})
    for tool, query in (("ticket_create", {"title": "x", "type": "bug", "description": "x"}),
                        ("ticket_update_status", {"ticket": "T-1", "status": "closed"}),
                        ("template_read", {"section": "secrets"}),
                        ("trace_read", {})):
        with pytest.raises(ValidationError):
            ToolRequestOutcome(tool=tool, platform_query=query)
    with pytest.raises(ValidationError):  # tool ticket cần đúng `platform_query`
        ToolRequestOutcome(tool="ticket_read")


def test_native_functions_exist_and_template_update_is_an_effect_proposal():
    for tool in PLATFORM_QUERY_TOOL_IDS:
        assert BUILTIN_FUNCTIONS[tool]().name == tool
    # Lời gọi native → `tool_request` hợp lệ (field null bị bỏ) và dựng ngược lại được.
    create = BUILTIN_FUNCTIONS["ticket_create"]()
    raw = {"title": "Sai ca", "type": "wrong_answer", "description": "x", "area": None, "excerpt_from": "previous",
           "preview": True}
    request = ToolRequestOutcome.model_validate(create.to_outcome(create.args_model.model_validate(raw)))
    assert request.platform_query == {"title": "Sai ca", "type": "wrong_answer", "description": "x",
                                      "excerpt_from": "previous", "preview": True}
    assert create.from_outcome(request.model_dump())["area"] is None
    function = BUILTIN_FUNCTIONS["template_update"]()
    assert function.control and function.outcome_kind == "human_request"
    args = {"changes": [{"section": "skills", "id": "planning-work", "content": "{\"instructions\": \"mới\"}",
                         "remove": None}], "note": "Sửa skill", "ticket_ids": ["T-3", "#5"]}
    outcome = function.to_outcome(function.args_model.model_validate(args))
    proposal = outcome["proposal"]
    assert (outcome["wait_reason"], proposal["action"], proposal["recipient_ref"]) == (
        "approval", "template_update", "tool:template_update")
    fields = proposal["payload"]["fields"]
    assert fields["ticket_ids"] == "T-3,T-5" and json.loads(fields["changes"])[0]["section"] == "skills"
    assert "T-3, T-5: Sửa skill" in proposal["payload"]["summary"]
    assert template_update_args_from_fields(fields)["changes"][0]["id"] == "planning-work"
    assert "template_update" in PLATFORM_EFFECT_TOOL_IDS


def test_template_update_effect_always_asks_a_human():
    template = Template.model_construct(tools=(type("Binding", (), {"tool_id": "template_update"})(),))
    effect = builtin_effect(template, "template_update")
    assert effect is not None and effect.requires_approval and effect.always_ask_human
    spec = template_update_effect_spec()
    assert spec.kind == "tool" and spec.tool_id == "template_update"
    assert builtin_effect(Template.model_construct(tools=()), "template_update") is None  # chưa bind → không có


def _content():
    return {"name": "Mẫu", "description": "", "shared_instructions": "Luật chung\n",
            "skills": [{"skill_id": "planning-work", "name": "Lập kế hoạch", "instructions": "Bước 1\nBước 2\n"}],
            "agents": [{"member_id": "a01", "instructions": "Cũ", "tools": ["memory"]}],
            "roles": [], "rules": {"rules": []}, "people": {"users": []}}


def test_template_update_changes_merge_into_current_sections():
    content = _content()
    assert _apply_change(content, {"section": "skills", "id": "planning-work",
                                   "content": json.dumps({"instructions": "Bước 1\nBước 2 sửa\n"})}) == (
        "skills", "planning-work", "update")
    assert content["skills"][0] == {"skill_id": "planning-work", "name": "Lập kế hoạch",
                                    "instructions": "Bước 1\nBước 2 sửa\n"}  # ghép nông: giữ field không gửi
    assert _apply_change(content, {"section": "shared_instructions", "content": "Luật mới\n"})[2] == "update"
    assert _apply_change(content, {"section": "skills", "id": "moi", "content": "{\"name\": \"Mới\"}"})[2] == "add"
    assert _apply_change(content, {"section": "skills", "id": "moi", "remove": True})[2] == "remove"
    for bad in ({"section": "skills", "content": "{}"},  # thiếu id
                {"section": "skills", "id": "planning-work", "content": "không phải json"},
                {"section": "skills", "id": "planning-work", "content": "{\"skill_id\": \"khac\"}"},
                {"section": "skills", "id": "khong-co", "remove": True},
                {"section": "name", "remove": True},
                {"section": "secrets", "id": "x", "content": "{}"}):
        with pytest.raises(UpdateError):
            _apply_change(_content(), bad)


def test_template_update_keeps_line_breaks_of_unchanged_text():
    """Sửa đổi 12/10/2026 (F7): model viết lại cả khối với ngắt dòng khác chỉ để thêm một câu → nội dung dùng ngắt dòng
    cũ ở phần chữ không đổi, diff chỉ còn câu mới; dòng trống / thụt lề / chữ mới giữ như model viết."""
    old = "Bạn là A01, điều phối đội xe.\nLuôn trả lời ngắn gọn,\ncó số liệu.\n\n- Bước 1: đọc\n  chi tiết\n"
    rewrapped = "Bạn là A01, điều phối\nđội xe. Luôn trả lời ngắn gọn, có số liệu. Câu mới thêm.\n\n- Bước 1: đọc\n  chi tiết\n"
    content = _content()
    content["agents"][0]["instructions"] = old
    _apply_change(content, {"section": "agents", "id": "a01", "content": json.dumps({"instructions": rewrapped})})
    kept = content["agents"][0]["instructions"]
    assert kept == "Bạn là A01, điều phối đội xe.\nLuôn trả lời ngắn gọn,\ncó số liệu. Câu mới thêm.\n\n- Bước 1: đọc\n  chi tiết\n"
    assert " ".join(kept.split()) == " ".join(rewrapped.split())  # chỉ khác ngắt dòng, chữ đúng như đề xuất
    diff = _diff({"instructions": old}, {"instructions": kept}, "agents/a01")
    assert [line for line in diff.splitlines() if line[:1] in "+-" and not line.startswith(("---", "+++"))] == [
        "-  có số liệu.", "+  có số liệu. Câu mới thêm."]
    _apply_change(content, {"section": "shared_instructions", "content": "Luật\nchung\n"})
    assert content["shared_instructions"] == "Luật chung\n"  # chỉ ngắt dòng lại → không phải thay đổi


def test_template_update_fields_note_and_diff():
    changes, note, numbers = parse_fields({"changes": json.dumps([{"section": "name", "content": "X"}]),
                                           "note": " Sửa tên ", "ticket_ids": "T-3, #5,T-3"})
    assert (len(changes), note, numbers) == (1, "Sửa tên", [3, 5])
    for bad in ({"changes": "[]"}, {"changes": "{"}, {"changes": "[1]"},
                {"changes": json.dumps([{"section": "name"}]), "ticket_ids": "abc"}):
        with pytest.raises(UpdateError):
            parse_fields(bad)
    assert version_note([3, 5], "Sửa skill") == "T-3, T-5: Sửa skill"
    assert version_note([], "Sửa skill") == "Sửa skill"
    assert len(version_note([1], "x" * 600)) == 500
    diff = _diff({"instructions": "Bước 1\nBước 2\n"}, {"instructions": "Bước 1\nBước 2 sửa\n"}, "skills/planning-work")
    assert "--- skills/planning-work (trước)" in diff and "-  Bước 2" in diff and "+  Bước 2 sửa" in diff
    assert _diff(None, {"a": 1}, "x").count("\n+a: 1") == 1


def test_trace_read_returns_structure_only(monkeypatch):
    span = {"name": "tool:metrics_query", "kind": "tool", "status": "ok", "duration_ms": 12, "tokens": 0, "depth": 1,
            "error_code": None, "inputs": {"secret": "KHÔNG ĐƯỢC LỘ"}, "outputs": "KHÔNG ĐƯỢC LỘ"}
    view = {"state": "ok", "total_ms": 40, "total_tokens": 300, "truncated": False,
            "spans": [{**span, "name": "run", "kind": "chain", "depth": 0, "tokens": 300}, span,
                      {**span, "name": "model", "kind": "llm", "status": "error", "error_code": "rate_limited"}]}

    class FakeAdmin:
        def __init__(self, services):
            pass

        def run_trace(self, requester, run_id):
            return view

    import task_services.admin as admin

    monkeypatch.setattr(admin, "AdminServices", FakeAdmin)
    text = ticket_tools._trace_text(object(), "user-admin", "run-1")
    assert "KHÔNG ĐƯỢC LỘ" not in text and "secret" not in text
    assert text.splitlines()[0] == "Trace run-1: 40 ms, 300 token"
    assert "  - tool:metrics_query [tool] ok 12 ms" in text and "lỗi=rate_limited" in text
    view["state"] = "disabled"
    assert "disabled" in ticket_tools._trace_text(object(), "user-admin", "run-1")
