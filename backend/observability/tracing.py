"""Tracing của cây run (Spec 038): span cAI → exporter (LangSmith ở Spec này), không phụ thuộc SDK cụ thể.

Một cây run là **một trace**; span gốc là run gốc (`trace_id_for(root_run_id)`). Run con nằm dưới span giao việc
(`delegation:<key>`) của run cha dù chạy ở process khác hoặc sau một lượt chờ người: vị trí (`dotted_order`) của span
run/giao việc tính tất định từ dòng `runs`/`assignments` (`TraceLineagePort`: thời điểm tạo + id), nên process nào
cũng tạo/đóng đúng span đó mà không cần lưu ngữ cảnh trace ở đâu.

Cây span:

    <agent gốc> (chain, = trace)
      ├─ start | resume:approval | resume:reply | resume:paused | resume:provider_backoff | resume:children | resume
      │    ├─ openai.responses (llm: model, input, output, token usage, tóm tắt suy nghĩ; mỗi lần thử một span)
      │    │    └─ tool:sandbox_run (tool: code + output rút gọn; backend hosted)
      │    ├─ model.attempt / sandbox.attempt (lần thử lỗi tạm thời: status, mã lỗi, Retry-After, chờ — Spec 051)
      │    ├─ model.rate_wait (chờ chỗ trong bucket TPM dùng chung — Spec 051)
      │    ├─ provider.wait (run chờ provider ngoài lượt: retry_at — Spec 051)
      │    ├─ tool:<tool_id> (tool: args + kết quả như harness đã cắt)
      │    │    ├─ openai.responses (llm: rerank passage của knowledge_search, khi bật)
      │    │    └─ retrieval.rank (chain: hạng vector/từ khóa, RRF, điểm rerank từng passage)
      │    ├─ effect:<tool_id> (tool: tool ghi của effect đã duyệt)
      │    └─ human.wait (lượt dừng chờ người: wait_reason, câu hỏi, proposal; `paused` = tạm dừng, Spec 045)
      ├─ approval.classifier (chain: đầu vào/kết luận của bộ duyệt tự động — Spec 054 §7; `run_step`)
      │    └─ openai.responses (llm)
      └─ delegation:<delegation_key> (chain)
           └─ <agent con> (chain) …

Hook mỏng, không sửa graph/orchestrator: runner bọc graph đã compile (`wrap_graph`), client OpenAI của ModelPort
(`wrap_openai`), port tool (`wrap_tool_port`) và lời gọi tool ghi của effect (`wrap_effect_call`). Tracer tắt
(`NOOP_TRACER`) trả nguyên đối tượng nên không đổi hành vi.

Cô lập lỗi: mọi bước tracing bắt lỗi rồi log (giới hạn nhịp log), không bao giờ làm hỏng hay chặn run. Span đi qua
hàng đợi có trần (`QUEUE_MAX_SPANS`); đầy thì bỏ span và đếm, không chờ. Một thread nền gom lô và gọi exporter; lỗi
exporter chỉ log. Đổi sang OpenTelemetry/Langfuse tự host = thay `SpanExporter` (một module), giữ nguyên hook.

Không lưu trace ở Postgres hay file cục bộ: chi tiết prompt/response/payload chỉ đi tới exporter (Spec 038 §6).
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, is_dataclass, replace
from datetime import datetime, timezone
from typing import Any, Literal, Protocol

from observability.ids import delegation_span_id, dotted_segment, run_span_id, utc
from observability.masking import Masker

logger = logging.getLogger("cai.tracing")

RunType = Literal["chain", "llm", "tool"]
# Trần hàng đợi span chờ gửi, số span mỗi lô và nhịp gửi. Không cấu hình (giới hạn an toàn của exporter).
QUEUE_MAX_SPANS = 2000
BATCH_MAX_SPANS = 100
FLUSH_INTERVAL_SECONDS = 1.0
# Log lỗi tracing tối đa một lần mỗi khoảng này cho mỗi loại lỗi (tránh ngập log khi exporter lỗi kéo dài).
WARN_INTERVAL_SECONDS = 60.0
LINEAGE_CACHE_MAX = 10_000
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})


@dataclass
class Span:
    """Một span cAI (định dạng trung lập; exporter chuyển sang định dạng của backend)."""

    id: uuid.UUID
    trace_id: uuid.UUID
    parent_id: uuid.UUID | None
    dotted_order: str
    name: str
    run_type: RunType
    start_time: datetime
    end_time: datetime | None = None
    inputs: dict[str, Any] | None = None
    outputs: dict[str, Any] | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)


SpanOp = tuple[Literal["post", "patch"], Span]


class SpanExporter(Protocol):
    """Gửi một lô span. `post`: span mới (có thể đã kèm end_time); `patch`: đóng/cập nhật span đã gửi."""

    def export(self, posts: Sequence[Span], patches: Sequence[Span]) -> None: ...

    def close(self) -> None: ...


# --- Vị trí của run trong trace (dòng runs/assignments) ---


@dataclass(frozen=True)
class RunLineage:
    """Một run trong chuỗi từ run gốc tới run cần vẽ. `assignment_*`: assignment đã tạo ra run (None ở run gốc)."""

    run_id: str
    org_id: str
    agent_id: str
    created_at: datetime
    parent_run_id: str | None = None
    conversation_id: str | None = None
    request_id: str | None = None
    config_version: str | None = None
    assignment_id: str | None = None
    assignment_created_at: datetime | None = None
    delegation_key: str | None = None
    # Run gốc: thời gian request chờ trong hàng tới lúc worker claim (ms); None ở run con/không có request.
    queue_wait_ms: int | None = None


class TraceLineagePort(Protocol):
    def chain(self, run_id: str) -> list[RunLineage]:
        """Chuỗi run gốc → … → `run_id` (run gốc đầu tiên). Rỗng khi không tìm thấy."""
        ...


@dataclass(frozen=True)
class _Anchor:
    id: uuid.UUID
    dotted_order: str
    start_time: datetime
    parent_id: uuid.UUID | None


@dataclass(frozen=True)
class RunPosition:
    trace_id: uuid.UUID
    run: _Anchor
    delegation: _Anchor | None
    lineage: RunLineage
    root_run_id: str
    metadata: dict[str, Any]


def _position(chain: list[RunLineage], environment: str) -> RunPosition:
    root = chain[0]
    trace_id = run_span_id(root.run_id)
    anchor = _Anchor(trace_id, dotted_segment(root.created_at, trace_id), utc(root.created_at), None)
    delegation: _Anchor | None = None
    for item in chain[1:]:
        delegation = None
        parent = anchor
        if item.assignment_id is not None:
            started = max(utc(item.assignment_created_at or item.created_at), parent.start_time)
            span_id = delegation_span_id(item.assignment_id)
            delegation = _Anchor(span_id, f"{parent.dotted_order}.{dotted_segment(started, span_id)}", started,
                                 parent.id)
            parent = delegation
        started = max(utc(item.created_at), parent.start_time)
        span_id = run_span_id(item.run_id)
        anchor = _Anchor(span_id, f"{parent.dotted_order}.{dotted_segment(started, span_id)}", started, parent.id)
    run = chain[-1]
    conversation = run.conversation_id or root.conversation_id
    metadata = {key: value for key, value in {
        "cai_env": environment, "org_id": run.org_id, "agent_ref": run.agent_id, "run_id": run.run_id,
        "root_run_id": root.run_id, "parent_run_id": run.parent_run_id, "conversation_id": conversation,
        # LangSmith gom trace thành thread theo metadata `thread_id`/`session_id` (docs.langchain.com/langsmith/threads).
        "thread_id": conversation, "request_id": root.request_id, "config_version": run.config_version,
        "assignment_id": run.assignment_id, "delegation_key": run.delegation_key,
    }.items() if value is not None}
    return RunPosition(trace_id, anchor, delegation, run, root.run_id, metadata)


# --- Chuyển dữ liệu sang JSON ---


def jsonable(value: Any, depth: int = 0) -> Any:
    if depth > 30:
        return "[quá sâu]"
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "model_dump") and callable(value.model_dump):
        try:
            return value.model_dump(mode="json")
        except Exception:  # noqa: BLE001 — model_dump của SDK có thể không nhận mode
            return jsonable(value.model_dump(), depth + 1)
    if is_dataclass(value) and not isinstance(value, type):
        return jsonable(asdict(value), depth + 1)
    if isinstance(value, Mapping):
        return {str(key): jsonable(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(jsonable(item, depth + 1) for item in value)
    if isinstance(value, (list, tuple)):
        return [jsonable(item, depth + 1) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return str(value)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


_CURRENT: ContextVar[Span | None] = ContextVar("cai_trace_span", default=None)


def current_span() -> Span | None:
    return _CURRENT.get()


@contextmanager
def use_span(span: Span | None) -> Iterator[None]:
    """Đặt span hiện hành trong khối (span con mở bên trong nằm dưới nó)."""
    token = _CURRENT.set(span)
    try:
        yield
    finally:
        _CURRENT.reset(token)


class _RateLimitedWarnings:
    def __init__(self) -> None:
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def warn(self, what: str, *, exc_info: bool = True) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._last.get(what, -WARN_INTERVAL_SECONDS) < WARN_INTERVAL_SECONDS:
                return
            self._last[what] = now
        logger.warning("tracing: %s (bỏ qua, run không bị ảnh hưởng)", what, exc_info=exc_info)


class NoopTracer:
    """Tracing tắt: mọi hook trả nguyên đối tượng, không tạo span, không gửi gì."""

    enabled = False

    def wrap_graph(self, graph: Any, *, metadata: Mapping[str, Any] | None = None) -> Any:
        return graph

    def wrap_openai(self, client: Any) -> Any:
        return client

    def wrap_tool_port(self, port: Any, *, tool_id: str | None = None) -> Any:
        return port

    def wrap_effect_call(self, call: Callable[[Any], Any]) -> Callable[[Any], Any]:
        return call

    def record_step(self, name: str, inputs: Mapping[str, Any], outputs: Mapping[str, Any], *,
                    started_at: datetime | None = None, error: str | None = None) -> None:
        return None

    @contextmanager
    def run_step(self, run_id: str, name: str, inputs: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
        yield {}

    def flush(self, timeout: float = 5.0) -> bool:
        return True

    def shutdown(self, timeout: float = 5.0) -> None:
        return None


NOOP_TRACER = NoopTracer()


class Tracer:
    """Tracing bật. `exporter` gửi span (nền); `lineage` cho vị trí tất định của run/giao việc."""

    enabled = True

    def __init__(self, *, exporter: SpanExporter, lineage: TraceLineagePort, environment: str,
                 masker: Masker | None = None, queue_max: int = QUEUE_MAX_SPANS, background: bool = True) -> None:
        self._exporter = exporter
        self._lineage = lineage
        self._environment = environment
        self._mask = masker or Masker()
        self._queue: queue.Queue[SpanOp] = queue.Queue(maxsize=queue_max)
        self._positions: dict[str, RunPosition] = {}
        self._positions_lock = threading.Lock()
        self._warnings = _RateLimitedWarnings()
        self.dropped = 0
        self._stopping = threading.Event()
        self._idle = threading.Condition()
        self._pending = 0
        self._thread: threading.Thread | None = None
        if background:
            self._thread = threading.Thread(target=self._drain_loop, name="cai-tracing-export", daemon=True)
            self._thread.start()

    # --- Hook ---

    def wrap_graph(self, graph: Any, *, metadata: Mapping[str, Any] | None = None) -> Any:
        return TracedGraph(graph, self, dict(metadata or {}))

    def wrap_openai(self, client: Any) -> Any:
        return TracedOpenAI(client, self)

    def wrap_tool_port(self, port: Any, *, tool_id: str | Callable[[Any], str] | None = None) -> Any:
        """`tool_id`: port built-in có method `run` (`sandbox_run` backend docker; `files_list`/`files_read`/`files_save`
        dùng chung một port nên `tool_id` là hàm của đối số đầu, Spec 063) → span `tool:<tool_id>`."""
        return port if port is None else TracedToolPort(port, self, tool_id=tool_id)

    def wrap_effect_call(self, call: Callable[[Any], Any]) -> Callable[[Any], Any]:
        def traced(request: Any) -> Any:
            tool_id = str(getattr(request, "tool_id", "") or "")
            span = self.start_child(f"effect:{tool_id}", "tool", inputs={
                "tool_id": tool_id, "args": jsonable(getattr(request, "args", None)),
                "effect_key": getattr(request, "effect_key", None)})
            try:
                result = call(request)
            except Exception as exc:
                self.end(span, error=exc)
                raise
            self.end(span, outputs={"result": jsonable(result)})
            return result

        return traced

    def record_step(self, name: str, inputs: Mapping[str, Any], outputs: Mapping[str, Any], *,
                    started_at: datetime | None = None, error: str | None = None) -> None:
        """Một bước đã xong bên trong span hiện hành (ví dụ xếp hạng truy xuất dưới `tool:knowledge_search`): span con
        `chain` mở và đóng ngay; ngoài một lượt run (không có span cha) thì bỏ qua. `started_at`: bước có thời lượng
        (span bắt đầu từ lúc bước bắt đầu, ví dụ `context:build`, `sandbox:exec`); `error`: bước lỗi."""
        self.end(self.start_child(name, "chain", inputs=inputs, started_at=started_at), outputs=outputs, error=error)

    @contextmanager
    def run_step(self, run_id: str, name: str, inputs: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
        """Bước của platform chạy ngoài lượt graph nhưng thuộc run (ví dụ bộ duyệt tự động, Spec 054 §7): span `chain`
        dưới span run, là span hiện hành trong khối (lời gọi model bên trong thành span con). Caller ghi kết quả vào
        dict được yield. Không định vị được run → không có span, khối vẫn chạy."""
        position = self.safely("định vị run cho bước", lambda: self.position(run_id))
        span = (self.safely(f"mở span {name}", lambda: self.open_segment(position, name, inputs, {}))
                if position is not None else None)
        outputs: dict[str, Any] = {}
        with use_span(span):
            try:
                yield outputs
            except Exception as exc:
                self.end(span, error=exc)
                raise
        self.end(span, outputs=outputs)

    # --- Span trong cùng process ---

    def safely(self, what: str, step: Callable[[], Any], default: Any = None) -> Any:
        try:
            return step()
        except Exception:  # noqa: BLE001 — tracing không bao giờ làm hỏng run
            self._warnings.warn(what)
            return default

    def start_child(self, name: str, run_type: RunType, *, inputs: Mapping[str, Any] | None = None,
                    metadata: Mapping[str, Any] | None = None, parent: Span | None = None,
                    started_at: datetime | None = None) -> Span | None:
        """Span con của span hiện hành (hoặc `parent`); None khi không có span cha (ngoài một lượt run).
        `started_at`: thời điểm bắt đầu đã qua (mặc định: bây giờ)."""

        def start() -> Span | None:
            owner = parent or current_span()
            if owner is None:
                return None
            started = max(started_at or _now(), owner.start_time)
            span_id = uuid.uuid4()
            return Span(id=span_id, trace_id=owner.trace_id, parent_id=owner.id,
                        dotted_order=f"{owner.dotted_order}.{dotted_segment(started, span_id)}", name=name,
                        run_type=run_type, start_time=started, inputs=dict(inputs or {}),
                        metadata={**owner.metadata, **dict(metadata or {})}, tags=list(owner.tags))

        return self.safely(f"mở span {name}", start)

    def end(self, span: Span | None, *, outputs: Mapping[str, Any] | None = None,
            error: BaseException | str | None = None, metadata: Mapping[str, Any] | None = None) -> None:
        """Đóng span tạo trong process này và gửi một lần (post đã có end_time)."""
        if span is None:
            return

        def close() -> None:
            span.end_time = max(_now(), span.start_time)
            if outputs is not None:
                span.outputs = dict(outputs)
            if error is not None:
                span.error = error if isinstance(error, str) else _error_text(error)
            if metadata:
                span.metadata.update(metadata)
            self._enqueue("post", span)

        self.safely(f"đóng span {span.name}", close)

    # --- Run và lượt graph (dùng cho TracedGraph) ---

    def position(self, run_id: str) -> RunPosition | None:
        with self._positions_lock:
            cached = self._positions.get(run_id)
        if cached is not None:
            return cached
        chain = self._lineage.chain(run_id)
        if not chain:
            return None
        found = _position(chain, self._environment)
        with self._positions_lock:
            if len(self._positions) >= LINEAGE_CACHE_MAX:
                self._positions.clear()
            self._positions[run_id] = found
        return found

    def _anchor_span(self, position: RunPosition, anchor: _Anchor, name: str, extra: Mapping[str, Any],
                     **fields: Any) -> Span:
        return Span(id=anchor.id, trace_id=position.trace_id, parent_id=anchor.parent_id,
                    dotted_order=anchor.dotted_order, name=name, run_type="chain", start_time=anchor.start_time,
                    metadata={**position.metadata, **dict(extra)}, tags=self._tags(position), **fields)

    def _tags(self, position: RunPosition) -> list[str]:
        return ["cai", f"env:{self._environment}", f"agent:{position.lineage.agent_id}"]

    def open_run(self, position: RunPosition, *, inputs: Mapping[str, Any], objective: str | None,
                 extra: Mapping[str, Any] = {}) -> None:
        """Run vừa bắt đầu: post span giao việc (run con) rồi span run, chưa có end_time."""
        lineage = position.lineage
        if position.delegation is not None:
            self._enqueue("post", self._anchor_span(
                position, position.delegation, f"delegation:{lineage.delegation_key or lineage.assignment_id}", extra,
                inputs={"assignment_id": lineage.assignment_id, "delegation_key": lineage.delegation_key,
                        "target_agent_id": lineage.agent_id, "objective": objective}))
        self._enqueue("post", self._anchor_span(position, position.run, lineage.agent_id, extra, inputs=dict(inputs)))

    def close_run(self, position: RunPosition, *, outputs: Mapping[str, Any], error: str | None,
                  extra: Mapping[str, Any] = {}) -> None:
        """Run kết thúc (có thể ở process khác lượt bắt đầu): patch span run và span giao việc theo id tất định."""
        ended = _now()
        run = self._anchor_span(position, position.run, position.lineage.agent_id, extra, outputs=dict(outputs),
                                error=error)
        run.end_time = max(ended, run.start_time)
        self._enqueue("patch", run)
        if position.delegation is not None:
            lineage = position.lineage
            delegation = self._anchor_span(
                position, position.delegation, f"delegation:{lineage.delegation_key or lineage.assignment_id}", extra,
                outputs={"status": outputs.get("status"), "summary": (outputs.get("result") or {}).get("summary")},
                error=error)
            delegation.end_time = max(ended, delegation.start_time)
            self._enqueue("patch", delegation)

    def open_segment(self, position: RunPosition, name: str, inputs: Mapping[str, Any],
                     extra_metadata: Mapping[str, Any]) -> Span:
        started = max(_now(), position.run.start_time)
        span_id = uuid.uuid4()
        return Span(id=span_id, trace_id=position.trace_id, parent_id=position.run.id,
                    dotted_order=f"{position.run.dotted_order}.{dotted_segment(started, span_id)}", name=name,
                    run_type="chain", start_time=started, inputs=dict(inputs),
                    metadata={**position.metadata, **dict(extra_metadata)}, tags=self._tags(position))

    # --- Hàng đợi và thread gửi ---

    def _enqueue(self, op: Literal["post", "patch"], span: Span) -> None:
        masked = replace(span, inputs=self._mask(jsonable(span.inputs)) if span.inputs is not None else None,
                         outputs=self._mask(jsonable(span.outputs)) if span.outputs is not None else None,
                         error=self._mask.text(span.error) if span.error else None,
                         metadata=self._mask(jsonable(span.metadata)), tags=list(span.tags))
        with self._idle:
            self._pending += 1
        try:
            self._queue.put_nowait((op, masked))
        except queue.Full:
            with self._idle:
                self._pending -= 1
                self.dropped += 1
            self._warnings.warn(f"hàng đợi trace đầy ({self._queue.maxsize}); đã bỏ {self.dropped} span",
                                exc_info=False)

    def _take_batch(self, block: bool) -> list[SpanOp]:
        batch: list[SpanOp] = []
        try:
            batch.append(self._queue.get(timeout=FLUSH_INTERVAL_SECONDS) if block else self._queue.get_nowait())
        except queue.Empty:
            return batch
        while len(batch) < BATCH_MAX_SPANS:
            try:
                batch.append(self._queue.get_nowait())
            except queue.Empty:
                break
        return batch

    def export_pending(self) -> int:
        """Gửi mọi span đang chờ (đồng bộ, dùng cho test và lúc dừng worker). Trả số span đã lấy khỏi hàng đợi."""
        total = 0
        while True:
            batch = self._take_batch(block=False)
            if not batch:
                return total
            self._export(batch)
            total += len(batch)

    def _export(self, batch: list[SpanOp]) -> None:
        try:
            self._exporter.export([span for op, span in batch if op == "post"],
                                  [span for op, span in batch if op == "patch"])
        except Exception:  # noqa: BLE001 — lỗi gửi trace chỉ log
            self._warnings.warn(f"gửi {len(batch)} span lỗi")
        finally:
            with self._idle:
                self._pending -= len(batch)
                self._idle.notify_all()

    def _drain_loop(self) -> None:
        while not self._stopping.is_set():
            batch = self._take_batch(block=True)
            if batch:
                self._export(batch)

    def flush(self, timeout: float = 5.0) -> bool:
        """Chờ hàng đợi gửi hết (tối đa `timeout` giây). Không có thread nền thì gửi đồng bộ."""
        if self._thread is None:
            self.export_pending()
            return True
        deadline = time.monotonic() + timeout
        with self._idle:
            while self._pending > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._idle.wait(remaining)
        return True

    def shutdown(self, timeout: float = 5.0) -> None:
        self.flush(timeout)
        self._stopping.set()
        self.safely("đóng exporter", self._exporter.close)


AnyTracer = Tracer | NoopTracer


# --- Graph: một span cho mỗi lượt invoke, span run mở/đóng theo trạng thái ---


class TracedGraph:
    """Bọc graph đã compile; Coordinator dùng như graph gốc (`invoke`, `get_state`, …)."""

    def __init__(self, graph: Any, tracer: Tracer, metadata: dict[str, Any]) -> None:
        self._graph = graph
        self._tracer = tracer
        self._metadata = metadata
        self._build_ms: int | None = None

    def note_build(self, duration_ms: int) -> None:
        """Thời gian dựng graph + port của lượt worker này (runner); run gốc bắt đầu bằng graph này ghi vào metadata
        `graph_build_ms` (dựng trước khi run tồn tại nên không thành span con của run)."""
        self._build_ms = duration_ms

    def __getattr__(self, name: str) -> Any:
        return getattr(self._graph, name)

    def invoke(self, graph_input: Any, config: Any = None, **kwargs: Any) -> Any:
        tracer = self._tracer
        opened = tracer.safely("mở lượt run", lambda: self._open(graph_input, config))
        if opened is None:
            return self._graph.invoke(graph_input, config, **kwargs)
        position, segment = opened
        token = _CURRENT.set(segment)
        try:
            result = self._graph.invoke(graph_input, config, **kwargs)
        except BaseException as exc:
            _CURRENT.reset(token)
            # Lỗi lượt: chưa kết luận run (worker có thể thử lại từ checkpoint); chỉ đóng span lượt.
            tracer.end(segment, error=exc)
            raise
        _CURRENT.reset(token)
        tracer.safely("đóng lượt run", lambda: self._close(position, segment, config))
        return result

    def _open(self, graph_input: Any, config: Any) -> tuple[RunPosition, Span] | None:
        run_id = ((config or {}).get("configurable") or {}).get("thread_id")
        if not run_id:
            return None
        position = self._tracer.position(str(run_id))
        if position is None:
            self._tracer._warnings.warn(f"không tìm thấy run {run_id} để đặt vị trí trace", exc_info=False)
            return None
        name, inputs = _segment_input(graph_input)
        if name == "start":
            objective = graph_input.get("objective") if isinstance(graph_input, Mapping) else None
            # Spec 054 §1: chế độ duyệt của request (pin theo request) vào metadata của trace run.
            mode = graph_input.get("approval_mode") if isinstance(graph_input, Mapping) else None
            extra = {**self._metadata, "approval_mode": mode} if mode else dict(self._metadata)
            if position.lineage.parent_run_id is None:
                # Độ trễ trước run gốc: chờ trong hàng (claim − tạo request) và dựng graph của lượt worker.
                extra.update({key: value for key, value in (("queue_wait_ms", position.lineage.queue_wait_ms),
                                                            ("graph_build_ms", self._build_ms)) if value is not None})
            self._tracer.open_run(position, objective=objective, extra=extra, inputs={
                "objective": objective, "input_refs": graph_input.get("input_refs", []),
                "history_turns": len(graph_input.get("history") or []), "is_root": bool(graph_input.get("is_root"))})
        return position, self._tracer.open_segment(position, name, inputs, self._metadata)

    def _close(self, position: RunPosition, segment: Span, config: Any) -> None:
        snapshot = self._graph.get_state(config)
        interrupts = getattr(snapshot, "interrupts", None) or ()
        values = dict(getattr(snapshot, "values", None) or {})
        if interrupts:
            wait = dict(getattr(interrupts[0], "value", None) or {})
            if wait.get("wait") == "waiting_children":
                outputs = {"status": "waiting_children", "delegations": [
                    {key: item.get(key) for key in ("delegation_key", "target_agent_id", "objective")}
                    for item in wait.get("delegations") or [] if isinstance(item, Mapping)]}
                self._tracer.end(segment, outputs=outputs)
                return
            outputs = {"status": "waiting_human", "wait_reason": wait.get("wait_reason"), "wait_id": wait.get("wait_id")}
            if wait.get("wait_reason") == "provider_backoff":
                # Spec 051: chờ provider ngoài lượt (không phải chờ người); lượt kế tiếp là `resume:provider_backoff`.
                marker = self._tracer.start_child("provider.wait", "chain", parent=segment, inputs={
                    "wait_id": wait.get("wait_id"), "retry_after_seconds": wait.get("retry_after_seconds"),
                    "retry_at": wait.get("retry_at"), "retry_after_provider": wait.get("retry_after_provider"),
                    "error": wait.get("error")})
                self._tracer.end(marker, outputs={})
                self._tracer.end(segment, outputs=outputs)
                return
            marker = self._tracer.start_child("human.wait", "chain", parent=segment, inputs={
                "wait_reason": wait.get("wait_reason"), "wait_id": wait.get("wait_id"),
                "wait_revision": wait.get("wait_revision"), "question": wait.get("question")})
            self._tracer.end(marker, outputs={"proposal": wait.get("proposal")} if wait.get("proposal") else {})
            self._tracer.end(segment, outputs=outputs)
            return
        status = values.get("status")
        outputs = {"status": status, "result": values.get("result"), "failure": values.get("failure")}
        error = None
        if status == "failed":
            failure = values.get("failure") or {}
            error = f"{failure.get('code', 'failed')}: {failure.get('message', '')}".strip()
        self._tracer.end(segment, outputs=outputs, error=error)
        if status in TERMINAL_STATUSES:
            self._tracer.close_run(position, outputs=outputs, error=error, extra=self._metadata)


def _segment_input(graph_input: Any) -> tuple[str, dict[str, Any]]:
    """Tên + input của lượt theo đầu vào graph: state mới, `Command(resume=…)` hoặc None (chạy tiếp checkpoint)."""
    if isinstance(graph_input, Mapping):
        return "start", {"agent_id": graph_input.get("agent_id"), "phase": "act"}
    if graph_input is None:
        return "resume", {}
    resume = getattr(graph_input, "resume", None)
    if isinstance(resume, Mapping):
        if "choice" in resume and "proposal_revision" in resume:
            return "resume:approval", {"decision": {key: resume.get(key) for key in
                                                    ("choice", "proposal_revision", "comment")}}
        if "pause_resume" in resume:
            # Spec 045: tiếp tục sau tạm dừng, có/không chỉ dẫn.
            return "resume:paused", {"pause_revision": resume.get("pause_resume"), "actor_id": resume.get("actor_id"),
                                     "guidance": resume.get("guidance")}
        if "provider_resume" in resume:
            # Spec 051: chạy lại lượt model sau khi chờ provider.
            return "resume:provider_backoff", {"provider_wait": resume.get("provider_resume")}
        if "actor_id" in resume and "text" in resume:
            return "resume:reply", {"actor_id": resume.get("actor_id"), "text": resume.get("text"),
                                    "judgment": resume.get("judgment")}
        children = []
        for key, item in resume.items():
            item = jsonable(item)
            if isinstance(item, Mapping):
                failure = item.get("failure") or {}
                children.append({"assignment_id": key, "delegation_key": item.get("delegation_key"),
                                 "agent_id": item.get("agent_id"), "status": item.get("status"),
                                 "summary": item.get("summary"), "failure": failure.get("code")})
        return "resume:children", {"children": children}
    return "resume", {"resume": jsonable(resume)}


# --- Port tool: span cho mỗi lời gọi (args + kết quả như harness đã cắt) ---


def _describe_tool(method: str, args: tuple[Any, ...], kwargs: dict[str, Any],
                   tool_id: str | Callable[[Any], str] | None = None) -> tuple[str, dict[str, Any]]:
    """Tên span = `tool:<tool_id>` với tool_id là tên built-in model gọi (Spec 063: một tên xuyên suốt); method của port
    (`read_metrics`, `retrieve_evidence`, `read_file`) là tên nội bộ."""
    first = args[0] if args else None
    if method == "run" and tool_id:
        name = tool_id(first) if callable(tool_id) else tool_id
        return f"tool:{name}", {"tool_id": name, "args": jsonable(first)}
    if method == "call_tool":
        tool_id = str(getattr(first, "tool_id", "") or "")
        return f"tool:{tool_id}", {"tool_id": tool_id, "args": jsonable(getattr(first, "args", None))}
    if method == "read_metrics":
        return "tool:metrics_query", {"metric_query": jsonable(first)}
    if method == "retrieve_evidence":
        name = "knowledge_read" if getattr(first, "section_refs", None) else "knowledge_search"
        return f"tool:{name}", {"knowledge_query": jsonable(first),
                                "approved_corpora": jsonable(kwargs.get("approved_corpora"))}
    return "tool:files_read", {"file_query": jsonable(first)}


# Method của port tool được trace (tên nội bộ của port; span mang tên tool, xem `_describe_tool`).
TOOL_METHODS = ("call_tool", "read_metrics", "retrieve_evidence", "read_file")


class TracedToolPort:
    """Bọc port tool (connector MCP, metrics_query, knowledge_search/knowledge_read, phần đọc file đính kèm của
    files_read; `run` của port built-in khi có `tool_id`); method khác chuyển nguyên."""

    def __init__(self, port: Any, tracer: Tracer, *, tool_id: str | Callable[[Any], str] | None = None) -> None:
        self._port = port
        self._tracer = tracer
        self._tool_id = tool_id

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._port, name)
        traced_method = name in TOOL_METHODS or (name == "run" and self._tool_id is not None)
        if not traced_method or not callable(attribute):
            return attribute
        tracer = self._tracer
        tool_id = self._tool_id

        def traced(*args: Any, **kwargs: Any) -> Any:
            described = tracer.safely("mô tả lời gọi tool", lambda: _describe_tool(name, args, kwargs, tool_id))
            span = None if described is None else tracer.start_child(described[0], "tool", inputs=described[1])
            started = time.monotonic()
            try:
                # Span tool là span hiện hành trong lời gọi: bước con (rerank, xếp hạng truy xuất) nằm dưới nó.
                with use_span(span) if span is not None else nullcontext():
                    result = attribute(*args, **kwargs)
            except Exception as exc:
                tracer.end(span, error=exc)
                raise
            tracer.end(span, **tracer.safely("tóm tắt kết quả tool", lambda: _tool_outputs(result, started), {}))
            return result

        return traced


def _tool_outputs(result: Any, started: float) -> dict[str, Any]:
    payload = jsonable(result)
    status = payload.get("status") if isinstance(payload, Mapping) else None
    metadata = {"duration_ms": int((time.monotonic() - started) * 1000)}
    if isinstance(payload, Mapping) and payload.get("call_id"):
        metadata["call_id"] = payload["call_id"]
    if isinstance(payload, Mapping) and payload.get("reused_from_call"):
        metadata["reused"] = True  # Spec 052 B2: kết quả tái dùng trong request, không gọi server
    if status == "denied":
        # Không gửi payload bị từ chối (có thể chứa metadata nhạy cảm), như harness không lưu nó vào context.
        return {"outputs": {"status": "denied"}, "metadata": metadata}
    error = None
    if status == "error" and isinstance(payload, Mapping):
        error = json.dumps(payload.get("error") or {"status": "error"}, ensure_ascii=False)
    return {"outputs": {"result": payload}, "metadata": metadata, "error": error}


# --- Client OpenAI: span llm cho mỗi lời gọi Responses API ---


class TracedOpenAI:
    """Bọc client OpenAI của ModelPort: `responses.parse` và `responses.stream` thành span `llm`.

    Không dùng `langsmith.wrappers.wrap_openai` vì bản SDK đang pin (0.12.6) chỉ bọc `responses.create`/`parse`, không
    bọc `responses.stream` (lượt stream câu trả lời/tóm tắt suy nghĩ của run gốc), và cần run tree toàn cục qua contextvar
    + tracing tự động bật. Output theo quy ước LangSmith (`usage_metadata`, `ls_provider`, `ls_model_name`) để hiện token.
    """

    def __init__(self, client: Any, tracer: Tracer) -> None:
        self._client = client
        self._tracer = tracer
        # Spec 120: facade của provider khác (Anthropic, Chat Completions) khai `provider`; client OpenAI thì không.
        self.provider = getattr(client, "provider", "openai")
        self.responses = _TracedResponses(client.responses, tracer, provider=self.provider)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class _TracedResponses:
    def __init__(self, responses: Any, tracer: Tracer, *, provider: str = "openai") -> None:
        self._responses = responses
        self._tracer = tracer
        self._provider = provider

    def __getattr__(self, name: str) -> Any:
        return getattr(self._responses, name)

    def create(self, **request: Any) -> Any:
        """Protocol native (Spec 043): lượt không stream gọi `responses.create` (function calling, không structured
        output) — cùng span `llm` như `parse`."""
        span = self._open(request)
        try:
            response = self._responses.create(**request)
        except Exception as exc:
            self._tracer.end(span, error=exc)
            raise
        self._finish(span, response)
        return response

    def parse(self, **request: Any) -> Any:
        span = self._open(request)
        try:
            response = self._responses.parse(**request)
        except Exception as exc:
            self._tracer.end(span, error=exc)
            raise
        self._finish(span, response)
        return response

    def stream(self, **request: Any) -> Any:
        return _TracedStream(self._responses.stream(**request), self, self._open(request, streaming=True))

    def _open(self, request: Mapping[str, Any], *, streaming: bool = False) -> Span | None:
        model = request.get("model")
        inputs = self._tracer.safely("mô tả request model", lambda: _model_inputs(request), {})
        return self._tracer.start_child(f"{self._provider}.responses", "llm", inputs=inputs, metadata={
            "ls_provider": self._provider, "ls_model_name": model, "ls_model_type": "chat",
            "ls_max_tokens": request.get("max_output_tokens"), "streaming": streaming})

    def _finish(self, span: Span | None, response: Any) -> None:
        if span is None:
            return
        outputs = self._tracer.safely("tóm tắt response model", lambda: _model_outputs(response), {})
        self._tracer.end(span, outputs=outputs)
        self._tracer.safely("span sandbox", lambda: _sandbox_spans(self._tracer, span, response))


class _TracedStream:
    """Context manager của `responses.stream`: span đóng khi thoát, output lấy từ `get_final_response()`."""

    def __init__(self, manager: Any, owner: _TracedResponses, span: Span | None) -> None:
        self._manager = manager
        self._owner = owner
        self._span = span
        self._stream: Any = None

    def __enter__(self) -> Any:
        try:
            self._stream = self._manager.__enter__()
        except Exception as exc:
            self._owner._tracer.end(self._span, error=exc)
            raise
        return self._stream

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        if exc is not None:
            self._owner._tracer.end(self._span, error=exc)
        else:
            final = self._owner._tracer.safely("đọc response stream", self._stream.get_final_response)
            if final is None:
                self._owner._tracer.end(self._span, outputs={})
            else:
                self._owner._finish(self._span, final)
        return self._manager.__exit__(exc_type, exc, tb)


def _content_value(text: str) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def _model_inputs(request: Mapping[str, Any]) -> dict[str, Any]:
    raw = request.get("input")
    if isinstance(raw, str):
        user: Any = _content_value(raw)
    elif isinstance(raw, list):
        parts: list[Any] = []
        for message in raw:
            kind = message.get("type") if isinstance(message, Mapping) else None
            if kind == "function_call":  # Spec 043: lời gọi tool lượt trước và kết quả của nó
                parts.append({"function_call": message.get("name"), "call_id": message.get("call_id"),
                              "arguments": _content_value(str(message.get("arguments") or ""))})
                continue
            if kind == "function_call_output":
                parts.append({"function_call_output": message.get("call_id"),
                              "output": _content_value(str(message.get("output") or ""))})
                continue
            if kind == "item_reference":  # Spec 046: output đã lưu ở provider, nối lại theo id
                parts.append({"item_reference": message.get("id")})
                continue
            content = message.get("content") if isinstance(message, Mapping) else None
            if isinstance(content, str):  # message assistant dựng lại (Spec 046)
                parts.append({"role": message.get("role"), "content": _content_value(content)})
                continue
            for part in content or []:
                kind = part.get("type") if isinstance(part, Mapping) else None
                if kind == "input_text":
                    parts.append(_content_value(part.get("text", "")))
                elif kind == "input_image":
                    url = str(part.get("image_url") or "")
                    parts.append({"image": url.split(";", 1)[0].removeprefix("data:") or "image"})
        user = parts
    else:
        user = jsonable(raw)
    tools = [f"function:{item.get('name')}" if item.get("type") == "function" else str(item.get("type"))
             for item in request.get("tools") or [] if isinstance(item, Mapping)]
    return {"messages": [{"role": "system", "content": request.get("instructions")},
                         {"role": "user", "content": user}],
            "model": request.get("model"), "reasoning": jsonable(request.get("reasoning")), "tools": tools}


def _reasoning_summary(response: Any) -> str:
    parts = []
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "reasoning":
            continue
        for part in getattr(item, "summary", None) or []:
            text = getattr(part, "text", None)
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return "\n\n".join(parts)


def _usage_metadata(usage: Any) -> dict[str, Any] | None:
    if usage is None:
        return None
    data = jsonable(usage)
    if not isinstance(data, Mapping):
        return None
    result: dict[str, Any] = {key: data[key] for key in ("input_tokens", "output_tokens", "total_tokens")
                              if isinstance(data.get(key), int)}
    cached = (data.get("input_tokens_details") or {}).get("cached_tokens")
    reasoning = (data.get("output_tokens_details") or {}).get("reasoning_tokens")
    if isinstance(cached, int):
        result["input_token_details"] = {"cache_read": cached}
    if isinstance(reasoning, int):
        result["output_token_details"] = {"reasoning": reasoning}
    return result or None


def _model_outputs(response: Any) -> dict[str, Any]:
    parsed = getattr(response, "output_parsed", None)
    outputs: dict[str, Any] = {
        "output": jsonable(parsed) if parsed is not None else getattr(response, "output_text", None),
        "status": getattr(response, "status", None),
        "reasoning_summary": _reasoning_summary(response) or None,
    }
    calls = [{"name": getattr(item, "name", None), "call_id": getattr(item, "call_id", None),
              "arguments": _content_value(str(getattr(item, "arguments", "") or ""))}
             for item in getattr(response, "output", None) or [] if getattr(item, "type", None) == "function_call"]
    if calls:  # Spec 043: protocol native — quyết định của lượt là các lời gọi function
        outputs["function_calls"] = calls
    usage = _usage_metadata(getattr(response, "usage", None))
    if usage:
        outputs["usage_metadata"] = usage
    return outputs


def _sandbox_spans(tracer: Tracer, parent: Span, response: Any) -> None:
    """Mỗi lần chạy code (`code_interpreter_call`) trong response là một span `tool:sandbox_run` dưới span model."""
    from harness.runtime.sandbox.runtime import MAX_EXCERPT_CHARS

    def cut(text: str) -> str:
        return text if len(text) <= MAX_EXCERPT_CHARS else text[:MAX_EXCERPT_CHARS] + "…"

    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "code_interpreter_call":
            continue
        logs, images = [], 0
        for output in getattr(item, "outputs", None) or []:
            kind = getattr(output, "type", None)
            if kind == "logs":
                logs.append(str(getattr(output, "logs", "") or ""))
            elif kind == "image":
                images += 1
        span = tracer.start_child("tool:sandbox_run", "tool", parent=parent,
                                  inputs={"code": cut(str(getattr(item, "code", "") or ""))},
                                  metadata={"call_id": str(getattr(item, "id", "") or "")})
        status = str(getattr(item, "status", "completed") or "completed")
        tracer.end(span, outputs={"status": status, "logs": cut("\n".join(logs)), "images": images},
                   error=None if status == "completed" else f"sandbox status {status}")
