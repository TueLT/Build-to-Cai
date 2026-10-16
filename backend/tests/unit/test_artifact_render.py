"""Tool `artifact_render` (bản thử Intelligent UI): thẻ HTML lưu thành file `.artifact.html` của hội thoại qua port file."""

import pytest

from harness.runtime.conversation_files import artifact_html_problem
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, _ArtifactRenderArgs
from harness.runtime.types import (
    ToolRequestOutcome, files_tool_id, parse_artifact_document, parse_artifact_header, artifact_document,
    artifact_file_name,
)


def test_function_maps_to_artifact_op_of_conversation_files_and_back():
    function = BUILTIN_FUNCTIONS["artifact_render"]()
    outcome = function.to_outcome(_ArtifactRenderArgs(title="Nghẽn trạm sạc / ST03", html='<div class="k-stat">27</div>'))
    parsed = ToolRequestOutcome.model_validate(outcome)
    assert parsed.tool == "artifact_render"
    query = parsed.conversation_files_query
    assert query.op == "artifact" and files_tool_id(query.op) == "artifact_render"
    assert query.name == "nghen-tram-sac-st03.artifact.html"  # tên phẳng dù tiêu đề có "/"
    assert function.from_outcome(outcome) == {"title": "Nghẽn trạm sạc / ST03", "html": '<div class="k-stat">27</div>'}


def test_artifact_document_round_trip_keeps_title_with_quotes():
    assert parse_artifact_document(artifact_document('A "B"', "<p>1</p>")) == ('A "B"', "<p>1</p>")
    assert parse_artifact_document("<p>không có dòng đầu</p>") == ("", "<p>không có dòng đầu</p>")
    assert artifact_file_name("!!!") == "artifact.artifact.html"


def test_bytes_written_before_the_rename_read_as_the_new_header():
    """Spec 084: migration 0069 giữ byte file (kho blob theo sha256) — dòng đầu cũ đọc như dòng đầu mới."""
    old = '<!--cai-widget {"title": "Dashboard", "widget_key": "dashboard-doi-xe", "data": {"a": 1}}-->\n<p>1</p>'
    assert parse_artifact_header(old) == ({"title": "Dashboard", "artifact_key": "dashboard-doi-xe", "data": {"a": 1}},
                                          "<p>1</p>")
    new = artifact_document("Dashboard", "<p>1</p>", artifact_key="dashboard-doi-xe")
    assert parse_artifact_header(new) == ({"title": "Dashboard", "artifact_key": "dashboard-doi-xe"}, "<p>1</p>")


@pytest.mark.parametrize("html", ['<div class="k-grid"><div class="k-stat">27</div></div>',
                                  "<svg viewBox='0 0 10 10'><rect width='5' height='5'/></svg>",
                                  "<script>document.querySelectorAll('[data-tab]')</script>"])
def test_artifact_html_problem_accepts_self_contained_cards(html):
    assert artifact_html_problem(html) is None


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
def test_artifact_html_problem_rejects_network_and_full_documents(html, needle):
    assert needle in (artifact_html_problem(html) or "")
