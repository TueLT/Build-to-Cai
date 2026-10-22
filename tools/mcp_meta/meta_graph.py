"""Meta Graph API cho connector Meta (Spec 132): product, đăng nhập Facebook Login for Business, gọi Graph có
`appsecret_proof`, đổi lỗi Graph sang mã chung Spec 130 §4, tín hiệu giới hạn tốc độ.

Đăng nhập (Spec 132 §2): hộp thoại `https://www.facebook.com/<phiên bản>/dialog/oauth` với `config_id` của cấu hình
Facebook Login for Business (`CAI_META_LOGIN_CONFIG_ID`, `CAI_META_ADS_LOGIN_CONFIG_ID`); không có config id (app dev,
chế độ fake) thì gửi `scope`. Đổi code ở `/oauth/access_token`, xem loại và hạn token ở `/debug_token` (app token
`<app id>|<app secret>`):

- token hệ thống của doanh nghiệp (BISU, `type: SYSTEM_USER`): không hết hạn, gắn đúng tài sản doanh nghiệp đã chọn;
- token người dùng: đổi sang token dài hạn (`fb_exchange_token`, khoảng 60 ngày), không có refresh token — hết hạn thì
  phải kết nối lại; kit báo `expiring` trước 7 ngày.

Credential trong kho: `{"token", "kind"}`. "Làm mới" là kiểm lại token bằng `/debug_token` (mỗi giờ một lần theo cache
của `AccountManager`): token bị thu hồi hoặc hết hạn → `InvalidGrant` → `reauth_required`. Không thu hồi phía Meta khi
ngắt (`revoke` trả False): quyền của app ở Meta gắn với cặp (người dùng, app), thu hồi sẽ cắt luôn kết nối của cùng
người dùng ở org khác; người dùng gỡ app ở Facebook › Cài đặt › Tích hợp doanh nghiệp.
"""

import hashlib
import hmac
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parents[1]
if str(TOOLS_DIR) not in sys.path:
    sys.path.append(str(TOOLS_DIR))

from connector_kit import errors  # noqa: E402
from connector_kit.accounts import Grant, ProductConfig  # noqa: E402
from connector_kit.errors import ConnectorError, InvalidGrant, OAuthFlowError  # noqa: E402
from connector_kit.http import HttpRequest, HttpResponse, ProviderClient, RateSignal, urllib_transport  # noqa: E402

GRAPH_VERSION = "v26.0"
GRAPH_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"
DIALOG_URL = f"https://www.facebook.com/{GRAPH_VERSION}/dialog/oauth"

PAGES = "meta-pages"
ADS = "meta-ads"

# Spec 132 §3: quyền hẹp nhất cho từng product (tên quyền theo tài liệu Meta Permissions Reference).
PAGES_READ = ("pages_show_list", "pages_read_engagement", "read_insights", "instagram_basic",
              "instagram_manage_insights")
PAGES_WRITE = ("pages_manage_posts", "pages_manage_engagement", "instagram_content_publish",
               "instagram_manage_comments")
ADS_READ = ("ads_read",)
ADS_WRITE = ("ads_management",)

PRODUCTS = {
    PAGES: ProductConfig(PAGES, "Facebook Page và Instagram", (PAGES,), required_scopes=PAGES_READ,
                         write_scopes=PAGES_WRITE, expiring_days=7),
    ADS: ProductConfig(ADS, "Quảng cáo Meta", (ADS,), required_scopes=ADS_READ, write_scopes=ADS_WRITE,
                       expiring_days=7),
}

# Giới hạn tốc độ của Graph/Marketing API (mã lỗi trong body, HTTP 400/403/200): ứng dụng (4), người dùng (17), Page
# (32), lời gọi API (613), Business Use Case (80000–80014).
RATE_LIMIT_CODES = frozenset({4, 17, 32, 613, *range(80000, 80015)})
TOKEN_CODES = frozenset({190, 102})
SCOPE_CODES = frozenset({*range(200, 300)})
PERMISSION_CODES = frozenset({10, 368})
DEFAULT_CHECK_SECONDS = 3600.0
LONG_LIVED_FALLBACK_SECONDS = 60 * 86400.0

# `account_status` của ad account (Marketing API).
AD_ACCOUNT_STATUS = {1: "active", 2: "disabled", 3: "unsettled", 7: "pending_risk_review", 8: "pending_settlement",
                     9: "in_grace_period", 100: "pending_closure", 101: "closed", 201: "any_active",
                     202: "any_closed"}
# Tiền tệ không có đơn vị lẻ trong Marketing API (offset 1); còn lại offset 100 (ngân sách gửi theo đơn vị nhỏ nhất).
ZERO_DECIMAL_CURRENCIES = frozenset({"CLP", "COP", "CRC", "HUF", "ISK", "IDR", "JPY", "KRW", "PYG", "TWD", "VND"})


def currency_offset(currency: str) -> int:
    return 1 if currency.upper() in ZERO_DECIMAL_CURRENCIES else 100


def appsecret_proof(token: str, app_secret: str) -> str:
    """HMAC-SHA256 của access token bằng app secret (Meta: "Require App Secret" bật thì mọi lời gọi phải có)."""
    return hmac.new(app_secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def graph_error(response: HttpResponse) -> dict[str, Any] | None:
    body = response.json()
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return body["error"]
    return None


def meta_rate_limited(response: HttpResponse) -> RateSignal | None:
    """Hook `rate_limited` của `ProviderClient`: mã giới hạn trong body; thời gian chờ từ `x-business-use-case-usage`
    (`estimated_time_to_regain_access`, phút) nếu có."""
    error = graph_error(response)
    if error is None or int(error.get("code") or 0) not in RATE_LIMIT_CODES:
        return None
    return RateSignal(True, _regain_seconds(response))


def _regain_seconds(response: HttpResponse) -> float | None:
    import json

    raw = response.header("x-business-use-case-usage")
    if not raw:
        return None
    try:
        usage = json.loads(raw)
    except ValueError:
        return None
    minutes = [entry.get("estimated_time_to_regain_access") for entries in usage.values() if isinstance(entries, list)
               for entry in entries if isinstance(entry, dict)]
    minutes = [float(value) for value in minutes if isinstance(value, (int, float)) and value > 0]
    return max(minutes) * 60 if minutes else None


def error_from(response: HttpResponse) -> ConnectorError:
    """Lỗi Graph → mã chung (Spec 130 §4). Message của Meta là dữ liệu không tin cậy: chỉ giữ phần đầu."""
    error = graph_error(response) or {}
    code = int(error.get("code") or 0)
    text = str(error.get("error_user_msg") or error.get("message") or f"HTTP {response.status}")[:300]
    if code in TOKEN_CODES or response.status == 401:
        return ConnectorError(errors.REAUTH_REQUIRED, "kết nối Meta đã hết hạn hoặc bị thu hồi; cần kết nối lại ở "
                                                      "trang Kết nối của cAI")
    if code in SCOPE_CODES:
        return ConnectorError(errors.INSUFFICIENT_SCOPE, f"tài khoản Meta chưa cấp quyền cần cho thao tác này ({text}); "
                                                         "kết nối lại và cho phép quyền được hỏi")
    if code in PERMISSION_CODES:
        return ConnectorError(errors.PERMISSION_DENIED, f"Meta từ chối: {text}")
    if code == 100 or response.status == 400:
        if "does not exist" in text or "Unsupported get request" in text:
            return ConnectorError(errors.NOT_FOUND, f"không tìm thấy đối tượng trên Meta: {text}")
        return ConnectorError(errors.INVALID_ARGUMENT, f"Meta từ chối đối số: {text}")
    if response.status == 404:
        return ConnectorError(errors.NOT_FOUND, "không tìm thấy đối tượng trên Meta")
    if response.status == 403:
        return ConnectorError(errors.PERMISSION_DENIED, f"Meta từ chối: {text}")
    return ConnectorError(errors.PROVIDER_ERROR, f"Meta trả lỗi: {text}")


def provider_client(transport: Any = None, **kwargs: Any) -> ProviderClient:
    return ProviderClient(transport or urllib_transport, rate_limited=meta_rate_limited, **kwargs)


@dataclass(frozen=True)
class MetaApp:
    app_id: str
    app_secret: str
    redirect_uri: str
    login_config_id: str | None = None
    dialog_url: str = DIALOG_URL
    graph_url: str = GRAPH_URL

    @property
    def app_token(self) -> str:
        return f"{self.app_id}|{self.app_secret}"


class Graph:
    """Gọi Graph API bằng một access token (+ `appsecret_proof`); lỗi → `ConnectorError` theo `error_from`.

    Token và proof đi trong query (Graph nhận ở mọi method); `ProviderClient` chỉ log URL không query, cassette lọc
    cả hai khóa."""

    def __init__(self, client: ProviderClient, app: MetaApp) -> None:
        self.client = client
        self.app = app

    def _url(self, path: str, token: str, params: dict[str, Any] | None = None) -> str:
        query = {key: str(value) for key, value in (params or {}).items() if value is not None}
        query |= {"access_token": token, "appsecret_proof": appsecret_proof(token, self.app.app_secret)}
        return f"{self.app.graph_url}/{path.lstrip('/')}?{urllib.parse.urlencode(query)}"

    def get(self, path: str, token: str, params: dict[str, Any] | None = None) -> Any:
        return self._checked(self.client.send(HttpRequest("GET", self._url(path, token, params))))

    def post(self, path: str, token: str, fields: dict[str, Any], *, retry_safe: bool = False) -> Any:
        body = urllib.parse.urlencode({key: str(value) for key, value in fields.items() if value is not None})
        request = HttpRequest("POST", self._url(path, token), {"Content-Type": "application/x-www-form-urlencoded"},
                              body.encode("utf-8"), write=True, retry_safe=retry_safe)
        return self._checked(self.client.send(request))

    def delete(self, path: str, token: str) -> Any:
        # Xóa là đặt trạng thái tuyệt đối: gửi lại cho cùng kết quả.
        return self._checked(self.client.send(HttpRequest("DELETE", self._url(path, token), write=True,
                                                          retry_safe=True)))

    @staticmethod
    def _checked(response: HttpResponse) -> Any:
        if response.status >= 400 or graph_error(response) is not None:
            raise error_from(response)
        return response.json()

    def pages(self, token: str) -> list[dict[str, Any]]:
        """Page mà token quản lý được, kèm Page token và tài khoản Instagram chuyên nghiệp liên kết."""
        found: list[dict[str, Any]] = []
        params: dict[str, Any] = {"fields": "id,name,category,access_token,tasks,instagram_business_account{id,username}",
                                  "limit": 100}
        payload = self.get("me/accounts", token, params)
        found += payload.get("data", []) if isinstance(payload, dict) else []
        return found

    def ad_accounts(self, token: str) -> list[dict[str, Any]]:
        payload = self.get("me/adaccounts", token, {"fields": "id,name,account_status,currency,timezone_name,"
                                                              "spend_cap,amount_spent", "limit": 100})
        return payload.get("data", []) if isinstance(payload, dict) else []


@dataclass(frozen=True)
class TokenInfo:
    valid: bool
    kind: str  # "system_user" | "user"
    user_id: str
    scopes: tuple[str, ...]
    expires_at: float | None


class MetaOAuthProvider:
    """Adapter `OAuthProvider` của kit cho Facebook Login for Business (một product = một cấu hình đăng nhập)."""

    revoke_on_replace = False

    def __init__(self, app: MetaApp, client: ProviderClient, product: ProductConfig, *,
                 clock: Callable[[], float] = time.time) -> None:
        self.app = app
        self.client = client
        self.product = product
        self.graph = Graph(client, app)
        self._clock = clock

    def authorization_url(self, *, state: str, challenge: str, scopes: tuple[str, ...],
                          login_hint: str | None) -> str:
        # Facebook không có login_hint; danh tính sai bị từ chối lúc callback (account_mismatch) như các connector khác.
        params = {"client_id": self.app.app_id, "redirect_uri": self.app.redirect_uri, "state": state,
                  "response_type": "code"}
        if self.app.login_config_id:
            params |= {"config_id": self.app.login_config_id, "override_default_response_type": "true"}
        else:
            params["scope"] = ",".join(scopes)
        return f"{self.app.dialog_url}?{urllib.parse.urlencode(params)}"

    def _token_call(self, params: dict[str, str]) -> dict[str, Any]:
        url = f"{self.app.graph_url}/oauth/access_token?{urllib.parse.urlencode(params)}"
        try:
            response = self.client.send(HttpRequest("GET", url))
        except ConnectorError:
            raise OAuthFlowError("provider_unreachable") from None
        payload = response.json()
        if response.status >= 400 or not isinstance(payload, dict) or not payload.get("access_token"):
            raise OAuthFlowError("token_exchange_failed")
        return payload

    def token_info(self, token: str) -> TokenInfo:
        url = (f"{self.app.graph_url}/debug_token?"
               f"{urllib.parse.urlencode({'input_token': token, 'access_token': self.app.app_token})}")
        response = self.client.send(HttpRequest("GET", url))
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if response.status >= 400 or not isinstance(data, dict):
            error = graph_error(response) or {}
            if int(error.get("code") or 0) in TOKEN_CODES:
                return TokenInfo(False, "user", "", (), None)
            raise ConnectorError(errors.PROVIDER_ERROR, f"Meta không trả thông tin token (HTTP {response.status})")
        expires = data.get("expires_at")
        kind = "system_user" if str(data.get("type", "")).upper() == "SYSTEM_USER" else "user"
        return TokenInfo(bool(data.get("is_valid")), kind, str(data.get("user_id") or ""),
                         tuple(str(scope) for scope in data.get("scopes") or ()),
                         float(expires) if isinstance(expires, (int, float)) and expires > 0 else None)

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        payload = self._token_call({"client_id": self.app.app_id, "client_secret": self.app.app_secret,
                                    "redirect_uri": self.app.redirect_uri, "code": code})
        token = str(payload["access_token"])
        info = self.token_info(token)
        if not info.valid:
            raise OAuthFlowError("token_exchange_failed")
        if info.kind == "user":
            # Token người dùng ngắn hạn → token dài hạn (khoảng 60 ngày); BISU không hết hạn nên giữ nguyên.
            long_lived = self._token_call({"grant_type": "fb_exchange_token", "client_id": self.app.app_id,
                                           "client_secret": self.app.app_secret, "fb_exchange_token": token})
            token = str(long_lived["access_token"])
            info = self.token_info(token)
            if info.expires_at is None and long_lived.get("expires_in"):
                info = TokenInfo(info.valid, info.kind, info.user_id, info.scopes,
                                 self._clock() + float(long_lived["expires_in"]))
        user_id, label = self._identity(token, info)
        assets = self.assets(token)
        now = self._clock()
        return Grant(provider_user_id=user_id, label=label, scopes=info.scopes,
                     credentials={"token": token, "kind": info.kind}, access_token=token,
                     access_expires_at=min(now + DEFAULT_CHECK_SECONDS, info.expires_at or float("inf")),
                     refresh_expires_at=info.expires_at, assets=assets)

    def _identity(self, token: str, info: TokenInfo) -> tuple[str, str]:
        me = self.graph.get("me", token, {"fields": "id,name"})
        user_id = str(me.get("id") or info.user_id)
        name = str(me.get("name") or "")
        if not user_id:
            raise OAuthFlowError("no_identity")
        if info.kind == "system_user":
            # BISU: nhãn là tên doanh nghiệp đã cài app (người dùng nhận ra doanh nghiệp, không phải system user).
            try:
                business = self.graph.get("me", token, {"fields": "client_business_id"}).get("client_business_id")
                if business:
                    name = str(self.graph.get(str(business), token, {"fields": "name"}).get("name") or name)
            except ConnectorError:
                pass
        return user_id, name or f"Meta {user_id}"

    def assets(self, token: str) -> list[dict[str, Any]]:
        """Tài sản của tài khoản (Spec 130 §1): Page + Instagram (product Page) hoặc tài khoản quảng cáo (product Ads)."""
        found: list[dict[str, Any]] = []
        if self.product.product_id == PAGES:
            for page in self.graph.pages(token):
                found.append({"id": str(page.get("id")), "kind": "facebook_page", "name": str(page.get("name", ""))})
                ig = page.get("instagram_business_account")
                if isinstance(ig, dict) and ig.get("id"):
                    found.append({"id": str(ig["id"]), "kind": "instagram_account",
                                  "name": str(ig.get("username") or ""), "page_id": str(page.get("id"))})
        else:
            for account in self.graph.ad_accounts(token):
                found.append({"id": str(account.get("id")), "kind": "ad_account", "name": str(account.get("name", "")),
                              "currency": str(account.get("currency", "")),
                              "timezone": str(account.get("timezone_name", "")),
                              "status": AD_ACCOUNT_STATUS.get(int(account.get("account_status") or 0), "unknown")})
        return found

    def refresh(self, credentials: dict[str, Any]) -> Grant:
        token = str(credentials.get("token") or "")
        if not token:
            raise InvalidGrant()
        info = self.token_info(token)
        now = self._clock()
        if not info.valid or (info.expires_at is not None and info.expires_at <= now):
            raise InvalidGrant()
        return Grant(provider_user_id="", label="", scopes=info.scopes, credentials=credentials, access_token=token,
                     access_expires_at=min(now + DEFAULT_CHECK_SECONDS, info.expires_at or float("inf")),
                     refresh_expires_at=info.expires_at)

    def revoke(self, credentials: dict[str, Any]) -> bool:
        return False
