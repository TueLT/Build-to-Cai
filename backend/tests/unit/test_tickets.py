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
                                       "ticket_update_status", "template_read", "trace_read", "admin_overview", "run_list",
                                       "approval_list", "connector_status", "audit_search"}
    ToolRequestOutcome(tool="ticket_list", platform_query={})
    ToolRequestOutcome(tool="ticket_create", platform_query={"title": "Sai ca", "type": "wrong_answer",
                                                             "description": "x", "excerpt_from": "previous"})
    for tool, query in (("ticket_create", {"title": "x", "type": "bug", "description": "x"}),
                        ("ticket_update_status", {"ticket": "T-1", "status": "closed"}),
                        ("template_read", {"section": "secrets"}),
                        ("trace_read", {}),
                        ("run_list", {"status": "done"}), ("run_list", {"limit": 500}), ("approval_list", {"kind": "x"}),
                        ("audit_search", {"decision": "maybe"}), ("admin_overview", {"org": "other"})):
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
                         "remove": None, "op": None}], "note": "Sửa skill", "ticket_ids": ["T-3", "#5"]}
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


class _FakeAdmin:
    """AdminServices giả cho các công cụ đọc quản trị: ghi lại đối số gọi và trả dữ liệu có cả trường KHÔNG được lộ."""

    calls: list = []

    def overview(self, requester):
        return {"runs_running": 1, "runs_waiting": 2, "runs_failed": 3, "approvals_pending": 4, "approvals_expired": 5,
                "dead_letters": 6, "tool_call_errors": 7, "tracing_enabled": True, "window_start": "2026-10-12T00:00:00"}

    def runs(self, requester, **kwargs):
        self.calls.append(("runs", kwargs))
        from task_services.pagination import Page
        return Page(items=[{"run_id": "run_1", "status": "failed", "wait_reason": None, "agent_id": "a1",
                            "initiator_id": "u1", "parent_run_id": None, "failure_code": "attempts_exhausted",
                            "created_at": "2026-10-12T01:02:03", "conversation_id": "conv_SECRET", "request_id": "req_SECRET"}],
                    next_cursor="more")

    def approvals(self, requester, **kwargs):
        self.calls.append(("approvals", kwargs))
        from task_services.pagination import Page
        return Page(items=[{"proposal_id": "p1", "kind": "effect", "action": "template_update", "state": "pending",
                            "approver_ref": "u1", "decision": {"choice": "approve", "actor_id": "u1", "comment": "KHÔNG LỘ"},
                            "expires_at": "2026-10-13T00:00:00", "created_at": "2026-10-12T00:00:00"}], next_cursor=None)

    def connectors(self, requester):
        return {"template_version": 9,
                "servers": [{"origin": "http://127.0.0.1:8768", "reachability": "reachable", "error_code": None,
                             "latency_ms": 12, "tool_ids": ["t1", "t2"]}],
                "tools": [{"tool_id": "t1", "drift": "in_sync", "drift_reason": None, "bound_agents": ["a1"]},
                          {"tool_id": "t2", "drift": "changed", "drift_reason": "digest", "bound_agents": ["a2"]}],
                "recent_calls": [{"tool_id": "t1", "agent_id": "a1", "result": "ok", "duration_ms": 5,
                                  "created_at": "2026-10-12T02:00:00", "call_id": "CALL_SECRET"}] * 12}

    def audit(self, requester, **kwargs):
        self.calls.append(("audit", kwargs))
        from task_services.pagination import Page
        return Page(items=[{"created_at": "2026-10-12T03:00:00", "event": "authorization:role.manage", "actor_id": "u1",
                            "agent_id": None, "resource_type": "role", "resource_id": "org-1", "decision": "allow",
                            "reason_code": "allowed"}], next_cursor=None)


def test_admin_read_tools_return_compact_structure_and_pass_filters():
    from harness.runtime.types import PLATFORM_QUERY_MODELS
    admin = _FakeAdmin()
    admin.calls = []

    def run(tool, **query):
        return ticket_tools.admin_read(admin, tool, PLATFORM_QUERY_MODELS[tool].model_validate(query), "user-admin")

    overview = run("admin_overview")
    assert overview["hiện_tại"] == {"run_đang_chạy": 1, "run_đang_chờ": 2, "phê_duyệt_đang_chờ": 4}
    assert overview["24_giờ_qua"]["run_lỗi"] == 3 and overview["24_giờ_qua"]["lỗi_tool_call"] == 7

    runs = run("run_list", status="failed", agent_id="a1", root_only=True, limit=5)
    assert admin.calls[-1] == ("runs", {"status": "failed", "agent_id": "a1", "root_only": True, "limit": 5})
    assert runs["runs"][0]["mã_lỗi"] == "attempts_exhausted" and runs["còn_nữa"] is True
    assert "SECRET" not in json.dumps(runs, ensure_ascii=False)  # không lộ conversation_id / request_id

    approvals = run("approval_list", kind="effect", state="pending")
    assert admin.calls[-1] == ("approvals", {"kind": "effect", "state": "pending", "limit": 20})
    assert approvals["phê_duyệt"][0]["quyết_định"] == "approve"
    assert "KHÔNG LỘ" not in json.dumps(approvals, ensure_ascii=False)  # không trả comment của người duyệt

    connectors = run("connector_status")
    assert connectors["tool_lệch_manifest"] == [{"tool": "t2", "drift": "changed", "lý_do": "digest", "agent_bind": ["a2"]}]
    assert len(connectors["lời_gọi_gần_đây"]) == ticket_tools.CONNECTOR_CALLS_SHOWN
    assert "CALL_SECRET" not in json.dumps(connectors, ensure_ascii=False)

    # Mặc định bỏ lượt xem thường lệ (scope=significant); include_views=true thì lấy tất cả.
    run("audit_search", action="role.manage", decision="allow")
    assert admin.calls[-1][1]["scope"] == "significant" and admin.calls[-1][1]["limit"] == 20
    run("audit_search", include_views=True, limit=3)
    assert admin.calls[-1][1]["scope"] == "all" and admin.calls[-1][1]["limit"] == 3


def test_admin_read_tools_need_admin_view_message():
    for tool in ("admin_overview", "run_list", "approval_list", "connector_status", "audit_search"):
        assert "admin.view" in ticket_tools._denied_message(tool, "denied")


def test_template_update_carries_agent_lifecycle_ops_through_proposal_and_native_schema():
    from harness.runtime.template_update_effect import template_update_args_from_fields, template_update_proposal
    from harness.runtime.types import TemplateChangeItem

    changes = [{"section": "agents", "id": "helper", "op": "create", "content": "{}"},
               {"section": "agents", "id": "old", "op": "disable"}, {"section": "skills", "id": "s", "content": "{}"}]
    proposal = template_update_proposal({"changes": changes, "note": "Thêm trợ lý, tắt agent cũ", "ticket_ids": []})
    assert "tạo agents/helper" in proposal["payload"]["title"] and "tắt agents/old" in proposal["payload"]["title"]
    restored = template_update_args_from_fields(proposal["payload"]["fields"])["changes"]
    assert [item["op"] for item in restored] == ["create", "disable", None]
    TemplateChangeItem(section="agents", id="helper", op="enable")
    with pytest.raises(ValidationError):
        TemplateChangeItem(section="agents", id="helper", op="delete")  # không có xóa vĩnh viễn
    schema = json.dumps(BUILTIN_FUNCTIONS["template_update"]().parameters)
    assert '"op"' in schema and "delete" not in schema
