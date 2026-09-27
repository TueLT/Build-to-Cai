"""MCP server Google Drive/Sheets chỉ đọc cho cAI (Spec 016 §1), Streamable HTTP trên loopback.

Tool (chỉ đọc, `readOnlyHint: true`; không có tool ghi):

- `drive_search(query, max_results)`: file khớp tên/nội dung → tên, mime type, `file_id`, `modified_time`, link.
- `drive_read(file_id)`: Google Docs → text; Google Sheets → giá trị các sheet; file text/markdown/csv →
  nội dung; loại khác → lỗi có cấu trúc `unsupported_file_type`.
- `sheets_read(spreadsheet_id, range)`: giá trị ô theo A1 (`Sheet1!A1:C10`).

Mọi kết quả là JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm
`#<range>`) để evidence/citation dùng được; vượt trần (ký tự, ô, số kết quả) thì cắt và báo
`truncated: true`. Lỗi trả `isError` với JSON `{"error": {"code", "message"}}`.

Credential: service account qua env **của server** (`CAI_GOOGLE_SA_KEY_FILE` = đường dẫn file key JSON, ngoài
repo); key không bao giờ đi qua cAI. Service account thấy gì thì mọi người dùng agent có tool này thấy
nấy (quyền cAI là cổng duy nhất). Chế độ fake (`--fake` hoặc `CAI_GOOGLE_MCP_FAKE=1`) dùng dữ liệu tổng
hợp `fixtures/drive.json`, không gọi Google — dùng cho test, E2E và dev không có key.

Chạy: `npm run mcp:google` (= `uv run --directory backend python ../tools/mcp_google/server.py --port 8766`),
endpoint `http://127.0.0.1:8766/mcp`. Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

sys.path.insert(0, str(Path(__file__).resolve().parent))

from google_backend import (  # noqa: E402 — module cùng thư mục
    DOC_MIME, MAX_SHEETS_PER_FILE, SHEET_MIME, TEXT_MIME_PREFIX, BackendError, FakeBackend, GoogleApiBackend,
    ServiceAccountToken, check_file_id,
)

MCP_PATH = "/mcp"
KEY_FILE_ENV = "CAI_GOOGLE_SA_KEY_FILE"
FAKE_ENV = "CAI_GOOGLE_MCP_FAKE"
DEFAULT_PORT = 8766
# Trần kết quả (hằng số, đề xuất khởi điểm): giữ JSON trả về dưới trần CAI_MCP_MAX_OUTPUT_CHARS (8000) của cAI.
MAX_SEARCH_RESULTS = 25
MAX_TEXT_CHARS = 6000
MAX_CELLS = 500

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def source_id(file_id: str, modified_time: str, a1_range: str | None = None) -> str:
    base = f"gdrive:{file_id}@{modified_time}" if a1_range is None else f"gsheets:{file_id}@{modified_time}"
    return base if a1_range is None else f"{base}#{a1_range}"


def _ok(payload: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))])


def _error(code: str, message: str) -> CallToolResult:
    body = {"error": {"code": code, "message": message}}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body, ensure_ascii=False))],
                          is_error=True)


def _cap_text(text: str) -> tuple[str, bool]:
    return (text[:MAX_TEXT_CHARS], True) if len(text) > MAX_TEXT_CHARS else (text, False)


def _cap_grid(grid: list[list[Any]], budget: int) -> tuple[list[list[Any]], int, bool]:
    """Giữ tối đa `budget` ô (theo dòng); trả lưới đã cắt, số ô đã dùng, có cắt không."""
    kept: list[list[Any]] = []
    used = 0
    for row in grid:
        if used + len(row) > budget:
            if budget - used > 0:
                kept.append(row[:budget - used])
                used = budget
            return kept, used, True
        kept.append(row)
        used += len(row)
    return kept, used, False


def build_server(backend: Any) -> MCPServer:
    server = MCPServer(name="cai-google-workspace", version="1.0.0", log_level="WARNING")

    @server.tool(description="Tìm file trên Google Drive được share cho service account của org, theo tên hoặc nội dung. "
                             "Trả tên, mime type, file_id, modified_time, link và source_id.",
                 annotations=READ_ONLY)
    def drive_search(
        query: Annotated[str, Field(min_length=1, max_length=200, description="Từ khóa tìm trong tên/nội dung file")],
        max_results: Annotated[int, Field(ge=1, le=MAX_SEARCH_RESULTS, description="Số file tối đa trả về")],
    ) -> CallToolResult:
        try:
            files = backend.search(query, max_results + 1)
        except BackendError as error:
            return _error(error.code, error.message)
        truncated = len(files) > max_results
        items = [item | {"source_id": source_id(item["file_id"], item["modified_time"])} for item in files[:max_results]]
        return _ok({"query": query, "files": items, "truncated": truncated})

    @server.tool(description="Đọc nội dung một file Drive theo file_id: Google Docs thành text, Google Sheets thành "
                             "giá trị các sheet, file text/markdown/csv thành nội dung. Loại khác báo unsupported_file_type.",
                 annotations=READ_ONLY)
    def drive_read(
        file_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id lấy từ drive_search")],
    ) -> CallToolResult:
        try:
            meta = backend.metadata(check_file_id(file_id))
            mime = meta["mime_type"]
            base = meta | {"source_id": source_id(meta["file_id"], meta["modified_time"])}
            if mime == DOC_MIME or mime.startswith(TEXT_MIME_PREFIX):
                text = backend.document_text(meta["file_id"]) if mime == DOC_MIME else backend.file_text(meta["file_id"])
                content, truncated = _cap_text(text)
                return _ok(base | {"kind": "document" if mime == DOC_MIME else "text", "content": content,
                                   "truncated": truncated})
            if mime == SHEET_MIME:
                titles = backend.sheet_titles(meta["file_id"])
                sheets, used, truncated = [], 0, len(titles) > MAX_SHEETS_PER_FILE
                for title in titles[:MAX_SHEETS_PER_FILE]:
                    grid, cells, cut = _cap_grid(backend.values(meta["file_id"], _quoted(title)), MAX_CELLS - used)
                    used += cells
                    sheets.append({"title": title, "values": grid})
                    if cut:
                        truncated = True
                        break
                return _ok(base | {"kind": "spreadsheet", "sheets": sheets, "truncated": truncated})
            return _error("unsupported_file_type", f"không đọc được loại file {mime}: chỉ hỗ trợ Google Docs, "
                                                   "Google Sheets và file text/markdown/csv")
        except BackendError as error:
            return _error(error.code, error.message)

    @server.tool(description="Đọc giá trị ô của một Google Sheets theo range A1 (ví dụ 'Sheet1!A1:D20' hoặc tên sheet).",
                 annotations=READ_ONLY)
    def sheets_read(
        spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
        range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1, ví dụ Sheet1!A1:D20")],  # noqa: A002
    ) -> CallToolResult:
        try:
            meta = backend.metadata(check_file_id(spreadsheet_id))
            if meta["mime_type"] != SHEET_MIME:
                return _error("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
            grid, _, truncated = _cap_grid(backend.values(meta["file_id"], range), MAX_CELLS)
        except BackendError as error:
            return _error(error.code, error.message)
        return _ok({"spreadsheet_id": meta["file_id"], "name": meta["name"], "range": range,
                    "modified_time": meta["modified_time"], "link": meta["link"],
                    "source_id": source_id(meta["file_id"], meta["modified_time"], range),
                    "values": grid, "truncated": truncated})

    return server


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def backend_from_env(*, fake: bool = False, key_file: str | None = None) -> Any:
    """Fake khi được yêu cầu; không thì cần file key service account (lỗi rõ ràng khi thiếu)."""
    if fake or os.environ.get(FAKE_ENV, "").strip().lower() in {"1", "true"}:
        return FakeBackend()
    path = key_file or os.environ.get(KEY_FILE_ENV, "").strip()
    if not path:
        raise SystemExit(f"Thiếu {KEY_FILE_ENV} (đường dẫn file key service account); hoặc chạy --fake. "
                         "Xem docs/guides/google-drive-mcp-setup.md")
    try:
        token = ServiceAccountToken.from_file(Path(path))
    except BackendError as error:
        raise SystemExit(f"{KEY_FILE_ENV}: {error.message}") from None
    print(f"[mcp-google] service account: {token.client_email}", file=sys.stderr)
    return GoogleApiBackend(token)


def build_app(backend: Any):
    # Stateless + JSON response như fixture: mỗi request độc lập, không giữ session.
    return build_server(backend).streamable_http_app(streamable_http_path=MCP_PATH, stateless_http=True,
                                                     json_response=True, host="127.0.0.1")


class GoogleServer:
    """Chạy server trong thread (test); `url` là endpoint MCP."""

    def __init__(self, backend: Any | None = None, port: int = 0) -> None:
        self._config = uvicorn.Config(build_app(backend or FakeBackend()), host="127.0.0.1", port=port,
                                      log_level="warning", lifespan="on")
        self._server = uvicorn.Server(self._config)
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def start(self, timeout: float = 15.0) -> "GoogleServer":
        self._thread = threading.Thread(target=self._server.run, name="mcp-google", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("MCP server Google không khởi động được")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(backend: Any | None = None, port: int = 0) -> GoogleServer:
    return GoogleServer(backend, port).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP server Google Drive/Sheets chỉ đọc cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--fake", action="store_true", help=f"dữ liệu tổng hợp, không gọi Google (hoặc {FAKE_ENV}=1)")
    parser.add_argument("--key-file", help=f"file key service account (mặc định {KEY_FILE_ENV})")
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Server chỉ lắng nghe trên loopback")
    backend = backend_from_env(fake=args.fake, key_file=args.key_file)
    if isinstance(backend, FakeBackend):
        print("[mcp-google] chế độ fake: dữ liệu tổng hợp, không gọi Google", file=sys.stderr)
    uvicorn.run(build_app(backend), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
