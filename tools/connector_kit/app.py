"""Dựng MCP server connector theo chuẩn (Spec 130 §1–§4): tool, giao thức quản trị tài khoản, callback OAuth.

`ConnectorApp` gói `MCPServer` của SDK với:

- **Bearer chia sẻ** (`BearerGuard`): mọi request trừ callback OAuth, `/oauth/fake-consent`, `/healthz` phải mang
  `Authorization: Bearer <token>` (cùng giá trị với biến `auth_ref` của mục danh mục cAI); header `X-Cai-Org-Id`,
  `X-Cai-Subject-Id`, `X-Cai-Connector-Id`, `X-Cai-Account-Mode` phải đúng dạng.
- **Chế độ tài khoản** (Spec 175 §4): tool tên thường đọc `X-Cai-Account-Mode`; `personal` → bắt buộc `X-Cai-Subject-Id`
  và dùng tài khoản của subject (không bao giờ dùng tài khoản của tổ chức thay); `shared` hoặc thiếu header (cAI cũ) →
  tài khoản của tổ chức. Tool đăng ký `personal=True` luôn dùng tài khoản của subject.
- **Lời gọi tool** (`read` / `write`): chọn tài khoản theo đối số `account` (bỏ trống = mặc định), lấy access token còn
  hạn, ghi nhận sức khỏe; lỗi thành kết quả `isError` JSON `{"error": {"code", "message"}}` (mã ở `errors`). Tool ghi
  kiểm scope ghi và đi qua sổ chống trùng (`ledger`) theo `cai/idempotency_key` trong `_meta`. Org có trần chi tiêu
  (Spec 135, `spend`): tool ghi có bản xem trước được dựng lại bản xem trước lúc ghi và bị từ chối
  (`spend_cap_exceeded`) khi khoản chi cam kết vượt trần; bản xem trước kèm trần và `blocked`.
- **Giao thức quản trị** (bearer + `X-Cai-Org-Id`; product chọn theo `X-Cai-Connector-Id` hoặc `connector` trong
  body/query, server một product thì không cần):

| Request | Kết quả |
| --- | --- |
| `GET /admin/oauth/status[?subject=]` | tài khoản mặc định: `{"status", "email", "label", "write_access", "accounts", "health"}` (giao thức Spec 018) |
| `GET /admin/accounts[?subject=]` | `{"accounts": [view]}` (view: `accounts.AccountManager._view`) |
| `POST /admin/oauth/start` `{return_hint, subject?, account_id?, expected_email?, return_path?}` | `{"authorization_url"}`; `account_id` = kết nối lại đúng tài khoản đó |
| `POST /admin/oauth/disconnect` `{subject?, account_id?}` | thu hồi + xóa một tài khoản (hoặc mọi tài khoản khi không có `account_id`) |
| `POST /admin/accounts/default` `{subject?, account_id}` | đặt tài khoản mặc định |
| `GET /admin/oauth/subjects` | `{"subjects": [{"subject", "status", "email", "write_access"}]}` |
| `GET /admin/assets?account_id=&kind=` | tài sản của tài khoản (Page, ad account kèm tiền tệ…) nếu product có `assets`; tài sản có trần chi tiêu kèm `monthly_cap` |
| `GET /admin/spend-caps` | `{"caps": [{"ad_account_id", "monthly_cap", "currency", "updated_at"}]}` (Spec 135) |
| `POST /admin/spend-caps` `{ad_account_id, monthly_cap}` | đặt trần tháng cho một tài khoản quảng cáo đã có trong tài sản đã lưu (tiền tệ theo tài sản); `monthly_cap` null = bỏ trần |
| `POST /admin/oauth/forget-org` | xóa dữ liệu org: thu hồi + xóa mọi tài khoản của org ở mọi product |

- `/oauth/<slug>/callback` và `/oauth/callback` (nhà cung cấp chuyển trình duyệt về, nhận `code` hoặc `auth_code`;
  `slug` riêng mỗi server để CDN/ALB định tuyến `/oauth/<slug>/*` khi nhiều server chung một domain),
  `/oauth/fake-consent` (chỉ chế
  độ fake: màn đồng ý giả với vài danh tính tổng hợp để thử nhiều tài khoản), `/healthz` (health check của container).
"""

import hmac
import html
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Protocol

import anyio
import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from connector_kit import errors, spend
from connector_kit.accounts import (
    ACCOUNT_ID_RE, ORG_ID_RE, PURPOSE_LOGIN, RETURN_HINT_RE, SUBJECT_ID_RE, AccessSession, AccountManager,
    PendingLogin, StateSealer, check_return_path, check_subject,
)
from connector_kit.vault import VAULT_ENV
from connector_kit.errors import ConnectorError, OAuthFlowError
from connector_kit.ledger import MemoryLedger, WriteLedger, fingerprint

MCP_PATH = "/mcp"
ORG_HEADER = "x-cai-org-id"
SUBJECT_HEADER = "x-cai-subject-id"
CONNECTOR_HEADER = "x-cai-connector-id"
ACCOUNT_MODE_HEADER = "x-cai-account-mode"
ACCOUNT_MODE_RE = re.compile(r"^(personal|shared)$")
PUBLIC_PATHS = frozenset({"/oauth/callback", "/oauth/fake-consent", "/healthz"})
SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
MAX_ADMIN_BODY_BYTES = 4096
IDEMPOTENCY_META_KEY = "cai/idempotency_key"
ALLOWED_HOSTS_ENV = "CAI_MCP_ALLOWED_HOSTS"
STATE_KEY_ENV = "CAI_CONNECTOR_STATE_KEY"
ENVIRONMENT_ENV = "CAI_ENV"
CONNECTOR_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
# Lỗi do tài khoản/nhà cung cấp (không phải do đối số): ghi vào sức khỏe tài khoản.
HEALTH_CODES = frozenset({errors.RATE_LIMITED, errors.PROVIDER_UNAVAILABLE, errors.PROVIDER_ERROR,
                          errors.OUTCOME_UNKNOWN, errors.PERMISSION_DENIED})

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Ghi ra ngoài (đăng bài, trả lời bình luận, tạo chiến dịch): người ngoài thấy / tiêu tiền → luôn cần người duyệt.
PUBLISH = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
# Đặt giá trị tuyệt đối (trạng thái, ngân sách, tên) trên tài sản đang chạy: idempotent, chạm người ngoài/tiền.
UPDATE_LIVE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
# Xóa/ẩn nội dung công khai: không hoàn tác được bằng API.
DELETE_LIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=True)
# Ghi không công khai (bản nháp gửi vào hộp thư của chính người tạo).
PRIVATE_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False,
                                open_world_hint=False)

AccountArg = Annotated[str, Field(max_length=320, description=(
    "Tài khoản đã kết nối dùng cho lời gọi này: account_id, nhãn (email/tên) hoặc id phía nền tảng; để trống = tài "
    "khoản mặc định. Danh sách ở tool *_list_accounts."))]


def ok(payload: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))])


def failed(error: ConnectorError) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(error.body(), ensure_ascii=False))],
                          is_error=True)


def idempotency_key(ctx: Context | None) -> str | None:
    meta = getattr(ctx.request_context, "meta", None) if ctx is not None else None
    value = meta.get(IDEMPOTENCY_META_KEY) if isinstance(meta, dict) else None
    return value if isinstance(value, str) and 0 < len(value) <= 200 else None


def parse_json_arg(value: str, name: str, *, kind: type = dict, max_chars: int = 20000) -> Any:
    """Đối số chuỗi JSON (cAI chỉ nhận inputSchema phẳng gồm scalar)."""
    if len(value) > max_chars:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} dài quá {max_chars} ký tự")
    try:
        parsed = json.loads(value) if value else kind()
    except ValueError:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} phải là chuỗi JSON hợp lệ") from None
    if not isinstance(parsed, kind):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} phải là JSON {kind.__name__}")
    return parsed


class FakeConsent(Protocol):
    """Nhà cung cấp giả (simulator) cho màn đồng ý giả."""

    def identities(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]: ...

    def issue_code(self, product: str, identity_id: str, scopes: tuple[str, ...]) -> str: ...


AssetLister = Callable[[AccessSession, str | None], list[dict[str, Any]]]
PreviewBuilder = Callable[[AccessSession, dict[str, Any]], dict[str, Any]]


@dataclass
class CallContext:
    org_id: str
    subject: str | None


class ConnectorApp:
    def __init__(self, *, name: str, version: str, products: dict[str, AccountManager], token: str,
                 return_url: str, fake: FakeConsent | None = None, ledger: WriteLedger | None = None,
                 assets: dict[str, AssetLister] | None = None, log_prefix: str | None = None,
                 slug: str | None = None) -> None:
        if not token:
            raise ValueError("thiếu token chia sẻ")
        self.slug = slug or name.removeprefix("cai-")
        if not SLUG_RE.match(self.slug):
            raise ValueError(f"slug không hợp lệ: {self.slug}")
        self.callback_path = f"/oauth/{self.slug}/callback"
        # Đường không cần bearer (trình duyệt mở thẳng): callback OAuth, màn đồng ý giả, healthz; server thêm trang của
        # mình (vd. Google Picker) trước khi gọi `asgi()`.
        self.public_paths = set(PUBLIC_PATHS) | {self.callback_path}
        self.name = name
        self.products = products
        self.token = token
        self.return_url = return_url
        self.fake = fake
        self.ledger = ledger or MemoryLedger()
        self.assets = assets or {}
        # Bản xem trước theo tool ghi (`register_preview`): thẻ duyệt và kiểm trần chi tiêu lúc ghi dùng chung.
        self.previews: dict[str, tuple[str, PreviewBuilder]] = {}
        self.log_prefix = log_prefix or f"[{name}]"
        self.server = MCPServer(name=name, version=version, log_level="WARNING")
        self._admin_routes()

    # --- Lời gọi tool ---

    def call_context(self, ctx: Context, *, personal: bool = False) -> CallContext:
        headers = ctx.headers or {}
        # Spec 175 §4: cAI gửi chế độ của org cho mọi lời gọi; tool tên thường ở chế độ `personal` dùng tài khoản subject.
        personal = personal or headers.get(ACCOUNT_MODE_HEADER) == "personal"
        org = headers.get(ORG_HEADER)
        if org is None or not ORG_ID_RE.match(org):
            raise ConnectorError(errors.NOT_CONNECTED, f"thiếu hoặc sai header {ORG_HEADER} của cAI")
        subject = check_subject(headers.get(SUBJECT_HEADER)) if personal else None
        if personal and subject is None:
            raise ConnectorError(errors.SUBJECT_MISSING, "tool cá nhân cần header X-Cai-Subject-Id của cAI")
        return CallContext(org, subject)

    def read(self, ctx: Context, product: str, account: str, action: Callable[[AccessSession], dict[str, Any]], *,
             personal: bool = False) -> CallToolResult:
        manager = self.products[product]
        session: AccessSession | None = None
        try:
            call = self.call_context(ctx, personal=personal)
            session = manager.access(call.org_id, call.subject, account or None)
            payload = action(session)
        except ConnectorError as error:
            if session is not None and error.code in HEALTH_CODES:
                manager.note_error(session.key, error.code, retry_after=error.retry_after)
            return failed(error)
        manager.note_ok(session.key)
        return ok(payload | {"account": {"account_id": session.account_id, "label": session.label}})

    def write(self, ctx: Context, product: str, account: str, tool: str, args: dict[str, Any],
              action: Callable[[AccessSession], dict[str, Any]], *, personal: bool = False) -> CallToolResult:
        """Tool ghi: scope ghi + sổ chống trùng theo idempotency key (phân biệt tài khoản); không ghi một phần."""
        manager = self.products[product]
        session: AccessSession | None = None
        try:
            call = self.call_context(ctx, personal=personal)
            session = manager.access(call.org_id, call.subject, account or None, write=True)
            key = idempotency_key(ctx)
            current, org = session, call.org_id

            def run() -> dict[str, Any]:
                # Trong sổ chống trùng: lần gửi lại một lệnh đã xong vẫn trả kết quả cũ dù trần đã đổi.
                try:
                    self.check_spend(product, org, tool, args, current)
                except ConnectorError:
                    raise
                except Exception as error:  # lỗi lúc dựng lại bản xem trước: chưa gửi gì, slot không thành `unknown`
                    print(f"{self.log_prefix} {tool}: không kiểm được trần chi tiêu ({type(error).__name__})",
                          file=sys.stderr)
                    raise ConnectorError(errors.PROVIDER_ERROR, "không kiểm được trần chi tiêu; chưa gửi lệnh ghi, "
                                                                "thử lại sau") from None
                return action(current)

            if key is None:
                payload, replayed = run(), False
            else:
                payload, replayed = self.ledger.run((product, current.key, key), fingerprint(tool, args), run)
        except ConnectorError as error:
            if session is not None and error.code in HEALTH_CODES:
                manager.note_error(session.key, error.code, retry_after=error.retry_after)
            return failed(error)
        manager.note_ok(session.key)
        return ok(payload | {"account": {"account_id": session.account_id, "label": session.label}}
                  | ({"replayed": True} if replayed else {}))

    def check_spend(self, product: str, org_id: str, tool: str, args: dict[str, Any], session: AccessSession) -> None:
        """Trần chi tiêu (Spec 135): org có trần cho product này → dựng lại bản xem trước của tool (đọc trạng thái hiện
        tại) và từ chối khi khoản cam kết vượt trần. Org không có trần: không đọc thêm gì."""
        entry = self.previews.get(tool)
        if entry is None or entry[0] != product:
            return
        found = spend.caps(self.products[product], org_id)
        if not found:
            return
        problem = spend.exceeded(entry[1](session, args).get("spend"), found)
        if problem is not None:
            raise problem

    def register_list_accounts(self, name: str, product: str, *, personal: bool = False) -> None:
        manager = self.products[product]

        @self.server.tool(name=name, description=(
            f"Liệt kê các tài khoản {manager.product.title} đã kết nối"
            f"{' của chính người dùng' if personal else ' của tổ chức'}: account_id, nhãn, tài khoản mặc định và tình "
            "trạng (ok, reauth_required, missing_scopes, expiring, rate_limited, degraded). Dùng account_id hoặc nhãn "
            "cho đối số `account` của các tool khác."), annotations=READ_ONLY)
        def list_accounts(ctx: Context) -> CallToolResult:
            try:
                call = self.call_context(ctx, personal=personal)
                views = manager.accounts(call.org_id, call.subject)
            except ConnectorError as error:
                return failed(error)
            return ok({"accounts": [{"account_id": view["account_id"], "label": view["label"],
                                     "default": view["default"], "health": view["health"]["state"],
                                     "write_access": view["write_access"]} for view in views]})

    def register_preview(self, name: str, previews: dict[str, tuple[str, PreviewBuilder]]) -> None:
        """Tool xem trước (dry-run) cho thẻ duyệt (Spec 032 §3): `previews[tool] = (product, fn(session, args))`; chỉ đọc.
        Khối `spend` kèm trần chi tiêu của org (`cai_monthly_cap`) và `blocked` khi vượt (Spec 135)."""
        self.previews.update(previews)

        @self.server.tool(name=name, description=(
            "Xem trước lời gọi tool ghi (không ghi gì): trạng thái hiện tại, thay đổi sẽ áp dụng, ai nhìn thấy, và khoản "
            "chi cam kết nếu có. cAI gọi khi tạo đề xuất để thẻ duyệt hiện cho người duyệt."), annotations=READ_ONLY)
        def preview(tool: Annotated[str, Field(min_length=1, max_length=128, description="Tên tool ghi")],
                    args: Annotated[str, Field(max_length=20000, description="Đối số của tool ghi (chuỗi JSON)")],
                    ctx: Context) -> CallToolResult:
            entry = previews.get(tool)
            if entry is None:
                return failed(ConnectorError(errors.INVALID_ARGUMENT, f"không có bản xem trước cho tool '{tool}'"))
            product, build = entry
            try:
                parsed = parse_json_arg(args, "args")
            except ConnectorError as error:
                return failed(error)
            account = parsed.get("account") if isinstance(parsed.get("account"), str) else ""

            def view(session: AccessSession) -> dict[str, Any]:
                built = {"tool": tool, **build(session, parsed)}
                found = spend.caps(self.products[product], self.call_context(ctx).org_id) if "spend" in built else {}
                return spend.annotate(built, found) if found else built

            return self.read(ctx, product, account, view)

    def flatten_schemas(self) -> None:
        """Bỏ `default` khỏi inputSchema (cAI chỉ nhận tập con không `default`); tham số tùy chọn vẫn không bắt buộc."""
        for tool in self.server._tool_manager.list_tools():  # noqa: SLF001 — SDK không có API công khai để sửa schema
            for spec in tool.parameters.get("properties", {}).values():
                spec.pop("default", None)

    # --- Giao thức quản trị ---

    def _product_of(self, request: Request, body: dict[str, Any] | None = None) -> AccountManager | None:
        wanted = request.headers.get(CONNECTOR_HEADER) or request.query_params.get("connector") \
            or (body or {}).get("connector") or (body or {}).get("return_hint")
        if isinstance(wanted, str) and wanted:
            for manager in self.products.values():
                if wanted in manager.product.connector_ids or wanted == manager.product.product_id:
                    return manager
            return None
        return next(iter(self.products.values())) if len(self.products) == 1 else None

    def _admin_routes(self) -> None:
        server = self.server

        def org_of(request: Request) -> str | None:
            value = request.headers.get(ORG_HEADER)
            return value if value is not None and ORG_ID_RE.match(value) else None

        async def body_of(request: Request) -> dict[str, Any] | Response:
            raw = await request.body()
            if len(raw) > MAX_ADMIN_BODY_BYTES:
                return admin_error(413, "body_too_large", "body quá lớn")
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return admin_error(400, "invalid_body", "body không phải JSON")
            return body if isinstance(body, dict) else admin_error(400, "invalid_body", "body phải là JSON object")

        def subject_from(value: Any) -> str | None | Response:
            if value is None or value == "":
                return None
            if not isinstance(value, str) or not SUBJECT_ID_RE.match(value):
                return admin_error(400, "invalid_subject", "subject không hợp lệ")
            return value

        def account_from(value: Any) -> str | None | Response:
            if value is None or value == "":
                return None
            if not isinstance(value, str) or not ACCOUNT_ID_RE.match(value):
                return admin_error(400, "invalid_account", "account_id không hợp lệ")
            return value

        def resolve(request: Request, body: dict[str, Any] | None = None) -> tuple[str, AccountManager] | Response:
            org = org_of(request)
            if org is None:
                return admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
            manager = self._product_of(request, body)
            if manager is None:
                return admin_error(400, "unknown_connector", "không xác định được connector (X-Cai-Connector-Id)")
            return org, manager

        @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
        async def healthz(request: Request) -> Response:
            return JSONResponse({"status": "ok"})

        @server.custom_route("/admin/oauth/status", methods=["GET"], include_in_schema=False)
        async def status(request: Request) -> Response:
            found = resolve(request)
            if isinstance(found, Response):
                return found
            org, manager = found
            subject = subject_from(request.query_params.get("subject"))
            if isinstance(subject, Response):
                return subject
            view = await anyio.to_thread.run_sync(manager.status, org, subject)
            return JSONResponse({"mode": self.mode, **view})

        @server.custom_route("/admin/accounts", methods=["GET"], include_in_schema=False)
        async def accounts(request: Request) -> Response:
            found = resolve(request)
            if isinstance(found, Response):
                return found
            org, manager = found
            subject = subject_from(request.query_params.get("subject"))
            if isinstance(subject, Response):
                return subject
            views = await anyio.to_thread.run_sync(manager.accounts, org, subject)
            return JSONResponse({"mode": self.mode, "product": manager.product.product_id,
                                 "multi_account": manager.product.max_accounts > 1, "accounts": views})

        @server.custom_route("/admin/oauth/subjects", methods=["GET"], include_in_schema=False)
        async def subjects(request: Request) -> Response:
            found = resolve(request)
            if isinstance(found, Response):
                return found
            org, manager = found

            def collect() -> list[dict[str, Any]]:
                listed = []
                for item in manager.subjects(org):
                    view = manager.status(org, item)
                    listed.append({"subject": item, "status": view["status"], "email": view["email"],
                                   "write_access": view["write_access"]})
                return listed

            return JSONResponse({"mode": self.mode, "subjects": await anyio.to_thread.run_sync(collect)})

        @server.custom_route("/admin/oauth/start", methods=["POST"], include_in_schema=False)
        async def start(request: Request) -> Response:
            body = await body_of(request)
            if isinstance(body, Response):
                return body
            found = resolve(request, body)
            if isinstance(found, Response):
                return found
            org, manager = found
            hint = body.get("return_hint")
            if hint is not None and not (isinstance(hint, str) and RETURN_HINT_RE.match(hint)):
                return admin_error(400, "invalid_body", "return_hint không hợp lệ")
            subject = subject_from(body.get("subject"))
            account = account_from(body.get("account_id"))
            for value in (subject, account):
                if isinstance(value, Response):
                    return value
            expected = body.get("expected_email")
            if expected is not None and not (isinstance(expected, str) and 3 <= len(expected) <= 320
                                             and "@" in expected and subject is not None):
                return admin_error(400, "invalid_body", "expected_email chỉ dùng cho tài khoản cá nhân và phải là email")
            try:
                return_path = check_return_path(body.get("return_path"))
                url = manager.start(org, subject, return_hint=hint, account_id=account,
                                    expected_label=expected.lower() if isinstance(expected, str) else None,
                                    return_path=return_path)
            except ValueError as invalid:
                return admin_error(400, "invalid_body", str(invalid))
            except ConnectorError as error:
                return admin_error(404, error.code, error.message)
            return JSONResponse({"authorization_url": url})

        @server.custom_route("/admin/oauth/disconnect", methods=["POST"], include_in_schema=False)
        async def disconnect(request: Request) -> Response:
            body = await body_of(request)
            if isinstance(body, Response):
                return body
            found = resolve(request, body)
            if isinstance(found, Response):
                return found
            org, manager = found
            subject = subject_from(body.get("subject"))
            account = account_from(body.get("account_id"))
            for value in (subject, account):
                if isinstance(value, Response):
                    return value
            result = await anyio.to_thread.run_sync(manager.disconnect, org, subject, account)
            return JSONResponse({"mode": self.mode, "status": "not_connected" if account is None else None,
                                 "email": None, **result})

        @server.custom_route("/admin/accounts/default", methods=["POST"], include_in_schema=False)
        async def set_default(request: Request) -> Response:
            body = await body_of(request)
            if isinstance(body, Response):
                return body
            found = resolve(request, body)
            if isinstance(found, Response):
                return found
            org, manager = found
            subject = subject_from(body.get("subject"))
            account = account_from(body.get("account_id"))
            for value in (subject, account):
                if isinstance(value, Response):
                    return value
            if account is None:
                return admin_error(400, "invalid_account", "thiếu account_id")
            try:
                await anyio.to_thread.run_sync(manager.set_default, org, subject, account)
            except ConnectorError as error:
                return admin_error(404, error.code, error.message)
            return JSONResponse({"default": account})

        @server.custom_route("/admin/assets", methods=["GET"], include_in_schema=False)
        async def assets(request: Request) -> Response:
            found = resolve(request)
            if isinstance(found, Response):
                return found
            org, manager = found
            lister = self.assets.get(manager.product.product_id)
            if lister is None:
                return admin_error(404, "no_assets", "connector này không có danh sách tài sản")
            subject = subject_from(request.query_params.get("subject"))
            account = account_from(request.query_params.get("account_id"))
            for value in (subject, account):
                if isinstance(value, Response):
                    return value
            kind = request.query_params.get("kind") or None

            def collect() -> dict[str, Any]:
                session = manager.access(org, subject, account)
                items = lister(session, kind)
                if kind is None:  # danh sách lọc theo loại không thay danh sách đầy đủ đã lưu
                    manager.update_assets(session.key, items)
                manager.note_ok(session.key)
                found = spend.caps(manager, org) if subject is None else {}
                return {"account_id": session.account_id, "assets": [
                    item | {"monthly_cap": found[str(item.get("id"))]["monthly_cap"]}
                    if str(item.get("id")) in found else item for item in items]}

            try:
                return JSONResponse(await anyio.to_thread.run_sync(collect))
            except ConnectorError as error:
                return JSONResponse(error.body(), status_code=409 if error.code in errors.ACCOUNT_CODES else 502)

        def cap_view(ad_account_id: str, cap: dict[str, Any]) -> dict[str, Any]:
            return {"ad_account_id": ad_account_id, "monthly_cap": cap["monthly_cap"], "currency": cap.get("currency"),
                    "updated_at": cap.get("updated_at")}

        @server.custom_route("/admin/spend-caps", methods=["GET"], include_in_schema=False)
        async def list_spend_caps(request: Request) -> Response:
            found = resolve(request)
            if isinstance(found, Response):
                return found
            org, manager = found
            listed = await anyio.to_thread.run_sync(spend.caps, manager, org)
            return JSONResponse({"caps": [cap_view(key, value) for key, value in sorted(listed.items())]})

        @server.custom_route("/admin/spend-caps", methods=["POST"], include_in_schema=False)
        async def set_spend_cap(request: Request) -> Response:
            body = await body_of(request)
            if isinstance(body, Response):
                return body
            found = resolve(request, body)
            if isinstance(found, Response):
                return found
            org, manager = found
            ad_account = body.get("ad_account_id")
            if not isinstance(ad_account, str) or not spend.AD_ACCOUNT_RE.match(ad_account):
                return admin_error(400, "invalid_ad_account", "ad_account_id không hợp lệ")
            try:
                amount = spend.check_amount(body.get("monthly_cap"))
            except ValueError as invalid:
                return admin_error(400, "invalid_cap", str(invalid))

            def store() -> dict[str, Any] | Response:
                # Chỉ tài khoản quảng cáo đã thấy trong tài sản của một tài khoản org (tiền tệ lấy từ đó, không tin body).
                asset = next((item for _, record in manager.records(org) for item in record.get("assets") or []
                              if isinstance(item, dict) and item.get("id") == ad_account and item.get("currency")),
                             None)
                if asset is None and amount is not None:
                    return admin_error(404, "asset_not_found", (
                        "không thấy tài khoản quảng cáo này trong tài sản đã tải của org; mở danh sách tài sản trước"))
                try:
                    stored = spend.set_cap(manager, org, ad_account, amount, str((asset or {}).get("currency") or ""))
                except ConnectorError as error:
                    return admin_error(400, error.code, error.message)
                return {"ad_account_id": ad_account, "monthly_cap": None, "currency": None, "updated_at": None} \
                    if stored is None else cap_view(ad_account, stored)

            result = await anyio.to_thread.run_sync(store)
            if isinstance(result, Response):
                return result
            print(f"{self.log_prefix} org {org}: trần chi tiêu {ad_account} = {result['monthly_cap']}", file=sys.stderr)
            return JSONResponse(result)

        @server.custom_route("/admin/oauth/forget-org", methods=["POST"], include_in_schema=False)
        async def forget_org(request: Request) -> Response:
            org = org_of(request)
            if org is None:
                return admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")

            def forget() -> dict[str, Any]:
                removed = revoked = 0
                for manager in self.products.values():
                    result = manager.forget_org(org)
                    removed += result["removed"]
                    revoked += result["revoked"]
                return {"removed": removed, "revoked": revoked}

            result = await anyio.to_thread.run_sync(forget)
            print(f"{self.log_prefix} org {org}: đã xóa {result['removed']} tài khoản (xóa dữ liệu org)",
                  file=sys.stderr)
            return JSONResponse(result)

        async def callback(request: Request) -> Response:
            state = request.query_params.get("state", "")
            managers = {manager.product.product_id: manager for manager in self.products.values()}
            sealer = next(iter(managers.values())).sealer
            # State của việc khác (Picker) không bị tiêu ở đây: chỉ state đăng nhập mới được dùng.
            peeked = sealer.peek(state) if state else None
            pending = sealer.consume(state) if peeked is not None and peeked.purpose == PURPOSE_LOGIN else None
            if pending is None or pending.product not in managers:
                back = html.escape(self.return_url, quote=True)
                return page("Phiên kết nối không hợp lệ",
                            "<p>Phiên đăng nhập không hợp lệ, đã được dùng hoặc đã hết hạn. Quay lại trang Kết nối của "
                            f'cAI và bấm Kết nối lần nữa.</p><p><a href="{back}">Về trang Kết nối</a></p>', 400)
            manager = managers[pending.product]
            back_to = return_base(self.return_url, pending.return_path)
            hint = pending.return_hint
            error = request.query_params.get("error")
            if error:
                denied = error in {"access_denied", "user_denied"}
                return return_to(back_to, hint, "denied" if denied else "error", None if denied else "provider_error")
            code = request.query_params.get("code") or request.query_params.get("auth_code") or ""
            if not code or len(code) > 4096:
                return return_to(back_to, hint, "error", "missing_code")
            try:
                view = await anyio.to_thread.run_sync(manager.complete, pending, code)
            except OAuthFlowError as failure:
                print(f"{self.log_prefix} {who(pending)}: kết nối thất bại ({failure.code})", file=sys.stderr)
                return return_to(back_to, hint, "error", failure.code)
            except ConnectorError as failure:
                print(f"{self.log_prefix} {who(pending)}: kết nối thất bại ({failure.code})", file=sys.stderr)
                return return_to(back_to, hint, "error", failure.code)
            print(f"{self.log_prefix} {who(pending)}: đã kết nối tài khoản {view['account_id']}", file=sys.stderr)
            return return_to(back_to, hint, "connected", account=view["account_id"])

        server.custom_route("/oauth/callback", methods=["GET"], include_in_schema=False)(callback)
        server.custom_route(self.callback_path, methods=["GET"], include_in_schema=False)(callback)

        @server.custom_route("/oauth/fake-consent", methods=["GET"], include_in_schema=False)
        async def fake_consent(request: Request) -> Response:
            if self.fake is None:
                return page("Không tìm thấy", "", 404)
            state = request.query_params.get("state", "")
            managers = {manager.product.product_id: manager for manager in self.products.values()}
            pending = next(iter(managers.values())).sealer.peek(state) if state else None
            if pending is None or pending.product not in managers or pending.purpose != PURPOSE_LOGIN:
                return page("Phiên kết nối không hợp lệ", "<p>Phiên đăng nhập không hợp lệ hoặc đã hết hạn.</p>", 400)
            manager = managers[pending.product]
            product = manager.product_for(pending.subject)
            scopes = product.scopes
            reduced = tuple(scope for scope in scopes if scope not in product.write_scopes)
            links = []
            # Như màn chọn tài khoản của nhà cung cấp: `login_hint` (kết nối lại đúng tài khoản) đứng đầu danh sách.
            hint = request.query_params.get("login_hint") or None
            for identity_id, label in self.fake.identities(pending.product, hint):
                allow = self.callback_path + "?" + urllib.parse.urlencode(
                    {"state": state, "code": self.fake.issue_code(pending.product, identity_id, scopes)})
                links.append(f'<li><a href="{html.escape(allow, quote=True)}">Cho phép bằng '
                             f"{html.escape(label)}</a>")
                if product.write_scopes:
                    read_only = self.callback_path + "?" + urllib.parse.urlencode(
                        {"state": state, "code": self.fake.issue_code(pending.product, identity_id, reduced)})
                    links.append(f' · <a href="{html.escape(read_only, quote=True)}">chỉ quyền đọc</a>')
                links.append("</li>")
            deny = self.callback_path + "?" + urllib.parse.urlencode({"state": state, "error": "access_denied"})
            return page(f"{manager.product.title} (giả lập) — cho phép cAI truy cập",
                        "<p><strong>Chế độ fake: không gọi nền tảng thật.</strong></p>"
                        f"<p>cAI xin quyền: <code>{html.escape(' '.join(scopes))}</code></p>"
                        f"<ul>{''.join(links)}</ul>"
                        f'<p><a href="{html.escape(deny, quote=True)}">Từ chối</a></p>')

    @property
    def mode(self) -> str:
        return "fake" if self.fake is not None else "oauth"

    # --- ASGI + chạy ---

    def asgi(self) -> Any:
        self.flatten_schemas()
        hosts = allowed_hosts()
        security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts) if hosts \
            else None
        app = self.server.streamable_http_app(streamable_http_path=MCP_PATH, stateless_http=True, json_response=True,
                                              transport_security=security, host="127.0.0.1")
        return BearerGuard(app, self.token, public_paths=frozenset(self.public_paths))


def who(pending: PendingLogin) -> str:
    return f"{pending.product} org {pending.org_id}" + (f" / user {pending.subject}" if pending.subject else "")


def admin_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def return_base(return_url: str, return_path: str | None) -> str:
    if not return_path:
        return return_url
    parts = urllib.parse.urlsplit(return_url)
    return f"{parts.scheme}://{parts.netloc}{return_path}"


def return_to(return_url: str, hint: str | None, result: str, reason: str | None = None, *,
              account: str | None = None) -> RedirectResponse:
    query = {key: value for key, value in (("connector", hint), ("oauth", result), ("reason", reason),
                                           ("account", account)) if value}
    separator = "&" if urllib.parse.urlsplit(return_url).query else "?"
    return RedirectResponse(f"{return_url}{separator}{urllib.parse.urlencode(query)}", status_code=303)


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title></head>'
        f'<body style="font-family:sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem;line-height:1.5">'
        f"<h1>{html.escape(title)}</h1>{body}</body></html>", status_code=status,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


class BearerGuard:
    """ASGI: mọi request HTTP (trừ `public_paths`) phải mang đúng bearer token chia sẻ; header cAI phải đúng dạng."""

    def __init__(self, app: Any, token: str, *, public_paths: frozenset[str] = PUBLIC_PATHS) -> None:
        if not token:
            raise ValueError("thiếu token chia sẻ")
        self.app = app
        self._expected = f"Bearer {token}".encode("utf-8")
        self._public = public_paths

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("path") in self._public:
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        if not hmac.compare_digest(headers.get(b"authorization", b""), self._expected):
            await JSONResponse({"error": {"code": "unauthorized", "message": "thiếu hoặc sai bearer token"}},
                               status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        for name, pattern, code in ((ORG_HEADER, ORG_ID_RE, "invalid_org"), (SUBJECT_HEADER, SUBJECT_ID_RE,
                                                                              "invalid_subject"),
                                    (CONNECTOR_HEADER, CONNECTOR_ID_RE, "invalid_connector"),
                                    (ACCOUNT_MODE_HEADER, ACCOUNT_MODE_RE, "invalid_account_mode")):
            value = headers.get(name.encode("ascii"))
            if value is not None and not pattern.match(value.decode("latin-1")):
                await admin_error(400, code, f"sai định dạng header {name}")(scope, receive, send)
                return
        await self.app(scope, receive, send)


@dataclass
class ThreadedServer:
    """Chạy app trong thread (test); `url` là endpoint MCP; `on_started(origin)` cho simulator biết origin thật."""

    connector: ConnectorApp
    port: int = 0
    on_started: Callable[[str], None] | None = None
    _server: Any = field(init=False, default=None)
    _thread: threading.Thread | None = field(init=False, default=None)

    def start(self, timeout: float = 15.0) -> "ThreadedServer":
        config = uvicorn.Config(self.connector.asgi(), host="127.0.0.1", port=self.port, log_level="warning",
                                lifespan="on")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, name=self.connector.name, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError(f"MCP server {self.connector.name} không khởi động được")
            time.sleep(0.02)
        if self.on_started is not None:
            self.on_started(self.origin)
        return self

    @property
    def token(self) -> str:
        return self.connector.token

    @property
    def bound_port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.bound_port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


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


def required_env(name: str, hint: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Thiếu {name}. {hint}")
    return value


def check_bind_host(host: str) -> None:
    """Mặc định chỉ loopback; container (ECS) đặt `CAI_MCP_ALLOWED_HOSTS` để nghe trên mạng riêng của task."""
    if host not in {"127.0.0.1", "localhost"} and not allowed_hosts():
        raise SystemExit(f"Server chỉ lắng nghe trên loopback; trong container đặt {ALLOWED_HOSTS_ENV} (danh sách Host "
                         "hợp lệ, ví dụ `mcp-meta:8770`) để bật chống DNS rebinding với đúng các host đó")


def allowed_hosts() -> list[str]:
    raw = os.environ.get(ALLOWED_HOSTS_ENV, "")
    return [part.strip() for part in raw.split(",") if part.strip()]


def flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def sealer_from_env() -> StateSealer:
    """Khóa state chung cho mọi replica (`CAI_CONNECTOR_STATE_KEY`, khóa Fernet); không đặt → khóa của process."""
    try:
        return StateSealer(os.environ.get(STATE_KEY_ENV, "").strip() or None)
    except OAuthFlowError:
        raise SystemExit(f"{STATE_KEY_ENV} không phải khóa Fernet hợp lệ") from None


def check_runtime(*, fake: bool) -> None:
    """Chặn cấu hình chỉ dành cho máy dev khi `CAI_ENV=production`: chế độ fake, kho token file/bộ nhớ (mất khi task
    ECS thay), khóa state riêng từng process (state ký ở replica này không mở được ở replica khác). Kho token production:
    `aws` (Secrets Manager) hoặc `postgres` (database của connector, deployment không có AWS)."""
    if os.environ.get(ENVIRONMENT_ENV, "").strip() != "production":
        return
    problems = []
    if fake:
        problems.append("chế độ fake")
    if os.environ.get(VAULT_ENV, "file").strip().lower() not in {"aws", "postgres"}:
        problems.append(f"{VAULT_ENV} phải là aws hoặc postgres")
    if not os.environ.get(STATE_KEY_ENV, "").strip():
        problems.append(f"thiếu {STATE_KEY_ENV}")
    if problems:
        raise SystemExit("CAI_ENV=production không cho: " + "; ".join(problems))
