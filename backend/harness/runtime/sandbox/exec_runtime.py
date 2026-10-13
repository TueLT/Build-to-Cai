"""Chạy `code_sandbox` backend docker như một tool call (Spec 031 §2).

Một lời gọi (`SandboxExecPort.run`, Spec 031):

1. **File được phép.** File của run hiện tại và run con đã kết thúc, mỗi file phải còn `source.read` trên nguồn tạo ra
   nó (requester ∩ agent ∩ task, qua `PlatformServices.authorize`, có audit) — cùng quy tắc quyền của backend hosted
   (Spec 024 §2). File không qua thì không vào run files area ở lần chạy này.
2. **Materialize + container.** File được phép ghi vào run files area (`/work`) của cây run; một sandbox container cho
   cả cây run, reuse giữa các run trong cây (không có/chết → tạo mới, `--network none`, rootfs read-only, trần
   CPU/RAM/PID). Thời gian chuẩn bị (container + file) ghi thành span `sandbox:prepare` (Q12, như backend hosted).
3. **Chạy.** Code chạy với trần thời gian; output về như tool; file mới trong `/work` thành file của run
   (`origin = sandbox`, trần số file/byte của Spec 024 giữ nguyên). File đã thuộc cây run (file đầu vào đã materialize
   cho run bất kỳ, file run khác đã tạo) không bao giờ thành file của run này (Q14). Span `sandbox:exec` (trạng thái,
   exit code, thời gian) và `sandbox:harvest` (số file, byte) nằm dưới span `tool:code_sandbox` (Spec 038).
4. **Audit.** Mỗi lần chạy một dòng `sandbox_executions` + audit `sandbox.exec` trong cùng transaction, nguồn
   `sandbox:<call_id>` cite được — bằng chứng trước khi kết quả trả model.

Daemon/container lỗi hạ tầng → kết quả `status=error` có cấu trúc (model thấy, run không sập), không tự chuyển sang
backend khác (Q7).

Spec 063 §3 (C1): `skill_files` — file `scripts/`/`assets/` của các skill bind cho agent (theo snapshot đã pin) được chép
vào thư mục skill của cây run và mount **chỉ đọc** ở `/work/skills/<skill_id>/` (byte lấy từ kho blob theo sha256).
`SkillSandbox` là port của một run: gắn file skill của agent vào mỗi lời gọi.
"""

import time
from datetime import datetime, timezone

from harness.runtime.provider_errors import TraceStep, trace_step
from harness.runtime.sandbox import (
    SANDBOX_TOOL_ID, RunFile, SandboxExecution, SandboxHandle,
)
from harness.runtime.sandbox.docker_backend import DockerExecBackend, SandboxUnavailable
from harness.runtime.sandbox.runtime import FilePermit, SandboxStore, execution_result
from harness.runtime.types import ToolCallError, ToolCallResult

from collections.abc import Callable, Sequence
from typing import Any


class SandboxExecRuntime:
    """`code_sandbox` chạy trên hạ tầng platform (Spec 031 §2); cùng `SandboxStore` và luật quyền với backend hosted."""

    def __init__(self, backend: DockerExecBackend, store: SandboxStore, *, permits: FilePermit,
                 max_file_bytes: int, trace: TraceStep | None = None) -> None:
        self._backend = backend
        self._store = store
        self._permits = permits
        self._max_file_bytes = max_file_bytes
        self._trace = trace

    def allowed_files(self, run_id: str, scope_ref: str) -> list[RunFile]:
        return [item for item in self._store.visible_files(run_id) if self._permits(scope_ref, item.origin_source_id)]

    def run(self, code: str, *, run_id: str, agent_id: str, scope_ref: str, call_id: str,
            skill_files: Sequence[tuple[str, Any]] = (), skill_blob: Callable[[str], bytes] | None = None
            ) -> ToolCallResult:
        files = self.allowed_files(run_id, scope_ref)
        root = self._store.root_run_id(run_id)
        try:
            # Idle TTL (Spec 031 §2): bump mốc lần dùng cuối trước khi chuẩn bị/chạy — lần chạy đang thực hiện luôn có
            # `updated_at` mới hơn idle TTL (cấu hình chặn TTL < exec timeout), job dọn không hủy nhầm container đang dùng.
            self._store.touch_container(self._backend.container_name(root))
            # Container reuse theo cây run; container bị thay → lưu bản ghi mới (bản cũ `retired`, job dọn xóa).
            preparing = time.monotonic()
            container, created = self._backend.prepare_container(root)
            handle = self._store.active_container(run_id)
            if handle is None or handle.container_id != container:
                self._store.save_container(run_id=run_id, handle=SandboxHandle(container_id=container, attached={}),
                                           backend=self._backend.name,
                                           replaced=handle.container_id if handle is not None else None)
            self._backend.sync_files(root, files, self._store.file_content)
            if skill_files and skill_blob is not None:
                self._backend.sync_skill_files(root, skill_files, skill_blob)
            trace_step(self._trace, "sandbox:prepare", {"run_id": run_id, "agent_id": agent_id},
                       {"duration_ms": round((time.monotonic() - preparing) * 1000), "files": len(files),
                        "container_created": created, "backend": self._backend.name})
            started, started_at = time.perf_counter(), datetime.now(timezone.utc)
            # Container vừa chuẩn bị ở trên: không kiểm lại (`docker ps` + `inspect`) trước khi chạy.
            execution: SandboxExecution = self._backend.exec(root, call_id, code, container=container)
            duration_ms = int((time.perf_counter() - started) * 1000)
            trace_step(self._trace, "sandbox:exec", {"run_id": run_id, "call_id": call_id},
                       {"status": execution.status, "exit_code": execution.exit_code, "duration_ms": duration_ms,
                        "output_chars": len(execution.output_text())}, started_at=started_at,
                       error=None if execution.ok else f"sandbox status {execution.status}")
            harvesting, harvest_at = time.perf_counter(), datetime.now(timezone.utc)
            produced = self._harvest(run_id, root, files, container, execution, agent_id)
            trace_step(self._trace, "sandbox:harvest", {"run_id": run_id, "call_id": call_id},
                       {"files": len(produced), "bytes": sum(item.size_bytes for item in produced),
                        "duration_ms": round((time.perf_counter() - harvesting) * 1000)}, started_at=harvest_at)
        except SandboxUnavailable as unavailable:
            return ToolCallResult(
                tool_id=SANDBOX_TOOL_ID, call_id=call_id, status="error",
                error=ToolCallError(code="unavailable", message=f"sandbox không dùng được ({unavailable})."),
                limitations=["Không chạy được code ở lượt này: hạ tầng sandbox lỗi. Báo requester, không thử lại trong "
                             "lượt; dùng tool khác hoặc trả phần đã có."],
                args={"code": code})
        result = execution_result(execution, files=[item for item in files], produced=produced)
        # Audit + `sandbox_executions` cùng transaction (Spec 024 §4); lỗi ghi raise → lượt tool thành lỗi, không có
        # lần chạy nào đi qua mà thiếu bằng chứng.
        self._store.record_execution(run_id=run_id, agent_id=agent_id, execution=execution,
                                     backend=self._backend.name, files=files, produced=produced,
                                     duration_ms=duration_ms, content_hash=result.evidence[0].source_ref.content_hash)
        return result

    def _harvest(self, run_id: str, root: str, files: list[RunFile], container: str, execution: SandboxExecution,
                 agent_id: str):
        budget = self._store.produced_budget(run_id)
        if budget <= 0:
            return []
        # Q14: bỏ qua mọi file đã thuộc cây run (theo digest và theo `container_file_id` đã harvest), không chỉ file
        # đầu vào của run này — `/work` dùng chung cho cả cây.
        known = self._store.known_produced(run_id)
        skip = {item.digest for item in files} | self._store.tree_digests(run_id)
        produced = []
        for item in self._backend.harvest(root, skip_digests=skip, known=known, max_bytes=self._max_file_bytes,
                                          limit=budget):
            produced.append(self._store.save_produced(run_id=run_id, agent_id=agent_id, call_id=execution.call_id,
                                                      container_id=container, produced=item))
        return produced


class SkillSandbox:
    """Port `sandbox_run` của một run (Spec 063 §3): như `SandboxExecRuntime.run`, kèm file `scripts/`/`assets/` của skill
    bind cho agent gọi (theo snapshot đã pin) — mount chỉ đọc ở `/work/skills/<skill_id>/`."""

    def __init__(self, runtime: SandboxExecRuntime, skill_files: Callable[[str], Sequence[tuple[str, Any]]],
                 blob: Callable[[str], bytes]) -> None:
        self._runtime = runtime
        self._skill_files = skill_files
        self._blob = blob

    def run(self, code: str, *, run_id: str, agent_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        return self._runtime.run(code, run_id=run_id, agent_id=agent_id, scope_ref=scope_ref, call_id=call_id,
                                 skill_files=self._skill_files(agent_id), skill_blob=self._blob)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runtime, name)
