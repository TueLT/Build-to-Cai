"""Kết nối tài khoản Google với MCP server qua OAuth (Spec 018 §1–§2, Spec 032): client của giao thức quản trị.

Áp cho mục danh mục có `org_oauth: true` (tài khoản chung của org) hoặc `user_oauth: true` (tài khoản cá nhân theo
từng người dùng, Spec 032). Server giữ credential (refresh token) theo account; cAI chỉ hỏi trạng thái, xin
authorization URL và yêu cầu ngắt kết nối — không bao giờ nhận hay lưu token. Account cá nhân nhận thêm `subject`
(principal id của người dùng); server chọn token theo `(org, subject)`.

Giao thức (cùng origin với `url` của mục, bearer `auth_ref` + header `X-Cai-Org-Id`):

| Request | Kết quả |
| --- | --- |
| `GET /admin/oauth/status[?subject=]` | `{"status": "not_connected" \\| "connected" \\| "reauth_required", "email": str \\| null, "write_access"?: bool}` (Spec 023) |
| `POST /admin/oauth/start` `{"return_hint": "<connector_id>", "subject"?: "<principal_id>", "expected_email"?: "<email>", "return_path"?: "/…"}` | `{"authorization_url": "..."}` (state dùng một lần, PKCE; `expected_email`/`return_path`: Spec 057 sửa 06/10/2026) |
| `POST /admin/oauth/disconnect` `{"subject"?: "<principal_id>"}` | `{"revoked": bool, "had_account": bool}`: thu hồi với nhà cung cấp + xóa token |
| `GET /admin/oauth/subjects` | `{"subjects": [{"subject", "status", "email", "write_access"?}]}` (Spec 032) |
| `POST /admin/calendar/freebusy` `{"subjects", "time_min", "time_max", "timezone"}` | `{"subjects": [{"subject", "status": "ok" \\| "not_connected" \\| "error", "busy"?: [{"start", "end"}]}]}` (Spec 057, chỉ mục `user_oauth`) |

Giao thức v2 (Spec 130 §8, server dựng trên `tools/connector_kit`; mọi request thêm header `X-Cai-Connector-Id` để
server nhiều product chọn đúng product):

| Request | Kết quả |
| --- | --- |
| `GET /admin/accounts[?subject=]` | `{"accounts": [{account_id, label, default, status, health: {state, problems, action}, write_access, scopes, missing_scopes, connected_at, last_ok_at, last_error_code, last_error_at, expires_at, rate_limited_until, assets_count}]}` |
| `POST /admin/accounts/default` `{"account_id", "subject"?}` | đặt tài khoản mặc định |
| `POST /admin/oauth/start` thêm `account_id` | kết nối lại đúng tài khoản đó |
| `POST /admin/oauth/disconnect` thêm `account_id` | ngắt một tài khoản; `{"removed", "revoked", "revoked_count", "had_account"}` |
| `GET /admin/assets?account_id=&kind=&subject=` | `{"account_id", "assets": [{id, name, kind, …, monthly_cap?}]}` |
| `POST /admin/spend-caps` `{"ad_account_id", "monthly_cap"}` | `{"ad_account_id", "monthly_cap", "currency"}`: trần chi tiêu tháng của một tài khoản quảng cáo (Spec 135), `null` = bỏ trần |
| `POST /admin/picker/start` `{"account_id", "return_hint", "subject"?, "return_path"?}` | `{"picker_url", "expires_in"}`: trang chọn file của server (Spec 131 §5, chỉ mục `picker: true`) |
| `POST /admin/oauth/forget-org` | xóa dữ liệu org ở mọi product của server: `{"removed", "revoked"}` |

Server cũ (chỉ giao thức trên) trả 404 ở `/admin/accounts`: cAI dựng một tài khoản từ `/admin/oauth/status`
(`account_id` None, `legacy`), ngắt/kết nối lại theo connector như trước.

`409 {"error": {"code": "oauth_not_enabled"}}` = server không chạy luồng OAuth (ví dụ service account): không có gì
để kết nối hay ngắt. Mọi lời gọi đi qua cùng luật egress của Spec 012 §4 (`resolve_server` + `check_egress`: danh mục,
HTTPS, chặn địa chỉ nội bộ ngoài local/test), không theo redirect, timeout ngắn, trần byte nhỏ. Lỗi thành
`McpCallError` không chứa nội dung server hay credential.
"""

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, urlsplit

import httpx2

from integrations.mcp_client import McpCallError, McpTarget, SUBJECT_ID_RE, check_egress, normalize_origin, resolve_server
from integrations.mcp_directory import DirectoryEntry, McpDirectory
from template.connectors import DIRECTORY_REF_PREFIX, McpParams

# Hằng số (như probe của Spec 013): trang Kết nối không treo khi server treo; response quản trị rất nhỏ.
ACCOUNT_TIMEOUT_SECONDS = 5.0
MAX_ACCOUNT_RESPONSE_BYTES = 64_000
MAX_AUTHORIZATION_URL_CHARS = 4096
MAX_EMAIL_CHARS = 320
MAX_SUBJECTS = 200
STATUS_PATH = "/admin/oauth/status"
START_PATH = "/admin/oauth/start"
DISCONNECT_PATH = "/admin/oauth/disconnect"
SUBJECTS_PATH = "/admin/oauth/subjects"
ACCOUNTS_PATH = "/admin/accounts"
DEFAULT_PATH = "/admin/accounts/default"
ASSETS_PATH = "/admin/assets"
FORGET_ORG_PATH = "/admin/oauth/forget-org"
PICKER_START_PATH = "/admin/picker/start"
SPEND_CAPS_PATH = "/admin/spend-caps"
AD_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
MAX_SPEND_CAP = 1e12
MAX_PICKER_TTL_SECONDS = 3600
CONNECTOR_HEADER = "X-Cai-Connector-Id"
ACCOUNT_ID_RE = re.compile(r"^[a-f0-9]{16}$")
ASSET_KIND_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_ACCOUNTS = 50
MAX_ASSETS = 500
MAX_LABEL_CHARS = 200
MAX_SCOPES = 50
# Sức khỏe tài khoản (Spec 130 §4) và hành động gợi ý; giá trị lạ từ server → `degraded` / None.
HEALTH_STATES = frozenset({"ok", "expiring", "reauth_required", "missing_scopes", "rate_limited", "degraded"})
HEALTH_ACTIONS = frozenset({"reconnect", "grant_write"})
# Mức nghiêm trọng để gộp sức khỏe của nhiều tài khoản thành một trạng thái của connector.
HEALTH_SEVERITY = ("ok", "expiring", "rate_limited", "degraded", "missing_scopes", "reauth_required")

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
class SubjectAccount:
    """Một account cá nhân đã link của org (Spec 032)."""

    subject: str
    status: str
    email: str | None = None
    write_access: bool | None = None


@dataclass(frozen=True)
class UnlinkResult:
    """`applicable=False`: server không có luồng OAuth (không có gì để ngắt)."""

    applicable: bool
    revoked: bool = False
    had_account: bool = False
    # Spec 130: số tài khoản server đã xóa; None = server cũ không báo.
    removed: int | None = None


def _params(entry: DirectoryEntry) -> McpParams:
    return McpParams(server_ref=f"{DIRECTORY_REF_PREFIX}{entry.connector_id}", remote_tool="account",
                     auth_ref=entry.auth_ref, risk_tier=entry.risk_tier)


def _target(entry: DirectoryEntry, org_id: str, environment: str | None) -> McpTarget:
    if not entry.org_oauth and not entry.user_oauth:
        raise McpCallError("not_allowed", f"connector '{entry.connector_id}' không khai org_oauth/user_oauth trong "
                                          "danh mục")
    target = resolve_server(_params(entry), environment=environment, org_id=org_id)
    check_egress(target, environment=environment)
    return target


def _check_subject(subject: str) -> str:
    if not SUBJECT_ID_RE.match(subject):
        raise McpCallError("invalid_argument", "subject không hợp lệ")
    return subject


def _check_account(account_id: str) -> str:
    if not ACCOUNT_ID_RE.match(account_id):
        raise McpCallError("invalid_argument", "account_id không hợp lệ")
    return account_id


def _request(target: McpTarget, method: str, path: str, *, body: dict[str, Any] | None = None,
             transport: httpx2.BaseTransport | None = None, connector_id: str | None = None) -> tuple[int, Any]:
    url = f"{target.origin}{path}"
    headers = dict(target.headers) | ({CONNECTOR_HEADER: connector_id} if connector_id else {})
    try:
        with httpx2.Client(transport=transport, headers=headers, follow_redirects=False,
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


def account_status(entry: DirectoryEntry, org_id: str, *, subject: str | None = None,
                   environment: str | None = None,
                   transport: httpx2.BaseTransport | None = None) -> AccountStatus:
    """Trạng thái tài khoản (org, hoặc user khi có `subject` — Spec 032); không raise (server lỗi → `unavailable`)."""
    try:
        target = _target(entry, org_id, environment)
        path = STATUS_PATH if subject is None else f"{STATUS_PATH}?subject={quote(_check_subject(subject))}"
        payload = _checked(target, *_request(target, "GET", path, transport=transport,
                                             connector_id=entry.connector_id))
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


def linked_subjects(entry: DirectoryEntry, org_id: str, *, environment: str | None = None,
                    transport: httpx2.BaseTransport | None = None) -> list[SubjectAccount]:
    """Các account cá nhân đã link của org (Spec 032); server lỗi → raise `McpCallError` (caller xử lý)."""
    target = _target(entry, org_id, environment)
    payload = _checked(target, *_request(target, "GET", SUBJECTS_PATH, transport=transport,
                                         connector_id=entry.connector_id))
    items = payload.get("subjects")
    if not isinstance(items, list):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả danh sách subject không hợp lệ")
    accounts: list[SubjectAccount] = []
    for item in items[:MAX_SUBJECTS]:
        if not isinstance(item, dict):
            continue
        subject = item.get("subject")
        state = item.get("status")
        if not isinstance(subject, str) or not SUBJECT_ID_RE.match(subject) or state not in _STATES:
            continue
        email = item.get("email")
        write_access = item.get("write_access")
        accounts.append(SubjectAccount(subject=subject, status=state,
                                       email=email if isinstance(email, str) and "@" in email
                                       and len(email) <= MAX_EMAIL_CHARS else None,
                                       write_access=write_access if isinstance(write_access, bool) else None))
    return accounts


def start_link(entry: DirectoryEntry, org_id: str, *, return_hint: str, subject: str | None = None,
               expected_email: str | None = None, return_path: str | None = None,
               account_id: str | None = None, environment: str | None = None,
               transport: httpx2.BaseTransport | None = None) -> str:
    """Authorization URL cho trình duyệt (admin cho org account, user cho account cá nhân — Spec 032). URL phải là
    HTTPS hoặc cùng origin với server (luồng giả).

    Spec 057 (sửa 06/10/2026), chỉ account cá nhân: `expected_email` = email Google đã liên kết của người dùng (server
    thêm `login_hint` và từ chối tài khoản khác ở callback, `reason=account_mismatch`); `return_path` = đường dẫn tương
    đối trình duyệt quay về thay cho trang Kết nối.

    Spec 130 §2: `account_id` = kết nối lại đúng tài khoản đã có (server gửi `login_hint`, từ chối danh tính khác)."""
    target = _target(entry, org_id, environment)
    body: dict[str, Any] = {"return_hint": return_hint}
    if subject is not None:
        body["subject"] = _check_subject(subject)
    if expected_email is not None:
        if subject is None:
            raise McpCallError("invalid_argument", "expected_email chỉ dùng cho tài khoản cá nhân")
        body["expected_email"] = expected_email
    if return_path is not None:
        body["return_path"] = return_path
    if account_id is not None:
        body["account_id"] = _check_account(account_id)
    status, payload = _request(target, "POST", START_PATH, body=body, transport=transport,
                               connector_id=entry.connector_id)
    if status == 409 and _remote_code(payload) == "oauth_not_enabled":
        raise McpCallError("not_allowed", f"MCP server {target.origin} không chạy luồng OAuth")
    if status == 404 and account_id is not None:
        raise McpCallError("not_found", "server không có tài khoản này để kết nối lại")
    return _browser_url(target, _checked(target, status, payload).get("authorization_url"), "authorization URL")


def _browser_url(target: McpTarget, url: Any, what: str) -> str:
    """URL server trả cho trình duyệt mở: HTTPS (origin công khai của server) hoặc cùng origin với server (local, fake);
    không userinfo, không quá dài."""
    if not isinstance(url, str) or len(url) > MAX_AUTHORIZATION_URL_CHARS:
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả {what} không hợp lệ")
    parts = urlsplit(url)
    try:
        same_origin = normalize_origin(url) == target.origin
    except ValueError:
        same_origin = False
    if parts.username or parts.password or not (parts.scheme == "https" or same_origin):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả {what} không hợp lệ")
    return url


@dataclass(frozen=True)
class PickerLink:
    """Trang chọn file của server (Spec 131 §5): URL mang state niêm phong một lần, hết hạn sau `expires_in` giây."""

    url: str
    expires_in: int


def start_picker(entry: DirectoryEntry, org_id: str, *, account_id: str, return_hint: str,
                 subject: str | None = None, return_path: str | None = None, environment: str | None = None,
                 transport: httpx2.BaseTransport | None = None) -> PickerLink:
    """URL trang chọn file (Google Picker) cho một tài khoản đã kết nối của org hoặc của người dùng (`subject`).

    Lỗi: `not_found` (server không có tài khoản này), `not_connected` (tài khoản cần kết nối lại),
    `not_configured` (server chưa có khóa Picker), `not_allowed` (mục không khai `picker: true`)."""
    if not entry.picker:
        raise McpCallError("not_allowed", f"connector '{entry.connector_id}' không khai picker trong danh mục")
    target = _target(entry, org_id, environment)
    body: dict[str, Any] = {"account_id": _check_account(account_id), "return_hint": return_hint}
    if subject is not None:
        body["subject"] = _check_subject(subject)
    if return_path is not None:
        body["return_path"] = return_path
    status, payload = _request(target, "POST", PICKER_START_PATH, body=body, transport=transport,
                               connector_id=entry.connector_id)
    code = _remote_code(payload)
    if status == 404 and code in {"account_not_found", "account_not_connected"}:
        raise McpCallError("not_found", "server không có tài khoản này")
    if status == 409 and code == "picker_not_configured":
        raise McpCallError("not_configured", "server của connector chưa cấu hình trang chọn file")
    if status == 409 and code is not None:
        raise McpCallError("not_connected", f"tài khoản chưa dùng được ({code})")
    payload = _checked(target, status, payload)
    expires = payload.get("expires_in")
    if not isinstance(expires, int) or isinstance(expires, bool) or not 0 < expires <= MAX_PICKER_TTL_SECONDS:
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả thời hạn trang chọn file không hợp lệ")
    return PickerLink(_browser_url(target, payload.get("picker_url"), "URL trang chọn file"), expires)


FREEBUSY_PATH = "/admin/calendar/freebusy"
MAX_BUSY_BLOCKS = 500


@dataclass(frozen=True)
class SubjectBusy:
    """Khối bận của một subject (Spec 057 §3): `status` `ok` (kèm `busy` = [(start, end)] RFC3339), `not_connected`
    hoặc `error`. Không có tiêu đề/người/địa điểm."""

    subject: str
    status: Literal["ok", "not_connected", "error"]
    busy: tuple[tuple[str, str], ...] = ()


def freebusy(entry: DirectoryEntry, org_id: str, subjects: list[str], *, time_min: str, time_max: str,
             timezone: str | None, environment: str | None = None,
             transport: httpx2.BaseTransport | None = None) -> dict[str, SubjectBusy]:
    """Spec 057 §3: khối bận lịch `primary` của từng subject, server lấy bằng token của **chính** subject (mục
    `user_oauth`). Subject server không trả → `error`. Server lỗi → raise `McpCallError` (caller coi như chưa biết lịch).
    """
    if not entry.user_oauth:
        raise McpCallError("not_allowed", f"connector '{entry.connector_id}' không phải tài khoản cá nhân (user_oauth)")
    target = _target(entry, org_id, environment)
    body = {"subjects": [_check_subject(subject) for subject in subjects], "time_min": time_min, "time_max": time_max,
            "timezone": timezone}
    payload = _checked(target, *_request(target, "POST", FREEBUSY_PATH, body=body, transport=transport,
                                         connector_id=entry.connector_id))
    items = payload.get("subjects")
    if not isinstance(items, list):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả khối bận không hợp lệ")
    result = {subject: SubjectBusy(subject=subject, status="error") for subject in subjects}
    for item in items:
        if not isinstance(item, dict) or item.get("subject") not in result:
            continue
        status = item.get("status")
        if status == "ok" and isinstance(item.get("busy"), list):
            blocks = tuple((str(block["start"]), str(block["end"])) for block in item["busy"][:MAX_BUSY_BLOCKS]
                           if isinstance(block, dict) and block.get("start") and block.get("end"))
            result[item["subject"]] = SubjectBusy(subject=item["subject"], status="ok", busy=blocks)
        elif status == "not_connected":
            result[item["subject"]] = SubjectBusy(subject=item["subject"], status="not_connected")
    return result


def unlink(entry: DirectoryEntry, org_id: str, *, subject: str | None = None, account_id: str | None = None,
           environment: str | None = None, transport: httpx2.BaseTransport | None = None) -> UnlinkResult:
    """Yêu cầu server thu hồi token với nhà cung cấp và xóa token của account (org, hoặc user khi có `subject`).
    `account_id` (Spec 130): chỉ một tài khoản; None = mọi tài khoản của (org, subject)."""
    target = _target(entry, org_id, environment)
    body: dict[str, Any] = {} if subject is None else {"subject": _check_subject(subject)}
    if account_id is not None:
        body["account_id"] = _check_account(account_id)
    status, payload = _request(target, "POST", DISCONNECT_PATH, body=body, transport=transport,
                               connector_id=entry.connector_id)
    if status == 409 and _remote_code(payload) == "oauth_not_enabled":
        return UnlinkResult(applicable=False)
    payload = _checked(target, status, payload)
    removed = payload.get("removed")
    return UnlinkResult(applicable=True, revoked=payload.get("revoked") is True,
                        had_account=payload.get("had_account") is True,
                        removed=removed if isinstance(removed, int) and removed >= 0 else None)


# --- Giao thức v2: nhiều tài khoản, sức khỏe, tài sản, xóa dữ liệu org (Spec 130 §8) ---


@dataclass(frozen=True)
class ConnectedAccount:
    """Một tài khoản đã kết nối của connector (không bao giờ có token). Thời điểm là epoch giây (server báo).

    `account_id` None + `legacy` True: server cũ chỉ có một tài khoản, dựng từ `/admin/oauth/status`."""

    account_id: str | None
    label: str | None
    default: bool
    status: Literal["connected", "reauth_required"]
    health: str
    problems: tuple[str, ...] = ()
    action: str | None = None
    write_access: bool | None = None
    scopes: tuple[str, ...] = ()
    missing_scopes: tuple[str, ...] = ()
    connected_at: float | None = None
    last_ok_at: float | None = None
    last_error_code: str | None = None
    last_error_at: float | None = None
    expires_at: float | None = None
    rate_limited_until: float | None = None
    assets_count: int | None = None
    legacy: bool = False


def worst_health(accounts: list[ConnectedAccount]) -> str | None:
    """Sức khỏe của connector = trạng thái xấu nhất trong các tài khoản; None = chưa có tài khoản."""
    if not accounts:
        return None
    return max((account.health for account in accounts), key=HEALTH_SEVERITY.index)


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def _text(value: Any, limit: int) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _codes(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item[:200] for item in value[:MAX_SCOPES] if isinstance(item, str) and item)


def _parse_account(item: Any) -> ConnectedAccount | None:
    if not isinstance(item, dict):
        return None
    account_id = item.get("account_id")
    if not isinstance(account_id, str) or not ACCOUNT_ID_RE.match(account_id):
        return None
    health = item.get("health") if isinstance(item.get("health"), dict) else {}
    state = health.get("state") if health.get("state") in HEALTH_STATES else "degraded"
    action = health.get("action") if health.get("action") in HEALTH_ACTIONS else None
    status = "reauth_required" if item.get("status") == "reauth_required" else "connected"
    write_access = item.get("write_access")
    assets = item.get("assets_count")
    code = item.get("last_error_code")
    return ConnectedAccount(
        account_id=account_id, label=_text(item.get("label"), MAX_LABEL_CHARS), default=item.get("default") is True,
        status=status, health=state, problems=_codes(health.get("problems")), action=action,
        write_access=write_access if isinstance(write_access, bool) else None, scopes=_codes(item.get("scopes")),
        missing_scopes=_codes(item.get("missing_scopes")), connected_at=_number(item.get("connected_at")),
        last_ok_at=_number(item.get("last_ok_at")),
        last_error_code=code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) else None,
        last_error_at=_number(item.get("last_error_at")), expires_at=_number(item.get("expires_at")),
        rate_limited_until=_number(item.get("rate_limited_until")),
        assets_count=assets if isinstance(assets, int) and not isinstance(assets, bool) and assets >= 0 else None)


def _legacy_accounts(status: AccountStatus) -> list[ConnectedAccount]:
    if status.status not in ("connected", "reauth_required"):
        return []
    reauth = status.status == "reauth_required"
    return [ConnectedAccount(account_id=None, label=status.email, default=True, status=status.status,
                             health="reauth_required" if reauth else "ok",
                             problems=("reauth_required",) if reauth else (),
                             action="reconnect" if reauth else ("grant_write" if status.write_access is False else None),
                             write_access=status.write_access, legacy=True)]


def list_accounts(entry: DirectoryEntry, org_id: str, *, subject: str | None = None, environment: str | None = None,
                  transport: httpx2.BaseTransport | None = None) -> list[ConnectedAccount]:
    """Các tài khoản đã kết nối của (org, subject) kèm sức khỏe; server lỗi → raise `McpCallError`."""
    target = _target(entry, org_id, environment)
    path = ACCOUNTS_PATH if subject is None else f"{ACCOUNTS_PATH}?subject={quote(_check_subject(subject))}"
    status, payload = _request(target, "GET", path, transport=transport, connector_id=entry.connector_id)
    if status == 404 and _remote_code(payload) is None:
        legacy = account_status(entry, org_id, subject=subject, environment=environment, transport=transport)
        if legacy.status == "unavailable":
            raise McpCallError(legacy.error_code or "unavailable", f"không hỏi được tài khoản ở {target.origin}")
        return _legacy_accounts(legacy)
    items = _checked(target, status, payload).get("accounts")
    if not isinstance(items, list):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả danh sách tài khoản không hợp lệ")
    return [account for account in (_parse_account(item) for item in items[:MAX_ACCOUNTS]) if account is not None]


def set_default_account(entry: DirectoryEntry, org_id: str, account_id: str, *, subject: str | None = None,
                        environment: str | None = None, transport: httpx2.BaseTransport | None = None) -> None:
    target = _target(entry, org_id, environment)
    body: dict[str, Any] = {"account_id": _check_account(account_id)}
    if subject is not None:
        body["subject"] = _check_subject(subject)
    status, payload = _request(target, "POST", DEFAULT_PATH, body=body, transport=transport,
                               connector_id=entry.connector_id)
    if status == 404:
        raise McpCallError("not_found", "server không có tài khoản này" if _remote_code(payload)
                           else f"MCP server {target.origin} chưa hỗ trợ nhiều tài khoản")
    _checked(target, status, payload)


def list_assets(entry: DirectoryEntry, org_id: str, *, account_id: str | None = None, kind: str | None = None,
                subject: str | None = None, environment: str | None = None,
                transport: httpx2.BaseTransport | None = None) -> tuple[str | None, list[dict[str, Any]]]:
    """Tài sản của một tài khoản org (Page, ad account kèm tiền tệ, kênh YouTube…) hoặc của tài khoản cá nhân
    (`subject`; file Drive đã chọn, Spec 131 §5): (account_id, danh sách đã lọc)."""
    target = _target(entry, org_id, environment)
    query = {key: value for key, value in (("account_id", account_id and _check_account(account_id)),
                                           ("kind", kind), ("subject", subject and _check_subject(subject)))
             if value}
    if kind is not None and not ASSET_KIND_RE.match(kind):
        raise McpCallError("invalid_argument", "kind không hợp lệ")
    path = ASSETS_PATH + ("?" + "&".join(f"{key}={quote(value)}" for key, value in query.items()) if query else "")
    status, payload = _request(target, "GET", path, transport=transport, connector_id=entry.connector_id)
    code = _remote_code(payload)
    if status == 404:
        raise McpCallError("not_found", "connector này không có danh sách tài sản")
    if status == 409 and code is not None:
        raise McpCallError("not_connected", f"tài khoản chưa dùng được ({code})")
    if status == 502:
        raise McpCallError("unavailable", f"nhà cung cấp của {target.origin} không trả được tài sản")
    payload = _checked(target, status, payload)
    items = payload.get("assets")
    if not isinstance(items, list):
        raise McpCallError("protocol_error", f"MCP server {target.origin} trả danh sách tài sản không hợp lệ")
    assets = []
    for item in items[:MAX_ASSETS]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        asset = {key: value for key, value in item.items()
                 if key in {"id", "name", "kind", "currency", "timezone", "status", "url"}
                 and isinstance(value, str) and len(value) <= 500}
        cap = _cap(item.get("monthly_cap"))
        assets.append(asset | ({"monthly_cap": cap} if cap is not None else {}))
    found = payload.get("account_id")
    return (found if isinstance(found, str) and ACCOUNT_ID_RE.match(found) else None), assets


def _cap(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 < value <= MAX_SPEND_CAP:
        return None
    return float(value)


def set_spend_cap(entry: DirectoryEntry, org_id: str, ad_account_id: str, monthly_cap: float | None, *,
                  environment: str | None = None, transport: httpx2.BaseTransport | None = None) -> dict[str, Any]:
    """Đặt (hoặc bỏ, `None`) trần chi tiêu tháng của một tài khoản quảng cáo của org (Spec 135); server chặn lệnh ghi
    vượt trần. Lỗi: `not_found` (không phải tài sản đã tải của org, hoặc server không có trần chi tiêu),
    `invalid_argument` (trần sai)."""
    if not AD_ACCOUNT_RE.match(ad_account_id):
        raise McpCallError("invalid_argument", "ad_account_id không hợp lệ")
    if monthly_cap is not None and _cap(monthly_cap) is None:
        raise McpCallError("invalid_argument", f"trần chi tiêu phải lớn hơn 0 và không quá {MAX_SPEND_CAP:.0f}")
    target = _target(entry, org_id, environment)
    status, payload = _request(target, "POST", SPEND_CAPS_PATH, body={"ad_account_id": ad_account_id,
                                                                      "monthly_cap": monthly_cap},
                               transport=transport, connector_id=entry.connector_id)
    code = _remote_code(payload)
    if status == 404:
        raise McpCallError("not_found", "không thấy tài khoản quảng cáo này trong tài sản của org" if code
                           else f"MCP server {target.origin} chưa hỗ trợ trần chi tiêu")
    if status == 400 and code is not None:
        raise McpCallError("invalid_argument", f"server từ chối trần chi tiêu ({code})")
    payload = _checked(target, status, payload)
    currency = payload.get("currency")
    return {"ad_account_id": ad_account_id, "monthly_cap": _cap(payload.get("monthly_cap")),
            "currency": currency if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency) else None}


@dataclass(frozen=True)
class ForgetResult:
    """Kết quả xóa dữ liệu org ở một server (Spec 113 của bước 3): một dòng cho mỗi origin có luồng OAuth."""

    connector_ids: tuple[str, ...]
    origin: str
    removed: int = 0
    revoked: int = 0
    error_code: str | None = None


def forget_org(org_id: str, directory: McpDirectory, *, environment: str | None = None,
               transport: httpx2.BaseTransport | None = None) -> list[ForgetResult]:
    """Thu hồi + xóa mọi tài khoản (org và cá nhân) của org ở mọi server có luồng OAuth của danh mục. Không raise: server
    lỗi → `error_code` (bước xóa org ghi lại và thử lại sau). Server cũ không có `/admin/oauth/forget-org` → ngắt tài
    khoản org và từng người đã liên kết bằng giao thức cũ."""
    groups: dict[str, list[DirectoryEntry]] = {}
    for entry in directory.connectors:
        if entry.org_oauth or entry.user_oauth:
            groups.setdefault(entry.origin, []).append(entry)
    results = []
    for origin, entries in groups.items():
        ids = tuple(entry.connector_id for entry in entries)
        try:
            target = _target(entries[0], org_id, environment)
            status, payload = _request(target, "POST", FORGET_ORG_PATH, body={}, transport=transport)
            if status == 404 and _remote_code(payload) is None:
                removed, revoked = _forget_legacy(entries, org_id, environment, transport)
            else:
                payload = _checked(target, status, payload)
                removed = payload.get("removed") if isinstance(payload.get("removed"), int) else 0
                revoked = payload.get("revoked") if isinstance(payload.get("revoked"), int) else 0
            results.append(ForgetResult(connector_ids=ids, origin=origin, removed=removed, revoked=revoked))
        except McpCallError as error:
            results.append(ForgetResult(connector_ids=ids, origin=origin, error_code=error.code))
    return results


def _forget_legacy(entries: list[DirectoryEntry], org_id: str, environment: str | None,
                   transport: httpx2.BaseTransport | None) -> tuple[int, int]:
    removed = revoked = 0
    for entry in entries:
        subjects: list[str | None] = [None] if entry.org_oauth else []
        if entry.user_oauth:
            subjects += [item.subject for item in linked_subjects(entry, org_id, environment=environment,
                                                                  transport=transport)]
        for subject in subjects:
            result = unlink(entry, org_id, subject=subject, environment=environment, transport=transport)
            if result.applicable and result.had_account:
                removed += 1
                revoked += 1 if result.revoked else 0
    return removed, revoked
