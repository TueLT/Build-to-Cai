"""Connector TikTok (Spec 133): server thật trên TikTok giả (`tools/mcp_tiktok/tiktok_sim.py`), không gọi TikTok.

Hai product (`tiktok-content`: Login Kit + Content Posting/Display API; `tiktok-ads`: TikTok API for Business), refresh
token xoay vòng, token bị thu hồi sớm, đăng video theo đoạn và kéo từ URL đã xác minh, luật Content Sharing Guidelines ở
bản xem trước, bản nháp, quảng cáo (khối `spend`, chiến dịch luôn tắt, `request_id` chống trùng), lỗi và giới hạn tốc
độ của hai API.
"""

import json
import urllib.parse

import httpx2
import pytest

from domain.payload_schema import schema_issues
from tests.connector_support import TOOLS, admin_headers, connect, list_tools, load_tool_module, mcp_call, redirect_query

from connector_kit import errors  # noqa: E402 — sys.path do connector_support thêm
from connector_kit.http import HttpResponse
from connector_kit.simulator import Fault

tiktok = load_tool_module("cai_mcp_tiktok_server", TOOLS / "mcp_tiktok" / "server.py")
sim_module = __import__("tiktok_sim")
api_module = __import__("tiktok_api")

ORG = "org-tiktok-a"
HOUR = 3600.0
VIDEO = "https://cdn.example.com/clip.mp4"
BIG_VIDEO = "https://cdn.example.com/big.mp4?size=25000000"
VERIFIED_VIDEO = sim_module.VERIFIED_PREFIX + "tet.mp4"
VERIFIED_PHOTOS = json.dumps([sim_module.VERIFIED_PREFIX + "1.jpg", sim_module.VERIFIED_PREFIX + "2.jpg"])


class Clock:
    def __init__(self, now: float = 1_790_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


def start(clock, **kwargs):
    return tiktok.start_fake(clock=clock, **kwargs)


@pytest.fixture
def fake(clock):
    running = start(clock)
    yield running
    running.stop()


def accounts(running, connector: str, org: str = ORG) -> list[dict]:
    response = httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, org, connector))
    assert response.status_code == 200, response.text
    return response.json()["accounts"]


def call(running, tool: str, args: dict | None = None, *, key: str | None = None, org: str = ORG):
    return mcp_call(running, org, tool, args or {}, idempotency_key=key)


def ok(running, tool: str, args: dict | None = None, **kwargs) -> dict:
    is_error, body = call(running, tool, args, **kwargs)
    assert not is_error, body
    return body


def failed(running, tool: str, args: dict | None = None, **kwargs) -> dict:
    is_error, body = call(running, tool, args, **kwargs)
    assert is_error, body
    return body["error"]


def preview(running, tool: str, args: dict, *, product: str = "content") -> dict:
    return ok(running, f"tiktok_{product}_preview_write", {"tool": tool, "args": json.dumps(args)})


def connect_content(running, identity: str = sim_module.SHOP_LABEL, **kwargs) -> dict:
    return redirect_query(connect(running, ORG, "tiktok-content", identity=identity, **kwargs))


def connect_ads(running, identity: str = sim_module.ADS_OWNER_LABEL, **kwargs) -> dict:
    return redirect_query(connect(running, ORG, "tiktok-ads", identity=identity, **kwargs))


def video_args(**overrides) -> dict:
    return {"video_url": VIDEO, "title": "Bó hoa Tết #hoatuoi", "privacy_level": "PUBLIC_TO_EVERYONE",
            "ai_generated": False} | overrides


def requests_to(running, fragment: str, method: str | None = None) -> list[dict]:
    return [item for item in running.sim.requests if fragment in item["url"]
            and (method is None or item["method"] == method)]


# --- Danh mục tool ---


def test_tools_are_prefixed_by_product_and_annotated(fake):
    tools = {tool.name: tool for tool in list_tools(fake)}
    assert len(tools) == 19
    content_prefixes = ("tiktok_content_", "tiktok_profile", "tiktok_videos_", "tiktok_creator_", "tiktok_publish_",
                        "tiktok_upload_", "tiktok_post_")
    for name in tools:
        # Mỗi tool thuộc đúng một họ: họ content không bao giờ khớp tiền tố của ads và ngược lại (Spec 132 §1).
        assert name.startswith("tiktok_ads_") != name.startswith(content_prefixes), name
    writes = {"tiktok_publish_video", "tiktok_publish_photos", "tiktok_upload_draft", "tiktok_ads_create_campaign",
              "tiktok_ads_set_status", "tiktok_ads_update_budget"}
    for name, tool in tools.items():
        assert tool.annotations.read_only_hint is (name not in writes), name
        assert all("default" not in spec for spec in tool.input_schema.get("properties", {}).values()), name
        # Tập con JSON Schema cAI nhận (không thì tool không bật được: `unsupported_schema`).
        assert schema_issues(tool.input_schema) == [], name
    for name in writes - {"tiktok_upload_draft"}:
        assert tools[name].annotations.open_world_hint is True, name  # công khai / tiêu tiền → người duyệt
    assert tools["tiktok_upload_draft"].annotations.open_world_hint is False  # bản nháp riêng trong hộp thư
    # Content Sharing Guidelines: quyền riêng tư và nhãn AI phải được chọn, không có mặc định.
    assert {"video_url", "privacy_level", "ai_generated"} <= set(tools["tiktok_publish_video"].input_schema["required"])
    assert "privacy_level" in tools["tiktok_publish_photos"].input_schema["required"]


# --- Đăng nhập content (Login Kit) ---


def test_content_login_uses_client_key_comma_scopes_without_pkce(fake):
    started = httpx2.post(f"{fake.origin}/admin/oauth/start", json={"return_hint": "tiktok-content"},
                          headers=admin_headers(fake, ORG, "tiktok-content"))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.json()["authorization_url"]).query))
    assert query["client_key"] == sim_module.FAKE_CLIENT_KEY and "client_id" not in query
    assert query["scope"] == "user.info.basic,user.info.profile,user.info.stats,video.list,video.publish,video.upload"
    assert query["redirect_uri"].endswith("/oauth/tiktok/callback") and "code_challenge" not in query

    assert connect_content(fake)["oauth"] == "connected"
    [account] = accounts(fake, "tiktok-content")
    assert account["label"] == "@hoamai.shop" and account["default"] and account["write_access"]
    assert account["expires_at"] == pytest.approx(fake.runtime.clock() + 365 * 86400)
    stored = fake.runtime.managers["tiktok-content"].records(ORG)[0][1]
    assert set(stored["credentials"]) == {"refresh_token"}  # access token chỉ ở bộ nhớ
    assets = httpx2.get(f"{fake.origin}/admin/assets", headers=admin_headers(fake, ORG, "tiktok-content")).json()
    assert assets["assets"] == [{"id": sim_module.SHOP_OPEN_ID, "kind": "tiktok_account", "name": "@hoamai.shop"}]
    # Token exchange gửi client_key + client_secret (đã lọc khỏi bản ghi request).
    exchange = requests_to(fake, "/v2/oauth/token/")[0]
    assert exchange["form"]["client_key"] == "<redacted>" and exchange["form"]["grant_type"] == "authorization_code"


def test_profile_and_videos(fake):
    connect_content(fake)
    profile = ok(fake, "tiktok_profile")["profile"]
    assert profile["username"] == "hoamai.shop" and profile["follower_count"] == 5120
    listed = ok(fake, "tiktok_videos_list", {"limit": 1})
    assert len(listed["videos"]) == 1 and listed["has_more"] and listed["next_cursor"]
    rest = ok(fake, "tiktok_videos_list", {"limit": 20, "cursor": listed["next_cursor"]})
    assert [video["title"] for video in rest["videos"]] == ["Cách giữ hoa tươi lâu"]
    ids = ",".join(video["id"] for video in listed["videos"] + rest["videos"])
    queried = ok(fake, "tiktok_videos_query", {"video_ids": ids})["videos"]
    assert {video["view_count"] for video in queried} == {15200, 8300}
    assert failed(fake, "tiktok_videos_query", {"video_ids": "abc"})["code"] == errors.INVALID_ARGUMENT


def test_rotated_refresh_token_is_stored_and_old_one_dies(fake, clock):
    connect_content(fake)
    manager = fake.runtime.managers["tiktok-content"]
    first = manager.records(ORG)[0][1]["credentials"]["refresh_token"]
    clock.now += 25 * HOUR  # access token 24 giờ hết hạn → làm mới
    ok(fake, "tiktok_profile")
    second = manager.records(ORG)[0][1]["credentials"]["refresh_token"]
    assert second != first and fake.sim.refresh_for(first) is None and fake.sim.refresh_for(second) is not None
    clock.now += 25 * HOUR
    ok(fake, "tiktok_profile")  # làm mới lần hai bằng token đã xoay: vẫn chạy
    assert accounts(fake, "tiktok-content")[0]["health"]["state"] == "ok"


def test_early_revoked_access_token_is_renewed_once(fake):
    connect_content(fake)
    # TikTok hủy access token còn hạn (đổi khóa): connector làm mới bằng refresh token đã lưu rồi gọi lại.
    for token in list(fake.sim.access):
        fake.sim.access.pop(token)
    assert ok(fake, "tiktok_profile")["profile"]["username"] == "hoamai.shop"
    assert len([item for item in requests_to(fake, "/v2/oauth/token/") if item["form"]["grant_type"] ==
                "refresh_token"]) == 1


def test_user_revoking_app_marks_reauth(fake):
    connect_content(fake)
    fake.sim.expire("creator-shop")
    assert failed(fake, "tiktok_profile")["code"] == errors.REAUTH_REQUIRED
    [account] = accounts(fake, "tiktok-content")
    assert account["status"] == "reauth_required" and account["health"]["action"] == "reconnect"


def test_read_only_grant_blocks_writes(fake):
    connect_content(fake, read_only=True)
    assert ok(fake, "tiktok_profile")["profile"]["username"] == "hoamai.shop"
    assert not accounts(fake, "tiktok-content")[0]["write_access"]
    assert failed(fake, "tiktok_publish_video", video_args(), key="k1")["code"] == errors.INSUFFICIENT_SCOPE
    # creator_info cần video.publish: TikTok trả scope_not_authorized (HTTP 401) → thiếu quyền, không phải token hỏng.
    assert failed(fake, "tiktok_creator_info")["code"] == errors.INSUFFICIENT_SCOPE
    assert accounts(fake, "tiktok-content")[0]["status"] == "connected"


def test_disconnect_revokes_with_access_token(fake):
    connect_content(fake)
    response = httpx2.post(f"{fake.origin}/admin/oauth/disconnect", json={},
                           headers=admin_headers(fake, ORG, "tiktok-content"))
    assert response.status_code == 200 and response.json()["revoked"] is True
    revoke = requests_to(fake, "/v2/oauth/revoke/")[0]
    assert revoke["form"]["token"] == "<redacted>" and not fake.sim.refreshes


# --- Đăng video ---


def test_publish_video_uploads_in_chunks_and_replays(fake):
    connect_content(fake)
    body = ok(fake, "tiktok_publish_video", video_args(video_url=BIG_VIDEO), key="post-1")
    assert body["status"] == "PUBLISH_COMPLETE" and body["source"] == "FILE_UPLOAD" and body["post_ids"]
    init = requests_to(fake, "/v2/post/publish/video/init/")[0]["json"]
    assert init["source_info"] == {"source": "FILE_UPLOAD", "video_size": 25_000_000, "chunk_size": 10 * 1024 * 1024,
                                   "total_chunk_count": 2}
    # Hướng dẫn của TikTok: tương tác tắt khi không yêu cầu bật; nhãn quảng bá và AI gửi đúng.
    assert init["post_info"] == {"title": "Bó hoa Tết #hoatuoi", "privacy_level": "PUBLIC_TO_EVERYONE",
                                 "disable_comment": True, "disable_duet": True, "disable_stitch": True,
                                 "brand_organic_toggle": False, "brand_content_toggle": False, "is_aigc": False}
    assert len(requests_to(fake, "/video/", "PUT")) == 2
    assert fake.sim.videos[sim_module.SHOP_OPEN_ID][0]["title"] == "Bó hoa Tết #hoatuoi"
    replay = ok(fake, "tiktok_publish_video", video_args(video_url=BIG_VIDEO), key="post-1")
    assert replay["replayed"] is True and len(requests_to(fake, "/v2/post/publish/video/init/")) == 1
    conflict = failed(fake, "tiktok_publish_video", video_args(title="khác"), key="post-1")
    assert conflict["code"] == errors.IDEMPOTENCY_CONFLICT


def test_verified_url_is_pulled_by_tiktok_without_download(fake):
    connect_content(fake)
    body = ok(fake, "tiktok_publish_video", video_args(video_url=VERIFIED_VIDEO, allow_comment=True,
                                                         brand_organic=True, ai_generated=True), key="pull")
    assert body["source"] == "PULL_FROM_URL" and body["status"] == "PUBLISH_COMPLETE"
    init = requests_to(fake, "/v2/post/publish/video/init/")[0]["json"]
    assert init["source_info"] == {"source": "PULL_FROM_URL", "video_url": VERIFIED_VIDEO}
    assert init["post_info"]["disable_comment"] is False and init["post_info"]["is_aigc"] is True
    assert fake.runtime.fetcher.fetched == [] and not requests_to(fake, "/video/", "PUT")


def test_preview_follows_content_sharing_guidelines(fake):
    connect_content(fake)
    shown = preview(fake, "tiktok_publish_video", video_args(brand_content=True, privacy_level="FOLLOWER_OF_CREATOR"))
    assert shown["name"] == "@hoamai.shop (Hoa Mai Shop)" and shown["link"] == VIDEO and "blocked" not in shown
    assert shown["visibility"] == "Người theo dõi tài khoản"
    cells = {change["cell"]: change["after"] for change in shown["changes"]}
    assert cells["bình luận"] == "tắt" and cells["nội dung quảng bá"] == "hợp tác trả phí (Paid partnership)"
    assert any("Music Usage Confirmation" in text and "Branded Content Policy" in text for text in shown["warnings"])
    assert any('"Paid partnership"' in text for text in shown["warnings"])
    assert any("tiktok_post_status" in text for text in shown["warnings"])
    # Nội dung thương hiệu không đăng riêng tư được → thẻ duyệt chặn, lệnh trả invalid_argument.
    private = preview(fake, "tiktok_publish_video", video_args(brand_content=True, privacy_level="SELF_ONLY"))
    assert private["blocked"]["code"] == errors.INVALID_ARGUMENT and "Branded" in private["blocked"]["message"]
    assert failed(fake, "tiktok_publish_video", video_args(brand_content=True, privacy_level="SELF_ONLY"),
                  key="k2")["code"] == errors.INVALID_ARGUMENT
    assert not requests_to(fake, "/v2/post/publish/video/init/")


def test_private_account_options_and_disabled_interactions(fake):
    connect_content(fake, identity=sim_module.BAKERY_LABEL)
    options = ok(fake, "tiktok_creator_info")["creator"]
    assert "PUBLIC_TO_EVERYONE" not in options["privacy_level_options"] and options["comment_disabled"]
    public = preview(fake, "tiktok_publish_video", video_args())
    assert "PUBLIC_TO_EVERYONE" in public["blocked"]["message"]
    commented = preview(fake, "tiktok_publish_video", video_args(privacy_level="SELF_ONLY", allow_comment=True))
    assert "comment" in commented["blocked"]["message"]
    assert ok(fake, "tiktok_publish_video", video_args(privacy_level="FOLLOWER_OF_CREATOR"), key="b1")["status"] \
        == "PUBLISH_COMPLETE"


def test_unaudited_app_only_posts_private(clock):
    running = start(clock, audited=False)
    try:
        connect_content(running)
        shown = preview(running, "tiktok_publish_video", video_args())
        assert "SELF_ONLY" in shown["blocked"]["message"]
        assert ok(running, "tiktok_publish_video", video_args(privacy_level="SELF_ONLY"), key="u1")["status"] == \
            "PUBLISH_COMPLETE"
    finally:
        running.stop()


def test_banned_creator_blocks_card_and_tool(fake):
    connect_content(fake)
    fake.sim.banned.add(sim_module.SHOP_OPEN_ID)
    shown = preview(fake, "tiktok_publish_video", video_args())
    assert shown["blocked"]["code"] == errors.PERMISSION_DENIED
    assert failed(fake, "tiktok_publish_video", video_args(), key="ban")["code"] == errors.PERMISSION_DENIED
    fake.sim.banned.clear()
    fake.sim.posts_left[sim_module.SHOP_OPEN_ID] = 0
    capped = failed(fake, "tiktok_publish_video", video_args(), key="cap")
    assert capped["code"] == errors.RATE_LIMITED and capped["retry_after"] == 3600


def test_processing_failure_and_slow_processing(clock):
    def advance(seconds: float) -> None:
        clock.now += seconds

    running = start(clock, status_polls=50, sleep=advance)
    try:
        connect_content(running)
        slow = ok(running, "tiktok_publish_video", video_args(), key="slow")
        assert slow["status"] == "PROCESSING_UPLOAD" and "tiktok_post_status" in slow["note"]
        running.sim.uploads[slow["publish_id"]].polls_left = 0
        done = ok(running, "tiktok_post_status", {"publish_id": slow["publish_id"]})
        assert done["status"] == "PUBLISH_COMPLETE" and done["post_ids"]
        running.sim.status_polls = 0
        running.sim.fail_next = "file_format_check_failed"
        failure = failed(running, "tiktok_publish_video", video_args(), key="fail")
        assert failure["code"] == errors.PROVIDER_ERROR and "file_format_check_failed" in failure["message"]
        assert failure["details"]["publish_id"]
        assert failed(running, "tiktok_post_status", {"publish_id": "nope"})["code"] == errors.NOT_FOUND
    finally:
        running.stop()


def test_media_url_must_be_public_https(fake):
    connect_content(fake)
    for url in ("http://cdn.example.com/a.mp4", "https://user:pw@cdn.example.com/a.mp4",
                "https://cdn.example.com:8443/a.mp4"):
        assert failed(fake, "tiktok_publish_video", video_args(video_url=url), key=url)["code"] == \
            errors.INVALID_ARGUMENT
    assert not requests_to(fake, "/v2/post/publish/video/init/")


# --- Ảnh và bản nháp ---


def test_photos_need_verified_urls(fake):
    connect_content(fake)
    unverified = json.dumps(["https://cdn.example.com/1.jpg"])
    shown = preview(fake, "tiktok_publish_photos", {"photo_urls": unverified, "privacy_level": "PUBLIC_TO_EVERYONE"})
    assert "CAI_TIKTOK_VERIFIED_URL_PREFIXES" in shown["blocked"]["message"]
    body = ok(fake, "tiktok_publish_photos", {"photo_urls": VERIFIED_PHOTOS, "privacy_level": "PUBLIC_TO_EVERYONE",
                                              "title": "Hoa Tết", "description": "Đặt hoa ở link bio",
                                              "cover_index": 1, "auto_add_music": True}, key="photos")
    assert body["status"] == "PUBLISH_COMPLETE"
    init = requests_to(fake, "/v2/post/publish/content/init/")[0]["json"]
    assert init["post_mode"] == "DIRECT_POST" and init["media_type"] == "PHOTO"
    assert init["source_info"]["photo_cover_index"] == 1 and len(init["source_info"]["photo_images"]) == 2
    assert init["post_info"]["auto_add_music"] is True and init["post_info"]["disable_comment"] is True
    assert failed(fake, "tiktok_publish_photos", {"photo_urls": VERIFIED_PHOTOS, "privacy_level": "SELF_ONLY",
                                                  "cover_index": 5}, key="cover")["code"] == errors.INVALID_ARGUMENT


def test_draft_goes_to_inbox(fake):
    connect_content(fake)
    shown = preview(fake, "tiktok_upload_draft", {"video_url": VIDEO})
    assert shown["visibility"].startswith("Không công khai") and "blocked" not in shown
    body = ok(fake, "tiktok_upload_draft", {"video_url": VIDEO}, key="draft")
    assert body["status"] == "SEND_TO_USER_INBOX" and "hộp thư" in body["note"]
    assert requests_to(fake, "/v2/post/publish/inbox/video/init/")
    photos = ok(fake, "tiktok_upload_draft", {"photo_urls": VERIFIED_PHOTOS}, key="draft-photo")
    assert photos["status"] == "SEND_TO_USER_INBOX"
    assert requests_to(fake, "/v2/post/publish/content/init/")[0]["json"]["post_mode"] == "MEDIA_UPLOAD"
    assert failed(fake, "tiktok_upload_draft", {}, key="none")["code"] == errors.INVALID_ARGUMENT


def test_content_rate_limit_backoff_then_error(fake):
    connect_content(fake)
    fake.sim.inject(Fault("rate_limit", path_contains="/v2/video/list/", count=1, retry_after=1))
    assert ok(fake, "tiktok_videos_list")["videos"]
    fake.sim.inject(Fault("rate_limit", path_contains="/v2/video/list/", count=1, retry_after=600))
    limited = failed(fake, "tiktok_videos_list")
    assert limited["code"] == errors.RATE_LIMITED and limited["retry_after"] == 600
    assert accounts(fake, "tiktok-content")[0]["health"]["state"] == "rate_limited"


# --- Quảng cáo ---


def test_ads_login_long_term_token_and_advertiser_assets(fake):
    started = httpx2.post(f"{fake.origin}/admin/oauth/start", json={"return_hint": "tiktok-ads"},
                          headers=admin_headers(fake, ORG, "tiktok-ads"))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.json()["authorization_url"]).query))
    assert query["app_id"] == sim_module.FAKE_ADS_APP_ID and query["state"] and "scope" not in query
    assert connect_ads(fake)["oauth"] == "connected"
    [account] = accounts(fake, "tiktok-ads")
    assert account["label"] == "Trần Minh Anh" and account["expires_at"] is None and account["assets_count"] == 2
    assets = httpx2.get(f"{fake.origin}/admin/assets", headers=admin_headers(fake, ORG, "tiktok-ads")).json()["assets"]
    assert {(item["id"], item["currency"], item["status"]) for item in assets} == {
        (sim_module.VND_ADVERTISER, "VND", "active"), (sim_module.USD_ADVERTISER, "USD", "active")}
    exchange = requests_to(fake, "/oauth2/access_token/")[0]
    assert exchange["json"] == {"app_id": sim_module.FAKE_ADS_APP_ID, "secret": "<redacted>",
                                "auth_code": "<redacted>"}
    # Nhiều nhà quảng cáo → model phải chọn; danh sách đi kèm lỗi.
    missing = failed(fake, "tiktok_ads_list_campaigns")
    assert missing["code"] == errors.INVALID_ARGUMENT and len(missing["details"]["advertisers"]) == 2


def test_ads_reads(fake):
    connect_ads(fake)
    listed = ok(fake, "tiktok_ads_list_advertisers")["advertisers"]
    assert {item["currency"] for item in listed} == {"VND", "USD"}
    campaigns = ok(fake, "tiktok_ads_list_campaigns", {"advertiser_id": sim_module.VND_ADVERTISER})
    [campaign] = campaigns["campaigns"]
    assert campaign["budget"] == 500000 and campaign["currency"] == "VND" and campaign["operation_status"] == "DISABLE"
    groups = ok(fake, "tiktok_ads_list_ad_groups", {"advertiser_id": sim_module.VND_ADVERTISER,
                                                    "campaign_id": sim_module.SEED_CAMPAIGN})["ad_groups"]
    assert [group["adgroup_id"] for group in groups] == [sim_module.SEED_ADGROUP]
    report = ok(fake, "tiktok_ads_report", {"advertiser_id": sim_module.VND_ADVERTISER, "start_date": "2026-10-01",
                                            "end_date": "2026-10-21", "by_day": True})
    assert report["rows"][0]["metrics"]["spend"] == "125000.00" and "stat_time_day" in report["rows"][0]["dimensions"]
    sent = requests_to(fake, "/report/integrated/get/")[0]["query"]
    assert json.loads(sent["dimensions"]) == ["campaign_id", "stat_time_day"] and sent["data_level"] == \
        "AUCTION_CAMPAIGN"
    too_long = failed(fake, "tiktok_ads_report", {"advertiser_id": sim_module.VND_ADVERTISER,
                                                   "start_date": "2026-09-01", "end_date": "2026-10-21",
                                                   "by_day": True})
    assert too_long["code"] == errors.INVALID_ARGUMENT


def test_ads_permission_and_rate_limit(fake):
    connect_ads(fake, identity=sim_module.ADS_SHOP_LABEL)
    denied = failed(fake, "tiktok_ads_list_campaigns", {"advertiser_id": sim_module.USD_ADVERTISER})
    assert denied["code"] == errors.PERMISSION_DENIED
    fake.sim.inject(Fault("rate_limit", path_contains="/campaign/get/", count=1))
    assert ok(fake, "tiktok_ads_list_campaigns")["campaigns"]  # 40100 trong body HTTP 200 → thử lại rồi thành công
    assert len(requests_to(fake, "/campaign/get/")) == 2


def test_create_campaign_preview_spend_and_paused_create(fake):
    connect_ads(fake)
    args = {"advertiser_id": sim_module.VND_ADVERTISER, "name": "Hoa Tết 2027", "objective_type": "TRAFFIC",
            "budget_mode": "BUDGET_MODE_DAY", "budget": 300000}
    shown = preview(fake, "tiktok_ads_create_campaign", args, product="ads")
    assert shown["spend"] == {"ad_account_id": sim_module.VND_ADVERTISER, "currency": "VND", "daily_budget": 300000,
                              "lifetime_budget": None, "monthly_max": 9120000, "account_spend_cap": None,
                              "amount_spent": None, "note": shown["spend"]["note"]}
    assert "chưa chi tiền" in shown["visibility"]
    created = ok(fake, "tiktok_ads_create_campaign", args, key="camp-1")
    assert created["operation_status"] == "DISABLE"
    sent = requests_to(fake, "/campaign/create/")[0]["json"]
    assert sent["operation_status"] == "DISABLE" and sent["budget"] == 300000 and sent["request_id"].isdigit()
    assert fake.sim.campaigns[created["campaign_id"]]["operation_status"] == "DISABLE"
    replay = ok(fake, "tiktok_ads_create_campaign", args, key="camp-1")
    assert replay["replayed"] is True and len(requests_to(fake, "/campaign/create/")) == 1
    assert failed(fake, "tiktok_ads_create_campaign", args | {"budget_mode": "BUDGET_MODE_INFINITE"},
                  key="inf")["code"] == errors.INVALID_ARGUMENT
    lifetime = preview(fake, "tiktok_ads_create_campaign", args | {"budget_mode": "BUDGET_MODE_TOTAL",
                                                                   "budget": 2000000}, product="ads")
    assert lifetime["spend"]["lifetime_budget"] == 2000000 and lifetime["spend"]["monthly_max"] == 2000000


def test_enable_shows_spend_and_budget_updates(fake):
    connect_ads(fake)
    base = {"advertiser_id": sim_module.VND_ADVERTISER}
    enable = base | {"object_type": "campaign", "object_id": sim_module.SEED_CAMPAIGN, "status": "ENABLE"}
    shown = preview(fake, "tiktok_ads_set_status", enable, product="ads")
    assert shown["spend"]["daily_budget"] == 500000 and shown["changes"][0] == {
        "cell": "operation_status", "before": "DISABLE", "after": "ENABLE"}
    ok(fake, "tiktok_ads_set_status", enable, key="on")
    assert fake.sim.campaigns[sim_module.SEED_CAMPAIGN]["operation_status"] == "ENABLE"
    group = base | {"object_type": "ad_group", "object_id": sim_module.SEED_ADGROUP, "budget": 250000}
    budget = preview(fake, "tiktok_ads_update_budget", group, product="ads")
    assert budget["changes"][0]["before"] == "200000 VND" and budget["changes"][0]["after"] == "250000 VND"
    ok(fake, "tiktok_ads_update_budget", group, key="b1")
    assert fake.sim.adgroups[sim_module.SEED_ADGROUP]["budget"] == 250000
    running = preview(fake, "tiktok_ads_update_budget", base | {"object_type": "campaign",
                                                                "object_id": sim_module.SEED_CAMPAIGN,
                                                                "budget": 600000}, product="ads")
    assert running["warnings"] == ["Đối tượng đang chạy: mức chi mới áp dụng ngay."]
    ok(fake, "tiktok_ads_update_budget", base | {"object_type": "campaign", "object_id": sim_module.SEED_CAMPAIGN,
                                                 "budget": 600000}, key="b2")
    assert fake.sim.campaigns[sim_module.SEED_CAMPAIGN]["budget"] == 600000
    assert failed(fake, "tiktok_ads_set_status", base | {"object_type": "campaign", "object_id": "999",
                                                         "status": "ENABLE"}, key="x")["code"] == \
        errors.INVALID_ARGUMENT


def test_ads_revoked_token_and_disconnect(fake):
    connect_ads(fake)
    fake.sim.expire("ads-owner")
    fake.runtime.managers["tiktok-ads"].clear_access_cache()
    assert failed(fake, "tiktok_ads_list_advertisers")["code"] == errors.REAUTH_REQUIRED
    assert accounts(fake, "tiktok-ads")[0]["status"] == "reauth_required"
    fake.sim.restore("ads-owner")
    connect_ads(fake)
    response = httpx2.post(f"{fake.origin}/admin/oauth/disconnect", json={},
                           headers=admin_headers(fake, ORG, "tiktok-ads"))
    assert response.json()["revoked"] is True and requests_to(fake, "/oauth2/revoke_token/")


def test_ads_refresh_token_shape(clock):
    running = start(clock, ads_token_shape="refresh")
    try:
        connect_ads(running)
        manager = running.runtime.managers["tiktok-ads"]
        first = manager.records(ORG)[0][1]["credentials"]
        assert first["refresh_token"] and first["expires_at"]
        expires = accounts(running, "tiktok-ads")[0]["expires_at"]
        clock.now += 2 * HOUR  # kiểm token (chưa làm mới): hạn refresh token không mất
        ok(running, "tiktok_ads_list_advertisers")
        assert accounts(running, "tiktok-ads")[0]["expires_at"] == expires
        clock.now += 23 * HOUR
        ok(running, "tiktok_ads_list_advertisers")
        second = manager.records(ORG)[0][1]["credentials"]
        assert second["refresh_token"] != first["refresh_token"]
        assert requests_to(running, "/oauth2/refresh_token/")
    finally:
        running.stop()


# --- Cấu hình, lỗi ---


def test_unconfigured_product_reports_clearly(clock):
    from connector_kit.vault import MemoryVault

    sim = sim_module.TikTokSim(clock=clock)
    apps = api_module.TikTokApps("", "", sim_module.FAKE_ADS_APP_ID, sim_module.FAKE_ADS_SECRET,
                                 "http://127.0.0.1:1/oauth/tiktok/callback")
    runtime = tiktok.make_runtime(apps, api_module.provider_client(sim), MemoryVault(),
                                  fetcher=sim_module.FakeMediaFetcher(), clock=clock)
    connector = tiktok.build_connector(runtime, "t")
    running = tiktok.ThreadedServer(connector).start()
    try:
        response = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": "tiktok-content"},
                               headers=admin_headers(running, ORG, "tiktok-content"))
        assert response.status_code == 404 and response.json()["error"]["code"] == errors.UNSUPPORTED
        assert "CAI_TIKTOK_CLIENT_KEY" in response.json()["error"]["message"]
    finally:
        running.stop()


def _response(status: int, body: dict) -> HttpResponse:
    return HttpResponse(status, {}, json.dumps(body).encode("utf-8"))


def test_error_mapping():
    content = api_module.content_error
    assert content(_response(401, {"error": {"code": "access_token_invalid"}})).code == errors.REAUTH_REQUIRED
    assert content(_response(401, {"error": {"code": "scope_not_authorized"}})).code == errors.INSUFFICIENT_SCOPE
    assert content(_response(403, {"error": {"code": "url_ownership_unverified"}})).code == errors.INVALID_ARGUMENT
    assert content(_response(500, {"error": {"code": "internal_error"}})).code == errors.PROVIDER_ERROR
    ads = api_module.ads_error
    assert ads(_response(200, {"code": 40105}), write=False).code == errors.REAUTH_REQUIRED
    assert ads(_response(200, {"code": 40001}), write=False).code == errors.PERMISSION_DENIED
    assert ads(_response(200, {"code": 40002}), write=True).code == errors.INVALID_ARGUMENT
    assert ads(_response(200, {"code": 51000}), write=True).code == errors.OUTCOME_UNKNOWN
    assert ads(_response(200, {"code": 51000}), write=False).code == errors.PROVIDER_UNAVAILABLE
    signal = api_module.tiktok_rate_limited
    assert signal(_response(200, {"code": 40100})).limited
    assert signal(_response(200, {"code": 0})) is None


def test_chunk_plan_follows_tiktok_rules():
    mb = 1024 * 1024
    assert tiktok.chunk_plan(3 * mb) == (3 * mb, 1)
    assert tiktok.chunk_plan(10 * mb) == (10 * mb, 1)
    chunk, count = tiktok.chunk_plan(95 * mb)
    assert (chunk, count) == (10 * mb, 9) and 95 * mb - chunk * (count - 1) < 20 * mb
    with pytest.raises(errors.ConnectorError) as raised:
        tiktok.chunk_plan(11_000 * mb)
    assert raised.value.code == errors.INVALID_ARGUMENT


def test_upload_url_must_be_tiktok():
    from connector_kit.errors import ConnectorError

    content = api_module.ContentApi(api_module.provider_client(lambda request, timeout: _response(201, {})))
    content.upload("https://open-upload.tiktokapis.com/video/?upload_id=1", b"x", start=0, total=1,
                   content_type="video/mp4")
    with pytest.raises(ConnectorError):
        content.upload("https://evil.example.com/video/", b"x", start=0, total=1, content_type="video/mp4")
