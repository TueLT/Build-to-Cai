"""Connector Meta (Spec 132): server thật trên Graph giả (`tools/mcp_meta/meta_sim.py`), không gọi Meta.

Đăng nhập Facebook Login for Business (token hệ thống của doanh nghiệp và token người dùng dài hạn), hai product
(`meta-pages`, `meta-ads`), tool đọc/ghi Page, Instagram, quảng cáo, bản xem trước cho thẻ duyệt (khối `spend`), chống
ghi trùng, token bị thu hồi, giới hạn tốc độ của Graph.
"""

import json

import httpx2
import pytest

from tests.connector_support import TOOLS, admin_headers, connect, list_tools, load_tool_module, mcp_call, redirect_query

from connector_kit import errors  # noqa: E402 — sys.path do connector_support thêm
from connector_kit.simulator import Fault

meta = load_tool_module("cai_mcp_meta_server", TOOLS / "mcp_meta" / "server.py")
sim_module = __import__("meta_sim")
graph_module = __import__("meta_graph")

ORG = "org-meta-a"
DAY = 86400.0


class Clock:
    def __init__(self, now: float = 1_790_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def fake(clock):
    running = meta.start_fake(clock=clock, video_polls=2)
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


def connect_pages(running, identity: str = sim_module.BISU_LABEL, **kwargs) -> dict:
    return redirect_query(connect(running, ORG, "meta-pages", identity=identity, **kwargs))


def connect_ads(running, identity: str = sim_module.BISU_LABEL, **kwargs) -> dict:
    return redirect_query(connect(running, ORG, "meta-ads", identity=identity, **kwargs))


# --- Danh mục tool ---


def test_tools_are_prefixed_by_product_and_annotated(fake):
    tools = {tool.name: tool for tool in list_tools(fake)}
    assert all(name.startswith(("facebook_", "instagram_", "meta_pages_", "meta_ads_")) for name in tools)
    writes = {"facebook_publish_post", "facebook_reply_comment", "facebook_hide_comment", "facebook_delete_post",
              "instagram_publish", "instagram_reply_comment", "instagram_hide_comment", "meta_ads_create_campaign",
              "meta_ads_set_status", "meta_ads_update_budget"}
    for name, tool in tools.items():
        hints = tool.annotations
        assert hints.read_only_hint is (name not in writes), name
        if name in writes:
            assert hints.open_world_hint is True, name  # ra ngoài / tiêu tiền → người duyệt (ADR 017)
        # cAI chỉ nhận inputSchema phẳng không `default` (Spec 012).
        assert all("default" not in spec for spec in tool.input_schema.get("properties", {}).values()), name
    assert tools["facebook_delete_post"].annotations.destructive_hint is True
    assert {"meta_pages_list_accounts", "meta_ads_list_accounts", "meta_pages_preview_write",
            "meta_ads_preview_write"} <= set(tools)
    assert len(tools) == 27


# --- Đăng nhập ---


def test_business_token_connects_with_assets_and_never_expires(fake):
    assert connect_pages(fake)["oauth"] == "connected"
    [account] = accounts(fake, "meta-pages")
    assert account["label"] == "Hoa Mai Shop" and account["default"] and account["health"]["state"] == "ok"
    assert account["expires_at"] is None and account["write_access"] and account["assets_count"] == 2
    assets = httpx2.get(f"{fake.origin}/admin/assets", headers=admin_headers(fake, ORG, "meta-pages")).json()["assets"]
    assert {(item["id"], item["kind"], item["name"]) for item in assets} == {
        (sim_module.SHOP_PAGE, "facebook_page", "Hoa Mai Shop"), (sim_module.SHOP_IG, "instagram_account", "hoamai.shop")}
    # Page token không bao giờ vào kho: chỉ token tài khoản (Spec 132 §2).
    manager = fake.runtime.managers["meta-pages"]
    stored = json.dumps([record for _, record in manager.records(ORG)])
    assert "simpage-" not in stored
    # Mọi lời gọi Graph mang appsecret_proof (simulator từ chối nếu thiếu); secret bị lọc khỏi bản ghi request.
    graph_calls = [item for item in fake.sim.requests if "/oauth/" not in item["url"] and "debug_token" not in item["url"]]
    assert graph_calls and all(item["query"].get("appsecret_proof") == "<redacted>" for item in graph_calls)


def test_user_token_is_exchanged_for_long_lived_and_warns_before_expiry(fake, clock):
    connect_pages(fake, identity=sim_module.OWNER_LABEL)
    assert any(item["query"].get("grant_type") == "fb_exchange_token" for item in fake.sim.requests)
    [account] = accounts(fake, "meta-pages")
    assert account["label"] == "Trần Minh Anh"
    assert account["expires_at"] == pytest.approx(clock.now + 60 * DAY, abs=5)
    clock.now += 55 * DAY
    [account] = accounts(fake, "meta-pages")
    assert account["health"]["state"] == "expiring" and account["health"]["action"] == "reconnect"


def test_products_have_separate_accounts_and_login_configs(fake):
    connect_pages(fake)
    assert accounts(fake, "meta-ads") == []
    assert failed(fake, "meta_ads_list_ad_accounts")["code"] == errors.NOT_CONNECTED
    connect_ads(fake, identity=sim_module.OWNER_LABEL)
    [ads] = accounts(fake, "meta-ads")
    assert ads["label"] == "Trần Minh Anh" and ads["assets_count"] == 2
    ad_assets = httpx2.get(f"{fake.origin}/admin/assets", headers=admin_headers(fake, ORG, "meta-ads")).json()["assets"]
    assert {(item["id"], item["currency"], item["status"]) for item in ad_assets} == {
        (sim_module.VND_ACCOUNT, "VND", "active"), (sim_module.USD_ACCOUNT, "USD", "active")}
    started = httpx2.post(f"{fake.origin}/admin/oauth/start", json={"return_hint": "meta-ads"},
                          headers=admin_headers(fake, ORG, "meta-ads")).json()["authorization_url"]
    assert "ads_management" in urllib_query(started)["scope"]


def urllib_query(url: str) -> dict[str, str]:
    import urllib.parse

    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def test_login_dialog_uses_business_config_id_when_set():
    app = meta.MetaApp("app-1", "secret", "https://app.example/oauth/meta/callback", login_config_id="cfg-9")
    provider = meta.MetaOAuthProvider(app, meta.provider_client(lambda request, timeout: None),
                                      meta.PRODUCTS["meta-pages"])
    url = provider.authorization_url(state="s1", challenge="c", scopes=("pages_show_list",), login_hint=None)
    query = urllib_query(url)
    assert url.startswith("https://www.facebook.com/v26.0/dialog/oauth?")
    assert query == {"client_id": "app-1", "redirect_uri": "https://app.example/oauth/meta/callback", "state": "s1",
                     "response_type": "code", "config_id": "cfg-9", "override_default_response_type": "true"}


def test_read_only_grant_blocks_writes(fake):
    connect_pages(fake, read_only=True)
    [account] = accounts(fake, "meta-pages")
    assert account["write_access"] is False and account["health"]["action"] == "grant_write"
    assert ok(fake, "facebook_list_pages")["pages"]
    error = failed(fake, "facebook_publish_post", {"message": "Xin chào"}, key="k-ro")
    assert error["code"] == errors.INSUFFICIENT_SCOPE


# --- Page ---


def test_pages_posts_insights_and_page_choice(fake):
    connect_pages(fake, identity=sim_module.OWNER_LABEL)
    pages = ok(fake, "facebook_list_pages")["pages"]
    assert [page["name"] for page in pages] == ["Hoa Mai Shop", "Minh Anh Bakery"]
    assert pages[0]["instagram_account"] == {"ig_user_id": sim_module.SHOP_IG, "username": "hoamai.shop"}
    assert "access_token" not in json.dumps(pages)
    # Hai Page: thiếu page_id → model nhận danh sách để hỏi lại.
    error = failed(fake, "facebook_list_posts")
    assert error["code"] == errors.INVALID_ARGUMENT and len(error["details"]["pages"]) == 2
    posts = ok(fake, "facebook_list_posts", {"page_id": sim_module.BAKERY_PAGE})["posts"]
    assert [post["message"] for post in posts] == ["Bánh mì nướng mỗi sáng lúc 6 giờ"]
    insights = ok(fake, "facebook_page_insights", {"page_id": sim_module.SHOP_PAGE})["insights"]
    assert [row["metric"] for row in insights] == list(meta.PAGE_METRICS)
    error = failed(fake, "facebook_page_insights", {"page_id": sim_module.SHOP_PAGE, "metrics": "page_impressions"})
    assert error["code"] == errors.INVALID_ARGUMENT  # metric Meta đã bỏ
    assert failed(fake, "facebook_list_posts", {"page_id": "../me"})["code"] == errors.INVALID_ARGUMENT


def test_publish_post_replays_with_same_key_and_previews(fake):
    connect_pages(fake)
    preview = ok(fake, "meta_pages_preview_write", {"tool": "facebook_publish_post",
                                                     "args": json.dumps({"message": "Hoa mới về"})})
    assert preview["name"] == "Hoa Mai Shop" and preview["visibility"].startswith("Công khai ngay")
    assert preview["changes"] == [{"cell": "message", "before": "", "after": "Hoa mới về"}]
    created = ok(fake, "facebook_publish_post", {"message": "Hoa mới về"}, key="effect-1")
    again = ok(fake, "facebook_publish_post", {"message": "Hoa mới về"}, key="effect-1")
    assert again["replayed"] is True and again["post_id"] == created["post_id"]
    assert [post["message"] for post in fake.sim.posts.values()].count("Hoa mới về") == 1
    assert failed(fake, "facebook_publish_post", {"message": "Khác"}, key="effect-1")["code"] == \
        errors.IDEMPOTENCY_CONFLICT
    photo = ok(fake, "facebook_publish_post", {"message": "Ảnh", "image_url": "https://cdn.example/a.jpg",
                                               "published": False}, key="effect-2")
    assert photo["published"] is False and fake.sim.posts[photo["post_id"]]["is_published"] is False
    assert failed(fake, "facebook_publish_post", {"image_url": "http://insecure.example/a.jpg"},
                  key="effect-3")["code"] == errors.INVALID_ARGUMENT


def test_scheduled_post_window(fake, clock):
    connect_pages(fake)
    error = failed(fake, "facebook_publish_post", {"message": "Sớm quá", "scheduled_publish_time": int(clock.now + 60)},
                   key="s1")
    assert error["code"] == errors.INVALID_ARGUMENT
    preview = ok(fake, "meta_pages_preview_write", {"tool": "facebook_publish_post", "args": json.dumps(
        {"message": "Tuần sau", "scheduled_publish_time": int(clock.now + 7 * DAY)})})
    assert preview["visibility"].startswith("Lên lịch")
    created = ok(fake, "facebook_publish_post", {"message": "Tuần sau",
                                                 "scheduled_publish_time": int(clock.now + 7 * DAY)}, key="s2")
    assert created["published"] is False and created["scheduled_publish_time"]


def test_comments_reply_hide_and_delete(fake):
    connect_pages(fake)
    post_id = ok(fake, "facebook_list_posts")["posts"][0]["post_id"]
    comments = ok(fake, "facebook_list_comments", {"object_id": post_id})["comments"]
    assert comments[0]["author"] == "Khách Lan"
    comment_id = comments[0]["comment_id"]
    preview = ok(fake, "meta_pages_preview_write", {"tool": "facebook_reply_comment", "args": json.dumps(
        {"comment_id": comment_id, "message": "Dạ có ạ"})})
    assert preview["summary"].startswith("Trả lời bình luận của Khách Lan")
    reply = ok(fake, "facebook_reply_comment", {"comment_id": comment_id, "message": "Dạ có ạ"}, key="r1")
    assert fake.sim.comments[reply["reply_id"]]["from"]["name"] == "Hoa Mai Shop"
    replies = ok(fake, "facebook_list_comments", {"object_id": comment_id})["comments"]
    assert [item["message"] for item in replies] == ["Dạ có ạ"]
    ok(fake, "facebook_hide_comment", {"comment_id": comment_id, "hidden": True}, key="h1")
    assert fake.sim.comments[comment_id]["is_hidden"] is True
    preview = ok(fake, "meta_pages_preview_write", {"tool": "facebook_delete_post",
                                                     "args": json.dumps({"post_id": post_id})})
    assert preview["warnings"] == ["Không khôi phục được sau khi xóa."]
    ok(fake, "facebook_delete_post", {"post_id": post_id}, key="d1")
    assert post_id not in fake.sim.posts


# --- Instagram ---


def test_instagram_image_reels_and_carousel(fake):
    connect_pages(fake)
    media = ok(fake, "instagram_list_media")["media"]
    assert media[0]["caption"] == "Bó hoa hồng Ecuador"
    image = ok(fake, "instagram_publish", {"media_type": "IMAGE", "image_url": "https://cdn.example/hoa.jpg",
                                           "caption": "Hoa mới #hoa"}, key="ig1")
    assert image["permalink"].startswith("https://www.instagram.com/p/")
    # Video: chờ container FINISHED (simulator cần 2 lần hỏi) rồi mới đăng.
    reels = ok(fake, "instagram_publish", {"media_type": "REELS", "video_url": "https://cdn.example/clip.mp4"},
               key="ig2")
    assert fake.sim.media[reels["media_id"]]["media_product_type"] == "REELS"
    carousel = ok(fake, "instagram_publish", {"media_type": "CAROUSEL", "carousel_urls": json.dumps(
        ["https://cdn.example/1.jpg", "https://cdn.example/2.mp4"]), "caption": "Bộ sưu tập"}, key="ig3")
    assert fake.sim.media[carousel["media_id"]]["media_type"] == "CAROUSEL"
    assert failed(fake, "instagram_publish", {"media_type": "IMAGE", "video_url": "https://cdn.example/x.mp4"},
                  key="ig4")["code"] == errors.INVALID_ARGUMENT
    assert failed(fake, "instagram_publish", {"media_type": "IMAGE", "image_url": "https://cdn.example/x.jpg",
                                              "caption": "#a " * 31}, key="ig5")["code"] == errors.INVALID_ARGUMENT
    insights = ok(fake, "instagram_media_insights", {"media_id": image["media_id"]})["insights"]
    assert [row["metric"] for row in insights] == list(meta.IG_MEDIA_METRICS)


def test_instagram_quota_blocks_preview_and_publish(fake):
    connect_pages(fake)
    fake.sim.publishing_used[sim_module.SHOP_IG] = 100
    args = {"media_type": "IMAGE", "image_url": "https://cdn.example/hoa.jpg"}
    preview = ok(fake, "meta_pages_preview_write", {"tool": "instagram_publish", "args": json.dumps(args)})
    assert preview["blocked"]["code"] == errors.RATE_LIMITED and preview["quota"] == {"used": 100, "total": 100}
    error = failed(fake, "instagram_publish", args, key="q1")
    assert error["code"] == errors.RATE_LIMITED and error["retry_after"] == 3600


def test_video_still_processing_publishes_nothing(fake):
    fake.sim.video_polls = 1000
    fake.runtime.video_wait = 0
    connect_pages(fake)
    before = len(fake.sim.media)
    error = failed(fake, "instagram_publish", {"media_type": "REELS", "video_url": "https://cdn.example/long.mp4"},
                   key="v1")
    assert error["code"] == errors.PROVIDER_UNAVAILABLE and len(fake.sim.media) == before


def test_instagram_comments(fake):
    connect_pages(fake)
    media_id = ok(fake, "instagram_list_media")["media"][0]["media_id"]
    [comment] = ok(fake, "instagram_list_comments", {"media_id": media_id})["comments"]
    assert comment["username"] == "khach.ig"
    ok(fake, "instagram_reply_comment", {"comment_id": comment["comment_id"], "message": "Dạ 450k ạ"}, key="c1")
    ok(fake, "instagram_hide_comment", {"comment_id": comment["comment_id"]}, key="c2")
    assert fake.sim.comments[comment["comment_id"]]["hidden"] is True


# --- Quảng cáo ---


def test_ad_accounts_campaigns_and_money_units(fake):
    connect_ads(fake, identity=sim_module.OWNER_LABEL)
    listed = {item["ad_account_id"]: item for item in ok(fake, "meta_ads_list_ad_accounts")["ad_accounts"]}
    assert listed["act_1001"]["currency"] == "VND" and listed["act_1001"]["spend_cap"] == 50_000_000
    assert listed["act_2002"]["amount_spent"] == 42.0  # USD: đơn vị nhỏ nhất là cent
    error = failed(fake, "meta_ads_list_campaigns")
    assert error["code"] == errors.INVALID_ARGUMENT and len(error["details"]["ad_accounts"]) == 2
    [campaign] = ok(fake, "meta_ads_list_campaigns", {"ad_account_id": "act_1001"})["campaigns"]
    assert campaign["daily_budget"] == 200000 and campaign["currency"] == "VND"
    sets = ok(fake, "meta_ads_list_ad_sets", {"campaign_id": campaign["id"], "ad_account_id": "1001"})["ad_sets"]
    assert sets[0]["name"] == "Nữ 25-45 TP.HCM"
    rows = ok(fake, "meta_ads_insights", {"object_id": "act_1001", "date_preset": "last_7d"})["rows"]
    assert rows[0]["spend"] == "356000"
    assert failed(fake, "meta_ads_insights", {"object_id": "act_1001", "since": "2026-10-01"})["code"] == \
        errors.INVALID_ARGUMENT


def test_create_campaign_is_paused_and_preview_states_spend(fake):
    connect_ads(fake, identity=sim_module.OWNER_LABEL)
    args = {"ad_account_id": "act_2002", "name": "Black Friday", "objective": "OUTCOME_SALES", "daily_budget": 25.5}
    preview = ok(fake, "meta_ads_preview_write", {"tool": "meta_ads_create_campaign", "args": json.dumps(args)})
    assert preview["spend"]["currency"] == "USD" and preview["spend"]["daily_budget"] == 25.5
    assert preview["spend"]["monthly_max"] == pytest.approx(25.5 * 30.4)
    assert "chưa chi tiền" in preview["visibility"]
    created = ok(fake, "meta_ads_create_campaign", args, key="ad1")
    stored = fake.sim.campaigns[created["campaign_id"]]
    assert stored["status"] == "PAUSED" and stored["daily_budget"] == "2550" and stored["special_ad_categories"] == []
    housing = ok(fake, "meta_ads_create_campaign", args | {"name": "Nhà", "daily_budget": 0,
                                                           "special_ad_categories": "HOUSING"}, key="ad2")
    assert fake.sim.campaigns[housing["campaign_id"]]["special_ad_categories"] == ["HOUSING"]
    assert failed(fake, "meta_ads_create_campaign", args | {"lifetime_budget": 100}, key="ad3")["code"] == \
        errors.INVALID_ARGUMENT
    assert failed(fake, "meta_ads_create_campaign", args | {"special_ad_categories": "NONE,CREDIT"},
                  key="ad4")["code"] == errors.INVALID_ARGUMENT
    # validate_only (smoke D5): Meta kiểm tra hợp lệ, không tạo chiến dịch; thẻ duyệt không có khoản chi.
    before = len(fake.sim.campaigns)
    checked = ok(fake, "meta_ads_create_campaign", args | {"validate_only": True}, key="ad5")
    assert checked["validated"] is True and checked["campaign_id"] is None and len(fake.sim.campaigns) == before
    dry = ok(fake, "meta_ads_preview_write", {"tool": "meta_ads_create_campaign",
                                              "args": json.dumps(args | {"validate_only": True})})
    assert "spend" not in dry and "không tạo" in dry["summary"]


def test_activate_and_budget_change_preview_and_apply(fake):
    connect_ads(fake)
    [campaign] = ok(fake, "meta_ads_list_campaigns")["campaigns"]
    preview = ok(fake, "meta_ads_preview_write", {"tool": "meta_ads_set_status", "args": json.dumps(
        {"object_id": campaign["id"], "status": "ACTIVE"})})
    assert preview["changes"] == [{"cell": "status", "before": "PAUSED", "after": "ACTIVE"}]
    assert preview["spend"]["daily_budget"] == 200000 and preview["spend"]["ad_account_id"] == "act_1001"
    ok(fake, "meta_ads_set_status", {"object_id": campaign["id"], "status": "ACTIVE"}, key="st1")
    assert fake.sim.campaigns[campaign["id"]]["status"] == "ACTIVE"
    preview = ok(fake, "meta_ads_preview_write", {"tool": "meta_ads_update_budget", "args": json.dumps(
        {"object_id": campaign["id"], "daily_budget": 300000})})
    assert preview["changes"] == [{"cell": "daily_budget", "before": "200000 VND", "after": "300000 VND"}]
    assert preview["warnings"] == ["Đối tượng đang chạy: mức chi mới áp dụng ngay."]
    ok(fake, "meta_ads_update_budget", {"object_id": campaign["id"], "daily_budget": 300000}, key="b1")
    assert fake.sim.campaigns[campaign["id"]]["daily_budget"] == "300000"
    error = failed(fake, "meta_ads_update_budget", {"object_id": campaign["id"], "lifetime_budget": 5}, key="b2")
    assert error["code"] == errors.INVALID_ARGUMENT  # chiến dịch dùng ngân sách ngày


def test_ad_account_of_another_business_is_denied(fake):
    connect_ads(fake)  # BISU chỉ có act_1001
    error = failed(fake, "meta_ads_list_campaigns", {"ad_account_id": "act_2002"})
    assert error["code"] == errors.PERMISSION_DENIED


# --- Lỗi nhà cung cấp, thu hồi ---


def test_revoked_at_meta_marks_reauth_on_first_failed_call(fake):
    connect_pages(fake, identity=sim_module.OWNER_LABEL)
    assert ok(fake, "facebook_list_pages")["pages"]
    fake.sim.expire("owner")  # người dùng gỡ app ở Facebook › Tích hợp doanh nghiệp
    error = failed(fake, "facebook_list_pages")
    assert error["code"] == errors.REAUTH_REQUIRED
    [account] = accounts(fake, "meta-pages")
    assert account["status"] == "reauth_required" and account["health"]["action"] == "reconnect"
    # Kết nối lại cùng người dùng: cập nhật đúng tài khoản cũ.
    fake.sim.restore("owner")
    result = redirect_query(connect(fake, ORG, "meta-pages", identity=sim_module.OWNER_LABEL,
                                    account_id=account["account_id"]))
    assert result["oauth"] == "connected" and result["account"] == account["account_id"]
    assert accounts(fake, "meta-pages")[0]["health"]["state"] == "ok"


def test_reconnect_with_another_identity_is_rejected(fake):
    connect_pages(fake)
    [account] = accounts(fake, "meta-pages")
    result = redirect_query(connect(fake, ORG, "meta-pages", identity=sim_module.OWNER_LABEL,
                                    account_id=account["account_id"]))
    assert result == {"connector": "meta-pages", "oauth": "error", "reason": "account_mismatch"}
    assert [item["label"] for item in accounts(fake, "meta-pages")] == ["Hoa Mai Shop"]


def test_graph_rate_limits_retry_then_report_retry_after(fake):
    connect_pages(fake)
    fake.sim.inject(Fault("rate_limit", path_contains="/me/accounts", count=1))
    assert ok(fake, "facebook_list_pages")["pages"]  # mã 4 → backoff rồi thử lại
    fake.sim.inject(Fault("rate_limit", path_contains="/me/accounts", count=5, retry_after=120))
    error = failed(fake, "facebook_list_pages")
    assert error["code"] == errors.RATE_LIMITED and error["retry_after"] == 120
    assert accounts(fake, "meta-pages")[0]["health"]["state"] == "rate_limited"


def test_publish_server_error_is_outcome_unknown_and_not_resent(fake):
    connect_pages(fake)
    fake.sim.inject(Fault("server_error", path_contains="/feed", method="POST", count=3))
    error = failed(fake, "facebook_publish_post", {"message": "Có thể đã đăng"}, key="u1")
    assert error["code"] == errors.OUTCOME_UNKNOWN
    posts = [item for item in fake.sim.requests if item["method"] == "POST" and item["url"].endswith("/feed")]
    assert len(posts) == 1
    assert failed(fake, "facebook_publish_post", {"message": "Có thể đã đăng"}, key="u1")["code"] == \
        errors.OUTCOME_UNKNOWN


def test_error_mapping_from_graph_codes():
    from connector_kit.http import HttpResponse

    def mapped(status: int, body: dict) -> str:
        return graph_module.error_from(HttpResponse(status, {}, json.dumps(body).encode())).code

    assert mapped(400, {"error": {"code": 190, "message": "expired"}}) == errors.REAUTH_REQUIRED
    assert mapped(403, {"error": {"code": 200, "message": "(#200) Requires pages_manage_posts"}}) == \
        errors.INSUFFICIENT_SCOPE
    assert mapped(403, {"error": {"code": 10, "message": "no permission"}}) == errors.PERMISSION_DENIED
    assert mapped(400, {"error": {"code": 100, "message": "Object with ID 'x' does not exist"}}) == errors.NOT_FOUND
    assert mapped(400, {"error": {"code": 100, "message": "Invalid parameter"}}) == errors.INVALID_ARGUMENT
    assert mapped(500, {"error": {"code": 1, "message": "unknown"}}) == errors.PROVIDER_ERROR
    usage = json.dumps({"1": [{"estimated_time_to_regain_access": 3}]})
    signal = graph_module.meta_rate_limited(HttpResponse(400, {"x-business-use-case-usage": usage},
                                                 json.dumps({"error": {"code": 80004}}).encode()))
    assert signal.limited and signal.retry_after == 180
    assert graph_module.meta_rate_limited(HttpResponse(400, {}, b'{"error": {"code": 100}}')) is None


def test_appsecret_proof_is_hmac_of_token():
    import hashlib
    import hmac

    assert graph_module.appsecret_proof("tok", "sec") == hmac.new(b"sec", b"tok", hashlib.sha256).hexdigest()
    assert meta.currency_offset("VND") == 1 and meta.currency_offset("usd") == 100
