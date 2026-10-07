"""Chạy `code_sandbox` backend docker như một tool call (Spec 031 §2).

Một lời gọi (`SandboxExecPort.run`, Spec 031):

1. **File được phép.** File của run hiện tại và run con đã kết thúc, mỗi file phải còn `source.read` trên nguồn tạo ra
   nó (requester ∩ agent ∩ task, qua `PlatformServices.authorize`, có audit) — cùng quy tắc quyền của backend hosted
   (Spec 024 §2). File không qua thì không vào workspace của lần chạy.
2. **Materialize + container.** File được phép ghi vào workspace của cây run; container reuse theo cây (không có/chết →
   tạo mới, `--network none`, rootfs read-only, trần CPU/RAM/PID).
3. **Chạy.** Code chạy với trần thời gian; output về như tool; file mới trong workspace thành file của run
   (`origin = sandbox`, trần số file/byte của Spec 024 giữ nguyên).
4. **Audit.** Mỗi lần chạy một dòng `sandbox_executions` + audit `sandbox.exec` trong cùng transaction, nguồn
   `sandbox:<call_id>` cite được — bằng chứng trước khi kết quả trả model.

Daemon/container lỗi hạ tầng → kết quả `status=error` có cấu trúc (model thấy, run không sập).
"""

import time

from harness.runtime.sandbox import (
    SANDBOX_TOOL_ID, RunFile, SandboxExecution, SandboxHandle,
)
from harness.runtime.sandbox.docker_backend import DockerExecBackend, SandboxUnavailable
from harness.runtime.sandbox.runtime import FilePermit, SandboxStore, execution_result
from harness.runtime.types import ToolCallError, ToolCallResult


class SandboxExecRuntime:
    """`code_sandbox` chạy trên hạ tầng platform (Spec 031 §2); cùng `SandboxStore` và luật quyền với backend hosted."""

    def __init__(self, backend: DockerExecBackend, store: SandboxStore, *, permits: FilePermit,
                 max_file_bytes: int) -> None:
        self._backend = backend
        self._store = store
        self._permits = permits
        self._max_file_bytes = max_file_bytes

    def allowed_files(self, run_id: str, scope_ref: str) -> list[RunFile]:
        return [item for item in self._store.visible_files(run_id) if self._permits(scope_ref, item.origin_source_id)]

    def run(self, code: str, *, run_id: str, agent_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        files = self.allowed_files(run_id, scope_ref)
        root = self._store.root_run_id(run_id)
        try:
            # Container reuse theo cây run; container bị thay → lưu bản ghi mới (bản cũ `retired`, job dọn xóa).
            container = self._backend.ensure_container(root)
            handle = self._store.active_container(run_id)
            if handle is None or handle.container_id != container:
                self._store.save_container(run_id=run_id, handle=SandboxHandle(container_id=container, attached={}),
                                           backend=self._backend.name,
                                           replaced=handle.container_id if handle is not None else None)
            self._backend.sync_files(root, files, self._store.file_content)
            started = time.monotonic()
            execution: SandboxExecution = self._backend.exec(root, call_id, code)
            duration_ms = int((time.monotonic() - started) * 1000)
            produced = self._harvest(run_id, root, files, container, execution, agent_id)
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
        known = self._store.known_produced(run_id)
        skip = {item.digest for item in files}
        produced = []
        for item in self._backend.harvest(root, skip_digests=skip, known=known, max_bytes=self._max_file_bytes,
                                          limit=budget):
            produced.append(self._store.save_produced(run_id=run_id, agent_id=agent_id, call_id=execution.call_id,
                                                      container_id=container, produced=item))
        return produced
