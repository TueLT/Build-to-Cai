"""MCP server Google Drive/Sheets chỉ đọc cho cAI (Spec 016 §1, Spec 018), Streamable HTTP trên loopback.

Tool (chỉ đọc, `readOnlyHint: true`; không có tool ghi):

- `drive_search(query, max_results)`: file khớp tên/nội dung → tên, mime type, `file_id`, `modified_time`, link.
- `drive_read(file_id)`: Google Docs → text; Google Sheets → giá trị các sheet; file text/markdown/csv →
  nội dung; loại khác → lỗi có cấu trúc `unsupported_file_type`.
- `sheets_read(spreadsheet_id, range)`: giá trị ô theo A1 (`Sheet1!A1:C10`).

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
import hmac
import html
import json
import os
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Annotated, Any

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
    ServiceAccountToken, check_file_id,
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


# --- Chế độ xác thực với Google ---


class Workspace:
    """Nguồn dữ liệu theo org. `accounts` = tài khoản OAuth theo org (None ở chế độ service account)."""

    mode = "oauth"

    def __init__(self, accounts: OrgAccounts | None) -> None:
        self.accounts = accounts

    def backend_for(self, org_id: str | None) -> Any:
        raise NotImplementedError

    def status(self, org_id: str) -> dict[str, Any]:
        assert self.accounts is not None
        return self.accounts.status(org_id)


class OAuthWorkspace(Workspace):
    mode = "oauth"

    def backend_for(self, org_id: str | None) -> Any:
        assert self.accounts is not None
        return GoogleApiBackend(OrgAccessToken(self.accounts, check_org_id(org_id)))


class FakeWorkspace(Workspace):
    """Dữ liệu tổng hợp + luồng OAuth giả: org phải "kết nối" trước khi tool trả dữ liệu, như chế độ oauth."""

    mode = "fake"

    def __init__(self, public_origin: str = f"http://127.0.0.1:{DEFAULT_PORT}") -> None:
        self.fake_client = FakeOAuthClient(public_origin)
        super().__init__(OrgAccounts(self.fake_client, MemoryTokenStore()))
        self.data = FakeBackend()

    def backend_for(self, org_id: str | None) -> Any:
        assert self.accounts is not None
        self.accounts.access_token(check_org_id(org_id))  # chưa kết nối / hết hạn → lỗi có cấu trúc
        return self.data


class ServiceAccountWorkspace(Workspace):
    """Spec 016: một service account cho mọi org; không có luồng OAuth."""

    mode = "service_account"

    def __init__(self, backend: Any, email: str) -> None:
        super().__init__(None)
        self._backend = backend
        self.email = email

    def backend_for(self, org_id: str | None) -> Any:
        return self._backend

    def status(self, org_id: str) -> dict[str, Any]:
        return {"status": "connected", "email": self.email}


# --- MCP tools ---


def build_server(workspace: Workspace, *, return_url: str = DEFAULT_RETURN_URL) -> MCPServer:
    server = MCPServer(name="cai-google-workspace", version="1.1.0", log_level="WARNING")

    def backend(ctx: Context) -> Any:
        headers = ctx.headers or {}
        return workspace.backend_for(headers.get(ORG_HEADER))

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
                     "<p>cAI xin quyền: xem email, <em>chỉ đọc</em> Google Drive và Google Sheets.</p>"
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
    parser = argparse.ArgumentParser(description="MCP server Google Drive/Sheets chỉ đọc cho cAI")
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
