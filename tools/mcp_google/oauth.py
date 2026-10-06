"""Kết nối Google bằng OAuth của org (Spec 018) và của từng người dùng (Spec 032): phiên đăng nhập, lưu refresh
token, làm mới, thu hồi.

Refresh token chỉ nằm phía server này (file mã hóa ngoài git, `EncryptedFileTokenStore`), không bao giờ đi qua
cAI, không vào log hay lỗi. Có hai loại tài khoản, phân biệt bởi account key trong store:

- **Org account** (Spec 018): key = `org_id` (giữ nguyên dạng cũ để bản ghi hiện có đọc lại được). cAI gửi
  `org_id` trong header, không gửi subject — một org một tài khoản, admin kết nối.
- **User account** (Spec 032): key = `"<org_id>/<subject>"`; subject là principal id của người dùng do cAI gửi
  trong `X-Cai-Subject-Id` khi gọi tool họ `personal_*` (subject có thể tin vì request đã qua bearer của cAI).
  Mỗi member tự kết nối tài khoản Google của mình; subject chưa link → `user_account_not_connected`.

- `LoginSessions`: `state` ngẫu nhiên dùng một lần, hết hạn sau `STATE_TTL_SECONDS`, kèm PKCE verifier và
  subject của phiên.
- `GoogleOAuthClient`: authorization URL, đổi code lấy token (PKCE), làm mới access token, thu hồi token. Gọi
  endpoint Google bằng `urllib` qua `opener` (test truyền HTTP giả).
- `FakeOAuthClient`: luồng OAuth giả cho test/E2E, không gọi Google; "màn đồng ý" là trang của chính server.
- `OrgAccounts`: ghép ba phần trên; `access_token(org_id, subject)` làm mới từ refresh token, Google trả
  `invalid_grant` (hết 7 ngày ở chế độ Testing, bị thu hồi) → xóa refresh token của account, đánh dấu
  `reauth_required`, lỗi có cấu trúc `google_reauth_required`. Org chưa kết nối → `google_not_connected`; user
  chưa link → `user_account_not_connected`. `subjects(org_id)` liệt kê user đã link (Spec 032, tắt connector).

**Đúng tài khoản** (Spec 057, sửa 06/10/2026): phiên đăng nhập có thể mang `expected_email` (cAI gửi email Google
đã liên kết của người dùng; lưu cùng state phía server, không nhận lại từ trình duyệt ở callback). Authorization URL
thêm `login_hint` (Google chọn sẵn tài khoản đó); ở callback email trong ID token khác `expected_email` (không phân
biệt hoa thường) → thu hồi token vừa nhận, không lưu, lỗi `account_mismatch`. Không có `expected_email` → như cũ.

Scope (Spec 023, Spec 032): xin scope đọc (bắt buộc) + scope ghi `WRITE_SCOPES`; lưu tập scope Google đã cấp theo
account. Người dùng bỏ chọn quyền ghi ở màn đồng ý, hoặc kết nối trước Spec 023 (bản ghi không có `scopes`) → vẫn
đọc được, `write_access: false` ở trạng thái, tool ghi trả `insufficient_scope` (kết nối lại để cấp quyền ghi).
"""

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple, Protocol

from google_backend import HTTP_TIMEOUT_SECONDS, SCOPES, WRITE_SCOPES, BackendError, Opener, default_opener

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
OAUTH_SCOPES = ("openid", "email", *SCOPES, *WRITE_SCOPES)
# `org_id` của cAI (Slug của Template), gợi ý trang trả về (connector_id của danh mục) và subject — principal id
# của người dùng (Spec 032; cAI gửi trong `X-Cai-Subject-Id`).
ORG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
RETURN_HINT_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
SUBJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,126}$")
# Spec 057 (06/10/2026): email cAI yêu cầu cho phiên đăng nhập (tài khoản Google đã liên kết của người dùng) và đường
# dẫn trả về tương đối (cùng origin với trang trả về đã cấu hình).
EXPECTED_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")
MAX_EXPECTED_EMAIL_CHARS = 320
MAX_RETURN_PATH_CHARS = 2048
# Hằng số (đề xuất khởi điểm): phiên đăng nhập ngắn, số phiên chờ tối đa để không phình bộ nhớ.
STATE_TTL_SECONDS = 600
MAX_PENDING_STATES = 200
TOKEN_SKEW_SECONDS = 120
FAKE_ACCOUNT_EMAIL = "tac-tu-demo@example.test"

STATUS_CONNECTED = "connected"
STATUS_REAUTH = "reauth_required"
STATUS_NOT_CONNECTED = "not_connected"


class InvalidGrant(Exception):
    """Google từ chối refresh token (hết hạn, bị thu hồi); không mang giá trị token."""


class OAuthError(Exception):
    """Lỗi luồng đăng nhập; `code` ổn định để trả về trang Kết nối (không chứa token)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def check_org_id(value: str | None) -> str:
    if value is None or not ORG_ID_RE.match(value):
        raise BackendError("google_not_connected", "thiếu hoặc sai org_id trong header của cAI")
    return value


def check_subject(value: str | None) -> str | None:
    """Subject hợp lệ hoặc None; sai định dạng coi như không có (tool personal trả `subject_missing`)."""
    if value is None:
        return None
    return value if SUBJECT_ID_RE.match(value) else None


def check_expected_email(value: Any) -> str | None:
    """Email (lowercase) hoặc None khi không gửi; sai định dạng → `ValueError`."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_EXPECTED_EMAIL_CHARS or not EXPECTED_EMAIL_RE.match(value):
        raise ValueError("expected_email không hợp lệ")
    return value.lower()


def check_return_path(value: Any) -> str | None:
    """Đường dẫn tương đối (`/…`, không `//`, không `\\`, không ký tự điều khiển, không fragment) hoặc None khi không
    gửi; sai → `ValueError`. Server ghép vào origin của trang trả về đã cấu hình nên không chuyển hướng ra ngoài."""
    if value is None or value == "":
        return None
    if (not isinstance(value, str) or len(value) > MAX_RETURN_PATH_CHARS or not value.startswith("/")
            or value.startswith("//") or "\\" in value or "#" in value
            or any(ord(char) < 33 or ord(char) == 127 for char in value)):
        raise ValueError("return_path không hợp lệ")
    return value


def account_key(org_id: str, subject: str | None) -> str:
    """Key của account trong token store: org giữ nguyên dạng cũ (đọc lại bản ghi Spec 018); user thêm `/<subject>`.

    Subject không chứa `/` (SUBJECT_ID_RE) nên không đè lên key org.
    """
    return org_id if subject is None else f"{org_id}/{subject}"


# --- Lưu token ---


class TokenStore(Protocol):
    def get(self, org_id: str) -> dict[str, Any] | None: ...

    def put(self, org_id: str, record: dict[str, Any]) -> None: ...

    def delete(self, org_id: str) -> None: ...

    def keys(self) -> tuple[str, ...]: ...


class MemoryTokenStore:
    """Token trong bộ nhớ process (chế độ fake, test)."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def get(self, org_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._data.get(org_id)
            return dict(record) if record is not None else None

    def put(self, org_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data[org_id] = dict(record)

    def delete(self, org_id: str) -> None:
        with self._lock:
            self._data.pop(org_id, None)

    def keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._data)


class EncryptedFileTokenStore:
    """Token theo org trong một file mã hóa Fernet (AES-128-CBC + HMAC-SHA256, `cryptography`).

    Khóa (`Fernet.generate_key()`) đọc từ env của server; sai khóa hoặc file hỏng → lỗi khi khởi động, không in
    nội dung. Ghi nguyên tử (file tạm rồi `os.replace`).
    """

    def __init__(self, path: Path, key: str) -> None:
        from cryptography.fernet import Fernet, InvalidToken

        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            raise OAuthError("store_key_invalid") from None
        self._invalid = InvalidToken
        self._path = path
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._fernet.decrypt(self._path.read_bytes()).decode("utf-8"))
        except (self._invalid, ValueError, OSError):
            raise OAuthError("store_unreadable") from None

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(self._path.suffix + ".tmp")
        temporary.write_bytes(self._fernet.encrypt(json.dumps(self._data, sort_keys=True).encode("utf-8")))
        os.replace(temporary, self._path)

    def get(self, org_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._data.get(org_id)
            return dict(record) if record is not None else None

    def put(self, org_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._data[org_id] = dict(record)
            self._save()

    def delete(self, org_id: str) -> None:
        with self._lock:
            if self._data.pop(org_id, None) is not None:
                self._save()

    def keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._data)


# --- Phiên đăng nhập (state + PKCE) ---


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def pkce_challenge(verifier: str) -> str:
    return _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


class PendingLogin(NamedTuple):
    """Phiên đăng nhập chờ callback. `expected_email`, `return_path` (Spec 057, 06/10/2026) do cAI gửi lúc bắt đầu,
    chỉ nằm phía server (callback không nhận lại từ trình duyệt)."""

    org_id: str
    subject: str | None
    verifier: str
    return_hint: str | None
    expected_email: str | None = None
    return_path: str | None = None


class LoginSessions:
    """`state` → `PendingLogin`; dùng một lần, hết hạn ngắn."""

    def __init__(self, *, ttl_seconds: float = STATE_TTL_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._pending: dict[str, tuple[float, PendingLogin]] = {}
        self._lock = threading.Lock()

    def create(self, org_id: str, return_hint: str | None, subject: str | None = None, *,
               expected_email: str | None = None, return_path: str | None = None) -> tuple[str, str]:
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        now = self._clock()
        with self._lock:
            self._pending = {key: value for key, value in self._pending.items() if value[0] > now}
            if len(self._pending) >= MAX_PENDING_STATES:
                raise OAuthError("too_many_pending_logins")
            self._pending[state] = (now + self._ttl, PendingLogin(org_id, subject, verifier, return_hint,
                                                                  expected_email, return_path))
        return state, verifier

    def peek(self, state: str) -> PendingLogin | None:
        """Phiên của state còn hiệu lực, không tiêu thụ (trang đồng ý giả)."""
        with self._lock:
            entry = self._pending.get(state)
        if entry is None or entry[0] <= self._clock():
            return None
        return entry[1]

    def consume(self, state: str) -> PendingLogin | None:
        """Phiên của state và xóa state; None nếu không có, đã dùng hoặc hết hạn."""
        with self._lock:
            entry = self._pending.pop(state, None)
        if entry is None or entry[0] <= self._clock():
            return None
        return entry[1]


# --- Client OAuth ---


class OAuthClient(Protocol):
    def authorization_url(self, state: str, challenge: str, login_hint: str | None = None) -> str: ...

    def exchange(self, code: str, verifier: str) -> tuple[str, str, tuple[str, ...]]: ...

    def refresh(self, refresh_token: str) -> tuple[str, float]: ...

    def revoke(self, token: str) -> bool: ...


def _post_form(opener: Opener, url: str, fields: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    with opener(request, HTTP_TIMEOUT_SECONDS) as response:
        raw = response.read()
    return json.loads(raw.decode("utf-8")) if raw else {}


def _error_code(error: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(error.read().decode("utf-8")).get("error", ""))
    except (ValueError, OSError, AttributeError):
        return ""


def id_token_email(id_token: str) -> str | None:
    """Email trong payload của id_token nhận **trực tiếp** từ token endpoint của Google qua TLS (OIDC Core §3.1.3.7
    cho phép dựa vào TLS thay vì kiểm chữ ký trong trường hợp này)."""
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    email = claims.get("email")
    return str(email) if isinstance(email, str) and "@" in email else None


class GoogleOAuthClient:
    """OAuth 2.0 cho web server app của Google (authorization code + PKCE, `access_type=offline`)."""

    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, *, opener: Opener = default_opener) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._opener = opener

    def authorization_url(self, state: str, challenge: str, login_hint: str | None = None) -> str:
        params = {"client_id": self._client_id, "redirect_uri": self._redirect_uri, "response_type": "code",
                  "scope": " ".join(OAUTH_SCOPES), "state": state, "code_challenge": challenge,
                  "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
        if login_hint:
            # Spec 057 (06/10/2026): Google chọn sẵn tài khoản này; người dùng vẫn đổi được nên callback kiểm lại email.
            params["login_hint"] = login_hint
        return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

    def exchange(self, code: str, verifier: str) -> tuple[str, str, tuple[str, ...]]:
        """(refresh token, email, scope Google đã cấp). Thiếu scope đọc → thu hồi, lỗi; thiếu scope ghi vẫn nhận."""
        try:
            payload = _post_form(self._opener, TOKEN_URL, {
                "grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                "client_id": self._client_id, "client_secret": self._client_secret, "redirect_uri": self._redirect_uri})
        except urllib.error.HTTPError:
            raise OAuthError("token_exchange_failed") from None
        except (urllib.error.URLError, OSError, ValueError):
            raise OAuthError("google_unreachable") from None
        granted = set(str(payload.get("scope", "")).split())
        # Scope ghi bao quyền đọc tương ứng ở màn đồng ý: `spreadsheets` ⊃ `spreadsheets.readonly` (Sheets API) và
        # `calendar.events` đọc/sửa được sự kiện, tha cho `calendar.readonly` (Spec 023/032).
        implied_read = {
            "https://www.googleapis.com/auth/spreadsheets": "https://www.googleapis.com/auth/spreadsheets.readonly",
            "https://www.googleapis.com/auth/calendar.events": "https://www.googleapis.com/auth/calendar.readonly",
        }
        readable = granted | {read for write, read in implied_read.items() if write in granted}
        if not set(SCOPES) <= readable:
            # Màn đồng ý của Google cho bỏ chọn từng quyền: thiếu quyền đọc Drive/Sheets thì không lưu gì.
            refresh = payload.get("refresh_token") or payload.get("access_token")
            if refresh:
                self.revoke(str(refresh))
            raise OAuthError("insufficient_scope")
        refresh_token = payload.get("refresh_token")
        email = id_token_email(str(payload.get("id_token", "")))
        if not refresh_token:
            raise OAuthError("no_refresh_token")
        if email is None:
            self.revoke(str(refresh_token))
            raise OAuthError("no_email")
        return str(refresh_token), email, tuple(sorted(granted & set(SCOPES + WRITE_SCOPES)))

    def refresh(self, refresh_token: str) -> tuple[str, float]:
        try:
            payload = _post_form(self._opener, TOKEN_URL, {
                "grant_type": "refresh_token", "refresh_token": refresh_token,
                "client_id": self._client_id, "client_secret": self._client_secret})
        except urllib.error.HTTPError as error:
            if _error_code(error) == "invalid_grant":
                raise InvalidGrant() from None
            raise BackendError("google_error", f"Google từ chối làm mới token (HTTP {error.code})") from None
        except (urllib.error.URLError, OSError, ValueError):
            raise BackendError("google_error", "không gọi được Google token endpoint") from None
        token = payload.get("access_token")
        if not token:
            raise BackendError("google_error", "Google không trả access_token")
        return str(token), float(payload.get("expires_in", 3600))

    def revoke(self, token: str) -> bool:
        try:
            _post_form(self._opener, REVOKE_URL, {"token": token})
        except (urllib.error.URLError, OSError, ValueError):
            return False
        return True


class FakeOAuthClient:
    """Luồng OAuth giả (không gọi Google): màn đồng ý là `/oauth/fake-consent` của chính server.

    `expire(...)`/`expire_all()` giả lập Google trả `invalid_grant`; `revoked` ghi các lần thu hồi để test kiểm.
    `issue_code(email)` (trang đồng ý giả) cấp code đổi ra đúng email đó — giả lập người dùng chọn tài khoản ở màn
    Google; code `fake-code-*` khác đổi ra `email` mặc định.
    """

    def __init__(self, public_origin: str, *, email: str = FAKE_ACCOUNT_EMAIL) -> None:
        self.public_origin = public_origin.rstrip("/")
        self.email = email
        # Scope "Google" cấp ở lần đồng ý tiếp theo; test đặt `SCOPES` để giả lập người dùng bỏ chọn quyền ghi.
        self.granted_scopes: tuple[str, ...] = (*SCOPES, *WRITE_SCOPES)
        self.revoked: list[str] = []
        self._expired: set[str] = set()
        self._expire_all = False
        self._codes: dict[str, str] = {}
        self._lock = threading.Lock()

    def authorization_url(self, state: str, challenge: str, login_hint: str | None = None) -> str:
        params = {"state": state} | ({"login_hint": login_hint} if login_hint else {})
        return f"{self.public_origin}/oauth/fake-consent?{urllib.parse.urlencode(params)}"

    def issue_code(self, email: str) -> str:
        code = f"fake-code-{secrets.token_hex(8)}"
        with self._lock:
            if len(self._codes) >= MAX_PENDING_STATES:
                self._codes.clear()
            self._codes[code] = email
        return code

    def exchange(self, code: str, verifier: str) -> tuple[str, str, tuple[str, ...]]:
        if not code.startswith("fake-code-"):
            raise OAuthError("token_exchange_failed")
        with self._lock:
            email = self._codes.pop(code, self.email)
        return f"fake-refresh-{secrets.token_hex(8)}", email, tuple(sorted(self.granted_scopes))

    def refresh(self, refresh_token: str) -> tuple[str, float]:
        with self._lock:
            if self._expire_all or refresh_token in self._expired or refresh_token in self.revoked:
                raise InvalidGrant()
        return f"fake-access-{secrets.token_hex(4)}", 3600.0

    def revoke(self, token: str) -> bool:
        with self._lock:
            self.revoked.append(token)
        return True

    def expire_all(self) -> None:
        with self._lock:
            self._expire_all = True

    def reset(self) -> None:
        with self._lock:
            self._expire_all = False
            self._expired.clear()
            self.revoked.clear()
            self.granted_scopes = (*SCOPES, *WRITE_SCOPES)


# --- Tài khoản theo org ---


class OrgAccounts:
    """Tài khoản Google của từng org (Spec 018) và của từng người dùng (Spec 032).

    Mọi method nhận `(org_id, subject)`: subject None = org account (key `org_id`), subject không None = user
    account (key `"<org>/<subject>"`). Lỗi khi chưa kết nối phân biệt hai loại: `google_not_connected` (org) và
    `user_account_not_connected` (user).
    """

    def __init__(self, client: OAuthClient, store: TokenStore, *, sessions: LoginSessions | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.client = client
        self.store = store
        self.sessions = sessions or LoginSessions()
        self._clock = clock
        self._access: dict[str, tuple[str, str, float]] = {}  # account key → (refresh token, access token, hết hạn)
        self._lock = threading.Lock()

    @staticmethod
    def _not_connected(subject: str | None) -> BackendError:
        if subject is None:
            return BackendError("google_not_connected", "org chưa kết nối tài khoản Google (trang Kết nối của cAI)")
        return BackendError("user_account_not_connected",
                            "bạn chưa kết nối tài khoản Google cá nhân (trang Kết nối của cAI, mục Tài khoản của bạn)")

    def start(self, org_id: str, return_hint: str | None, subject: str | None = None, *,
              expected_email: str | None = None, return_path: str | None = None) -> str:
        state, verifier = self.sessions.create(org_id, return_hint, subject, expected_email=expected_email,
                                               return_path=return_path)
        return self.client.authorization_url(state, pkce_challenge(verifier), expected_email)

    def complete(self, org_id: str, subject: str | None, code: str, verifier: str, *,
                 expected_email: str | None = None) -> str:
        """Đổi code lấy token, lưu theo account (thay tài khoản cũ nếu có, thu hồi token cũ); trả email.

        `expected_email` (Spec 057, 06/10/2026): email của tài khoản vừa đồng ý phải trùng (không phân biệt hoa
        thường); khác → thu hồi token vừa nhận, không lưu gì (tài khoản đang kết nối, nếu có, giữ nguyên), lỗi
        `account_mismatch`."""
        key = account_key(org_id, subject)
        refresh_token, email, scopes = self.client.exchange(code, verifier)
        if expected_email is not None and email.lower() != expected_email.lower():
            self.client.revoke(refresh_token)
            raise OAuthError("account_mismatch")
        previous = self.store.get(key)
        self.store.put(key, {"status": STATUS_CONNECTED, "email": email, "refresh_token": refresh_token,
                             "scopes": sorted(scopes), "updated_at": int(time.time())})
        with self._lock:
            self._access.pop(key, None)
        if previous and previous.get("refresh_token") and previous["refresh_token"] != refresh_token:
            self.client.revoke(str(previous["refresh_token"]))
        return email

    def status(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        """Trạng thái + email; `write_access`: tài khoản đang kết nối đã cấp đủ scope ghi (Spec 023)."""
        record = self.store.get(account_key(org_id, subject))
        if record is None:
            return {"status": STATUS_NOT_CONNECTED, "email": None, "write_access": False}
        status = record.get("status", STATUS_NOT_CONNECTED)
        return {"status": status, "email": record.get("email"),
                "write_access": status == STATUS_CONNECTED and has_write_scopes(record)}

    def subjects(self, org_id: str) -> list[str]:
        """Các subject đã link của org (Spec 032): key user có dạng `"<org>/<subject>"`."""
        prefix = f"{org_id}/"
        return sorted(key[len(prefix):] for key in self.store.keys() if key.startswith(prefix))

    def require_write(self, org_id: str, subject: str | None = None) -> None:
        """Lỗi có cấu trúc nếu account chưa cấp scope ghi (kết nối trước Spec 023 hoặc bỏ chọn quyền ghi)."""
        record = self.store.get(account_key(org_id, subject))
        if record is not None and record.get("status") == STATUS_CONNECTED and not has_write_scopes(record):
            raise BackendError("insufficient_scope", "kết nối Google chỉ có quyền đọc; cần kết nối lại ở trang Kết "
                                                     "nối của cAI và cho phép quyền ghi Google Sheets/Drive/Calendar")

    def disconnect(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        """Thu hồi token với Google (nếu còn) rồi xóa bản ghi của account; `revoked` = Google nhận lệnh thu hồi."""
        key = account_key(org_id, subject)
        record = self.store.get(key)
        revoked = False
        if record and record.get("refresh_token"):
            revoked = self.client.revoke(str(record["refresh_token"]))
        self.store.delete(key)
        with self._lock:
            self._access.pop(key, None)
        return {"status": STATUS_NOT_CONNECTED, "email": None, "had_account": record is not None, "revoked": revoked}

    def access_token(self, org_id: str, subject: str | None = None) -> str:
        key = account_key(org_id, subject)
        record = self.store.get(key)
        if record is None:
            raise self._not_connected(subject)
        refresh_token = record.get("refresh_token")
        if record.get("status") != STATUS_CONNECTED or not refresh_token:
            raise BackendError("google_reauth_required", "kết nối Google đã hết hạn hoặc bị thu hồi; cần kết nối lại "
                                                         "ở trang Kết nối của cAI")
        now = self._clock()
        with self._lock:
            cached = self._access.get(key)
        if cached is not None and cached[0] == refresh_token and now < cached[2]:
            return cached[1]
        try:
            token, expires_in = self.client.refresh(str(refresh_token))
        except InvalidGrant:
            # Hết hạn 7 ngày (app Testing) hoặc bị thu hồi: bỏ refresh token, giữ email để trang báo "cần kết nối lại".
            self.store.put(key, {"status": STATUS_REAUTH, "email": record.get("email"),
                                 "scopes": record.get("scopes") or [], "updated_at": int(time.time())})
            with self._lock:
                self._access.pop(key, None)
            raise BackendError("google_reauth_required", "kết nối Google đã hết hạn hoặc bị thu hồi; cần kết nối lại "
                                                         "ở trang Kết nối của cAI") from None
        with self._lock:
            self._access[key] = (str(refresh_token), token, now + expires_in - TOKEN_SKEW_SECONDS)
        return token


def has_write_scopes(record: dict[str, Any]) -> bool:
    """Bản ghi không có `scopes` (kết nối trước Spec 023) chỉ có scope đọc."""
    return set(WRITE_SCOPES) <= set(record.get("scopes") or ())


class OrgAccessToken:
    """Nguồn access token của một account (org hoặc user, Spec 032) cho `GoogleApiBackend`
    (cùng giao diện `ServiceAccountToken.get`)."""

    def __init__(self, accounts: OrgAccounts, org_id: str, subject: str | None = None) -> None:
        self._accounts = accounts
        self._org_id = org_id
        self._subject = subject

    def get(self) -> str:
        return self._accounts.access_token(self._org_id, self._subject)
