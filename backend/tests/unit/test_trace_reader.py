"""Chuẩn hóa span LangSmith → cây bước của màn Quản trị (Spec 062): thuần, không gọi mạng."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from observability import langsmith_export
from observability.trace_reader import MAX_SPANS, fetch_trace_runs, normalize_trace

T0 = datetime(2026, 10, 7, 9, 0, 0, tzinfo=timezone.utc)


def span(span_id, parent, name, run_type, start, end, **extra):
    return SimpleNamespace(id=span_id, parent_run_id=parent, name=name, run_type=run_type,
                           start_time=T0 + timedelta(milliseconds=start),
                           end_time=None if end is None else T0 + timedelta(milliseconds=end),
                           error=extra.get("error"), total_tokens=extra.get("tokens"))


def test_tree_order_depth_kinds_and_offsets():
    raw = [span("c", "a", "tool:fleet", "tool", 300, 900), span("a", None, "A01", "chain", 0, 1000),
           span("b", "a", "openai.responses", "llm", 0, 300, tokens=50),
           span("d", "a", "delegation:x1", "chain", 900, 1000), span("e", "d", "A02", "chain", 910, 990)]
    tree = normalize_trace(raw, "a")
    assert [(s.span_id, s.depth, s.kind, s.offset_ms, s.duration_ms) for s in tree.spans] == [
        ("a", 0, "agent", 0, 1000), ("b", 1, "model", 0, 300), ("c", 1, "tool", 300, 600),
        ("d", 1, "assignment", 900, 100), ("e", 2, "agent", 910, 80)]
    assert tree.total_ms == 1000 and tree.total_tokens == 50 and not tree.truncated


def test_child_run_shows_only_its_branch_and_missing_root_is_none():
    raw = [span("a", None, "A01", "chain", 0, 1000), span("d", "a", "delegation:x1", "chain", 100, 900),
           span("e", "d", "A02", "chain", 110, 890), span("f", "e", "tool:t", "tool", 200, 300)]
    tree = normalize_trace(raw, "e")
    assert [(s.span_id, s.depth) for s in tree.spans] == [("e", 0), ("f", 1)] and tree.spans[0].offset_ms == 0
    assert normalize_trace(raw, "khong-co") is None and normalize_trace([], "a") is None


def test_status_error_running_wait_and_error_code_is_prefix_only():
    now = T0 + timedelta(seconds=10)
    raw = [span("a", None, "A01", "chain", 0, None), span("b", "a", "human.wait", "chain", 100, None),
           span("c", "a", "tool:x", "tool", 200, 400, error="ToolTimeout: dài dòng\nchi tiết")]
    spans = {s.span_id: s for s in normalize_trace(raw, "a", now=now).spans}
    assert (spans["a"].status, spans["b"].status, spans["c"].status) == ("running", "wait", "error")
    assert spans["c"].error_code == "ToolTimeout" and spans["a"].duration_ms == 10_000


def test_truncates_over_limit():
    raw = [span("root", None, "A01", "chain", 0, 1000)] + [
        span(f"s{i}", "root", "tool:t", "tool", i, i + 1) for i in range(MAX_SPANS + 5)]
    tree = normalize_trace(raw, "root")
    assert tree.truncated and len(tree.spans) == MAX_SPANS


def test_fetch_does_not_send_limit_as_page_size_and_cuts_locally(monkeypatch):
    """SDK gửi `limit` làm cỡ trang; API runs/query chỉ nhận tối đa 100 → không được truyền limit, tự cắt ở MAX_SPANS + 1."""
    seen = {}

    class FakeClient:
        def list_runs(self, **kwargs):
            seen.update(kwargs)
            return iter(range(MAX_SPANS * 2))

    monkeypatch.setattr(langsmith_export, "build_client", lambda settings: FakeClient())
    settings = SimpleNamespace(project="cai-local")
    runs = fetch_trace_runs(settings, "trace-1")
    assert "limit" not in seen and seen["trace_id"] == "trace-1" and seen["project_name"] == "cai-local"
    assert len(runs) == MAX_SPANS + 1
