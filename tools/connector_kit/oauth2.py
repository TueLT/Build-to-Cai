"""Adapter OAuth 2.0 authorization code + PKCE + refresh token dùng chung (Google, TikTok Login Kit).

Khác biệt giữa nhà cung cấp nằm trong `OAuth2Config` (tên tham số client, ký tự nối scope, tham số thêm ở URL đồng ý,
endpoint thu hồi) và hàm `identify(access_token, token_payload) -> (provider_user_id, label)`. Credential lưu trong kho:
`{"refresh_token"}`; access token chỉ nằm trong bộ nhớ (cache của `AccountManager`). Nhà cung cấp trả refresh token
mới khi làm mới (TikTok xoay token) → credential cập nhật.
"""

import json
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from connector_kit import errors
from connector_kit.accounts import Grant
from connector_kit.errors import ConnectorError, InvalidGrant, OAuthFlowError
from connector_kit.http import HttpRequest, ProviderClient


@dataclass(frozen=True)
class OAuth2Config:
    authorize_url: str
    token_url: str
    client_id: str
    client_secret: str
    redirect_uri: str
    revoke_url: str | None = None
    client_id_param: str = "client_id"
    scope_separator: str = " "
    extra_authorize_params: dict[str, str] = field(default_factory=dict)
    login_hint_param: str | None = "login_hint"
    # Lỗi làm mới coi là credential hỏng (người dùng phải kết nối lại).
    invalid_grant_codes: frozenset[str] = frozenset({"invalid_grant"})
    use_pkce: bool = True
    # Giây sống của refresh token nếu nhà cung cấp không trả (`refresh_expires_in`); None = không hết hạn.
    default_refresh_ttl: float | None = None


Identify = Callable[[str, dict[str, Any]], tuple[str, str]]


class StandardOAuth2Provider:
    revoke_on_replace = True

    def __init__(self, config: OAuth2Config, client: ProviderClient, identify: Identify, *,
                 clock: Callable[[], float] = time.time) -> None:
        self.config = config
        self.client = client
        self.identify = identify
        self._clock = clock

    def authorization_url(self, *, state: str, challenge: str, scopes: tuple[str, ...],
                          login_hint: str | None) -> str:
        config = self.config
        params = {config.client_id_param: config.client_id, "redirect_uri": config.redirect_uri,
                  "response_type": "code", "scope": config.scope_separator.join(scopes), "state": state,
                  **config.extra_authorize_params}
        if config.use_pkce:
            params |= {"code_challenge": challenge, "code_challenge_method": "S256"}
        if login_hint and config.login_hint_param:
            params[config.login_hint_param] = login_hint
        return f"{config.authorize_url}?{urllib.parse.urlencode(params)}"

    def _token(self, fields: dict[str, str]) -> dict[str, Any]:
        config = self.config
        body = urllib.parse.urlencode({config.client_id_param: config.client_id,
                                       "client_secret": config.client_secret, **fields}).encode("utf-8")
        response = self.client.send(HttpRequest("POST", config.token_url,
                                                {"Content-Type": "application/x-www-form-urlencoded"}, body))
        payload = response.json()
        if not isinstance(payload, dict):
            payload = {}
        if response.status >= 400 or payload.get("error"):
            code = payload.get("error")
            code = code.get("code") if isinstance(code, dict) else code
            raise _TokenError(str(code or response.status))
        return payload

    def _grant(self, payload: dict[str, Any], *, previous_refresh: str | None = None, identify: bool = True) -> Grant:
        now = self._clock()
        access = payload.get("access_token")
        if not access:
            raise ConnectorError(errors.PROVIDER_ERROR, "nhà cung cấp không trả access_token")
        refresh = payload.get("refresh_token") or previous_refresh
        if not refresh:
            raise OAuthFlowError("no_refresh_token")
        refresh_ttl = payload.get("refresh_expires_in") or payload.get("refresh_token_expires_in") \
            or self.config.default_refresh_ttl
        # Danh tính chỉ cần lúc kết nối (làm mới không đổi tài khoản): không gọi thêm API mỗi lần làm mới.
        user_id, label = self.identify(str(access), payload) if identify else ("", "")
        scope = payload.get("scope") or ""
        scopes = tuple(part for part in str(scope).replace(",", " ").split() if part)
        return Grant(provider_user_id=user_id, label=label, scopes=scopes,
                     credentials={"refresh_token": str(refresh)}, access_token=str(access),
                     access_expires_at=now + float(payload.get("expires_in") or 3600),
                     refresh_expires_at=now + float(refresh_ttl) if refresh_ttl else None)

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.config.redirect_uri}
        if self.config.use_pkce:
            fields["code_verifier"] = verifier
        try:
            payload = self._token(fields)
        except _TokenError:
            raise OAuthFlowError("token_exchange_failed") from None
        except ConnectorError:
            raise OAuthFlowError("provider_unreachable") from None
        grant = self._grant(payload)
        if not grant.scopes:
            # Nhà cung cấp không trả `scope` khi cấp đủ (RFC 6749 §5.1): coi như cấp đúng các scope đã xin.
            grant = Grant(**{**grant.__dict__, "scopes": scopes})
        return grant

    def refresh(self, credentials: dict[str, Any]) -> Grant:
        token = credentials.get("refresh_token")
        if not token:
            raise InvalidGrant()
        try:
            payload = self._token({"grant_type": "refresh_token", "refresh_token": str(token)})
        except _TokenError as error:
            if error.code in self.config.invalid_grant_codes:
                raise InvalidGrant() from None
            raise ConnectorError(errors.PROVIDER_ERROR, f"nhà cung cấp từ chối làm mới token ({error.code})") from None
        return self._grant(payload, previous_refresh=str(token), identify=False)

    def revoke(self, credentials: dict[str, Any]) -> bool:
        token = credentials.get("refresh_token")
        if not token or not self.config.revoke_url:
            return False
        body = urllib.parse.urlencode({self.config.client_id_param: self.config.client_id,
                                       "client_secret": self.config.client_secret, "token": str(token)})
        try:
            response = self.client.send(HttpRequest("POST", self.config.revoke_url,
                                                    {"Content-Type": "application/x-www-form-urlencoded"},
                                                    body.encode("utf-8"), write=True, retry_safe=True))
        except ConnectorError:
            return False
        return response.status < 400


class _TokenError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def json_or_empty(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}
