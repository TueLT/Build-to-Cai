"""Tài khoản Google của connector trên `tools/connector_kit` (Spec 131 §1–§4, Spec 130, ADR 025).

- **Product** `google` (mục danh mục `google-workspace` của org và `google-personal` của từng người): tài khoản org và
  cá nhân, nhiều tài khoản mỗi org/người, tài khoản mặc định, sức khỏe, kho token theo `CAI_CONNECTOR_VAULT` (Secrets
  Manager ở production), state OAuth niêm phong dùng được ở mọi replica.
- **Hồ sơ scope** (`CAI_GOOGLE_DRIVE_SCOPE`, ADR 025): `picked` = Drive chỉ qua `drive.file` (file người dùng chọn bằng
  Google Picker hoặc do cAI tạo; non-sensitive); `full` = thêm `drive.readonly` (restricted: cần CASA, hoặc app Internal
  / được admin Workspace tin cậy). Sheets và Calendar như nhau ở hai hồ sơ. Spec 175 §7: kết nối **cá nhân** luôn xin
  `full` (bản đồ tài liệu đọc được thư mục công ty người đó có quyền), trừ khi biến đặt `picked` (ép mọi kết nối);
  kết nối của tổ chức giữ mặc định ADR 025.
- **Danh tính** tài khoản = email (chữ thường) trong id_token: khớp cách cAI liên kết người dùng với Google (Spec 057) và
  bản ghi cũ (chỉ có email) nhập lại đúng tài khoản. id_token nhận trực tiếp từ token endpoint qua TLS nên không cần kiểm
  chữ ký (OIDC Core §3.1.3.7).
- **Scope ngầm định:** Google cấp `spreadsheets` thì đọc được như `spreadsheets.readonly`, `calendar.events` thì đọc được
  sự kiện (Spec 023/032): tập scope lưu kèm các scope đọc suy ra.
- **HTTP** tới Google API đi qua `ProviderClient` của kit (`KitOpener`): backoff khi Google giới hạn tốc độ (429, 403
  `rateLimitExceeded`/`userRateLimitExceeded`), không gửi lại lệnh ghi có thể đã tới Google (`outcome_unknown`), ghi nhận
  sức khỏe tài khoản theo từng lời gọi.
- **Nhập kho cũ** (`import_legacy_store`): bản ghi trong file token cũ (`CAI_GOOGLE_MCP_STORE_FILE`, Spec 018/032) được
  chép sang kho mới một lần khi khởi động, rồi file cũ đổi tên `.imported`.
- **Chế độ fake** (`GoogleOAuthSim`): token endpoint giả của Google cho chính adapter OAuth thật; màn đồng ý giả của kit
  liệt kê vài danh tính tổng hợp (thêm danh tính theo `login_hint` như Google chọn sẵn tài khoản).
"""

import base64
import dataclasses
import email.message
import hashlib
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # thư mục tools/

from connector_kit import errors  # noqa: E402 — sau khi thêm tools/ vào sys.path
from connector_kit.accounts import (  # noqa: E402
    STATUS_CONNECTED, STATUS_REAUTH, AccountManager, Grant, ProductConfig, account_id_for, account_path, check_org,
)
from connector_kit.errors import ConnectorError, OAuthFlowError  # noqa: E402
from connector_kit.http import HttpRequest, HttpResponse, ProviderClient, RateSignal, urllib_transport  # noqa: E402
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider  # noqa: E402
from connector_kit.simulator import SimIdentity, SimResponse, SimulatedApi, route  # noqa: E402

from google_backend import BackendError  # noqa: E402 — module cùng thư mục

PRODUCT_ID = "google"
PRODUCT_TITLE = "Google Workspace"
CONNECTOR_IDS = ("google-workspace", "google-personal")
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPE_PROFILE_ENV = "CAI_GOOGLE_DRIVE_SCOPE"
PROFILES = ("picked", "full")
DEFAULT_PROFILE = "full"

_AUTH = "https://www.googleapis.com/auth/"
DRIVE_FILE = _AUTH + "drive.file"
DRIVE_READONLY = _AUTH + "drive.readonly"
SHEETS_READONLY = _AUTH + "spreadsheets.readonly"
SHEETS = _AUTH + "spreadsheets"
CALENDAR_READONLY = _AUTH + "calendar.readonly"
CALENDAR_EVENTS = _AUTH + "calendar.events"
IDENTITY_SCOPES = ("openid", "email")
# Scope ghi bao quyền đọc tương ứng ở màn đồng ý (Spec 023/032).
IMPLIED_READ = {SHEETS: SHEETS_READONLY, CALENDAR_EVENTS: CALENDAR_READONLY}
FAKE_ACCOUNT_EMAIL = "tac-tu-demo@example.test"
FAKE_OTHER_EMAIL = "tro-ly-marketing@example.test"
# Mã lỗi Google (trong `error.errors[].reason`) nghĩa là bị giới hạn tốc độ, trả kèm HTTP 403 hoặc 429.
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})


def scope_profile(value: str | None = None, *, picker: bool = False) -> str:
    """Hồ sơ scope Drive: giá trị/biến môi trường nếu có; không đặt thì `picked` khi server có Google Picker (Spec 131
    §5), `full` khi chưa có (không có cách chọn file thì `drive.file` không đọc được gì)."""
    fallback = "picked" if picker else DEFAULT_PROFILE
    profile = (value if value is not None else os.environ.get(SCOPE_PROFILE_ENV, "")).strip().lower() or fallback
    if profile not in PROFILES:
        raise SystemExit(f"{SCOPE_PROFILE_ENV} phải là một trong {', '.join(PROFILES)}")
    return profile


def personal_scope_profile(value: str | None = None) -> str:
    """Hồ sơ scope của kết nối cá nhân (Spec 175 §7): `full` dù server có Google Picker; `picked` chỉ khi người vận hành
    đặt `CAI_GOOGLE_DRIVE_SCOPE=picked`."""
    raw = (value if value is not None else os.environ.get(SCOPE_PROFILE_ENV, "")).strip().lower()
    return "picked" if raw == "picked" else "full"


def product_config(profile: str = DEFAULT_PROFILE) -> ProductConfig:
    """Scope theo hồ sơ (ADR 025): đọc bắt buộc, ghi (thiếu thì tool ghi trả `insufficient_scope`), danh tính."""
    if profile == "picked":
        read, write = (DRIVE_FILE, SHEETS_READONLY, CALENDAR_READONLY), (SHEETS, CALENDAR_EVENTS)
    else:
        read, write = (DRIVE_READONLY, SHEETS_READONLY, CALENDAR_READONLY), (SHEETS, DRIVE_FILE, CALENDAR_EVENTS)
    return ProductConfig(PRODUCT_ID, PRODUCT_TITLE, CONNECTOR_IDS, required_scopes=read, write_scopes=write,
                         optional_scopes=IDENTITY_SCOPES)


def granted_scopes(scopes: tuple[str, ...] | list[str], *products: ProductConfig) -> tuple[str, ...]:
    """Scope đã cấp, cộng scope đọc suy ra, chỉ giữ scope của các bộ scope của product (không lưu `openid`/`email`)."""
    granted = set(scopes)
    granted |= {read for write, read in IMPLIED_READ.items() if write in granted}
    known = set(IMPLIED_READ.values())
    for product in products:
        known |= set(product.required_scopes) | set(product.write_scopes)
    return tuple(sorted(granted & known))


def id_token_email(id_token: str) -> str | None:
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    value = claims.get("email") if isinstance(claims, dict) else None
    return value.lower() if isinstance(value, str) and "@" in value else None


def oauth_config(client_id: str, client_secret: str, redirect_uri: str, *, authorize_url: str = AUTH_URL) -> OAuth2Config:
    # `access_type=offline` + `prompt=consent`: Google luôn trả refresh token (kể cả khi kết nối lại cùng tài khoản).
    return OAuth2Config(authorize_url=authorize_url, token_url=TOKEN_URL, client_id=client_id,
                        client_secret=client_secret, redirect_uri=redirect_uri, revoke_url=REVOKE_URL,
                        extra_authorize_params={"access_type": "offline", "prompt": "consent"})


class GoogleOAuthProvider(StandardOAuth2Provider):
    """OAuth 2.0 + PKCE của Google; danh tính = email trong id_token; scope đã cấp chuẩn hóa theo `granted_scopes`."""

    def __init__(self, config: OAuth2Config, client: ProviderClient, product: ProductConfig, *,
                 clock: Callable[[], float] = time.time, personal_product: ProductConfig | None = None) -> None:
        super().__init__(config, client, self._identify, clock=clock)
        self.product = product
        # Spec 175 §7: scope của kết nối cá nhân có thể rộng hơn (drive.readonly); giữ cả hai bộ khi chuẩn hóa.
        self.products = (product,) if personal_product is None else (product, personal_product)

    def _identify(self, access_token: str, payload: dict[str, Any]) -> tuple[str, str]:
        found = id_token_email(str(payload.get("id_token") or ""))
        if found is None:
            if payload.get("refresh_token"):
                self.revoke({"refresh_token": str(payload["refresh_token"])})
            raise OAuthFlowError("no_email")
        return found, found

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        grant = super().exchange(code=code, verifier=verifier, scopes=scopes)
        return dataclasses.replace(grant, scopes=granted_scopes(grant.scopes, *self.products))


def google_rate_limited(response: HttpResponse) -> RateSignal | None:
    if response.status not in (403, 429):
        return None
    body = response.json()
    reasons = {str(item.get("reason")) for item in ((body or {}).get("error") or {}).get("errors") or []
               if isinstance(item, dict)} if isinstance(body, dict) else set()
    return RateSignal(True) if response.status == 429 or reasons & RATE_LIMIT_REASONS else None


def provider_client(transport: Any = None) -> ProviderClient:
    return ProviderClient(transport or urllib_transport, rate_limited=google_rate_limited)


# --- HTTP của GoogleApiBackend qua ProviderClient ---


class _Body:
    """Response kiểu `urllib` (context manager + `read(n)`) cho `GoogleApiBackend`."""

    def __init__(self, response: HttpResponse) -> None:
        self._raw = response.body
        self.status = response.status
        self.headers = response.headers

    def read(self, size: int | None = None) -> bytes:
        return self._raw if size is None or size < 0 else self._raw[:size]

    def __enter__(self) -> "_Body":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


def _canonical(name: str) -> str:
    return "-".join(part.capitalize() for part in name.split("-"))


class KitOpener:
    """`opener(request, timeout)` của `GoogleApiBackend` đi qua `ProviderClient` (backoff, không gửi lại lệnh ghi).

    HTTP ≥ 400 trả về như `urllib.error.HTTPError` để backend giữ cách đổi mã lỗi hiện có; lỗi của kit (giới hạn tốc
    độ, nhà cung cấp không phản hồi, `outcome_unknown`) thành `BackendError` cùng mã. `on_ok` / `on_error` ghi sức khỏe
    tài khoản."""

    def __init__(self, client: ProviderClient, *, on_ok: Callable[[], None] = lambda: None,
                 on_error: Callable[[str, float | None], None] = lambda code, retry: None) -> None:
        self.client = client
        self.on_ok = on_ok
        self.on_error = on_error

    def __call__(self, request: urllib.request.Request, timeout: float) -> _Body:
        method = request.get_method()
        headers = {_canonical(name): value for name, value in request.header_items()}
        http = HttpRequest(method, request.full_url, headers, request.data, write=method not in {"GET", "HEAD"})
        try:
            response = self.client.send(http)
        except ConnectorError as error:
            self.on_error(error.code, error.retry_after)
            raise BackendError(error.code, error.message) from None
        if response.status >= 400:
            if response.status == 401:
                self.on_error(errors.REAUTH_REQUIRED, None)
            elif response.status >= 500:
                self.on_error(errors.PROVIDER_ERROR, None)
            message = email.message.Message()
            for name, value in response.headers.items():
                message[name] = value
            raise urllib.error.HTTPError(request.full_url, response.status, "Google API error", message,
                                         io.BytesIO(response.body))
        self.on_ok()
        return _Body(response)


class StaticToken:
    """Access token đã lấy cho một lời gọi tool (cùng giao diện `.get()` với `ServiceAccountToken`)."""

    def __init__(self, token: str) -> None:
        self._token = token

    def get(self) -> str:
        return self._token


def backend_error(error: ConnectorError) -> BackendError:
    return BackendError(error.code, error.message, details=error.details)


# --- Nhập kho token cũ (Spec 018/032) ---


def import_legacy_store(path: Path, key: str, manager: AccountManager, *, clock: Callable[[], float] | None = None,
                        log: Callable[[str], None] = lambda line: print(line, file=sys.stderr)) -> int:
    """Chép bản ghi của file token cũ sang kho của kit (chỉ cho org/người chưa có tài khoản ở kho mới), đổi tên file cũ
    thành `<tên>.imported`; trả số tài khoản đã chép. Khóa sai / file hỏng → `SystemExit` (như lúc server cũ đọc)."""
    if not path.is_file():
        return 0
    from cryptography.fernet import Fernet, InvalidToken

    try:
        data = json.loads(Fernet(key.encode("ascii")).decrypt(path.read_bytes()).decode("utf-8"))
    except (InvalidToken, ValueError, UnicodeEncodeError, OSError):
        raise SystemExit(f"không giải mã được {path.name} (file token cũ) bằng khóa của kho; sai khóa hoặc file hỏng") \
            from None
    now = (clock or time.time)()
    imported = 0
    for store_key, old in sorted((data or {}).items()):
        org, _, subject = str(store_key).partition("/")
        email_value = str((old or {}).get("email") or "").lower()
        try:
            check_org(org)
        except ConnectorError:
            continue
        if "@" not in email_value or manager.records(org, subject or None):
            continue
        account_id = account_id_for(PRODUCT_ID, email_value)
        connected = old.get("status") == STATUS_CONNECTED and bool(old.get("refresh_token"))
        # Bản ghi trước Spec 023 không có `scopes`: chỉ có scope đọc cũ.
        scopes = old.get("scopes") or [DRIVE_READONLY, SHEETS_READONLY, CALENDAR_READONLY]
        when = float(old.get("updated_at") or now)
        record = {"account_id": account_id, "provider_user_id": email_value, "label": email_value,
                  "status": STATUS_CONNECTED if connected else STATUS_REAUTH,
                  "scopes": list(granted_scopes(tuple(scopes), manager.product_for(subject or None))),
                  "credentials": {"refresh_token": str(old["refresh_token"])} if connected else {},
                  "refresh_expires_at": None, "connected_at": when, "updated_at": now, "last_ok_at": when,
                  "imported_from": "legacy_store"}
        manager.vault.put(account_path(PRODUCT_ID, org, subject or None, account_id), record)
        manager.set_default(org, subject or None, account_id)
        imported += 1
    path.rename(path.with_name(path.name + ".imported"))
    log(f"[mcp-google] đã chép {imported} tài khoản từ file token cũ {path.name} sang kho mới")
    return imported


# --- Google giả (chế độ fake, test) ---


def _unsigned_jwt(claims: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode("utf-8")).rstrip(b"=").decode("ascii")

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."


class GoogleOAuthSim(SimulatedApi):
    """Token endpoint + thu hồi của Google giả (không gọi Google). Danh tính tổng hợp; màn đồng ý giả của kit thêm danh
    tính theo `login_hint` (email cAI yêu cầu, Spec 057) như Google chọn sẵn tài khoản đó."""

    def __init__(self) -> None:
        super().__init__([SimIdentity("demo", FAKE_ACCOUNT_EMAIL, FAKE_ACCOUNT_EMAIL),
                          SimIdentity("other", FAKE_OTHER_EMAIL, FAKE_OTHER_EMAIL)])

    def identity_for(self, label: str) -> str:
        """Id danh tính có nhãn `label` (email); chưa có thì thêm (người dùng đăng nhập Google bằng email đó)."""
        wanted = label.lower()
        with self.lock:
            for identity in self.identities.values():
                if identity.label == wanted:
                    return identity.identity_id
            identity_id = "hint-" + hashlib.sha256(wanted.encode("utf-8")).hexdigest()[:10]
            self.identities[identity_id] = SimIdentity(identity_id, wanted, wanted)
            return identity_id

    def identity_list(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]:
        if login_hint and "@" in login_hint and len(login_hint) <= 320:
            self.identity_for(login_hint)
        return super().identity_list(product, login_hint)

    def expire_all(self) -> None:
        for identity_id in list(self.identities):
            self.expire(identity_id)

    def restore_all(self) -> None:
        for identity_id in list(self.identities):
            self.restore(identity_id)

    @route("POST", r"/token")
    def token(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        form = body if isinstance(body, dict) else {}
        if form.get("grant_type") == "authorization_code":
            taken = self.take_code(form.get("code", ""))
            if taken is None:
                return SimResponse(400, {"error": "invalid_grant"})
            product, identity, scopes = taken
            access, refresh = self.mint(product, identity, scopes)
            return SimResponse(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3599,
                                     "token_type": "Bearer", "scope": " ".join((*scopes, "openid")),
                                     "id_token": _unsigned_jwt({"email": identity.label, "sub": identity.identity_id,
                                                                "email_verified": True})})
        info = self.refresh_for(form.get("refresh_token", ""))
        if info is None:
            return SimResponse(400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
        access, _ = self.mint(info.product, self.identities[info.identity_id], info.scopes, refresh=False)
        return SimResponse(200, {"access_token": access, "expires_in": 3599, "token_type": "Bearer",
                                 "scope": " ".join(info.scopes)})

    @route("POST", r"/revoke")
    def revoke(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        self.revoke_token((body or {}).get("token", "") if isinstance(body, dict) else "")
        return SimResponse(200, {})
