"""TikTok giả (chế độ fake của connector TikTok, test; Spec 133 §7): không gọi TikTok.

Chạy đúng adapter OAuth + code tool thật của `server.py`; chỉ transport đổi sang simulator này. Dữ liệu tổng hợp:

- Tài khoản TikTok (product `tiktok-content`): `@hoamai.shop` (công khai, mọi lựa chọn riêng tư, video tối đa 10 phút)
  và `@minhanh.bakery` (tài khoản riêng tư: không có PUBLIC_TO_EVERYONE, đã tắt bình luận và stitch, video tối đa 3
  phút). Access token 24 giờ; refresh token **xoay vòng** ở mỗi lần làm mới (token cũ hết dùng được) như TikTok cho phép.
- Nhà quảng cáo (product `tiktok-ads`): danh tính "Hoa Mai Shop" (nhà quảng cáo VND) và "Trần Minh Anh" (VND + USD).
  Token dài hạn (`ads_token_shape="long_term"`) hoặc access 24 giờ + refresh token (`"refresh"`).
- Mọi lời gọi kiểm token (Bearer ở Content API, `Access-Token` ở Marketing API) và scope; lỗi theo hình dạng TikTok:
  Content API `{"data": {}, "error": {"code", "message", "log_id"}}`, Marketing API HTTP 200 `{"code", "message",
  "request_id"}`. Giới hạn tốc độ tiêm bằng `Fault("rate_limit")`: HTTP 429 `rate_limit_exceeded` (Content API), mã
  40100 (Marketing API).
- Đăng bài: kiểm quyền riêng tư theo lựa chọn của tài khoản, nội dung thương hiệu không riêng tư, app chưa audit chỉ
  SELF_ONLY, URL kéo về phải thuộc tiền tố đã xác minh; tải lên theo đoạn đúng thứ tự `Content-Range`; trạng thái
  chuyển xong sau `status_polls` lần hỏi.
"""

import itertools
import json
import secrets
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from connector_kit.errors import ConnectorError
from connector_kit.fetch import FetchedFile, SafeFetcher, sniff
from connector_kit.http import HttpRequest, HttpResponse
from connector_kit.simulator import Fault, SimIdentity, SimResponse, SimulatedApi, route

FAKE_CLIENT_KEY = "sbawfakeclientkey"
FAKE_CLIENT_SECRET = "fake-tiktok-client-secret"
FAKE_ADS_APP_ID = "7400000000000000001"
FAKE_ADS_SECRET = "fake-tiktok-ads-secret"
VERIFIED_PREFIX = "https://media.hoamai.example/"
SHOP_LABEL = "@hoamai.shop"
BAKERY_LABEL = "@minhanh.bakery"
SHOP_OPEN_ID = "sim-open-hoamai-0001"
BAKERY_OPEN_ID = "sim-open-minhanh-0002"
ADS_SHOP_LABEL = "Hoa Mai Shop"
ADS_OWNER_LABEL = "Trần Minh Anh"
VND_ADVERTISER = "7300000000000000001"
USD_ADVERTISER = "7300000000000000002"
SEED_CAMPAIGN = "1800000000000000001"
SEED_ADGROUP = "1700000000000000001"
CONTENT = "tiktok-content"
ADS = "tiktok-ads"
ACCESS_SECONDS = 86400.0
LONG_TERM_SECONDS = 20 * 365 * 86400.0
ALL_PRIVACY = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"]
ADS_PERMISSIONS = [1, 2, 3, 4, 5]  # Marketing API trả quyền dạng id số

# Trường của /v2/user/info/ theo scope (TikTok Display API › Get User Info).
FIELD_SCOPES = {"open_id": "user.info.basic", "union_id": "user.info.basic", "avatar_url": "user.info.basic",
                "display_name": "user.info.basic", "username": "user.info.profile",
                "bio_description": "user.info.profile", "profile_deep_link": "user.info.profile",
                "is_verified": "user.info.profile", "follower_count": "user.info.stats",
                "following_count": "user.info.stats", "likes_count": "user.info.stats",
                "video_count": "user.info.stats"}


def content_error(status: int, code: str, message: str) -> SimResponse:
    return SimResponse(status, {"data": {}, "error": {"code": code, "message": message, "log_id": "sim-log"}})


def content_ok(data: dict[str, Any]) -> SimResponse:
    return SimResponse(200, {"data": data, "error": {"code": "ok", "message": "", "log_id": "sim-log"}})


def ads_error(code: int, message: str) -> SimResponse:
    return SimResponse(200, {"code": code, "message": message, "request_id": "sim-request"})


def ads_ok(data: dict[str, Any]) -> SimResponse:
    return SimResponse(200, {"code": 0, "message": "OK", "request_id": "sim-request", "data": data})


@dataclass
class Upload:
    publish_id: str
    open_id: str
    kind: str  # direct_video | inbox_video | direct_photo | inbox_photo
    post_info: dict[str, Any]
    source: str
    total: int = 0
    received: int = 0
    polls_left: int = 1
    status: str = "PROCESSING_UPLOAD"
    fail_reason: str | None = None
    post_id: str | None = None


class TikTokSim(SimulatedApi):
    def __init__(self, *, clock: Callable[[], float] = time.time, audited: bool = True, status_polls: int = 1,
                 ads_token_shape: str = "long_term") -> None:
        super().__init__([SimIdentity("creator-shop", SHOP_LABEL, SHOP_OPEN_ID),
                          SimIdentity("creator-bakery", BAKERY_LABEL, BAKERY_OPEN_ID),
                          SimIdentity("ads-shop", ADS_SHOP_LABEL, "6900000000000000001"),
                          SimIdentity("ads-owner", ADS_OWNER_LABEL, "6900000000000000002")], clock=clock)
        self.audited = audited
        self.status_polls = status_polls
        self.ads_token_shape = ads_token_shape
        self.fail_next: str | None = None  # fail_reason cho lượt đăng kế tiếp
        self.posts_left: dict[str, int] = {}  # open_id → số bài còn đăng được (mặc định không giới hạn)
        self.banned: set[str] = set()
        self._headers: dict[str, str] = {}
        self._ids = itertools.count(1)
        self.products = {CONTENT: ("creator-shop", "creator-bakery"), ADS: ("ads-shop", "ads-owner")}
        self.users: dict[str, dict[str, Any]] = {
            SHOP_OPEN_ID: {"open_id": SHOP_OPEN_ID, "union_id": "sim-union-hoamai", "display_name": "Hoa Mai Shop",
                           "username": "hoamai.shop", "avatar_url": "https://p16.tiktokcdn.example/hoamai.jpeg",
                           "bio_description": "Hoa tươi giao trong ngày tại TP.HCM",
                           "profile_deep_link": "https://www.tiktok.com/@hoamai.shop", "is_verified": False,
                           "follower_count": 5120, "following_count": 87, "likes_count": 40210, "video_count": 2,
                           "privacy_level_options": list(ALL_PRIVACY), "comment_disabled": False,
                           "duet_disabled": False, "stitch_disabled": False, "max_video_post_duration_sec": 600},
            BAKERY_OPEN_ID: {"open_id": BAKERY_OPEN_ID, "union_id": "sim-union-minhanh",
                             "display_name": "Minh Anh Bakery", "username": "minhanh.bakery",
                             "avatar_url": "https://p16.tiktokcdn.example/minhanh.jpeg",
                             "bio_description": "Bánh mì nướng mỗi sáng",
                             "profile_deep_link": "https://www.tiktok.com/@minhanh.bakery", "is_verified": False,
                             "follower_count": 312, "following_count": 40, "likes_count": 1200, "video_count": 0,
                             "privacy_level_options": ["FOLLOWER_OF_CREATOR", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
                             "comment_disabled": True, "duet_disabled": False, "stitch_disabled": True,
                             "max_video_post_duration_sec": 180},
        }
        self.open_ids = {"creator-shop": SHOP_OPEN_ID, "creator-bakery": BAKERY_OPEN_ID}
        self.videos: dict[str, list[dict[str, Any]]] = {SHOP_OPEN_ID: [], BAKERY_OPEN_ID: []}
        self.uploads: dict[str, Upload] = {}
        self.ad_users = {"ads-shop": {"core_user_id": "6900000000000000001", "display_name": ADS_SHOP_LABEL,
                                      "email": "ads@hoamai.example"},
                         "ads-owner": {"core_user_id": "6900000000000000002", "display_name": ADS_OWNER_LABEL,
                                       "email": "minhanh@hoamai.example"}}
        self.advertisers: dict[str, dict[str, Any]] = {
            VND_ADVERTISER: {"advertiser_id": VND_ADVERTISER, "name": "Hoa Mai TikTok Ads", "currency": "VND",
                             "timezone": "Asia/Ho_Chi_Minh", "display_timezone": "Asia/Ho_Chi_Minh",
                             "status": "STATUS_ENABLE", "company": "Hoa Mai Shop", "balance": 4500000.0,
                             "owners": {"ads-shop", "ads-owner"}},
            USD_ADVERTISER: {"advertiser_id": USD_ADVERTISER, "name": "Minh Anh Global", "currency": "USD",
                             "timezone": "Asia/Ho_Chi_Minh", "display_timezone": "Asia/Ho_Chi_Minh",
                             "status": "STATUS_ENABLE", "company": "Minh Anh Bakery", "balance": 120.0,
                             "owners": {"ads-owner"}},
        }
        self.campaigns: dict[str, dict[str, Any]] = {}
        self.adgroups: dict[str, dict[str, Any]] = {}
        self.request_ids: dict[str, str] = {}
        self._seed()

    # --- Dữ liệu ---

    def _next(self, prefix: str = "7") -> str:
        return f"{prefix}{next(self._ids):018d}"

    def _seed(self) -> None:
        for title, views, age in (("Cách giữ hoa tươi lâu", 8300, 2 * 86400),
                                  ("Bó hoa hồng Ecuador cho ngày 20/10", 15200, 86400)):
            self.add_video(SHOP_OPEN_ID, title, views, age=age)
        self.campaigns[SEED_CAMPAIGN] = {
            "campaign_id": SEED_CAMPAIGN, "advertiser_id": VND_ADVERTISER, "campaign_name": "Ra mắt bó hoa Tết",
            "objective_type": "TRAFFIC", "budget_mode": "BUDGET_MODE_DAY", "budget": 500000.0,
            "operation_status": "DISABLE", "secondary_status": "CAMPAIGN_STATUS_DISABLE",
            "create_time": "2026-10-01 08:00:00"}
        self.adgroups[SEED_ADGROUP] = {
            "adgroup_id": SEED_ADGROUP, "advertiser_id": VND_ADVERTISER, "campaign_id": SEED_CAMPAIGN,
            "adgroup_name": "Nữ 22-40 TP.HCM", "budget_mode": "BUDGET_MODE_DAY", "budget": 200000.0,
            "operation_status": "DISABLE", "secondary_status": "ADGROUP_STATUS_CAMPAIGN_DISABLE",
            "optimization_goal": "CLICK", "billing_event": "CPC", "schedule_start_time": "2026-10-01 00:00:00"}

    def add_video(self, open_id: str, title: str, views: int = 0, *, age: float = 0) -> str:
        video_id = self._next("73")
        self.videos[open_id].insert(0, {
            "id": video_id, "title": title, "video_description": title, "create_time": int(self.clock() - age),
            "duration": 21, "cover_image_url": f"https://p16.tiktokcdn.example/{video_id}.jpeg",
            "share_url": f"https://www.tiktok.com/@{self.users[open_id]['username']}/video/{video_id}",
            "view_count": views, "like_count": views // 20, "comment_count": views // 400,
            "share_count": views // 900})
        return video_id

    # --- Định tuyến, xác thực ---

    def identity_list(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]:
        allowed = self.products.get(product, ())
        return [item for item in super().identity_list(product, login_hint) if item[0] in allowed]

    def __call__(self, request: HttpRequest, timeout: float) -> HttpResponse:
        with self.lock:
            self._headers = {key.lower(): value for key, value in request.headers.items()}
            return super().__call__(request, timeout)

    def rate_limited_response(self, request: HttpRequest, fault: Fault) -> HttpResponse:
        if "/open_api/" in request.url:
            body = {"code": 40100, "message": "Requests made too frequently.", "request_id": "sim-request"}
            return HttpResponse(200, {}, json.dumps(body).encode("utf-8"))
        headers = {"retry-after": str(fault.retry_after)} if fault.retry_after is not None else {}
        body = {"data": {}, "error": {"code": "rate_limit_exceeded", "message": "rate limited (simulated)",
                                      "log_id": "sim-log"}}
        return HttpResponse(429, headers, json.dumps(body).encode("utf-8"))

    def _bearer(self, scope: str | None = None) -> tuple[str | None, SimResponse | None]:
        header = self._headers.get("authorization", "")
        info = self.token_info(header.removeprefix("Bearer ").strip()) if header.startswith("Bearer ") else None
        if info is None or info.product != CONTENT:
            return None, content_error(401, "access_token_invalid", "The access token is invalid or not found.")
        if scope is not None and scope not in info.scopes:
            return None, content_error(401, "scope_not_authorized", f"The user did not authorize the scope {scope}.")
        return self.open_ids[info.identity_id], None

    def _ads_token(self) -> tuple[str | None, SimResponse | None]:
        info = self.token_info(self._headers.get("access-token"))
        if info is None or info.product != ADS:
            return None, ads_error(40105, "The access token is invalid or has been revoked.")
        return info.identity_id, None

    def _app(self, body: Any, *, query: dict[str, str] | None = None) -> bool:
        values = query if query is not None else (body if isinstance(body, dict) else {})
        return values.get("app_id") == FAKE_ADS_APP_ID and values.get("secret") == FAKE_ADS_SECRET

    # --- Login Kit ---

    @route("POST", r"/v2/oauth/token/")
    def oauth_token(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        form = body if isinstance(body, dict) else {}
        if form.get("client_key") != FAKE_CLIENT_KEY or form.get("client_secret") != FAKE_CLIENT_SECRET:
            return SimResponse(400, {"error": "invalid_client", "error_description": "Client key or secret is invalid",
                                     "log_id": "sim-log"})
        if form.get("grant_type") == "authorization_code":
            entry = self.take_code(str(form.get("code") or ""))
            if entry is None or entry[0] != CONTENT:
                return SimResponse(400, {"error": "invalid_grant", "error_description": "Authorization code is "
                                                                                       "invalid", "log_id": "sim-log"})
            _, identity, scopes = entry
        elif form.get("grant_type") == "refresh_token":
            old = str(form.get("refresh_token") or "")
            info = self.refresh_for(old)
            if info is None:
                return SimResponse(400, {"error": "invalid_grant", "error_description": "Refresh token is invalid or "
                                                                                       "expired", "log_id": "sim-log"})
            identity, scopes = self.identities[info.identity_id], info.scopes
            self.refreshes.pop(old, None)  # xoay vòng: refresh token cũ hết dùng được
        else:
            return SimResponse(400, {"error": "unsupported_grant_type", "error_description": "", "log_id": "sim-log"})
        access, refresh = self.mint(CONTENT, identity, scopes, access_ttl=ACCESS_SECONDS)
        return SimResponse(200, {"access_token": access, "expires_in": int(ACCESS_SECONDS),
                                 "open_id": self.open_ids[identity.identity_id], "refresh_token": refresh,
                                 "refresh_expires_in": 365 * 86400, "scope": ",".join(scopes),
                                 "token_type": "Bearer"})

    @route("POST", r"/v2/oauth/revoke/")
    def oauth_revoke(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        form = body if isinstance(body, dict) else {}
        info = self.token_info(str(form.get("token") or ""))
        if form.get("client_key") != FAKE_CLIENT_KEY or info is None:
            return SimResponse(400, {"error": "invalid_request", "error_description": "token invalid",
                                     "log_id": "sim-log"})
        # Thu hồi gỡ quyền của app với người dùng: mọi token của danh tính cho product này hết dùng được.
        for store in (self.access, self.refreshes):
            for token in [key for key, value in store.items() if value.identity_id == info.identity_id
                          and value.product == CONTENT]:
                self.revoke_token(token)
        return SimResponse(200, {})

    # --- Display API ---

    @route("GET", r"/v2/user/info/")
    def user_info(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("user.info.basic")
        if failure:
            return failure
        fields = [item for item in query.get("fields", "").split(",") if item]
        info = self.token_info(self._headers["authorization"].removeprefix("Bearer ").strip())
        for name in fields:
            needed = FIELD_SCOPES.get(name)
            if needed is None:
                return content_error(400, "invalid_params", f"unknown field {name}")
            if needed not in info.scopes:
                return content_error(401, "scope_not_authorized", f"field {name} needs {needed}")
        user = self.users[open_id]
        return content_ok({"user": {name: user[name] for name in fields}})

    @route("POST", r"/v2/video/list/")
    def video_list(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("video.list")
        if failure:
            return failure
        body = body if isinstance(body, dict) else {}
        size = int(body.get("max_count") or 10)
        if size > 20:
            return content_error(400, "invalid_params", "max_count must be <= 20")
        cursor = int(body.get("cursor") or 0)
        videos = [video for video in self.videos[open_id] if not cursor or video["create_time"] * 1000 < cursor]
        page = videos[:size]
        fields = [item for item in query.get("fields", "").split(",") if item]
        more = len(videos) > size
        return content_ok({"videos": [{key: video.get(key) for key in fields} for video in page],
                           "cursor": page[-1]["create_time"] * 1000 if page else 0, "has_more": more})

    @route("POST", r"/v2/video/query/")
    def video_query(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("video.list")
        if failure:
            return failure
        wanted = ((body or {}).get("filters") or {}).get("video_ids") or []
        if len(wanted) > 20:
            return content_error(400, "invalid_params", "video_ids max 20")
        fields = [item for item in query.get("fields", "").split(",") if item]
        return content_ok({"videos": [{key: video.get(key) for key in fields} for video in self.videos[open_id]
                                      if video["id"] in wanted]})

    # --- Content Posting API ---

    def _creator_block(self, open_id: str) -> SimResponse | None:
        if open_id in self.banned:
            return content_error(403, "spam_risk_user_banned_from_posting", "The user is banned from posting.")
        if self.posts_left.get(open_id, 1) <= 0:
            return content_error(403, "spam_risk_too_many_posts", "The daily post cap has been reached.")
        return None

    @route("POST", r"/v2/post/publish/creator_info/query/")
    def creator_info(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("video.publish")
        if failure:
            return failure
        blocked = self._creator_block(open_id)
        if blocked:
            return blocked
        user = self.users[open_id]
        return content_ok({"creator_avatar_url": user["avatar_url"], "creator_username": user["username"],
                           "creator_nickname": user["display_name"],
                           "privacy_level_options": list(user["privacy_level_options"]),
                           "comment_disabled": user["comment_disabled"], "duet_disabled": user["duet_disabled"],
                           "stitch_disabled": user["stitch_disabled"],
                           "max_video_post_duration_sec": user["max_video_post_duration_sec"]})

    def _check_post_info(self, open_id: str, info: dict[str, Any], *, photo: bool) -> SimResponse | None:
        user = self.users[open_id]
        privacy = info.get("privacy_level")
        if privacy not in user["privacy_level_options"]:
            return content_error(400, "privacy_level_option_mismatch", "privacy_level is not in the creator's options")
        if not self.audited and privacy != "SELF_ONLY":
            return content_error(403, "unaudited_client_can_only_post_to_private_accounts",
                                 "Unaudited clients can only post to private accounts.")
        if info.get("brand_content_toggle") and privacy == "SELF_ONLY":
            return content_error(400, "invalid_params", "Branded content cannot be private.")
        if len(str(info.get("title") or "")) > (90 if photo else 2200):
            return content_error(400, "invalid_params", "title too long")
        if info.get("disable_comment") is False and user["comment_disabled"]:
            return content_error(400, "invalid_params", "comment is disabled for this creator")
        if not photo and info.get("disable_stitch") is False and user["stitch_disabled"]:
            return content_error(400, "invalid_params", "stitch is disabled for this creator")
        return None

    def _source(self, open_id: str, kind: str, source: dict[str, Any], info: dict[str, Any]) -> SimResponse:
        publish_id = f"v_pub_{'url' if source.get('source') == 'PULL_FROM_URL' else 'file'}~v2-1.{self._next('9')}"
        upload = Upload(publish_id, open_id, kind, info, str(source.get("source")), polls_left=self.status_polls)
        data: dict[str, Any] = {"publish_id": publish_id}
        if source.get("source") == "PULL_FROM_URL":
            url = str(source.get("video_url") or "")
            if not url.startswith(VERIFIED_PREFIX):
                return content_error(403, "url_ownership_unverified", "Please verify the domain or URL prefix.")
            upload.status = "PROCESSING_DOWNLOAD"
        elif source.get("source") == "FILE_UPLOAD":
            size, chunk, count = (int(source.get(key) or 0) for key in ("video_size", "chunk_size",
                                                                        "total_chunk_count"))
            if size <= 0 or chunk <= 0 or count != max(1, size // chunk) or (count == 1 and chunk != size) or (
                    count > 1 and not 5 * 1024 * 1024 <= chunk <= 64 * 1024 * 1024) or size - chunk * (count - 1) > \
                    128 * 1024 * 1024:
                return content_error(400, "invalid_params", "chunk_size / total_chunk_count invalid")
            upload.total = size
            data["upload_url"] = (f"https://open-upload.tiktokapis.com/video/?upload_id={publish_id.split('.')[-1]}"
                                  f"&upload_token={secrets.token_hex(6)}")
        else:
            return content_error(400, "invalid_params", "unknown source")
        self.uploads[publish_id] = upload
        return content_ok(data)

    @route("POST", r"/v2/post/publish/video/init/")
    def video_init(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("video.publish")
        if failure:
            return failure
        blocked = self._creator_block(open_id)
        if blocked:
            return blocked
        body = body if isinstance(body, dict) else {}
        info = body.get("post_info") or {}
        problem = self._check_post_info(open_id, info, photo=False)
        if problem:
            return problem
        return self._source(open_id, "direct_video", body.get("source_info") or {}, info)

    @route("POST", r"/v2/post/publish/inbox/video/init/")
    def inbox_init(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer("video.upload")
        if failure:
            return failure
        pending = sum(1 for item in self.uploads.values() if item.open_id == open_id and item.kind.startswith("inbox"))
        if pending >= 5:
            return content_error(403, "spam_risk_too_many_pending_share", "Too many pending shares.")
        return self._source(open_id, "inbox_video", (body or {}).get("source_info") or {}, {})

    @route("POST", r"/v2/post/publish/content/init/")
    def content_init(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        body = body if isinstance(body, dict) else {}
        direct = body.get("post_mode") == "DIRECT_POST"
        open_id, failure = self._bearer("video.publish" if direct else "video.upload")
        if failure:
            return failure
        if body.get("media_type") != "PHOTO":
            return content_error(400, "invalid_params", "media_type must be PHOTO")
        source = body.get("source_info") or {}
        images = source.get("photo_images") or []
        if source.get("source") != "PULL_FROM_URL" or not 1 <= len(images) <= 35:
            return content_error(400, "invalid_params", "photo posts need 1-35 photo_images via PULL_FROM_URL")
        if any(not str(url).startswith(VERIFIED_PREFIX) for url in images):
            return content_error(403, "url_ownership_unverified", "Please verify the domain or URL prefix.")
        info = body.get("post_info") or {}
        if direct:
            blocked = self._creator_block(open_id)
            if blocked:
                return blocked
            problem = self._check_post_info(open_id, info, photo=True)
            if problem:
                return problem
        publish_id = f"p_pub_url~v2.{self._next('9')}"
        self.uploads[publish_id] = Upload(publish_id, open_id, "direct_photo" if direct else "inbox_photo", info,
                                          "PULL_FROM_URL", polls_left=self.status_polls,
                                          status="PROCESSING_DOWNLOAD")
        return content_ok({"publish_id": publish_id})

    @route("PUT", r"/video/")
    def upload_chunk(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        upload = next((item for item in self.uploads.values()
                       if item.publish_id.endswith("." + query.get("upload_id", "-"))), None)
        if upload is None:
            return SimResponse(404, {"error": {"code": "invalid_upload", "message": "unknown upload"}})
        content_range = self._headers.get("content-range", "")
        try:
            span, total = content_range.removeprefix("bytes ").split("/")
            start, end = (int(part) for part in span.split("-"))
        except ValueError:
            return SimResponse(400, {"error": {"code": "invalid_params", "message": "bad Content-Range"}})
        chunk = body if isinstance(body, bytes) else b""
        if int(total) != upload.total or start not in (upload.received, upload.received - len(chunk)) or \
                end - start + 1 != len(chunk) or self._headers.get("content-type") not in (
                    "video/mp4", "video/quicktime", "video/webm"):
            return SimResponse(400, {"error": {"code": "invalid_params", "message": "out of order chunk"}})
        if start == upload.received:
            upload.received += len(chunk)
        if upload.received >= upload.total:
            upload.status = "PROCESSING_UPLOAD"
            return SimResponse(201, {})
        return SimResponse(206, {})

    @route("POST", r"/v2/post/publish/status/fetch/")
    def status_fetch(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        open_id, failure = self._bearer()
        if failure:
            return failure
        upload = self.uploads.get(str((body or {}).get("publish_id") or ""))
        if upload is None:
            return content_error(400, "invalid_publish_id", "publish_id is invalid")
        if upload.open_id != open_id:
            return content_error(403, "token_not_authorized_for_specified_publish_id", "not yours")
        data: dict[str, Any] = {"status": upload.status}
        if upload.status in ("PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD"):
            ready = upload.source == "PULL_FROM_URL" or upload.received >= upload.total
            if ready and upload.polls_left <= 0:
                self._complete(upload)
                data["status"] = upload.status
            elif ready:
                upload.polls_left -= 1
        if upload.status == "PROCESSING_UPLOAD":
            data["uploaded_bytes"] = upload.received
        if upload.fail_reason:
            data["fail_reason"] = upload.fail_reason
        if upload.post_id:
            data["publicaly_available_post_id"] = [int(upload.post_id)]
        return content_ok(data)

    def _complete(self, upload: Upload) -> None:
        if self.fail_next:
            upload.status, upload.fail_reason, self.fail_next = "FAILED", self.fail_next, None
            return
        if upload.kind.startswith("inbox"):
            upload.status = "SEND_TO_USER_INBOX"
            return
        upload.status = "PUBLISH_COMPLETE"
        if upload.open_id in self.posts_left:
            self.posts_left[upload.open_id] -= 1
        video = self.add_video(upload.open_id, str(upload.post_info.get("title") or ""))
        if upload.post_info.get("privacy_level") != "SELF_ONLY":
            upload.post_id = video

    # --- Marketing API ---

    @route("POST", r"/open_api/v1\.3/oauth2/access_token/")
    def ads_access_token(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        if not self._app(body):
            return ads_error(40001, "app_id or secret is invalid")
        entry = self.take_code(str((body or {}).get("auth_code") or ""))
        if entry is None or entry[0] != ADS:
            return ads_error(40002, "auth_code is invalid or expired")
        _, identity, scopes = entry
        data = self._ads_tokens(identity, scopes)
        data["advertiser_ids"] = [advertiser for advertiser, item in self.advertisers.items()
                                  if identity.identity_id in item["owners"]]
        return ads_ok(data)

    def _ads_tokens(self, identity: SimIdentity, scopes: tuple[str, ...]) -> dict[str, Any]:
        if self.ads_token_shape == "refresh":
            access, refresh = self.mint(ADS, identity, scopes, access_ttl=ACCESS_SECONDS)
            return {"access_token": access, "access_token_expire_in": int(ACCESS_SECONDS), "refresh_token": refresh,
                    "refresh_token_expire_in": 365 * 86400, "scope": ADS_PERMISSIONS}
        access, _ = self.mint(ADS, identity, scopes, access_ttl=LONG_TERM_SECONDS, refresh=False)
        return {"access_token": access, "scope": ADS_PERMISSIONS}

    @route("POST", r"/open_api/v1\.3/oauth2/refresh_token/")
    def ads_refresh_token(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        if not self._app(body):
            return ads_error(40001, "app_id or secret is invalid")
        old = str((body or {}).get("refresh_token") or "")
        info = self.refresh_for(old)
        if info is None:
            return ads_error(40105, "refresh_token is invalid")
        self.refreshes.pop(old, None)
        return ads_ok(self._ads_tokens(self.identities[info.identity_id], info.scopes))

    @route("POST", r"/open_api/v1\.3/oauth2/revoke_token/")
    def ads_revoke(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        if not self._app(body):
            return ads_error(40001, "app_id or secret is invalid")
        token = str((body or {}).get("access_token") or "")
        if self.token_info(token) is None:
            return ads_error(40105, "access_token is invalid")
        self.revoke_token(token)
        return ads_ok({})

    @route("GET", r"/open_api/v1\.3/oauth2/advertiser/get/")
    def ads_authorized(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        if not self._app(None, query=query):
            return ads_error(40001, "app_id or secret is invalid")
        identity, failure = self._ads_token()
        if failure:
            return failure
        return ads_ok({"list": [{"advertiser_id": advertiser, "advertiser_name": item["name"]}
                                for advertiser, item in self.advertisers.items() if identity in item["owners"]]})

    @route("GET", r"/open_api/v1\.3/user/info/")
    def ads_user(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        return ads_ok(dict(self.ad_users[identity]))

    def _owned(self, identity: str, advertiser: str) -> SimResponse | None:
        item = self.advertisers.get(advertiser)
        if item is None or identity not in item["owners"]:
            return ads_error(40001, f"No permission to operate advertiser {advertiser}")
        return None

    @staticmethod
    def _list_param(query: dict[str, str], name: str) -> list[Any]:
        try:
            value = json.loads(query.get(name) or "[]")
        except ValueError:
            return []
        return value if isinstance(value, list) else []

    @route("GET", r"/open_api/v1\.3/advertiser/info/")
    def ads_advertiser_info(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        found = []
        for advertiser in self._list_param(query, "advertiser_ids"):
            denied = self._owned(identity, str(advertiser))
            if denied:
                return denied
            found.append({key: value for key, value in self.advertisers[str(advertiser)].items() if key != "owners"})
        return ads_ok({"list": found})

    def _page(self, items: list[dict[str, Any]], query: dict[str, str]) -> dict[str, Any]:
        page, size = int(query.get("page") or 1), int(query.get("page_size") or 10)
        chunk = items[(page - 1) * size:page * size]
        return {"list": chunk, "page_info": {"page": page, "page_size": size, "total_number": len(items),
                                             "total_page": max(1, -(-len(items) // size))}}

    @route("GET", r"/open_api/v1\.3/campaign/get/")
    def ads_campaigns(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        advertiser = query.get("advertiser_id", "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        wanted = (json.loads(query.get("filtering") or "{}") or {}).get("campaign_ids")
        items = [dict(item) for item in self.campaigns.values() if item["advertiser_id"] == advertiser
                 and (not wanted or item["campaign_id"] in wanted)]
        return ads_ok(self._page(items, query))

    @route("GET", r"/open_api/v1\.3/adgroup/get/")
    def ads_adgroups(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        advertiser = query.get("advertiser_id", "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        filtering = json.loads(query.get("filtering") or "{}") or {}
        items = [dict(item) for item in self.adgroups.values() if item["advertiser_id"] == advertiser
                 and (not filtering.get("campaign_ids") or item["campaign_id"] in filtering["campaign_ids"])
                 and (not filtering.get("adgroup_ids") or item["adgroup_id"] in filtering["adgroup_ids"])]
        return ads_ok(self._page(items, query))

    @route("POST", r"/open_api/v1\.3/campaign/create/")
    def ads_campaign_create(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        body = body if isinstance(body, dict) else {}
        advertiser = str(body.get("advertiser_id") or "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        dedupe = body.get("request_id")
        if dedupe and dedupe in self.request_ids:
            return ads_ok({"campaign_id": self.request_ids[dedupe]})
        mode = body.get("budget_mode")
        if not body.get("campaign_name") or mode not in ("BUDGET_MODE_DAY", "BUDGET_MODE_TOTAL",
                                                         "BUDGET_MODE_INFINITE"):
            return ads_error(40002, "campaign_name and budget_mode are required")
        if (mode == "BUDGET_MODE_INFINITE") == ("budget" in body):
            return ads_error(40002, "budget does not match budget_mode")
        campaign = self._next("18")
        self.campaigns[campaign] = {"campaign_id": campaign, "advertiser_id": advertiser,
                                    "campaign_name": body["campaign_name"], "objective_type": body.get("objective_type"),
                                    "budget_mode": mode, "budget": float(body.get("budget") or 0),
                                    "operation_status": body.get("operation_status", "ENABLE"),
                                    "secondary_status": "CAMPAIGN_STATUS_DISABLE"
                                    if body.get("operation_status") == "DISABLE" else "CAMPAIGN_STATUS_ENABLE",
                                    "create_time": "2026-10-22 08:00:00"}
        if dedupe:
            self.request_ids[dedupe] = campaign
        return ads_ok({"campaign_id": campaign})

    @route("POST", r"/open_api/v1\.3/campaign/update/")
    def ads_campaign_update(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        body = body if isinstance(body, dict) else {}
        denied = self._owned(identity, str(body.get("advertiser_id") or ""))
        if denied:
            return denied
        campaign = self.campaigns.get(str(body.get("campaign_id") or ""))
        if campaign is None or campaign["advertiser_id"] != body.get("advertiser_id"):
            return ads_error(40002, "campaign_id does not exist")
        if "budget" in body:
            if campaign["budget_mode"] == "BUDGET_MODE_INFINITE":
                return ads_error(40002, "campaign has no budget")
            campaign["budget"] = float(body["budget"])
        return ads_ok({"campaign_id": campaign["campaign_id"]})

    def _status_update(self, store: dict[str, dict[str, Any]], key: str, body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        body = body if isinstance(body, dict) else {}
        advertiser = str(body.get("advertiser_id") or "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        status = body.get("operation_status")
        if status not in ("ENABLE", "DISABLE", "DELETE"):
            return ads_error(40002, "operation_status invalid")
        ids = [str(item) for item in body.get(key) or []]
        if not ids or any(item not in store or store[item]["advertiser_id"] != advertiser for item in ids):
            return ads_error(40002, f"{key} invalid")
        for item in ids:
            store[item]["operation_status"] = status
        return ads_ok({key: ids})

    @route("POST", r"/open_api/v1\.3/campaign/status/update/")
    def ads_campaign_status(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        return self._status_update(self.campaigns, "campaign_ids", body)

    @route("POST", r"/open_api/v1\.3/adgroup/status/update/")
    def ads_adgroup_status(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        return self._status_update(self.adgroups, "adgroup_ids", body)

    @route("POST", r"/open_api/v1\.3/adgroup/budget/update/")
    def ads_adgroup_budget(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        body = body if isinstance(body, dict) else {}
        advertiser = str(body.get("advertiser_id") or "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        for entry in body.get("budget") or []:
            group = self.adgroups.get(str(entry.get("adgroup_id") or ""))
            if group is None or group["advertiser_id"] != advertiser:
                return ads_error(40002, "adgroup_id does not exist")
            group["budget"] = float(entry.get("budget") or 0)
        return ads_ok({})

    @route("GET", r"/open_api/v1\.3/report/integrated/get/")
    def ads_report(self, match: Any, query: dict[str, str], body: Any) -> SimResponse:
        identity, failure = self._ads_token()
        if failure:
            return failure
        advertiser = query.get("advertiser_id", "")
        denied = self._owned(identity, advertiser)
        if denied:
            return denied
        dimensions = self._list_param(query, "dimensions")
        metrics = self._list_param(query, "metrics")
        if not dimensions or not metrics or query.get("report_type") != "BASIC":
            return ads_error(40002, "dimensions, metrics and report_type are required")
        base = {"spend": "125000.00", "impressions": "18400", "reach": "12100", "clicks": "352", "ctr": "1.91",
                "cpc": "355.11", "cpm": "6793.48", "conversion": "14", "cost_per_conversion": "8928.57"}
        rows = []
        for campaign in [item for item in self.campaigns.values() if item["advertiser_id"] == advertiser]:
            key = dimensions[0]
            value = {"campaign_id": campaign["campaign_id"], "advertiser_id": advertiser}.get(key, SEED_ADGROUP)
            row = {"dimensions": {key: value}, "metrics": {name: base.get(name, "0") for name in metrics}}
            if "stat_time_day" in dimensions:
                row["dimensions"]["stat_time_day"] = f"{query.get('start_date')} 00:00:00"
            rows.append(row)
        return ads_ok(self._page(rows, query))


# --- File media giả ---


class FakeMediaFetcher:
    """Thay `SafeFetcher` ở chế độ fake: kiểm URL như thật nhưng không gọi mạng, trả file MP4 tổng hợp. `size` trong
    query của URL chọn kích thước (mặc định 1,5 MB; tối đa 64 MB) để thử tải lên theo đoạn."""

    def __init__(self) -> None:
        self.fetched: list[str] = []

    def fetch(self, url: str, *, allowed: frozenset[str]) -> FetchedFile:
        import tempfile

        parts = SafeFetcher.check_url(url)
        size = int(dict(urllib.parse.parse_qsl(parts.query)).get("size") or 1_500_000)
        size = max(32, min(size, 64 * 1024 * 1024))
        head = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
        kind = sniff(head)
        if kind not in allowed:
            raise ConnectorError("invalid_argument", "file không phải định dạng được nhận")
        handle, path = tempfile.mkstemp(prefix="cai-fake-media-")
        with open(handle, "wb") as out:
            out.write(head)
            remaining = size - len(head)
            block = b"\x00" * (1024 * 1024)
            while remaining > 0:
                out.write(block[:remaining])
                remaining -= len(block)
        self.fetched.append(url)
        return FetchedFile(path, size, str(kind), url)
