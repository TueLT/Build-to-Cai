"""MCP server Google marketing cho cAI (Spec 134): Google Ads, Google Analytics 4, YouTube và Search Console trên
`tools/connector_kit`.

Một server, bốn product (mỗi product một mục danh mục cAI, chung một OAuth client, mỗi product đăng nhập riêng với bộ
scope của mình):

- `google-ads`: tài khoản quảng cáo (kể cả tài khoản con của tài khoản người quản lý), chiến dịch, báo cáo, GAQL chỉ
  đọc; tạo chiến dịch Search đầy đủ ở trạng thái tạm dừng, bật/tạm dừng, đổi ngân sách ngày — mọi lệnh ghi qua thẻ duyệt,
  bản xem trước nêu khoản chi (khối `spend`).
- `google-analytics`: property GA4, báo cáo, realtime, danh sách dimension/metric (chỉ đọc).
- `youtube`: kênh, video đã tải lên; tải video lên qua thẻ duyệt (ai xem được, nội dung cho trẻ em, nội dung tổng hợp).
- `search-console`: site, hiệu quả tìm kiếm, sitemap, kiểm tra URL (chỉ đọc).

Tool trả JSON; lỗi `{"error": {"code", "message"}}` theo mã chung của kit (Spec 130 §4). Mọi tool nhận `account`
(bỏ trống = tài khoản mặc định). Tên tool theo họ để mục danh mục chỉ liệt kê tool của mình (`tool_prefixes`):
`google_ads_*`, `google_analytics_*`, `youtube_*`, `search_console_*`.

Chế độ fake (`--fake` hoặc `CAI_GOOGLE_MARKETING_MCP_FAKE=1`): Google giả (`google_marketing_sim.GoogleMarketingSim`),
OAuth giả, file video tổng hợp, không gọi Google; bị chặn khi `CAI_ENV=production`. Chạy: `npm run mcp:google-marketing`
(cổng 8772). Hướng dẫn: docs/guides/google-marketing-connector-setup.md.
"""

import argparse
import os
import re
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

HERE = Path(__file__).resolve().parent
for path in (HERE.parent, HERE):  # tools/ (connector_kit) và thư mục server (google_marketing_api, google_marketing_sim)
    if str(path) not in sys.path:
        sys.path.append(str(path))

from mcp.server.mcpserver import Context  # noqa: E402
from pydantic import Field  # noqa: E402

from connector_kit import errors  # noqa: E402
from connector_kit.accounts import AccessSession, AccountManager, StateSealer  # noqa: E402
from connector_kit.app import (  # noqa: E402
    PUBLISH, READ_ONLY, UPDATE_LIVE, AccountArg, ConnectorApp, ThreadedServer, check_bind_host, check_runtime, flag,
    load_env_file, parse_json_arg, required_env, sealer_from_env,
)
from connector_kit.errors import ConnectorError  # noqa: E402
from connector_kit.fetch import VIDEO_TYPES, FetchedFile, SafeFetcher  # noqa: E402
from connector_kit.http import HttpRequest, ProviderClient  # noqa: E402
from connector_kit.ledger import MemoryLedger, WriteLedger, ledger_from_env  # noqa: E402
from connector_kit.simulator import SimConsent  # noqa: E402
from connector_kit.vault import MemoryVault, TokenVault, vault_from_env  # noqa: E402

from google_marketing_api import (  # noqa: E402
    ADS, ADS_PROJECT_CODES, ANALYTICS, PRODUCTS, SEARCH_CONSOLE, UPLOAD_HOST_SUFFIX, YOUTUBE, AdsApi, GoogleApp,
    GoogleJsonApi, MarketingOAuthProvider, google_error, provider_client,
)

DEFAULT_PORT = 8772
SLUG = "google-marketing"
REPO_ROOT = HERE.parents[1]
FAKE_ENV = "CAI_GOOGLE_MARKETING_MCP_FAKE"
SHARED_TOKEN_ENV = "CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN"
REDIRECT_URI_ENV = "CAI_GOOGLE_MARKETING_MCP_REDIRECT_URI"
RETURN_URL_ENV = "CAI_GOOGLE_MARKETING_MCP_RETURN_URL"
CLIENT_ID_ENV = "CAI_GOOGLE_MARKETING_CLIENT_ID"
CLIENT_SECRET_ENV = "CAI_GOOGLE_MARKETING_CLIENT_SECRET"
ACCOUNTS_FILE_ENV = "CAI_GOOGLE_MARKETING_MCP_ACCOUNTS_FILE"
STORE_KEY_ENV = "CAI_GOOGLE_MARKETING_MCP_STORE_KEY"
ENV_FILE_ENV = "CAI_GOOGLE_MARKETING_MCP_ENV_FILE"
MAX_VIDEO_MB_ENV = "CAI_YOUTUBE_MAX_VIDEO_MB"
DEFAULT_ENV_FILE = REPO_ROOT / ".local" / "mcp_google_marketing" / "server.env"
DEFAULT_ACCOUNTS_FILE = REPO_ROOT / ".local" / "mcp_google_marketing" / "accounts.enc"
DEFAULT_REDIRECT_URI = f"http://127.0.0.1:{DEFAULT_PORT}/oauth/{SLUG}/callback"
DEFAULT_RETURN_URL = "http://localhost:5173/connections"
# Một lời gọi tool có trần CAI_MCP_TIMEOUT_SECONDS_CEILING (120 giây) ở nền tảng: tải file về tối đa FETCH_SECONDS rồi
# đẩy lên YouTube theo đoạn.
DEFAULT_MAX_VIDEO_MB = 250
FETCH_SECONDS = 45.0
# Upload resumable của YouTube: mỗi đoạn trừ đoạn cuối là bội số 256 KiB; 8 MiB giữ bộ nhớ thấp và ít lượt gọi.
UPLOAD_CHUNK_BYTES = 32 * 256 * 1024
MAX_UPLOAD_ROUNDS = 400

MICROS = 1_000_000
# Tiền tệ không có đơn vị lẻ: ngân sách Google Ads là số nguyên đơn vị chính; các tiền tệ khác làm tròn 0,01.
ZERO_DECIMAL = frozenset({"VND", "JPY", "KRW", "CLP", "ISK", "UGX", "PYG", "XAF", "XOF"})
MONTH_FACTOR = 30.4
CUSTOMER_CACHE_SECONDS = 300.0
MAX_CUSTOMERS = 50
MAX_QUERY_ROWS = 1000
MAX_GAQL_CHARS = 10_000
MAX_REPORT_DAYS = 400
MAX_DAILY_DAYS = 93
OVERDELIVERY_NOTE = ("Google có thể chi tới 2 lần ngân sách ngày trong một ngày đông khách, nhưng cả tháng không vượt "
                     "30,4 lần ngân sách ngày.")
REVIEW_NOTE = "Google duyệt quảng cáo sau khi tạo (đa số trong một ngày làm việc); xem trạng thái ở google_ads_campaigns."
PAUSED_NOTE = "Không chi tiền cho tới khi chiến dịch được bật bằng google_ads_set_status (cần duyệt riêng)."

BIDDING = ("maximize_clicks", "manual_cpc")
MATCH_TYPES = ("BROAD", "PHRASE", "EXACT")
MAX_HEADLINES, MAX_HEADLINE_CHARS = 15, 30
MAX_DESCRIPTIONS, MAX_DESCRIPTION_CHARS = 4, 90
MAX_KEYWORDS, MAX_KEYWORD_CHARS, MAX_KEYWORD_WORDS = 50, 80, 10
MAX_PATH_CHARS = 15

CUSTOMER_FIELDS = ("customer.id, customer.descriptive_name, customer.currency_code, customer.time_zone, "
                   "customer.manager, customer.test_account, customer.status")
CLIENT_FIELDS = ("customer_client.id, customer_client.descriptive_name, customer_client.currency_code, "
                 "customer_client.time_zone, customer_client.manager, customer_client.test_account, "
                 "customer_client.status, customer_client.level")
CAMPAIGN_FIELDS = ("campaign.id, campaign.name, campaign.status, campaign.advertising_channel_type, "
                   "campaign.bidding_strategy_type, campaign.serving_status, campaign.primary_status, "
                   "campaign.primary_status_reasons, campaign_budget.resource_name, campaign_budget.amount_micros, "
                   "campaign_budget.explicitly_shared")
METRIC_FIELDS = ("metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.ctr, "
                 "metrics.average_cpc")
REPORT_LEVELS = {"customer": ("customer", "customer.id, customer.descriptive_name"),
                 "campaign": ("campaign", "campaign.id, campaign.name, campaign.status"),
                 "ad_group": ("ad_group", "campaign.id, campaign.name, ad_group.id, ad_group.name, ad_group.status")}

PRIVACY_STATUSES = ("public", "unlisted", "private")
PRIVACY_LABELS = {"public": "Công khai: ai cũng tìm và xem được trên YouTube",
                  "unlisted": "Không công khai: chỉ người có link xem được",
                  "private": "Riêng tư: chỉ chủ kênh và người được mời xem được"}
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_BYTES = 5000
MAX_TAGS_CHARS = 500
YOUTUBE_QUOTA_NOTE = "App cAI tải được khoảng 100 video mỗi ngày trên YouTube (quota chung của app)."
KIDS_NOTE = ("Video dành cho trẻ em: YouTube tắt bình luận, quảng cáo cá nhân hóa và một số tính năng (theo luật COPPA).")

GA_MAX_DIMENSIONS, GA_MAX_METRICS, GA_MAX_ROWS = 9, 10, 10_000
SC_DIMENSIONS = ("query", "page", "country", "device", "date", "searchAppearance")
SC_TYPES = ("web", "image", "video", "news", "discover", "googleNews")
SC_MAX_ROWS = 5000

CUSTOMER_RE = re.compile(r"^\d{10}$")
ID_RE = re.compile(r"^\d{1,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
GA_DATE_RE = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|today|yesterday|\d{1,4}daysAgo)$")
GA_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_:]{0,99}$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(?:_[A-Z]{2,4})?$")
GAQL_RE = re.compile(r"^SELECT\s+\S.*?\s+FROM\s+[a-z_]+\b", re.IGNORECASE | re.DOTALL)
CATEGORY_RE = re.compile(r"^\d{1,3}$")

CustomerArg = Annotated[str, Field(max_length=20, description=(
    "Mã tài khoản Google Ads (10 chữ số, có hoặc không gạch) từ google_ads_list_customers; để trống khi chỉ có một"))]
CampaignArg = Annotated[str, Field(min_length=1, max_length=20, description="Id chiến dịch (google_ads_campaigns)")]
# cAI chỉ nhận một tập con JSON Schema (không `exclusiveMinimum`): kiểm "> 0" ở `to_micros`.
BudgetArg = Annotated[float, Field(description="Ngân sách ngày (> 0), đơn vị chính của tiền tệ tài khoản")]
PropertyArg = Annotated[str, Field(max_length=40, description=(
    "Id property GA4 (số hoặc properties/<số>) từ google_analytics_properties; để trống khi chỉ có một"))]
SiteArg = Annotated[str, Field(max_length=400, description=(
    "Site Search Console (siteUrl như https://example.com/ hoặc sc-domain:example.com) từ search_console_sites; để "
    "trống khi chỉ có một"))]
DateArg = Annotated[str, Field(min_length=10, max_length=10, description="Ngày YYYY-MM-DD")]


# --- Kiểm đối số ---


def customer_digits(value: str) -> str:
    digits = re.sub(r"[\s-]", "", value or "")
    if not CUSTOMER_RE.match(digits):
        raise ConnectorError(errors.INVALID_ARGUMENT, "customer_id phải là mã 10 chữ số của tài khoản Google Ads")
    return digits


def dashed(customer_id: str) -> str:
    return f"{customer_id[:3]}-{customer_id[3:6]}-{customer_id[6:]}" if len(customer_id) == 10 else customer_id


def numeric_id(value: str, name: str) -> str:
    value = (value or "").strip()
    if not ID_RE.match(value):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} phải là id dạng số")
    return value


def date_arg(value: str, label: str) -> date:
    value = (value or "").strip()
    if not DATE_RE.match(value):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label} phải có dạng YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label} không phải ngày hợp lệ") from None


def date_span(start_date: str, end_date: str, limit: int) -> tuple[date, date]:
    start, end = date_arg(start_date, "start_date"), date_arg(end_date, "end_date")
    if not 0 <= (end - start).days < limit:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"khoảng ngày phải từ 1 tới {limit} ngày (end_date không trước "
                                                      "start_date)")
    return start, end


def readonly_gaql(query: str) -> str:
    """Một câu GAQL `SELECT … FROM …` (Spec 134 AC 3). `googleAds:search` vốn chỉ đọc; kiểm để agent không gửi gì khác."""
    text = (query or "").strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    if not text or len(text) > MAX_GAQL_CHARS or ";" in text or not GAQL_RE.match(text):
        raise ConnectorError(errors.INVALID_ARGUMENT, "google_ads_query chỉ nhận một câu GAQL dạng SELECT … FROM …")
    return text


def text_list(value: str, name: str, *, low: int, high: int, max_chars: int) -> list[str]:
    items = parse_json_arg(value or "", name, kind=list)
    if not low <= len(items) <= high or any(not isinstance(item, str) or not item.strip() for item in items):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} cần {low}–{high} chuỗi không rỗng (JSON mảng)")
    cleaned = [" ".join(item.split()) for item in items]
    long = [item for item in cleaned if len(item) > max_chars]
    if long:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name}: mỗi mục tối đa {max_chars} ký tự; quá dài: {long[0]}")
    if len({item.lower() for item in cleaned}) != len(cleaned):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} có mục trùng nhau")
    return cleaned


def codes(value: str, pattern: re.Pattern[str], name: str, *, upper: bool) -> list[str]:
    items = [item.strip() for item in re.split(r"[,\s]+", value or "") if item.strip()]
    items = [item.upper() if upper else item for item in items]
    if not 1 <= len(items) <= 20 or any(not pattern.match(item) for item in items):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name}: 1–20 mã cách nhau dấu phẩy (ví dụ "
                                                      f"{'VN' if upper else 'vi'})")
    return list(dict.fromkeys(items))


def https_url(value: str, label: str) -> str:
    parts = urllib.parse.urlsplit((value or "").strip())
    if parts.scheme != "https" or not parts.hostname or len(value) > 2048 or parts.username or parts.password:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label} phải là URL https công khai")
    return parts.geturl()


def names(value: str, *, limit: int, label: str) -> list[str]:
    items = [item.strip() for item in (value or "").split(",") if item.strip()]
    if len(items) > limit or any(not GA_NAME_RE.match(item) for item in items):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label}: tối đa {limit} tên API cách nhau dấu phẩy")
    return list(dict.fromkeys(items))


def ga_date(value: str, label: str) -> str:
    value = (value or "").strip()
    if not GA_DATE_RE.match(value):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label}: YYYY-MM-DD, today, yesterday hoặc NdaysAgo")
    return value


def property_digits(value: str) -> str:
    raw = (value or "").strip().removeprefix("properties/")
    if not ID_RE.match(raw):
        raise ConnectorError(errors.INVALID_ARGUMENT, "property_id phải là id số của property GA4")
    return raw


def currency_unit(currency: str) -> int:
    return MICROS if currency.upper() in ZERO_DECIMAL else 10_000


def to_micros(amount: float, currency: str) -> int:
    unit = currency_unit(currency)
    value = round(amount * MICROS / unit) * unit
    if value <= 0 or value > 10**18:
        raise ConnectorError(errors.INVALID_ARGUMENT, "ngân sách phải lớn hơn 0 (đơn vị chính của tiền tệ tài khoản)")
    return value


def from_micros(value: Any, currency: str) -> float | None:
    try:
        amount = int(value) / MICROS
    except (TypeError, ValueError):
        return None
    return round(amount) if currency.upper() in ZERO_DECIMAL else round(amount, 2)


def money_text(amount: float | None, currency: str) -> str:
    """Số tiền cho thẻ duyệt, viết kiểu Việt Nam: `300.000 VND`, `12,50 USD`."""
    if amount is None:
        return ""
    text = f"{amount:,.0f}" if currency.upper() in ZERO_DECIMAL else f"{amount:,.2f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".") + f" {currency}"


def last_part(name: Any) -> str:
    return str(name or "").rsplit("/", 1)[-1]


def int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --- Ngữ cảnh chung ---


@dataclass
class MarketingRuntime:
    app: GoogleApp
    client: ProviderClient
    managers: dict[str, AccountManager]
    fetcher: Any
    clock: Callable[[], float] = time.time
    _customers: dict[str, tuple[float, list[dict[str, Any]]]] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        app, client = self.app, self.client
        self.ads = AdsApi(client, app.ads_api)
        self.analytics_admin = GoogleJsonApi(client, app.analytics_admin_api, "Google Analytics")
        self.analytics_data = GoogleJsonApi(client, app.analytics_data_api, "Google Analytics")
        self.youtube = GoogleJsonApi(client, app.youtube_api, "YouTube")
        self.youtube_upload = GoogleJsonApi(client, app.youtube_upload_api, "YouTube")
        self.search_console = GoogleJsonApi(client, app.search_console_api, "Search Console")
        self.url_inspection = GoogleJsonApi(client, app.url_inspection_api, "Search Console")

    def guarded(self, product: str, action: Callable[[AccessSession], dict[str, Any]], *, write: bool = False) -> \
            Callable[[AccessSession], dict[str, Any]]:
        """Google từ chối access token còn hạn trong cache (thu hồi ở trang tài khoản Google, đổi mật khẩu): làm mới bằng
        refresh token đã lưu rồi gọi lại đúng một lần; refresh token bị thu hồi → `reauth_required`. Lời gọi bị từ chối
        vì token chưa được Google xử lý nên gọi lại an toàn, kể cả lệnh ghi."""
        manager = self.managers[product]

        def run(session: AccessSession) -> dict[str, Any]:
            try:
                return action(session)
            except ConnectorError as error:
                if error.code != errors.REAUTH_REQUIRED:
                    raise
            return action(manager.renew(session, write=write))

        return run

    # --- Google Ads: tài khoản quảng cáo ---

    def customers(self, token: str, cache_key: str | None = None) -> list[dict[str, Any]]:
        """Tài khoản quảng cáo thấy được (Spec 134 §1): truy cập trực tiếp, rồi tài khoản con trực tiếp của tài khoản người
        quản lý (gọi với `login_customer_id` = người quản lý). Cache 5 phút theo tài khoản đã kết nối."""
        now = self.clock()
        if cache_key:
            with self._lock:
                cached = self._customers.get(cache_key)
            if cached and cached[0] > now:
                return cached[1]
        found: dict[str, dict[str, Any]] = {}
        managers: list[str] = []
        for customer_id in self.ads.accessible(token)[:MAX_CUSTOMERS]:
            try:
                rows, _ = self.ads.search(token, customer_id, f"SELECT {CUSTOMER_FIELDS} FROM customer LIMIT 1")
            except ConnectorError as error:
                if set(error.details.get("google_ads_codes") or ()) & ADS_PROJECT_CODES:
                    raise
                # Tài khoản đã hủy hoặc bị khóa vẫn có trong listAccessibleCustomers: giữ dòng để agent thấy lý do.
                found[customer_id] = {"customer_id": customer_id, "name": None, "currency": None, "time_zone": None,
                                      "manager": False, "test_account": False, "status": "UNAVAILABLE",
                                      "login_customer_id": None, "note": error.message}
                continue
            if rows:
                item = customer_view(rows[0].get("customer") or {}, login=None)
                found[customer_id] = item
                if item["manager"]:
                    managers.append(customer_id)
        for manager in managers:
            rows, _ = self.ads.search(token, manager, f"SELECT {CLIENT_FIELDS} FROM customer_client WHERE "
                                                      "customer_client.level = 1", login_customer_id=manager,
                                      max_rows=MAX_CUSTOMERS)
            for row in rows:
                client = row.get("customerClient") or {}
                client_id = str(client.get("id") or "")
                if client_id and client_id not in found:
                    found[client_id] = customer_view(client, login=manager)
        listed = list(found.values())
        if cache_key:
            with self._lock:
                self._customers[cache_key] = (now + CUSTOMER_CACHE_SECONDS, listed)
        return listed

    def customer(self, session: AccessSession, value: str) -> dict[str, Any]:
        listed = self.customers(session.token or "", session.key)
        if value.strip():
            wanted = customer_digits(value)
            for item in listed:
                if item["customer_id"] == wanted:
                    if item["status"] == "UNAVAILABLE":
                        raise ConnectorError(errors.PERMISSION_DENIED, f"tài khoản quảng cáo {dashed(wanted)} không "
                                                                       f"dùng được: {item.get('note') or ''}".strip())
                    return item
            raise ConnectorError(errors.NOT_FOUND, f"tài khoản Google đã kết nối không thấy tài khoản quảng cáo "
                                                   f"{dashed(wanted)}", details={"customers": brief(listed)})
        usable = [item for item in listed if not item["manager"] and item["status"] == "ENABLED"]
        if len(usable) == 1:
            return usable[0]
        raise ConnectorError(errors.INVALID_ARGUMENT, f"cần customer_id: tài khoản thấy {len(usable)} tài khoản quảng "
                                                      "cáo" if usable else "tài khoản Google này chưa có tài khoản "
                                                      "Google Ads nào dùng được",
                             details={"customers": brief(listed)})

    def search(self, session: AccessSession, customer: dict[str, Any], query: str, *,
               max_rows: int = MAX_QUERY_ROWS) -> tuple[list[dict[str, Any]], str]:
        return self.ads.search(session.token or "", customer["customer_id"], query,
                               login_customer_id=customer.get("login_customer_id"), max_rows=max_rows)

    def mutate(self, session: AccessSession, customer: dict[str, Any], path: str, body: dict[str, Any], *,
               retry_safe: bool = False) -> dict[str, Any]:
        result = self.ads.mutate(session.token or "", customer["customer_id"], path, body,
                                 login_customer_id=customer.get("login_customer_id"), retry_safe=retry_safe)
        with self._lock:
            self._customers.pop(session.key, None)
        return result

    def campaign(self, session: AccessSession, customer: dict[str, Any], campaign_id: str) -> dict[str, Any]:
        target = numeric_id(campaign_id, "campaign_id")
        rows, _ = self.search(session, customer, f"SELECT {CAMPAIGN_FIELDS} FROM campaign WHERE campaign.id = {target}",
                              max_rows=1)
        if not rows:
            raise ConnectorError(errors.NOT_FOUND, f"không có chiến dịch {target} ở tài khoản "
                                                   f"{dashed(customer['customer_id'])}")
        return campaign_view(rows[0], str(customer.get("currency") or ""))

    def ad_summary(self, session: AccessSession, customer: dict[str, Any],
                   campaign_id: str | None = None) -> dict[str, dict[str, Any]]:
        """Số quảng cáo đang bật và trạng thái duyệt theo chiến dịch."""
        where = "ad_group_ad.status = 'ENABLED'" + (f" AND campaign.id = {campaign_id}" if campaign_id else "")
        rows, _ = self.search(session, customer, "SELECT campaign.id, ad_group_ad.ad.id, "
                                                 "ad_group_ad.policy_summary.approval_status, "
                                                 "ad_group_ad.policy_summary.review_status FROM ad_group_ad WHERE "
                                                 + where)
        summary: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = str((row.get("campaign") or {}).get("id") or "")
            policy = (row.get("adGroupAd") or {}).get("policySummary") or {}
            entry = summary.setdefault(key, {"ads": 0, "approved": 0, "under_review": 0, "disapproved": 0})
            entry["ads"] += 1
            approval, review = str(policy.get("approvalStatus") or ""), str(policy.get("reviewStatus") or "")
            if approval == "DISAPPROVED":
                entry["disapproved"] += 1
            elif review in ("REVIEW_IN_PROGRESS", "UNDER_APPEAL") or approval in ("", "UNKNOWN"):
                entry["under_review"] += 1
            else:
                entry["approved"] += 1
        return summary

    def targets(self, session: AccessSession, customer: dict[str, Any], countries: list[str],
                languages: list[str]) -> tuple[dict[str, str], dict[str, str]]:
        """Id vị trí/ngôn ngữ tra bằng GAQL lúc tạo (Spec 134 §3), không cứng trong code."""
        quoted = ", ".join(f"'{code}'" for code in countries)
        rows, _ = self.search(session, customer, "SELECT geo_target_constant.resource_name, "
                                                 "geo_target_constant.country_code, geo_target_constant.target_type, "
                                                 "geo_target_constant.status FROM geo_target_constant WHERE "
                                                 f"geo_target_constant.country_code IN ({quoted}) AND "
                                                 "geo_target_constant.target_type = 'Country'")
        geo = {str(item.get("countryCode")): str(item.get("resourceName")) for item in
               (row.get("geoTargetConstant") or {} for row in rows) if item.get("status", "ENABLED") == "ENABLED"}
        quoted = ", ".join(f"'{code}'" for code in languages)
        rows, _ = self.search(session, customer, "SELECT language_constant.resource_name, language_constant.code FROM "
                                                 f"language_constant WHERE language_constant.code IN ({quoted})")
        language = {str(item.get("code")): str(item.get("resourceName")) for item in
                    (row.get("languageConstant") or {} for row in rows)}
        missing = [code for code in countries if code not in geo] + [code for code in languages if code not in language]
        if missing:
            raise ConnectorError(errors.INVALID_ARGUMENT, f"Google Ads không có vị trí/ngôn ngữ: {', '.join(missing)}")
        return geo, language

    # --- Google Analytics ---

    def properties(self, token: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        page: str | None = None
        for _ in range(5):
            data = self.analytics_admin.call("GET", "/accountSummaries", token,
                                             query={"pageSize": 200, "pageToken": page})
            for account in data.get("accountSummaries") or []:
                for item in account.get("propertySummaries") or []:
                    found.append({"property_id": last_part(item.get("property")), "name": item.get("displayName"),
                                  "property_type": item.get("propertyType"),
                                  "account_id": last_part(account.get("account")),
                                  "account_name": account.get("displayName")})
            page = data.get("nextPageToken")
            if not page:
                break
        return found

    def property(self, session: AccessSession, value: str) -> str:
        if value.strip():
            return property_digits(value)
        listed = self.properties(session.token or "")
        if len(listed) == 1:
            return str(listed[0]["property_id"])
        raise ConnectorError(errors.INVALID_ARGUMENT, f"cần property_id: tài khoản thấy {len(listed)} property GA4"
                             if listed else "tài khoản Google này chưa có property GA4 nào",
                             details={"properties": listed[:20]})

    # --- YouTube ---

    def channel(self, token: str) -> dict[str, Any]:
        data = self.youtube.call("GET", "/channels", token, query={"part": "snippet,statistics,contentDetails",
                                                                    "mine": "true"})
        items = data.get("items") or []
        if not items:
            raise ConnectorError(errors.NOT_FOUND, "tài khoản Google này chưa có kênh YouTube")
        return items[0]

    # --- Search Console ---

    def sites(self, token: str) -> list[dict[str, Any]]:
        data = self.search_console.call("GET", "/sites", token)
        return [{"site_url": item.get("siteUrl"), "permission_level": item.get("permissionLevel")}
                for item in data.get("siteEntry") or [] if isinstance(item, dict)]

    def site(self, session: AccessSession, value: str) -> str:
        value = value.strip()
        if value:
            if not value.startswith(("sc-domain:", "https://", "http://")):
                raise ConnectorError(errors.INVALID_ARGUMENT, "site_url là https://… (tiền tố URL) hoặc sc-domain:…")
            return value
        listed = [item for item in self.sites(session.token or "") if item["permission_level"] != "siteUnverifiedUser"]
        if len(listed) == 1:
            return str(listed[0]["site_url"])
        raise ConnectorError(errors.INVALID_ARGUMENT, f"cần site_url: tài khoản có {len(listed)} site" if listed
                             else "tài khoản Google này chưa có site Search Console nào đã xác minh",
                             details={"sites": listed[:20]})


def customer_view(raw: dict[str, Any], *, login: str | None) -> dict[str, Any]:
    customer_id = str(raw.get("id") or "")
    return {"customer_id": customer_id, "name": raw.get("descriptiveName") or dashed(customer_id),
            "currency": raw.get("currencyCode"), "time_zone": raw.get("timeZone"), "manager": bool(raw.get("manager")),
            "test_account": bool(raw.get("testAccount")), "status": raw.get("status"), "login_customer_id": login}


def brief(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"customer_id": item["customer_id"], "name": item.get("name"), "currency": item.get("currency"),
             "manager": item.get("manager"), "status": item.get("status")} for item in listed[:20]]


def campaign_view(row: dict[str, Any], currency: str) -> dict[str, Any]:
    campaign, budget = row.get("campaign") or {}, row.get("campaignBudget") or {}
    return {"campaign_id": str(campaign.get("id") or ""), "name": campaign.get("name"), "status": campaign.get("status"),
            "channel": campaign.get("advertisingChannelType"), "bidding": campaign.get("biddingStrategyType"),
            "serving_status": campaign.get("servingStatus"), "primary_status": campaign.get("primaryStatus"),
            "primary_status_reasons": campaign.get("primaryStatusReasons") or [],
            "daily_budget": from_micros(budget.get("amountMicros"), currency),
            "budget_shared": bool(budget.get("explicitlyShared")), "budget_resource": budget.get("resourceName"),
            "currency": currency}


def metrics_view(raw: dict[str, Any], currency: str) -> dict[str, Any]:
    return {"impressions": int_or_none(raw.get("impressions")) or 0, "clicks": int_or_none(raw.get("clicks")) or 0,
            "cost": from_micros(raw.get("costMicros") or 0, currency), "conversions": float(raw.get("conversions") or 0),
            "ctr": float(raw.get("ctr") or 0), "average_cpc": from_micros(raw.get("averageCpc") or 0, currency)}


def spend_block(customer: dict[str, Any], *, daily: float | None, note: str) -> dict[str, Any]:
    """Khoản chi cam kết (Spec 132 §4, Spec 135): ngân sách ngày → trần tháng 30,4 ngày (luật chi vượt của Google)."""
    return {"ad_account_id": customer["customer_id"], "currency": str(customer.get("currency") or ""),
            "daily_budget": daily, "lifetime_budget": None,
            "monthly_max": round(daily * MONTH_FACTOR, 2) if daily else None, "account_spend_cap": None,
            "amount_spent": None, "note": note}


# --- Kế hoạch tạo chiến dịch (dùng chung cho tool và bản xem trước) ---


@dataclass
class CampaignPlan:
    customer: dict[str, Any]
    name: str
    daily_budget: float
    budget_micros: int
    bidding: str
    cpc_bid_micros: int | None
    final_url: str
    headlines: list[str]
    descriptions: list[str]
    keywords: list[str]
    match_type: str
    countries: list[str]
    languages: list[str]
    path1: str
    path2: str
    ad_group_name: str


def campaign_plan(runtime: MarketingRuntime, session: AccessSession, args: dict[str, Any]) -> CampaignPlan:
    customer = runtime.customer(session, str(args.get("customer_id") or ""))
    currency = str(customer.get("currency") or "")
    name = " ".join(str(args.get("name") or "").split())
    if not name or len(name) > 255:
        raise ConnectorError(errors.INVALID_ARGUMENT, "name: 1–255 ký tự")
    daily = float(args.get("daily_budget") or 0)
    budget_micros = to_micros(daily, currency)
    bidding = str(args.get("bidding") or "maximize_clicks")
    if bidding not in BIDDING:
        raise ConnectorError(errors.INVALID_ARGUMENT, "bidding phải là " + ", ".join(BIDDING))
    cpc = float(args.get("cpc_bid") or 0)
    if bidding == "manual_cpc" and cpc <= 0:
        raise ConnectorError(errors.INVALID_ARGUMENT, "manual_cpc cần cpc_bid (giá thầu tối đa mỗi lượt nhấp)")
    match_type = str(args.get("match_type") or "PHRASE")
    if match_type not in MATCH_TYPES:
        raise ConnectorError(errors.INVALID_ARGUMENT, "match_type phải là " + ", ".join(MATCH_TYPES))
    keywords = text_list(str(args.get("keywords") or ""), "keywords", low=1, high=MAX_KEYWORDS,
                         max_chars=MAX_KEYWORD_CHARS)
    if any(len(item.split()) > MAX_KEYWORD_WORDS for item in keywords):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"keywords: mỗi từ khóa tối đa {MAX_KEYWORD_WORDS} từ")
    paths = [str(args.get(key) or "").strip() for key in ("path1", "path2")]
    if any(len(item) > MAX_PATH_CHARS or "/" in item or " " in item for item in paths) or (paths[1] and not paths[0]):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"path1/path2: tối đa {MAX_PATH_CHARS} ký tự, không dấu cách hay "
                                                      "/; path2 cần path1")
    group = " ".join(str(args.get("ad_group_name") or "").split()) or f"{name} - nhóm 1"
    return CampaignPlan(
        customer=customer, name=name, daily_budget=budget_micros / MICROS, budget_micros=budget_micros,
        bidding=bidding, cpc_bid_micros=to_micros(cpc, currency) if cpc > 0 else None,
        final_url=https_url(str(args.get("final_url") or ""), "final_url"),
        headlines=text_list(str(args.get("headlines") or ""), "headlines", low=3, high=MAX_HEADLINES,
                            max_chars=MAX_HEADLINE_CHARS),
        descriptions=text_list(str(args.get("descriptions") or ""), "descriptions", low=2, high=MAX_DESCRIPTIONS,
                               max_chars=MAX_DESCRIPTION_CHARS),
        keywords=keywords, match_type=match_type,
        countries=codes(str(args.get("countries") or "VN"), COUNTRY_RE, "countries", upper=True),
        languages=codes(str(args.get("languages") or "vi"), LANGUAGE_RE, "languages", upper=False),
        path1=paths[0], path2=paths[1], ad_group_name=group[:255])


def campaign_operations(plan: CampaignPlan, geo: dict[str, str], language: dict[str, str]) -> list[dict[str, Any]]:
    """Một `googleAds:mutate` nguyên tử (tên tạm âm): ngân sách, chiến dịch tạm dừng, vị trí, ngôn ngữ, nhóm quảng cáo,
    từ khóa, quảng cáo tìm kiếm thích ứng. Lỗi ở bất kỳ phần nào → Google không tạo gì."""
    root = f"customers/{plan.customer['customer_id']}"
    budget, campaign, group = f"{root}/campaignBudgets/-1", f"{root}/campaigns/-2", f"{root}/adGroups/-3"
    bidding: dict[str, Any] = ({"manualCpc": {}} if plan.bidding == "manual_cpc" else
                               {"targetSpend": {"cpcBidCeilingMicros": str(plan.cpc_bid_micros)}
                                if plan.cpc_bid_micros else {}})
    ad_group: dict[str, Any] = {"resourceName": group, "campaign": campaign, "name": plan.ad_group_name,
                                "status": "ENABLED", "type": "SEARCH_STANDARD"}
    if plan.bidding == "manual_cpc" and plan.cpc_bid_micros:
        ad_group["cpcBidMicros"] = str(plan.cpc_bid_micros)
    rsa: dict[str, Any] = {"headlines": [{"text": item} for item in plan.headlines],
                           "descriptions": [{"text": item} for item in plan.descriptions]}
    if plan.path1:
        rsa["path1"] = plan.path1
    if plan.path2:
        rsa["path2"] = plan.path2
    operations: list[dict[str, Any]] = [
        {"campaignBudgetOperation": {"create": {"resourceName": budget, "name": f"{plan.name} - ngân sách"[:255],
                                                "amountMicros": str(plan.budget_micros), "deliveryMethod": "STANDARD",
                                                "explicitlyShared": False}}},
        {"campaignOperation": {"create": {"resourceName": campaign, "name": plan.name, "status": "PAUSED",
                                          "advertisingChannelType": "SEARCH", "campaignBudget": budget,
                                          "networkSettings": {"targetGoogleSearch": True, "targetSearchNetwork": False,
                                                              "targetContentNetwork": False,
                                                              "targetPartnerSearchNetwork": False}} | bidding}}]
    operations += [{"campaignCriterionOperation": {"create": {"campaign": campaign,
                                                              "location": {"geoTargetConstant": geo[code]}}}}
                   for code in plan.countries]
    operations += [{"campaignCriterionOperation": {"create": {"campaign": campaign,
                                                              "language": {"languageConstant": language[code]}}}}
                   for code in plan.languages]
    operations.append({"adGroupOperation": {"create": ad_group}})
    operations += [{"adGroupCriterionOperation": {"create": {"adGroup": group, "status": "ENABLED",
                                                             "keyword": {"text": item, "matchType": plan.match_type}}}}
                   for item in plan.keywords]
    operations.append({"adGroupAdOperation": {"create": {"adGroup": group, "status": "ENABLED",
                                                         "ad": {"finalUrls": [plan.final_url],
                                                                "responsiveSearchAd": rsa}}}})
    return operations


def budget_target(runtime: MarketingRuntime, session: AccessSession,
                  args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], int]:
    customer = runtime.customer(session, str(args.get("customer_id") or ""))
    campaign = runtime.campaign(session, customer, str(args.get("campaign_id") or ""))
    if campaign["budget_shared"]:
        raise ConnectorError(errors.INVALID_ARGUMENT, "chiến dịch dùng ngân sách chia sẻ với chiến dịch khác; đổi trong "
                                                      "Google Ads (Công cụ › Ngân sách chia sẻ)")
    if not campaign["budget_resource"]:
        raise ConnectorError(errors.INVALID_ARGUMENT, "chiến dịch không có ngân sách ngày để đổi")
    return customer, campaign, to_micros(float(args.get("daily_budget") or 0), str(customer.get("currency") or ""))


# --- YouTube: kế hoạch tải video ---


@dataclass
class UploadPlan:
    video_url: str
    meta: dict[str, Any]
    privacy: str
    publish_at: str | None


def upload_plan(args: dict[str, Any], now: float) -> UploadPlan:
    title = " ".join(str(args.get("title") or "").split())
    if not title or len(title) > MAX_TITLE_CHARS or "<" in title or ">" in title:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"title: 1–{MAX_TITLE_CHARS} ký tự, không có < hay >")
    description = str(args.get("description") or "")
    if len(description.encode("utf-8")) > MAX_DESCRIPTION_BYTES or "<" in description or ">" in description:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"description: tối đa {MAX_DESCRIPTION_BYTES} byte, không có < "
                                                      "hay >")
    privacy = str(args.get("privacy_status") or "")
    if privacy not in PRIVACY_STATUSES:
        raise ConnectorError(errors.INVALID_ARGUMENT, "privacy_status phải là " + ", ".join(PRIVACY_STATUSES))
    if not isinstance(args.get("made_for_kids"), bool):
        raise ConnectorError(errors.INVALID_ARGUMENT, "made_for_kids bắt buộc khai (true/false)")
    tags = [item.strip() for item in str(args.get("tags") or "").split(",") if item.strip()]
    if sum(len(item) + 1 for item in tags) > MAX_TAGS_CHARS or any("<" in item or ">" in item for item in tags):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"tags: tổng tối đa {MAX_TAGS_CHARS} ký tự")
    category = str(args.get("category_id") or "22").strip()
    if not CATEGORY_RE.match(category):
        raise ConnectorError(errors.INVALID_ARGUMENT, "category_id là id số của danh mục YouTube (22 = Mọi người và "
                                                      "blog)")
    publish_at: str | None = None
    raw = str(args.get("publish_at") or "").strip()
    if raw:
        if privacy != "private":
            raise ConnectorError(errors.INVALID_ARGUMENT, "publish_at (lịch công khai) chỉ đi với privacy_status "
                                                          "private: video riêng tư tới giờ hẹn thì tự công khai")
        try:
            when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            raise ConnectorError(errors.INVALID_ARGUMENT, "publish_at phải là thời điểm ISO 8601 có múi giờ, ví dụ "
                                                          "2026-11-01T09:00:00+07:00") from None
        if when.tzinfo is None or when.timestamp() <= now + 60:
            raise ConnectorError(errors.INVALID_ARGUMENT, "publish_at phải có múi giờ và ở tương lai")
        publish_at = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    snippet: dict[str, Any] = {"title": title, "description": description, "categoryId": category}
    if tags:
        snippet["tags"] = tags
    status: dict[str, Any] = {"privacyStatus": privacy, "selfDeclaredMadeForKids": bool(args["made_for_kids"]),
                              "containsSyntheticMedia": bool(args.get("contains_synthetic_media")),
                              "embeddable": True}
    if publish_at:
        status["publishAt"] = publish_at
    return UploadPlan(https_url(str(args.get("video_url") or ""), "video_url"), {"snippet": snippet, "status": status},
                      privacy, publish_at)


def upload_video(runtime: MarketingRuntime, token: str, plan: UploadPlan, fetched: FetchedFile) -> dict[str, Any]:
    """Upload resumable (YouTube Data API › Resumable uploads): mở phiên, đẩy từng đoạn; 308 = còn thiếu, `Range` cho
    biết YouTube đã nhận tới byte nào nên đoạn sau đi tiếp từ đó (không gửi lại cả file khi một đoạn bị cắt)."""
    started = runtime.youtube_upload.send("POST", "/videos", token,
                                          query={"uploadType": "resumable", "part": "snippet,status"},
                                          body=plan.meta, write=True, retry_safe=True,
                                          headers={"X-Upload-Content-Length": str(fetched.size),
                                                   "X-Upload-Content-Type": fetched.content_type})
    if started.status >= 400:
        raise google_error(started, write=False, service="YouTube")
    location = started.header("location") or ""
    parts = urllib.parse.urlsplit(location)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(UPLOAD_HOST_SUFFIX):
        raise ConnectorError(errors.PROVIDER_ERROR, "YouTube trả URL tải lên không thuộc googleapis.com")
    offset = 0
    for _ in range(MAX_UPLOAD_ROUNDS):
        end = min(offset + UPLOAD_CHUNK_BYTES, fetched.size) - 1
        chunk = fetched.read_range(offset, end)
        response = runtime.client.send(_put(location, chunk, offset, end, fetched))
        if response.status in (200, 201):
            body = response.json()
            return body if isinstance(body, dict) else {}
        if response.status != 308:
            raise google_error(response, write=end == fetched.size - 1, service="YouTube")
        received = re.match(r"bytes=0-(\d+)$", response.header("range") or "")
        offset = int(received[1]) + 1 if received else 0
    raise ConnectorError(errors.OUTCOME_UNKNOWN, "YouTube chưa nhận đủ file sau nhiều lượt; kiểm tra kênh trước khi tải "
                                                 "lại")


def _put(location: str, chunk: bytes, start: int, end: int, fetched: FetchedFile) -> HttpRequest:
    return HttpRequest("PUT", location, {"Content-Type": fetched.content_type, "Content-Length": str(len(chunk)),
                                         "Content-Range": f"bytes {start}-{end}/{fetched.size}"}, chunk,
                       write=True, retry_safe=True)


def video_view(item: dict[str, Any]) -> dict[str, Any]:
    snippet, stats, status = item.get("snippet") or {}, item.get("statistics") or {}, item.get("status") or {}
    video_id = str(item.get("id") or "")
    return {"video_id": video_id, "title": snippet.get("title"), "published_at": snippet.get("publishedAt"),
            "privacy_status": status.get("privacyStatus"), "publish_at": status.get("publishAt"),
            "made_for_kids": status.get("selfDeclaredMadeForKids", status.get("madeForKids")),
            "views": int_or_none(stats.get("viewCount")), "likes": int_or_none(stats.get("likeCount")),
            "comments": int_or_none(stats.get("commentCount")), "url": f"https://www.youtube.com/watch?v={video_id}"}


def channel_view(item: dict[str, Any]) -> dict[str, Any]:
    snippet, stats = item.get("snippet") or {}, item.get("statistics") or {}
    return {"channel_id": item.get("id"), "title": snippet.get("title"), "handle": snippet.get("customUrl"),
            "description": str(snippet.get("description") or "")[:500],
            "subscribers": int_or_none(stats.get("subscriberCount")), "views": int_or_none(stats.get("viewCount")),
            "videos": int_or_none(stats.get("videoCount")),
            "url": f"https://www.youtube.com/channel/{item.get('id')}"}


# --- Server ---


def build_connector(runtime: MarketingRuntime, token: str, *, return_url: str = DEFAULT_RETURN_URL,
                    fake: SimConsent | None = None, ledger: WriteLedger | None = None) -> ConnectorApp:
    def lister(product: str, collect: Callable[[str], list[dict[str, Any]]]) -> Callable[..., list[dict[str, Any]]]:
        def assets(session: AccessSession, kind: str | None) -> list[dict[str, Any]]:
            found = runtime.guarded(product, lambda current: {"items": collect(current.token or "")})(session)["items"]
            return [item for item in found if kind is None or item["kind"] == kind]

        return assets

    connector = ConnectorApp(name="cai-google-marketing", version="1.0.0", products=runtime.managers, token=token,
                             return_url=return_url, fake=fake, ledger=ledger, slug=SLUG,
                             assets={product: lister(product, collect)
                                     for product, collect in asset_collectors(runtime).items()})
    server = connector.server

    def read(ctx: Context, product: str, account: str, action: Callable[[AccessSession], dict[str, Any]]):
        return connector.read(ctx, product, account, runtime.guarded(product, action))

    def write(ctx: Context, product: str, account: str, tool: str, args: dict[str, Any],
              action: Callable[[AccessSession], dict[str, Any]]):
        return connector.write(ctx, product, account, tool, args, runtime.guarded(product, action, write=True))

    # ---------- Google Ads ----------

    @server.tool(name="google_ads_list_customers", description=(
        "Tài khoản Google Ads mà tài khoản Google đã kết nối thấy được: customer_id, tên, tiền tệ, múi giờ, trạng thái, "
        "có phải tài khoản người quản lý (MCC) không, tài khoản test, và login_customer_id khi đi qua người quản lý."),
        annotations=READ_ONLY)
    def google_ads_list_customers(ctx: Context, account: AccountArg = ""):
        return read(ctx, ADS, account, lambda session: {
            "customers": runtime.customers(session.token or "", session.key)})

    @server.tool(name="google_ads_campaigns", description=(
        "Chiến dịch của một tài khoản Google Ads: id, tên, trạng thái (ENABLED/PAUSED), loại kênh, chiến lược giá thầu, "
        "trạng thái phân phối và lý do, ngân sách ngày (đơn vị chính của tiền tệ), số quảng cáo đang bật và trạng thái "
        "duyệt, số liệu 30 ngày qua (hiển thị, nhấp, chi phí, chuyển đổi)."), annotations=READ_ONLY)
    def google_ads_campaigns(ctx: Context, customer_id: CustomerArg = "",
                             include_removed: Annotated[bool, Field(description="Gồm cả chiến dịch đã xóa")] = False,
                             account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            customer = runtime.customer(session, customer_id)
            currency = str(customer.get("currency") or "")
            where = "" if include_removed else " WHERE campaign.status != 'REMOVED'"
            rows, _ = runtime.search(session, customer, f"SELECT {CAMPAIGN_FIELDS} FROM campaign{where}")
            stats, _ = runtime.search(session, customer, f"SELECT campaign.id, {METRIC_FIELDS} FROM campaign WHERE "
                                                         "segments.date DURING LAST_30_DAYS")
            metrics = {str((row.get("campaign") or {}).get("id")): metrics_view(row.get("metrics") or {}, currency)
                       for row in stats}
            ads = runtime.ad_summary(session, customer)
            campaigns = []
            for row in rows:
                view = campaign_view(row, currency)
                view.pop("budget_resource", None)
                key = view["campaign_id"]
                view["ads"] = ads.get(key, {"ads": 0, "approved": 0, "under_review": 0, "disapproved": 0})
                view["last_30_days"] = metrics.get(key, metrics_view({}, currency))
                campaigns.append(view)
            return {"customer_id": customer["customer_id"], "currency": currency, "campaigns": campaigns}

        return read(ctx, ADS, account, action)

    @server.tool(name="google_ads_report", description=(
        "Báo cáo hiệu quả Google Ads theo cấp customer/campaign/ad_group trong khoảng ngày (theo múi giờ tài khoản): "
        "hiển thị, nhấp, chi phí và CPC trung bình (đơn vị chính của tiền tệ), CTR, chuyển đổi. by_day = tách theo ngày "
        "(tối đa 93 ngày); campaign_id lọc một chiến dịch."), annotations=READ_ONLY)
    def google_ads_report(ctx: Context, start_date: DateArg, end_date: DateArg,
                          level: Literal["customer", "campaign", "ad_group"] = "campaign",
                          customer_id: CustomerArg = "", campaign_id: Annotated[str, Field(max_length=20)] = "",
                          by_day: bool = False, account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            start, end = date_span(start_date, end_date, MAX_DAILY_DAYS if by_day else MAX_REPORT_DAYS)
            customer = runtime.customer(session, customer_id)
            currency = str(customer.get("currency") or "")
            resource, fields = REPORT_LEVELS[level]
            where = f"segments.date BETWEEN '{start.isoformat()}' AND '{end.isoformat()}'"
            if campaign_id.strip():
                if level == "customer":
                    raise ConnectorError(errors.INVALID_ARGUMENT, "campaign_id chỉ dùng với level campaign/ad_group")
                where += f" AND campaign.id = {numeric_id(campaign_id, 'campaign_id')}"
            day = ", segments.date" if by_day else ""
            rows, _ = runtime.search(session, customer, f"SELECT {fields}{day}, {METRIC_FIELDS} FROM {resource} WHERE "
                                                        f"{where}")
            out = []
            for row in rows:
                entry: dict[str, Any] = {}
                for key in ("customer", "campaign", "adGroup"):
                    if isinstance(row.get(key), dict):
                        entry[key] = {name: value for name, value in row[key].items() if name != "resourceName"}
                if by_day:
                    entry["date"] = (row.get("segments") or {}).get("date")
                entry["metrics"] = metrics_view(row.get("metrics") or {}, currency)
                out.append(entry)
            return {"customer_id": customer["customer_id"], "currency": currency, "level": level, "rows": out,
                    "truncated": len(rows) >= MAX_QUERY_ROWS,
                    "note": "chi phí theo đơn vị chính của tiền tệ tài khoản; ngày theo múi giờ tài khoản"}

        return read(ctx, ADS, account, action)

    @server.tool(name="google_ads_query", description=(
        "Chạy một câu GAQL chỉ đọc (SELECT … FROM … [WHERE …] [ORDER BY …] [LIMIT …]) trên một tài khoản Google Ads; trả "
        "dòng JSON như API (camelCase, tiền ở micros = 1/1 000 000 đơn vị chính), tối đa 1 000 dòng. Dùng khi tool khác "
        "không có số liệu cần."), annotations=READ_ONLY)
    def google_ads_query(ctx: Context, query: Annotated[str, Field(min_length=10, max_length=MAX_GAQL_CHARS)],
                         customer_id: CustomerArg = "",
                         max_rows: Annotated[int, Field(ge=1, le=MAX_QUERY_ROWS)] = 200, account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            text = readonly_gaql(query)
            customer = runtime.customer(session, customer_id)
            rows, field_mask = runtime.search(session, customer, text, max_rows=max_rows)
            return {"customer_id": customer["customer_id"], "currency": customer.get("currency"), "rows": rows,
                    "field_mask": field_mask, "row_count": len(rows), "truncated": len(rows) >= max_rows}

        return read(ctx, ADS, account, action)

    @server.tool(name="google_ads_create_search_campaign", description=(
        "Tạo một chiến dịch Search đầy đủ ở trạng thái TẠM DỪNG (không chi tiền cho tới khi bật bằng "
        "google_ads_set_status): ngân sách ngày (đơn vị chính của tiền tệ tài khoản), vị trí và ngôn ngữ, một nhóm quảng "
        "cáo, từ khóa và một quảng cáo tìm kiếm thích ứng; tất cả trong một lệnh nguyên tử (lỗi thì không tạo gì). "
        "headlines/descriptions/keywords là JSON mảng chuỗi. Chạy sau khi người duyệt."), annotations=PUBLISH)
    def google_ads_create_search_campaign(
            ctx: Context, name: Annotated[str, Field(min_length=1, max_length=255)],
            daily_budget: BudgetArg,
            final_url: Annotated[str, Field(min_length=10, max_length=2048, description="Trang đích https")],
            headlines: Annotated[str, Field(min_length=5, max_length=2000, description=(
                'JSON mảng 3–15 tiêu đề, mỗi tiêu đề ≤ 30 ký tự, ví dụ ["Hoa Tết giao trong ngày", …]'))],
            descriptions: Annotated[str, Field(min_length=5, max_length=1000, description=(
                "JSON mảng 2–4 mô tả, mỗi mô tả ≤ 90 ký tự"))],
            keywords: Annotated[str, Field(min_length=4, max_length=5000, description=(
                "JSON mảng 1–50 từ khóa (≤ 80 ký tự, ≤ 10 từ)"))],
            match_type: Literal[*MATCH_TYPES] = "PHRASE",
            bidding: Annotated[Literal[*BIDDING], Field(description=(
                "maximize_clicks (Google tự đặt giá thầu trong ngân sách) hoặc manual_cpc (cần cpc_bid)"))] =
            "maximize_clicks",
            cpc_bid: Annotated[float, Field(ge=0, description=(
                "manual_cpc: giá thầu tối đa mỗi nhấp; maximize_clicks: trần giá thầu (0 = không trần)"))] = 0,
            countries: Annotated[str, Field(max_length=200, description="Mã quốc gia ISO cách nhau dấu phẩy")] = "VN",
            languages: Annotated[str, Field(max_length=200, description="Mã ngôn ngữ cách nhau dấu phẩy")] = "vi",
            path1: Annotated[str, Field(max_length=MAX_PATH_CHARS)] = "",
            path2: Annotated[str, Field(max_length=MAX_PATH_CHARS)] = "",
            ad_group_name: Annotated[str, Field(max_length=255)] = "", customer_id: CustomerArg = "",
            account: AccountArg = ""):
        args = {"customer_id": customer_id, "name": name, "daily_budget": daily_budget, "final_url": final_url,
                "headlines": headlines, "descriptions": descriptions, "keywords": keywords, "match_type": match_type,
                "bidding": bidding, "cpc_bid": cpc_bid, "countries": countries, "languages": languages,
                "path1": path1, "path2": path2, "ad_group_name": ad_group_name}

        def action(session: AccessSession) -> dict[str, Any]:
            plan = campaign_plan(runtime, session, args)
            geo, language = runtime.targets(session, plan.customer, plan.countries, plan.languages)
            result = runtime.mutate(session, plan.customer, "googleAds:mutate",
                                    {"mutateOperations": campaign_operations(plan, geo, language)})
            names = [next(iter(item.values())).get("resourceName") for item in
                     result.get("mutateOperationResponses") or [] if isinstance(item, dict) and item]
            campaign = next((name for name in names if "/campaigns/" in str(name)), "")
            group = next((name for name in names if "/adGroups/" in str(name)), "")
            return {"customer_id": plan.customer["customer_id"], "campaign_id": last_part(campaign),
                    "ad_group_id": last_part(group), "status": "PAUSED", "daily_budget": plan.daily_budget,
                    "currency": plan.customer.get("currency"), "keywords": len(plan.keywords),
                    "note": REVIEW_NOTE + " " + PAUSED_NOTE}

        return write(ctx, ADS, account, "google_ads_create_search_campaign", args, action)

    @server.tool(name="google_ads_set_status", description=(
        "Bật (ENABLED) hoặc tạm dừng (PAUSED) một chiến dịch Google Ads. Bật là bắt đầu chi tiền theo ngân sách ngày; "
        "thẻ duyệt hiện khoản chi. Chạy sau khi người duyệt."), annotations=UPDATE_LIVE)
    def google_ads_set_status(ctx: Context, campaign_id: CampaignArg, status: Literal["ENABLED", "PAUSED"],
                              customer_id: CustomerArg = "", account: AccountArg = ""):
        args = {"customer_id": customer_id, "campaign_id": campaign_id, "status": status}

        def action(session: AccessSession) -> dict[str, Any]:
            customer = runtime.customer(session, customer_id)
            current = runtime.campaign(session, customer, campaign_id)
            resource = f"customers/{customer['customer_id']}/campaigns/{current['campaign_id']}"
            runtime.mutate(session, customer, "campaigns:mutate", {"operations": [
                {"update": {"resourceName": resource, "status": status}, "updateMask": "status"}]}, retry_safe=True)
            return {"customer_id": customer["customer_id"], "campaign_id": current["campaign_id"],
                    "name": current["name"], "status": status, "previous_status": current["status"]}

        return write(ctx, ADS, account, "google_ads_set_status", args, action)

    @server.tool(name="google_ads_update_budget", description=(
        "Đổi ngân sách ngày (đơn vị chính của tiền tệ tài khoản) của một chiến dịch Google Ads có ngân sách riêng (không "
        "chia sẻ). Chiến dịch đang chạy thì mức mới áp dụng ngay. Chạy sau khi người duyệt."), annotations=UPDATE_LIVE)
    def google_ads_update_budget(ctx: Context, campaign_id: CampaignArg, daily_budget: BudgetArg,
                                 customer_id: CustomerArg = "", account: AccountArg = ""):
        args = {"customer_id": customer_id, "campaign_id": campaign_id, "daily_budget": daily_budget}

        def action(session: AccessSession) -> dict[str, Any]:
            customer, current, micros = budget_target(runtime, session, args)
            runtime.mutate(session, customer, "campaignBudgets:mutate", {"operations": [
                {"update": {"resourceName": current["budget_resource"], "amountMicros": str(micros)},
                 "updateMask": "amount_micros"}]}, retry_safe=True)
            return {"customer_id": customer["customer_id"], "campaign_id": current["campaign_id"],
                    "name": current["name"], "daily_budget": micros / MICROS,
                    "previous_daily_budget": current["daily_budget"], "currency": customer.get("currency")}

        return write(ctx, ADS, account, "google_ads_update_budget", args, action)

    # ---------- Google Analytics ----------

    @server.tool(name="google_analytics_properties", description=(
        "Property GA4 mà tài khoản Google đã kết nối đọc được: property_id, tên, loại, tài khoản Analytics."),
        annotations=READ_ONLY)
    def google_analytics_properties(ctx: Context, account: AccountArg = ""):
        return read(ctx, ANALYTICS, account, lambda session: {"properties": runtime.properties(session.token or "")})

    @server.tool(name="google_analytics_report", description=(
        "Báo cáo GA4 (Data API runReport): metrics (1–10, ví dụ sessions,activeUsers,conversions,totalRevenue), "
        "dimensions (0–9, ví dụ date,sessionDefaultChannelGroup,pagePath,country,deviceCategory), khoảng ngày "
        "YYYY-MM-DD/today/yesterday/NdaysAgo. Trả dòng, tổng số dòng và quota còn lại của property. Tên hợp lệ ở "
        "google_analytics_metadata."), annotations=READ_ONLY)
    def google_analytics_report(ctx: Context, metrics: Annotated[str, Field(min_length=1, max_length=1000)],
                                start_date: Annotated[str, Field(max_length=12)] = "28daysAgo",
                                end_date: Annotated[str, Field(max_length=12)] = "yesterday",
                                dimensions: Annotated[str, Field(max_length=1000)] = "",
                                order_by: Annotated[str, Field(max_length=100, description=(
                                    "Tên metric hoặc dimension để sắp xếp (giảm dần); trống = metric đầu tiên"))] = "",
                                limit: Annotated[int, Field(ge=1, le=GA_MAX_ROWS)] = 100,
                                property_id: PropertyArg = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            mets = names(metrics, limit=GA_MAX_METRICS, label="metrics")
            dims = names(dimensions, limit=GA_MAX_DIMENSIONS, label="dimensions")
            if not mets:
                raise ConnectorError(errors.INVALID_ARGUMENT, "cần ít nhất một metric")
            body: dict[str, Any] = {"dateRanges": [{"startDate": ga_date(start_date, "start_date"),
                                                    "endDate": ga_date(end_date, "end_date")}],
                                    "dimensions": [{"name": item} for item in dims],
                                    "metrics": [{"name": item} for item in mets], "limit": limit,
                                    "returnPropertyQuota": True}
            key = order_by.strip() or mets[0]
            if key in mets:
                body["orderBys"] = [{"metric": {"metricName": key}, "desc": True}]
            elif key in dims:
                body["orderBys"] = [{"dimension": {"dimensionName": key}, "desc": True}]
            else:
                raise ConnectorError(errors.INVALID_ARGUMENT, "order_by phải là một trong metrics/dimensions đã chọn")
            prop = runtime.property(session, property_id)
            data = runtime.analytics_data.call("POST", f"/properties/{prop}:runReport", session.token or "", body=body)
            return {"property_id": prop, **report_rows(data)}

        return read(ctx, ANALYTICS, account, action)

    @server.tool(name="google_analytics_realtime", description=(
        "Số liệu GA4 thời gian thực (30 phút qua): mặc định activeUsers; dimensions ví dụ country, deviceCategory, "
        "unifiedScreenName, eventName."), annotations=READ_ONLY)
    def google_analytics_realtime(ctx: Context, metrics: Annotated[str, Field(max_length=500)] = "activeUsers",
                                  dimensions: Annotated[str, Field(max_length=500)] = "",
                                  limit: Annotated[int, Field(ge=1, le=1000)] = 50, property_id: PropertyArg = "",
                                  account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            mets = names(metrics or "activeUsers", limit=GA_MAX_METRICS, label="metrics") or ["activeUsers"]
            dims = names(dimensions, limit=GA_MAX_DIMENSIONS, label="dimensions")
            prop = runtime.property(session, property_id)
            data = runtime.analytics_data.call("POST", f"/properties/{prop}:runRealtimeReport", session.token or "",
                                               body={"dimensions": [{"name": item} for item in dims],
                                                     "metrics": [{"name": item} for item in mets], "limit": limit,
                                                     "returnPropertyQuota": True})
            return {"property_id": prop, **report_rows(data)}

        return read(ctx, ANALYTICS, account, action)

    @server.tool(name="google_analytics_metadata", description=(
        "Dimension và metric dùng được cho một property GA4 (tên API, tên hiển thị, nhóm), kể cả dimension/metric tùy "
        "chỉnh; search lọc theo chữ trong tên."), annotations=READ_ONLY)
    def google_analytics_metadata(ctx: Context, search: Annotated[str, Field(max_length=100)] = "",
                                  property_id: PropertyArg = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            prop = runtime.property(session, property_id)
            data = runtime.analytics_data.call("GET", f"/properties/{prop}/metadata", session.token or "")
            needle = search.strip().lower()

            def pick(items: Any) -> list[dict[str, Any]]:
                found = [{"api_name": item.get("apiName"), "ui_name": item.get("uiName"),
                          "category": item.get("category")} for item in items or [] if isinstance(item, dict)]
                return [item for item in found if not needle or needle in str(item["api_name"]).lower()
                        or needle in str(item["ui_name"]).lower()][:300]

            return {"property_id": prop, "dimensions": pick(data.get("dimensions")),
                    "metrics": pick(data.get("metrics"))}

        return read(ctx, ANALYTICS, account, action)

    # ---------- YouTube ----------

    @server.tool(name="youtube_channel", description=(
        "Kênh YouTube của tài khoản đã kết nối: id, tên, handle, mô tả, số người đăng ký, lượt xem, số video, link."),
        annotations=READ_ONLY)
    def youtube_channel(ctx: Context, account: AccountArg = ""):
        return read(ctx, YOUTUBE, account, lambda session: {
            "channel": channel_view(runtime.channel(session.token or ""))})

    @server.tool(name="youtube_videos", description=(
        "Video tải lên gần nhất của kênh, mới nhất trước: id, tiêu đề, ngày đăng, quyền riêng tư, lịch công khai, dành "
        "cho trẻ em, lượt xem, thích, bình luận, link. Trang sau: truyền next_page_token vào page_token."),
        annotations=READ_ONLY)
    def youtube_videos(ctx: Context, limit: Annotated[int, Field(ge=1, le=50)] = 20,
                       page_token: Annotated[str, Field(max_length=200)] = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            token = session.token or ""
            channel = runtime.channel(token)
            uploads = ((channel.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
            if not uploads:
                return {"videos": [], "next_page_token": None}
            listed = runtime.youtube.call("GET", "/playlistItems", token, query={
                "part": "contentDetails", "playlistId": uploads, "maxResults": limit,
                "pageToken": page_token.strip() or None})
            ids = [str((item.get("contentDetails") or {}).get("videoId") or "") for item in listed.get("items") or []]
            ids = [item for item in ids if item]
            videos: dict[str, dict[str, Any]] = {}
            if ids:
                data = runtime.youtube.call("GET", "/videos", token, query={"part": "snippet,statistics,status",
                                                                            "id": ",".join(ids)})
                videos = {str(item.get("id")): video_view(item) for item in data.get("items") or []}
            return {"videos": [videos[item] for item in ids if item in videos],
                    "next_page_token": listed.get("nextPageToken")}

        return read(ctx, YOUTUBE, account, action)

    @server.tool(name="youtube_upload_video", description=(
        "Tải một video lên kênh YouTube. video_url: link https tới file MP4/MOV/WebM (connector tải về rồi đẩy lên). "
        "privacy_status bắt buộc chọn (public/unlisted/private); made_for_kids bắt buộc khai (YouTube yêu cầu); "
        "contains_synthetic_media = true nếu video có người/cảnh thật được AI tạo hoặc chỉnh sửa trông như thật; "
        "publish_at (ISO 8601 có múi giờ) chỉ với private: tới giờ thì tự công khai. Chạy sau khi người duyệt."),
        annotations=PUBLISH)
    def youtube_upload_video(ctx: Context, video_url: Annotated[str, Field(min_length=10, max_length=2048)],
                             title: Annotated[str, Field(min_length=1, max_length=MAX_TITLE_CHARS)],
                             privacy_status: Literal[*PRIVACY_STATUSES],
                             made_for_kids: Annotated[bool, Field(description=(
                                 "Video dành cho trẻ em (luật COPPA của Mỹ, YouTube bắt buộc khai)"))],
                             description: Annotated[str, Field(max_length=MAX_DESCRIPTION_BYTES)] = "",
                             tags: Annotated[str, Field(max_length=MAX_TAGS_CHARS, description=(
                                 "Thẻ cách nhau dấu phẩy"))] = "",
                             category_id: Annotated[str, Field(max_length=3, description=(
                                 "Id danh mục YouTube (22 = Mọi người và blog, 26 = Hướng dẫn và phong cách)"))] = "22",
                             publish_at: Annotated[str, Field(max_length=40)] = "",
                             contains_synthetic_media: Annotated[bool, Field(description=(
                                 "Nội dung trông như thật do AI tạo/chỉnh sửa (YouTube gắn nhãn)"))] = False,
                             account: AccountArg = ""):
        args = {"video_url": video_url, "title": title, "privacy_status": privacy_status,
                "made_for_kids": made_for_kids, "description": description, "tags": tags, "category_id": category_id,
                "publish_at": publish_at, "contains_synthetic_media": contains_synthetic_media}

        def action(session: AccessSession) -> dict[str, Any]:
            plan = upload_plan(args, runtime.clock())
            fetched = runtime.fetcher.fetch(plan.video_url, allowed=VIDEO_TYPES)
            try:
                video = upload_video(runtime, session.token or "", plan, fetched)
            finally:
                fetched.close()
            view = video_view(video)
            return {"video_id": view["video_id"], "url": view["url"], "title": view["title"],
                    "privacy_status": plan.privacy, "publish_at": plan.publish_at,
                    "upload_status": (video.get("status") or {}).get("uploadStatus"),
                    "note": "YouTube cần vài phút xử lý trước khi video xem được."}

        return write(ctx, YOUTUBE, account, "youtube_upload_video", args, action)

    # ---------- Search Console ----------

    @server.tool(name="search_console_sites", description=(
        "Site Search Console của tài khoản đã kết nối: site_url (tiền tố URL hoặc sc-domain:) và mức quyền."),
        annotations=READ_ONLY)
    def search_console_sites(ctx: Context, account: AccountArg = ""):
        return read(ctx, SEARCH_CONSOLE, account, lambda session: {"sites": runtime.sites(session.token or "")})

    @server.tool(name="search_console_search_analytics", description=(
        "Hiệu quả trên Google Tìm kiếm của một site: nhấp, hiển thị, CTR, vị trí trung bình, theo dimensions "
        "(query, page, country, device, date, searchAppearance) trong khoảng ngày; lọc query_contains/page_contains. "
        "Số liệu trễ 2–3 ngày."), annotations=READ_ONLY)
    def search_console_search_analytics(ctx: Context, start_date: DateArg, end_date: DateArg,
                                        dimensions: Annotated[str, Field(max_length=200)] = "query",
                                        search_type: Literal[*SC_TYPES] = "web",
                                        query_contains: Annotated[str, Field(max_length=200)] = "",
                                        page_contains: Annotated[str, Field(max_length=500)] = "",
                                        row_limit: Annotated[int, Field(ge=1, le=SC_MAX_ROWS)] = 100,
                                        start_row: Annotated[int, Field(ge=0, le=100_000)] = 0,
                                        site_url: SiteArg = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            start, end = date_span(start_date, end_date, 490)
            dims = [item.strip() for item in dimensions.split(",") if item.strip()]
            if len(dims) > len(SC_DIMENSIONS) or any(item not in SC_DIMENSIONS for item in dims):
                raise ConnectorError(errors.INVALID_ARGUMENT, "dimensions là tập con của " + ", ".join(SC_DIMENSIONS))
            body: dict[str, Any] = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": dims,
                                    "type": search_type, "rowLimit": row_limit, "startRow": start_row}
            filters = [{"dimension": name, "operator": "contains", "expression": value.strip()}
                       for name, value in (("query", query_contains), ("page", page_contains)) if value.strip()]
            if filters:
                body["dimensionFilterGroups"] = [{"filters": filters}]
            site = runtime.site(session, site_url)
            data = runtime.search_console.call("POST", f"/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/"
                                                       "query", session.token or "", body=body)
            rows = [{**dict(zip(dims, row.get("keys") or [], strict=False)), "clicks": row.get("clicks"),
                     "impressions": row.get("impressions"), "ctr": row.get("ctr"), "position": row.get("position")}
                    for row in data.get("rows") or [] if isinstance(row, dict)]
            return {"site_url": site, "rows": rows, "aggregation": data.get("responseAggregationType")}

        return read(ctx, SEARCH_CONSOLE, account, action)

    @server.tool(name="search_console_sitemaps", description=(
        "Sitemap đã gửi của một site: đường dẫn, lần gửi/đọc gần nhất, đang chờ xử lý, số cảnh báo và lỗi, số URL."),
        annotations=READ_ONLY)
    def search_console_sitemaps(ctx: Context, site_url: SiteArg = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            site = runtime.site(session, site_url)
            data = runtime.search_console.call("GET", f"/sites/{urllib.parse.quote(site, safe='')}/sitemaps",
                                               session.token or "")
            return {"site_url": site, "sitemaps": [{
                "path": item.get("path"), "last_submitted": item.get("lastSubmitted"),
                "last_downloaded": item.get("lastDownloaded"), "pending": item.get("isPending"),
                "warnings": int_or_none(item.get("warnings")), "errors": int_or_none(item.get("errors")),
                "contents": [{"type": entry.get("type"), "submitted": int_or_none(entry.get("submitted"))}
                             for entry in item.get("contents") or []]}
                for item in data.get("sitemap") or [] if isinstance(item, dict)]}

        return read(ctx, SEARCH_CONSOLE, account, action)

    @server.tool(name="search_console_inspect_url", description=(
        "Kiểm tra một URL của site trên chỉ mục Google (URL Inspection): đã lập chỉ mục chưa, trạng thái phủ, lần thu "
        "thập gần nhất, URL chính tắc Google chọn, link mở trong Search Console."), annotations=READ_ONLY)
    def search_console_inspect_url(ctx: Context, url: Annotated[str, Field(min_length=8, max_length=2048)],
                                   site_url: SiteArg = "", account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            target = url.strip()
            if not target.startswith(("https://", "http://")):
                raise ConnectorError(errors.INVALID_ARGUMENT, "url phải là địa chỉ http(s) đầy đủ thuộc site")
            site = runtime.site(session, site_url)
            data = runtime.url_inspection.call("POST", "/urlInspection/index:inspect", session.token or "",
                                               body={"inspectionUrl": target, "siteUrl": site, "languageCode": "vi"})
            result = data.get("inspectionResult") or {}
            index = result.get("indexStatusResult") or {}
            return {"site_url": site, "url": target, "verdict": index.get("verdict"),
                    "coverage_state": index.get("coverageState"), "indexing_state": index.get("indexingState"),
                    "last_crawl_time": index.get("lastCrawlTime"), "google_canonical": index.get("googleCanonical"),
                    "user_canonical": index.get("userCanonical"), "link": result.get("inspectionResultLink")}

        return read(ctx, SEARCH_CONSOLE, account, action)

    connector.register_list_accounts("google_ads_list_accounts", ADS)
    connector.register_list_accounts("google_analytics_list_accounts", ANALYTICS)
    connector.register_list_accounts("youtube_list_accounts", YOUTUBE)
    connector.register_list_accounts("search_console_list_accounts", SEARCH_CONSOLE)
    register_previews(connector, runtime)
    return connector


def report_rows(data: dict[str, Any]) -> dict[str, Any]:
    dims = [str(item.get("name")) for item in data.get("dimensionHeaders") or []]
    mets = [str(item.get("name")) for item in data.get("metricHeaders") or []]
    rows = [{"dimensions": dict(zip(dims, (value.get("value") for value in row.get("dimensionValues") or []), strict=False)),
             "metrics": dict(zip(mets, (value.get("value") for value in row.get("metricValues") or []), strict=False))}
            for row in data.get("rows") or [] if isinstance(row, dict)]
    quota = data.get("propertyQuota") or {}
    return {"rows": rows, "row_count": data.get("rowCount", len(rows)),
            "quota_remaining": {name: (quota.get(key) or {}).get("remaining") for name, key in (
                ("tokens_per_day", "tokensPerDay"), ("tokens_per_hour", "tokensPerHour")) if quota.get(key)}}


# Trạng thái tài sản theo từ vựng chung của trang Kết nối (chữ thường, như Meta/TikTok): trạng thái tài khoản Google Ads
# và quyền của người dùng trên site Search Console.
ADS_ASSET_STATUS = {"ENABLED": "active", "CANCELED": "canceled", "SUSPENDED": "suspended", "CLOSED": "closed",
                    "UNAVAILABLE": "unavailable"}
SITE_ASSET_STATUS = {"siteOwner": "owner", "siteFullUser": "full_user", "siteRestrictedUser": "restricted_user",
                     "siteUnverifiedUser": "unverified"}


def asset_collectors(runtime: MarketingRuntime) -> dict[str, Callable[[str], list[dict[str, Any]]]]:
    """Tài sản của từng product (trang "Xem tài sản", lưu lúc kết nối): tài khoản quảng cáo (tài khoản người quản lý là
    loại riêng), property, kênh, site. cAI chỉ giữ field chuỗi id/name/kind/currency/timezone/status/url."""

    def ads(token: str) -> list[dict[str, Any]]:
        return [{"id": item["customer_id"], "kind": "google_ads_manager" if item.get("manager")
                 else "google_ads_customer", "name": item.get("name") or dashed(item["customer_id"]),
                 "currency": item.get("currency") or "", "timezone": item.get("time_zone") or "",
                 "status": ADS_ASSET_STATUS.get(str(item.get("status")), str(item.get("status") or "").lower())}
                for item in runtime.customers(token)]

    def analytics(token: str) -> list[dict[str, Any]]:
        return [{"id": item["property_id"], "kind": "ga4_property", "name": item.get("name") or "",
                 "url": f"https://analytics.google.com/analytics/web/#/p{item['property_id']}/reports/intelligenthome"}
                for item in runtime.properties(token)]

    def youtube(token: str) -> list[dict[str, Any]]:
        try:
            channel = channel_view(runtime.channel(token))
        except ConnectorError as error:
            if error.code == errors.NOT_FOUND:
                return []
            raise
        return [{"id": str(channel["channel_id"]), "kind": "youtube_channel", "name": channel.get("title") or "",
                 "url": channel["url"]}]

    def search_console(token: str) -> list[dict[str, Any]]:
        return [{"id": item["site_url"], "kind": "search_console_site", "name": item["site_url"],
                 "status": SITE_ASSET_STATUS.get(str(item.get("permission_level")), ""),
                 "url": "https://search.google.com/search-console?resource_id=" + urllib.parse.quote(
                     str(item["site_url"]), safe="")} for item in runtime.sites(token)]

    return {ADS: ads, ANALYTICS: analytics, YOUTUBE: youtube, SEARCH_CONSOLE: search_console}


# --- Bản xem trước cho thẻ duyệt ---


def register_previews(connector: ConnectorApp, runtime: MarketingRuntime) -> None:
    def account_name(customer: dict[str, Any]) -> str:
        return f"{customer.get('name') or ''} ({dashed(customer['customer_id'])})".strip()

    def create_campaign(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        plan = campaign_plan(runtime, session, args)
        currency = str(plan.customer.get("currency") or "")
        blocked: dict[str, Any] | None = None
        try:
            runtime.targets(session, plan.customer, plan.countries, plan.languages)
        except ConnectorError as error:
            blocked = {"code": error.code, "message": error.message}
        bidding = ("Tối đa hóa lượt nhấp" + (f" (trần {money_text(plan.cpc_bid_micros / MICROS, currency)}/nhấp)"
                                             if plan.cpc_bid_micros else "")
                   if plan.bidding == "maximize_clicks" else
                   f"CPC thủ công: {money_text((plan.cpc_bid_micros or 0) / MICROS, currency)}/nhấp")
        changes = [{"cell": "tài khoản quảng cáo", "before": "", "after": account_name(plan.customer)},
                   {"cell": "chiến dịch", "before": "", "after": plan.name},
                   {"cell": "trạng thái", "before": "", "after": "PAUSED (tạm dừng)"},
                   {"cell": "ngân sách ngày", "before": "", "after": money_text(plan.daily_budget, currency)},
                   {"cell": "giá thầu", "before": "", "after": bidding},
                   {"cell": "mạng", "before": "", "after": "Google Tìm kiếm (không Display)"},
                   {"cell": "vị trí", "before": "", "after": ", ".join(plan.countries)},
                   {"cell": "ngôn ngữ", "before": "", "after": ", ".join(plan.languages)},
                   {"cell": "nhóm quảng cáo", "before": "", "after": plan.ad_group_name},
                   {"cell": f"từ khóa ({plan.match_type})", "before": "", "after": "; ".join(plan.keywords)},
                   {"cell": "trang đích", "before": "", "after": plan.final_url}]
        if plan.path1:
            changes.append({"cell": "đường dẫn hiển thị", "before": "",
                            "after": "/".join(item for item in (plan.path1, plan.path2) if item)})
        changes += [{"cell": f"tiêu đề {index + 1}", "before": "", "after": item}
                    for index, item in enumerate(plan.headlines)]
        changes += [{"cell": f"mô tả {index + 1}", "before": "", "after": item}
                    for index, item in enumerate(plan.descriptions)]
        preview: dict[str, Any] = {
            "summary": "Tạo chiến dịch Google Ads tìm kiếm (tạm dừng)", "target": plan.customer["customer_id"],
            "name": account_name(plan.customer), "link": plan.final_url,
            "visibility": "Chưa chạy, chưa chi tiền: chiến dịch tạo ở trạng thái tạm dừng", "changes": changes,
            "spend": spend_block(plan.customer, daily=plan.daily_budget, note=PAUSED_NOTE),
            "warnings": [OVERDELIVERY_NOTE, REVIEW_NOTE]}
        if plan.customer.get("test_account"):
            preview["warnings"].append("Đây là tài khoản test của Google Ads: quảng cáo không hiển thị thật.")
        if blocked:
            preview["blocked"] = blocked
        return preview

    def set_status(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        customer = runtime.customer(session, str(args.get("customer_id") or ""))
        current = runtime.campaign(session, customer, str(args.get("campaign_id") or ""))
        status = str(args.get("status") or "")
        enable = status == "ENABLED"
        preview: dict[str, Any] = {
            "summary": "Bật chiến dịch Google Ads (bắt đầu chi tiền)" if enable else "Tạm dừng chiến dịch Google Ads",
            "target": current["campaign_id"], "name": current["name"],
            "visibility": "Quảng cáo hiện trên Google Tìm kiếm cho người tìm từ khóa đã chọn" if enable
            else "Quảng cáo ngừng hiển thị, ngừng chi tiền",
            "changes": [{"cell": "trạng thái", "before": str(current["status"] or ""), "after": status}],
            "warnings": []}
        if enable:
            preview["spend"] = spend_block(customer, daily=current["daily_budget"], note=(
                "Chi tối đa theo ngân sách ngày hiện tại" + (" (ngân sách chia sẻ với chiến dịch khác)"
                                                             if current["budget_shared"] else "")))
            preview["warnings"].append(OVERDELIVERY_NOTE)
            ads = runtime.ad_summary(session, customer, current["campaign_id"]).get(current["campaign_id"]) or {}
            if not ads.get("ads"):
                preview["warnings"].append("Chiến dịch chưa có quảng cáo nào đang bật: bật lên cũng không có gì để chạy.")
            elif ads.get("disapproved") == ads.get("ads"):
                preview["warnings"].append("Mọi quảng cáo của chiến dịch đều bị Google từ chối: sửa trong Google Ads "
                                           "trước khi bật.")
            elif ads.get("under_review"):
                preview["warnings"].append(f"{ads['under_review']} quảng cáo đang chờ Google duyệt; chỉ hiển thị sau "
                                           "khi được duyệt.")
        return preview

    def update_budget(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        customer, current, micros = budget_target(runtime, session, args)
        currency = str(customer.get("currency") or "")
        after = micros / MICROS
        return {"summary": "Đổi ngân sách ngày chiến dịch Google Ads", "target": current["campaign_id"],
                "name": current["name"], "visibility": "Không đổi người xem; đổi mức chi",
                "changes": [{"cell": "ngân sách ngày", "before": money_text(current["daily_budget"], currency),
                             "after": money_text(after, currency)}],
                "spend": spend_block(customer, daily=after, note="Mức chi sau khi đổi"),
                "warnings": [OVERDELIVERY_NOTE] + (["Chiến dịch đang chạy: mức chi mới áp dụng ngay."]
                                                   if current["status"] == "ENABLED" else [])}

    def upload(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        plan = upload_plan(args, runtime.clock())
        channel = channel_view(runtime.channel(session.token or ""))
        name = str(channel.get("title") or session.label) + (f" ({channel['handle']})" if channel.get("handle") else "")
        status = plan.meta["status"]
        visibility = PRIVACY_LABELS[plan.privacy]
        if plan.publish_at:
            visibility += f"; tự công khai lúc {plan.publish_at} (UTC)"
        changes = [{"cell": "kênh", "before": "", "after": name},
                   {"cell": "tiêu đề", "before": "", "after": plan.meta["snippet"]["title"]},
                   {"cell": "mô tả", "before": "", "after": plan.meta["snippet"]["description"]},
                   {"cell": "video", "before": "", "after": plan.video_url},
                   {"cell": "quyền riêng tư", "before": "", "after": PRIVACY_LABELS[plan.privacy]},
                   {"cell": "dành cho trẻ em", "before": "", "after": "có" if status["selfDeclaredMadeForKids"]
                    else "không"},
                   {"cell": "nội dung tổng hợp/AI", "before": "", "after": "có" if status["containsSyntheticMedia"]
                    else "không"}]
        if plan.publish_at:
            changes.append({"cell": "lịch công khai", "before": "", "after": plan.publish_at})
        if plan.meta["snippet"].get("tags"):
            changes.append({"cell": "thẻ", "before": "", "after": ", ".join(plan.meta["snippet"]["tags"])})
        warnings = [YOUTUBE_QUOTA_NOTE]
        if status["selfDeclaredMadeForKids"]:
            warnings.append(KIDS_NOTE)
        return {"summary": f"Tải video lên YouTube {name}", "target": str(channel.get("channel_id") or ""),
                "name": name, "link": plan.video_url, "visibility": visibility, "changes": changes,
                "warnings": warnings}

    connector.register_preview("google_ads_preview_write", {
        "google_ads_create_search_campaign": (ADS, create_campaign), "google_ads_set_status": (ADS, set_status),
        "google_ads_update_budget": (ADS, update_budget)})
    connector.register_preview("youtube_preview_write", {"youtube_upload_video": (YOUTUBE, upload)})


# --- Dựng runtime ---


class NotConfiguredProvider:
    """Server chưa có OAuth client (owner chưa điền secret): đăng nhập trả lỗi rõ ràng thay vì server không chạy."""

    revoke_on_replace = False

    def __init__(self, title: str) -> None:
        self.title = title

    def authorization_url(self, **_: Any) -> str:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình OAuth client cho {self.title} trên server "
                                                 f"({CLIENT_ID_ENV})")

    def exchange(self, **_: Any) -> Any:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình OAuth client cho {self.title}")

    def refresh(self, credentials: dict[str, Any]) -> Any:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình OAuth client cho {self.title}")

    def revoke(self, credentials: dict[str, Any]) -> bool:
        return False


def still_used_in(vault: TokenVault) -> Callable[[str, str], bool]:
    """Người dùng Google (`subject` = email) còn tài khoản cAI nào khác trên server (mọi product, mọi org) với refresh
    token khác không: còn thì không gọi `/revoke` khi ngắt (Spec 134 §2). Ngắt chạy trước khi xóa bản ghi nên bản ghi
    đang ngắt (cùng refresh token) bị bỏ qua."""

    def still_used(subject: str, refresh: str) -> bool:
        for product in PRODUCTS:
            for key in vault.keys(f"{product}/"):
                if "/a/" not in key:
                    continue
                credentials = (vault.get(key) or {}).get("credentials") or {}
                if credentials.get("subject") == subject and credentials.get("refresh_token") != refresh:
                    return True
        return False

    return still_used


def make_runtime(app: GoogleApp, client: ProviderClient, vault: TokenVault, *, fetcher: Any,
                 sealer: StateSealer | None = None, clock: Callable[[], float] = time.time) -> MarketingRuntime:
    sealer = sealer or StateSealer()
    # Tài sản lúc kết nối dùng runtime (danh sách tài khoản quảng cáo…), mà runtime cần manager: nối sau khi dựng.
    collectors: dict[str, Callable[[str], list[dict[str, Any]]]] = {}
    still_used = still_used_in(vault)
    managers: dict[str, AccountManager] = {}
    for product, config in PRODUCTS.items():
        provider: Any = (MarketingOAuthProvider(app, client, config, still_used=still_used, clock=clock,
                                                assets=lambda token, product=product: collectors[product](token))
                         if app.client_id else NotConfiguredProvider(config.title))
        managers[product] = AccountManager(config, provider, vault, sealer, clock=clock)
    runtime = MarketingRuntime(app, client, managers, fetcher, clock=clock)
    collectors.update(asset_collectors(runtime))
    return runtime


@dataclass
class FakeGoogleMarketing:
    """Server chế độ fake trong thread (test, E2E): simulator + runtime + server thật."""

    sim: Any
    runtime: MarketingRuntime
    running: ThreadedServer

    @property
    def url(self) -> str:
        return self.running.url

    @property
    def origin(self) -> str:
        return self.running.origin

    @property
    def token(self) -> str:
        return self.running.token

    def stop(self) -> None:
        self.running.stop()


def fake_parts(*, clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = lambda seconds: None,
               origin: str = f"http://127.0.0.1:{DEFAULT_PORT}",
               project_access: str = "explorer") -> tuple[Any, MarketingRuntime]:
    from connector_kit.fetch import FakeMediaFetcher
    from google_marketing_sim import FAKE_CLIENT_ID, FAKE_CLIENT_SECRET, GoogleMarketingSim

    sim = GoogleMarketingSim(clock=clock, project_access=project_access)
    client = provider_client(sim, sleep=sleep, jitter=lambda: 0.0)
    app = GoogleApp(FAKE_CLIENT_ID, FAKE_CLIENT_SECRET, f"{origin}/oauth/{SLUG}/callback",
                    authorize_url=f"{origin}/oauth/fake-consent")
    runtime = make_runtime(app, client, MemoryVault(), fetcher=FakeMediaFetcher(), clock=clock)
    return sim, runtime


def set_fake_origin(runtime: MarketingRuntime, origin: str) -> None:
    for manager in runtime.managers.values():
        provider = manager.provider
        if isinstance(provider, MarketingOAuthProvider):
            config = provider.config
            provider.config = type(config)(**{**config.__dict__, "authorize_url": f"{origin}/oauth/fake-consent",
                                              "redirect_uri": f"{origin}/oauth/{SLUG}/callback"})


def start_fake(*, token: str = "google-marketing-test-token", port: int = 0, return_url: str = DEFAULT_RETURN_URL,
               ledger: WriteLedger | None = None, **kwargs: Any) -> FakeGoogleMarketing:
    sim, runtime = fake_parts(**kwargs)
    connector = build_connector(runtime, token, return_url=return_url, fake=SimConsent(sim),
                                ledger=ledger or MemoryLedger())
    running = ThreadedServer(connector, port=port, on_started=lambda origin: set_fake_origin(runtime, origin)).start()
    return FakeGoogleMarketing(sim, runtime, running)


def _repo_path(raw: str, default: Path) -> Path:
    path = Path(raw) if raw else default
    return path if path.is_absolute() else REPO_ROOT / path


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="MCP server Google Ads, Analytics, YouTube, Search Console cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--fake", action="store_true", help=f"(hoặc {FAKE_ENV}=1) Google giả + OAuth giả, không gọi "
                                                            "Google")
    parser.add_argument("--env-file", help=f"file env riêng (mặc định {ENV_FILE_ENV} hoặc "
                                           ".local/mcp_google_marketing/server.env)")
    args = parser.parse_args()
    check_bind_host(args.host)
    env_file = args.env_file or os.environ.get(ENV_FILE_ENV, "").strip()
    env_path = _repo_path(env_file, DEFAULT_ENV_FILE)
    if env_file and not env_path.is_file():
        raise SystemExit(f"không có file env {env_path}")
    if env_path.is_file():
        print(f"[mcp-google-marketing] đọc {len(load_env_file(env_path))} biến từ {env_path.name}", file=sys.stderr)
    token = required_env(SHARED_TOKEN_ENV, "Token chia sẻ giữa cAI và server (auth_ref của mục google-ads, "
                                           "google-analytics, youtube, search-console).")
    fake = args.fake or flag(FAKE_ENV)
    check_runtime(fake=fake)
    return_url = os.environ.get(RETURN_URL_ENV, "").strip() or DEFAULT_RETURN_URL
    if fake:
        sim, runtime = fake_parts(sleep=time.sleep, origin=f"http://127.0.0.1:{args.port}")
        connector = build_connector(runtime, token, return_url=return_url, fake=SimConsent(sim), ledger=MemoryLedger())
        print("[mcp-google-marketing] chế độ fake: Google giả + OAuth giả, không gọi Google", file=sys.stderr)
    else:
        env = os.environ
        app = GoogleApp(env.get(CLIENT_ID_ENV, "").strip(), env.get(CLIENT_SECRET_ENV, "").strip(),
                        env.get(REDIRECT_URI_ENV, "").strip() or DEFAULT_REDIRECT_URI)
        if bool(app.client_id) != bool(app.client_secret):
            raise SystemExit(f"cần đủ cặp {CLIENT_ID_ENV}/{CLIENT_SECRET_ENV}")
        if not app.client_id:
            print(f"[mcp-google-marketing] chưa có OAuth client ({CLIENT_ID_ENV}): kết nối sẽ báo chưa cấu hình",
                  file=sys.stderr)
        vault = vault_from_env("google-marketing", file_env=ACCOUNTS_FILE_ENV, key_env=STORE_KEY_ENV,
                               default_file=DEFAULT_ACCOUNTS_FILE, repo_root=REPO_ROOT)
        max_mb = int(env.get(MAX_VIDEO_MB_ENV, "").strip() or DEFAULT_MAX_VIDEO_MB)
        fetcher = SafeFetcher(max_bytes=max_mb * 1024 * 1024, total_timeout=FETCH_SECONDS)
        runtime = make_runtime(app, provider_client(), vault, fetcher=fetcher, sealer=sealer_from_env())
        connector = build_connector(runtime, token, return_url=return_url, ledger=ledger_from_env())
        print(f"[mcp-google-marketing] trang trả về: {return_url}", file=sys.stderr)
    uvicorn.run(connector.asgi(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
