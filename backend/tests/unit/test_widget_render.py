"""Tool `widget_render` (bản thử Intelligent UI): thẻ HTML lưu thành file `.widget.html` của hội thoại qua port file."""

import pytest

from harness.runtime.conversation_files import widget_html_problem
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, _WidgetRenderArgs
from harness.runtime.types import (
    ToolRequestOutcome, files_tool_id, parse_widget_document, widget_document, widget_file_name,
)


def test_function_maps_to_widget_op_of_conversation_files_and_back():
    function = BUILTIN_FUNCTIONS["widget_render"]()
    outcome = function.to_outcome(_WidgetRenderArgs(title="Nghẽn trạm sạc / ST03", html='<div class="k-stat">27</div>'))
    parsed = ToolRequestOutcome.model_validate(outcome)
    assert parsed.tool == "widget_render"
    query = parsed.conversation_files_query
    assert query.op == "widget" and files_tool_id(query.op) == "widget_render"
    assert query.name == "nghen-tram-sac-st03.widget.html"  # tên phẳng dù tiêu đề có "/"
    assert function.from_outcome(outcome) == {"title": "Nghẽn trạm sạc / ST03", "html": '<div class="k-stat">27</div>'}


def test_widget_document_round_trip_keeps_title_with_quotes():
    assert parse_widget_document(widget_document('A "B"', "<p>1</p>")) == ('A "B"', "<p>1</p>")
    assert parse_widget_document("<p>không có dòng đầu</p>") == ("", "<p>không có dòng đầu</p>")
    assert widget_file_name("!!!") == "widget.widget.html"


@pytest.mark.parametrize("html", ['<div class="k-grid"><div class="k-stat">27</div></div>',
                                  "<svg viewBox='0 0 10 10'><rect width='5' height='5'/></svg>",
                                  "<script>document.querySelectorAll('[data-tab]')</script>"])
def test_widget_html_problem_accepts_self_contained_cards(html):
    assert widget_html_problem(html) is None


@pytest.mark.parametrize("html,needle", [
    ("", "rỗng"),
    ('<img src="https://example.com/a.png">', "mạng"),
    ('<a href="//evil.example/x">x</a>', "mạng"),
    ("<style>@import url(x.css)</style>", "mạng"),
    ("<script>fetch('/api/v1/tasks')</script>", "mạng"),
    ("<script>localStorage.setItem('a', 1)</script>", "bộ nhớ"),
    ("<body><p>x</p></body>", "<html>"),
    ("x" * 60_001, "quá dài"),
], ids=["empty", "img-url", "protocol-relative-href", "css-import", "fetch", "local-storage", "full-document",
        "too-long"])
def test_widget_html_problem_rejects_network_and_full_documents(html, needle):
    assert needle in (widget_html_problem(html) or "")
