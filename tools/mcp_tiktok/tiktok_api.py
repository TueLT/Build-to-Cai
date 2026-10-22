"""TikTok API cho connector TikTok (Spec 133): product, hai luồng đăng nhập, client của hai API, đổi lỗi sang mã chung
Spec 130 §4, tín hiệu giới hạn tốc độ.

Hai API riêng của TikTok, hai app riêng phía TikTok, hai product của server:

- `tiktok-content` — TikTok for Developers (Login Kit web + Display API + Content Posting API) ở
  `https://open.tiktokapis.com/v2`. Đăng nhập `https://www.tiktok.com/v2/auth/authorize/` (`client_key`, scope nối dấu
  phẩy, không PKCE với web); đổi code / làm mới ở `/v2/oauth/token/` (access token 24 giờ, refresh token 365 ngày, có
  thể xoay vòng: kit lưu refresh token mới ở mỗi lần làm mới); thu hồi `/v2/oauth/revoke/` bằng access token. Lỗi dạng
  `{"data": …, "error": {"code": "ok" | <mã chữ>, "message", "log_id"}}`.
- `tiktok-ads` — TikTok API for Business (Marketing API v1.3) ở `https://business-api.tiktok.com/open_api/v1.3`. Nhà
  quảng cáo cấp quyền ở `https://business-api.tiktok.com/portal/auth` (`app_id`, `state`, `redirect_uri`), trình duyệt về
  callback với `auth_code`; đổi ở `/oauth2/access_token/` (JSON `{app_id, secret, auth_code}`) lấy token dài hạn và danh
  sách `advertiser_ids`. Header `Access-Token`; body `{"code": 0 | <mã số>, "message", "request_id", "data"}`.

Credential trong kho: `{"refresh_token"}` (content) hoặc `{"token"[, "refresh_token", "expires_at"]}` (ads; tài liệu
nói token dài hạn không hết hạn, SDK chính thức có cả dạng access 24 giờ + refresh token — hỗ trợ cả hai, xác nhận ở
round 2 bằng cassette thật). Không token hay secret nào vào log hay message lỗi.
"""

import json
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
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider  # noqa: E402

OPEN_API = "https://open.tiktokapis.com"
AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
BUSINESS_API = "https://business-api.tiktok.com/open_api/v1.3"
BUSINESS_AUTH_URL = "https://business-api.tiktok.com/portal/auth"
# URL tải lên do TikTok trả (`upload_url`) phải nằm dưới tên miền này (không PUT file tới chỗ khác).
UPLOAD_HOST_SUFFIX = ".tiktokapis.com"

CONTENT = "tiktok-content"
ADS = "tiktok-ads"

# Spec 133 §3: scope hẹp nhất (tên theo TikTok for Developers › Scopes). Đọc: hồ sơ, số liệu, danh sách video. Ghi:
# đăng thẳng (`video.publish`, cũng cần cho creator_info) và gửi bản nháp vào hộp thư (`video.upload`).
CONTENT_READ = ("user.info.basic", "user.info.profile", "user.info.stats", "video.list")
CONTENT_WRITE = ("video.publish", "video.upload")

PRODUCTS = {
    CONTENT: ProductConfig(CONTENT, "TikTok", (CONTENT,), required_scopes=CONTENT_READ, write_scopes=CONTENT_WRITE,
                           expiring_days=14),
    # Quyền của Marketing API khai ở app (Ad Account Management, Ads Management, Reporting), không theo từng lần đồng ý:
    # thiếu quyền thì lời gọi trả 40001 → `permission_denied`.
    ADS: ProductConfig(ADS, "Quảng cáo TikTok", (ADS,), expiring_days=14),
}

CONTENT_TOKEN_SECONDS = 86400.0
CONTENT_REFRESH_SECONDS = 365 * 86400.0
ADS_CHECK_SECONDS = 3600.0
USER_FIELDS = "open_id,union_id,avatar_url,display_name,username"

# Marketing API: mã trong body (HTTP 200). Theo bảng mã lỗi v1.3 của TikTok API for Business; xác nhận ở round 2.
ADS_RATE_CODES = frozenset({40100, 40133})
ADS_TOKEN_CODES = frozenset({40102, 40104, 40105})
ADS_PERMISSION_CODES = frozenset({40001})
ADS_ARGUMENT_CODES = frozenset({40002})

# Content Posting / Display API: mã chữ trong `error.code`.
CONTENT_ERRORS: dict[str, tuple[str, str]] = {
    "scope_not_authorized": (errors.INSUFFICIENT_SCOPE, "tài khoản TikTok chưa cấp quyền cần cho thao tác này; kết nối "
                                                        "lại và cho phép các quyền được hỏi"),
    "scope_permission_missed": (errors.INSUFFICIENT_SCOPE, "tài khoản TikTok chưa cấp quyền cần cho thao tác này"),
    "rate_limit_exceeded": (errors.RATE_LIMITED, "TikTok đang giới hạn tốc độ; thử lại sau"),
    "spam_risk_too_many_posts": (errors.RATE_LIMITED, "tài khoản đã đăng tối đa số bài TikTok cho phép trong ngày"),
    "spam_risk_too_many_pending_share": (errors.RATE_LIMITED, "đã có 5 bản nháp chờ trong 24 giờ; người tạo cần xử lý "
                                                              "bản nháp trong ứng dụng TikTok trước"),
    "spam_risk_user_banned_from_posting": (errors.PERMISSION_DENIED, "TikTok đang chặn tài khoản này đăng bài"),
    "spam_risk": (errors.PERMISSION_DENIED, "TikTok tạm chặn đăng bài vì nghi spam"),
    "reached_active_user_cap": (errors.PERMISSION_DENIED, "app TikTok của cAI đã chạm trần người dùng đăng bài mỗi ngày "
                                                          "(app chưa qua kiểm duyệt có trần thấp)"),
    "unaudited_client_can_only_post_to_private_accounts": (
        errors.INVALID_ARGUMENT, "app TikTok của cAI chưa qua kiểm duyệt: chỉ đăng được bài riêng tư (SELF_ONLY) lên "
                                 "tài khoản riêng tư"),
    "url_ownership_unverified": (errors.INVALID_ARGUMENT, "TikTok chỉ tải file từ domain/tiền tố URL đã xác minh trong "
                                                          "app TikTok"),
    "privacy_level_option_mismatch": (errors.INVALID_ARGUMENT, "chế độ riêng tư không có trong lựa chọn của tài khoản "
                                                               "(xem tiktok_creator_info)"),
    "invalid_params": (errors.INVALID_ARGUMENT, "TikTok từ chối đối số"),
    "invalid_file_upload": (errors.INVALID_ARGUMENT, "TikTok từ chối file (định dạng, độ dài hoặc kích thước)"),
    "invalid_publish_id": (errors.NOT_FOUND, "không có lượt đăng này"),
    "token_not_authorized_for_specified_publish_id": (errors.NOT_FOUND, "lượt đăng không thuộc tài khoản này"),
    "video_pull_failed": (errors.INVALID_ARGUMENT, "TikTok không tải được video từ URL"),
    "photo_pull_failed": (errors.INVALID_ARGUMENT, "TikTok không tải được ảnh từ URL"),
}
# Đăng quá nhiều: chờ một giờ trước khi thử lại (TikTok không trả thời gian chờ).
CONTENT_RETRY_AFTER = {"spam_risk_too_many_posts": 3600.0, "spam_risk_too_many_pending_share": 3600.0}


def _json(response: HttpResponse) -> dict[str, Any]:
    body = response.json()
    return body if isinstance(body, dict) else {}


def content_error_code(response: HttpResponse) -> str:
    error = _json(response).get("error")
    if isinstance(error, dict):
        return str(error.get("code") or "")
    return str(error or "")


def ads_code(response: HttpResponse) -> int | None:
    code = _json(response).get("code")
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def tiktok_rate_limited(response: HttpResponse) -> RateSignal | None:
    """Hook `rate_limited` của `ProviderClient`: Marketing API trả giới hạn tốc độ bằng mã trong body HTTP 200 (40100,
    40133); Content API dùng HTTP 429 `rate_limit_exceeded` (kit tự xử lý 429)."""
    if ads_code(response) in ADS_RATE_CODES:
        return RateSignal(True, None)
    if content_error_code(response) == "rate_limit_exceeded":
        return RateSignal(True, None)
    return None


def provider_client(transport: Any = None, **kwargs: Any) -> ProviderClient:
    return ProviderClient(transport or urllib_transport, rate_limited=tiktok_rate_limited, **kwargs)


def content_error(response: HttpResponse) -> ConnectorError:
    """Lỗi Content/Display API → mã chung. Message của TikTok là dữ liệu không tin cậy: chỉ giữ phần đầu."""
    code = content_error_code(response)
    error = _json(response).get("error")
    detail = str(error.get("message") or "")[:200] if isinstance(error, dict) else ""
    # Mã cụ thể trước mã HTTP: TikTok trả `scope_not_authorized` kèm HTTP 401 (không phải token hỏng).
    if code in CONTENT_ERRORS:
        kind, message = CONTENT_ERRORS[code]
        return ConnectorError(kind, message + (f" ({detail})" if detail and kind == errors.INVALID_ARGUMENT else ""),
                              retry_after=CONTENT_RETRY_AFTER.get(code), details={"tiktok_code": code})
    if code == "access_token_invalid" or response.status == 401:
        return ConnectorError(errors.REAUTH_REQUIRED, "kết nối TikTok đã hết hạn hoặc bị thu hồi; cần kết nối lại ở "
                                                      "trang Kết nối của cAI")
    if response.status == 403:
        return ConnectorError(errors.PERMISSION_DENIED, f"TikTok từ chối: {detail or code}")
    if response.status == 404:
        return ConnectorError(errors.NOT_FOUND, "không tìm thấy đối tượng trên TikTok")
    if response.status == 400:
        return ConnectorError(errors.INVALID_ARGUMENT, f"TikTok từ chối đối số: {detail or code}")
    return ConnectorError(errors.PROVIDER_ERROR, f"TikTok trả lỗi: {code or response.status} {detail}".strip())


def ads_error(response: HttpResponse, *, write: bool) -> ConnectorError:
    code = ads_code(response)
    text = str(_json(response).get("message") or f"HTTP {response.status}")[:300]
    if code in ADS_TOKEN_CODES or response.status == 401:
        return ConnectorError(errors.REAUTH_REQUIRED, "kết nối quảng cáo TikTok đã hết hạn hoặc bị thu hồi; cần kết nối "
                                                      "lại ở trang Kết nối của cAI")
    if code in ADS_RATE_CODES:
        return ConnectorError(errors.RATE_LIMITED, "TikTok đang giới hạn tốc độ; thử lại sau", retry_after=60.0)
    if code in ADS_PERMISSION_CODES or response.status == 403:
        return ConnectorError(errors.PERMISSION_DENIED, f"TikTok từ chối: {text} (app cần quyền Marketing API tương "
                                                        "ứng, hoặc tài khoản không quản lý nhà quảng cáo này)")
    if code in ADS_ARGUMENT_CODES or response.status == 400:
        return ConnectorError(errors.INVALID_ARGUMENT, f"TikTok từ chối đối số: {text}")
    if code is not None and code >= 50000:
        if write:
            return ConnectorError(errors.OUTCOME_UNKNOWN, "TikTok lỗi hệ thống khi ghi; không rõ đã áp dụng chưa, cần "
                                                          "kiểm tra trong TikTok Ads Manager trước khi làm lại")
        return ConnectorError(errors.PROVIDER_UNAVAILABLE, "TikTok đang lỗi tạm thời; thử lại sau")
    return ConnectorError(errors.PROVIDER_ERROR, f"TikTok trả lỗi {code}: {text}")


@dataclass(frozen=True)
class TikTokApps:
    """Hai app phía TikTok (Spec 133 §2). `client_key` rỗng = chưa cấu hình product content (tương tự `app_id`)."""

    client_key: str
    client_secret: str
    ads_app_id: str
    ads_secret: str
    redirect_uri: str
    authorize_url: str = AUTHORIZE_URL
    business_auth_url: str = BUSINESS_AUTH_URL
    open_api: str = OPEN_API
    business_api: str = BUSINESS_API


class ContentApi:
    """Gọi Content Posting / Display API bằng access token người dùng (header `Authorization: Bearer`)."""

    def __init__(self, client: ProviderClient, base: str = OPEN_API) -> None:
        self.client = client
        self.base = base

    def call(self, method: str, path: str, token: str, *, query: dict[str, Any] | None = None,
             body: dict[str, Any] | None = None, write: bool = False, retry_safe: bool = False) -> dict[str, Any]:
        url = f"{self.base}{path}"
        if query:
            url += "?" + urllib.parse.urlencode({key: str(value) for key, value in query.items()})
        headers = {"Authorization": f"Bearer {token}"}
        if body is None and method == "GET":
            request = HttpRequest(method, url, headers, write=write, retry_safe=retry_safe)
        else:
            request = HttpRequest.json_body(method, url, body or {}, headers=headers, write=write,
                                            retry_safe=retry_safe)
        response = self.client.send(request)
        if response.status >= 400 or content_error_code(response) not in ("", "ok"):
            raise content_error(response)
        data = _json(response).get("data")
        return data if isinstance(data, dict) else {}

    def user_info(self, token: str, fields: str = USER_FIELDS) -> dict[str, Any]:
        user = self.call("GET", "/v2/user/info/", token, query={"fields": fields}).get("user")
        return user if isinstance(user, dict) else {}

    def creator_info(self, token: str) -> dict[str, Any]:
        return self.call("POST", "/v2/post/publish/creator_info/query/", token, body={})

    def upload(self, upload_url: str, chunk: bytes, *, start: int, total: int, content_type: str) -> None:
        """PUT một đoạn file lên `upload_url` (TikTok trả 206 khi còn đoạn, 201 khi đủ). Gửi lại cùng đoạn là an toàn."""
        parts = urllib.parse.urlsplit(upload_url)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(UPLOAD_HOST_SUFFIX):
            raise ConnectorError(errors.PROVIDER_ERROR, "TikTok trả upload_url không thuộc tiktokapis.com")
        end = start + len(chunk) - 1
        request = HttpRequest("PUT", upload_url, {"Content-Type": content_type, "Content-Length": str(len(chunk)),
                                                  "Content-Range": f"bytes {start}-{end}/{total}"}, chunk,
                              write=True, retry_safe=True)
        response = self.client.send(request)
        if response.status not in (200, 201, 206):
            raise content_error(response)


class BusinessApi:
    """Gọi Marketing API v1.3 (header `Access-Token`); tham số list/dict của GET mã hóa JSON như tài liệu TikTok."""

    def __init__(self, client: ProviderClient, base: str = BUSINESS_API) -> None:
        self.client = client
        self.base = base

    @staticmethod
    def _query(params: dict[str, Any]) -> str:
        encoded = {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)
                   for key, value in params.items() if value is not None}
        return urllib.parse.urlencode(encoded)

    def get(self, path: str, token: str | None, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base}{path}" + (f"?{self._query(params)}" if params else "")
        headers = {"Access-Token": token} if token else {}
        return self._checked(self.client.send(HttpRequest("GET", url, headers)), write=False)

    def post(self, path: str, token: str | None, body: dict[str, Any], *, retry_safe: bool = False,
             write: bool = True) -> dict[str, Any]:
        headers = {"Access-Token": token} if token else {}
        request = HttpRequest.json_body("POST", f"{self.base}{path}", body, headers=headers, write=write,
                                        retry_safe=retry_safe)
        return self._checked(self.client.send(request), write=write and not retry_safe)

    @staticmethod
    def _checked(response: HttpResponse, *, write: bool) -> dict[str, Any]:
        code = ads_code(response)
        if response.status >= 400 or code != 0:
            raise ads_error(response, write=write)
        data = _json(response).get("data")
        return data if isinstance(data, dict) else {}


# --- Đăng nhập content: Login Kit ---


class TikTokLoginProvider(StandardOAuth2Provider):
    """Login Kit web trên adapter OAuth 2.0 chung của kit (`client_key`, scope nối dấu phẩy, không PKCE).

    Kết nối lại không thu hồi credential cũ (`revoke_on_replace = False`): thu hồi của TikTok gỡ quyền của app với người
    dùng, sẽ làm hỏng luôn token vừa cấp. Ngắt kết nối thì thu hồi (người dùng thấy app biến mất ở TikTok › Cài đặt ›
    Quyền ứng dụng)."""

    revoke_on_replace = False

    def __init__(self, apps: TikTokApps, client: ProviderClient, *, clock: Callable[[], float] = time.time) -> None:
        self.api = ContentApi(client, apps.open_api)
        config = OAuth2Config(authorize_url=apps.authorize_url, token_url=f"{apps.open_api}/v2/oauth/token/",
                              client_id=apps.client_key, client_secret=apps.client_secret,
                              redirect_uri=apps.redirect_uri, revoke_url=f"{apps.open_api}/v2/oauth/revoke/",
                              client_id_param="client_key", scope_separator=",", login_hint_param=None,
                              use_pkce=False, default_refresh_ttl=CONTENT_REFRESH_SECONDS)
        super().__init__(config, client, self._identify, clock=clock)

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        # Tài sản của tài khoản là chính tài khoản TikTok: ghi ngay lúc kết nối để trang Kết nối có "Xem tài sản".
        grant = super().exchange(code=code, verifier=verifier, scopes=scopes)
        return Grant(**{**grant.__dict__, "assets": [{"id": grant.provider_user_id, "kind": "tiktok_account",
                                                       "name": grant.label}]})

    def _identify(self, access_token: str, payload: dict[str, Any]) -> tuple[str, str]:
        try:
            user = self.api.user_info(access_token)
        except ConnectorError:
            raise OAuthFlowError("no_identity") from None
        open_id = str(user.get("open_id") or payload.get("open_id") or "")
        if not open_id:
            raise OAuthFlowError("no_identity")
        username = str(user.get("username") or "").strip()
        return open_id, f"@{username}" if username else str(user.get("display_name") or f"TikTok {open_id[:8]}")

    def revoke(self, credentials: dict[str, Any]) -> bool:
        # `/v2/oauth/revoke/` nhận access token, không nhận refresh token: làm mới để lấy access token rồi thu hồi.
        try:
            grant = self.refresh(credentials)
        except (InvalidGrant, ConnectorError):
            return False
        body = urllib.parse.urlencode({"client_key": self.config.client_id, "client_secret": self.config.client_secret,
                                       "token": grant.access_token or ""})
        try:
            response = self.client.send(HttpRequest("POST", str(self.config.revoke_url),
                                                    {"Content-Type": "application/x-www-form-urlencoded"},
                                                    body.encode("utf-8"), write=True, retry_safe=True))
        except ConnectorError:
            return False
        return response.status < 400 and content_error_code(response) in ("", "ok")


# --- Đăng nhập ads: TikTok API for Business ---


ADVERTISER_FIELDS = ["advertiser_id", "name", "currency", "timezone", "display_timezone", "status", "company",
                     "balance"]
ADVERTISER_STATUS = {"STATUS_ENABLE": "active", "STATUS_DISABLE": "disabled", "STATUS_LIMIT": "limited",
                     "STATUS_PENDING_CONFIRM": "pending_review", "STATUS_PENDING_VERIFIED": "pending_verification",
                     "STATUS_CONFIRM_FAIL": "rejected", "STATUS_CONFIRM_FAIL_END": "rejected",
                     "STATUS_WAIT_FOR_BPM_AUDIT": "pending_review", "STATUS_WAIT_FOR_PUBLIC_AUTH": "pending_review",
                     "STATUS_SELF_SERVICE_UNAUDITED": "pending_review", "STATUS_CONTRACT_PENDING": "pending_review"}


def advertiser_status(value: Any) -> str:
    return ADVERTISER_STATUS.get(str(value or ""), str(value or "unknown").lower().removeprefix("status_"))


class TikTokBusinessProvider:
    """Adapter `OAuthProvider` của kit cho nhà quảng cáo cấp quyền app Marketing API.

    "Làm mới" token dài hạn là kiểm lại token mỗi giờ bằng `/oauth2/advertiser/get/`: bị thu hồi → `InvalidGrant` →
    `reauth_required`. Token dạng có refresh token (SDK chính thức) thì làm mới ở `/oauth2/refresh_token/` khi access
    token sắp hết hạn."""

    revoke_on_replace = False

    def __init__(self, apps: TikTokApps, client: ProviderClient, *, clock: Callable[[], float] = time.time) -> None:
        self.apps = apps
        self.api = BusinessApi(client, apps.business_api)
        self._clock = clock

    def authorization_url(self, *, state: str, challenge: str, scopes: tuple[str, ...],
                          login_hint: str | None) -> str:
        params = {"app_id": self.apps.ads_app_id, "state": state, "redirect_uri": self.apps.redirect_uri}
        return f"{self.apps.business_auth_url}?{urllib.parse.urlencode(params)}"

    def _secret_body(self) -> dict[str, str]:
        return {"app_id": self.apps.ads_app_id, "secret": self.apps.ads_secret}

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        try:
            data = self.api.post("/oauth2/access_token/", None, self._secret_body() | {"auth_code": code},
                                 write=False)
        except ConnectorError as error:
            raise OAuthFlowError("provider_unreachable" if error.code in (
                errors.PROVIDER_UNAVAILABLE, errors.RATE_LIMITED) else "token_exchange_failed") from None
        token = str(data.get("access_token") or "")
        if not token:
            raise OAuthFlowError("token_exchange_failed")
        now = self._clock()
        credentials, access_expires, refresh_expires = self._credentials(data, now)
        try:
            user = self.api.get("/user/info/", token)
            assets = self.assets(token)
        except ConnectorError:
            raise OAuthFlowError("no_identity") from None
        user_id = str(user.get("core_user_id") or user.get("id") or "")
        if not user_id:
            raise OAuthFlowError("no_identity")
        label = str(user.get("display_name") or user.get("email") or f"TikTok Ads {user_id[-6:]}")
        return Grant(provider_user_id=user_id, label=label, scopes=tuple(str(item) for item in data.get("scope") or ()),
                     credentials=credentials, access_token=token, access_expires_at=access_expires,
                     refresh_expires_at=refresh_expires, assets=assets)

    def _credentials(self, data: dict[str, Any], now: float) -> tuple[dict[str, Any], float, float | None]:
        token = str(data["access_token"])
        refresh = data.get("refresh_token")
        if not refresh:
            return {"token": token}, now + ADS_CHECK_SECONDS, None
        expires = now + float(data.get("access_token_expire_in") or data.get("expires_in") or 86400)
        refresh_ttl = data.get("refresh_token_expire_in") or data.get("refresh_expires_in")
        refresh_expires = now + float(refresh_ttl) if refresh_ttl else data.get("refresh_expires_at")
        credentials: dict[str, Any] = {"token": token, "refresh_token": str(refresh), "expires_at": expires}
        if isinstance(refresh_expires, (int, float)):
            # Giữ trong credential để lần kiểm token (không làm mới) trả lại đúng hạn, không xóa hạn đã lưu.
            credentials["refresh_expires_at"] = float(refresh_expires)
        return credentials, min(expires, now + ADS_CHECK_SECONDS), credentials.get("refresh_expires_at")

    def advertisers(self, token: str) -> list[dict[str, Any]]:
        """Nhà quảng cáo token này được cấp quyền (id, tên), kèm tiền tệ, múi giờ và trạng thái từ `/advertiser/info/`."""
        authorized = self.api.get("/oauth2/advertiser/get/", token, self._secret_body()).get("list") or []
        ids = [str(item.get("advertiser_id")) for item in authorized if isinstance(item, dict) and item.get(
            "advertiser_id")]
        info: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 100):
            batch = self.api.get("/advertiser/info/", token, {"advertiser_ids": ids[start:start + 100],
                                                              "fields": ADVERTISER_FIELDS}).get("list") or []
            info |= {str(item.get("advertiser_id")): item for item in batch if isinstance(item, dict)}
        names = {str(item.get("advertiser_id")): item.get("advertiser_name") for item in authorized
                 if isinstance(item, dict)}
        return [info.get(advertiser) or {"advertiser_id": advertiser, "name": names.get(advertiser)}
                for advertiser in ids]

    def assets(self, token: str) -> list[dict[str, Any]]:
        return [{"id": str(item.get("advertiser_id")), "kind": "tiktok_advertiser", "name": str(item.get("name") or ""),
                 "currency": str(item.get("currency") or ""), "timezone": str(item.get("timezone") or ""),
                 "status": advertiser_status(item.get("status"))} for item in self.advertisers(token)]

    def refresh(self, credentials: dict[str, Any]) -> Grant:
        token = str(credentials.get("token") or "")
        if not token:
            raise InvalidGrant()
        now = self._clock()
        refresh = credentials.get("refresh_token")
        expires = credentials.get("expires_at")
        if refresh and isinstance(expires, (int, float)) and expires - now < 600:
            try:
                data = self.api.post("/oauth2/refresh_token/", None, self._secret_body() | {
                    "refresh_token": str(refresh), "grant_type": "refresh_token"}, write=False)
            except ConnectorError as error:
                if error.code == errors.REAUTH_REQUIRED or error.code == errors.INVALID_ARGUMENT:
                    raise InvalidGrant() from None
                raise
            if not data.get("access_token"):
                raise InvalidGrant()
            data = {"refresh_token": refresh, "refresh_expires_at": credentials.get("refresh_expires_at")} | data
            fresh, access_expires, refresh_expires = self._credentials(data, now)
            return Grant(provider_user_id="", label="", scopes=(), credentials=fresh,
                         access_token=str(data["access_token"]), access_expires_at=access_expires,
                         refresh_expires_at=refresh_expires)
        try:
            self.api.get("/oauth2/advertiser/get/", token, self._secret_body())
        except ConnectorError as error:
            if error.code == errors.REAUTH_REQUIRED:
                raise InvalidGrant() from None
            raise
        access_expires = min(float(expires), now + ADS_CHECK_SECONDS) if isinstance(expires, (int, float)) \
            else now + ADS_CHECK_SECONDS
        stored = credentials.get("refresh_expires_at")
        return Grant(provider_user_id="", label="", scopes=(), credentials=credentials, access_token=token,
                     access_expires_at=access_expires,
                     refresh_expires_at=float(stored) if isinstance(stored, (int, float)) else None)

    def revoke(self, credentials: dict[str, Any]) -> bool:
        token = str(credentials.get("token") or "")
        if not token:
            return False
        try:
            self.api.post("/oauth2/revoke_token/", None, self._secret_body() | {"access_token": token},
                          retry_safe=True)
        except ConnectorError:
            return False
        return True
