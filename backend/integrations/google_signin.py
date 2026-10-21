"""Đăng nhập cAI bằng tài khoản Google (Spec 057 §1): OpenID Connect, Authorization Code + PKCE S256.

- Chỉ xin `openid email profile`, `prompt=select_account` (trang đăng nhập chính thức của Google, Q4). cAI không giữ token
  API Google: token đổi được ở callback chỉ dùng để đọc ID token rồi bỏ.
- PKCE verifier suy ra từ `state` bằng HMAC-SHA256 với `CAI_SESSION_SECRET` (không lưu verifier); state và nonce chỉ lưu
  hash phía server (`google_signin_states`).
- **Xác minh ID token** (https://developers.google.com/identity/openid-connect/openid-connect#validatinganidtoken): chữ
  ký RS256 theo JWKS của Google (cache theo `Cache-Control: max-age`, kid lạ → tải lại một lần), `iss` là
  `https://accounts.google.com` hoặc `accounts.google.com`, `aud` = client id, `exp`/`iat` (lệch đồng hồ 60 giây),
  `nonce` khớp hash đã lưu; bắt buộc `email_verified`. Dùng PyJWT (`pyjwt[crypto]`, có sẵn qua MCP SDK — không thêm
  dependency).
- Mọi lời gọi mạng qua `opener` tiêm được (test dùng JWKS/token endpoint giả). Lỗi thành `SigninError` với mã ổn định,
  không chứa token, code hay secret.
- E2E trình duyệt (`CAI_GOOGLE_SIGNIN_FAKE_URL`, chỉ `CAI_ENV=test`): ba endpoint trỏ sang Google giả
  `tools/e2e/fake_google_signin.py` cùng đường dẫn; mọi bước xác minh giữ nguyên.
"""

import base64
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt

from runtime_config import GoogleSigninSettings, google_signin_fake_url

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
JWKS_URI = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SCOPES = "openid email profile"
HTTP_TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 256_000
CLOCK_SKEW_SECONDS = 60
DEFAULT_JWKS_TTL_SECONDS = 3600
MAX_JWKS_TTL_SECONDS = 24 * 3600
_MAX_AGE = re.compile(r"max-age=(\d+)")

# (request, timeout) → response có `.read()`, `.headers`; giống `urllib.request.urlopen`.
Opener = Callable[[urllib.request.Request, float], Any]


def default_opener(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 — URL cố định của Google (hay Google giả E2E)


class SigninError(Exception):
    """Lỗi luồng đăng nhập; `code` ổn định, không chứa dữ liệu nhạy cảm."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def pkce_verifier(secret: str, state: str) -> str:
    """Verifier PKCE (43 ký tự base64url) suy ra từ state: không lưu verifier, kẻ có state mà không có secret không tính
    được."""
    return _b64url(hmac.new(secret.encode("utf-8"), f"pkce|{state}".encode("utf-8"), hashlib.sha256).digest())


def code_challenge(verifier: str) -> str:
    return _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class OidcEndpoints:
    authorization: str
    token: str
    jwks: str


GOOGLE_ENDPOINTS = OidcEndpoints(AUTHORIZATION_ENDPOINT, TOKEN_ENDPOINT, JWKS_URI)


def oidc_endpoints() -> OidcEndpoints:
    """Endpoint OIDC của Google; E2E (`CAI_GOOGLE_SIGNIN_FAKE_URL`) trỏ sang Google giả cùng đường dẫn."""
    fake = google_signin_fake_url()
    if fake is None:
        return GOOGLE_ENDPOINTS
    return OidcEndpoints(f"{fake}/o/oauth2/v2/auth", f"{fake}/token", f"{fake}/oauth2/v3/certs")


def authorization_url(settings: GoogleSigninSettings, *, state: str, nonce: str) -> str:
    params = {
        "client_id": settings.client_id, "redirect_uri": settings.redirect_uri, "response_type": "code",
        "scope": SCOPES, "state": state, "nonce": nonce, "prompt": "select_account",
        "code_challenge": code_challenge(pkce_verifier(settings.session_secret, state)),
        "code_challenge_method": "S256",
    }
    return f"{oidc_endpoints().authorization}?{urllib.parse.urlencode(params)}"


@dataclass(frozen=True)
class GoogleProfile:
    """Phần ID token cAI dùng: `sub` (khóa ổn định), email đã xác minh, tên hiển thị."""

    sub: str
    email: str
    name: str | None = None


def _read(response: Any) -> bytes:
    raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise SigninError("google_response_too_large")
    return raw


class JwksCache:
    """Khóa công khai của Google theo `kid`; tải lại khi hết hạn cache hoặc gặp kid lạ (Google xoay khóa)."""

    def __init__(self, *, uri: str | None = None, opener: Opener = default_opener,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._uri = uri
        self._opener = opener
        self._clock = clock
        self._keys: dict[str, Any] = {}
        self._expires = 0.0
        self._lock = threading.Lock()

    def _fetch(self) -> None:
        try:
            uri = self._uri or oidc_endpoints().jwks
            with self._opener(urllib.request.Request(uri), HTTP_TIMEOUT_SECONDS) as response:
                raw = _read(response)
                cache_control = str(getattr(response, "headers", {}).get("Cache-Control", "") or "")
        except SigninError:
            raise
        except (urllib.error.URLError, OSError):
            raise SigninError("google_unreachable") from None
        try:
            keys = jwt.PyJWKSet.from_dict(json.loads(raw)).keys
        except (ValueError, jwt.PyJWKError, jwt.PyJWKSetError):
            raise SigninError("jwks_invalid") from None
        match = _MAX_AGE.search(cache_control)
        ttl = min(int(match.group(1)), MAX_JWKS_TTL_SECONDS) if match else DEFAULT_JWKS_TTL_SECONDS
        self._keys = {key.key_id: key for key in keys if key.key_id}
        self._expires = self._clock() + ttl

    def key(self, kid: str) -> Any:
        with self._lock:
            if self._clock() >= self._expires:
                self._fetch()
            if kid not in self._keys:
                self._fetch()  # khóa mới sau khi Google xoay khóa
            key = self._keys.get(kid)
        if key is None:
            raise SigninError("id_token_invalid")
        return key


class GoogleSigninClient:
    """Đổi code lấy ID token và xác minh ID token. Một instance dùng chung (JWKS cache trong bộ nhớ process)."""

    def __init__(self, *, opener: Opener = default_opener, jwks: JwksCache | None = None,
                 now: Callable[[], float] = time.time) -> None:
        self._opener = opener
        self._jwks = jwks or JwksCache(opener=opener)
        self._now = now

    def exchange_code(self, settings: GoogleSigninSettings, *, code: str, state: str) -> str:
        """ID token (chuỗi JWT) từ authorization code; access token Google trả kèm bị bỏ, không lưu."""
        body = urllib.parse.urlencode({
            "code": code, "client_id": settings.client_id, "client_secret": settings.client_secret,
            "redirect_uri": settings.redirect_uri, "grant_type": "authorization_code",
            "code_verifier": pkce_verifier(settings.session_secret, state),
        }).encode("ascii")
        request = urllib.request.Request(oidc_endpoints().token, data=body, method="POST",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with self._opener(request, HTTP_TIMEOUT_SECONDS) as response:
                raw = _read(response)
        except SigninError:
            raise
        except urllib.error.HTTPError:
            raise SigninError("token_exchange_failed") from None
        except (urllib.error.URLError, OSError):
            raise SigninError("google_unreachable") from None
        try:
            payload = json.loads(raw)
        except ValueError:
            raise SigninError("token_exchange_failed") from None
        token = payload.get("id_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise SigninError("token_exchange_failed")
        return token

    def verify_id_token(self, token: str, *, client_id: str, nonce_hash: str) -> GoogleProfile:
        """Claims đã xác minh; sai chữ ký/`iss`/`aud`/hết hạn/`nonce`/thiếu `email_verified` → `SigninError`."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise SigninError("id_token_invalid") from None
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str) or not kid:
            raise SigninError("id_token_invalid")
        key = self._jwks.key(kid)
        try:
            claims = jwt.decode(token, key=key, algorithms=["RS256"], audience=client_id, issuer=list(ISSUERS),
                                leeway=CLOCK_SKEW_SECONDS, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except jwt.PyJWTError:
            raise SigninError("id_token_invalid") from None
        if claims.get("iat", 0) > self._now() + CLOCK_SKEW_SECONDS:
            raise SigninError("id_token_invalid")
        nonce = claims.get("nonce")
        if not isinstance(nonce, str) or not hmac.compare_digest(sha256_hex(nonce), nonce_hash):
            raise SigninError("id_token_invalid")
        sub, email = claims.get("sub"), claims.get("email")
        if not isinstance(sub, str) or not sub or not isinstance(email, str) or "@" not in email:
            raise SigninError("id_token_invalid")
        if claims.get("email_verified") not in (True, "true"):
            raise SigninError("email_unverified")
        name = claims.get("name")
        return GoogleProfile(sub=sub, email=email.strip().lower(), name=name if isinstance(name, str) else None)


_DEFAULT_CLIENT: GoogleSigninClient | None = None


def default_client() -> GoogleSigninClient:
    """Client dùng chung của process (JWKS cache sống cùng process API)."""
    global _DEFAULT_CLIENT
    if _DEFAULT_CLIENT is None:
        _DEFAULT_CLIENT = GoogleSigninClient()
    return _DEFAULT_CLIENT
