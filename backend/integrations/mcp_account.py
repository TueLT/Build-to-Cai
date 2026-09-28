"""Kết nối tài khoản của org với MCP server qua OAuth (Spec 018 §1–§2): client của giao thức quản trị.

Áp cho mục danh mục có `org_oauth: true` (`integrations.mcp_directory`). Server giữ credential (refresh token) theo
org; cAI chỉ hỏi trạng thái, xin authorization URL và yêu cầu ngắt kết nối — không bao giờ nhận hay lưu token.

Giao thức (cùng origin với `url` của mục, bearer `auth_ref` + header `X-Cai-Org-Id`):

| Request | Kết quả |
| --- | --- |
| `GET /admin/oauth/status` | `{"status": "not_connected" \\| "connected" \\| "reauth_required", "email": str \\| null, "write_access"?: bool}` (Spec 023) |
| `POST /admin/oauth/start` `{"return_hint": "<connector_id>"}` | `{"authorization_url": "..."}` (state dùng một lần, PKCE) |
| `POST /admin/oauth/disconnect` | `{"revoked": bool, "had_account": bool}`: thu hồi với nhà cung cấp + xóa token |

`409 {"error": {"code": "oauth_not_enabled"}}` = server không chạy luồng OAuth (ví dụ service account): không có gì
để kết nối hay ngắt. Mọi lời gọi đi qua cùng luật egress của Spec 012 §4 (`resolve_server` + `check_egress`: danh mục,
HTTPS, chặn địa chỉ nội bộ ngoài local/test), không theo redirect, timeout ngắn, trần byte nhỏ. Lỗi thành
`McpCallError` không chứa nội dung server hay credential.
"""

import json
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx2

from integrations.mcp_client import McpCallError, McpTarget, check_egress, normalize_origin, resolve_server
from integrations.mcp_directory import DirectoryEntry
from template.connectors import DIRECTORY_REF_PREFIX, McpParams

# Hằng số (như probe của Spec 013): trang Kết nối không treo khi server treo; response quản trị rất nhỏ.
ACCOUNT_TIMEOUT_SECONDS = 5.0
MAX_ACCOUNT_RESPONSE_BYTES = 64_000
MAX_AUTHORIZATION_URL_CHARS = 4096
MAX_EMAIL_CHARS = 320
STATUS_PATH = "/admin/oauth/status"
START_PATH = "/admin/oauth/start"
DISCONNECT_PATH = "/admin/oauth/disconnect"

AccountState = Literal["not_connected", "connected", "reauth_required", "unavailable"]
_STATES = frozenset({"not_connected", "connected", "reauth_required"})


@dataclass(frozen=True)
class AccountStatus:
    status: AccountState
    email: str | None = None
    error_code: str | None = None
    # Spec 023 (tùy chọn): tài khoản đã cấp quyền ghi cho tool ghi; None = server không báo.
    write_access: bool | None = None


@dataclass(frozen=True)
class UnlinkResult:
    """`applicable=False`: server không có luồng OAuth (không có gì để ngắt)."""

    applicable: bool
    revoked: bool = False
    had_account: bool = False


def _params(entry: DirectoryEntry) -> McpParams:
    return McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="account",
                     auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)


def _target(entry: DirectoryEntry, org_id: str, environment: str | None) -> McpTarget:
    if not entry.org_oauth:
        raise McpCallError("not_allowed", f"connector '{entry.connector_id}' không khai org_oauth trong danh mục")
    target = resolve_server(_params(entry), environment=environment, org_id=org_id)
    check_egress(target, environment=environment)
    return target


def _request(target: McpTarget, method: str, path: str, *, body: dict[str, Any] | None = None,
             transport: httpx2.BaseTransport | None = None) -> tuple[int, Any]:
    url = f"{target.origin}{path}"
    try:
        with httpx2.Client(transport=transport, headers=target.headers, follow_redirects=False,
                           timeout=httpx2.Timeout(ACCOUNT_TIMEOUT_SECONDS)) as client:
            with client.stream(method, url, json=body) as response:
                raw = b""
                for chunk in response.iter_bytes():
                    raw += chunk
                    if len(raw) > MAX_ACCOUNT_RESPONSE_BYTES:
                        raise McpCallError("response_too_large", f"response vượt {MAX_ACCOUNT_RESPONSE_BYTES} byte")
                status = response.status_code
    except McpCallError:
        raise
    except httpx2.TimeoutException:
        raise McpCallError("timeout", f"MCP server {target.origin} không phản hồi trong thời gian cho phép") from None
    except (httpx2.HTTPError, OSError):
        raise McpCallError("unavailable", f"không kết nối được MCP server {target.origin}") from None
    try:
        payload = json.loads(raw) if raw else {}
    except ValueError:
        payload = None
    return status, payload


def _remote_code(payload: Any) -> str | None:
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None


def _checked(target: McpTarget, status: int, payload: Any) -> dict[str, Any]:
    if status == 401:
        raise McpCallError("credential_missing", f"MCP server {target.origin} từ chối bearer token (auth_ref)",
                           field="auth_ref")
    if status >= 400 or not isinstance(payload, dict):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả lỗi ở endpoint quản trị (HTTP {status})")
    return payload


def account_status(entry: DirectoryEntry, org_id: str, *, environment: str | None = None,
                   transport: httpx2.BaseTransport | None = None) -> AccountStatus:
    """Trạng thái tài khoản của org; không raise (server lỗi/không truy cập được → `unavailable`)."""
    try:
        target = _target(entry, org_id, environment)
        payload = _checked(target, *_request(target, "GET", STATUS_PATH, transport=transport))
    except McpCallError as error:
        return AccountStatus(status="unavailable", error_code=error.code)
    state = payload.get("status")
    if state not in _STATES:
        return AccountStatus(status="unavailable", error_code="protocol_error")
    email = payload.get("email")
    email = email if isinstance(email, str) and "@" in email and len(email) <= MAX_EMAIL_CHARS else None
    write_access = payload.get("write_access")
    return AccountStatus(status=state, email=email,
                         write_access=write_access if isinstance(write_access, bool) else None)


def start_link(entry: DirectoryEntry, org_id: str, *, return_hint: str, environment: str | None = None,
               transport: httpx2.BaseTransport | None = None) -> str:
    """Authorization URL cho trình duyệt của admin. URL phải là HTTPS hoặc cùng origin với server (luồng giả)."""
    target = _target(entry, org_id, environment)
    status, payload = _request(target, "POST", START_PATH, body={"return_hint": return_hint}, transport=transport)
    if status == 409 and _remote_code(payload) == "oauth_not_enabled":
        raise McpCallError("not_allowed", f"MCP server {target.origin} không chạy luồng OAuth")
    url = _checked(target, status, payload).get("authorization_url")
    if not isinstance(url, str) or len(url) > MAX_AUTHORIZATION_URL_CHARS:
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả authorization URL không hợp lệ")
    parts = urlsplit(url)
    try:
        same_origin = normalize_origin(url) == target.origin
    except ValueError:
        same_origin = False
    if parts.username or parts.password or not (parts.scheme == "https" or same_origin):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả authorization URL không hợp lệ")
    return url


def unlink(entry: DirectoryEntry, org_id: str, *, environment: str | None = None,
           transport: httpx2.BaseTransport | None = None) -> UnlinkResult:
    """Yêu cầu server thu hồi token với nhà cung cấp và xóa token của org."""
    target = _target(entry, org_id, environment)
    status, payload = _request(target, "POST", DISCONNECT_PATH, body={}, transport=transport)
    if status == 409 and _remote_code(payload) == "oauth_not_enabled":
        return UnlinkResult(applicable=False)
    payload = _checked(target, status, payload)
    return UnlinkResult(applicable=True, revoked=payload.get("revoked") is True,
                        had_account=payload.get("had_account") is True)
