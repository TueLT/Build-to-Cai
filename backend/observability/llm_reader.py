"""Số liệu lời gọi LLM, token, chi phí và điểm phản hồi đọc từ LangSmith cho tab Trace của màn Quản trị (Spec 062).

- Chỉ **số đo**: số lời gọi, lỗi, token, chi phí, thời lượng, điểm. `extra` của span chỉ được đọc để lấy tên model rồi bỏ;
  không đọc và không trả inputs/outputs.
- Không lưu gì ở Postgres hay file cục bộ (Spec 038 §6). Kết quả chỉ được cache ngắn trong bộ nhớ ở `AdminServices`.
- Các hàm `aggregate_*` thuần (không gọi mạng) để test bằng dữ liệu giả; `fetch_*` là phần gọi LangSmith.
"""

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from typing import Any

from langsmith.utils import LangSmithAuthError, LangSmithConnectionError

from observability.ids import utc
from runtime_config import TracingSettings

logger = logging.getLogger(__name__)

# Đọc song song TRACE_WINDOWS đoạn thời gian, mỗi đoạn tối đa TRACE_WINDOW_MAX run; vượt thì cắt và báo `truncated`.
LLM_SELECT = ["id", "name", "start_time", "end_time", "error", "extra", "prompt_tokens", "completion_tokens", "total_tokens",
              "prompt_cost", "completion_cost", "total_cost"]
FEEDBACK_SELECT = ["id", "start_time", "feedback_stats"]
TRACE_WINDOWS = 8
TRACE_WINDOW_MAX = 700
# LangSmith giới hạn tốc độ /runs/query: 8 luồng song song bị 429, 4 luồng chạy ổn (đo 14 ngày, 526 trace: 2,4 giây so với 21 giây tuần tự).
TRACE_WORKERS = 4
TRACE_LIST_MAX = TRACE_WINDOWS * TRACE_WINDOW_MAX
MAX_RUNS = TRACE_LIST_MAX
TRACE_LIST_SELECT = ["id", "name", "start_time", "end_time", "error", "total_tokens", "total_cost"]
COST_SELECT = ["id", "start_time", "error", "prompt_tokens", "completion_tokens", "total_tokens", "total_cost"]
UNKNOWN_MODEL = "—"


def _client(settings: TracingSettings) -> Any:
    from observability.langsmith_export import build_client

    return build_client(settings)


@dataclass(frozen=True)
class TraceRead:
    runs: list[Any]
    truncated: bool


def _read_windows(settings: TracingSettings, since: datetime, until: datetime, select: list[str], **query: Any) -> TraceRead:
    """Đọc run của project trong [since, until], mới nhất trước, không tải inputs/outputs.

    Chia khoảng thời gian thành TRACE_WINDOWS đoạn đọc song song (mỗi đoạn tự phân trang), nên thời gian không tỷ lệ với
    tổng số run. Mỗi đoạn tối đa TRACE_WINDOW_MAX; đoạn nào chạm trần thì `truncated`. Không truyền `limit` (SDK dùng nó làm
    cỡ trang, API chỉ nhận tối đa 100). Nếu LangSmith từ chối (429 giới hạn tốc độ hay lỗi API, không phải lỗi mạng/khóa) thì quay
    lại quét tuần tự cả khoảng một lần."""
    since, until = utc(since), utc(until)
    client = _client(settings)
    try:
        project_id = client.read_project(project_name=settings.project).id
        edges = [since + (until - since) * index / TRACE_WINDOWS for index in range(TRACE_WINDOWS + 1)]

        def read(window: tuple[datetime, datetime]) -> list[Any]:
            return list(islice(client.list_runs(project_id=project_id, start_time=window[0], end_time=window[1], select=select, **query),
                               TRACE_WINDOW_MAX + 1))
        try:
            with ThreadPoolExecutor(max_workers=TRACE_WORKERS) as pool:
                parts = list(pool.map(read, list(zip(edges, edges[1:]))))
        except (LangSmithConnectionError, LangSmithAuthError):
            raise
        except Exception:  # 429 hay API từ chối lọc theo đoạn: quét tuần tự cả khoảng một lần
            logger.warning("đọc song song theo đoạn thời gian lỗi, quay lại quét tuần tự")
            runs = list(islice(client.list_runs(project_id=project_id, start_time=since, select=select, **query), TRACE_LIST_MAX + 1))
            return TraceRead(_newest_first(runs[:TRACE_LIST_MAX], since), len(runs) > TRACE_LIST_MAX)
        seen: dict[str, Any] = {}
        for part in parts:
            for run in part[:TRACE_WINDOW_MAX]:
                seen.setdefault(str(getattr(run, "id", "")), run)
        return TraceRead(_newest_first(list(seen.values()), since), any(len(part) > TRACE_WINDOW_MAX for part in parts))
    finally:
        cleanup = getattr(client, "cleanup", None)
        if callable(cleanup):
            cleanup()


def _newest_first(runs: list[Any], fallback: datetime) -> list[Any]:
    return sorted(runs, key=lambda run: utc(run.start_time) if isinstance(getattr(run, "start_time", None), datetime) else fallback, reverse=True)


def fetch_root_traces(settings: TracingSettings, since: datetime, until: datetime) -> TraceRead:
    """Mọi trace gốc trong khoảng (chỉ số đo)."""
    return _read_windows(settings, since, until, TRACE_LIST_SELECT, is_root=True)


def fetch_llm_runs(settings: TracingSettings, since: datetime, until: datetime) -> TraceRead:
    """Các lời gọi model (run_type=llm) trong khoảng."""
    return _read_windows(settings, since, until, LLM_SELECT, run_type="llm")


def fetch_cost_runs(settings: TracingSettings, since: datetime, until: datetime) -> TraceRead:
    """Các trace gốc trong khoảng, chỉ lấy token và chi phí (LangSmith cộng dồn từ các lời gọi model lên trace gốc): nhẹ hơn nhiều
    so với đọc từng lời gọi model, dùng cho tab Chi phí & Token khi không nhóm theo model."""
    return _read_windows(settings, since, until, COST_SELECT, is_root=True)


def fetch_feedback_runs(settings: TracingSettings, since: datetime, until: datetime) -> TraceRead:
    """Các trace gốc trong khoảng, chỉ lấy `feedback_stats`."""
    return _read_windows(settings, since, until, FEEDBACK_SELECT, is_root=True)


def model_of(run: Any) -> str:
    """Tên model từ metadata/invocation_params của span; không có thì `—`. Phần còn lại của `extra` bị bỏ."""
    extra = getattr(run, "extra", None) or {}
    metadata = extra.get("metadata") or {}
    params = extra.get("invocation_params") or {}
    for value in (metadata.get("ls_model_name"), params.get("model"), params.get("model_name"), metadata.get("model")):
        if isinstance(value, str) and value:
            return value[:120]
    return UNKNOWN_MODEL


def _percentile(values: list[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(int(q * len(ordered) + 0.999999) - 1, 0))]


def _number(value: Any) -> float:
    try:
        return float(value) if value is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def aggregate_llm(raw: Sequence[Any], since: datetime, bucket_hours: int, count: int, group_by: str) -> list[dict[str, Any]]:
    """Gom lời gọi model theo khoảng thời gian; `group_by=model` tách mỗi model một chuỗi (đông nhất trước, tối đa 8)."""
    since = utc(since)
    width = bucket_hours * 3600
    series: dict[str, dict[str, Any]] = {}
    for run in raw[:MAX_RUNS]:
        start = getattr(run, "start_time", None)
        if not isinstance(start, datetime):
            continue
        index = int((utc(start) - since).total_seconds() // width)
        if not 0 <= index < count:
            continue
        key = model_of(run) if group_by == "model" else "all"
        item = series.setdefault(key, {"calls": [0] * count, "errors": [0] * count, "prompt_tokens": [0] * count,
                                        "completion_tokens": [0] * count, "cost_usd": [0.0] * count,
                                        "durations": [[] for _ in range(count)]})
        item["calls"][index] += 1
        item["errors"][index] += bool(getattr(run, "error", None))
        item["prompt_tokens"][index] += int(_number(getattr(run, "prompt_tokens", 0)))
        item["completion_tokens"][index] += int(_number(getattr(run, "completion_tokens", 0)))
        item["cost_usd"][index] += _number(getattr(run, "total_cost", 0))
        end = getattr(run, "end_time", None)
        if isinstance(end, datetime):
            item["durations"][index].append(max(int((utc(end) - utc(start)).total_seconds() * 1000), 0))
    if not series:
        series["all" if group_by == "none" else UNKNOWN_MODEL] = {
            "calls": [0] * count, "errors": [0] * count, "prompt_tokens": [0] * count, "completion_tokens": [0] * count,
            "cost_usd": [0.0] * count, "durations": [[] for _ in range(count)]}
    ranked = sorted(series.items(), key=lambda kv: -sum(kv[1]["calls"]))[:8]
    return [{"key": key, "calls": item["calls"], "errors": item["errors"], "prompt_tokens": item["prompt_tokens"],
             "completion_tokens": item["completion_tokens"], "cost_usd": [round(value, 6) for value in item["cost_usd"]],
             "p50_ms": [_percentile(values, 0.5) for values in item["durations"]],
             "p99_ms": [_percentile(values, 0.99) for values in item["durations"]]} for key, item in ranked]


def aggregate_cost(raw: Sequence[Any], since: datetime, bucket_hours: int, count: int, group_by: str = "none") -> list[dict[str, Any]]:
    """Token và chi phí theo khoảng thời gian từ các trace gốc (một chuỗi `all`). `calls` là số trace, không phải số lời gọi model.
    Trace chỉ có tổng token (không tách vào/ra) thì phần chưa tách tính vào token đầu vào."""
    since = utc(since)
    width = bucket_hours * 3600
    item = {"calls": [0] * count, "errors": [0] * count, "prompt_tokens": [0] * count, "completion_tokens": [0] * count,
            "cost_usd": [0.0] * count}
    for run in raw[:MAX_RUNS]:
        start = getattr(run, "start_time", None)
        if not isinstance(start, datetime):
            continue
        index = int((utc(start) - since).total_seconds() // width)
        if not 0 <= index < count:
            continue
        prompt = int(_number(getattr(run, "prompt_tokens", 0)))
        completion = int(_number(getattr(run, "completion_tokens", 0)))
        unsplit = max(int(_number(getattr(run, "total_tokens", 0))) - prompt - completion, 0)
        item["calls"][index] += 1
        item["errors"][index] += bool(getattr(run, "error", None))
        item["prompt_tokens"][index] += prompt + unsplit
        item["completion_tokens"][index] += completion
        item["cost_usd"][index] += _number(getattr(run, "total_cost", 0))
    return [{"key": "all", "calls": item["calls"], "errors": item["errors"], "prompt_tokens": item["prompt_tokens"],
             "completion_tokens": item["completion_tokens"], "cost_usd": [round(value, 6) for value in item["cost_usd"]],
             "p50_ms": [None] * count, "p99_ms": [None] * count}]


def aggregate_feedback(raw: Sequence[Any], since: datetime, bucket_hours: int, count: int) -> list[dict[str, Any]]:
    """Điểm phản hồi theo khoảng thời gian, mỗi khóa (key) một chuỗi: số lượt chấm và điểm trung bình có trọng số."""
    since = utc(since)
    width = bucket_hours * 3600
    totals: dict[str, dict[str, list[float]]] = {}
    for run in raw[:MAX_RUNS]:
        stats = getattr(run, "feedback_stats", None)
        start = getattr(run, "start_time", None)
        if not isinstance(stats, dict) or not isinstance(start, datetime):
            continue
        index = int((utc(start) - since).total_seconds() // width)
        if not 0 <= index < count:
            continue
        for key, stat in stats.items():
            if not isinstance(stat, dict):
                continue
            n, avg = _number(stat.get("n")), stat.get("avg")
            item = totals.setdefault(str(key)[:120], {"n": [0.0] * count, "sum": [0.0] * count, "scored": [0.0] * count})
            item["n"][index] += n
            if avg is not None and n:
                item["sum"][index] += _number(avg) * n
                item["scored"][index] += n
    ranked = sorted(totals.items(), key=lambda kv: -sum(kv[1]["n"]))[:8]
    return [{"key": key, "count": [int(value) for value in item["n"]],
             "avg": [round(item["sum"][i] / item["scored"][i], 4) if item["scored"][i] else None for i in range(count)]}
            for key, item in ranked]


Fetcher = Callable[[TracingSettings, datetime], list[Any]]
