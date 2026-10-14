"""Nối sandbox vào lượt model (Spec 024 §2–§4): file được phép → container → tool thêm vào request → audit + nguồn.

Mỗi lượt model của agent có `code_sandbox`:

1. **File được phép.** File của run hiện tại và của các run con đã kết thúc (kết quả giao việc trả về cha, Spec 015)
   — không có file của run cha hay run anh em, trừ file cha truyền qua `input_refs` (`rf_<id>`, R-03) hoặc file tái dùng
   (Spec 052). Mỗi file còn phải qua `source.read` hiện hành trên nguồn tạo ra nó
   (requester ∩ agent ∩ task, qua `PlatformServices.authorize`, có audit); file không qua thì không vào container.
2. **Container.** Một container cho mỗi run dùng sandbox trong cây (tạo khi lượt đầu cần). Container đang gắn file
   mà run không còn được phép thấy → bỏ container đó (dọn sau), tạo container mới. Hết hạn → tạo lại, gắn lại file.
3. **Sau response.** Mỗi `code_interpreter_call` → một dòng `sandbox_executions` (code, output, file đã gắn + digest,
   thời lượng) và audit `sandbox.exec` trong cùng transaction; file code sinh ra → file của run. Kết quả thành
   `ToolCallResult` (`tool_id = code_sandbox`, source `sandbox:<call_id>`) để cite và trả cha như tool khác.

Lỗi lưu audit/kết quả raise: lượt model thành lỗi thay vì đi tiếp khi thiếu bằng chứng audit.
"""

import hashlib
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from domain.sources import sandbox_locator, sandbox_source_id
from harness.runtime.sandbox import (
    SANDBOX_TOOL_ID, ProducedFile, RunFile, SandboxBackend, SandboxExecution, SandboxHandle,
)
from harness.runtime.types import Evidence, SourceRef, ToolCallError, ToolCallResult

logger = logging.getLogger("cai.sandbox")

# Trần ký tự của đoạn code + output đưa vào evidence (model đọc lại, người xem citation); bản đầy đủ nằm trong
# `sandbox_executions` và audit.
MAX_EXCERPT_CHARS = 8000
EXPLORATORY_NOTE = ("Kết quả chạy code trong sandbox là phân tích thăm dò trên file của run; chỉ số chính thức lấy "
                    "từ tool được chỉ định.")


class SandboxStore(Protocol):
    """Lưu trữ của platform cho sandbox (PostgreSQL: `persistence.sandbox`)."""

    def root_run_id(self, run_id: str) -> str: ...

    def visible_files(self, run_id: str) -> list[RunFile]: ...

    def file_content(self, file_id: str) -> bytes: ...

    def mark_uploaded(self, uploaded: dict[str, str]) -> None: ...

    def active_container(self, run_id: str) -> SandboxHandle | None: ...

    def save_container(self, *, run_id: str, handle: SandboxHandle, backend: str, replaced: str | None) -> None: ...

    def touch_container(self, container_id: str) -> None:
        """Mốc lần dùng cuối của container (bump `updated_at`): đầu vào cho idle TTL của job dọn (backend docker,
        Spec 031 §2). Backend hosted không dùng — provider tự hết hạn container."""

    def known_produced(self, run_id: str) -> set[str]:
        """`container_file_id` của file sandbox đã lưu trong cây run (không tải lại)."""
        ...

    def tree_digests(self, run_id: str) -> set[str]:
        """Digest mọi file của cây run (backend docker: harvest bỏ qua — Spec 031 §2, Q14)."""
        ...

    def produced_budget(self, run_id: str) -> int:
        """Số file run còn được tạo thêm (`CAI_SANDBOX_MAX_FILES_PER_RUN` của run, trần của cả cây run)."""
        ...

    def save_produced(self, *, run_id: str, agent_id: str, call_id: str, container_id: str,
                      produced: ProducedFile) -> RunFile: ...

    def record_execution(self, *, run_id: str, agent_id: str, execution: SandboxExecution, backend: str,
                         files: Sequence[RunFile], produced: Sequence[RunFile], duration_ms: int,
                         content_hash: str) -> None: ...


# (scope_ref, source_id) → requester ∩ agent ∩ task còn `source.read` trên nguồn tạo ra file.
FilePermit = Callable[[str, str], bool]


def _excerpt(execution: SandboxExecution) -> tuple[str, bool]:
    output = execution.output_text()
    text = f"Code:\n{execution.code}\n\nOutput:\n{output}" if output else f"Code:\n{execution.code}"
    if len(text) > MAX_EXCERPT_CHARS:
        return text[:MAX_EXCERPT_CHARS], True
    return text, False


def sandbox_evidence(execution: SandboxExecution, inputs: Sequence[str]) -> tuple[Evidence, bool]:
    """Evidence `sandbox:<call_id>` của một lần chạy (code + output, cắt theo trần) và cờ đã cắt.

    Tất định theo (code, output, container, nguồn đầu vào) nên source viewer dựng lại được từ `sandbox_executions`.
    `locator.inputs`: nguồn tạo ra các file đã gắn (Context Builder kiểm lại quyền đọc từng nguồn).
    """
    text, truncated = _excerpt(execution)
    source_id = sandbox_source_id(execution.call_id)
    return Evidence(
        evidence_id=f"{execution.call_id}:0",
        source_ref=SourceRef(
            source_id=source_id, connection_ref=f"sandbox:{SANDBOX_TOOL_ID}", provider="sandbox",
            locator=sandbox_locator(execution.call_id, sorted(set(inputs))),
            source_version=f"container:{execution.container_id}",
            content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(), citation_ref=source_id,
            synthetic=False, access_ref=f"tool:{SANDBOX_TOOL_ID}"),
        passage_locator="sandbox_execution", excerpt=text, retrieved_at=datetime.now(UTC)), truncated


def execution_result(execution: SandboxExecution, *, files: Sequence[RunFile],
                     produced: Sequence[RunFile] = ()) -> ToolCallResult:
    """`ToolCallResult` của một lần chạy: evidence `sandbox:<call_id>` cite được; lỗi chạy code là `status=error`."""
    evidence, truncated = sandbox_evidence(execution, [item.origin_source_id for item in files])
    notes = [EXPLORATORY_NOTE]
    if truncated:
        notes.append(f"Code/output bị cắt còn {MAX_EXCERPT_CHARS} ký tự; bản đầy đủ nằm trong audit của run.")
    notes += [f"Sandbox sinh file {item.name} (file_id {item.file_id})." for item in produced]
    # Spec 050: args của lần chạy (code) chỉ để dựng nhãn chú giải nguồn; không gửi model trong view.
    args = {"code": execution.code}
    if execution.ok:
        return ToolCallResult(tool_id=SANDBOX_TOOL_ID, call_id=execution.call_id, status="ok", evidence=[evidence],
                              truncated=truncated, limitations=notes, args=args)
    return ToolCallResult(tool_id=SANDBOX_TOOL_ID, call_id=execution.call_id, status="error", evidence=[evidence],
                          truncated=truncated, limitations=notes, args=args,
                          error=ToolCallError(code="tool_error", message=f"code chạy không xong ({execution.status})"))


@dataclass
class SandboxTurn:
    """Sandbox của một lượt model: tool/tham số thêm vào request, file đã gắn, và bước ghi kết quả."""

    runtime: "SandboxRuntime"
    run_id: str
    agent_id: str
    files: list[RunFile]
    handle: SandboxHandle
    # Lần chuẩn bị container của lượt này (thời gian, số file gắn thêm/upload): ghi thành span cho trace.
    prepare_stats: dict[str, Any] = field(default_factory=dict)

    @property
    def tools(self) -> list[dict[str, Any]]:
        return self.runtime.backend.request_tools(self.handle)

    @property
    def options(self) -> dict[str, Any]:
        return self.runtime.backend.request_options()

    def recover(self, error: Exception) -> bool:
        """Request lỗi vì container hết hạn giữa chừng: tạo container mới (gắn lại file) để gọi lại một lần."""
        if not self.runtime.backend.container_gone(error):
            return False
        self.handle = self.runtime.prepare(self.run_id, self.files, self.handle, fresh=True)
        return True

    def finish(self, response: Any, duration_ms: int) -> list[ToolCallResult]:
        return self.runtime.finish(self, response, duration_ms)


class SandboxRuntime:
    def __init__(self, backend: SandboxBackend, store: SandboxStore, *, permits: FilePermit,
                 max_file_bytes: int) -> None:
        self.backend = backend
        self._store = store
        self._permits = permits
        self._max_file_bytes = max_file_bytes

    def allowed_files(self, run_id: str, scope_ref: str) -> list[RunFile]:
        return [item for item in self._store.visible_files(run_id) if self._permits(scope_ref, item.origin_source_id)]

    def prepare(self, run_id: str, files: list[RunFile], handle: SandboxHandle | None, *,
                fresh: bool = False) -> SandboxHandle:
        root = self._store.root_run_id(run_id)
        prepared, uploaded = self.backend.prepare(root_run_id=root, run_id=run_id, files=files,
                                                  content=self._store.file_content, handle=handle, fresh=fresh)
        if uploaded:
            self._store.mark_uploaded(uploaded)
        if handle is None or prepared.container_id != handle.container_id or prepared.attached != handle.attached:
            replaced = handle.container_id if handle is not None and handle.container_id != prepared.container_id else None
            self._store.save_container(run_id=run_id, handle=prepared, backend=self.backend.name, replaced=replaced)
        return prepared

    def open(self, *, run_id: str, agent_id: str, scope_ref: str) -> SandboxTurn:
        files = self.allowed_files(run_id, scope_ref)
        handle = self._store.active_container(run_id)
        # Container đang gắn file run không còn được phép thấy: không dùng lại (file đó không được vào lượt này).
        fresh = handle is not None and not set(handle.attached) <= {item.file_id for item in files}
        started = time.monotonic()
        prepared = self.prepare(run_id, files, handle, fresh=fresh)
        reused = handle is not None and prepared.container_id == handle.container_id
        stats = {"duration_ms": round((time.monotonic() - started) * 1000), "files": len(files),
                 "attached_now": len(prepared.attached) - (len(handle.attached) if reused else 0),
                 "container_created": not reused}
        return SandboxTurn(self, run_id, agent_id, files, prepared, stats)

    def finish(self, turn: SandboxTurn, response: Any, duration_ms: int) -> list[ToolCallResult]:
        executions = self.backend.collect(response)
        if not executions:
            return []
        produced: list[RunFile] = []
        budget = self._store.produced_budget(turn.run_id)
        if budget > 0:
            known = self._store.known_produced(turn.run_id)
            for item in self.backend.produced_files(turn.handle, known=known, max_bytes=self._max_file_bytes,
                                                    limit=budget):
                produced.append(self._store.save_produced(
                    run_id=turn.run_id, agent_id=turn.agent_id, call_id=executions[-1].call_id,
                    container_id=turn.handle.container_id, produced=item))
        results = []
        for index, execution in enumerate(executions):
            # File code sinh ra trong lượt gắn với lần chạy cuối của lượt (provider không báo lần chạy nào tạo file).
            mine = produced if index == len(executions) - 1 else []
            result = execution_result(execution, files=turn.files, produced=mine)
            self._store.record_execution(
                run_id=turn.run_id, agent_id=turn.agent_id, execution=execution, backend=self.backend.name,
                files=turn.files, produced=mine, duration_ms=duration_ms,
                content_hash=result.evidence[0].source_ref.content_hash)
            results.append(result)
        return results
