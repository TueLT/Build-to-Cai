"""Google API cho connector Google marketing (Spec 134): product, đăng nhập Google, client của bốn API, đổi lỗi sang mã
chung Spec 130 §4, tín hiệu giới hạn tốc độ.

Bốn product, bốn mục danh mục, một OAuth client (cùng Google Cloud project với Workspace, khác client):

- `google-ads` — Google Ads API v26 REST (`https://googleads.googleapis.com/v26`): GAQL qua `googleAds:search`, ghi qua
  `googleAds:mutate` / `campaigns:mutate` / `campaignBudgets:mutate`. Header `login-customer-id` khi đi qua tài khoản
  người quản lý. Developer token đã bị bỏ (9/9/2026): cấp truy cập gắn với Cloud project, không gửi header
  `developer-token`.
- `google-analytics` — GA4 Admin API (`accountSummaries`) và Data API (`runReport`, `runRealtimeReport`, `metadata`).
- `youtube` — YouTube Data API v3 (kênh, video, upload resumable).
- `search-console` — Search Console API (site, hiệu quả tìm kiếm, sitemap, kiểm tra URL).

Danh tính tài khoản = email trong id_token (như Spec 131). Credential trong kho: `{"refresh_token", "subject"}` (subject
= email, để biết hai product có chung một người dùng Google; xem `MarketingOAuthProvider.revoke`).
"""

import base64
import dataclasses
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
from connector_kit.errors import ConnectorError, OAuthFlowError  # noqa: E402
from connector_kit.http import HttpRequest, HttpResponse, ProviderClient, RateSignal, urllib_transport  # noqa: E402
from connector_kit.oauth2 import OAuth2Config, StandardOAuth2Provider  # noqa: E402

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ADS_VERSION = "v26"
ADS_API = f"https://googleads.googleapis.com/{ADS_VERSION}"
ANALYTICS_ADMIN_API = "https://analyticsadmin.googleapis.com/v1beta"
ANALYTICS_DATA_API = "https://analyticsdata.googleapis.com/v1beta"
YOUTUBE_API = "https://www.googleapis.com/youtube/v3"
YOUTUBE_UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"
SEARCH_CONSOLE_API = "https://www.googleapis.com/webmasters/v3"
URL_INSPECTION_API = "https://searchconsole.googleapis.com/v1"
# URL upload resumable do YouTube trả (`Location`) phải nằm dưới tên miền này.
UPLOAD_HOST_SUFFIX = ".googleapis.com"

ADS = "google-ads"
ANALYTICS = "google-analytics"
YOUTUBE = "youtube"
SEARCH_CONSOLE = "search-console"

_AUTH = "https://www.googleapis.com/auth/"
ADWORDS = _AUTH + "adwords"
ANALYTICS_READONLY = _AUTH + "analytics.readonly"
YOUTUBE_READONLY = _AUTH + "youtube.readonly"
YOUTUBE_UPLOAD = _AUTH + "youtube.upload"
WEBMASTERS_READONLY = _AUTH + "webmasters.readonly"
IDENTITY_SCOPES = ("openid", "email")

# Spec 134 §1: scope hẹp nhất cho từng product. `adwords` vừa đọc vừa ghi (Google Ads chỉ có một scope).
PRODUCTS = {
    ADS: ProductConfig(ADS, "Google Ads", (ADS,), required_scopes=(ADWORDS,), write_scopes=(ADWORDS,),
                       optional_scopes=IDENTITY_SCOPES, expiring_days=14),
    ANALYTICS: ProductConfig(ANALYTICS, "Google Analytics", (ANALYTICS,), required_scopes=(ANALYTICS_READONLY,),
                             optional_scopes=IDENTITY_SCOPES, expiring_days=14),
    YOUTUBE: ProductConfig(YOUTUBE, "YouTube", (YOUTUBE,), required_scopes=(YOUTUBE_READONLY,),
                           write_scopes=(YOUTUBE_UPLOAD,), optional_scopes=IDENTITY_SCOPES, expiring_days=14),
    SEARCH_CONSOLE: ProductConfig(SEARCH_CONSOLE, "Search Console", (SEARCH_CONSOLE,),
                                  required_scopes=(WEBMASTERS_READONLY,), optional_scopes=IDENTITY_SCOPES,
                                  expiring_days=14),
}

# Lý do lỗi của Google API (trong `error.errors[].reason`, kèm 403 hoặc 429).
RATE_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})
QUOTA_REASONS = frozenset({"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"})
SCOPE_REASONS = frozenset({"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"})
# Mã `authorizationError` của Google Ads: project mới có cấp Test gọi tài khoản thật (v25+, bản cũ ACTION_NOT_PERMITTED).
ADS_PROJECT_CODES = frozenset({"CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION", "ACTION_NOT_PERMITTED"})
QUOTA_RETRY_SECONDS = 3600.0
MAX_MESSAGE_CHARS = 300


def _json(response: HttpResponse) -> dict[str, Any]:
    body = response.json()
    return body if isinstance(body, dict) else {}


def _error(response: HttpResponse) -> dict[str, Any]:
    error = _json(response).get("error")
    return error if isinstance(error, dict) else {}


def error_reasons(response: HttpResponse) -> set[str]:
    """`reason` của Google API (YouTube, GA4, Search Console) và `status` dạng google.rpc (`RESOURCE_EXHAUSTED`…)."""
    error = _error(response)
    found = {str(item.get("reason")) for item in error.get("errors") or [] if isinstance(item, dict)}
    for detail in error.get("details") or []:
        if isinstance(detail, dict) and detail.get("reason"):
            found.add(str(detail["reason"]))
    if error.get("status"):
        found.add(str(error["status"]))
    return found - {"None", ""}


def ads_failures(response: HttpResponse) -> tuple[list[dict[str, Any]], str]:
    """(lỗi của `GoogleAdsFailure`, request id): mỗi lỗi có `errorCode` dạng `{"<loại>Error": "<MÃ>"}` và `message`."""
    found: list[dict[str, Any]] = []
    request_id = ""
    for detail in _error(response).get("details") or []:
        if isinstance(detail, dict) and "GoogleAdsFailure" in str(detail.get("@type") or ""):
            found += [item for item in detail.get("errors") or [] if isinstance(item, dict)]
            request_id = str(detail.get("requestId") or request_id)
    return found, request_id or str(response.headers.get("request-id") or "")


def ads_codes(failures: list[dict[str, Any]]) -> set[str]:
    return {str(value) for item in failures for value in (item.get("errorCode") or {}).values()}


def google_rate_limited(response: HttpResponse) -> RateSignal | None:
    """Hook `rate_limited` của `ProviderClient`: 403 `rateLimitExceeded`/`userRateLimitExceeded` là giới hạn ngắn hạn,
    chờ rồi thử lại như 429 (kit tự xử lý 429). Hết quota ngày (`quotaExceeded`) không thử lại trong lời gọi."""
    if response.status == 403 and error_reasons(response) & RATE_REASONS:
        return RateSignal(True, None)
    return None


def provider_client(transport: Any = None, **kwargs: Any) -> ProviderClient:
    return ProviderClient(transport or urllib_transport, rate_limited=google_rate_limited, **kwargs)


def google_error(response: HttpResponse, *, write: bool, service: str) -> ConnectorError:
    """Lỗi Google → mã chung (Spec 134 §5). Message của Google là dữ liệu không tin cậy: chỉ giữ phần đầu."""
    error = _error(response)
    reasons = error_reasons(response)
    failures, request_id = ads_failures(response)
    codes = ads_codes(failures)
    first = str((failures[0].get("message") if failures else None) or error.get("message") or "")[:MAX_MESSAGE_CHARS]
    details: dict[str, Any] = {"google_status": error.get("status") or response.status}
    if request_id:
        details["request_id"] = request_id
    if codes:
        details["google_ads_codes"] = sorted(codes)[:10]
    if response.status == 401 or "UNAUTHENTICATED" in reasons:
        return ConnectorError(errors.REAUTH_REQUIRED, f"kết nối {service} đã hết hạn hoặc bị thu hồi; cần kết nối lại ở "
                                                      "trang Kết nối của cAI", details=details)
    if reasons & QUOTA_REASONS:
        return ConnectorError(errors.RATE_LIMITED, f"{service} đã hết quota trong ngày của app cAI; thử lại sau",
                              retry_after=QUOTA_RETRY_SECONDS, details=details)
    if response.status == 429 or reasons & RATE_REASONS or "RESOURCE_EXHAUSTED" in reasons:
        return ConnectorError(errors.RATE_LIMITED, f"{service} đang giới hạn tốc độ; thử lại sau", retry_after=60.0,
                              details=details)
    if reasons & SCOPE_REASONS:
        return ConnectorError(errors.INSUFFICIENT_SCOPE, f"tài khoản chưa cấp quyền {service} cần cho thao tác này; kết "
                                                         "nối lại và cho phép các quyền được hỏi", details=details)
    if codes & ADS_PROJECT_CODES:
        return ConnectorError(errors.PERMISSION_DENIED, "Google Cloud project của cAI mới có cấp truy cập Test của Google "
                                                        "Ads API (chỉ tài khoản test); cần xin cấp Explorer/Basic ở "
                                                        "Cloud Console", details=details)
    if "USER_PERMISSION_DENIED" in codes:
        return ConnectorError(errors.PERMISSION_DENIED, "tài khoản Google đã kết nối không có quyền với tài khoản quảng "
                                                        "cáo này", details=details)
    if response.status == 403:
        return ConnectorError(errors.PERMISSION_DENIED, f"{service} từ chối: {first or 'không có quyền'}",
                              details=details)
    if response.status == 404:
        return ConnectorError(errors.NOT_FOUND, f"không tìm thấy đối tượng trên {service}", details=details)
    if response.status == 400:
        return ConnectorError(errors.INVALID_ARGUMENT, f"{service} từ chối đối số: {first or 'yêu cầu không hợp lệ'}",
                              details=details)
    if response.status >= 500 and write:
        return ConnectorError(errors.OUTCOME_UNKNOWN, f"{service} lỗi khi ghi; không rõ đã áp dụng chưa, cần kiểm tra "
                                                      "trên nền tảng trước khi làm lại", details=details)
    if response.status >= 500:
        return ConnectorError(errors.PROVIDER_UNAVAILABLE, f"{service} đang lỗi tạm thời; thử lại sau", details=details)
    return ConnectorError(errors.PROVIDER_ERROR, f"{service} trả lỗi HTTP {response.status}: {first}".strip(),
                          details=details)


@dataclass(frozen=True)
class GoogleApp:
    """OAuth client của server và gốc URL của từng API (fake đổi gốc sang simulator)."""

    client_id: str
    client_secret: str
    redirect_uri: str
    authorize_url: str = AUTH_URL
    token_url: str = TOKEN_URL
    revoke_url: str = REVOKE_URL
    ads_api: str = ADS_API
    analytics_admin_api: str = ANALYTICS_ADMIN_API
    analytics_data_api: str = ANALYTICS_DATA_API
    youtube_api: str = YOUTUBE_API
    youtube_upload_api: str = YOUTUBE_UPLOAD_API
    search_console_api: str = SEARCH_CONSOLE_API
    url_inspection_api: str = URL_INSPECTION_API


class GoogleJsonApi:
    """Gọi một Google API JSON bằng access token (`Authorization: Bearer`); lỗi đổi sang mã chung."""

    def __init__(self, client: ProviderClient, base: str, service: str) -> None:
        self.client = client
        self.base = base
        self.service = service

    def url(self, path: str, query: dict[str, Any] | None = None) -> str:
        url = path if path.startswith(("https://", "http://")) else f"{self.base}{path}"
        if query:
            url += "?" + urllib.parse.urlencode({key: str(value) for key, value in query.items() if value is not None})
        return url

    def call(self, method: str, path: str, token: str, *, query: dict[str, Any] | None = None,
             body: dict[str, Any] | None = None, headers: dict[str, str] | None = None, write: bool = False,
             retry_safe: bool = False) -> dict[str, Any]:
        response = self.send(method, path, token, query=query, body=body, headers=headers, write=write,
                             retry_safe=retry_safe)
        if response.status >= 400:
            raise google_error(response, write=write and not retry_safe, service=self.service)
        return _json(response)

    def send(self, method: str, path: str, token: str, *, query: dict[str, Any] | None = None,
             body: dict[str, Any] | None = None, headers: dict[str, str] | None = None, write: bool = False,
             retry_safe: bool = False) -> HttpResponse:
        url = self.url(path, query)
        sent = {"Authorization": f"Bearer {token}"} | (headers or {})
        if body is None:
            request = HttpRequest(method, url, sent, write=write, retry_safe=retry_safe)
        else:
            request = HttpRequest.json_body(method, url, body, headers=sent, write=write, retry_safe=retry_safe)
        return self.client.send(request)


class AdsApi(GoogleJsonApi):
    """Google Ads API REST. `login_customer_id` = tài khoản người quản lý khi tài khoản đích là tài khoản con."""

    def __init__(self, client: ProviderClient, base: str = ADS_API) -> None:
        super().__init__(client, base, "Google Ads")

    @staticmethod
    def _headers(login_customer_id: str | None) -> dict[str, str]:
        return {"login-customer-id": login_customer_id} if login_customer_id else {}

    def accessible(self, token: str) -> list[str]:
        data = self.call("GET", "/customers:listAccessibleCustomers", token)
        return [str(name).rsplit("/", 1)[-1] for name in data.get("resourceNames") or []]

    def search(self, token: str, customer_id: str, query: str, *, login_customer_id: str | None = None,
               max_rows: int = 1000) -> tuple[list[dict[str, Any]], str]:
        """GAQL qua `googleAds:search` (trang 10 000 dòng); trả (dòng, fieldMask), dừng ở `max_rows`."""
        rows: list[dict[str, Any]] = []
        field_mask = ""
        page_token: str | None = None
        while True:
            body: dict[str, Any] = {"query": query}
            if page_token:
                body["pageToken"] = page_token
            data = self.call("POST", f"/customers/{customer_id}/googleAds:search", token, body=body,
                             headers=self._headers(login_customer_id))
            rows += [row for row in data.get("results") or [] if isinstance(row, dict)]
            field_mask = str(data.get("fieldMask") or field_mask)
            page_token = data.get("nextPageToken")
            if not page_token or len(rows) >= max_rows:
                return rows[:max_rows], field_mask

    def mutate(self, token: str, customer_id: str, path: str, body: dict[str, Any], *,
               login_customer_id: str | None = None, retry_safe: bool = False) -> dict[str, Any]:
        return self.call("POST", f"/customers/{customer_id}/{path}", token, body=body,
                         headers=self._headers(login_customer_id), write=True, retry_safe=retry_safe)


# --- Đăng nhập Google ---


def id_token_email(id_token: str) -> str | None:
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return None
    value = claims.get("email") if isinstance(claims, dict) else None
    return value.lower() if isinstance(value, str) and "@" in value else None


class MarketingOAuthProvider(StandardOAuth2Provider):
    """OAuth 2.0 + PKCE của Google cho một product; danh tính = email trong id_token.

    Thu hồi ở Google gỡ quyền của người dùng cho cả client (mọi scope; suy luận từ tài liệu Google, kiểm ở round 2), mà
    bốn product dùng chung client: `still_used(subject, refresh_token)` (do runtime cấp) cho biết người dùng đó còn tài
    khoản cAI khác trên server không; còn thì chỉ xóa credential của cAI, không gọi `/revoke`. Kết nối lại cũng không
    thu hồi token cũ (`revoke_on_replace = False`): token mới thuộc cùng quyền đã cấp."""

    revoke_on_replace = False

    def __init__(self, app: GoogleApp, client: ProviderClient, product: ProductConfig, *,
                 assets: Callable[[str], list[dict[str, Any]]] | None = None,
                 still_used: Callable[[str, str], bool] = lambda subject, refresh: False,
                 clock: Callable[[], float] = time.time) -> None:
        config = OAuth2Config(authorize_url=app.authorize_url, token_url=app.token_url, client_id=app.client_id,
                              client_secret=app.client_secret, redirect_uri=app.redirect_uri,
                              revoke_url=app.revoke_url,
                              extra_authorize_params={"access_type": "offline", "prompt": "consent"})
        super().__init__(config, client, self._identify, clock=clock)
        self.product = product
        self.assets = assets
        self.still_used = still_used

    def _identify(self, access_token: str, payload: dict[str, Any]) -> tuple[str, str]:
        found = id_token_email(str(payload.get("id_token") or ""))
        if found is None:
            raise OAuthFlowError("no_email")
        return found, found

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant:
        grant = super().exchange(code=code, verifier=verifier, scopes=scopes)
        known = set(self.product.required_scopes) | set(self.product.write_scopes)
        credentials = {**grant.credentials, "subject": grant.provider_user_id}
        assets: list[dict[str, Any]] | None = None
        if self.assets is not None and grant.access_token and set(self.product.required_scopes) <= set(grant.scopes):
            try:
                assets = self.assets(grant.access_token)
            except ConnectorError:
                # Tài sản đọc lại được lúc mở "Xem tài sản"; không chặn kết nối vì một lời gọi đọc lỗi tạm thời.
                assets = None
        return dataclasses.replace(grant, scopes=tuple(sorted(set(grant.scopes) & known)), credentials=credentials,
                                   assets=assets)

    def refresh(self, credentials: dict[str, Any]) -> Grant:
        grant = super().refresh(credentials)
        # Google không trả lại refresh token khi làm mới: giữ subject trong credential đã lưu.
        return dataclasses.replace(grant, credentials={**grant.credentials,
                                                       "subject": credentials.get("subject")})

    def revoke(self, credentials: dict[str, Any]) -> bool:
        subject, refresh = str(credentials.get("subject") or ""), str(credentials.get("refresh_token") or "")
        if subject and self.still_used(subject, refresh):
            return False
        return super().revoke(credentials)
