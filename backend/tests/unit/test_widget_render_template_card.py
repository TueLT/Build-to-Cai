"""Spec 068 §8.1: `widget_render widget_key` — hiện thẻ Template của run đã pin, model chỉ đưa số liệu.

Port file thật (`ConversationFilesTool`) trên store giả, `template_cards` giả (provider của runner kiểm `roles`): file thẻ là
HTML của thẻ Template chép nguyên byte + header `{title, widget_key, sources (args của lời gọi thật), data, data_as_of}`;
thẻ không có / requester không thấy → `widget_not_found`; có cả html hoặc không cái nào → `invalid_args`; `data` thiếu/thừa
key, khác tool hay khác agent thẻ khai, hay sai như §7.1 → `widget_data_invalid`. Mọi lỗi không lưu file. Dữ liệu tổng hợp.
"""

from datetime import datetime

import pytest
from test_conversation_files import FakeConversationFiles, make_tool
from test_widget_render_data import CALL_1, CALL_2, READINESS, REF, mcp_result, only_readiness

from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, _WidgetRenderArgs
from harness.runtime.types import (
    ConversationFilesQuery, ToolRequestOutcome, WidgetDataRef, WidgetRenderQuery, parse_widget_header, widget_document,
)
from harness.runtime.widget_data import CardSource, TemplateCard, WidgetDataContext

CARD_HTML = ('<k-stats>\r\n  <k-stat label="Sẵn sàng" bind="readiness.moc.so_xe_san_sang"></k-stat>\n</k-stats>\n'
             '<style>.x{}</style>')
CARD = TemplateCard(widget_key="san-sang", title="Sẵn sàng đội xe", html=CARD_HTML,
                    sources=(CardSource("readiness", "gsm-tinh-trang-xe", "fleet_get_readiness"),))
DATA = [WidgetDataRef(key="readiness", source_id=REF)]


def card_tool(cards=None):
    """Port file thật với provider thẻ giả: `cards` là {widget_key: TemplateCard} requester thấy được."""
    tool, conv = make_tool(conv=FakeConversationFiles())
    seen: list[tuple[str, str]] = []

    def provider(run_id, widget_key):
        seen.append((run_id, widget_key))
        return (cards or {}).get(widget_key)

    return tool.with_template_cards(provider), conv, seen


def render_key(tool, widget_key="san-sang", data=None, *, own=(), title="", html="", agent="gsm-tinh-trang-xe",
               problem=only_readiness):
    query = ConversationFilesQuery(op="widget", name=f"{widget_key}.widget.html", widget_key=widget_key,
                                   content=widget_document(title, html), data=data)
    return tool.run(query, run_id="run_root", agent_id=agent, scope_ref="scope", call_id="w1",
                    widget_data=WidgetDataContext(own_results=own, source_problem=problem))


def test_function_carries_widget_key_through_the_widget_op_and_back():
    function = BUILTIN_FUNCTIONS["widget_render"]()
    args = _WidgetRenderArgs(widget_key="san-sang", data=[{"key": "readiness", "source_id": REF}])
    outcome = function.to_outcome(args)
    parsed = ToolRequestOutcome.model_validate(outcome)
    assert parsed.conversation_files_query.widget_key == "san-sang"
    assert parse_widget_header(parsed.conversation_files_query.content)[1] == ""  # không html: content chỉ mang tiêu đề
    assert function.from_outcome(outcome) == {"title": None, "html": None, "widget_key": "san-sang",
                                              "data": [{"key": "readiness", "source_id": REF}]}
    titled = function.to_outcome(_WidgetRenderArgs(title="Ca chiều", widget_key="san-sang"))
    assert function.from_outcome(titled)["title"] == "Ca chiều"
    # Không widget_key: query và outcome giữ nguyên dạng cũ (không có `widget_key`).
    plain = function.to_outcome(_WidgetRenderArgs(title="A", html="<p/>"))
    assert "widget_key" not in plain["conversation_files_query"]
    assert "widget_key" not in ToolRequestOutcome.model_validate(plain).conversation_files_query.model_dump()
    assert function.from_outcome(plain) == {"title": "A", "html": "<p/>"}


def test_query_accepts_widget_key_only_for_the_widget_op_and_the_tool_schema_wants_exactly_one():
    with pytest.raises(ValueError, match="widget_key"):
        ConversationFilesQuery.model_validate({"op": "write", "name": "a.txt", "content": "x", "widget_key": "san-sang"})
    with pytest.raises(ValueError, match="html hoặc widget_key"):
        WidgetRenderQuery.model_validate({"title": "A", "html": "<p/>", "widget_key": "san-sang"})  # cả hai
    with pytest.raises(ValueError, match="html hoặc widget_key"):
        WidgetRenderQuery.model_validate({"title": "A"})  # không cái nào
    assert WidgetRenderQuery.model_validate({"widget_key": "san-sang"}).title is None  # title tuỳ chọn khi có widget_key


def test_template_card_is_copied_byte_for_byte_with_the_real_args_in_the_header():
    tool, conv, seen = card_tool({"san-sang": CARD})
    result = render_key(tool, data=DATA, own=[mcp_result(args={"moc": "2026-10-13T06:00"})])
    assert result.status == "ok" and "làm mới" in result.limitations[0], result
    content = conv.saved[-1]["content"].decode()
    header, html = parse_widget_header(content)
    assert html == CARD_HTML and content.endswith(CARD_HTML)  # chép nguyên byte, kể cả CRLF bên trong
    assert header["title"] == "Sẵn sàng đội xe" and header["widget_key"] == "san-sang"  # mặc định tiêu đề thẻ Template
    assert header["sources"] == [{"key": "readiness", "agent_id": "gsm-tinh-trang-xe", "tool_id": "fleet_get_readiness",
                                  "args": {"moc": "2026-10-13T06:00"}}]  # args của lời gọi thật, không phải args thẻ khai
    assert header["data"] == {"readiness": READINESS} and datetime.fromisoformat(header["data_as_of"]).tzinfo
    assert seen == [("run_root", "san-sang")] and conv.saved[-1]["name"] == "san-sang.widget.html"
    # Tiêu đề model đưa thì giữ.
    assert render_key(tool, title="Ca chiều", data=DATA, own=[mcp_result()]).status == "ok"
    assert parse_widget_header(conv.saved[-1]["content"].decode())[0]["title"] == "Ca chiều"


def test_template_card_orders_sources_like_the_card_declares_them():
    card = TemplateCard("hai", "Hai nguồn", "<p/>", (CardSource("b", "gsm-tinh-trang-xe", "fleet_get_readiness"),
                                                      CardSource("a", "gsm-tinh-trang-xe", "fleet_get_readiness")))
    tool, conv, _ = card_tool({"hai": card})
    own = [mcp_result(call_id=CALL_1), mcp_result(call_id=CALL_2)]
    result = render_key(tool, "hai", [WidgetDataRef(key="a", source_id=f"mcp:fleet_get_readiness:{CALL_1}"),
                                      WidgetDataRef(key="b", source_id=f"mcp:fleet_get_readiness:{CALL_2}")], own=own)
    assert result.status == "ok", result
    header, _ = parse_widget_header(conv.saved[-1]["content"].decode())
    assert [item["key"] for item in header["sources"]] == ["b", "a"] and list(header["data"]) == ["b", "a"]


@pytest.mark.parametrize(("cards", "widget_key"), [
    ({}, "san-sang"),                      # không có thẻ nào
    ({"san-sang": CARD}, "khong-co"),      # sai widget_key
    ({"khac": CARD}, "san-sang"),          # provider không trả thẻ (requester không thấy theo roles)
], ids=["no-cards", "unknown-key", "hidden-by-roles"])
def test_unknown_or_hidden_card_is_widget_not_found_and_saves_nothing(cards, widget_key):
    tool, conv, _ = card_tool(cards)
    result = render_key(tool, widget_key, DATA, own=[mcp_result()])
    assert (result.status, result.error.code) == ("error", "widget_not_found")
    # Một câu cho mọi trường hợp: không nói thẻ có tồn tại hay không.
    assert result.error.message == (f"không có thẻ Template '{widget_key}' cho bạn: kiểm lại widget_key trong skill, hoặc "
                                    "dựng thẻ bằng html")
    assert conv.saved == []


def test_widget_key_without_any_template_cards_is_widget_not_found():
    tool, conv = make_tool(conv=FakeConversationFiles())  # port không biết thẻ Template nào
    result = render_key(tool, data=DATA, own=[mcp_result()])
    assert result.error.code == "widget_not_found" and conv.saved == []


def test_widget_key_with_html_or_neither_is_invalid_args():
    tool, conv, _ = card_tool({"san-sang": CARD})
    both = render_key(tool, html="<p>tự viết</p>", title="A", data=DATA, own=[mcp_result()])
    assert (both.status, both.error.code) == ("error", "invalid_args") and "cả hai" in both.error.message
    neither = ConversationFilesQuery(op="widget", name="a.widget.html", content=widget_document("A", ""))
    result = tool.run(neither, run_id="run_root", agent_id="gsm-quan-ly-doi-xe", scope_ref="scope", call_id="w1")
    assert (result.status, result.error.code) == ("error", "invalid_args") and "widget_key" in result.error.message
    no_title = ConversationFilesQuery(op="widget", name="a.widget.html", content=widget_document("", "<p>x</p>"))
    result = tool.run(no_title, run_id="run_root", agent_id="gsm-quan-ly-doi-xe", scope_ref="scope", call_id="w1")
    assert result.error.code == "invalid_args" and "title" in result.error.message
    assert conv.saved == []


@pytest.mark.parametrize(("data", "needle"), [
    (None, "thiếu key readiness"),                                   # không đưa data
    ([], "thiếu key readiness"),
    ([("readiness", REF), ("extra", REF)], "thừa key extra"),
    ([("khac", REF)], "thiếu key readiness; thừa key khac"),
], ids=["no-data", "empty-data", "extra-key", "wrong-key"])
def test_data_keys_must_equal_the_card_source_keys(data, needle):
    tool, conv, _ = card_tool({"san-sang": CARD})
    refs = None if data is None else [WidgetDataRef(key=key, source_id=source) for key, source in data]
    result = render_key(tool, data=refs, own=[mcp_result()])
    assert (result.status, result.error.code) == ("error", "widget_data_invalid")
    assert needle in result.error.message and "thẻ khai đúng các key: readiness" in result.error.message
    assert conv.saved == []


def test_each_source_must_be_the_tool_and_agent_the_card_declares():
    tool, conv, _ = card_tool({"san-sang": CARD})
    other_tool = render_key(tool, data=[WidgetDataRef(key="readiness", source_id=f"mcp:fleet_get_shifts:{CALL_2}")],
                            own=[mcp_result(tool_id="fleet_get_shifts", call_id=CALL_2)],
                            problem=lambda agent, tool_id: None)
    assert other_tool.error.code == "widget_data_invalid"
    assert "tool 'fleet_get_readiness', không phải 'fleet_get_shifts'" in other_tool.error.message
    other_agent = render_key(tool, data=DATA, own=[mcp_result()], agent="gsm-quan-ly-doi-xe",
                             problem=lambda agent, tool_id: None)
    assert other_agent.error.code == "widget_data_invalid"
    assert "agent 'gsm-tinh-trang-xe' gọi, không phải agent 'gsm-quan-ly-doi-xe'" in other_agent.error.message
    assert conv.saved == []


@pytest.mark.parametrize(("own", "needle"), [
    ([], "không phải kết quả tool nào"),
    ([mcp_result(truncated=True)], "bị cắt"),
    ([mcp_result("không phải json")], "không phải JSON"),
    ([mcp_result(status="error")], "không thành công"),
], ids=["outside-tree", "truncated", "not-json", "error-status"])
def test_template_card_sources_are_checked_like_a_plain_card(own, needle):
    tool, conv, _ = card_tool({"san-sang": CARD})
    result = render_key(tool, data=DATA, own=own)
    assert result.error.code == "widget_data_invalid" and needle in result.error.message and conv.saved == []


def test_a_card_without_sources_cannot_be_rendered_by_widget_key():
    tool, conv, _ = card_tool({"tinh": TemplateCard("tinh", "Tĩnh", "<p>tĩnh</p>", ())})
    result = render_key(tool, "tinh", [], own=[])
    assert result.error.code == "widget_data_invalid" and "không khai nguồn số liệu" in result.error.message
    assert conv.saved == []
