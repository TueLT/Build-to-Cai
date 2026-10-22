"""Google giả cho connector Google marketing (chế độ fake, test; Spec 134 §6): không gọi Google.

Chạy đúng adapter OAuth + code tool thật của `server.py`; chỉ transport đổi sang simulator này. Dữ liệu tổng hợp:

- Danh tính Google: `lan@hoamai.example` (chủ shop: tài khoản Google Ads VND, property GA4, kênh YouTube, hai site
  Search Console) và `minhanh@agency.example` (tài khoản người quản lý Google Ads quản một tài khoản con USD).
- Token endpoint như Google: id_token có email, scope đã cấp cách nhau dấu cách, không trả lại refresh token khi làm mới.
  **Thu hồi** một token gỡ mọi token của người dùng đó cho client (mọi product), như giả định của Spec 134 §2.
- Google Ads v26: `listAccessibleCustomers`, GAQL qua `googleAds:search` (bộ phân tích GAQL nhỏ: SELECT/FROM/WHERE với
  `=`, `!=`, `IN`, `<=`, `>=`, `BETWEEN`, `DURING`, `LIKE`; ORDER BY bỏ qua; LIMIT), `googleAds:mutate` nguyên tử với
  tên tạm âm, `campaigns:mutate`, `campaignBudgets:mutate`; lỗi `GoogleAdsFailure`. `login-customer-id` phải là người
  quản lý khi gọi tài khoản con; `project_access = "test"` → `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`.
- GA4 Admin/Data API, YouTube Data API (upload resumable theo `Content-Range`, trả 308 khi chưa đủ), Search Console API.
- Mọi lời gọi kiểm Bearer token và scope; thiếu scope → 403 `ACCESS_TOKEN_SCOPE_INSUFFICIENT`.
"""

import base64
import itertools
import json
import re
import time
import urllib.parse
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from connector_kit.http import HttpRequest, HttpResponse
from connector_kit.simulator import Fault, SimIdentity, SimResponse, SimulatedApi, route

FAKE_CLIENT_ID = "sim-marketing.apps.googleusercontent.com"
FAKE_CLIENT_SECRET = "fake-google-marketing-secret"
OWNER_EMAIL = "lan@hoamai.example"
AGENCY_EMAIL = "minhanh@agency.example"
SHOP_CUSTOMER = "1234567890"
MANAGER_CUSTOMER = "9876543210"
CLIENT_CUSTOMER = "5551234567"
SEED_CAMPAIGN = "20000000001"
SEED_BUDGET = "30000000001"
SEED_AD_GROUP = "40000000001"
PROPERTY = "300001"
CHANNEL = "UCsimHoaMaiShop00000001"
SITE_DOMAIN = "sc-domain:hoamai.vn"
SITE_URL = "https://hoamai.vn/"
ADS = "google-ads"
ANALYTICS = "google-analytics"
YOUTUBE = "youtube"
SEARCH_CONSOLE = "search-console"

_AUTH = "https://www.googleapis.com/auth/"
SCOPE_FOR = {ADS: _AUTH + "adwords", ANALYTICS: _AUTH + "analytics.readonly", YOUTUBE: _AUTH + "youtube.readonly",
             SEARCH_CONSOLE: _AUTH + "webmasters.readonly"}
YOUTUBE_UPLOAD = _AUTH + "youtube.upload"
GEO = {"VN": "2704", "US": "2840", "TH": "2764"}
LANGUAGES = {"vi": "1040", "en": "1000", "th": "1044"}
UPLOAD_ORIGIN = "https://www.googleapis.com"


def _unsigned_jwt(claims: dict[str, Any]) -> str:
    def part(value: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode("utf-8")).rstrip(b"=").decode("ascii")

    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."


def google_error(status: int, message: str, *, reason: str = "", rpc: str = "") -> SimResponse:
    error: dict[str, Any] = {"code": status, "message": message, "status": rpc or {
        400: "INVALID_ARGUMENT", 401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED", 404: "NOT_FOUND",
        429: "RESOURCE_EXHAUSTED"}.get(status, "UNKNOWN")}
    if reason:
        error["errors"] = [{"message": message, "domain": "global", "reason": reason}]
    return SimResponse(status, {"error": error})


def ads_error(status: int, kind: str, code: str, message: str) -> SimResponse:
    return SimResponse(status, {"error": {
        "code": status, "message": "Request contains an invalid argument." if status == 400 else message,
        "status": {400: "INVALID_ARGUMENT", 401: "UNAUTHENTICATED", 403: "PERMISSION_DENIED"}.get(status, "UNKNOWN"),
        "details": [{"@type": "type.googleapis.com/google.ads.googleads.v26.errors.GoogleAdsFailure",
                     "errors": [{"errorCode": {kind: code}, "message": message}],
                     "requestId": "sim-request-0001"}]}}, headers={"request-id": "sim-request-0001"})


def camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


# --- GAQL tối thiểu ---


GAQL_RE = re.compile(r"^\s*SELECT\s+(?P<fields>.+?)\s+FROM\s+(?P<resource>[a-z_]+)(?:\s+WHERE\s+(?P<where>.+?))?"
                     r"(?:\s+ORDER\s+BY\s+(?P<order>.+?))?(?:\s+LIMIT\s+(?P<limit>\d+))?"
                     r"(?:\s+PARAMETERS\s+.+)?\s*$", re.IGNORECASE | re.DOTALL)
COND_RE = re.compile(r"^(?P<field>[a-z_.]+)\s*(?P<op>=|!=|<=|>=|<|>|IN|NOT IN|LIKE|BETWEEN|DURING)\s*(?P<value>.+)$",
                     re.IGNORECASE | re.DOTALL)


class GaqlError(ValueError):
    pass


def _literal(raw: str) -> Any:
    raw = raw.strip()
    if raw[:1] in ("'", '"') and raw[-1:] == raw[:1]:
        return raw[1:-1]
    return raw


def parse_gaql(query: str) -> dict[str, Any]:
    match = GAQL_RE.match(query or "")
    if not match:
        raise GaqlError("Error in query: unexpected input.")
    fields = [item.strip() for item in match["fields"].split(",") if item.strip()]
    conditions = []
    if match["where"]:
        parts: list[str] = []
        for part in re.split(r"\s+AND\s+(?![^()]*\))(?=(?:[^']*'[^']*')*[^']*$)", match["where"], flags=re.IGNORECASE):
            # `x BETWEEN a AND b`: phần AND của BETWEEN không phải nối điều kiện.
            if parts and re.search(r"\bBETWEEN\s+\S+$", parts[-1], re.IGNORECASE):
                parts[-1] += " AND " + part
            else:
                parts.append(part)
        for part in parts:
            cond = COND_RE.match(part.strip())
            if not cond:
                raise GaqlError(f"Error in WHERE clause: invalid condition '{part.strip()[:60]}'.")
            conditions.append((cond["field"], cond["op"].upper(), cond["value"].strip()))
    return {"fields": fields, "resource": match["resource"].lower(), "conditions": conditions,
            "limit": int(match["limit"]) if match["limit"] else None}


def _get(row: dict[str, Any], path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _date_range(op: str, raw: str, today: date) -> tuple[date, date]:
    if op == "DURING":
        name = raw.strip().upper()
        days = {"LAST_7_DAYS": 7, "LAST_14_DAYS": 14, "LAST_30_DAYS": 30}.get(name)
        if name == "TODAY":
            return today, today
        if name == "YESTERDAY":
            return today - timedelta(days=1), today - timedelta(days=1)
        if days is None:
            raise GaqlError(f"Unsupported date range {name}.")
        return today - timedelta(days=days), today - timedelta(days=1)
    parts = re.split(r"\s+AND\s+", raw, flags=re.IGNORECASE)
    if len(parts) != 2:
        raise GaqlError("BETWEEN needs two dates.")
    return date.fromisoformat(_literal(parts[0])), date.fromisoformat(_literal(parts[1]))


def _matches(row: dict[str, Any], field: str, op: str, raw: str) -> bool:
    value = _get(row, field)
    text = "" if value is None else str(value)
    if op in ("IN", "NOT IN"):
        items = {_literal(item) for item in raw.strip().strip("()").split(",") if item.strip()}
        return (text in items) == (op == "IN")
    if op == "LIKE":
        pattern = "^" + re.escape(_literal(raw)).replace("%", ".*") + "$"
        return re.match(pattern, text, re.IGNORECASE) is not None
    literal = _literal(raw)
    if op in ("=", "!="):
        same = text.lower() == str(literal).lower()
        return same if op == "=" else not same
    try:
        left, right = float(text), float(literal)
    except ValueError:
        left, right = text, str(literal)  # type: ignore[assignment]
    return {"<": left < right, ">": left > right, "<=": left <= right, ">=": left >= right}[op]


def _shape(row: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    """Dòng REST của Google Ads: object lồng nhau camelCase, chỉ field được SELECT (cộng `resourceName`)."""
    out: dict[str, Any] = {}
    for path in fields:
        value = _get(row, path)
        if value is None:
            continue
        parts = path.split(".")
        target = out
        for part in parts[:-1]:
            target = target.setdefault(camel(part), {})
        target[camel(parts[-1])] = str(value) if isinstance(value, int) and not isinstance(value, bool) else value
    for resource in ("customer", "customer_client", "campaign", "campaign_budget", "ad_group", "ad_group_ad",
                     "ad_group_criterion", "geo_target_constant", "language_constant"):
        if camel(resource) in out and isinstance(row.get(resource), dict) and row[resource].get("resource_name"):
            out[camel(resource)]["resourceName"] = row[resource]["resource_name"]
    return out


def _field_mask(fields: list[str]) -> str:
    return ",".join(".".join(camel(part) for part in path.split(".")) for path in fields)


class GoogleMarketingSim(SimulatedApi):
    def __init__(self, *, clock: Callable[[], float] = time.time, project_access: str = "explorer") -> None:
        super().__init__([SimIdentity("owner", OWNER_EMAIL, OWNER_EMAIL),
                          SimIdentity("agency", AGENCY_EMAIL, AGENCY_EMAIL)], clock=clock)
        self.project_access = project_access
        self._headers: dict[str, str] = {}
        self._ids = itertools.count(1)
        self.uploads_left = 100
        self.customers: dict[str, dict[str, Any]] = {
            SHOP_CUSTOMER: {"id": int(SHOP_CUSTOMER), "descriptive_name": "Hoa Mai Ads", "currency_code": "VND",
                            "time_zone": "Asia/Ho_Chi_Minh", "manager": False, "test_account": False,
                            "status": "ENABLED", "owners": {"owner"}, "parent": None},
            MANAGER_CUSTOMER: {"id": int(MANAGER_CUSTOMER), "descriptive_name": "Minh Anh Agency (MCC)",
                               "currency_code": "VND", "time_zone": "Asia/Ho_Chi_Minh", "manager": True,
                               "test_account": False, "status": "ENABLED", "owners": {"agency"}, "parent": None},
            CLIENT_CUSTOMER: {"id": int(CLIENT_CUSTOMER), "descriptive_name": "Minh Anh Bakery Global",
                              "currency_code": "USD", "time_zone": "Asia/Ho_Chi_Minh", "manager": False,
                              "test_account": False, "status": "ENABLED", "owners": set(),
                              "parent": MANAGER_CUSTOMER},
        }
        self.budgets: dict[str, dict[str, Any]] = {}
        self.campaigns: dict[str, dict[str, Any]] = {}
        self.ad_groups: dict[str, dict[str, Any]] = {}
        self.criteria: list[dict[str, Any]] = []
        self.ads: list[dict[str, Any]] = []
        self.mutations: list[dict[str, Any]] = []
        self.videos: list[dict[str, Any]] = []
        self.sessions: dict[str, dict[str, Any]] = {}
        self._seed()

    # --- Dữ liệu ---

    def _next(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids):010d}"

    def today(self) -> date:
        return datetime.fromtimestamp(self.clock(), tz=timezone.utc).date()

    def _seed(self) -> None:
        self.budgets[SEED_BUDGET] = {"customer": SHOP_CUSTOMER, "id": int(SEED_BUDGET), "name": "Ngân sách hoa Tết",
                                     "amount_micros": 200_000 * 1_000_000, "explicitly_shared": False,
                                     "delivery_method": "STANDARD"}
        self.campaigns[SEED_CAMPAIGN] = {"customer": SHOP_CUSTOMER, "id": int(SEED_CAMPAIGN),
                                         "name": "Hoa Tết - tìm kiếm", "status": "PAUSED",
                                         "advertising_channel_type": "SEARCH", "bidding_strategy_type": "TARGET_SPEND",
                                         "budget": SEED_BUDGET, "serving_status": "SERVING",
                                         "primary_status": "PAUSED", "daily": (1200, 85, 170_000 * 1_000_000, 4.0)}
        self.ad_groups[SEED_AD_GROUP] = {"customer": SHOP_CUSTOMER, "id": int(SEED_AD_GROUP), "name": "Hoa Tết",
                                         "status": "ENABLED", "campaign": SEED_CAMPAIGN, "cpc_bid_micros": None}
        self.ads.append({"ad_group": self.resource(SHOP_CUSTOMER, "adGroups", SEED_AD_GROUP), "id": 50000000001,
                         "status": "ENABLED", "approval_status": "APPROVED", "review_status": "REVIEWED",
                         "ad": {"finalUrls": [SITE_URL + "hoa-tet"]}})
        for title, views, age in (("Cách giữ hoa tươi lâu", 3200, 3), ("Bó hoa 20/10 giao trong ngày", 980, 1)):
            self.videos.append({"id": self._next("simvid"), "channel": CHANNEL, "title": title, "views": views,
                                "published": (self.today() - timedelta(days=age)).isoformat() + "T02:00:00Z",
                                "privacy": "public", "made_for_kids": False})

    def resource(self, customer: str, kind: str, item_id: str) -> str:
        return f"customers/{customer}/{kind}/{item_id}"

    # --- Định tuyến, xác thực ---

    def identity_list(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]:
        return super().identity_list(product, login_hint)

    def __call__(self, request: HttpRequest, timeout: float) -> HttpResponse:
        with self.lock:
            self._headers = {key.lower(): value for key, value in request.headers.items()}
            return super().__call__(request, timeout)

    def rate_limited_response(self, request: HttpRequest, fault: Fault) -> HttpResponse:
        headers = {"retry-after": str(fault.retry_after)} if fault.retry_after is not None else {}
        body = {"error": {"code": 429, "message": "Too many requests (simulated).", "status": "RESOURCE_EXHAUSTED"}}
        return HttpResponse(429, headers, json.dumps(body).encode("utf-8"))

    def _bearer(self, product: str, *, scope: str | None = None) -> tuple[str | None, SimResponse | None]:
        header = self._headers.get("authorization", "")
        info = self.token_info(header.removeprefix("Bearer ").strip()) if header.startswith("Bearer ") else None
        if info is None:
            return None, google_error(401, "Request had invalid authentication credentials.")
        needed = scope or SCOPE_FOR[product]
        if needed not in info.scopes:
            return None, SimResponse(403, {"error": {
                "code": 403, "message": "Request had insufficient authentication scopes.", "status": "PERMISSION_DENIED",
                "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo",
                             "reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}]}})
        return info.identity_id, None

    # --- OAuth ---

    @route("POST", r"/token")
    def token(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        form = body if isinstance(body, dict) else {}
        if form.get("client_id") != FAKE_CLIENT_ID or form.get("client_secret") != FAKE_CLIENT_SECRET:
            return SimResponse(401, {"error": "invalid_client", "error_description": "The OAuth client was not found."})
        if form.get("grant_type") == "authorization_code":
            taken = self.take_code(form.get("code", ""))
            if taken is None:
                return SimResponse(400, {"error": "invalid_grant", "error_description": "Bad Request"})
            product, identity, scopes = taken
            access, refresh = self.mint(product, identity, scopes)
            return SimResponse(200, {"access_token": access, "refresh_token": refresh, "expires_in": 3599,
                                     "token_type": "Bearer", "scope": " ".join(scopes),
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
        token = (body or {}).get("token", "") if isinstance(body, dict) else ""
        info = self.refreshes.get(token) or self.access.get(token)
        if info is None:
            return SimResponse(400, {"error": "invalid_token", "error_description": "Token expired or revoked"})
        # Google gỡ quyền của người dùng cho cả client: mọi token của danh tính này hết dùng được, ở mọi product.
        for store in (self.access, self.refreshes):
            for key in [key for key, value in store.items() if value.identity_id == info.identity_id]:
                self.revoke_token(key)
        return SimResponse(200, {})

    # --- Google Ads ---

    def _ads_access(self, customer: str) -> tuple[str | None, SimResponse | None]:
        identity, failure = self._bearer(ADS)
        if failure:
            return None, failure
        found = self.customers.get(customer)
        if found is None:
            return None, ads_error(403, "authorizationError", "USER_PERMISSION_DENIED",
                                   "User doesn't have permission to access customer.")
        login = self._headers.get("login-customer-id", "")
        allowed = identity in found["owners"] or (
            found["parent"] is not None and login == found["parent"]
            and identity in self.customers[found["parent"]]["owners"])
        if login and login != customer and login != found["parent"]:
            allowed = False
        if not allowed:
            return None, ads_error(403, "authorizationError", "USER_PERMISSION_DENIED",
                                   "User doesn't have permission to access customer. Note: If you're accessing a "
                                   "client customer, the manager's customer id must be set in the 'login-customer-id' "
                                   "header.")
        if self.project_access == "test" and not found["test_account"]:
            return None, ads_error(403, "authorizationError", "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION",
                                   "The Google Cloud project is not approved to access production accounts.")
        return identity, None

    @route("GET", r"/v26/customers:listAccessibleCustomers")
    def accessible(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._bearer(ADS)
        if failure:
            return failure
        names = [f"customers/{key}" for key, item in self.customers.items() if identity in item["owners"]]
        return SimResponse(200, {"resourceNames": names})

    def _rows(self, customer: str, resource: str, conditions: list[tuple[str, str, str]],
              wants_date: bool) -> list[dict[str, Any]]:
        today = self.today()
        start, end = today - timedelta(days=30), today - timedelta(days=1)
        for field, op, raw in conditions:
            if field == "segments.date":
                if op in ("DURING", "BETWEEN"):
                    start, end = _date_range(op, raw, today)
                elif op == ">=":
                    start = date.fromisoformat(_literal(raw))
                elif op == "<=":
                    end = date.fromisoformat(_literal(raw))
        conditions = [item for item in conditions if item[0] != "segments.date"]
        days = [start + timedelta(days=offset) for offset in range(max(0, (end - start).days + 1))]
        found = self.customers[customer]
        base = {"customer": {"id": found["id"], "descriptive_name": found["descriptive_name"],
                             "currency_code": found["currency_code"], "time_zone": found["time_zone"],
                             "manager": found["manager"], "test_account": found["test_account"],
                             "status": found["status"], "resource_name": f"customers/{customer}"}}
        rows: list[dict[str, Any]] = []
        if resource == "customer":
            rows = [base | {"metrics": self._metrics([c for c in self.campaigns.values() if c["customer"] == customer],
                                                     days)}]
        elif resource == "customer_client":
            clients = [(key, item) for key, item in self.customers.items()
                       if key == customer or item["parent"] == customer]
            rows = [base | {"customer_client": {
                "id": item["id"], "descriptive_name": item["descriptive_name"], "currency_code": item["currency_code"],
                "time_zone": item["time_zone"], "manager": item["manager"], "test_account": item["test_account"],
                "status": item["status"], "level": 0 if key == customer else 1,
                "client_customer": f"customers/{key}",
                "resource_name": f"customers/{customer}/customerClients/{key}"}} for key, item in clients]
        elif resource == "campaign":
            for key, item in self.campaigns.items():
                if item["customer"] != customer:
                    continue
                budget = self.budgets[item["budget"]]
                row = base | {"campaign": {
                    "id": item["id"], "name": item["name"], "status": item["status"],
                    "advertising_channel_type": item["advertising_channel_type"],
                    "bidding_strategy_type": item["bidding_strategy_type"], "serving_status": item["serving_status"],
                    "primary_status": item["primary_status"],
                    "campaign_budget": self.resource(customer, "campaignBudgets", item["budget"]),
                    "resource_name": self.resource(customer, "campaigns", key)},
                    "campaign_budget": {"id": budget["id"], "amount_micros": budget["amount_micros"],
                                        "explicitly_shared": budget["explicitly_shared"],
                                        "resource_name": self.resource(customer, "campaignBudgets", item["budget"])}}
                if wants_date:
                    rows += [row | {"segments": {"date": day.isoformat()}, "metrics": self._metrics([item], [day])}
                             for day in days]
                else:
                    rows.append(row | {"metrics": self._metrics([item], days)})
        elif resource == "campaign_budget":
            rows = [base | {"campaign_budget": {"id": item["id"], "name": item["name"],
                                                "amount_micros": item["amount_micros"],
                                                "explicitly_shared": item["explicitly_shared"],
                                                "resource_name": self.resource(customer, "campaignBudgets", key)}}
                    for key, item in self.budgets.items() if item["customer"] == customer]
        elif resource == "ad_group":
            rows = [base | {"campaign": {"id": self.campaigns[item["campaign"]]["id"],
                                         "name": self.campaigns[item["campaign"]]["name"]},
                            "ad_group": {"id": item["id"], "name": item["name"], "status": item["status"],
                                         "resource_name": self.resource(customer, "adGroups", key)},
                            "metrics": self._metrics([], days)}
                    for key, item in self.ad_groups.items() if item["customer"] == customer]
        elif resource == "ad_group_ad":
            for item in self.ads:
                group_id = item["ad_group"].rsplit("/", 1)[-1]
                group = self.ad_groups.get(group_id)
                if group is None or group["customer"] != customer:
                    continue
                campaign = self.campaigns[group["campaign"]]
                rows.append(base | {"campaign": {"id": campaign["id"], "name": campaign["name"]},
                                    "ad_group": {"id": group["id"], "name": group["name"]},
                                    "ad_group_ad": {"status": item["status"],
                                                    "ad": {"id": item["id"], "type": "RESPONSIVE_SEARCH_AD"},
                                                    "policy_summary": {"approval_status": item["approval_status"],
                                                                       "review_status": item["review_status"]},
                                                    "resource_name": f"customers/{customer}/adGroupAds/"
                                                                     f"{group_id}~{item['id']}"}})
        elif resource == "geo_target_constant":
            rows = [{"geo_target_constant": {"id": int(value), "country_code": code, "target_type": "Country",
                                             "status": "ENABLED", "resource_name": f"geoTargetConstants/{value}"}}
                    for code, value in GEO.items()]
        elif resource == "language_constant":
            rows = [{"language_constant": {"id": int(value), "code": code, "targetable": True,
                                           "resource_name": f"languageConstants/{value}"}}
                    for code, value in LANGUAGES.items()]
        else:
            raise GaqlError(f"Unsupported resource {resource} (simulated).")
        return [row for row in rows if all(_matches(row, field, op, raw) for field, op, raw in conditions)]

    def _metrics(self, campaigns: list[dict[str, Any]], days: list[date]) -> dict[str, Any]:
        live = [item for item in campaigns if item.get("daily")]
        count = len(days)
        impressions = sum(item["daily"][0] for item in live) * count
        clicks = sum(item["daily"][1] for item in live) * count
        cost = sum(item["daily"][2] for item in live) * count
        conversions = float(sum(item["daily"][3] for item in live) * count)
        return {"impressions": impressions, "clicks": clicks, "cost_micros": cost, "conversions": conversions,
                "ctr": round(clicks / impressions, 4) if impressions else 0.0,
                "average_cpc": cost // clicks if clicks else 0}

    @route("POST", r"/v26/customers/(?P<customer>\d+)/googleAds:search")
    def search(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        customer = match["customer"]
        text = str((body or {}).get("query") or "")
        resource_free = re.search(r"\bFROM\s+(geo_target_constant|language_constant)\b", text, re.IGNORECASE)
        if resource_free:
            _, failure = self._bearer(ADS)
        else:
            _, failure = self._ads_access(customer)
        if failure:
            return failure
        try:
            parsed = parse_gaql(text)
            wants_date = "segments.date" in parsed["fields"]
            rows = self._rows(customer, parsed["resource"], parsed["conditions"], wants_date)
        except (GaqlError, ValueError) as error:
            return ads_error(400, "queryError", "UNEXPECTED_INPUT", str(error))
        if parsed["limit"] is not None:
            rows = rows[:parsed["limit"]]
        return SimResponse(200, {"results": [_shape(row, parsed["fields"]) for row in rows],
                                 "fieldMask": _field_mask(parsed["fields"]), "requestId": "sim-request-0002"},
                           headers={"request-id": "sim-request-0002"})

    def _check_create(self, customer: str, operations: list[dict[str, Any]]) -> SimResponse | None:
        names = {item["name"].lower() for item in self.campaigns.values() if item["customer"] == customer}
        for operation in operations:
            if "campaignBudgetOperation" in operation:
                amount = int((operation["campaignBudgetOperation"].get("create") or {}).get("amountMicros") or 0)
                if amount <= 0 or amount % 10_000:
                    return ads_error(400, "campaignBudgetError", "NON_MULTIPLE_OF_MINIMUM_CURRENCY_UNIT",
                                     "The budget amount must be a multiple of the minimum currency unit.")
            if "campaignOperation" in operation:
                created = operation["campaignOperation"].get("create") or {}
                if str(created.get("name") or "").lower() in names:
                    return ads_error(400, "campaignError", "DUPLICATE_CAMPAIGN_NAME",
                                     "A campaign with this name already exists.")
                if created.get("status") not in ("PAUSED", "ENABLED"):
                    return ads_error(400, "fieldError", "REQUIRED", "The required field was not present.")
            if "adGroupAdOperation" in operation:
                rsa = ((operation["adGroupAdOperation"].get("create") or {}).get("ad") or {}).get(
                    "responsiveSearchAd") or {}
                heads, descs = rsa.get("headlines") or [], rsa.get("descriptions") or []
                if not 3 <= len(heads) <= 15 or not 2 <= len(descs) <= 4 or any(
                        len(item.get("text") or "") > 30 for item in heads) or any(
                        len(item.get("text") or "") > 90 for item in descs):
                    return ads_error(400, "adError", "TOO_LONG", "Responsive search ad text is invalid.")
            if "adGroupCriterionOperation" in operation:
                keyword = ((operation["adGroupCriterionOperation"].get("create") or {}).get("keyword") or {})
                if not keyword.get("text") or len(keyword["text"]) > 80:
                    return ads_error(400, "criterionError", "KEYWORD_TEXT_TOO_LONG", "Keyword text is too long.")
        return None

    @route("POST", r"/v26/customers/(?P<customer>\d+)/googleAds:mutate")
    def mutate(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        customer = match["customer"]
        _, failure = self._ads_access(customer)
        if failure:
            return failure
        operations = [item for item in (body or {}).get("mutateOperations") or [] if isinstance(item, dict)]
        problem = self._check_create(customer, operations)
        if problem:
            return problem
        temp: dict[str, str] = {}

        def real(name: str, kind: str) -> str:
            if name in temp:
                return temp[name]
            if f"/{kind}/-" in name:
                temp[name] = self.resource(customer, kind, self._next({"campaignBudgets": "3", "campaigns": "2",
                                                                       "adGroups": "4"}[kind]))
                return temp[name]
            return name

        responses = []
        for operation in operations:
            if "campaignBudgetOperation" in operation:
                created = operation["campaignBudgetOperation"]["create"]
                name = real(created["resourceName"], "campaignBudgets")
                key = name.rsplit("/", 1)[-1]
                self.budgets[key] = {"customer": customer, "id": int(key), "name": created.get("name"),
                                     "amount_micros": int(created["amountMicros"]),
                                     "explicitly_shared": bool(created.get("explicitlyShared")),
                                     "delivery_method": created.get("deliveryMethod")}
                responses.append({"campaignBudgetResult": {"resourceName": name}})
            elif "campaignOperation" in operation:
                created = operation["campaignOperation"]["create"]
                name = real(created["resourceName"], "campaigns")
                key = name.rsplit("/", 1)[-1]
                budget = real(created["campaignBudget"], "campaignBudgets").rsplit("/", 1)[-1]
                self.campaigns[key] = {"customer": customer, "id": int(key), "name": created["name"],
                                       "status": created["status"],
                                       "advertising_channel_type": created["advertisingChannelType"],
                                       "bidding_strategy_type": "MANUAL_CPC" if "manualCpc" in created
                                       else "TARGET_SPEND", "budget": budget, "serving_status": "SERVING",
                                       "primary_status": "PAUSED" if created["status"] == "PAUSED" else "ELIGIBLE",
                                       "network": created.get("networkSettings"), "daily": None}
                responses.append({"campaignResult": {"resourceName": name}})
            elif "campaignCriterionOperation" in operation:
                created = operation["campaignCriterionOperation"]["create"]
                self.criteria.append({"campaign": real(created["campaign"], "campaigns"), **{
                    key: value for key, value in created.items() if key != "campaign"}})
                responses.append({"campaignCriterionResult": {"resourceName": f"{customer}~criterion"}})
            elif "adGroupOperation" in operation:
                created = operation["adGroupOperation"]["create"]
                name = real(created["resourceName"], "adGroups")
                key = name.rsplit("/", 1)[-1]
                self.ad_groups[key] = {"customer": customer, "id": int(key), "name": created["name"],
                                       "status": created.get("status", "ENABLED"),
                                       "campaign": real(created["campaign"], "campaigns").rsplit("/", 1)[-1],
                                       "cpc_bid_micros": created.get("cpcBidMicros")}
                responses.append({"adGroupResult": {"resourceName": name}})
            elif "adGroupCriterionOperation" in operation:
                created = operation["adGroupCriterionOperation"]["create"]
                self.criteria.append({"ad_group": real(created["adGroup"], "adGroups"),
                                      "keyword": created.get("keyword")})
                responses.append({"adGroupCriterionResult": {"resourceName": f"{customer}~keyword"}})
            elif "adGroupAdOperation" in operation:
                created = operation["adGroupAdOperation"]["create"]
                self.ads.append({"ad_group": real(created["adGroup"], "adGroups"), "ad": created.get("ad"),
                                 "id": int(self._next("5")), "status": created.get("status") or "ENABLED",
                                 "approval_status": "UNKNOWN", "review_status": "REVIEW_IN_PROGRESS"})
                responses.append({"adGroupAdResult": {"resourceName": f"{customer}~ad"}})
        self.mutations.append({"customer": customer, "operations": operations})
        return SimResponse(200, {"mutateOperationResponses": responses})

    @route("POST", r"/v26/customers/(?P<customer>\d+)/campaigns:mutate")
    def campaigns_mutate(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        customer = match["customer"]
        _, failure = self._ads_access(customer)
        if failure:
            return failure
        results = []
        for operation in (body or {}).get("operations") or []:
            update = operation.get("update") or {}
            key = str(update.get("resourceName") or "").rsplit("/", 1)[-1]
            campaign = self.campaigns.get(key)
            if campaign is None or campaign["customer"] != customer:
                return ads_error(400, "mutateError", "RESOURCE_NOT_FOUND", "The resource was not found.")
            if operation.get("updateMask") != "status" or update.get("status") not in ("ENABLED", "PAUSED"):
                return ads_error(400, "fieldMaskError", "FIELD_NOT_FOUND", "Only status can be updated (simulated).")
            campaign["status"] = update["status"]
            campaign["primary_status"] = "PAUSED" if update["status"] == "PAUSED" else "ELIGIBLE"
            results.append({"resourceName": update["resourceName"]})
        self.mutations.append({"customer": customer, "campaigns": body})
        return SimResponse(200, {"results": results})

    @route("POST", r"/v26/customers/(?P<customer>\d+)/campaignBudgets:mutate")
    def budgets_mutate(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        customer = match["customer"]
        _, failure = self._ads_access(customer)
        if failure:
            return failure
        results = []
        for operation in (body or {}).get("operations") or []:
            update = operation.get("update") or {}
            key = str(update.get("resourceName") or "").rsplit("/", 1)[-1]
            budget = self.budgets.get(key)
            if budget is None or budget["customer"] != customer:
                return ads_error(400, "mutateError", "RESOURCE_NOT_FOUND", "The resource was not found.")
            amount = int(update.get("amountMicros") or 0)
            if operation.get("updateMask") != "amount_micros" or amount <= 0 or amount % 10_000:
                return ads_error(400, "campaignBudgetError", "NON_MULTIPLE_OF_MINIMUM_CURRENCY_UNIT",
                                 "The budget amount must be a multiple of the minimum currency unit.")
            budget["amount_micros"] = amount
            results.append({"resourceName": update["resourceName"]})
        self.mutations.append({"customer": customer, "budgets": body})
        return SimResponse(200, {"results": results})

    # --- Google Analytics ---

    @route("GET", r"/v1beta/accountSummaries")
    def account_summaries(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._bearer(ANALYTICS)
        if failure:
            return failure
        if identity != "owner":
            return SimResponse(200, {})
        return SimResponse(200, {"accountSummaries": [{
            "name": "accountSummaries/100001", "account": "accounts/100001", "displayName": "Hoa Mai Shop",
            "propertySummaries": [{"property": f"properties/{PROPERTY}", "displayName": "hoamai.vn - GA4",
                                   "propertyType": "PROPERTY_TYPE_ORDINARY", "parent": "accounts/100001"}]}]})

    DIMENSIONS = ("date", "sessionDefaultChannelGroup", "pagePath", "country", "deviceCategory", "city",
                  "unifiedScreenName", "eventName")
    METRICS = ("sessions", "activeUsers", "screenPageViews", "conversions", "totalRevenue", "engagementRate",
               "newUsers", "eventCount")

    def _report(self, body: dict[str, Any], *, realtime: bool) -> SimResponse:
        dims = [str(item.get("name")) for item in body.get("dimensions") or []]
        mets = [str(item.get("name")) for item in body.get("metrics") or []]
        for name in dims:
            if name not in self.DIMENSIONS:
                return google_error(400, f"Field {name} is not a valid dimension. For a list of valid dimensions and "
                                         "metrics, see https://developers.google.com/analytics/devguides/reporting/"
                                         "data/v1/api-schema", rpc="INVALID_ARGUMENT")
        for name in mets:
            if name not in self.METRICS:
                return google_error(400, f"Field {name} is not a valid metric.", rpc="INVALID_ARGUMENT")
        if not mets:
            return google_error(400, "At least one metric is required.", rpc="INVALID_ARGUMENT")
        values = {"date": [(self.today() - timedelta(days=offset)).strftime("%Y%m%d") for offset in (3, 2, 1)],
                  "sessionDefaultChannelGroup": ["Organic Search", "Paid Search", "Organic Social"],
                  "pagePath": ["/", "/hoa-tet", "/lien-he"], "country": ["Vietnam", "United States", "Japan"],
                  "deviceCategory": ["mobile", "desktop", "tablet"], "city": ["Ho Chi Minh City", "Hanoi", "Da Nang"],
                  "unifiedScreenName": ["Trang chủ", "Hoa Tết", "Liên hệ"], "eventName": ["page_view",
                                                                                         "purchase", "click"]}
        rows = []
        for index in range(3 if dims else 1):
            rows.append({"dimensionValues": [{"value": values[name][index]} for name in dims],
                         "metricValues": [{"value": str((index + 1) * (40 if realtime else 1200) // (position + 1))}
                                          for position, _ in enumerate(mets)]})
        limit = int(body.get("limit") or 10000)
        data: dict[str, Any] = {"dimensionHeaders": [{"name": name} for name in dims],
                                "metricHeaders": [{"name": name, "type": "TYPE_INTEGER"} for name in mets],
                                "rows": rows[:limit], "rowCount": len(rows), "kind": "analyticsData#runReport"}
        if body.get("returnPropertyQuota"):
            data["propertyQuota"] = {"tokensPerDay": {"consumed": 12, "remaining": 199_988},
                                     "tokensPerHour": {"consumed": 12, "remaining": 39_988}}
        return SimResponse(200, data)

    def _property(self, value: str) -> SimResponse | None:
        identity, failure = self._bearer(ANALYTICS)
        if failure:
            return failure
        if value != PROPERTY or identity != "owner":
            return google_error(403, "User does not have sufficient permissions for this property.",
                                rpc="PERMISSION_DENIED")
        return None

    @route("POST", r"/v1beta/properties/(?P<property>\d+):runReport")
    def run_report(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        return self._property(match["property"]) or self._report(body or {}, realtime=False)

    @route("POST", r"/v1beta/properties/(?P<property>\d+):runRealtimeReport")
    def run_realtime(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        return self._property(match["property"]) or self._report(body or {}, realtime=True)

    @route("GET", r"/v1beta/properties/(?P<property>\d+)/metadata")
    def metadata(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        return self._property(match["property"]) or SimResponse(200, {
            "name": f"properties/{match['property']}/metadata",
            "dimensions": [{"apiName": name, "uiName": name, "category": "Sim"} for name in self.DIMENSIONS],
            "metrics": [{"apiName": name, "uiName": name, "type": "TYPE_INTEGER", "category": "Sim"}
                        for name in self.METRICS]})

    # --- YouTube ---

    @route("GET", r"/youtube/v3/channels")
    def channels(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._bearer(YOUTUBE)
        if failure:
            return failure
        if query.get("mine") != "true" or identity != "owner":
            return SimResponse(200, {"kind": "youtube#channelListResponse", "items": []})
        return SimResponse(200, {"kind": "youtube#channelListResponse", "items": [{
            "id": CHANNEL, "snippet": {"title": "Hoa Mai Shop", "customUrl": "@hoamaishop",
                                       "description": "Hoa tươi giao trong ngày tại TP.HCM"},
            "statistics": {"subscriberCount": "1840", "viewCount": "52000", "videoCount": str(len(self.videos))},
            "contentDetails": {"relatedPlaylists": {"uploads": "UU" + CHANNEL[2:]}}}]})

    @route("GET", r"/youtube/v3/playlistItems")
    def playlist_items(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        _, failure = self._bearer(YOUTUBE)
        if failure:
            return failure
        if query.get("playlistId") != "UU" + CHANNEL[2:]:
            return google_error(404, "The playlist identified with the request's playlistId parameter cannot be "
                                     "found.", reason="playlistNotFound")
        size = int(query.get("maxResults") or 5)
        videos = sorted(self.videos, key=lambda item: item["published"], reverse=True)[:size]
        return SimResponse(200, {"items": [{"contentDetails": {"videoId": item["id"],
                                                               "videoPublishedAt": item["published"]}}
                                           for item in videos]})

    @route("GET", r"/youtube/v3/videos")
    def videos_list(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        _, failure = self._bearer(YOUTUBE)
        if failure:
            return failure
        wanted = set(query.get("id", "").split(","))
        return SimResponse(200, {"items": [{
            "id": item["id"], "snippet": {"title": item["title"], "publishedAt": item["published"],
                                          "channelId": item["channel"]},
            "statistics": {"viewCount": str(item["views"]), "likeCount": str(item["views"] // 25),
                           "commentCount": str(item["views"] // 300)},
            "status": {"privacyStatus": item["privacy"], "selfDeclaredMadeForKids": item["made_for_kids"]}}
            for item in self.videos if item["id"] in wanted]})

    @route("POST", r"/upload/youtube/v3/videos")
    def upload_start(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        _, failure = self._bearer(YOUTUBE, scope=YOUTUBE_UPLOAD)
        if failure:
            return failure
        if query.get("uploadType") != "resumable":
            return google_error(400, "Only resumable uploads are simulated.", reason="badRequest")
        if self.uploads_left <= 0:
            return google_error(403, "The request cannot be completed because you have exceeded your quota.",
                                reason="quotaExceeded")
        meta = body if isinstance(body, dict) else {}
        snippet, status = meta.get("snippet") or {}, meta.get("status") or {}
        title = str(snippet.get("title") or "")
        if not title or len(title) > 100 or "<" in title or ">" in title:
            return google_error(400, "The request metadata specifies an invalid video title.",
                                reason="invalidTitle")
        if status.get("privacyStatus") not in ("public", "unlisted", "private"):
            return google_error(400, "The request metadata specifies an invalid privacy status.",
                                reason="invalidVideoMetadata")
        if status.get("publishAt") and status.get("privacyStatus") != "private":
            return google_error(400, "The request metadata specifies an invalid scheduled publishing time.",
                                reason="invalidPublishAt")
        total = int(self._headers.get("x-upload-content-length") or 0)
        upload_id = self._next("simupload")
        self.sessions[upload_id] = {"meta": meta, "total": total, "received": 0,
                                    "type": self._headers.get("x-upload-content-type", "")}
        location = f"{UPLOAD_ORIGIN}/upload/youtube/v3/videos?uploadType=resumable&upload_id={upload_id}"
        return SimResponse(200, {}, headers={"Location": location})

    @route("PUT", r"/upload/youtube/v3/videos")
    def upload_chunk(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        session = self.sessions.get(query.get("upload_id", ""))
        if session is None:
            return google_error(404, "Upload session not found.", reason="notFound")
        chunk = body if isinstance(body, bytes) else b""
        ranged = re.match(r"bytes (\d+)-(\d+)/(\d+)", self._headers.get("content-range", ""))
        if not ranged or int(ranged[1]) != session["received"] or int(ranged[3]) != session["total"]:
            return google_error(400, "Content-Range does not match the upload session.", reason="badContentRange")
        if int(ranged[2]) - int(ranged[1]) + 1 != len(chunk):
            return google_error(400, "Chunk length does not match Content-Range.", reason="badContentRange")
        session["received"] += len(chunk)
        if session["received"] < session["total"]:
            return SimResponse(308, {}, headers={"Range": f"bytes=0-{session['received'] - 1}"})
        meta = session["meta"]
        self.uploads_left -= 1
        video = {"id": self._next("simvid"), "channel": CHANNEL, "title": meta["snippet"]["title"], "views": 0,
                 "published": datetime.fromtimestamp(self.clock(), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "privacy": meta["status"]["privacyStatus"],
                 "made_for_kids": bool(meta["status"].get("selfDeclaredMadeForKids")), "meta": meta,
                 "bytes": session["received"]}
        self.videos.append(video)
        return SimResponse(200, {"kind": "youtube#video", "id": video["id"],
                                 "snippet": meta["snippet"] | {"channelId": CHANNEL},
                                 "status": meta["status"] | {"uploadStatus": "uploaded"}})

    # --- Search Console ---

    def _site(self, raw: str) -> SimResponse | None:
        identity, failure = self._bearer(SEARCH_CONSOLE)
        if failure:
            return failure
        if urllib.parse.unquote(raw) not in (SITE_DOMAIN, SITE_URL) or identity != "owner":
            return google_error(403, f"User does not have sufficient permission for site '{urllib.parse.unquote(raw)}'.",
                                reason="forbidden")
        return None

    @route("GET", r"/webmasters/v3/sites")
    def sites(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._bearer(SEARCH_CONSOLE)
        if failure:
            return failure
        if identity != "owner":
            return SimResponse(200, {})
        return SimResponse(200, {"siteEntry": [{"siteUrl": SITE_DOMAIN, "permissionLevel": "siteOwner"},
                                               {"siteUrl": SITE_URL, "permissionLevel": "siteFullUser"}]})

    @route("POST", r"/webmasters/v3/sites/(?P<site>[^/]+)/searchAnalytics/query")
    def search_analytics(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        failure = self._site(match["site"])
        if failure:
            return failure
        request = body if isinstance(body, dict) else {}
        dims = [str(item) for item in request.get("dimensions") or []]
        values = {"query": ["hoa tết", "hoa tươi quận 1", "bó hoa sinh nhật"],
                  "page": [SITE_URL, SITE_URL + "hoa-tet", SITE_URL + "lien-he"], "country": ["vnm", "usa", "jpn"],
                  "device": ["MOBILE", "DESKTOP", "TABLET"],
                  "date": [(self.today() - timedelta(days=offset)).isoformat() for offset in (4, 3, 2)],
                  "searchAppearance": ["WEB_LIGHT_RESULTS", "VIDEO", "REVIEW_SNIPPET"]}
        for name in dims:
            if name not in values:
                return google_error(400, f"Invalid dimension: {name}", reason="invalidParameter")
        rows = [{"keys": [values[name][index] for name in dims], "clicks": 120 // (index + 1),
                 "impressions": 2400 // (index + 1), "ctr": 0.05, "position": 3.2 + index}
                for index in range(3 if dims else 1)]
        return SimResponse(200, {"rows": rows[:int(request.get("rowLimit") or 1000)],
                                 "responseAggregationType": "byProperty"})

    @route("GET", r"/webmasters/v3/sites/(?P<site>[^/]+)/sitemaps")
    def sitemaps(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        failure = self._site(match["site"])
        if failure:
            return failure
        return SimResponse(200, {"sitemap": [{"path": SITE_URL + "sitemap.xml", "lastSubmitted": "2026-10-01T08:00:00Z",
                                              "isPending": False, "isSitemapsIndex": False, "warnings": "0",
                                              "errors": "0", "contents": [{"type": "web", "submitted": "42"}]}]})

    @route("POST", r"/v1/urlInspection/index:inspect")
    def inspect(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        request = body if isinstance(body, dict) else {}
        failure = self._site(urllib.parse.quote(str(request.get("siteUrl") or ""), safe=""))
        if failure:
            return failure
        url = str(request.get("inspectionUrl") or "")
        indexed = not url.endswith("/moi")
        return SimResponse(200, {"inspectionResult": {"inspectionResultLink": "https://search.google.com/search-console"
                                                                              "/inspect?sim=1",
                                                      "indexStatusResult": {
                                                          "verdict": "PASS" if indexed else "NEUTRAL",
                                                          "coverageState": "Submitted and indexed" if indexed
                                                          else "URL is unknown to Google",
                                                          "lastCrawlTime": "2026-10-20T03:00:00Z" if indexed else None,
                                                          "googleCanonical": url if indexed else None}}})
