"""MCP server Google Drive/Sheets cho cAI (Spec 016 §1, Spec 018, Spec 023), Streamable HTTP trên loopback.

Tool đọc (`readOnlyHint: true`):

- `drive_search(query, max_results)`: file khớp tên/nội dung → tên, mime type, `file_id`, `modified_time`, link.
- `drive_read(file_id)`: Google Docs → text; Google Sheets → giá trị các sheet; file text/markdown/csv →
  nội dung; loại khác → lỗi có cấu trúc `unsupported_file_type`.
- `sheets_read(spreadsheet_id, range)`: giá trị ô theo A1 (`Sheet1!A1:C10`).
- `sheets_export(spreadsheet_id, sheet)`: toàn bộ một sheet thành CSV đầy đủ (không cắt 500 ô; trần riêng
  `MAX_EXPORT_BYTES`), trả nguyên văn CSV (không bọc JSON) để cAI lưu thành file của run khi binding khai
  `result: file` (Spec 024 §2); `sheet` rỗng = sheet đầu tiên.

Tool ghi (Spec 023, `readOnlyHint: false`; cAI chỉ gọi qua effect `kind: tool` đã được con người duyệt, Spec 022):

- `sheets_append_values(spreadsheet_id, range, values)`: thêm dòng vào cuối bảng (tier W).
- `sheets_update_values(spreadsheet_id, range, values)`: ghi đè ô trong range có giới hạn (`destructiveHint: true`,
  tier X); kết quả kèm `previous_values` (giá trị/công thức cũ của cả range) để con người khôi phục.
- `drive_create_file(name, folder_id, content, kind)`: tạo Google Docs / Google Sheets / file text mới (tier W);
  `folder_id` rỗng = My Drive.

`values` (và `content` của spreadsheet) là **chuỗi JSON** mảng hai chiều (dòng × ô; ô là string/number/boolean/null)
vì cAI chỉ nhận inputSchema phẳng gồm scalar. Giá trị ghi `RAW` (chuỗi "=..." không thành công thức). Vượt trần (dòng,
ô, ký tự) → lỗi `invalid_argument`, không ghi. Chống trùng: khóa `cai/idempotency_key` trong `_meta` của request
(effect_key của cAI) — cùng org + khóa + đối số → trả lại kết quả đã ghi (`replayed: true`), không ghi lần hai; cùng
khóa khác đối số → `idempotency_conflict`. Sổ khóa nằm trong bộ nhớ process (mất khi server khởi động lại). Org kết
nối OAuth chưa cấp scope ghi → `insufficient_scope` (admin kết nối lại); tài khoản chỉ có quyền xem → `permission_denied`.

Mọi kết quả là JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm
`#<range>`) để evidence/citation dùng được; vượt trần (ký tự, ô, số kết quả) thì cắt và báo
`truncated: true`. Lỗi trả `isError` với JSON `{"error": {"code", "message"}}`.

Chế độ xác thực với Google (`--auth` hoặc `CAI_GOOGLE_MCP_AUTH`, Spec 018 §4):

- `oauth` (mặc định): mỗi org (header `X-Cai-Org-Id` do cAI gửi) kết nối một tài khoản Google qua OAuth
  (`oauth.py`); refresh token lưu trong file mã hóa phía server (`CAI_GOOGLE_MCP_STORE_FILE`, khóa
  `CAI_GOOGLE_MCP_STORE_KEY`), không đi qua cAI. Cần OAuth client loại Web application
  (`CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET`, redirect URI `CAI_GOOGLE_MCP_REDIRECT_URI`).
- `service_account`: như Spec 016 (`CAI_GOOGLE_SA_KEY_FILE`), một service account cho mọi org. Chọn tự động khi
  chỉ đặt `CAI_GOOGLE_SA_KEY_FILE` mà không đặt `CAI_GOOGLE_MCP_AUTH` (giữ hành vi Spec 016).
- `fake` (`--fake` hoặc `CAI_GOOGLE_MCP_FAKE=1`): dữ liệu tổng hợp `fixtures/drive.json` và luồng OAuth giả
  (trang đồng ý giả của chính server), không gọi Google — cho test, E2E, dev không có Google.

Xác thực cAI → server: mọi request (MCP và endpoint quản trị) phải có `Authorization: Bearer <token chia sẻ>`
(`CAI_GOOGLE_MCP_SHARED_TOKEN`, cùng giá trị với biến mà danh mục connector của cAI khai `auth_ref`); thiếu/sai
→ 401. Ngoại lệ: `/oauth/callback` (Google gọi qua trình duyệt, chỉ nhận `state` còn hiệu lực, dùng một lần) và
`/oauth/fake-consent` (chỉ chế độ fake).

Endpoint quản trị (bearer + `X-Cai-Org-Id`): `POST /admin/oauth/start` → `authorization_url`;
`GET /admin/oauth/status` → `not_connected | connected | reauth_required` + email; `POST /admin/oauth/disconnect`
→ thu hồi token với Google + xóa token của org. Callback xong thì chuyển trình duyệt về trang Kết nối của cAI
(`CAI_GOOGLE_MCP_RETURN_URL`) kèm `connector=<gợi ý>&oauth=connected|denied|error[&reason=<mã>]`.

Biến của server đọc từ môi trường của shell, rồi từ file env riêng của server (mặc định
`.local/mcp_google/server.env`, gitignored; đổi bằng `--env-file` hoặc `CAI_GOOGLE_MCP_ENV_FILE`) cho biến shell chưa
đặt. Server không đọc `.env` của cAI: client secret và khóa mã hóa không đi qua API/worker.

Chạy: `npm run mcp:google` (= `uv run --directory backend python ../tools/mcp_google/server.py --port 8766`),
endpoint `http://127.0.0.1:8766/mcp`. Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import csv
import hashlib
import hmac
import html
import io
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

sys.path.insert(0, str(Path(__file__).resolve().parent))

from google_backend import (  # noqa: E402 — module cùng thư mục
    DOC_MIME, MAX_SHEETS_PER_FILE, SHEET_MIME, TEXT_MIME_PREFIX, BackendError, FakeBackend, GoogleApiBackend,
    ServiceAccountToken, check_file_id, column_index, column_letters,
)
from oauth import (  # noqa: E402
    ORG_ID_RE, RETURN_HINT_RE, EncryptedFileTokenStore, FakeOAuthClient, GoogleOAuthClient, MemoryTokenStore,
    OAuthError, OrgAccessToken, OrgAccounts, check_org_id,
)

MCP_PATH = "/mcp"
DEFAULT_PORT = 8766
REPO_ROOT = Path(__file__).resolve().parents[2]
KEY_FILE_ENV = "CAI_GOOGLE_SA_KEY_FILE"
FAKE_ENV = "CAI_GOOGLE_MCP_FAKE"
AUTH_ENV = "CAI_GOOGLE_MCP_AUTH"
SHARED_TOKEN_ENV = "CAI_GOOGLE_MCP_SHARED_TOKEN"
CLIENT_ID_ENV = "CAI_GOOGLE_MCP_CLIENT_ID"
CLIENT_SECRET_ENV = "CAI_GOOGLE_MCP_CLIENT_SECRET"
REDIRECT_URI_ENV = "CAI_GOOGLE_MCP_REDIRECT_URI"
RETURN_URL_ENV = "CAI_GOOGLE_MCP_RETURN_URL"
STORE_FILE_ENV = "CAI_GOOGLE_MCP_STORE_FILE"
STORE_KEY_ENV = "CAI_GOOGLE_MCP_STORE_KEY"
ENV_FILE_ENV = "CAI_GOOGLE_MCP_ENV_FILE"
DEFAULT_ENV_FILE = REPO_ROOT / ".local" / "mcp_google" / "server.env"
DEFAULT_REDIRECT_URI = f"http://127.0.0.1:{DEFAULT_PORT}/oauth/callback"
DEFAULT_RETURN_URL = "http://localhost:5173/connections"
DEFAULT_STORE_FILE = REPO_ROOT / ".local" / "mcp_google" / "tokens.enc"
ORG_HEADER = "x-cai-org-id"
MODES = ("oauth", "service_account", "fake")
# Endpoint không cần bearer: trình duyệt của admin gọi (Google redirect về, hoặc trang đồng ý giả).
PUBLIC_PATHS = frozenset({"/oauth/callback", "/oauth/fake-consent"})
# Trần kết quả (hằng số, đề xuất khởi điểm): giữ JSON trả về dưới trần CAI_MCP_MAX_OUTPUT_CHARS (8000) của cAI.
MAX_SEARCH_RESULTS = 25
MAX_TEXT_CHARS = 6000
MAX_CELLS = 500
MAX_ADMIN_BODY_BYTES = 4096
# Trần CSV của `sheets_export` (hằng số, đề xuất khởi điểm, Spec 024): khớp trần mặc định CAI_SANDBOX_MAX_FILE_BYTES.
MAX_EXPORT_BYTES = 5_000_000
# Trần tool ghi (hằng số, đề xuất khởi điểm, Spec 023): giữ payload người duyệt đọc được và kết quả dưới trần output.
MAX_VALUES_CHARS = 20_000
MAX_APPEND_ROWS = 100
MAX_WRITE_CELLS = 1000
MAX_UPDATE_CELLS = 200
MAX_CELL_CHARS = 1000
MAX_CREATE_CHARS = 20_000
MAX_NAME_CHARS = 200
# Sổ khóa chống trùng: tối đa số mục, giữ trong bao lâu (giây).
IDEMPOTENCY_MAX_ENTRIES = 1000
IDEMPOTENCY_TTL_SECONDS = 24 * 3600
IDEMPOTENCY_META_KEY = "cai/idempotency_key"

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Tool ghi: thêm dòng / tạo file (hoàn tác được bằng tay) và ghi đè ô (mất giá trị cũ nếu không khôi phục).
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
OVERWRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
_BOUNDED_CELLS = re.compile(r"^([A-Za-z]{1,3}[1-9][0-9]{0,6})(?::([A-Za-z]{1,3}[1-9][0-9]{0,6}))?$")
CREATE_KINDS = {  # kind → (mime type của file trên Drive, mime type nội dung upload)
    "document": (DOC_MIME, "text/plain; charset=UTF-8"),
    "spreadsheet": (SHEET_MIME, "text/csv; charset=UTF-8"),
    "text": ("text/plain", "text/plain; charset=UTF-8"),
}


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


# --- Chế độ xác thực với Google ---


class Workspace:
    """Nguồn dữ liệu theo org. `accounts` = tài khoản OAuth theo org (None ở chế độ service account)."""

    mode = "oauth"

    def __init__(self, accounts: OrgAccounts | None) -> None:
        self.accounts = accounts

    def backend_for(self, org_id: str | None, *, write: bool = False) -> Any:
        """Backend của org; `write=True` (tool ghi) còn kiểm tài khoản đã cấp scope ghi (Spec 023)."""
        raise NotImplementedError

    def status(self, org_id: str) -> dict[str, Any]:
        assert self.accounts is not None
        return self.accounts.status(org_id)


class OAuthWorkspace(Workspace):
    mode = "oauth"

    def backend_for(self, org_id: str | None, *, write: bool = False) -> Any:
        assert self.accounts is not None
        org = check_org_id(org_id)
        if write:
            self.accounts.require_write(org)
        return GoogleApiBackend(OrgAccessToken(self.accounts, org))


class FakeWorkspace(Workspace):
    """Dữ liệu tổng hợp + luồng OAuth giả: org phải "kết nối" trước khi tool trả dữ liệu, như chế độ oauth."""

    mode = "fake"

    def __init__(self, public_origin: str = f"http://127.0.0.1:{DEFAULT_PORT}") -> None:
        self.fake_client = FakeOAuthClient(public_origin)
        super().__init__(OrgAccounts(self.fake_client, MemoryTokenStore()))
        self.data = FakeBackend()

    def backend_for(self, org_id: str | None, *, write: bool = False) -> Any:
        assert self.accounts is not None
        org = check_org_id(org_id)
        self.accounts.access_token(org)  # chưa kết nối / hết hạn → lỗi có cấu trúc
        if write:
            self.accounts.require_write(org)
        return self.data


class ServiceAccountWorkspace(Workspace):
    """Spec 016: một service account cho mọi org; không có luồng OAuth."""

    mode = "service_account"

    def __init__(self, backend: Any, email: str) -> None:
        super().__init__(None)
        self._backend = backend
        self.email = email

    def backend_for(self, org_id: str | None, *, write: bool = False) -> Any:
        return self._backend

    def status(self, org_id: str) -> dict[str, Any]:
        # Scope ghi luôn có trong token service account; ghi được hay không tùy file có chia sẻ quyền Editor.
        return {"status": "connected", "email": self.email, "write_access": True}


# --- Tool ghi: kiểm đối số, chống trùng (Spec 023) ---


def parse_grid(text: str, *, max_rows: int, max_cells: int, name: str = "values") -> list[list[Any]]:
    """Chuỗi JSON mảng hai chiều → lưới; ô là string/number/boolean/null. Vượt trần hoặc sai dạng → `invalid_argument`."""
    try:
        grid = json.loads(text)
    except ValueError:
        raise BackendError("invalid_argument", f"{name} phải là chuỗi JSON mảng hai chiều, ví dụ [[\"a\", 1]]") from None
    if not isinstance(grid, list) or not grid or not all(isinstance(row, list) and row for row in grid):
        raise BackendError("invalid_argument", f"{name} phải là mảng các dòng, mỗi dòng là mảng ô không rỗng")
    if len(grid) > max_rows:
        raise BackendError("invalid_argument", f"{name} có {len(grid)} dòng, tối đa {max_rows}")
    cells = sum(len(row) for row in grid)
    if cells > max_cells:
        raise BackendError("invalid_argument", f"{name} có {cells} ô, tối đa {max_cells}")
    for row in grid:
        for cell in row:
            if cell is not None and not isinstance(cell, (str, int, float, bool)):
                raise BackendError("invalid_argument", f"ô của {name} chỉ nhận string, number, boolean hoặc null")
            if isinstance(cell, str) and len(cell) > MAX_CELL_CHARS:
                raise BackendError("invalid_argument", f"một ô của {name} dài hơn {MAX_CELL_CHARS} ký tự")
    return grid


def bounded_range(a1_range: str, rows: list[list[Any]]) -> tuple[str, int, int]:
    """Range ghi đè phải có ô đầu/cuối cụ thể (`Sheet1!B2:D5`) hoặc một ô neo (`Sheet1!B2`, mở rộng theo `values`);
    `values` phải nằm trong range. Trả (range gửi Google, số dòng, số cột) của range."""
    title, bang, cells = a1_range.rpartition("!")
    match = _BOUNDED_CELLS.match(cells.strip())
    if match is None:
        raise BackendError("invalid_argument", "range ghi đè phải có ô cụ thể, ví dụ Sheet1!B2:D5 hoặc Sheet1!B2")
    start = match.group(1).upper()
    col0, row0 = column_index(re.sub(r"[0-9]", "", start)), int(re.sub(r"[A-Z]", "", start))
    width = max(len(row) for row in rows)
    if match.group(2) is None:
        end_col, end_row = col0 + width - 1, row0 + len(rows) - 1
    else:
        end = match.group(2).upper()
        end_col, end_row = column_index(re.sub(r"[0-9]", "", end)), int(re.sub(r"[A-Z]", "", end))
    n_rows, n_cols = end_row - row0 + 1, end_col - col0 + 1
    if n_rows < 1 or n_cols < 1:
        raise BackendError("invalid_argument", "range không đúng dạng A1 (ô cuối đứng trước ô đầu)")
    if n_rows * n_cols > MAX_UPDATE_CELLS:
        raise BackendError("invalid_argument", f"range ghi đè có {n_rows * n_cols} ô, tối đa {MAX_UPDATE_CELLS}")
    if len(rows) > n_rows or width > n_cols:
        raise BackendError("invalid_argument", f"values ({len(rows)} dòng × {width} cột) không nằm trong range "
                                               f"({n_rows} dòng × {n_cols} cột)")
    effective = f"{start}:{column_letters(end_col)}{end_row}"
    return (f"{title}{bang}{effective}" if bang else effective), n_rows, n_cols


def _padded(grid: list[list[Any]], rows: int, cols: int) -> list[list[Any]]:
    """Lưới đúng kích thước range (Google bỏ ô trống cuối dòng/cuối bảng): khôi phục ghi cả ô trống."""
    return [[(grid[r][c] if r < len(grid) and c < len(grid[r]) else "") for c in range(cols)] for r in range(rows)]


def idempotency_key(ctx: Context | None) -> str | None:
    """effect_key của cAI trong `_meta` của request `tools/call` (Spec 022); None nếu không có."""
    meta = getattr(ctx.request_context, "meta", None) if ctx is not None else None
    value = meta.get(IDEMPOTENCY_META_KEY) if isinstance(meta, dict) else None
    return value if isinstance(value, str) and 0 < len(value) <= 200 else None


class WriteLedger:
    """Kết quả lời gọi ghi thành công theo (org, idempotency key), trong bộ nhớ, giới hạn số mục + thời gian.

    Cùng khóa đang chạy thì lời gọi sau chờ lời gọi trước (khóa theo key), rồi nhận kết quả đã lưu.
    """

    def __init__(self, *, max_entries: int = IDEMPOTENCY_MAX_ENTRIES, ttl_seconds: float = IDEMPOTENCY_TTL_SECONDS,
                 clock: Any = time.monotonic) -> None:
        self._entries: OrderedDict[tuple[str, str], tuple[float, str, dict[str, Any]]] = OrderedDict()
        self._locks: dict[tuple[str, str], threading.Lock] = {}
        self._guard = threading.Lock()
        self._max = max_entries
        self._ttl = ttl_seconds
        self._clock = clock

    def run(self, org: str, key: str | None, fingerprint: str, write: Any) -> CallToolResult:
        """`write()` trả payload (dict) hoặc raise `BackendError`; chỉ kết quả thành công được nhớ."""
        if key is None:
            return _ok(write())
        slot = (org, key)
        with self._guard:
            lock = self._locks.setdefault(slot, threading.Lock())
        with lock:
            with self._guard:
                self._expire()
                cached = self._entries.get(slot)
            if cached is not None:
                if cached[1] != fingerprint:
                    return _error("idempotency_conflict", "idempotency key đã dùng cho lời gọi ghi khác; không ghi")
                return _ok(cached[2] | {"replayed": True})
            payload = write()
            with self._guard:
                self._entries[slot] = (self._clock() + self._ttl, fingerprint, payload)
                while len(self._entries) > self._max:
                    old, _ = self._entries.popitem(last=False)
                    self._locks.pop(old, None)
        return _ok(payload)

    def _expire(self) -> None:
        now = self._clock()
        for slot in [slot for slot, entry in self._entries.items() if entry[0] <= now]:
            self._entries.pop(slot, None)
            self._locks.pop(slot, None)


def _fingerprint(tool: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps([tool, args], sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _csv(grid: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(
        [["" if cell is None else ("TRUE" if cell else "FALSE") if isinstance(cell, bool) else cell for cell in row]
         for row in grid])
    return buffer.getvalue().encode("utf-8")


# --- MCP tools ---


def build_server(workspace: Workspace, *, return_url: str = DEFAULT_RETURN_URL,
                 ledger: WriteLedger | None = None) -> MCPServer:
    server = MCPServer(name="cai-google-workspace", version="1.3.0", log_level="WARNING")
    ledger = ledger or WriteLedger()

    def org_of(ctx: Context) -> str | None:
        return (ctx.headers or {}).get(ORG_HEADER)

    def backend(ctx: Context) -> Any:
        return workspace.backend_for(org_of(ctx))

    def write(ctx: Context, tool: str, args: dict[str, Any], action: Any) -> CallToolResult:
        """Tool ghi: backend có scope ghi + chống trùng theo idempotency key; lỗi có cấu trúc, không ghi một phần."""
        try:
            source = workspace.backend_for(org_of(ctx), write=True)
            return ledger.run(org_of(ctx) or "", idempotency_key(ctx), _fingerprint(tool, args),
                              lambda: action(source))
        except BackendError as error:
            return _error(error.code, error.message)

    @server.tool(description="Tìm file trên Google Drive mà tài khoản Google của org xem được, theo tên hoặc nội dung. "
                             "Trả tên, mime type, file_id, modified_time, link và source_id.",
                 annotations=READ_ONLY)
    def drive_search(
        query: Annotated[str, Field(min_length=1, max_length=200, description="Từ khóa tìm trong tên/nội dung file")],
        max_results: Annotated[int, Field(ge=1, le=MAX_SEARCH_RESULTS, description="Số file tối đa trả về")],
        ctx: Context,
    ) -> CallToolResult:
        try:
            files = backend(ctx).search(query, max_results + 1)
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
        ctx: Context,
    ) -> CallToolResult:
        try:
            source = backend(ctx)
            meta = source.metadata(check_file_id(file_id))
            mime = meta["mime_type"]
            base = meta | {"source_id": source_id(meta["file_id"], meta["modified_time"])}
            if mime == DOC_MIME or mime.startswith(TEXT_MIME_PREFIX):
                text = source.document_text(meta["file_id"]) if mime == DOC_MIME else source.file_text(meta["file_id"])
                content, truncated = _cap_text(text)
                return _ok(base | {"kind": "document" if mime == DOC_MIME else "text", "content": content,
                                   "truncated": truncated})
            if mime == SHEET_MIME:
                titles = source.sheet_titles(meta["file_id"])
                sheets, used, truncated = [], 0, len(titles) > MAX_SHEETS_PER_FILE
                for title in titles[:MAX_SHEETS_PER_FILE]:
                    grid, cells, cut = _cap_grid(source.values(meta["file_id"], _quoted(title)), MAX_CELLS - used)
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
        ctx: Context,
    ) -> CallToolResult:
        try:
            source = backend(ctx)
            meta = source.metadata(check_file_id(spreadsheet_id))
            if meta["mime_type"] != SHEET_MIME:
                return _error("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
            grid, _, truncated = _cap_grid(source.values(meta["file_id"], range), MAX_CELLS)
        except BackendError as error:
            return _error(error.code, error.message)
        return _ok({"spreadsheet_id": meta["file_id"], "name": meta["name"], "range": range,
                    "modified_time": meta["modified_time"], "link": meta["link"],
                    "source_id": source_id(meta["file_id"], meta["modified_time"], range),
                    "values": grid, "truncated": truncated})

    @server.tool(description="Xuất toàn bộ một sheet của Google Sheets thành CSV đầy đủ (không cắt theo số ô), trả "
                             "nguyên văn CSV (dòng đầu là dòng đầu của sheet). sheet là tên sheet; chuỗi rỗng = sheet "
                             f"đầu tiên. Tối đa {MAX_EXPORT_BYTES} byte. Dùng cho phân tích trong sandbox (cAI lưu "
                             "kết quả thành file của run).",
                 annotations=READ_ONLY)
    def sheets_export(
        spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
        sheet: Annotated[str, Field(max_length=200, description="Tên sheet; chuỗi rỗng = sheet đầu tiên")],
        ctx: Context,
    ) -> CallToolResult:
        try:
            source = backend(ctx)
            meta = spreadsheet(source, spreadsheet_id)
            titles = source.sheet_titles(meta["file_id"])
            if not titles:
                return _error("invalid_argument", "spreadsheet không có sheet nào")
            title = sheet.strip() or titles[0]
            if title not in titles:
                return _error("invalid_argument", f"không có sheet '{title}'")
            data = _csv(source.values(meta["file_id"], _quoted(title)))
        except BackendError as error:
            return _error(error.code, error.message)
        if len(data) > MAX_EXPORT_BYTES:
            return _error("export_too_large", f"sheet '{title}' xuất ra {len(data)} byte, vượt trần {MAX_EXPORT_BYTES}")
        return CallToolResult(content=[TextContent(type="text", text=data.decode("utf-8"))])

    def spreadsheet(source: Any, spreadsheet_id: str) -> dict[str, Any]:
        meta = source.metadata(check_file_id(spreadsheet_id))
        if meta["mime_type"] != SHEET_MIME:
            raise BackendError("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
        return meta

    @server.tool(description="Thêm dòng vào cuối bảng của một Google Sheets (tool ghi). values là chuỗi JSON mảng hai "
                             f"chiều, ví dụ [[\"TCK-1002\", \"da_dong\"]]; tối đa {MAX_APPEND_ROWS} dòng, "
                             f"{MAX_WRITE_CELLS} ô. Giá trị ghi nguyên văn (không thành công thức).",
                 annotations=WRITE)
    def sheets_append_values(
        spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
        range: Annotated[str, Field(min_length=1, max_length=200, description="Bảng cần thêm dòng, ví dụ Sheet1!A:D")],  # noqa: A002
        values: Annotated[str, Field(min_length=2, max_length=MAX_VALUES_CHARS,
                                     description="Chuỗi JSON mảng hai chiều: các dòng cần thêm")],
        ctx: Context,
    ) -> CallToolResult:
        def action(source: Any) -> dict[str, Any]:
            rows = parse_grid(values, max_rows=MAX_APPEND_ROWS, max_cells=MAX_WRITE_CELLS)
            meta = spreadsheet(source, spreadsheet_id)
            result = source.append_values(meta["file_id"], range, rows)
            return {"spreadsheet_id": meta["file_id"], "name": meta["name"], "range": range, "link": meta["link"],
                    **result}

        return write(ctx, "sheets_append_values",
                     {"spreadsheet_id": spreadsheet_id, "range": range, "values": values}, action)

    @server.tool(description="Ghi đè giá trị ô trong một range có giới hạn của Google Sheets (tool ghi, mất giá trị cũ). "
                             "range có ô cụ thể (Sheet1!B2:D5, hoặc ô neo Sheet1!B2); values là chuỗi JSON mảng hai "
                             f"chiều nằm trong range; tối đa {MAX_UPDATE_CELLS} ô. Kết quả có previous_values (giá "
                             "trị/công thức cũ của cả range) để khôi phục.",
                 annotations=OVERWRITE)
    def sheets_update_values(
        spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
        range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1 có ô cụ thể, ví dụ Sheet1!B2:D5")],  # noqa: A002
        values: Annotated[str, Field(min_length=2, max_length=MAX_VALUES_CHARS,
                                     description="Chuỗi JSON mảng hai chiều: giá trị mới của các ô")],
        ctx: Context,
    ) -> CallToolResult:
        def action(source: Any) -> dict[str, Any]:
            rows = parse_grid(values, max_rows=MAX_UPDATE_CELLS, max_cells=MAX_UPDATE_CELLS)
            effective, n_rows, n_cols = bounded_range(range, rows)
            meta = spreadsheet(source, spreadsheet_id)
            # Đọc giá trị cũ (công thức giữ nguyên dạng công thức) ngay trước khi ghi đè.
            previous = _padded(source.values(meta["file_id"], effective, formulas=True), n_rows, n_cols)
            result = source.update_values(meta["file_id"], effective, rows)
            return {"spreadsheet_id": meta["file_id"], "name": meta["name"], "range": effective, "link": meta["link"],
                    **result, "previous_values": previous,
                    "restore_hint": "gọi sheets_update_values với range này và values = previous_values để khôi phục"}

        return write(ctx, "sheets_update_values",
                     {"spreadsheet_id": spreadsheet_id, "range": range, "values": values}, action)

    @server.tool(description="Tạo file mới trên Google Drive (tool ghi): kind document = Google Docs từ content là "
                             "text; spreadsheet = Google Sheets từ content là chuỗi JSON mảng hai chiều; text = file "
                             "text. folder_id rỗng = My Drive; thư mục phải được kết nối Google truy cập và có quyền "
                             "Editor.",
                 annotations=WRITE)
    def drive_create_file(
        name: Annotated[str, Field(min_length=1, max_length=MAX_NAME_CHARS, description="Tên file mới")],
        folder_id: Annotated[str, Field(max_length=200, description="file_id của thư mục đích; chuỗi rỗng = My Drive")],
        content: Annotated[str, Field(max_length=MAX_CREATE_CHARS, description="Nội dung file")],
        kind: Annotated[Literal["document", "spreadsheet", "text"], Field(description="Loại file cần tạo")],
        ctx: Context,
    ) -> CallToolResult:
        def action(source: Any) -> dict[str, Any]:
            if not name.strip() or any(ord(char) < 32 for char in name):
                raise BackendError("invalid_argument", "tên file không hợp lệ")
            folder = check_file_id(folder_id) if folder_id.strip() else None
            mime_type, upload_mime = CREATE_KINDS[kind]
            if kind == "spreadsheet":
                body = _csv(parse_grid(content, max_rows=MAX_WRITE_CELLS, max_cells=MAX_WRITE_CELLS, name="content"))
            else:
                body = content.encode("utf-8")
            created = source.create_file(name.strip(), mime_type, upload_mime, body, folder)
            return created | {"kind": kind, "folder_id": folder}

        return write(ctx, "drive_create_file",
                     {"name": name, "folder_id": folder_id, "content": content, "kind": kind}, action)

    _admin_routes(server, workspace, return_url)
    return server


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


# --- Endpoint quản trị + callback OAuth ---


def _admin_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _return_to(return_url: str, hint: str | None, result: str, reason: str | None = None) -> RedirectResponse:
    query = {key: value for key, value in (("connector", hint), ("oauth", result), ("reason", reason)) if value}
    separator = "&" if urllib.parse.urlsplit(return_url).query else "?"
    return RedirectResponse(f"{return_url}{separator}{urllib.parse.urlencode(query)}", status_code=303)


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><title>{html.escape(title)}</title></head>'
        f'<body style="font-family:sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem">'
        f"<h1>{html.escape(title)}</h1>{body}</body></html>", status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _admin_routes(server: MCPServer, workspace: Workspace, return_url: str) -> None:
    def org_of(request: Request) -> str | None:
        value = request.headers.get(ORG_HEADER)
        return value if value is not None and ORG_ID_RE.match(value) else None

    @server.custom_route("/admin/oauth/status", methods=["GET"], include_in_schema=False)
    async def status(request: Request) -> Response:
        org = org_of(request)
        if org is None:
            return _admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        return JSONResponse({"mode": workspace.mode, **workspace.status(org)})

    @server.custom_route("/admin/oauth/start", methods=["POST"], include_in_schema=False)
    async def start(request: Request) -> Response:
        org = org_of(request)
        if org is None:
            return _admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        if workspace.accounts is None:
            return _admin_error(409, "oauth_not_enabled", "server chạy chế độ service account, không có luồng OAuth")
        raw = await request.body()
        if len(raw) > MAX_ADMIN_BODY_BYTES:
            return _admin_error(413, "body_too_large", "body quá lớn")
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return _admin_error(400, "invalid_body", "body không phải JSON")
        hint = body.get("return_hint") if isinstance(body, dict) else None
        if hint is not None and not (isinstance(hint, str) and RETURN_HINT_RE.match(hint)):
            return _admin_error(400, "invalid_body", "return_hint không hợp lệ")
        try:
            url = workspace.accounts.start(org, hint)
        except OAuthError as error:
            return _admin_error(429, error.code, "quá nhiều phiên đăng nhập đang chờ")
        return JSONResponse({"authorization_url": url})

    @server.custom_route("/admin/oauth/disconnect", methods=["POST"], include_in_schema=False)
    async def disconnect(request: Request) -> Response:
        org = org_of(request)
        if org is None:
            return _admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        if workspace.accounts is None:
            return _admin_error(409, "oauth_not_enabled", "server chạy chế độ service account, không có luồng OAuth")
        result = await anyio.to_thread.run_sync(workspace.accounts.disconnect, org)
        return JSONResponse({"mode": workspace.mode, **result})

    @server.custom_route("/oauth/callback", methods=["GET"], include_in_schema=False)
    async def callback(request: Request) -> Response:
        if workspace.accounts is None:
            return _page("Không có luồng OAuth", "<p>Server chạy chế độ service account.</p>", 404)
        state = request.query_params.get("state", "")
        pending = workspace.accounts.sessions.consume(state) if state else None
        if pending is None:
            back = html.escape(return_url, quote=True)
            return _page("Phiên kết nối không hợp lệ",
                         "<p>Phiên đăng nhập không hợp lệ, đã được dùng hoặc đã hết hạn. Quay lại trang Kết nối của "
                         f'cAI và bấm Kết nối lần nữa.</p><p><a href="{back}">Về trang Kết nối</a></p>', 400)
        org, verifier, hint = pending
        error = request.query_params.get("error")
        if error:
            return _return_to(return_url, hint, "denied" if error == "access_denied" else "error",
                              None if error == "access_denied" else "google_error")
        code = request.query_params.get("code", "")
        if not code or len(code) > 2048:
            return _return_to(return_url, hint, "error", "missing_code")
        try:
            await anyio.to_thread.run_sync(workspace.accounts.complete, org, code, verifier)
        except OAuthError as failure:
            return _return_to(return_url, hint, "error", failure.code)
        print(f"[mcp-google] org {org}: đã kết nối tài khoản Google", file=sys.stderr)
        return _return_to(return_url, hint, "connected")

    @server.custom_route("/oauth/fake-consent", methods=["GET"], include_in_schema=False)
    async def fake_consent(request: Request) -> Response:
        if not isinstance(workspace, FakeWorkspace):
            return _page("Không tìm thấy", "", 404)
        state = request.query_params.get("state", "")
        if not state or workspace.accounts.sessions.peek(state) is None:
            return _page("Phiên kết nối không hợp lệ", "<p>Phiên đăng nhập không hợp lệ hoặc đã hết hạn.</p>", 400)
        allow = "/oauth/callback?" + urllib.parse.urlencode({"state": state, "code": f"fake-code-{time.time_ns()}"})
        deny = "/oauth/callback?" + urllib.parse.urlencode({"state": state, "error": "access_denied"})
        email = html.escape(workspace.fake_client.email)
        return _page("Google (giả lập) — cho phép cAI truy cập",
                     "<p><strong>Chế độ fake: không phải Google, không gọi Google.</strong></p>"
                     f"<p>Tài khoản: <code>{email}</code></p>"
                     "<p>cAI xin quyền: xem email, đọc Google Drive và Google Sheets; sửa Google Sheets và tạo file mới trên "
                     "Drive (tool ghi chỉ chạy sau khi con người duyệt).</p>"
                     f'<p><a href="{html.escape(allow, quote=True)}">Cho phép</a> · '
                     f'<a href="{html.escape(deny, quote=True)}">Từ chối</a></p>')


class BearerGuard:
    """ASGI: mọi request HTTP (trừ `PUBLIC_PATHS`) phải mang đúng bearer token chia sẻ; header org phải đúng dạng."""

    def __init__(self, app: Any, token: str) -> None:
        if not token:
            raise ValueError("thiếu token chia sẻ")
        self.app = app
        self._expected = f"Bearer {token}".encode("utf-8")

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("path") in PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        if not hmac.compare_digest(headers.get(b"authorization", b""), self._expected):
            await JSONResponse({"error": {"code": "unauthorized", "message": "thiếu hoặc sai bearer token"}},
                               status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        org = headers.get(ORG_HEADER.encode("ascii"))
        if org is not None and not ORG_ID_RE.match(org.decode("latin-1")):
            await _admin_error(400, "invalid_org", f"sai định dạng header {ORG_HEADER}")(scope, receive, send)
            return
        await self.app(scope, receive, send)


def build_app(workspace: Workspace, token: str, *, return_url: str = DEFAULT_RETURN_URL):
    # Stateless + JSON response như fixture: mỗi request độc lập, không giữ session.
    app = build_server(workspace, return_url=return_url).streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True, host="127.0.0.1")
    return BearerGuard(app, token)


# --- Cấu hình từ env ---


def resolve_mode(*, auth: str | None = None, fake: bool = False, key_file: str | None = None) -> str:
    """`--auth`/`CAI_GOOGLE_MCP_AUTH` nếu có; `--fake`/`CAI_GOOGLE_MCP_FAKE=1` → fake; chỉ có key file → service
    account (hành vi Spec 016); còn lại → oauth."""
    explicit = (auth or os.environ.get(AUTH_ENV, "")).strip().lower()
    if explicit:
        if explicit not in MODES:
            raise SystemExit(f"{AUTH_ENV} phải là một trong {', '.join(MODES)}")
        return explicit
    if fake or os.environ.get(FAKE_ENV, "").strip().lower() in {"1", "true"}:
        return "fake"
    if key_file or os.environ.get(KEY_FILE_ENV, "").strip():
        return "service_account"
    return "oauth"


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Thiếu {name}. Xem docs/guides/google-drive-mcp-setup.md")
    return value


def workspace_from_env(mode: str, *, port: int = DEFAULT_PORT, key_file: str | None = None) -> Workspace:
    if mode == "fake":
        return FakeWorkspace(f"http://127.0.0.1:{port}")
    if mode == "service_account":
        path = key_file or _required(KEY_FILE_ENV)
        try:
            token = ServiceAccountToken.from_file(Path(path))
        except BackendError as error:
            raise SystemExit(f"{KEY_FILE_ENV}: {error.message}") from None
        print(f"[mcp-google] service account: {token.client_email}", file=sys.stderr)
        return ServiceAccountWorkspace(GoogleApiBackend(token), token.client_email)
    client = GoogleOAuthClient(_required(CLIENT_ID_ENV), _required(CLIENT_SECRET_ENV),
                               os.environ.get(REDIRECT_URI_ENV, "").strip() or DEFAULT_REDIRECT_URI)
    raw_path = os.environ.get(STORE_FILE_ENV, "").strip()
    path = Path(raw_path) if raw_path else DEFAULT_STORE_FILE
    path = path if path.is_absolute() else REPO_ROOT / path
    try:
        store = EncryptedFileTokenStore(path, _required(STORE_KEY_ENV))
    except OAuthError as error:
        hint = {"store_key_invalid": f"{STORE_KEY_ENV} không phải khóa Fernet hợp lệ",
                "store_unreadable": f"không giải mã được {path.name} bằng {STORE_KEY_ENV} (sai khóa hoặc file hỏng)"}
        raise SystemExit(hint.get(error.code, error.code)) from None
    return OAuthWorkspace(OrgAccounts(client, store))


def backend_from_env(*, fake: bool = False, key_file: str | None = None) -> Any:
    """Tương thích Spec 016: backend fake hoặc service account (không dùng cho chế độ oauth)."""
    mode = resolve_mode(fake=fake, key_file=key_file)
    if mode == "fake":
        return FakeBackend()
    if mode != "service_account":
        raise SystemExit(f"Thiếu {KEY_FILE_ENV} (đường dẫn file key service account); hoặc chạy --fake. "
                         "Xem docs/guides/google-drive-mcp-setup.md")
    return workspace_from_env("service_account", key_file=key_file).backend_for(None)


class GoogleServer:
    """Chạy server trong thread (test); `url` là endpoint MCP. Mặc định chế độ fake.

    `token` mặc định lấy `CAI_GOOGLE_MCP_SHARED_TOKEN` của môi trường (test đặt một giá trị tổng hợp).
    """

    def __init__(self, workspace: Workspace | None = None, port: int = 0, *, token: str | None = None,
                 return_url: str = DEFAULT_RETURN_URL) -> None:
        self.workspace = workspace or FakeWorkspace()
        self.token = token or os.environ.get(SHARED_TOKEN_ENV, "").strip()
        if not self.token:
            raise RuntimeError(f"cần token chia sẻ ({SHARED_TOKEN_ENV})")
        self._config = uvicorn.Config(build_app(self.workspace, self.token, return_url=return_url), host="127.0.0.1",
                                      port=port, log_level="warning", lifespan="on")
        self._server = uvicorn.Server(self._config)
        self._thread: threading.Thread | None = None

    @property
    def accounts(self) -> OrgAccounts | None:
        return self.workspace.accounts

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
        if isinstance(self.workspace, FakeWorkspace):
            self.workspace.fake_client.public_origin = self.origin
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(workspace: Workspace | None = None, port: int = 0, **kwargs: Any) -> GoogleServer:
    return GoogleServer(workspace, port, **kwargs).start()


def load_env_file(path: Path) -> list[str]:
    """Nạp `KEY=VALUE` (bỏ dòng trống/`#`, bỏ nháy bao ngoài) cho biến chưa có trong môi trường; trả tên đã nạp."""
    loaded = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip().removeprefix("export ").strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if name and value and not os.environ.get(name):
            os.environ[name] = value
            loaded.append(name)
    return loaded


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP server Google Drive/Sheets cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--auth", choices=MODES, help=f"chế độ xác thực với Google (mặc định {AUTH_ENV} hoặc oauth)")
    parser.add_argument("--fake", action="store_true", help=f"= --auth fake (hoặc {FAKE_ENV}=1): dữ liệu tổng hợp, "
                                                            "OAuth giả, không gọi Google")
    parser.add_argument("--key-file", help=f"file key service account (mặc định {KEY_FILE_ENV})")
    parser.add_argument("--env-file", help=f"file env riêng của server (mặc định {ENV_FILE_ENV} hoặc "
                                           ".local/mcp_google/server.env nếu có)")
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Server chỉ lắng nghe trên loopback")
    env_file = args.env_file or os.environ.get(ENV_FILE_ENV, "").strip()
    env_path = Path(env_file) if env_file else DEFAULT_ENV_FILE
    env_path = env_path if env_path.is_absolute() else REPO_ROOT / env_path
    if env_file and not env_path.is_file():
        raise SystemExit(f"không có file env {env_path}")
    if env_path.is_file():
        names = load_env_file(env_path)
        print(f"[mcp-google] đọc {len(names)} biến từ {env_path.name}", file=sys.stderr)
    token = _required(SHARED_TOKEN_ENV)
    mode = resolve_mode(auth=args.auth, fake=args.fake, key_file=args.key_file)
    workspace = workspace_from_env(mode, port=args.port, key_file=args.key_file)
    return_url = os.environ.get(RETURN_URL_ENV, "").strip() or DEFAULT_RETURN_URL
    if mode == "fake":
        print("[mcp-google] chế độ fake: dữ liệu tổng hợp + OAuth giả, không gọi Google", file=sys.stderr)
    else:
        print(f"[mcp-google] chế độ {mode}; trang trả về sau khi kết nối: {return_url}", file=sys.stderr)
    uvicorn.run(build_app(workspace, token, return_url=return_url), host=args.host, port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
