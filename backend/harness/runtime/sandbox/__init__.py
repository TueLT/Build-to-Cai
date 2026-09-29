"""Sandbox chạy code cho agent (Spec 024): interface nhỏ của platform + kiểu dữ liệu chung.

Model gọi code qua tool hosted của provider **trong chính lượt model** (OpenAI Code Interpreter); platform không tự
chạy code. Platform chỉ: chuẩn bị container với file của run được phép thấy (`prepare`), thêm tool vào request
(`request_tools`), đọc lại các lần chạy trong response (`collect`), dọn container/file trên provider (`cleanup`).
`SandboxBackend` giữ code của provider ở một chỗ (`openai_backend.py`); hiện chỉ có một backend.

Kết quả mỗi lần chạy vào state của run như kết quả tool (`ToolCallResult`, `tool_id = code_sandbox`, source
`sandbox:<call_id>`) qua `publish_results`/`sandbox_results`: graph mở bucket quanh lượt model và gộp vào
`tool_results`, nên evidence rule, citation và kết quả trả cha dùng chung đường với tool khác.
"""

import csv
import io
import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Protocol

from harness.runtime.types import SANDBOX_TOOL_ID, ToolCallResult

__all__ = [
    "SANDBOX_TOOL_ID", "ProducedFile", "RunFile", "SandboxBackend", "SandboxExecution", "SandboxHandle",
    "describe_table", "publish_results", "sandbox_results",
]

# Số cột tối đa đưa vào tóm tắt file cho model (tên cột), tránh tóm tắt tự thành dữ liệu lớn.
MAX_SUMMARY_COLUMNS = 60


@dataclass(frozen=True)
class RunFile:
    """File của cây run (bảng `run_files`) mà run hiện tại được phép thấy; nội dung nằm trong blob store."""

    file_id: str
    run_id: str
    name: str
    mime_type: str
    size_bytes: int
    digest: str
    origin_source_id: str
    row_count: int | None = None
    columns: tuple[str, ...] = ()
    remote_file_id: str | None = None


@dataclass(frozen=True)
class SandboxHandle:
    """Container của provider cho một run và file đã gắn (`file_id` của run → id file trên provider)."""

    container_id: str
    attached: dict[str, str] = field(default_factory=dict)
    # True khi `prepare` vừa tạo container (lần đầu, hết hạn, hoặc quyền đổi): caller lưu bản ghi mới.
    created: bool = False


@dataclass(frozen=True)
class SandboxExecution:
    """Một lần chạy code trong response: code đầy đủ, output (log/ảnh) và trạng thái do provider trả."""

    call_id: str
    container_id: str
    code: str
    outputs: tuple[dict[str, str], ...] = ()
    status: str = "completed"

    @property
    def ok(self) -> bool:
        return self.status == "completed"

    def output_text(self) -> str:
        return "\n".join(item.get("logs", "") for item in self.outputs if item.get("type") == "logs")


@dataclass(frozen=True)
class ProducedFile:
    """File sandbox sinh ra trong container (CSV, ảnh…); platform tải về lưu thành file của run."""

    remote_id: str
    name: str
    content: bytes


class SandboxBackend(Protocol):
    """Provider sandbox (Spec 024 §5). Lỗi provider raise; caller quyết định dừng lượt hay thử lại."""

    name: str

    def prepare(self, *, root_run_id: str, run_id: str, files: Sequence[RunFile], content: Callable[[str], bytes],
                handle: SandboxHandle | None, fresh: bool = False) -> tuple[SandboxHandle, dict[str, str]]:
        """Container còn sống có đúng `files`: dùng lại `handle` nếu còn hạn (gắn thêm file mới), ngược lại (hoặc
        `fresh`) tạo container mới. File chưa có trên provider được upload (`content(file_id)`). Trả handle và
        các file vừa upload (`file_id` → id trên provider)."""
        ...

    def request_tools(self, handle: SandboxHandle) -> list[dict[str, Any]]: ...

    def request_options(self) -> dict[str, Any]:
        """Tham số thêm cho request model (ví dụ `include` output của lần chạy)."""
        ...

    def collect(self, response: Any) -> list[SandboxExecution]: ...

    def produced_files(self, handle: SandboxHandle, *, known: set[str], max_bytes: int,
                       limit: int) -> list[ProducedFile]:
        """File mới do code sinh ra trong container (bỏ `known`, file quá `max_bytes`); tối đa `limit` file."""
        ...

    def container_gone(self, error: Exception) -> bool:
        """Lỗi request do container hết hạn/bị xóa giữa chừng: caller tạo lại container và thử lại một lần."""
        ...

    def cleanup(self, *, container_ids: Sequence[str], remote_file_ids: Sequence[str]) -> list[tuple[str, str]]:
        """Xóa container và file trên provider; trả các mục lỗi `(id, loại lỗi)` (mục không còn thì coi như xong)."""
        ...


_RESULTS: ContextVar[list[ToolCallResult] | None] = ContextVar("cai_sandbox_results", default=None)


@contextmanager
def sandbox_results() -> Iterator[list[ToolCallResult]]:
    """Bucket nhận kết quả sandbox của các lượt model chạy bên trong (graph mở quanh một bước model)."""
    bucket: list[ToolCallResult] = []
    token = _RESULTS.set(bucket)
    try:
        yield bucket
    finally:
        _RESULTS.reset(token)


def publish_results(results: Sequence[ToolCallResult]) -> None:
    """Model port đẩy kết quả sandbox của lượt vừa chạy; ngoài bucket (test gọi thẳng port) thì bỏ qua."""
    bucket = _RESULTS.get()
    if bucket is not None:
        bucket.extend(results)


def describe_table(content: bytes) -> tuple[str, str, int | None, tuple[str, ...]]:
    """(mime type, phần mở rộng, số dòng, tên cột) của nội dung file: JSON mảng object, CSV có header, hoặc text.

    Chỉ để tóm tắt cho model/UI (model không thấy nội dung); không dùng để kiểm quyền hay tính số liệu.
    """
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "application/octet-stream", "bin", None, ()
    stripped = text.strip()
    if stripped[:1] in {"[", "{"}:
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if isinstance(parsed, list) and parsed and all(isinstance(item, dict) for item in parsed):
            columns: dict[str, None] = {}
            for item in parsed:
                columns.update(dict.fromkeys(str(key) for key in item))
            return "application/json", "json", len(parsed), tuple(columns)[:MAX_SUMMARY_COLUMNS]
        if parsed is not None:
            return "application/json", "json", None, ()
    rows = list(csv.reader(io.StringIO(text)))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if len(rows) >= 1 and len(rows[0]) >= 2 and all(len(row) == len(rows[0]) for row in rows[: min(len(rows), 50)]):
        return "text/csv", "csv", len(rows) - 1, tuple(cell.strip() for cell in rows[0])[:MAX_SUMMARY_COLUMNS]
    return "text/plain", "txt", None, ()
