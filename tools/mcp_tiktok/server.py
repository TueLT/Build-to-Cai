"""MCP server TikTok cho cAI (Spec 133): tài khoản TikTok (đăng video/ảnh, số liệu) và quảng cáo TikTok trên
`tools/connector_kit`.

Một server, hai product (mỗi product một mục danh mục cAI, một app phía TikTok):

- `tiktok-content`: tài khoản TikTok của doanh nghiệp (Login Kit + Content Posting API + Display API). Đọc hồ sơ, số
  liệu, video; đăng video, đăng ảnh, gửi bản nháp vào hộp thư của người tạo — mọi lệnh ghi qua thẻ duyệt của cAI, bản xem
  trước theo Content Sharing Guidelines của TikTok (tên tài khoản, quyền riêng tư người chọn, tương tác tắt sẵn, nhãn nội
  dung quảng bá, câu đồng ý của TikTok).
- `tiktok-ads`: nhà quảng cáo trên TikTok API for Business. Đọc nhà quảng cáo, chiến dịch, nhóm quảng cáo, báo cáo; tạo
  chiến dịch (luôn tắt), bật/tắt, đổi ngân sách — mọi lệnh ghi qua thẻ duyệt, bản xem trước nêu khoản chi (khối `spend`).

Tool trả JSON; lỗi `{"error": {"code", "message"}}` theo mã chung của kit (Spec 130 §4). Mọi tool nhận `account`
(bỏ trống = tài khoản mặc định). Tên tool theo họ để mục danh mục chỉ liệt kê tool của mình (`tool_prefixes`):
`tiktok_ads_*` cho `tiktok-ads`; còn lại (`tiktok_profile`, `tiktok_videos_*`, `tiktok_creator_*`, `tiktok_publish_*`,
`tiktok_upload_*`, `tiktok_post_*`, `tiktok_content_*`) cho `tiktok-content`.

Chế độ fake (`--fake` hoặc `CAI_TIKTOK_MCP_FAKE=1`): TikTok giả (`tiktok_sim.TikTokSim`), OAuth giả, file media tổng hợp,
không gọi TikTok; bị chặn khi `CAI_ENV=production`. Chạy: `npm run mcp:tiktok` (cổng 8771). Hướng dẫn:
docs/guides/tiktok-connector-setup.md.
"""

import argparse
import hashlib
import os
import re
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

HERE = Path(__file__).resolve().parent
for path in (HERE.parent, HERE):  # tools/ (connector_kit) và thư mục server (tiktok_api, tiktok_sim)
    if str(path) not in sys.path:
        sys.path.append(str(path))

from mcp.server.mcpserver import Context  # noqa: E402
from pydantic import Field  # noqa: E402

from connector_kit import errors  # noqa: E402
from connector_kit.accounts import AccessSession, AccountManager, StateSealer  # noqa: E402
from connector_kit.app import (  # noqa: E402
    PRIVATE_WRITE, PUBLISH, READ_ONLY, UPDATE_LIVE, AccountArg, ConnectorApp, ThreadedServer, check_bind_host,
    check_runtime, flag, idempotency_key, load_env_file, parse_json_arg, required_env, sealer_from_env,
)
from connector_kit.errors import ConnectorError  # noqa: E402
from connector_kit.fetch import VIDEO_TYPES, FetchedFile, SafeFetcher  # noqa: E402
from connector_kit.http import ProviderClient  # noqa: E402
from connector_kit.ledger import MemoryLedger, WriteLedger, ledger_from_env  # noqa: E402
from connector_kit.simulator import SimConsent  # noqa: E402
from connector_kit.vault import MemoryVault, TokenVault, vault_from_env  # noqa: E402

from tiktok_api import (  # noqa: E402
    ADS, CONTENT, PRODUCTS, BusinessApi, ContentApi, TikTokApps, TikTokBusinessProvider, TikTokLoginProvider,
    advertiser_status, provider_client,
)

DEFAULT_PORT = 8771
SLUG = "tiktok"
REPO_ROOT = HERE.parents[1]
FAKE_ENV = "CAI_TIKTOK_MCP_FAKE"
SHARED_TOKEN_ENV = "CAI_TIKTOK_MCP_SHARED_TOKEN"
REDIRECT_URI_ENV = "CAI_TIKTOK_MCP_REDIRECT_URI"
RETURN_URL_ENV = "CAI_TIKTOK_MCP_RETURN_URL"
CLIENT_KEY_ENV = "CAI_TIKTOK_CLIENT_KEY"
CLIENT_SECRET_ENV = "CAI_TIKTOK_CLIENT_SECRET"
ADS_APP_ID_ENV = "CAI_TIKTOK_ADS_APP_ID"
ADS_SECRET_ENV = "CAI_TIKTOK_ADS_SECRET"
ACCOUNTS_FILE_ENV = "CAI_TIKTOK_MCP_ACCOUNTS_FILE"
STORE_KEY_ENV = "CAI_TIKTOK_MCP_STORE_KEY"
ENV_FILE_ENV = "CAI_TIKTOK_MCP_ENV_FILE"
VERIFIED_PREFIXES_ENV = "CAI_TIKTOK_VERIFIED_URL_PREFIXES"
AUDITED_ENV = "CAI_TIKTOK_APP_AUDITED"
PUBLISH_WAIT_ENV = "CAI_TIKTOK_PUBLISH_WAIT_SECONDS"
MAX_VIDEO_MB_ENV = "CAI_TIKTOK_MAX_VIDEO_MB"
DEFAULT_ENV_FILE = REPO_ROOT / ".local" / "mcp_tiktok" / "server.env"
DEFAULT_ACCOUNTS_FILE = REPO_ROOT / ".local" / "mcp_tiktok" / "accounts.enc"
DEFAULT_REDIRECT_URI = f"http://127.0.0.1:{DEFAULT_PORT}/oauth/{SLUG}/callback"
DEFAULT_RETURN_URL = "http://localhost:5173/connections"
DEFAULT_PUBLISH_WAIT_SECONDS = 20.0
STATUS_POLL_SECONDS = 3.0
# Một lời gọi tool có trần CAI_MCP_TIMEOUT_SECONDS_CEILING (120 giây) ở nền tảng: tải file về tối đa FETCH_SECONDS, đẩy lên
# TikTok, rồi chờ trạng thái tối đa CAI_TIKTOK_PUBLISH_WAIT_SECONDS. File lớn hơn trần dùng URL thuộc tiền tố đã xác minh
# (TikTok tự kéo, không qua connector).
DEFAULT_MAX_VIDEO_MB = 250
FETCH_SECONDS = 45.0
# Đoạn tải lên (Content Posting API › Media Transfer Guide): 5–64 MB mỗi đoạn, đoạn cuối tới 128 MB, file dưới 5 MB gửi
# một lần. cAI dùng đoạn 10 MB (file dưới 10 MB gửi một lần) để giữ bộ nhớ thấp; đoạn cuối gộp phần dư (< 20 MB).
CHUNK_BYTES = 10 * 1024 * 1024
MAX_CHUNKS = 1000

PRIVACY_LEVELS = ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY")
PRIVACY_LABELS = {
    "PUBLIC_TO_EVERYONE": "Công khai: mọi người trên TikTok đều xem được",
    "MUTUAL_FOLLOW_FRIENDS": "Bạn bè: chỉ người theo dõi lẫn nhau với tài khoản",
    "FOLLOWER_OF_CREATOR": "Người theo dõi tài khoản",
    "SELF_ONLY": "Chỉ mình tôi (riêng tư)",
}
MUSIC_CONSENT = "Khi duyệt đăng, bạn đồng ý với Xác nhận sử dụng nhạc (Music Usage Confirmation) của TikTok"
BRANDED_CONSENT = " và Chính sách nội dung có thương hiệu (Branded Content Policy) của TikTok"
PROCESSING_NOTE = ("TikTok cần vài phút xử lý trước khi bài hiện trên hồ sơ; xem trạng thái bằng tiktok_post_status.")
VIDEO_FIELDS = ("id,title,video_description,create_time,cover_image_url,share_url,duration,like_count,comment_count,"
                "share_count,view_count")
PROFILE_FIELDS = ("open_id,union_id,avatar_url,display_name,username,bio_description,profile_deep_link,is_verified,"
                  "follower_count,following_count,likes_count,video_count")
MAX_TITLE_CHARS = 2200
MAX_PHOTO_TITLE_CHARS = 90
MAX_PHOTO_DESCRIPTION_CHARS = 4000
MAX_PHOTOS = 35

OBJECTIVES = ("REACH", "TRAFFIC", "VIDEO_VIEWS", "ENGAGEMENT", "LEAD_GENERATION", "APP_PROMOTION", "WEB_CONVERSIONS",
              "PRODUCT_SALES")
BUDGET_MODES = ("BUDGET_MODE_DAY", "BUDGET_MODE_TOTAL", "BUDGET_MODE_INFINITE")
CAMPAIGN_FIELDS = ["campaign_id", "campaign_name", "objective_type", "budget_mode", "budget", "operation_status",
                   "secondary_status", "create_time", "modify_time"]
ADGROUP_FIELDS = ["adgroup_id", "adgroup_name", "campaign_id", "budget_mode", "budget", "operation_status",
                  "secondary_status", "optimization_goal", "billing_event", "schedule_start_time",
                  "schedule_end_time"]
REPORT_LEVELS = {"advertiser": ("AUCTION_ADVERTISER", "advertiser_id"), "campaign": ("AUCTION_CAMPAIGN", "campaign_id"),
                 "ad_group": ("AUCTION_ADGROUP", "adgroup_id"), "ad": ("AUCTION_AD", "ad_id")}
REPORT_METRICS = ("spend", "impressions", "reach", "clicks", "ctr", "cpc", "cpm", "conversion", "cost_per_conversion")
MAX_METRICS = 20
# Báo cáo theo ngày tối đa 30 ngày mỗi lần (TikTok Reporting API); tổng hợp không theo ngày cho tới 365 ngày.
MAX_DAILY_RANGE_DAYS = 30
MAX_RANGE_DAYS = 365

ID_RE = re.compile(r"^[0-9]{1,30}$")
PUBLISH_ID_RE = re.compile(r"^[A-Za-z0-9_.~-]{1,128}$")
METRIC_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PageNumber = Annotated[int, Field(ge=1, le=1000, description="Trang (từ 1)")]
PageSize = Annotated[int, Field(ge=1, le=100, description="Số mục mỗi trang (1–100, mặc định 20)")]
AdvertiserArg = Annotated[str, Field(max_length=30, description=(
    "Id nhà quảng cáo TikTok (tiktok_ads_list_advertisers); để trống khi tài khoản chỉ có một"))]
Privacy = Annotated[Literal[*PRIVACY_LEVELS], Field(description=(
    "Ai xem được bài; bắt buộc chọn (không có mặc định) và phải nằm trong privacy_level_options của "
    "tiktok_creator_info. Người duyệt thấy lựa chọn này trên thẻ duyệt."))]
AiGenerated = Annotated[bool, Field(description=(
    "true nếu nội dung do AI tạo hoặc chỉnh sửa đáng kể (TikTok gắn nhãn AI-generated); bắt buộc khai"))]
AllowComment = Annotated[bool, Field(description="Cho phép bình luận (mặc định tắt theo hướng dẫn của TikTok)")]
BrandOrganic = Annotated[bool, Field(description=(
    "Quảng bá sản phẩm/dịch vụ của chính doanh nghiệp (TikTok gắn nhãn \"Promotional content\")"))]
BrandContent = Annotated[bool, Field(description=(
    "Hợp tác trả phí với thương hiệu khác (TikTok gắn nhãn \"Paid partnership\"; không đăng riêng tư được)"))]


# --- Kiểm đối số ---


def numeric_id(value: str, name: str) -> str:
    value = (value or "").strip()
    if not ID_RE.match(value):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name} phải là id TikTok dạng số")
    return value


def id_list(value: str, name: str, *, limit: int) -> list[str]:
    items = [item.strip() for item in re.split(r"[,\s]+", value or "") if item.strip()]
    if not items or len(items) > limit:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{name}: 1–{limit} id cách nhau dấu phẩy")
    return [numeric_id(item, name) for item in items]


def https_url(value: str, label: str) -> str:
    return SafeFetcher.check_url(value).geturl() if value else _missing(label)


def _missing(label: str) -> str:
    raise ConnectorError(errors.INVALID_ARGUMENT, f"thiếu {label}")


def date_arg(value: str, label: str) -> date:
    value = (value or "").strip()
    if not DATE_RE.match(value):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label} phải có dạng YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ConnectorError(errors.INVALID_ARGUMENT, f"{label} không phải ngày hợp lệ") from None


def metric_names(value: str) -> list[str]:
    picked = [item.strip() for item in (value or "").split(",") if item.strip()] or list(REPORT_METRICS)
    if len(picked) > MAX_METRICS or any(not METRIC_RE.match(item) for item in picked):
        raise ConnectorError(errors.INVALID_ARGUMENT, f"metrics: tối đa {MAX_METRICS} tên, chỉ chữ thường, số và _")
    return picked


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) theo luật của TikTok: số đoạn = size // chunk_size, đoạn cuối gộp phần dư."""
    if size < CHUNK_BYTES:
        return size, 1
    count = size // CHUNK_BYTES
    if count > MAX_CHUNKS:
        raise ConnectorError(errors.INVALID_ARGUMENT, "video quá lớn để tải lên TikTok")
    return CHUNK_BYTES, count


def request_id(account: str, key: str | None) -> str | None:
    """`request_id` chống trùng của Marketing API (chuỗi số int64) suy ra ổn định từ idempotency key của cAI."""
    if not key:
        return None
    return str(int(hashlib.sha256(f"{account}|{key}".encode("utf-8")).hexdigest()[:15], 16))


def money(value: Any) -> float | None:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    return amount if amount > 0 else None


# --- Ngữ cảnh chung ---


@dataclass
class TikTokRuntime:
    content: ContentApi
    ads: BusinessApi
    managers: dict[str, AccountManager]
    fetcher: Any
    verified_prefixes: tuple[str, ...] = ()
    audited: bool = False
    publish_wait: float = DEFAULT_PUBLISH_WAIT_SECONDS
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep

    def guarded(self, product: str, action: Callable[[AccessSession], dict[str, Any]], *, write: bool = False) -> \
            Callable[[AccessSession], dict[str, Any]]:
        """TikTok từ chối access token còn hạn trong cache (thu hồi sớm, xoay khóa): làm mới bằng refresh token đã lưu
        (kit lưu refresh token xoay vòng) rồi gọi lại đúng một lần. Refresh token bị thu hồi → `reauth_required`. Lời gọi
        bị từ chối vì token chưa được TikTok xử lý nên gọi lại an toàn, kể cả lệnh ghi."""
        manager = self.managers[product]

        def run(session: AccessSession) -> dict[str, Any]:
            try:
                return action(session)
            except ConnectorError as error:
                if error.code != errors.REAUTH_REQUIRED:
                    raise
            return action(manager.renew(session, write=write))

        return run

    def pulled(self, url: str) -> bool:
        return any(url.startswith(prefix) for prefix in self.verified_prefixes)

    # --- Nhà quảng cáo ---

    def advertisers(self, session: AccessSession) -> list[dict[str, Any]]:
        provider = self.managers[ADS].provider
        return provider.advertisers(session.token or "") if isinstance(provider, TikTokBusinessProvider) else []

    def advertiser(self, session: AccessSession, value: str) -> dict[str, Any]:
        if value.strip():
            advertiser = numeric_id(value, "advertiser_id")
            found = self.ads.get("/advertiser/info/", session.token, {
                "advertiser_ids": [advertiser], "fields": ["advertiser_id", "name", "currency", "timezone", "status"]
            }).get("list") or []
            if not found:
                raise ConnectorError(errors.NOT_FOUND, f"không có nhà quảng cáo {advertiser} trong quyền của tài khoản")
            return found[0]
        listed = self.advertisers(session)
        if len(listed) == 1:
            return listed[0]
        raise ConnectorError(errors.INVALID_ARGUMENT, f"cần advertiser_id: tài khoản có {len(listed)} nhà quảng cáo"
                             if listed else "tài khoản này chưa cấp quyền nhà quảng cáo nào cho cAI",
                             details={"advertisers": [{"advertiser_id": item.get("advertiser_id"),
                                                       "name": item.get("name"), "currency": item.get("currency")}
                                                      for item in listed[:20]]})

    def ads_object(self, session: AccessSession, advertiser: str, object_type: str, object_id: str) -> dict[str, Any]:
        target = numeric_id(object_id, "object_id")
        path, key, fields = (("/campaign/get/", "campaign_ids", CAMPAIGN_FIELDS) if object_type == "campaign"
                             else ("/adgroup/get/", "adgroup_ids", ADGROUP_FIELDS))
        found = self.ads.get(path, session.token, {"advertiser_id": advertiser, "filtering": {key: [target]},
                                                   "fields": fields, "page": 1, "page_size": 1}).get("list") or []
        if not found:
            raise ConnectorError(errors.NOT_FOUND, f"không có {'chiến dịch' if object_type == 'campaign' else 'nhóm quảng cáo'} "
                                                   f"{target} ở nhà quảng cáo {advertiser}")
        return found[0]


def profile_view(user: dict[str, Any]) -> dict[str, Any]:
    keys = ("open_id", "union_id", "display_name", "username", "avatar_url", "bio_description", "profile_deep_link",
            "is_verified", "follower_count", "following_count", "likes_count", "video_count")
    return {key: user.get(key) for key in keys if user.get(key) is not None}


def video_view(video: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "title", "video_description", "create_time", "duration", "cover_image_url", "share_url",
            "view_count", "like_count", "comment_count", "share_count")
    return {key: video.get(key) for key in keys if video.get(key) is not None}


def creator_view(info: dict[str, Any]) -> dict[str, Any]:
    return {"creator_nickname": info.get("creator_nickname"), "creator_username": info.get("creator_username"),
            "creator_avatar_url": info.get("creator_avatar_url"),
            "privacy_level_options": [str(item) for item in info.get("privacy_level_options") or []],
            "comment_disabled": bool(info.get("comment_disabled")), "duet_disabled": bool(info.get("duet_disabled")),
            "stitch_disabled": bool(info.get("stitch_disabled")),
            "max_video_post_duration_sec": info.get("max_video_post_duration_sec")}


def advertiser_view(item: dict[str, Any]) -> dict[str, Any]:
    return {"advertiser_id": str(item.get("advertiser_id") or ""), "name": item.get("name"),
            "currency": item.get("currency"), "timezone": item.get("timezone"),
            "status": advertiser_status(item.get("status")), "company": item.get("company"),
            "balance": item.get("balance")}


def budget_view(item: dict[str, Any], currency: str) -> dict[str, Any]:
    view = {key: item.get(key) for key in ("campaign_id", "campaign_name", "adgroup_id", "adgroup_name",
                                           "objective_type", "budget_mode", "operation_status", "secondary_status",
                                           "optimization_goal", "billing_event", "schedule_start_time",
                                           "schedule_end_time", "create_time") if item.get(key) is not None}
    view["budget"] = money(item.get("budget")) if item.get("budget_mode") != "BUDGET_MODE_INFINITE" else None
    return view | {"currency": currency}


# --- Kế hoạch lệnh ghi (dùng chung cho tool và bản xem trước) ---


@dataclass
class PostPlan:
    kind: str  # video | photo | draft_video | draft_photo
    creator: dict[str, Any]
    post_info: dict[str, Any]
    media: list[str]
    problems: list[str]
    warnings: list[str]


def post_plan(runtime: TikTokRuntime, kind: str, args: dict[str, Any], creator: dict[str, Any]) -> PostPlan:
    """Kiểm đối số và trạng thái người tạo theo Content Sharing Guidelines. `problems` (không đăng được: tài khoản không
    có lựa chọn riêng tư đó, tương tác bị tắt, nội dung thương hiệu để riêng tư…) chặn lệnh; `warnings` hiện trên thẻ."""
    problems: list[str] = []
    warnings: list[str] = []
    draft = kind.startswith("draft")
    if kind in ("video", "draft_video"):
        media = [https_url(str(args.get("video_url") or "").strip(), "video_url")]
    else:
        urls = parse_json_arg(str(args.get("photo_urls") or ""), "photo_urls", kind=list)
        if not 1 <= len(urls) <= MAX_PHOTOS or any(not isinstance(url, str) for url in urls):
            raise ConnectorError(errors.INVALID_ARGUMENT, f"photo_urls cần 1–{MAX_PHOTOS} URL ảnh")
        media = [https_url(url.strip(), "photo_urls") for url in urls]
        unverified = [url for url in media if not runtime.pulled(url)]
        if unverified:
            problems.append("TikTok chỉ nhận ảnh từ domain/tiền tố URL đã xác minh trong app TikTok "
                            f"({VERIFIED_PREFIXES_ENV}); URL chưa xác minh: {unverified[0]}")
    if draft:
        return PostPlan(kind, creator, {}, media, problems, warnings)
    title = str(args.get("title") or "")
    privacy = str(args.get("privacy_level") or "")
    options = [str(item) for item in creator.get("privacy_level_options") or []]
    if privacy not in PRIVACY_LEVELS:
        raise ConnectorError(errors.INVALID_ARGUMENT, "privacy_level phải là một trong " + ", ".join(PRIVACY_LEVELS))
    if options and privacy not in options:
        problems.append(f"tài khoản không có lựa chọn riêng tư {privacy}; chọn một trong: {', '.join(options)}")
    brand_organic, brand_content = bool(args.get("brand_organic")), bool(args.get("brand_content"))
    if brand_content and privacy == "SELF_ONLY":
        problems.append("nội dung hợp tác trả phí (Branded content) không đăng riêng tư được")
    allow = {name: bool(args.get(f"allow_{name}")) for name in (("comment",) if kind == "photo"
                                                                 else ("comment", "duet", "stitch"))}
    for name, wanted in allow.items():
        if wanted and creator.get(f"{name}_disabled"):
            problems.append(f"tài khoản đã tắt {name} trong cài đặt TikTok; không bật được cho bài này")
    if not runtime.audited and privacy != "SELF_ONLY":
        problems.append("app TikTok của cAI chưa qua kiểm duyệt nội dung (audit): TikTok chỉ cho đăng bài riêng tư "
                        "(SELF_ONLY) cho tới khi app được duyệt")
    if kind == "video":
        if len(title) > MAX_TITLE_CHARS:
            raise ConnectorError(errors.INVALID_ARGUMENT, f"title dài quá {MAX_TITLE_CHARS} ký tự")
        info: dict[str, Any] = {"title": title, "privacy_level": privacy, "disable_comment": not allow["comment"],
                                "disable_duet": not allow["duet"], "disable_stitch": not allow["stitch"],
                                "brand_organic_toggle": brand_organic, "brand_content_toggle": brand_content,
                                "is_aigc": bool(args.get("ai_generated"))}
        cover = int(args.get("cover_timestamp_ms") or 0)
        if cover > 0:
            info["video_cover_timestamp_ms"] = cover
        limit = creator.get("max_video_post_duration_sec")
        if isinstance(limit, int) and limit > 0:
            warnings.append(f"Tài khoản này đăng được video dài tối đa {limit} giây; video dài hơn sẽ bị TikTok từ chối.")
    else:
        description = str(args.get("description") or "")
        if len(title) > MAX_PHOTO_TITLE_CHARS or len(description) > MAX_PHOTO_DESCRIPTION_CHARS:
            raise ConnectorError(errors.INVALID_ARGUMENT, f"title tối đa {MAX_PHOTO_TITLE_CHARS} ký tự, description tối "
                                                          f"đa {MAX_PHOTO_DESCRIPTION_CHARS}")
        info = {"title": title, "description": description, "privacy_level": privacy,
                "disable_comment": not allow["comment"], "auto_add_music": bool(args.get("auto_add_music")),
                "brand_organic_toggle": brand_organic, "brand_content_toggle": brand_content}
    if brand_organic and brand_content:
        warnings.append('TikTok gắn nhãn "Paid partnership" cho bài (gồm cả nội dung của chính doanh nghiệp).')
    elif brand_content:
        warnings.append('TikTok gắn nhãn "Paid partnership" cho bài.')
    elif brand_organic:
        warnings.append('TikTok gắn nhãn "Promotional content" cho bài.')
    warnings.append(MUSIC_CONSENT + (BRANDED_CONSENT if brand_content else "") + ".")
    warnings.append(PROCESSING_NOTE)
    return PostPlan(kind, creator, info, media, problems, warnings)


def blocked(plan: PostPlan) -> None:
    if plan.problems:
        raise ConnectorError(errors.INVALID_ARGUMENT, "; ".join(plan.problems))


def source_for(runtime: TikTokRuntime, url: str) -> tuple[dict[str, Any], FetchedFile | None]:
    """Nguồn video: URL đã xác minh → TikTok tự tải (PULL_FROM_URL); còn lại connector tải về an toàn rồi đẩy lên
    (FILE_UPLOAD), nên agent dùng được link file công khai bất kỳ."""
    if runtime.pulled(url):
        return {"source": "PULL_FROM_URL", "video_url": url}, None
    fetched = runtime.fetcher.fetch(url, allowed=VIDEO_TYPES)
    chunk, count = chunk_plan(fetched.size)
    return {"source": "FILE_UPLOAD", "video_size": fetched.size, "chunk_size": chunk,
            "total_chunk_count": count}, fetched


def upload_file(runtime: TikTokRuntime, upload_url: str, fetched: FetchedFile, source: dict[str, Any]) -> None:
    chunk, count = int(source["chunk_size"]), int(source["total_chunk_count"])
    for index in range(count):
        start = index * chunk
        end = fetched.size - 1 if index == count - 1 else start + chunk - 1
        runtime.content.upload(upload_url, fetched.read_range(start, end), start=start, total=fetched.size,
                               content_type=fetched.content_type)


def wait_status(runtime: TikTokRuntime, token: str, publish_id: str) -> dict[str, Any]:
    """Chờ TikTok xử lý tối đa `publish_wait` giây; trả trạng thái mới nhất (có thể vẫn đang xử lý)."""
    deadline = runtime.clock() + runtime.publish_wait
    while True:
        status = runtime.content.call("POST", "/v2/post/publish/status/fetch/", token, body={"publish_id": publish_id})
        state = str(status.get("status") or "")
        if state in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED") or runtime.clock() >= deadline:
            return status
        runtime.sleep(STATUS_POLL_SECONDS)


def status_view(publish_id: str, status: dict[str, Any]) -> dict[str, Any]:
    state = str(status.get("status") or "")
    view: dict[str, Any] = {"publish_id": publish_id, "status": state}
    posts = status.get("publicaly_available_post_id") or []
    if posts:
        view["post_ids"] = [str(item) for item in posts]
    if status.get("fail_reason"):
        view["fail_reason"] = status["fail_reason"]
    for key in ("uploaded_bytes", "downloaded_bytes"):
        if status.get(key) is not None:
            view[key] = status[key]
    view["note"] = {"PUBLISH_COMPLETE": "Đã đăng.",
                    "SEND_TO_USER_INBOX": "Đã gửi vào hộp thư TikTok của người tạo; họ chỉnh và đăng trong ứng dụng.",
                    "FAILED": "TikTok không đăng được."}.get(state, PROCESSING_NOTE)
    return view


def finish(runtime: TikTokRuntime, session: AccessSession, publish_id: str) -> dict[str, Any]:
    status = status_view(publish_id, wait_status(runtime, session.token or "", publish_id))
    if status["status"] == "FAILED":
        raise ConnectorError(errors.PROVIDER_ERROR, f"TikTok không đăng được ({status.get('fail_reason') or 'không rõ'})"
                                                    "; không có bài nào được đăng", details={"publish_id": publish_id})
    return status


def campaign_request(runtime: TikTokRuntime, session: AccessSession,
                     args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    advertiser = runtime.advertiser(session, str(args.get("advertiser_id") or ""))
    mode = str(args.get("budget_mode") or "")
    if mode not in BUDGET_MODES:
        raise ConnectorError(errors.INVALID_ARGUMENT, "budget_mode phải là " + ", ".join(BUDGET_MODES))
    budget = float(args.get("budget") or 0)
    if mode == "BUDGET_MODE_INFINITE":
        if budget:
            raise ConnectorError(errors.INVALID_ARGUMENT, "BUDGET_MODE_INFINITE không có budget (ngân sách đặt ở nhóm "
                                                          "quảng cáo)")
    elif not 0 < budget <= 1e12:
        raise ConnectorError(errors.INVALID_ARGUMENT, "budget phải lớn hơn 0 (đơn vị chính của tiền tệ nhà quảng cáo)")
    objective = str(args.get("objective_type") or "")
    if objective not in OBJECTIVES:
        raise ConnectorError(errors.INVALID_ARGUMENT, "objective_type phải là " + ", ".join(OBJECTIVES))
    body: dict[str, Any] = {"advertiser_id": str(advertiser.get("advertiser_id")),
                            "campaign_name": str(args.get("name") or "")[:512], "objective_type": objective,
                            "budget_mode": mode, "operation_status": "DISABLE"}
    if mode != "BUDGET_MODE_INFINITE":
        body["budget"] = budget
    return advertiser, body


def spend_block(advertiser: dict[str, Any], *, daily: float | None = None, lifetime: float | None = None,
                note: str) -> dict[str, Any]:
    """Khoản chi cam kết (Spec 132 §4, Spec 135): ngân sách ngày → trần tháng ước tính 30,4 ngày. Marketing API của
    TikTok dùng đơn vị chính của tiền tệ nhà quảng cáo."""
    monthly = round(daily * 30.4, 2) if daily else lifetime
    return {"ad_account_id": str(advertiser.get("advertiser_id") or ""), "currency": str(advertiser.get("currency")
                                                                                         or ""),
            "daily_budget": daily, "lifetime_budget": lifetime, "monthly_max": monthly, "account_spend_cap": None,
            "amount_spent": None, "note": note}


def budget_split(mode: str, amount: float | None) -> tuple[float | None, float | None]:
    if mode == "BUDGET_MODE_DAY":
        return amount, None
    if mode == "BUDGET_MODE_TOTAL":
        return None, amount
    return None, None


# --- Server ---


def build_connector(runtime: TikTokRuntime, token: str, *, return_url: str = DEFAULT_RETURN_URL,
                    fake: SimConsent | None = None, ledger: WriteLedger | None = None) -> ConnectorApp:
    content, ads = runtime.content, runtime.ads

    def assets_content(session: AccessSession, kind: str | None) -> list[dict[str, Any]]:
        user = content.user_info(session.token or "", "open_id,display_name,username")
        found = [{"id": str(user.get("open_id") or ""), "kind": "tiktok_account",
                  "name": f"@{user['username']}" if user.get("username") else str(user.get("display_name") or "")}]
        return [item for item in found if kind is None or item["kind"] == kind]

    def assets_ads(session: AccessSession, kind: str | None) -> list[dict[str, Any]]:
        provider = runtime.managers[ADS].provider
        found = provider.assets(session.token or "") if isinstance(provider, TikTokBusinessProvider) else []
        return [item for item in found if kind is None or item["kind"] == kind]

    connector = ConnectorApp(name="cai-tiktok", version="1.0.0", products=runtime.managers, token=token,
                             return_url=return_url, fake=fake, ledger=ledger,
                             assets={CONTENT: assets_content, ADS: assets_ads}, slug=SLUG)
    server = connector.server

    def read(ctx: Context, product: str, account: str, action: Callable[[AccessSession], dict[str, Any]]):
        return connector.read(ctx, product, account, runtime.guarded(product, action))

    def write(ctx: Context, product: str, account: str, tool: str, args: dict[str, Any],
              action: Callable[[AccessSession], dict[str, Any]]):
        return connector.write(ctx, product, account, tool, args, runtime.guarded(product, action, write=True))

    # ---------- Tài khoản TikTok ----------

    @server.tool(name="tiktok_profile", description=(
        "Hồ sơ tài khoản TikTok đã kết nối: tên hiển thị, username, mô tả, link hồ sơ, đã xác minh chưa, số người theo "
        "dõi, đang theo dõi, lượt thích và số video."), annotations=READ_ONLY)
    def tiktok_profile(ctx: Context, account: AccountArg = ""):
        return read(ctx, CONTENT, account, lambda session: {
            "profile": profile_view(content.user_info(session.token or "", PROFILE_FIELDS))})

    @server.tool(name="tiktok_videos_list", description=(
        "Video đã đăng của tài khoản, mới nhất trước: id, tiêu đề, mô tả, thời gian (Unix giây), thời lượng, link chia "
        "sẻ, lượt xem, thích, bình luận, chia sẻ. Trang sau: truyền next_cursor vào cursor."), annotations=READ_ONLY)
    def tiktok_videos_list(ctx: Context, limit: Annotated[int, Field(ge=1, le=20, description=(
                               "Số video tối đa (1–20, mặc định 20)"))] = 20,
                           cursor: Annotated[int, Field(ge=0, description=(
                               "next_cursor của lần gọi trước (0 = trang đầu)"))] = 0, account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            body: dict[str, Any] = {"max_count": limit}
            if cursor:
                body["cursor"] = cursor
            data = content.call("POST", "/v2/video/list/", session.token or "", query={"fields": VIDEO_FIELDS},
                                body=body)
            videos = [video_view(item) for item in data.get("videos") or [] if isinstance(item, dict)]
            return {"videos": videos, "has_more": bool(data.get("has_more")),
                    "next_cursor": data.get("cursor") if data.get("has_more") else None}

        return read(ctx, CONTENT, account, action)

    @server.tool(name="tiktok_videos_query", description=(
        "Số liệu mới nhất của tối đa 20 video theo id (từ tiktok_videos_list): lượt xem, thích, bình luận, chia sẻ, link."),
        annotations=READ_ONLY)
    def tiktok_videos_query(ctx: Context, video_ids: Annotated[str, Field(min_length=1, max_length=700, description=(
                                "Id video cách nhau dấu phẩy (tối đa 20)"))], account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            ids = id_list(video_ids, "video_ids", limit=20)
            data = content.call("POST", "/v2/video/query/", session.token or "", query={"fields": VIDEO_FIELDS},
                                body={"filters": {"video_ids": ids}})
            return {"videos": [video_view(item) for item in data.get("videos") or [] if isinstance(item, dict)]}

        return read(ctx, CONTENT, account, action)

    @server.tool(name="tiktok_creator_info", description=(
        "Gọi trước khi đăng: tên và username tài khoản sẽ đăng, các chế độ riêng tư được phép (privacy_level_options), "
        "bình luận/duet/stitch có bị tắt trong cài đặt không, thời lượng video tối đa. Lỗi spam_risk/banned nghĩa là "
        "TikTok đang không cho tài khoản này đăng."), annotations=READ_ONLY)
    def tiktok_creator_info(ctx: Context, account: AccountArg = ""):
        return read(ctx, CONTENT, account, lambda session: {
            "creator": creator_view(content.creator_info(session.token or ""))})

    @server.tool(name="tiktok_publish_video", description=(
        "Đăng một video lên tài khoản TikTok. video_url: link https tới file MP4/MOV/WebM (connector tải về rồi đẩy lên "
        "TikTok; URL thuộc tiền tố đã xác minh thì TikTok tự tải). Chọn privacy_level trong privacy_level_options của "
        "tiktok_creator_info; bình luận/duet/stitch tắt nếu không yêu cầu bật; khai ai_generated và nội dung quảng bá "
        "(brand_organic: sản phẩm của chính doanh nghiệp; brand_content: hợp tác trả phí). Trả publish_id và trạng thái "
        "(TikTok xử lý vài phút: xem tiktok_post_status). Chạy sau khi người duyệt."), annotations=PUBLISH)
    def tiktok_publish_video(ctx: Context, video_url: Annotated[str, Field(min_length=8, max_length=2000)],
                             privacy_level: Privacy, ai_generated: AiGenerated,
                             title: Annotated[str, Field(max_length=MAX_TITLE_CHARS, description=(
                                 "Chú thích của video (hashtag, @nhắc tên), tối đa 2200 ký tự"))] = "",
                             allow_comment: AllowComment = False,
                             allow_duet: Annotated[bool, Field(description="Cho phép duet (mặc định tắt)")] = False,
                             allow_stitch: Annotated[bool, Field(description="Cho phép stitch (mặc định tắt)")] = False,
                             brand_organic: BrandOrganic = False, brand_content: BrandContent = False,
                             cover_timestamp_ms: Annotated[int, Field(ge=0, description=(
                                 "Khung hình làm ảnh bìa (mili giây từ đầu video; 0 = TikTok chọn)"))] = 0,
                             account: AccountArg = ""):
        args = {"video_url": video_url, "title": title, "privacy_level": privacy_level, "ai_generated": ai_generated,
                "allow_comment": allow_comment, "allow_duet": allow_duet, "allow_stitch": allow_stitch,
                "brand_organic": brand_organic, "brand_content": brand_content,
                "cover_timestamp_ms": cover_timestamp_ms}

        def action(session: AccessSession) -> dict[str, Any]:
            token = session.token or ""
            plan = post_plan(runtime, "video", args, content.creator_info(token))
            blocked(plan)
            source, fetched = source_for(runtime, plan.media[0])
            try:
                started = content.call("POST", "/v2/post/publish/video/init/", token, write=True,
                                       body={"post_info": plan.post_info, "source_info": source})
                publish_id = str(started.get("publish_id") or "")
                if fetched is not None:
                    upload_file(runtime, str(started.get("upload_url") or ""), fetched, source)
            finally:
                if fetched is not None:
                    fetched.close()
            return finish(runtime, session, publish_id) | {"privacy_level": privacy_level,
                                                           "source": source["source"]}

        return write(ctx, CONTENT, account, "tiktok_publish_video", args, action)

    @server.tool(name="tiktok_publish_photos", description=(
        "Đăng bài ảnh (1–35 ảnh JPEG/WebP) lên TikTok. TikTok tự tải ảnh nên URL phải thuộc tiền tố đã xác minh trong "
        "app TikTok. title tối đa 90 ký tự, description tối đa 4000. Quy tắc riêng tư, bình luận và nội dung quảng bá "
        "như tiktok_publish_video. Chạy sau khi người duyệt."), annotations=PUBLISH)
    def tiktok_publish_photos(ctx: Context, photo_urls: Annotated[str, Field(min_length=10, max_length=72000, description=(
                                  'JSON mảng URL ảnh, ví dụ ["https://media.example.com/1.jpg"]'))],
                              privacy_level: Privacy,
                              title: Annotated[str, Field(max_length=MAX_PHOTO_TITLE_CHARS)] = "",
                              description: Annotated[str, Field(max_length=MAX_PHOTO_DESCRIPTION_CHARS)] = "",
                              cover_index: Annotated[int, Field(ge=0, le=MAX_PHOTOS - 1, description=(
                                  "Ảnh bìa (vị trí trong photo_urls, từ 0)"))] = 0,
                              allow_comment: AllowComment = False,
                              auto_add_music: Annotated[bool, Field(description="TikTok tự thêm nhạc nền")] = False,
                              brand_organic: BrandOrganic = False, brand_content: BrandContent = False,
                              account: AccountArg = ""):
        args = {"photo_urls": photo_urls, "title": title, "description": description, "privacy_level": privacy_level,
                "cover_index": cover_index, "allow_comment": allow_comment, "auto_add_music": auto_add_music,
                "brand_organic": brand_organic, "brand_content": brand_content}

        def action(session: AccessSession) -> dict[str, Any]:
            token = session.token or ""
            plan = post_plan(runtime, "photo", args, content.creator_info(token))
            blocked(plan)
            if cover_index >= len(plan.media):
                raise ConnectorError(errors.INVALID_ARGUMENT, "cover_index lớn hơn số ảnh")
            started = content.call("POST", "/v2/post/publish/content/init/", token, write=True, body={
                "post_info": plan.post_info, "post_mode": "DIRECT_POST", "media_type": "PHOTO",
                "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": cover_index,
                                "photo_images": plan.media}})
            return finish(runtime, session, str(started.get("publish_id") or "")) | {"privacy_level": privacy_level}

        return write(ctx, CONTENT, account, "tiktok_publish_photos", args, action)

    @server.tool(name="tiktok_upload_draft", description=(
        "Gửi video (video_url) hoặc ảnh (photo_urls, URL đã xác minh) vào hộp thư TikTok của người tạo dưới dạng bản "
        "nháp: không công khai, người tạo tự viết chú thích, chọn quyền riêng tư và đăng trong ứng dụng TikTok. Tối đa 5 "
        "bản nháp chờ trong 24 giờ. Chạy sau khi người duyệt."), annotations=PRIVATE_WRITE)
    def tiktok_upload_draft(ctx: Context, video_url: Annotated[str, Field(max_length=2000)] = "",
                            photo_urls: Annotated[str, Field(max_length=72000, description=(
                                "JSON mảng URL ảnh (thay cho video_url)"))] = "",
                            account: AccountArg = ""):
        args = {"video_url": video_url, "photo_urls": photo_urls}

        def action(session: AccessSession) -> dict[str, Any]:
            token = session.token or ""
            plan = draft_plan(runtime, args)
            blocked(plan)
            if plan.kind == "draft_photo":
                started = content.call("POST", "/v2/post/publish/content/init/", token, write=True, body={
                    "post_info": {}, "post_mode": "MEDIA_UPLOAD", "media_type": "PHOTO",
                    "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": plan.media}})
                return finish(runtime, session, str(started.get("publish_id") or ""))
            source, fetched = source_for(runtime, plan.media[0])
            try:
                started = content.call("POST", "/v2/post/publish/inbox/video/init/", token, write=True,
                                       body={"source_info": source})
                if fetched is not None:
                    upload_file(runtime, str(started.get("upload_url") or ""), fetched, source)
            finally:
                if fetched is not None:
                    fetched.close()
            return finish(runtime, session, str(started.get("publish_id") or ""))

        return write(ctx, CONTENT, account, "tiktok_upload_draft", args, action)

    @server.tool(name="tiktok_post_status", description=(
        "Trạng thái một lượt đăng/gửi bản nháp theo publish_id: PROCESSING_UPLOAD, PROCESSING_DOWNLOAD, "
        "SEND_TO_USER_INBOX, PUBLISH_COMPLETE (kèm post_ids khi bài công khai) hoặc FAILED (kèm fail_reason)."),
        annotations=READ_ONLY)
    def tiktok_post_status(ctx: Context, publish_id: Annotated[str, Field(min_length=1, max_length=128)],
                           account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            if not PUBLISH_ID_RE.match(publish_id):
                raise ConnectorError(errors.INVALID_ARGUMENT, "publish_id không hợp lệ")
            status = content.call("POST", "/v2/post/publish/status/fetch/", session.token or "",
                                  body={"publish_id": publish_id})
            return status_view(publish_id, status)

        return read(ctx, CONTENT, account, action)

    # ---------- Quảng cáo TikTok ----------

    @server.tool(name="tiktok_ads_list_advertisers", description=(
        "Nhà quảng cáo (tài khoản quảng cáo TikTok) mà tài khoản đã kết nối cấp quyền cho cAI: advertiser_id, tên, tiền "
        "tệ, múi giờ, trạng thái, số dư."), annotations=READ_ONLY)
    def tiktok_ads_list_advertisers(ctx: Context, account: AccountArg = ""):
        return read(ctx, ADS, account, lambda session: {
            "advertisers": [advertiser_view(item) for item in runtime.advertisers(session)]})

    @server.tool(name="tiktok_ads_list_campaigns", description=(
        "Chiến dịch của một nhà quảng cáo: id, tên, mục tiêu, loại và mức ngân sách (đơn vị chính của tiền tệ), trạng "
        "thái bật/tắt và trạng thái phân phối."), annotations=READ_ONLY)
    def tiktok_ads_list_campaigns(ctx: Context, advertiser_id: AdvertiserArg = "", page: PageNumber = 1,
                                  page_size: PageSize = 20, account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            advertiser = runtime.advertiser(session, advertiser_id)
            currency = str(advertiser.get("currency") or "")
            data = ads.get("/campaign/get/", session.token, {"advertiser_id": advertiser["advertiser_id"],
                                                            "fields": CAMPAIGN_FIELDS, "page": page,
                                                            "page_size": page_size})
            return {"advertiser_id": str(advertiser["advertiser_id"]), "currency": currency,
                    "campaigns": [budget_view(item, currency) for item in data.get("list") or []],
                    "page_info": data.get("page_info") or {}}

        return read(ctx, ADS, account, action)

    @server.tool(name="tiktok_ads_list_ad_groups", description=(
        "Nhóm quảng cáo của một nhà quảng cáo (lọc theo campaign_id nếu có): id, tên, chiến dịch, ngân sách, trạng thái, "
        "mục tiêu tối ưu, lịch chạy."), annotations=READ_ONLY)
    def tiktok_ads_list_ad_groups(ctx: Context, advertiser_id: AdvertiserArg = "",
                                  campaign_id: Annotated[str, Field(max_length=30)] = "", page: PageNumber = 1,
                                  page_size: PageSize = 20, account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            advertiser = runtime.advertiser(session, advertiser_id)
            currency = str(advertiser.get("currency") or "")
            params: dict[str, Any] = {"advertiser_id": advertiser["advertiser_id"], "fields": ADGROUP_FIELDS,
                                      "page": page, "page_size": page_size}
            if campaign_id.strip():
                params["filtering"] = {"campaign_ids": [numeric_id(campaign_id, "campaign_id")]}
            data = ads.get("/adgroup/get/", session.token, params)
            return {"advertiser_id": str(advertiser["advertiser_id"]), "currency": currency,
                    "ad_groups": [budget_view(item, currency) for item in data.get("list") or []],
                    "page_info": data.get("page_info") or {}}

        return read(ctx, ADS, account, action)

    @server.tool(name="tiktok_ads_report", description=(
        "Báo cáo hiệu quả quảng cáo (Reporting API, BASIC) theo cấp advertiser/campaign/ad_group/ad trong khoảng ngày "
        "(theo múi giờ nhà quảng cáo): spend (đơn vị chính của tiền tệ), impressions, reach, clicks, ctr, cpc, cpm, "
        "conversion… by_day = tách theo ngày (tối đa 30 ngày)."), annotations=READ_ONLY)
    def tiktok_ads_report(ctx: Context, start_date: Annotated[str, Field(min_length=10, max_length=10)],
                          end_date: Annotated[str, Field(min_length=10, max_length=10)],
                          level: Literal["advertiser", "campaign", "ad_group", "ad"] = "campaign",
                          advertiser_id: AdvertiserArg = "",
                          metrics: Annotated[str, Field(max_length=800, description=(
                              "Tên metric cách nhau dấu phẩy; để trống = bộ mặc định"))] = "",
                          by_day: bool = False, page: PageNumber = 1, page_size: PageSize = 50,
                          account: AccountArg = ""):
        def action(session: AccessSession) -> dict[str, Any]:
            start, end = date_arg(start_date, "start_date"), date_arg(end_date, "end_date")
            span = (end - start).days
            limit = MAX_DAILY_RANGE_DAYS if by_day else MAX_RANGE_DAYS
            if span < 0 or span >= limit:
                raise ConnectorError(errors.INVALID_ARGUMENT, f"khoảng ngày phải từ 1 tới {limit} ngày (end_date không "
                                                              "trước start_date)")
            advertiser = runtime.advertiser(session, advertiser_id)
            data_level, dimension = REPORT_LEVELS[level]
            dimensions = [dimension] + (["stat_time_day"] if by_day else [])
            data = ads.get("/report/integrated/get/", session.token, {
                "advertiser_id": advertiser["advertiser_id"], "report_type": "BASIC", "data_level": data_level,
                "dimensions": dimensions, "metrics": metric_names(metrics), "start_date": start.isoformat(),
                "end_date": end.isoformat(), "page": page, "page_size": page_size})
            rows = [{"dimensions": row.get("dimensions") or {}, "metrics": row.get("metrics") or {}}
                    for row in data.get("list") or [] if isinstance(row, dict)]
            return {"advertiser_id": str(advertiser["advertiser_id"]), "currency": advertiser.get("currency"),
                    "rows": rows, "page_info": data.get("page_info") or {},
                    "note": "spend theo đơn vị chính của tiền tệ nhà quảng cáo; ngày theo múi giờ nhà quảng cáo"}

        return read(ctx, ADS, account, action)

    @server.tool(name="tiktok_ads_create_campaign", description=(
        "Tạo chiến dịch mới ở trạng thái TẮT (không chi tiền cho tới khi bật bằng tiktok_ads_set_status). budget_mode: "
        "BUDGET_MODE_DAY (ngân sách ngày), BUDGET_MODE_TOTAL (trọn đời) hoặc BUDGET_MODE_INFINITE (ngân sách đặt ở nhóm "
        "quảng cáo, không có budget); budget theo đơn vị chính của tiền tệ nhà quảng cáo. Chạy sau khi người duyệt."),
        annotations=PUBLISH)
    def tiktok_ads_create_campaign(ctx: Context, name: Annotated[str, Field(min_length=1, max_length=512)],
                                   objective_type: Literal[*OBJECTIVES], budget_mode: Literal[*BUDGET_MODES],
                                   budget: Annotated[float, Field(ge=0)] = 0, advertiser_id: AdvertiserArg = "",
                                   account: AccountArg = ""):
        args = {"advertiser_id": advertiser_id, "name": name, "objective_type": objective_type,
                "budget_mode": budget_mode, "budget": budget}
        dedupe = request_id(account, idempotency_key(ctx))

        def action(session: AccessSession) -> dict[str, Any]:
            advertiser, body = campaign_request(runtime, session, args)
            if dedupe:
                body["request_id"] = dedupe
            created = ads.post("/campaign/create/", session.token, body)
            return {"advertiser_id": body["advertiser_id"], "campaign_id": str(created.get("campaign_id") or ""),
                    "operation_status": "DISABLE", "currency": advertiser.get("currency")}

        return write(ctx, ADS, account, "tiktok_ads_create_campaign", args, action)

    @server.tool(name="tiktok_ads_set_status", description=(
        "Bật (ENABLE) hoặc tắt (DISABLE) một chiến dịch hoặc nhóm quảng cáo. Bật là bắt đầu chi tiền theo ngân sách; "
        "thẻ duyệt hiện khoản chi cam kết. Chạy sau khi người duyệt."), annotations=UPDATE_LIVE)
    def tiktok_ads_set_status(ctx: Context, object_type: Literal["campaign", "ad_group"],
                              object_id: Annotated[str, Field(min_length=1, max_length=30)],
                              status: Literal["ENABLE", "DISABLE"], advertiser_id: AdvertiserArg = "",
                              account: AccountArg = ""):
        args = {"advertiser_id": advertiser_id, "object_type": object_type, "object_id": object_id, "status": status}

        def action(session: AccessSession) -> dict[str, Any]:
            advertiser = runtime.advertiser(session, advertiser_id)
            target = numeric_id(object_id, "object_id")
            path, key = (("/campaign/status/update/", "campaign_ids") if object_type == "campaign"
                         else ("/adgroup/status/update/", "adgroup_ids"))
            ads.post(path, session.token, {"advertiser_id": str(advertiser["advertiser_id"]), key: [target],
                                           "operation_status": status}, retry_safe=True)
            return {"advertiser_id": str(advertiser["advertiser_id"]), "object_type": object_type,
                    "object_id": target, "operation_status": status}

        return write(ctx, ADS, account, "tiktok_ads_set_status", args, action)

    @server.tool(name="tiktok_ads_update_budget", description=(
        "Đổi mức ngân sách (đơn vị chính của tiền tệ nhà quảng cáo) của một chiến dịch hoặc nhóm quảng cáo đang có ngân "
        "sách ngày/trọn đời (không đổi được loại ngân sách). Chạy sau khi người duyệt."), annotations=UPDATE_LIVE)
    def tiktok_ads_update_budget(ctx: Context, object_type: Literal["campaign", "ad_group"],
                                 object_id: Annotated[str, Field(min_length=1, max_length=30)],
                                 budget: Annotated[float, Field(description="Mức mới (> 0)")],
                                 advertiser_id: AdvertiserArg = "",
                                 account: AccountArg = ""):
        args = {"advertiser_id": advertiser_id, "object_type": object_type, "object_id": object_id, "budget": budget}

        def action(session: AccessSession) -> dict[str, Any]:
            advertiser, current = budget_target(runtime, session, args)
            advertiser_id_value = str(advertiser["advertiser_id"])
            target = numeric_id(object_id, "object_id")
            if object_type == "campaign":
                ads.post("/campaign/update/", session.token, {"advertiser_id": advertiser_id_value,
                                                              "campaign_id": target, "budget": budget},
                         retry_safe=True)
            else:
                ads.post("/adgroup/budget/update/", session.token, {"advertiser_id": advertiser_id_value,
                                                                    "budget": [{"adgroup_id": target,
                                                                                "budget": budget}]}, retry_safe=True)
            return {"advertiser_id": advertiser_id_value, "object_type": object_type, "object_id": target,
                    "budget_mode": current.get("budget_mode"), "budget": budget,
                    "currency": advertiser.get("currency")}

        return write(ctx, ADS, account, "tiktok_ads_update_budget", args, action)

    connector.register_list_accounts("tiktok_content_list_accounts", CONTENT)
    connector.register_list_accounts("tiktok_ads_list_accounts", ADS)
    register_previews(connector, runtime)
    return connector


def draft_plan(runtime: TikTokRuntime, args: dict[str, Any]) -> PostPlan:
    video, photos = str(args.get("video_url") or "").strip(), str(args.get("photo_urls") or "").strip()
    if bool(video) == bool(photos):
        raise ConnectorError(errors.INVALID_ARGUMENT, "cần đúng một trong video_url, photo_urls")
    return post_plan(runtime, "draft_video" if video else "draft_photo", args, {})


def budget_target(runtime: TikTokRuntime, session: AccessSession,
                  args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    if not 0 < float(args.get("budget") or 0) <= 1e12:
        raise ConnectorError(errors.INVALID_ARGUMENT, "budget phải lớn hơn 0 (đơn vị chính của tiền tệ nhà quảng cáo)")
    advertiser = runtime.advertiser(session, str(args.get("advertiser_id") or ""))
    current = runtime.ads_object(session, str(advertiser["advertiser_id"]), str(args.get("object_type") or ""),
                                 str(args.get("object_id") or ""))
    if current.get("budget_mode") not in ("BUDGET_MODE_DAY", "BUDGET_MODE_TOTAL"):
        raise ConnectorError(errors.INVALID_ARGUMENT, "đối tượng không có ngân sách ngày/trọn đời để đổi (ngân sách nằm "
                                                      "ở cấp khác)")
    return advertiser, current


# --- Bản xem trước cho thẻ duyệt ---


def register_previews(connector: ConnectorApp, runtime: TikTokRuntime) -> None:
    content = runtime.content

    def creator_or_block(token: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        try:
            return content.creator_info(token), None
        except ConnectorError as error:
            if error.code in (errors.RATE_LIMITED, errors.PERMISSION_DENIED):
                # Tài khoản đang bị TikTok chặn đăng / chạm trần: nói rõ trên thẻ thay vì để người duyệt bấm vô ích.
                return None, {"code": error.code, "message": error.message}
            raise

    def post_preview(kind: str, session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        creator, stop = creator_or_block(session.token or "")
        plan = post_plan(runtime, kind, args, creator or {})
        username = str((creator or {}).get("creator_username") or "")
        nickname = str((creator or {}).get("creator_nickname") or "")
        name = f"@{username}" + (f" ({nickname})" if nickname else "") if username else session.label
        privacy = str(args.get("privacy_level") or "")
        info = plan.post_info
        changes = [{"cell": "tài khoản", "before": "", "after": name},
                   {"cell": "tiêu đề" if kind == "photo" else "chú thích", "before": "", "after": info.get("title", "")}]
        if kind == "photo":
            changes.append({"cell": "mô tả", "before": "", "after": info.get("description", "")})
            changes += [{"cell": f"ảnh {index + 1}", "before": "", "after": url} for index, url in enumerate(plan.media)]
        else:
            changes.append({"cell": "video", "before": "", "after": plan.media[0]})
        changes.append({"cell": "quyền riêng tư", "before": "", "after": PRIVACY_LABELS.get(privacy, privacy)})
        interactions = ("comment",) if kind == "photo" else ("comment", "duet", "stitch")
        labels = {"comment": "bình luận", "duet": "duet", "stitch": "stitch"}
        changes += [{"cell": labels[item], "before": "", "after": "cho phép" if not info.get(f"disable_{item}")
                     else "tắt"} for item in interactions]
        disclosure = ("hợp tác trả phí (Paid partnership)" if info.get("brand_content_toggle")
                      else "quảng bá của doanh nghiệp (Promotional content)" if info.get("brand_organic_toggle")
                      else "không")
        changes.append({"cell": "nội dung quảng bá", "before": "", "after": disclosure})
        if kind == "video":
            changes.append({"cell": "nhãn nội dung AI", "before": "", "after": "có" if info.get("is_aigc") else "không"})
        else:
            changes.append({"cell": "nhạc nền tự động", "before": "", "after": "có" if info.get("auto_add_music")
                            else "không"})
        preview: dict[str, Any] = {
            "summary": f"Đăng {'video' if kind == 'video' else 'bài ảnh'} lên TikTok {name}", "target": session.account_id,
            "name": name, "link": plan.media[0], "visibility": PRIVACY_LABELS.get(privacy, privacy),
            "changes": changes, "warnings": plan.warnings}
        if stop is not None:
            preview["blocked"] = stop
        elif plan.problems:
            preview["blocked"] = {"code": errors.INVALID_ARGUMENT, "message": "; ".join(plan.problems)}
        return preview

    def draft_preview(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        plan = draft_plan(runtime, args)
        user = content.user_info(session.token or "", "open_id,display_name,username")
        name = f"@{user['username']}" if user.get("username") else session.label
        changes = [{"cell": "tài khoản", "before": "", "after": name}]
        changes += [{"cell": "video" if plan.kind == "draft_video" else f"ảnh {index + 1}", "before": "", "after": url}
                    for index, url in enumerate(plan.media)]
        preview: dict[str, Any] = {
            "summary": f"Gửi bản nháp vào hộp thư TikTok của {name}", "target": str(user.get("open_id") or ""),
            "name": name, "link": plan.media[0],
            "visibility": "Không công khai: bản nháp chờ trong hộp thư TikTok; người tạo tự chỉnh và đăng trong ứng dụng",
            "changes": changes, "warnings": ["TikTok cho tối đa 5 bản nháp chờ trong 24 giờ."]}
        if plan.problems:
            preview["blocked"] = {"code": errors.INVALID_ARGUMENT, "message": "; ".join(plan.problems)}
        return preview

    def create_campaign(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        advertiser, body = campaign_request(runtime, session, args)
        currency = str(advertiser.get("currency") or "")
        daily, lifetime = budget_split(body["budget_mode"], body.get("budget"))
        changes = [{"cell": key, "before": "", "after": str(value)} for key, value in (
            ("campaign_name", body["campaign_name"]), ("objective_type", body["objective_type"]),
            ("operation_status", "DISABLE (tắt)"), ("budget_mode", body["budget_mode"]),
            ("budget", f"{body['budget']:g} {currency}" if body.get("budget") else "")) if value]
        return {"summary": "Tạo chiến dịch quảng cáo TikTok (tắt)", "target": str(advertiser.get("advertiser_id")),
                "name": advertiser.get("name"),
                "visibility": "Chỉ người quản lý nhà quảng cáo thấy; chưa chạy và chưa chi tiền", "changes": changes,
                "spend": spend_block(advertiser, daily=daily, lifetime=lifetime, note=(
                    "Ngân sách đặt ở nhóm quảng cáo" if body["budget_mode"] == "BUDGET_MODE_INFINITE" else
                    "Không chi cho tới khi chiến dịch được bật bằng tiktok_ads_set_status (cần duyệt riêng)")),
                "warnings": []}

    def set_status(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        advertiser = runtime.advertiser(session, str(args.get("advertiser_id") or ""))
        object_type = str(args.get("object_type") or "")
        current = runtime.ads_object(session, str(advertiser["advertiser_id"]), object_type,
                                     str(args.get("object_id") or ""))
        status = str(args.get("status") or "")
        noun = "chiến dịch" if object_type == "campaign" else "nhóm quảng cáo"
        preview: dict[str, Any] = {
            "summary": f"Bật {noun} TikTok (bắt đầu chi tiền)" if status == "ENABLE" else f"Tắt {noun} TikTok",
            "target": str(args.get("object_id") or ""),
            "name": current.get("campaign_name") or current.get("adgroup_name"),
            "visibility": "Quảng cáo hiển thị với người xem theo nhắm mục tiêu" if status == "ENABLE"
            else "Quảng cáo ngừng hiển thị",
            "changes": [{"cell": "operation_status", "before": str(current.get("operation_status") or ""),
                         "after": status}], "warnings": []}
        if status == "ENABLE":
            daily, lifetime = budget_split(str(current.get("budget_mode") or ""), money(current.get("budget")))
            preview["spend"] = spend_block(advertiser, daily=daily, lifetime=lifetime, note=(
                "Chi tối đa theo ngân sách hiện tại" if daily or lifetime else
                "Ngân sách ở cấp khác: xem tiktok_ads_list_ad_groups"))
        return preview

    def update_budget(session: AccessSession, args: dict[str, Any]) -> dict[str, Any]:
        advertiser, current = budget_target(runtime, session, args)
        currency = str(advertiser.get("currency") or "")
        mode = str(current.get("budget_mode") or "")
        before, after = money(current.get("budget")), float(args.get("budget") or 0)
        daily, lifetime = budget_split(mode, after)
        return {"summary": "Đổi ngân sách quảng cáo TikTok", "target": str(args.get("object_id") or ""),
                "name": current.get("campaign_name") or current.get("adgroup_name"),
                "visibility": "Không đổi người xem; đổi mức chi",
                "changes": [{"cell": "budget" + (" (ngày)" if mode == "BUDGET_MODE_DAY" else " (trọn đời)"),
                             "before": f"{before:g} {currency}" if before else "",
                             "after": f"{after:g} {currency}"}],
                "spend": spend_block(advertiser, daily=daily, lifetime=lifetime, note="Mức chi sau khi đổi"),
                "warnings": [] if current.get("operation_status") != "ENABLE"
                else ["Đối tượng đang chạy: mức chi mới áp dụng ngay."]}

    connector.register_preview("tiktok_content_preview_write", {
        "tiktok_publish_video": (CONTENT, lambda session, args: post_preview("video", session, args)),
        "tiktok_publish_photos": (CONTENT, lambda session, args: post_preview("photo", session, args)),
        "tiktok_upload_draft": (CONTENT, draft_preview)})
    connector.register_preview("tiktok_ads_preview_write", {
        "tiktok_ads_create_campaign": (ADS, create_campaign), "tiktok_ads_set_status": (ADS, set_status),
        "tiktok_ads_update_budget": (ADS, update_budget)})


# --- Dựng runtime ---


class NotConfiguredProvider:
    """Product chưa có app TikTok (owner chưa điền secret): đăng nhập trả lỗi rõ ràng thay vì server không chạy."""

    revoke_on_replace = False

    def __init__(self, title: str, env: str) -> None:
        self.title = title
        self.env = env

    def authorization_url(self, **_: Any) -> str:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình app cho {self.title} trên server ({self.env})")

    def exchange(self, **_: Any) -> Any:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình app cho {self.title}")

    def refresh(self, credentials: dict[str, Any]) -> Any:
        raise ConnectorError(errors.UNSUPPORTED, f"chưa cấu hình app cho {self.title}")

    def revoke(self, credentials: dict[str, Any]) -> bool:
        return False


def make_runtime(apps: TikTokApps, client: ProviderClient, vault: TokenVault, *, fetcher: Any,
                 sealer: StateSealer | None = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, verified_prefixes: tuple[str, ...] = (),
                 audited: bool = False, publish_wait: float = DEFAULT_PUBLISH_WAIT_SECONDS) -> TikTokRuntime:
    sealer = sealer or StateSealer()
    content_provider: Any = (TikTokLoginProvider(apps, client, clock=clock) if apps.client_key
                             else NotConfiguredProvider(PRODUCTS[CONTENT].title, CLIENT_KEY_ENV))
    ads_provider: Any = (TikTokBusinessProvider(apps, client, clock=clock) if apps.ads_app_id
                         else NotConfiguredProvider(PRODUCTS[ADS].title, ADS_APP_ID_ENV))
    managers = {CONTENT: AccountManager(PRODUCTS[CONTENT], content_provider, vault, sealer, clock=clock),
                ADS: AccountManager(PRODUCTS[ADS], ads_provider, vault, sealer, clock=clock)}
    return TikTokRuntime(ContentApi(client, apps.open_api), BusinessApi(client, apps.business_api), managers,
                         fetcher, verified_prefixes=verified_prefixes, audited=audited, publish_wait=publish_wait,
                         clock=clock, sleep=sleep)


@dataclass
class FakeTikTok:
    """Server chế độ fake trong thread (test, E2E): simulator + runtime + server thật."""

    sim: Any
    runtime: TikTokRuntime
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
               origin: str = f"http://127.0.0.1:{DEFAULT_PORT}", audited: bool = True, status_polls: int = 1,
               ads_token_shape: str = "long_term") -> tuple[Any, TikTokRuntime]:
    from connector_kit.fetch import FakeMediaFetcher
    from tiktok_sim import FAKE_ADS_APP_ID, FAKE_ADS_SECRET, FAKE_CLIENT_KEY, FAKE_CLIENT_SECRET, VERIFIED_PREFIX, TikTokSim

    sim = TikTokSim(clock=clock, audited=audited, status_polls=status_polls, ads_token_shape=ads_token_shape)
    client = provider_client(sim, sleep=sleep, jitter=lambda: 0.0)
    apps = TikTokApps(FAKE_CLIENT_KEY, FAKE_CLIENT_SECRET, FAKE_ADS_APP_ID, FAKE_ADS_SECRET,
                      f"{origin}/oauth/{SLUG}/callback", authorize_url=f"{origin}/oauth/fake-consent",
                      business_auth_url=f"{origin}/oauth/fake-consent")
    runtime = make_runtime(apps, client, MemoryVault(), fetcher=FakeMediaFetcher(), clock=clock, sleep=sleep,
                           verified_prefixes=(VERIFIED_PREFIX,), audited=audited)
    return sim, runtime


def set_fake_origin(runtime: TikTokRuntime, origin: str) -> None:
    for manager in runtime.managers.values():
        provider = manager.provider
        if isinstance(provider, TikTokLoginProvider):
            config = provider.config
            provider.config = type(config)(**{**config.__dict__, "authorize_url": f"{origin}/oauth/fake-consent",
                                              "redirect_uri": f"{origin}/oauth/{SLUG}/callback"})
        elif isinstance(provider, TikTokBusinessProvider):
            provider.apps = TikTokApps(**{**provider.apps.__dict__, "business_auth_url": f"{origin}/oauth/fake-consent",
                                          "redirect_uri": f"{origin}/oauth/{SLUG}/callback"})


def start_fake(*, token: str = "tiktok-test-token", port: int = 0, return_url: str = DEFAULT_RETURN_URL,
               ledger: WriteLedger | None = None, **kwargs: Any) -> FakeTikTok:
    sim, runtime = fake_parts(**kwargs)
    connector = build_connector(runtime, token, return_url=return_url, fake=SimConsent(sim),
                                ledger=ledger or MemoryLedger())
    running = ThreadedServer(connector, port=port, on_started=lambda origin: set_fake_origin(runtime, origin)).start()
    return FakeTikTok(sim, runtime, running)


def _repo_path(raw: str, default: Path) -> Path:
    path = Path(raw) if raw else default
    return path if path.is_absolute() else REPO_ROOT / path


def prefixes_from_env() -> tuple[str, ...]:
    raw = os.environ.get(VERIFIED_PREFIXES_ENV, "")
    prefixes = tuple(item.strip() for item in raw.split(",") if item.strip())
    for prefix in prefixes:
        parts = urllib.parse.urlsplit(prefix)
        if parts.scheme != "https" or not parts.netloc or not prefix.endswith("/"):
            raise SystemExit(f"{VERIFIED_PREFIXES_ENV}: '{prefix}' phải là tiền tố https kết thúc bằng /")
    return prefixes


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="MCP server TikTok (đăng bài, số liệu, quảng cáo) cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--fake", action="store_true", help=f"(hoặc {FAKE_ENV}=1) TikTok giả + OAuth giả, không gọi "
                                                            "TikTok")
    parser.add_argument("--env-file", help=f"file env riêng (mặc định {ENV_FILE_ENV} hoặc .local/mcp_tiktok/server.env)")
    args = parser.parse_args()
    check_bind_host(args.host)
    env_file = args.env_file or os.environ.get(ENV_FILE_ENV, "").strip()
    env_path = _repo_path(env_file, DEFAULT_ENV_FILE)
    if env_file and not env_path.is_file():
        raise SystemExit(f"không có file env {env_path}")
    if env_path.is_file():
        print(f"[mcp-tiktok] đọc {len(load_env_file(env_path))} biến từ {env_path.name}", file=sys.stderr)
    token = required_env(SHARED_TOKEN_ENV, "Token chia sẻ giữa cAI và server (auth_ref của mục tiktok-content/"
                                           "tiktok-ads).")
    fake = args.fake or flag(FAKE_ENV)
    check_runtime(fake=fake)
    return_url = os.environ.get(RETURN_URL_ENV, "").strip() or DEFAULT_RETURN_URL
    if fake:
        sim, runtime = fake_parts(sleep=time.sleep, origin=f"http://127.0.0.1:{args.port}")
        connector = build_connector(runtime, token, return_url=return_url, fake=SimConsent(sim), ledger=MemoryLedger())
        print("[mcp-tiktok] chế độ fake: TikTok giả + OAuth giả, không gọi TikTok", file=sys.stderr)
    else:
        env = os.environ
        apps = TikTokApps(env.get(CLIENT_KEY_ENV, "").strip(), env.get(CLIENT_SECRET_ENV, "").strip(),
                          env.get(ADS_APP_ID_ENV, "").strip(), env.get(ADS_SECRET_ENV, "").strip(),
                          env.get(REDIRECT_URI_ENV, "").strip() or DEFAULT_REDIRECT_URI)
        if bool(apps.client_key) != bool(apps.client_secret) or bool(apps.ads_app_id) != bool(apps.ads_secret):
            raise SystemExit(f"cần đủ cặp {CLIENT_KEY_ENV}/{CLIENT_SECRET_ENV} và {ADS_APP_ID_ENV}/{ADS_SECRET_ENV}")
        if not apps.client_key and not apps.ads_app_id:
            raise SystemExit(f"chưa có app TikTok nào: đặt {CLIENT_KEY_ENV}/{CLIENT_SECRET_ENV} (Login Kit, Content "
                             f"Posting API) và/hoặc {ADS_APP_ID_ENV}/{ADS_SECRET_ENV} (TikTok API for Business)")
        vault = vault_from_env("tiktok", file_env=ACCOUNTS_FILE_ENV, key_env=STORE_KEY_ENV,
                               default_file=DEFAULT_ACCOUNTS_FILE, repo_root=REPO_ROOT)
        max_mb = int(env.get(MAX_VIDEO_MB_ENV, "").strip() or DEFAULT_MAX_VIDEO_MB)
        fetcher = SafeFetcher(max_bytes=max_mb * 1024 * 1024, total_timeout=FETCH_SECONDS)
        runtime = make_runtime(apps, provider_client(), vault, fetcher=fetcher,
                               sealer=sealer_from_env(), verified_prefixes=prefixes_from_env(),
                               audited=flag(AUDITED_ENV),
                               publish_wait=float(env.get(PUBLISH_WAIT_ENV, "").strip() or
                                                  DEFAULT_PUBLISH_WAIT_SECONDS))
        connector = build_connector(runtime, token, return_url=return_url, ledger=ledger_from_env())
        configured = [title for title, ok in (("TikTok", apps.client_key), ("quảng cáo TikTok", apps.ads_app_id)) if ok]
        print(f"[mcp-tiktok] product đã cấu hình: {', '.join(configured)}; app đã audit: "
              f"{'có' if runtime.audited else 'chưa (chỉ đăng riêng tư)'}; trang trả về: {return_url}", file=sys.stderr)
    uvicorn.run(connector.asgi(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
