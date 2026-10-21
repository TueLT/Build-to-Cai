"""Meta Graph API giả (chế độ fake của connector Meta, test; Spec 132 §7): không gọi Meta.

Chạy đúng adapter OAuth + code tool thật của `server.py`; chỉ transport đổi sang simulator này. Dữ liệu tổng hợp:

- Danh tính: `bisu` (token hệ thống của doanh nghiệp "Hoa Mai Shop", không hết hạn) và `owner` (người dùng "Trần Minh
  Anh", token dài hạn 60 ngày). Màn đồng ý giả của kit liệt kê cả hai cho mỗi product.
- Page "Hoa Mai Shop" (liên kết Instagram `@hoamai.shop`) của cả hai danh tính; Page "Minh Anh Bakery" (không có
  Instagram) chỉ của `owner`. Tài khoản quảng cáo `act_1001` (VND) của cả hai, `act_2002` (USD) chỉ của `owner`.
- Mọi lời gọi kiểm `access_token` (token người dùng, Page token hoặc app token) và `appsecret_proof` như Meta khi bật
  "Require App Secret"; lỗi theo hình dạng Graph (`{"error": {"message", "type", "code", "error_subcode"}}`).
- Giới hạn tốc độ tiêm bằng `Fault("rate_limit")`: HTTP 400 mã 80004 (Business Use Case) kèm
  `x-business-use-case-usage` khi có `retry_after`, mã 4 (ứng dụng) khi không.

Đường dẫn theo phiên bản (`/v26.0/...`); handler chung cho object (`/{id}`) và edge (`/{id}/{edge}`), `me`,
`debug_token`, `oauth/access_token` xử lý bên trong (route của kit khớp theo thứ tự tên handler).
"""

import hashlib
import hmac
import itertools
import json
import re
import secrets
import time
from collections.abc import Callable
from typing import Any

from connector_kit.http import HttpRequest, HttpResponse
from connector_kit.simulator import Fault, SimIdentity, SimResponse, SimulatedApi, route

FAKE_APP_ID = "100000000000001"
FAKE_APP_SECRET = "fake-meta-app-secret"
BISU_LABEL = "Hoa Mai Shop"
OWNER_LABEL = "Trần Minh Anh"
SHOP_PAGE = "1110000000000001"
BAKERY_PAGE = "1110000000000002"
SHOP_IG = "17841400000000001"
SHOP_BUSINESS = "2220000000000001"
VND_ACCOUNT = "act_1001"
USD_ACCOUNT = "act_2002"
USER_TOKEN_DAYS = 60
SHORT_TOKEN_SECONDS = 3600
VERSION_PATH = r"/v[0-9]+\.[0-9]+"
ALL_SCOPES = ("pages_show_list", "pages_read_engagement", "read_insights", "instagram_basic",
              "instagram_manage_insights", "pages_manage_posts", "pages_manage_engagement",
              "instagram_content_publish", "instagram_manage_comments", "ads_read", "ads_management",
              "business_management")


def _now_iso(clock: Callable[[], float]) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(clock()))


def graph_error(status: int, code: int, message: str, *, subcode: int | None = None,
                kind: str = "OAuthException") -> SimResponse:
    error: dict[str, Any] = {"message": message, "type": kind, "code": code, "fbtrace_id": "AsimTrace"}
    if subcode is not None:
        error["error_subcode"] = subcode
    return SimResponse(status, {"error": error})


class MetaGraphSim(SimulatedApi):
    def __init__(self, *, clock: Callable[[], float] = time.time, app_id: str = FAKE_APP_ID,
                 app_secret: str = FAKE_APP_SECRET, video_polls: int = 1) -> None:
        super().__init__([SimIdentity("bisu", BISU_LABEL, "3330000000000001"),
                          SimIdentity("owner", OWNER_LABEL, "3330000000000002")], clock=clock)
        self.app_id = app_id
        self.app_secret = app_secret
        self.video_polls = video_polls
        self._ids = itertools.count(1)
        self.kinds = {"bisu": "SYSTEM_USER", "owner": "USER"}
        self.short_tokens: dict[str, tuple[str, str, tuple[str, ...]]] = {}  # token → (product, identity, scopes)
        self.page_tokens: dict[str, tuple[str, str]] = {}  # Page token → (identity, page_id)
        self.pages: dict[str, dict[str, Any]] = {
            SHOP_PAGE: {"id": SHOP_PAGE, "name": "Hoa Mai Shop", "category": "Cửa hàng hoa", "owners": {"bisu", "owner"},
                        "instagram_business_account": {"id": SHOP_IG, "username": "hoamai.shop"},
                        "followers_count": 1520},
            BAKERY_PAGE: {"id": BAKERY_PAGE, "name": "Minh Anh Bakery", "category": "Tiệm bánh", "owners": {"owner"},
                          "followers_count": 340},
        }
        self.instagram = {SHOP_IG: {"id": SHOP_IG, "username": "hoamai.shop", "page_id": SHOP_PAGE,
                                    "followers_count": 2380, "media_count": 1}}
        self.businesses = {SHOP_BUSINESS: {"id": SHOP_BUSINESS, "name": BISU_LABEL}}
        self.posts: dict[str, dict[str, Any]] = {}
        self.comments: dict[str, dict[str, Any]] = {}
        self.media: dict[str, dict[str, Any]] = {}
        self.containers: dict[str, dict[str, Any]] = {}
        self.publishing_used: dict[str, int] = {SHOP_IG: 1}
        self.ad_accounts: dict[str, dict[str, Any]] = {
            VND_ACCOUNT: {"id": VND_ACCOUNT, "account_id": "1001", "name": "Hoa Mai Ads", "account_status": 1,
                          "currency": "VND", "timezone_name": "Asia/Ho_Chi_Minh", "spend_cap": "50000000",
                          "amount_spent": "1250000", "owners": {"bisu", "owner"}},
            USD_ACCOUNT: {"id": USD_ACCOUNT, "account_id": "2002", "name": "Minh Anh Global", "account_status": 1,
                          "currency": "USD", "timezone_name": "Asia/Ho_Chi_Minh", "spend_cap": "0",
                          "amount_spent": "4200", "owners": {"owner"}},
        }
        self.campaigns: dict[str, dict[str, Any]] = {}
        self.adsets: dict[str, dict[str, Any]] = {}
        self._seed()

    # --- Dữ liệu ---

    def _next(self, prefix: str = "9") -> str:
        return f"{prefix}{next(self._ids):015d}"

    def _seed(self) -> None:
        post = self.add_post(SHOP_PAGE, "Hoa tươi giảm 20% cuối tuần này 🌸")
        self.add_comment(post, "Shop có giao hoa ở Quận 3 không?", "Khách Lan")
        self.add_post(BAKERY_PAGE, "Bánh mì nướng mỗi sáng lúc 6 giờ")
        media_id = self._next("178")
        self.media[media_id] = {"id": media_id, "ig_id": SHOP_IG, "caption": "Bó hoa hồng Ecuador",
                                "media_type": "IMAGE", "media_product_type": "FEED",
                                "permalink": f"https://www.instagram.com/p/sim{media_id[-6:]}/",
                                "timestamp": _now_iso(self.clock), "like_count": 48, "comments_count": 1}
        comment = self._next("179")
        self.comments[comment] = {"id": comment, "object_id": media_id, "text": "Đẹp quá, giá bao nhiêu ạ?",
                                  "username": "khach.ig", "timestamp": _now_iso(self.clock), "hidden": False,
                                  "like_count": 0, "platform": "instagram"}
        campaign = self._next("238")
        self.campaigns[campaign] = {"id": campaign, "account_id": VND_ACCOUNT, "name": "Tết 2027 - nhận diện",
                                    "objective": "OUTCOME_AWARENESS", "status": "PAUSED", "daily_budget": "200000",
                                    "special_ad_categories": [], "buying_type": "AUCTION",
                                    "created_time": _now_iso(self.clock)}
        adset = self._next("239")
        self.adsets[adset] = {"id": adset, "campaign_id": campaign, "account_id": VND_ACCOUNT,
                              "name": "Nữ 25-45 TP.HCM", "status": "PAUSED", "optimization_goal": "REACH",
                              "billing_event": "IMPRESSIONS"}

    def add_post(self, page_id: str, message: str, *, published: bool = True, kind: str = "status") -> str:
        post_id = f"{page_id}_{self._next('5')}"
        self.posts[post_id] = {"id": post_id, "page_id": page_id, "message": message,
                               "created_time": _now_iso(self.clock), "is_published": published,
                               "status_type": "added_photos" if kind == "photo" else "mobile_status_update",
                               "permalink_url": f"https://www.facebook.com/{post_id}"}
        return post_id

    def add_comment(self, object_id: str, message: str, author: str) -> str:
        comment_id = f"{object_id.split('_')[-1]}_{self._next('6')}"
        self.comments[comment_id] = {"id": comment_id, "object_id": object_id, "message": message,
                                     "from": {"name": author, "id": self._next("7")}, "is_hidden": False,
                                     "created_time": _now_iso(self.clock), "like_count": 0, "platform": "facebook"}
        return comment_id

    def comment_page(self, comment_id: str) -> str | None:
        parent = self.comments[comment_id]["object_id"]
        if parent in self.comments:
            return self.comment_page(parent)
        post = self.posts.get(parent)
        return post["page_id"] if post else None

    # --- Token ---

    def _proof_ok(self, token: str, query: dict[str, str]) -> bool:
        proof = query.get("appsecret_proof")
        if "|" in token:
            return True  # app token không cần proof
        expected = hmac.new(self.app_secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()
        return proof is not None and hmac.compare_digest(proof, expected)

    def _caller(self, query: dict[str, str]) -> tuple[str, str, tuple[str, ...], str | None] | SimResponse:
        """(identity, product, scopes, page_id) của token trong query; lỗi Graph khi sai/hết hạn/thiếu proof."""
        token = query.get("access_token", "")
        if not token:
            return graph_error(400, 2500, "An active access token must be used to query information about the current "
                                          "user.")
        if not self._proof_ok(token, query):
            return graph_error(400, 100, "Invalid appsecret_proof provided in the API argument", kind="GraphMethodException")
        if token in self.page_tokens:
            identity, page_id = self.page_tokens[token]
            if self.identities[identity].revoked:
                return graph_error(400, 190, "Error validating access token: The user has not authorized application.",
                                   subcode=458)
            return identity, "meta-pages", ALL_SCOPES, page_id
        info = self.token_info(token)
        if info is None:
            return graph_error(400, 190, "Error validating access token: Session has expired or the user has "
                                         "revoked access.", subcode=463)
        return info.identity_id, info.product, info.scopes, None

    def _needs(self, scopes: tuple[str, ...], permission: str) -> SimResponse | None:
        if permission not in scopes:
            return graph_error(403, 200, f"(#200) Requires {permission} permission to manage the object")
        return None

    # --- Định tuyến chung ---

    def rate_limited_response(self, request: HttpRequest, fault: Fault) -> HttpResponse:
        if fault.retry_after is not None:
            usage = {"1001": [{"type": "ads_management", "call_count": 100, "total_cputime": 40, "total_time": 45,
                               "estimated_time_to_regain_access": max(1, round(fault.retry_after / 60))}]}
            body = {"error": {"message": "(#80004) There have been too many calls to this ad-account.",
                              "type": "OAuthException", "code": 80004, "error_subcode": 2446079}}
            return HttpResponse(400, {"x-business-use-case-usage": json.dumps(usage)},
                                json.dumps(body).encode("utf-8"))
        body = {"error": {"message": "(#4) Application request limit reached", "type": "OAuthException", "code": 4}}
        return HttpResponse(400, {}, json.dumps(body).encode("utf-8"))

    def not_found(self, request: HttpRequest) -> HttpResponse:
        body = {"error": {"message": "Unknown path components", "type": "OAuthException", "code": 2500}}
        return HttpResponse(400, {}, json.dumps(body).encode("utf-8"))

    @route("GET", VERSION_PATH + r"/(?P<node>[^/]+)")
    def get_node(self, match: re.Match, query: dict[str, str], body: Any) -> SimResponse:
        node = match["node"]
        if node == "debug_token":
            return self._debug_token(query)
        caller = self._caller(query)
        if isinstance(caller, SimResponse):
            return caller
        identity, _, scopes, page = caller
        if node == "me":
            return self._me(identity, query)
        return self._object(node, identity, scopes, page, query)

    @route("GET", VERSION_PATH + r"/(?P<node>[^/]+)/(?P<edge>[a-z_]+)")
    def get_edge(self, match: re.Match, query: dict[str, str], body: Any) -> SimResponse:
        node, edge = match["node"], match["edge"]
        if node == "oauth" and edge == "access_token":
            return self._access_token(query)
        caller = self._caller(query)
        if isinstance(caller, SimResponse):
            return caller
        identity, _, scopes, page = caller
        if node == "me":
            if edge == "accounts":
                return self._me_accounts(identity)
            if edge == "adaccounts":
                return self._me_adaccounts(identity, scopes)
            return self.not_found_response()
        return self._edge(node, edge, identity, scopes, page, query)

    @route("POST", VERSION_PATH + r"/(?P<node>[^/]+)")
    def post_node(self, match: re.Match, query: dict[str, str], body: Any) -> SimResponse:
        caller = self._caller(query)
        if isinstance(caller, SimResponse):
            return caller
        identity, _, scopes, page = caller
        return self._update(match["node"], identity, scopes, page, body if isinstance(body, dict) else {})

    @route("POST", VERSION_PATH + r"/(?P<node>[^/]+)/(?P<edge>[a-z_]+)")
    def post_edge(self, match: re.Match, query: dict[str, str], body: Any) -> SimResponse:
        caller = self._caller(query)
        if isinstance(caller, SimResponse):
            return caller
        identity, _, scopes, page = caller
        return self._create(match["node"], match["edge"], identity, scopes, page, body if isinstance(body, dict) else {})

    @route("DELETE", VERSION_PATH + r"/(?P<node>[^/]+)")
    def delete_node(self, match: re.Match, query: dict[str, str], body: Any) -> SimResponse:
        caller = self._caller(query)
        if isinstance(caller, SimResponse):
            return caller
        identity, _, scopes, page = caller
        node = match["node"]
        if node in self.posts:
            post = self.posts[node]
            if page != post["page_id"]:
                return graph_error(403, 200, "(#200) The user hasn't authorized the application to perform this action")
            del self.posts[node]
            return SimResponse(200, {"success": True})
        if node in self.campaigns:
            denied = self._needs(scopes, "ads_management") or self._ad_access(identity, self.campaigns[node]["account_id"])
            if denied:
                return denied
            self.campaigns[node]["status"] = "DELETED"
            return SimResponse(200, {"success": True})
        return self.missing(node)

    def not_found_response(self) -> SimResponse:
        return graph_error(400, 2500, "Unknown path components")

    def missing(self, node: str) -> SimResponse:
        return graph_error(400, 100, f"Unsupported get request. Object with ID '{node}' does not exist, cannot be loaded "
                                     "due to missing permissions, or does not support this operation",
                           subcode=33, kind="GraphMethodException")

    # --- OAuth ---

    def _access_token(self, query: dict[str, str]) -> SimResponse:
        if query.get("client_id") != self.app_id or query.get("client_secret") != self.app_secret:
            return graph_error(400, 1, "Error validating client secret.")
        if query.get("grant_type") == "fb_exchange_token":
            short = self.short_tokens.pop(query.get("fb_exchange_token", ""), None)
            if short is None:
                return graph_error(400, 190, "Invalid OAuth access token.")
            product, identity_id, scopes = short
            token, _ = self.mint(product, self.identities[identity_id], scopes, access_ttl=USER_TOKEN_DAYS * 86400,
                                 refresh=False)
            return SimResponse(200, {"access_token": token, "token_type": "bearer",
                                     "expires_in": USER_TOKEN_DAYS * 86400})
        taken = self.take_code(query.get("code", ""))
        if taken is None:
            return graph_error(400, 100, "This authorization code has been used.", subcode=36009)
        product, identity, scopes = taken
        if self.kinds[identity.identity_id] == "SYSTEM_USER":
            token, _ = self.mint(product, identity, scopes, access_ttl=10 * 365 * 86400, refresh=False)
            return SimResponse(200, {"access_token": token, "token_type": "bearer"})
        token = f"simshort-{secrets.token_hex(8)}"
        self.short_tokens[token] = (product, identity.identity_id, scopes)
        return SimResponse(200, {"access_token": token, "token_type": "bearer", "expires_in": SHORT_TOKEN_SECONDS})

    def _debug_token(self, query: dict[str, str]) -> SimResponse:
        if query.get("access_token") != f"{self.app_id}|{self.app_secret}":
            return graph_error(400, 190, "Invalid OAuth access token signature.")
        token = query.get("input_token", "")
        short = self.short_tokens.get(token)
        if short is not None:
            _product, identity_id, scopes = short
            return SimResponse(200, {"data": {"app_id": self.app_id, "type": "USER", "is_valid": True,
                                              "expires_at": int(self.clock() + SHORT_TOKEN_SECONDS),
                                              "scopes": list(scopes),
                                              "user_id": self.identities[identity_id].provider_user_id}})
        with self.lock:
            info = self.access.get(token)
        if info is None:
            return SimResponse(200, {"data": {"is_valid": False, "error": {"code": 190, "message": "Invalid token"},
                                              "scopes": []}})
        identity = self.identities[info.identity_id]
        valid = not identity.revoked and info.expires_at > self.clock()
        kind = self.kinds[info.identity_id]
        data = {"app_id": self.app_id, "type": kind, "is_valid": valid, "scopes": list(info.scopes),
                "user_id": identity.provider_user_id, "expires_at": 0 if kind == "SYSTEM_USER" else int(info.expires_at)}
        return SimResponse(200, {"data": data})

    # --- Đọc ---

    def _me(self, identity: str, query: dict[str, str]) -> SimResponse:
        who = self.identities[identity]
        fields = set((query.get("fields") or "id,name").split(","))
        found: dict[str, Any] = {"id": who.provider_user_id}
        if "name" in fields:
            found["name"] = who.label if self.kinds[identity] == "USER" else f"cAI system user ({who.label})"
        if "client_business_id" in fields and self.kinds[identity] == "SYSTEM_USER":
            found["client_business_id"] = SHOP_BUSINESS
        return SimResponse(200, found)

    def _page_view(self, page: dict[str, Any], identity: str) -> dict[str, Any]:
        token = f"simpage-{secrets.token_hex(8)}"
        self.page_tokens[token] = (identity, page["id"])
        view = {key: page[key] for key in ("id", "name", "category") if key in page}
        view |= {"access_token": token, "tasks": ["ADVERTISE", "ANALYZE", "CREATE_CONTENT", "MESSAGING", "MODERATE",
                                                    "MANAGE"]}
        if "instagram_business_account" in page:
            view["instagram_business_account"] = page["instagram_business_account"]
        return view

    def _me_accounts(self, identity: str) -> SimResponse:
        pages = [self._page_view(page, identity) for page in self.pages.values() if identity in page["owners"]]
        return SimResponse(200, {"data": pages, "paging": {"cursors": {"before": "QVFI", "after": "QVFI"}}})

    def _ad_access(self, identity: str, account_id: str) -> SimResponse | None:
        account = self.ad_accounts.get(account_id)
        if account is None or identity not in account["owners"]:
            return graph_error(403, 10, "(#10) You do not have permission to access this ad account")
        return None

    def _me_adaccounts(self, identity: str, scopes: tuple[str, ...]) -> SimResponse:
        if "ads_read" not in scopes and "ads_management" not in scopes:
            return graph_error(403, 200, "(#200) Requires ads_read permission")
        accounts = [{key: value for key, value in account.items() if key != "owners"}
                    for account in self.ad_accounts.values() if identity in account["owners"]]
        return SimResponse(200, {"data": accounts})

    def _object(self, node: str, identity: str, scopes: tuple[str, ...], page: str | None,
                query: dict[str, str]) -> SimResponse:
        fields = [item for item in (query.get("fields") or "").split(",") if item]
        if node in self.pages:
            found = self.pages[node]
            if identity not in found["owners"]:
                return self.missing(node)
            view = {key: value for key, value in found.items() if key != "owners"}
            if "access_token" in fields:
                view = self._page_view(found, identity) | view
            return SimResponse(200, view)
        if node in self.businesses:
            return SimResponse(200, self.businesses[node])
        if node in self.posts:
            return SimResponse(200, self.posts[node])
        if node in self.comments:
            comment = self.comments[node]
            if comment["platform"] == "facebook" and page is not None and page != self.comment_page(node):
                return self.missing(node)
            return SimResponse(200, {key: value for key, value in comment.items() if key not in {"object_id",
                                                                                               "platform"}})
        if node in self.instagram:
            found = self.instagram[node]
            if identity not in self.pages[found["page_id"]]["owners"]:
                return self.missing(node)
            return SimResponse(200, {key: value for key, value in found.items() if key != "page_id"})
        if node in self.media:
            return SimResponse(200, {key: value for key, value in self.media[node].items() if key != "ig_id"})
        if node in self.containers:
            container = self.containers[node]
            container["polls"] = container.get("polls", 0) + 1
            if container["status_code"] == "IN_PROGRESS" and container["polls"] >= container["needs_polls"]:
                container["status_code"] = "FINISHED"
            return SimResponse(200, {"id": node, "status_code": container["status_code"]})
        if node in self.ad_accounts:
            denied = self._ad_access(identity, node)
            if denied:
                return denied
            return SimResponse(200, {key: value for key, value in self.ad_accounts[node].items() if key != "owners"})
        for table in (self.campaigns, self.adsets):
            if node in table:
                denied = self._ad_access(identity, table[node]["account_id"])
                return denied or SimResponse(200, {key: value for key, value in table[node].items()
                                                   if key != "account_id"} | {"account_id": table[node]["account_id"]
                                                                              .removeprefix("act_")})
        return self.missing(node)

    def _edge(self, node: str, edge: str, identity: str, scopes: tuple[str, ...], page: str | None,
              query: dict[str, str]) -> SimResponse:
        limit = int(query.get("limit") or 25)
        if edge in {"posts", "feed", "published_posts"} and node in self.pages:
            if page != node:
                return graph_error(400, 190, "(#190) This method must be called with a Page Access Token")
            posts = [post for post in reversed(list(self.posts.values())) if post["page_id"] == node]
            return SimResponse(200, {"data": posts[:limit]})
        if edge == "comments":
            items = [comment for comment in self.comments.values() if comment["object_id"] == node]
            return SimResponse(200, {"data": items[:limit]})
        if edge == "replies" and node in self.comments:
            items = [comment for comment in self.comments.values() if comment["object_id"] == node]
            return SimResponse(200, {"data": items[:limit]})
        if edge == "insights":
            return self._insights(node, identity, page, query)
        if edge == "media" and node in self.instagram:
            items = [{key: value for key, value in item.items() if key != "ig_id"}
                     for item in reversed(list(self.media.values())) if item["ig_id"] == node]
            return SimResponse(200, {"data": items[:limit]})
        if edge == "content_publishing_limit" and node in self.instagram:
            return SimResponse(200, {"data": [{"quota_usage": self.publishing_used.get(node, 0),
                                               "config": {"quota_total": 100, "quota_duration": 86400}}]})
        if edge == "campaigns" and node in self.ad_accounts:
            denied = self._ad_access(identity, node)
            if denied:
                return denied
            wanted = json.loads(query["effective_status"]) if query.get("effective_status") else None
            items = [{key: value for key, value in item.items() if key != "account_id"}
                     | {"effective_status": item["status"]} for item in self.campaigns.values()
                     if item["account_id"] == node and item["status"] != "DELETED"
                     and (wanted is None or item["status"] in wanted)]
            return SimResponse(200, {"data": items[:limit]})
        if edge == "adsets" and (node in self.ad_accounts or node in self.campaigns):
            account = node if node in self.ad_accounts else self.campaigns[node]["account_id"]
            denied = self._ad_access(identity, account)
            if denied:
                return denied
            items = [{key: value for key, value in item.items() if key != "account_id"}
                     | {"effective_status": item["status"]} for item in self.adsets.values()
                     if node in (item["account_id"], item["campaign_id"])]
            return SimResponse(200, {"data": items[:limit]})
        return self.not_found_response()

    def _insights(self, node: str, identity: str, page: str | None, query: dict[str, str]) -> SimResponse:
        metrics = [item for item in (query.get("metric") or "").split(",") if item]
        if node in self.pages or node in self.posts:
            owner = node if node in self.pages else self.posts[node]["page_id"]
            if page != owner:
                return graph_error(400, 190, "(#190) This method must be called with a Page Access Token")
            known = {"page_media_view", "page_total_media_view_unique", "page_follows", "page_post_engagements",
                     "page_daily_follows_unique", "post_media_view", "post_total_media_view_unique", "post_clicks",
                     "post_reactions_by_type_total"}
            return self._metric_rows(metrics, known, query.get("period") or "day")
        if node in self.instagram or node in self.media:
            known = {"reach", "views", "follower_count", "accounts_engaged", "total_interactions", "likes", "comments",
                     "shares", "saved", "profile_views", "website_clicks"}
            return self._metric_rows(metrics, known, query.get("period") or "lifetime")
        account = node if node in self.ad_accounts else (self.campaigns.get(node) or self.adsets.get(node) or {}).get(
            "account_id")
        if account:
            denied = self._ad_access(identity, account)
            if denied:
                return denied
            row: dict[str, Any] = {"impressions": "12840", "reach": "9310", "clicks": "412", "spend": "356000" if
                                   self.ad_accounts[account]["currency"] == "VND" else "42.17", "ctr": "3.208723",
                                   "cpc": "864.07", "cpm": "27725.86", "date_start": query.get("since", "2026-10-01"),
                                   "date_stop": query.get("until", "2026-10-21"),
                                   "actions": [{"action_type": "link_click", "value": "390"}]}
            if query.get("level"):
                row[f"{query['level']}_id"] = node.removeprefix("act_")
            return SimResponse(200, {"data": [row]})
        return self.missing(node)

    @staticmethod
    def _metric_rows(metrics: list[str], known: set[str], period: str) -> SimResponse:
        unknown = [name for name in metrics if name not in known]
        if unknown:
            return graph_error(400, 100, f"(#100) The value must be a valid insights metric: {unknown[0]}")
        rows = []
        for index, name in enumerate(metrics):
            seed = int(hashlib.sha256(name.encode("utf-8")).hexdigest()[:6], 16) % 900 + 100
            rows.append({"name": name, "period": period, "title": name.replace("_", " ").title(),
                         "values": [{"value": seed + index, "end_time": "2026-10-20T07:00:00+0000"},
                                    {"value": seed + index + 12, "end_time": "2026-10-21T07:00:00+0000"}],
                         "id": f"sim/insights/{name}/{period}"})
        return SimResponse(200, {"data": rows})

    # --- Ghi ---

    def _create(self, node: str, edge: str, identity: str, scopes: tuple[str, ...], page: str | None,
                form: dict[str, Any]) -> SimResponse:
        if edge in {"feed", "photos"} and node in self.pages:
            if page != node:
                return graph_error(400, 190, "(#190) This method must be called with a Page Access Token")
            message = form.get("message") or form.get("caption") or ""
            if not message and not form.get("link") and not form.get("url"):
                return graph_error(400, 100, "(#100) Missing message or attachment")
            published = form.get("published", "true") != "false"
            post_id = self.add_post(node, message, published=published, kind="photo" if edge == "photos" else "status")
            if form.get("link"):
                self.posts[post_id]["link"] = form["link"]
            if edge == "photos":
                return SimResponse(200, {"id": post_id.split("_")[1], "post_id": post_id})
            return SimResponse(200, {"id": post_id})
        if edge == "comments" and node in self.comments and self.comments[node]["platform"] == "facebook":
            if page is None:
                return graph_error(400, 190, "(#190) This method must be called with a Page Access Token")
            comment_id = self.add_comment(node, form.get("message", ""), self.pages[page]["name"])
            return SimResponse(200, {"id": comment_id})
        if edge == "replies" and node in self.comments:
            denied = self._needs(scopes, "instagram_manage_comments")
            if denied:
                return denied
            reply = self._next("179")
            self.comments[reply] = {"id": reply, "object_id": node, "text": form.get("message", ""),
                                    "username": "hoamai.shop", "timestamp": _now_iso(self.clock), "hidden": False,
                                    "like_count": 0, "platform": "instagram"}
            return SimResponse(200, {"id": reply})
        if edge == "media" and node in self.instagram:
            denied = self._needs(scopes, "instagram_content_publish")
            if denied:
                return denied
            kind = form.get("media_type") or "IMAGE"
            if kind == "CAROUSEL":
                children = [child for child in str(form.get("children", "")).split(",") if child]
                if not 2 <= len(children) <= 10 or any(child not in self.containers for child in children):
                    return graph_error(400, 100, "(#100) Carousel needs 2-10 valid children")
            elif not form.get("image_url") and not form.get("video_url"):
                return graph_error(400, 100, "(#100) The parameter image_url or video_url is required")
            container = self._next("180")
            video = bool(form.get("video_url"))
            self.containers[container] = {"ig_id": node, "media_type": kind, "caption": form.get("caption", ""),
                                          "status_code": "IN_PROGRESS" if video else "FINISHED",
                                          "needs_polls": self.video_polls, "published": False,
                                          "child": form.get("is_carousel_item") == "true"}
            return SimResponse(200, {"id": container})
        if edge == "media_publish" and node in self.instagram:
            container = self.containers.get(form.get("creation_id", ""))
            if container is None or container["ig_id"] != node:
                return graph_error(400, 100, "(#100) Invalid creation_id", subcode=2207001)
            if container["status_code"] != "FINISHED" or container["published"]:
                return graph_error(400, 9007, "(#9007) The media is not ready for publishing, please wait for a moment",
                                   subcode=2207027)
            if self.publishing_used.get(node, 0) >= 100:
                return graph_error(400, 9, "(#9) Application request limit reached (content publishing)",
                                   subcode=2207042)
            container["published"] = True
            container["status_code"] = "PUBLISHED"
            self.publishing_used[node] = self.publishing_used.get(node, 0) + 1
            media_id = self._next("178")
            self.media[media_id] = {"id": media_id, "ig_id": node, "caption": container["caption"],
                                    "media_type": container["media_type"], "media_product_type":
                                        "REELS" if container["media_type"] == "REELS" else
                                        "STORY" if container["media_type"] == "STORIES" else "FEED",
                                    "permalink": f"https://www.instagram.com/p/sim{media_id[-6:]}/",
                                    "timestamp": _now_iso(self.clock), "like_count": 0, "comments_count": 0}
            return SimResponse(200, {"id": media_id})
        if edge == "campaigns" and node in self.ad_accounts:
            denied = self._needs(scopes, "ads_management") or self._ad_access(identity, node)
            if denied:
                return denied
            if "special_ad_categories" not in form:
                return graph_error(400, 100, "(#100) The parameter special_ad_categories is required")
            if form.get("status") not in {"ACTIVE", "PAUSED"}:
                return graph_error(400, 100, "(#100) Param status must be one of {ACTIVE, PAUSED}")
            if form.get("daily_budget") and form.get("lifetime_budget"):
                return graph_error(400, 100, "(#100) Only one of daily_budget or lifetime_budget may be set")
            if "validate_only" in json.loads(form.get("execution_options") or "[]"):
                return SimResponse(200, {"success": True})
            campaign = self._next("238")
            self.campaigns[campaign] = {"id": campaign, "account_id": node, "name": form.get("name", ""),
                                        "objective": form.get("objective", ""), "status": form["status"],
                                        "special_ad_categories": json.loads(form["special_ad_categories"]),
                                        "buying_type": "AUCTION", "created_time": _now_iso(self.clock)}
            for key in ("daily_budget", "lifetime_budget", "bid_strategy", "start_time", "stop_time"):
                if form.get(key):
                    self.campaigns[campaign][key] = form[key]
            return SimResponse(200, {"id": campaign})
        return self.not_found_response()

    def _update(self, node: str, identity: str, scopes: tuple[str, ...], page: str | None,
                form: dict[str, Any]) -> SimResponse:
        if node in self.comments:
            comment = self.comments[node]
            if comment["platform"] == "facebook":
                if page is None:
                    return graph_error(400, 190, "(#190) This method must be called with a Page Access Token")
                comment["is_hidden"] = form.get("is_hidden") == "true"
            else:
                denied = self._needs(scopes, "instagram_manage_comments")
                if denied:
                    return denied
                comment["hidden"] = form.get("hide") == "true"
            return SimResponse(200, {"success": True})
        for table in (self.campaigns, self.adsets):
            if node in table:
                item = table[node]
                denied = self._needs(scopes, "ads_management") or self._ad_access(identity, item["account_id"])
                if denied:
                    return denied
                if "status" in form:
                    if form["status"] not in {"ACTIVE", "PAUSED", "ARCHIVED"}:
                        return graph_error(400, 100, "(#100) Invalid status")
                    item["status"] = form["status"]
                for key in ("daily_budget", "lifetime_budget", "name"):
                    if key in form:
                        item[key] = form[key]
                return SimResponse(200, {"success": True})
        return self.missing(node)
