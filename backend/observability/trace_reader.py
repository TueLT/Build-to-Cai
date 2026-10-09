"""Đọc cây span của một run từ LangSmith cho màn Quản trị (Spec 062).

- Chỉ **cấu trúc**: tên bước, loại, trạng thái, thời lượng, token, mã lỗi. Không đọc và không trả input, output,
  metadata hay extra của span (`select` chỉ xin các trường dưới đây), nên nội dung hội thoại và kết quả tool
  không đi qua route này.
- Không lưu gì ở Postgres hay file cục bộ (Spec 038 §6): đọc từ LangSmith rồi trả về, không cache.
- Hàm `normalize_trace` thuần (không gọi mạng) để test bằng span giả; `fetch_trace_runs` là phần gọi LangSmith.
"""

from collections.abc import Sequence
from itertools import islice
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from observability.ids import utc
from runtime_config import TracingSettings

# Trần số span mỗi lần; vượt thì cắt và đánh dấu `truncated`.
MAX_SPANS = 500
# Chỉ xin các trường cần cho cấu trúc, tuyệt đối không xin inputs/outputs/extra.
SELECT_FIELDS = ["id", "trace_id", "parent_run_id", "name", "run_type", "start_time", "end_time", "error",
                 "total_tokens"]
ERROR_CODE_MAX = 80


@dataclass(frozen=True)
class TraceSpan:
    span_id: str
    parent_span_id: str | None
    depth: int
    name: str
    kind: str
    status: str
    offset_ms: int
    duration_ms: int
    tokens: int | None
    error_code: str | None


@dataclass(frozen=True)
class TraceTree:
    spans: list[TraceSpan]
    total_ms: int
    total_tokens: int
    truncated: bool


def fetch_trace_runs(settings: TracingSettings, trace_id: str) -> list[Any]:
    """Các span của một trace theo `trace_id`, tối đa MAX_SPANS + 1 (để biết có bị cắt)."""
    from observability.langsmith_export import build_client

    client = build_client(settings)
    try:
        # Không truyền `limit` cho SDK: nó gửi nguyên giá trị làm cỡ trang, mà API `/runs/query` chỉ nhận tối đa 100 mỗi
        # trang (vượt thì trả lỗi 4xx). SDK tự phân trang theo cursor; ta tự cắt ở MAX_SPANS + 1 để biết có bị cắt.
        runs = client.list_runs(project_name=settings.project, trace_id=trace_id, select=SELECT_FIELDS)
        return list(islice(runs, MAX_SPANS + 1))
    finally:
        cleanup = getattr(client, "cleanup", None)
        if callable(cleanup):
            cleanup()


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _error_code(error: Any) -> str | None:
    """Chỉ phần đầu của lỗi (trước dấu `:` hoặc xuống dòng): message đầy đủ có thể mang chữ do model sinh."""
    if not error:
        return None
    head = str(error).strip().splitlines()[0].split(":", 1)[0].strip()
    return (head or "error")[:ERROR_CODE_MAX]


def _kind(name: str, run_type: str, parent_name: str | None) -> str:
    if name.startswith("delegation:"):
        return "assignment"
    if name == "human.wait":
        return "wait"
    if run_type == "llm":
        return "model"
    if run_type == "tool":
        return "tool"
    if run_type == "chain" and (parent_name is None or parent_name.startswith("delegation:")):
        return "agent"
    return "step"


def _moment(value: Any) -> datetime | None:
    return utc(value) if isinstance(value, datetime) else None


def normalize_trace(raw_runs: Sequence[Any], root_span_id: str, *, now: datetime | None = None) -> TraceTree | None:
    """Cây con bắt đầu tại span `root_span_id` (với run gốc là cả trace; với run con là nhánh của nó), theo thứ tự
    thời gian, dạng danh sách phẳng kèm `depth`. None khi không có span đó."""
    now = utc(now or datetime.now(timezone.utc))
    truncated = len(raw_runs) > MAX_SPANS
    runs = {str(item.id): item for item in raw_runs[:MAX_SPANS]}
    children: dict[str, list[str]] = {}
    for span_id, item in runs.items():
        parent = _text(getattr(item, "parent_run_id", None))
        if parent in runs:
            children.setdefault(parent, []).append(span_id)
    if root_span_id not in runs:
        return None
    start_of = {span_id: _moment(getattr(item, "start_time", None)) or now for span_id, item in runs.items()}
    origin = start_of[root_span_id]
    spans: list[TraceSpan] = []

    def walk(span_id: str, depth: int, parent_name: str | None) -> None:
        item = runs[span_id]
        name = str(getattr(item, "name", "") or "")
        run_type = str(getattr(item, "run_type", "") or "")
        kind = _kind(name, run_type, parent_name)
        end = _moment(getattr(item, "end_time", None))
        error = _error_code(getattr(item, "error", None))
        status = "error" if error else ("ok" if end else ("wait" if kind == "wait" else "running"))
        start = start_of[span_id]
        tokens = getattr(item, "total_tokens", None) if kind == "model" else None
        spans.append(TraceSpan(
            span_id=span_id, parent_span_id=_text(getattr(item, "parent_run_id", None)) if depth else None,
            depth=depth, name=name[:120], kind=kind, status=status,
            offset_ms=max(int((start - origin).total_seconds() * 1000), 0),
            duration_ms=max(int(((end or now) - start).total_seconds() * 1000), 0),
            tokens=int(tokens) if isinstance(tokens, int) else None, error_code=error))
        for child in sorted(children.get(span_id, []), key=lambda key: start_of[key]):
            walk(child, depth + 1, name)

    walk(root_span_id, 0, None)
    total_ms = max((span.offset_ms + span.duration_ms for span in spans), default=0)
    total_tokens = sum(span.tokens or 0 for span in spans)
    return TraceTree(spans=spans, total_ms=total_ms, total_tokens=total_tokens, truncated=truncated)
