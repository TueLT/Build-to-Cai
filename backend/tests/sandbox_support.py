"""Client OpenAI giả cho sandbox chạy code (Spec 024): Files API, Containers API và Responses API trong bộ nhớ.

Không gọi mạng. Mô phỏng đủ phần `OpenAICodeInterpreterBackend` và `OpenAIModelPort` dùng: upload file, tạo/lấy/xóa
container, gắn file, liệt kê/tải file code sinh ra, và response có `code_interpreter_call` + structured output.
`responses.handler(request) -> FakeResponse` do test cung cấp để trả lượt theo context; `expire()` giả container hết
hạn; `fail_next_request` giả lỗi request vì container hết hạn giữa chừng.
"""

import itertools
import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable


class FakeApiError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class FakeResponse:
    output_parsed: Any
    output: list[Any] = field(default_factory=list)
    usage: Any = None


def code_call(call_id: str, container_id: str, code: str, logs: str | None = None, status: str = "completed"):
    outputs = [SimpleNamespace(type="logs", logs=logs)] if logs is not None else None
    return SimpleNamespace(type="code_interpreter_call", id=call_id, container_id=container_id, code=code,
                           outputs=outputs, status=status)


class _Content:
    def __init__(self, owner: "FakeOpenAI") -> None:
        self._owner = owner

    def retrieve(self, file_id: str, *, container_id: str):
        data = self._owner.containers_store[container_id]["files"][file_id]["content"]
        return SimpleNamespace(read=lambda: data)


class _ContainerFiles:
    def __init__(self, owner: "FakeOpenAI") -> None:
        self._owner = owner
        self.content = _Content(owner)

    def create(self, container_id: str, *, file_id: str):
        self._owner.log.append(("containers.files.create", container_id, file_id))
        container = self._owner.live(container_id)
        stored = self._owner.files_store[file_id]
        container["files"][f"cfile_{file_id}"] = {"path": f"/mnt/data/{stored['name']}", "source": "user",
                                                  "content": stored["content"]}
        return SimpleNamespace(id=f"cfile_{file_id}")

    def list(self, container_id: str):
        container = self._owner.live(container_id)
        return [SimpleNamespace(id=key, path=value["path"], bytes=len(value["content"]), source=value["source"])
                for key, value in container["files"].items()]


class _Containers:
    def __init__(self, owner: "FakeOpenAI") -> None:
        self._owner = owner
        self.files = _ContainerFiles(owner)

    def create(self, *, name: str, file_ids=(), expires_after=None, network_policy=None, **_: Any):
        container_id = f"cntr_{next(self._owner.ids)}"
        self._owner.log.append(("containers.create", container_id, tuple(file_ids), network_policy, expires_after))
        files = {}
        for file_id in file_ids:
            stored = self._owner.files_store[file_id]
            files[f"cfile_{file_id}"] = {"path": f"/mnt/data/{stored['name']}", "source": "user",
                                         "content": stored["content"]}
        self._owner.containers_store[container_id] = {"status": "running", "files": files, "name": name}
        return SimpleNamespace(id=container_id)

    def retrieve(self, container_id: str):
        container = self._owner.containers_store.get(container_id)
        if container is None or container["status"] == "deleted":
            raise FakeApiError(404, "container not found")
        return SimpleNamespace(id=container_id, status=container["status"])

    def delete(self, container_id: str):
        self._owner.log.append(("containers.delete", container_id))
        if container_id in self._owner.fail_delete:
            raise FakeApiError(500, "server error")
        container = self._owner.containers_store.get(container_id)
        if container is None or container["status"] == "deleted":
            raise FakeApiError(404, "container not found")
        container["status"] = "deleted"


class _Files:
    def __init__(self, owner: "FakeOpenAI") -> None:
        self._owner = owner

    def create(self, *, file, purpose: str, expires_after=None):
        name, content, mime = file
        file_id = f"file_{next(self._owner.ids)}"
        self._owner.log.append(("files.create", file_id, name, purpose, expires_after))
        self._owner.files_store[file_id] = {"name": name, "content": content, "mime": mime, "deleted": False}
        return SimpleNamespace(id=file_id)

    def delete(self, file_id: str):
        self._owner.log.append(("files.delete", file_id))
        if file_id in self._owner.fail_delete:
            raise FakeApiError(500, "server error")
        stored = self._owner.files_store.get(file_id)
        if stored is None or stored["deleted"]:
            raise FakeApiError(404, "file not found")
        stored["deleted"] = True


class _Responses:
    def __init__(self, owner: "FakeOpenAI") -> None:
        self._owner = owner
        self.calls: list[dict[str, Any]] = []
        self.handler: Callable[[dict[str, Any]], FakeResponse] | None = None
        self.fail_next_request: Exception | None = None

    def parse(self, **request):
        self.calls.append(request)
        if self.fail_next_request is not None:
            error, self.fail_next_request = self.fail_next_request, None
            raise error
        assert self.handler is not None, "test chưa đặt responses.handler"
        return self.handler(request)

    def stream(self, **request):
        """Responses streaming (lượt có tóm tắt suy nghĩ, Spec 025): cùng handler, không phát delta nào."""
        response = self.parse(**request)

        class _Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                return iter(())

            def get_final_response(self):
                return response

        return _Stream()


class FakeOpenAI:
    def __init__(self) -> None:
        self.ids = itertools.count(1)
        self.log: list[tuple] = []
        self.files_store: dict[str, dict[str, Any]] = {}
        self.containers_store: dict[str, dict[str, Any]] = {}
        self.fail_delete: set[str] = set()
        self.files = _Files(self)
        self.containers = _Containers(self)
        self.responses = _Responses(self)

    def live(self, container_id: str) -> dict[str, Any]:
        container = self.containers_store.get(container_id)
        if container is None or container["status"] != "running":
            raise FakeApiError(404, "container not found")
        return container

    def expire(self, container_id: str) -> None:
        self.containers_store[container_id]["status"] = "expired"

    def produce(self, container_id: str, path: str, content: bytes) -> str:
        """Giả code trong sandbox ghi một file (source assistant)."""
        file_id = f"cfile_out_{next(self.ids)}"
        self.live(container_id)["files"][file_id] = {"path": path, "source": "assistant", "content": content}
        return file_id

    def container_file_names(self, container_id: str) -> set[str]:
        return {value["path"].rsplit("/", 1)[-1] for value in self.containers_store[container_id]["files"].values()
                if value["source"] == "user"}

    def active_file_ids(self) -> set[str]:
        return {key for key, value in self.files_store.items() if not value["deleted"]}


def container_of(request: dict[str, Any]) -> str | None:
    """Container mà request model trỏ tới (tool `code_interpreter`), None nếu request không có sandbox."""
    for tool in request.get("tools") or []:
        if tool.get("type") == "code_interpreter":
            return tool["container"]
    return None


def request_context(request: dict[str, Any]) -> dict[str, Any]:
    """Context JSON của request; input dạng message (có ảnh đính kèm, Spec 026) thì lấy phần `input_text`."""
    body = request["input"]
    if isinstance(body, list):
        body = next(part["text"] for part in body[0]["content"] if part["type"] == "input_text")
    return json.loads(body)


def request_text(request: dict[str, Any]) -> str:
    """Toàn bộ chữ model nhận: system instructions + mọi `input_text` của input (context JSON và message developer của
    bước, Spec 041 §3)."""
    body = request["input"]
    if isinstance(body, str):
        return request["instructions"] + body
    texts = [part["text"] for message in body for part in message["content"] if part["type"] == "input_text"]
    return "\n".join([request["instructions"], *texts])


def request_images(request: dict[str, Any]) -> list[str]:
    """Data URL của ảnh gửi kèm request (Spec 026); rỗng khi input chỉ là chuỗi context."""
    body = request["input"]
    if not isinstance(body, list):
        return []
    return [part["image_url"] for part in body[0]["content"] if part["type"] == "input_image"]
