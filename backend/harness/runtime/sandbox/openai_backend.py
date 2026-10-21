"""Backend sandbox duy nhất: OpenAI Code Interpreter (Spec 024 §3, §5).

- File của run upload qua Files API (`purpose=user_data`, hạn cứng 30 ngày làm lưới an toàn nếu job dọn lỗi) rồi
  gắn vào container. Container tạo tường minh (`containers.create`), không mạng (`network_policy: disabled`), hết hạn
  sau `idle_minutes` không hoạt động; request model trỏ tới đúng container đó.
- Container hết hạn/bị xóa → `prepare` tạo container mới và gắn lại file (file trên Files API dùng lại, không
  upload lại); lỗi request vì container vừa hết hạn được nhận ra qua `container_gone`.
- `collect` đọc `code_interpreter_call` trong response (code + output khi request có
  `include: ["code_interpreter_call.outputs"]`).
- `cleanup` xóa container và file; mục không còn (404) coi như đã xóa.

Credential chỉ nằm trong client OpenAI của worker; không đi vào container (mặc định của Code Interpreter).
"""

import posixpath
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from harness.runtime.sandbox import ProducedFile, RunFile, SandboxExecution, SandboxHandle
from persistence.tenancy import in_current_scope

INCLUDE_OUTPUTS = "code_interpreter_call.outputs"
# Container của OpenAI hết hạn sau ~20 phút không hoạt động (mặc định của provider).
DEFAULT_IDLE_MINUTES = 20
# Hạn tối đa phía Files API (giây): lưới an toàn; job dọn của platform xóa sớm hơn theo retention.
FILE_EXPIRY_SECONDS = 30 * 24 * 3600
DEAD_STATUSES = frozenset({"expired", "deleted"})
# URL ảnh output có thể là data URL rất dài; chỉ giữ URL ngắn (tham chiếu), ảnh không hiển thị ở UI (ngoài phạm vi).
MAX_OUTPUT_URL_CHARS = 500
# Số lời gọi Files API chạy song song khi upload file của run (upload không đụng container).
MAX_PARALLEL_CALLS = 8
# Gắn file vào container đang sống phải tuần tự (OpenAI trả 409 `container_modified_concurrently` khi gắn song song),
# mỗi file một lời gọi. Nhiều file mới hơn mức này (ví dụ agent điều phối resume sau agent con) → tạo container mới gắn
# sẵn mọi file trong một lời gọi; container cũ được thay (dọn sau), biến trong bộ nhớ của lượt trước không giữ.
MAX_LIVE_ATTACH = 3


def _status_code(error: Exception) -> int | None:
    return getattr(error, "status_code", None)


def _not_found(error: Exception) -> bool:
    return _status_code(error) == 404


def _parallel(call: Callable[[Any], Any], items: Sequence[Any]) -> list[Any]:
    """Gọi `call` cho từng item song song (client OpenAI dùng chung được giữa các thread); lỗi đầu tiên raise như gọi
    tuần tự, lượt được thử lại theo Spec 051. Chỉ dùng cho lời gọi độc lập nhau (upload file), không cho thao tác trên
    cùng một container."""
    if len(items) <= 1:
        return [call(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_CALLS, len(items))) as pool:
        return list(pool.map(in_current_scope(call), items))


class OpenAICodeInterpreterBackend:
    name = "openai_code_interpreter"

    def __init__(self, client: Any, *, idle_minutes: int = DEFAULT_IDLE_MINUTES) -> None:
        self._client = client
        self._idle_minutes = idle_minutes

    # --- Container ---

    def _alive(self, container_id: str) -> bool:
        try:
            container = self._client.containers.retrieve(container_id)
        except Exception as error:
            if _not_found(error):
                return False
            raise
        return str(getattr(container, "status", "")).lower() not in DEAD_STATUSES

    def prepare(self, *, root_run_id: str, run_id: str, files: Sequence[RunFile], content: Callable[[str], bytes],
                handle: SandboxHandle | None, fresh: bool = False) -> tuple[SandboxHandle, dict[str, str]]:
        uploaded: dict[str, str] = {}

        def upload(item: RunFile) -> tuple[str, str]:
            created = self._client.files.create(
                file=(item.name, content(item.file_id), item.mime_type), purpose="user_data",
                expires_after={"anchor": "created_at", "seconds": FILE_EXPIRY_SECONDS})
            return item.file_id, created.id

        def ensure_remote(items: Sequence[RunFile]) -> None:
            # Mỗi file một lời gọi HTTP: gọi song song (A01 nhận lại hàng chục file export của agent con khi resume).
            missing = [item for item in items if not item.remote_file_id and item.file_id not in uploaded]
            uploaded.update(_parallel(upload, missing))

        def remote(item: RunFile) -> str:
            return item.remote_file_id or uploaded[item.file_id]

        wanted = {item.file_id for item in files}
        new = [item for item in files if handle is None or item.file_id not in handle.attached]
        if (handle is not None and not fresh and set(handle.attached) <= wanted and len(new) <= MAX_LIVE_ATTACH
                and self._alive(handle.container_id)):
            attached = dict(handle.attached)
            ensure_remote(new)
            for item in new:
                self._client.containers.files.create(handle.container_id, file_id=remote(item))
                attached[item.file_id] = remote(item)
            return SandboxHandle(container_id=handle.container_id, attached=attached, created=False), uploaded
        ensure_remote(files)
        attached = {item.file_id: remote(item) for item in files}
        container = self._client.containers.create(
            name=f"cai-{run_id}"[:64], file_ids=list(attached.values()),
            expires_after={"anchor": "last_active_at", "minutes": self._idle_minutes},
            network_policy={"type": "disabled"})
        return SandboxHandle(container_id=container.id, attached=attached, created=True), uploaded

    def request_tools(self, handle: SandboxHandle) -> list[dict[str, Any]]:
        return [{"type": "code_interpreter", "container": handle.container_id}]

    def request_options(self) -> dict[str, Any]:
        return {"include": [INCLUDE_OUTPUTS]}

    def container_gone(self, error: Exception) -> bool:
        if _not_found(error):
            return True
        text = str(error).lower()
        return _status_code(error) == 400 and "container" in text and ("expired" in text or "not found" in text)

    # --- Kết quả ---

    def collect(self, response: Any) -> list[SandboxExecution]:
        executions = []
        for item in getattr(response, "output", None) or []:
            if getattr(item, "type", None) != "code_interpreter_call":
                continue
            outputs = []
            for output in getattr(item, "outputs", None) or []:
                kind = getattr(output, "type", None)
                if kind == "logs":
                    outputs.append({"type": "logs", "logs": str(getattr(output, "logs", "") or "")})
                elif kind == "image":
                    url = str(getattr(output, "url", "") or "")
                    outputs.append({"type": "image", "url": url if len(url) <= MAX_OUTPUT_URL_CHARS else ""})
            executions.append(SandboxExecution(
                call_id=str(item.id), container_id=str(getattr(item, "container_id", "") or ""),
                code=str(getattr(item, "code", "") or ""), outputs=tuple(outputs),
                status=str(getattr(item, "status", "completed") or "completed")))
        return executions

    def produced_files(self, handle: SandboxHandle, *, known: set[str], max_bytes: int,
                       limit: int) -> list[ProducedFile]:
        produced: list[ProducedFile] = []
        for item in self._client.containers.files.list(handle.container_id):
            if len(produced) >= limit:
                break
            if getattr(item, "source", None) != "assistant" or item.id in known:
                continue
            if int(getattr(item, "bytes", 0) or 0) > max_bytes:
                continue
            body = self._client.containers.files.content.retrieve(item.id, container_id=handle.container_id)
            data = body.read() if hasattr(body, "read") else bytes(body.content)
            if len(data) > max_bytes:
                continue
            produced.append(ProducedFile(remote_id=item.id, name=posixpath.basename(str(item.path)) or item.id,
                                         content=data))
        return produced

    # --- Dọn ---

    def cleanup(self, *, container_ids: Sequence[str], remote_file_ids: Sequence[str]) -> list[tuple[str, str]]:
        failures: list[tuple[str, str]] = []
        for container_id in container_ids:
            try:
                self._client.containers.delete(container_id)
            except Exception as error:
                if not _not_found(error):
                    failures.append((container_id, type(error).__name__))
        for file_id in remote_file_ids:
            try:
                self._client.files.delete(file_id)
            except Exception as error:
                if not _not_found(error):
                    failures.append((file_id, type(error).__name__))
        return failures
