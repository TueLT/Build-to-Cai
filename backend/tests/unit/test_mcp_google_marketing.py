"""Connector Google marketing (Spec 134): server thật trên Google giả (`tools/mcp_google_marketing/google_marketing_sim.py`),
không gọi Google.

Bốn product chung một OAuth client (`google-ads`, `google-analytics`, `youtube`, `search-console`), tài khoản quảng cáo
của chủ shop và của agency (tài khoản người quản lý + tài khoản con qua `login-customer-id`), GAQL chỉ đọc, tạo chiến
dịch Search nguyên tử ở trạng thái tạm dừng, bản xem trước có khoản chi, upload YouTube resumable nhiều đoạn, thu hồi chỉ
ở tài khoản Google cuối cùng, lỗi quota/scope/project chưa được duyệt.
"""

import json
import urllib.parse

import httpx2
import pytest

from domain.payload_schema import schema_issues
from tests.connector_support import TOOLS, admin_headers, connect, list_tools, load_tool_module, mcp_call, redirect_query

from connector_kit import errors  # noqa: E402 — sys.path do connector_support thêm
from connector_kit.simulator import Fault

marketing = load_tool_module("cai_mcp_google_marketing_server", TOOLS / "mcp_google_marketing" / "server.py")
sim_module = __import__("google_marketing_sim")

ORG = "org-marketing-a"
VIDEO = "https://cdn.example.com/tet.mp4"
BIG_VIDEO = "https://cdn.example.com/big.mp4?size=20000000"
HEADLINES = json.dumps(["Hoa Tết giao trong ngày", "Hoa tươi TP.HCM", "Đặt hoa online dễ dàng"])
DESCRIPTIONS = json.dumps(["Hoa tươi mỗi sáng, giao tận nơi trong 2 giờ.", "Chọn mẫu, đặt online, nhận hoa đúng giờ."])
KEYWORDS = json.dumps(["hoa tết", "đặt hoa online", "hoa tươi quận 1"])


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
    running = marketing.start_fake(clock=clock)
    yield running
    running.stop()


def accounts(running, connector: str, org: str = ORG) -> list[dict]:
    response = httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, org, connector))
    assert response.status_code == 200, response.text
    return response.json()["accounts"]


def assets(running, connector: str, org: str = ORG) -> list[dict]:
    response = httpx2.get(f"{running.origin}/admin/assets", headers=admin_headers(running, org, connector))
    assert response.status_code == 200, response.text
    return response.json()["assets"]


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


def preview(running, tool: str, args: dict, *, family: str = "google_ads") -> dict:
    return ok(running, f"{family}_preview_write", {"tool": tool, "args": json.dumps(args)})


def link(running, product: str, identity: str = sim_module.OWNER_EMAIL, org: str = ORG, **kwargs) -> dict:
    return redirect_query(connect(running, org, product, identity=identity, **kwargs))


def disconnect(running, product: str, org: str = ORG) -> dict:
    response = httpx2.post(f"{running.origin}/admin/oauth/disconnect", json={},
                           headers=admin_headers(running, org, product))
    assert response.status_code == 200, response.text
    return response.json()


def requests_to(running, fragment: str, method: str | None = None) -> list[dict]:
    return [item for item in running.sim.requests if fragment in item["url"]
            and (method is None or item["method"] == method)]


def campaign_args(**overrides) -> dict:
    return {"name": "Hoa Tết 2027 - tìm kiếm", "daily_budget": 200000, "final_url": "https://hoamai.vn/hoa-tet",
            "headlines": HEADLINES, "descriptions": DESCRIPTIONS, "keywords": KEYWORDS} | overrides


def upload_args(**overrides) -> dict:
    return {"video_url": VIDEO, "title": "Cách cắm hoa Tết", "privacy_status": "unlisted",
            "made_for_kids": False} | overrides


# --- Danh mục tool ---


def test_tools_are_prefixed_by_product_and_annotated(fake):
    tools = {tool.name: tool for tool in list_tools(fake)}
    families = ("google_ads_", "google_analytics_", "youtube_", "search_console_")
    for name in tools:
        # Mỗi tool thuộc đúng một họ (Spec 132 §1): mục danh mục chỉ liệt kê tool của mình.
        assert sum(name.startswith(prefix) for prefix in families) == 1, name
    writes = {"google_ads_create_search_campaign", "google_ads_set_status", "google_ads_update_budget",
              "youtube_upload_video"}
    for name, tool in tools.items():
        assert tool.annotations.read_only_hint is (name not in writes), name
        assert all("default" not in spec for spec in tool.input_schema.get("properties", {}).values()), name
        # Tập con JSON Schema cAI nhận (không thì tool không bật được: `unsupported_schema`).
        assert schema_issues(tool.input_schema) == [], name
    for name in writes:
        assert tools[name].annotations.open_world_hint is True, name  # công khai / tiêu tiền → người duyệt
    # GA4 và Search Console không có tool ghi (Spec 134 §4).
    assert not [name for name in writes if name.startswith(("google_analytics_", "search_console_"))]
    assert {"privacy_status", "made_for_kids", "video_url", "title"} <= set(
        tools["youtube_upload_video"].input_schema["required"])
    assert len(tools) == 24


# --- Đăng nhập ---


def test_each_product_asks_only_its_own_scopes_with_offline_consent(fake):
    started = httpx2.post(f"{fake.origin}/admin/oauth/start", json={"return_hint": "google-analytics"},
                          headers=admin_headers(fake, ORG, "google-analytics"))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.json()["authorization_url"]).query))
    assert query["client_id"] == sim_module.FAKE_CLIENT_ID and query["code_challenge_method"] == "S256"
    assert query["access_type"] == "offline" and query["prompt"] == "consent"
    assert set(query["scope"].split()) == {"https://www.googleapis.com/auth/analytics.readonly", "openid", "email"}
    assert query["redirect_uri"].endswith("/oauth/google-marketing/callback")

    assert link(fake, "google-analytics")["oauth"] == "connected"
    [account] = accounts(fake, "google-analytics")
    assert account["label"] == sim_module.OWNER_EMAIL and account["default"]
    stored = fake.runtime.managers["google-analytics"].records(ORG)[0][1]
    assert set(stored["credentials"]) == {"refresh_token", "subject"}  # access token chỉ ở bộ nhớ
    assert stored["credentials"]["subject"] == sim_module.OWNER_EMAIL
    assert assets(fake, "google-analytics") == [{
        "id": sim_module.PROPERTY, "kind": "ga4_property", "name": "hoamai.vn - GA4",
        "url": f"https://analytics.google.com/analytics/web/#/p{sim_module.PROPERTY}/reports/intelligenthome"}]
    exchange = [item for item in requests_to(fake, "/token") if item["form"].get("grant_type") == "authorization_code"]
    assert exchange[0]["form"]["client_secret"] == "<redacted>" and exchange[0]["form"]["code_verifier"]


def test_ads_assets_list_manager_clients_with_login_customer_id(fake):
    link(fake, "google-ads", identity=sim_module.AGENCY_EMAIL)
    listed = {item["id"]: item for item in assets(fake, "google-ads")}
    assert {key: item["kind"] for key, item in listed.items()} == {sim_module.MANAGER_CUSTOMER: "google_ads_manager",
                                                                    sim_module.CLIENT_CUSTOMER: "google_ads_customer"}
    assert listed[sim_module.CLIENT_CUSTOMER]["currency"] == "USD"
    assert {item["status"] for item in listed.values()} == {"active"}
    customers = {item["customer_id"]: item for item in ok(fake, "google_ads_list_customers")["customers"]}
    assert customers[sim_module.CLIENT_CUSTOMER]["login_customer_id"] == sim_module.MANAGER_CUSTOMER
    assert customers[sim_module.MANAGER_CUSTOMER]["manager"] is True
    # Không chỉ customer_id: tài khoản con duy nhất không phải người quản lý được chọn, gọi qua login-customer-id.
    body = ok(fake, "google_ads_campaigns")
    assert body["customer_id"] == sim_module.CLIENT_CUSTOMER and body["campaigns"] == []
    dashed = f"{sim_module.CLIENT_CUSTOMER[:3]}-{sim_module.CLIENT_CUSTOMER[3:6]}-{sim_module.CLIENT_CUSTOMER[6:]}"
    assert ok(fake, "google_ads_campaigns", {"customer_id": dashed})["customer_id"] == sim_module.CLIENT_CUSTOMER
    missing = failed(fake, "google_ads_campaigns", {"customer_id": sim_module.SHOP_CUSTOMER})
    assert missing["code"] == errors.NOT_FOUND and len(missing["details"]["customers"]) == 2


def test_read_only_grant_blocks_youtube_upload(fake):
    link(fake, "youtube", read_only=True)
    assert not accounts(fake, "youtube")[0]["write_access"]
    assert ok(fake, "youtube_channel")["channel"]["handle"] == "@hoamaishop"
    assert failed(fake, "youtube_upload_video", upload_args(), key="u1")["code"] == errors.INSUFFICIENT_SCOPE


# --- Google Ads: đọc ---


def test_campaigns_show_budget_ads_and_last_30_days(fake):
    link(fake, "google-ads")
    body = ok(fake, "google_ads_campaigns")
    assert body["customer_id"] == sim_module.SHOP_CUSTOMER and body["currency"] == "VND"
    [campaign] = body["campaigns"]
    assert campaign["campaign_id"] == sim_module.SEED_CAMPAIGN and campaign["status"] == "PAUSED"
    assert campaign["daily_budget"] == 200000 and campaign["budget_shared"] is False
    assert campaign["ads"] == {"ads": 1, "approved": 1, "under_review": 0, "disapproved": 0}
    assert campaign["last_30_days"]["clicks"] == 85 * 30 and campaign["last_30_days"]["cost"] == 170_000 * 30
    assert "budget_resource" not in campaign


def test_report_by_day_and_validation(fake):
    link(fake, "google-ads")
    body = ok(fake, "google_ads_report", {"start_date": "2026-09-01", "end_date": "2026-09-07", "by_day": True})
    assert len(body["rows"]) == 7 and body["rows"][0]["date"] == "2026-09-01"
    assert body["rows"][0]["campaign"]["name"] == "Hoa Tết - tìm kiếm" and body["rows"][0]["metrics"]["clicks"] == 85
    query = requests_to(fake, "googleAds:search")[-1]["json"]["query"]
    assert "segments.date BETWEEN '2026-09-01' AND '2026-09-07'" in query
    assert failed(fake, "google_ads_report", {"start_date": "2026-09-07", "end_date": "2026-09-01"})["code"] == \
        errors.INVALID_ARGUMENT
    assert failed(fake, "google_ads_report", {"start_date": "2026-01-01", "end_date": "2026-09-01",
                                              "by_day": True})["code"] == errors.INVALID_ARGUMENT


@pytest.mark.parametrize("query", [
    "DELETE FROM campaign", "SELECT campaign.id FROM campaign; SELECT customer.id FROM customer",
    "campaign.id FROM campaign", "SELECT campaign.id", "  -- SELECT campaign.id FROM campaign",
])
def test_query_accepts_only_one_select(fake, query):
    link(fake, "google-ads")
    error = failed(fake, "google_ads_query", {"query": query})
    assert error["code"] == errors.INVALID_ARGUMENT and "SELECT" in error["message"]
    assert not requests_to(fake, "googleAds:search", "POST")[2:]  # chỉ hai lời gọi tra tài khoản, không gửi câu này


def test_query_returns_rows_and_google_errors(fake):
    link(fake, "google-ads")
    body = ok(fake, "google_ads_query", {"query": "SELECT campaign.id, campaign.name FROM campaign;"})
    assert body["rows"] == [{"campaign": {"id": sim_module.SEED_CAMPAIGN, "name": "Hoa Tết - tìm kiếm",
                                          "resourceName": f"customers/{sim_module.SHOP_CUSTOMER}/campaigns/"
                                                          f"{sim_module.SEED_CAMPAIGN}"}}]
    assert body["field_mask"] == "campaign.id,campaign.name" and body["truncated"] is False
    error = failed(fake, "google_ads_query", {"query": "SELECT foo.bar FROM nothing_here"})
    assert error["code"] == errors.INVALID_ARGUMENT and error["details"]["request_id"] == "sim-request-0001"
    assert error["details"]["google_ads_codes"] == ["UNEXPECTED_INPUT"]


def test_test_access_project_explains_permission(clock):
    running = marketing.start_fake(clock=clock, project_access="test")
    try:
        link(running, "google-ads")
        error = failed(running, "google_ads_list_customers")
        assert error["code"] == errors.PERMISSION_DENIED and "Explorer" in error["message"]
        # Lỗi do project, không phải do tài khoản: tài khoản không bị đánh dấu kết nối lại.
        assert accounts(running, "google-ads")[0]["status"] == "connected"
    finally:
        running.stop()


# --- Google Ads: ghi ---


def test_create_search_campaign_is_atomic_paused_and_replays(fake):
    link(fake, "google-ads")
    body = ok(fake, "google_ads_create_search_campaign", campaign_args(countries="VN,US", path1="hoa-tet"), key="c1")
    assert body["status"] == "PAUSED" and body["daily_budget"] == 200000 and body["currency"] == "VND"
    assert body["campaign_id"] and body["ad_group_id"] and body["keywords"] == 3
    [mutation] = [item for item in fake.sim.mutations if "operations" in item]
    operations = mutation["operations"]
    kinds = [next(iter(item)) for item in operations]
    assert kinds == ["campaignBudgetOperation", "campaignOperation", "campaignCriterionOperation",
                     "campaignCriterionOperation", "campaignCriterionOperation", "adGroupOperation",
                     "adGroupCriterionOperation", "adGroupCriterionOperation", "adGroupCriterionOperation",
                     "adGroupAdOperation"]
    budget = operations[0]["campaignBudgetOperation"]["create"]
    assert budget["amountMicros"] == str(200000 * 1_000_000) and budget["resourceName"].endswith("/campaignBudgets/-1")
    campaign = operations[1]["campaignOperation"]["create"]
    assert campaign["status"] == "PAUSED" and campaign["advertisingChannelType"] == "SEARCH"
    assert campaign["networkSettings"]["targetContentNetwork"] is False and "targetSpend" in campaign
    assert "containsEuPoliticalAdvertising" not in campaign
    targets = [item["campaignCriterionOperation"]["create"] for item in operations[2:5]]
    assert [item.get("location", item.get("language")) for item in targets] == [
        {"geoTargetConstant": "geoTargetConstants/2704"}, {"geoTargetConstant": "geoTargetConstants/2840"},
        {"languageConstant": "languageConstants/1040"}]
    rsa = operations[-1]["adGroupAdOperation"]["create"]["ad"]
    assert rsa["finalUrls"] == ["https://hoamai.vn/hoa-tet"] and rsa["responsiveSearchAd"]["path1"] == "hoa-tet"
    assert operations[6]["adGroupCriterionOperation"]["create"]["keyword"] == {"text": "hoa tết", "matchType": "PHRASE"}
    replay = ok(fake, "google_ads_create_search_campaign", campaign_args(countries="VN,US", path1="hoa-tet"), key="c1")
    assert replay["replayed"] is True and len([item for item in fake.sim.mutations if "operations" in item]) == 1
    listed = ok(fake, "google_ads_campaigns")["campaigns"]
    created = next(item for item in listed if item["campaign_id"] == body["campaign_id"])
    assert created["status"] == "PAUSED" and created["ads"]["under_review"] == 1


def test_create_rejections_create_nothing(fake):
    link(fake, "google-ads")
    two = json.dumps(["Hoa Tết", "Hoa tươi"])
    assert failed(fake, "google_ads_create_search_campaign", campaign_args(headlines=two), key="a")["code"] == \
        errors.INVALID_ARGUMENT
    long_line = json.dumps(["x" * 31, "Hoa tươi", "Đặt hoa"])
    assert "30 ký tự" in failed(fake, "google_ads_create_search_campaign", campaign_args(headlines=long_line),
                                key="b")["message"]
    assert failed(fake, "google_ads_create_search_campaign", campaign_args(bidding="manual_cpc"), key="c")["code"] == \
        errors.INVALID_ARGUMENT
    unknown = failed(fake, "google_ads_create_search_campaign", campaign_args(countries="VN,ZZ"), key="d")
    assert unknown["code"] == errors.INVALID_ARGUMENT and "ZZ" in unknown["message"]
    # Tên trùng: Google từ chối cả lệnh nguyên tử, không có phần nào được tạo.
    duplicate = failed(fake, "google_ads_create_search_campaign", campaign_args(name="Hoa Tết - tìm kiếm"), key="e")
    assert duplicate["code"] == errors.INVALID_ARGUMENT and duplicate["details"]["google_ads_codes"] == [
        "DUPLICATE_CAMPAIGN_NAME"]
    assert not [item for item in fake.sim.mutations if "operations" in item]
    assert len(fake.sim.campaigns) == 1 and len(fake.sim.budgets) == 1


def test_create_preview_shows_spend_and_ad_text(fake):
    link(fake, "google-ads")
    shown = preview(fake, "google_ads_create_search_campaign", campaign_args(bidding="manual_cpc", cpc_bid=5000))
    assert shown["summary"].startswith("Tạo chiến dịch") and shown["link"] == "https://hoamai.vn/hoa-tet"
    assert shown["spend"] == {"ad_account_id": sim_module.SHOP_CUSTOMER, "currency": "VND", "daily_budget": 200000,
                              "lifetime_budget": None, "monthly_max": 6_080_000, "account_spend_cap": None,
                              "amount_spent": None, "note": marketing.PAUSED_NOTE}
    cells = {change["cell"]: change["after"] for change in shown["changes"]}
    assert cells["ngân sách ngày"] == "200.000 VND" and cells["trạng thái"] == "PAUSED (tạm dừng)"
    assert cells["giá thầu"] == "CPC thủ công: 5.000 VND/nhấp" and cells["tiêu đề 3"] == "Đặt hoa online dễ dàng"
    assert cells["từ khóa (PHRASE)"] == "hoa tết; đặt hoa online; hoa tươi quận 1"
    assert any("2 lần ngân sách ngày" in text for text in shown["warnings"]) and "blocked" not in shown
    blocked = preview(fake, "google_ads_create_search_campaign", campaign_args(languages="xx"))
    assert blocked["blocked"]["code"] == errors.INVALID_ARGUMENT
    assert not fake.sim.mutations  # xem trước không ghi gì


def test_enable_preview_warns_and_set_status(fake):
    link(fake, "google-ads")
    created = ok(fake, "google_ads_create_search_campaign", campaign_args(), key="c1")
    shown = preview(fake, "google_ads_set_status", {"campaign_id": created["campaign_id"], "status": "ENABLED"})
    assert shown["changes"] == [{"cell": "trạng thái", "before": "PAUSED", "after": "ENABLED"}]
    assert shown["spend"]["daily_budget"] == 200000 and shown["spend"]["monthly_max"] == 6_080_000
    assert any("chờ Google duyệt" in text for text in shown["warnings"])
    body = ok(fake, "google_ads_set_status", {"campaign_id": created["campaign_id"], "status": "ENABLED"}, key="s1")
    assert body["status"] == "ENABLED" and body["previous_status"] == "PAUSED"
    assert fake.sim.campaigns[created["campaign_id"]]["status"] == "ENABLED"
    pause = preview(fake, "google_ads_set_status", {"campaign_id": created["campaign_id"], "status": "PAUSED"})
    assert "spend" not in pause and "ngừng" in pause["visibility"]
    assert failed(fake, "google_ads_set_status", {"campaign_id": "999", "status": "PAUSED"}, key="s2")["code"] == \
        errors.NOT_FOUND


def test_update_budget_preview_and_write(fake):
    link(fake, "google-ads")
    args = {"campaign_id": sim_module.SEED_CAMPAIGN, "daily_budget": 350000.4}
    shown = preview(fake, "google_ads_update_budget", args)
    assert shown["changes"] == [{"cell": "ngân sách ngày", "before": "200.000 VND", "after": "350.000 VND"}]
    assert shown["spend"]["daily_budget"] == 350000 and shown["spend"]["monthly_max"] == 10_640_000
    # Tiền có số lẻ (USD…) giữ hai số thập phân, viết kiểu Việt Nam.
    assert marketing.money_text(1234.5, "USD") == "1.234,50 USD"
    body = ok(fake, "google_ads_update_budget", args, key="b1")
    assert body["daily_budget"] == 350000 and body["previous_daily_budget"] == 200000
    assert fake.sim.budgets[sim_module.SEED_BUDGET]["amount_micros"] == 350000 * 1_000_000
    [mutation] = [item for item in fake.sim.mutations if "budgets" in item]
    assert mutation["budgets"]["operations"][0]["updateMask"] == "amount_micros"
    fake.sim.budgets[sim_module.SEED_BUDGET]["explicitly_shared"] = True
    shared = failed(fake, "google_ads_update_budget", args | {"daily_budget": 400000}, key="b2")
    assert shared["code"] == errors.INVALID_ARGUMENT and "chia sẻ" in shared["message"]


# --- Google Analytics ---


def test_analytics_report_realtime_and_metadata(fake):
    link(fake, "google-analytics")
    properties = ok(fake, "google_analytics_properties")["properties"]
    assert properties == [{"property_id": sim_module.PROPERTY, "name": "hoamai.vn - GA4",
                           "property_type": "PROPERTY_TYPE_ORDINARY", "account_id": "100001",
                           "account_name": "Hoa Mai Shop"}]
    body = ok(fake, "google_analytics_report", {"metrics": "sessions,conversions",
                                                "dimensions": "sessionDefaultChannelGroup"})
    assert body["property_id"] == sim_module.PROPERTY and len(body["rows"]) == 3
    assert body["rows"][0] == {"dimensions": {"sessionDefaultChannelGroup": "Organic Search"},
                               "metrics": {"sessions": "1200", "conversions": "600"}}
    assert body["quota_remaining"] == {"tokens_per_day": 199_988, "tokens_per_hour": 39_988}
    sent = requests_to(fake, ":runReport")[0]["json"]
    assert sent["dateRanges"] == [{"startDate": "28daysAgo", "endDate": "yesterday"}]
    assert sent["orderBys"] == [{"metric": {"metricName": "sessions"}, "desc": True}]
    bad = failed(fake, "google_analytics_report", {"metrics": "nonsense"})
    assert bad["code"] == errors.INVALID_ARGUMENT and "nonsense" in bad["message"]
    assert failed(fake, "google_analytics_report", {"metrics": "sessions", "start_date": "last week"})["code"] == \
        errors.INVALID_ARGUMENT
    realtime = ok(fake, "google_analytics_realtime", {"dimensions": "country"})
    assert realtime["rows"][0]["metrics"] == {"activeUsers": "40"}
    metadata = ok(fake, "google_analytics_metadata", {"search": "session"})
    assert [item["api_name"] for item in metadata["dimensions"]] == ["sessionDefaultChannelGroup"]
    assert [item["api_name"] for item in metadata["metrics"]] == ["sessions"]
    denied = failed(fake, "google_analytics_report", {"metrics": "sessions", "property_id": "properties/999"})
    assert denied["code"] == errors.PERMISSION_DENIED


# --- YouTube ---


def test_youtube_channel_and_videos(fake):
    link(fake, "youtube")
    channel = ok(fake, "youtube_channel")["channel"]
    assert channel["channel_id"] == sim_module.CHANNEL and channel["subscribers"] == 1840
    videos = ok(fake, "youtube_videos", {"limit": 5})["videos"]
    assert [video["title"] for video in videos] == ["Bó hoa 20/10 giao trong ngày", "Cách giữ hoa tươi lâu"]
    assert videos[0]["url"].startswith("https://www.youtube.com/watch?v=") and videos[0]["made_for_kids"] is False
    assert assets(fake, "youtube") == [{"id": sim_module.CHANNEL, "kind": "youtube_channel", "name": "Hoa Mai Shop",
                                        "url": f"https://www.youtube.com/channel/{sim_module.CHANNEL}"}]


def test_youtube_upload_is_resumable_in_chunks(fake, clock):
    link(fake, "youtube")
    body = ok(fake, "youtube_upload_video", upload_args(video_url=BIG_VIDEO, privacy_status="private",
                                                        publish_at="2026-10-01T09:00:00+07:00",
                                                        contains_synthetic_media=True, tags="hoa tết, cắm hoa"),
              key="v1")
    assert body["privacy_status"] == "private" and body["publish_at"] == "2026-10-01T02:00:00Z"
    assert body["upload_status"] == "uploaded" and body["url"].endswith(body["video_id"])
    start = requests_to(fake, "/upload/youtube/v3/videos", "POST")[0]
    assert start["query"] == {"uploadType": "resumable", "part": "snippet,status"}
    assert start["json"]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                                       "containsSyntheticMedia": True, "embeddable": True,
                                       "publishAt": "2026-10-01T02:00:00Z"}
    assert start["json"]["snippet"]["tags"] == ["hoa tết", "cắm hoa"]
    # 20 000 000 byte theo đoạn 8 MiB: hai lần 308 rồi đoạn cuối 200.
    assert len(requests_to(fake, "/upload/youtube/v3/videos", "PUT")) == 3
    uploaded = fake.sim.videos[-1]
    assert uploaded["bytes"] == 20_000_000 and uploaded["privacy"] == "private"
    replay = ok(fake, "youtube_upload_video", upload_args(video_url=BIG_VIDEO, privacy_status="private",
                                                          publish_at="2026-10-01T09:00:00+07:00",
                                                          contains_synthetic_media=True, tags="hoa tết, cắm hoa"),
                key="v1")
    assert replay["replayed"] is True and len(requests_to(fake, "/upload/youtube/v3/videos", "POST")) == 1


def test_youtube_upload_rules_and_preview(fake):
    link(fake, "youtube")
    scheduled = failed(fake, "youtube_upload_video", upload_args(publish_at="2026-10-01T09:00:00+07:00"), key="a")
    assert scheduled["code"] == errors.INVALID_ARGUMENT and "private" in scheduled["message"]
    assert failed(fake, "youtube_upload_video", upload_args(title="<b>Hoa</b>"), key="b")["code"] == \
        errors.INVALID_ARGUMENT
    assert failed(fake, "youtube_upload_video", upload_args(privacy_status="private",
                                                            publish_at="2020-01-01T00:00:00Z"), key="c")["code"] == \
        errors.INVALID_ARGUMENT
    shown = preview(fake, "youtube_upload_video", upload_args(made_for_kids=True), family="youtube")
    assert shown["name"] == "Hoa Mai Shop (@hoamaishop)" and shown["link"] == VIDEO
    assert shown["visibility"] == "Không công khai: chỉ người có link xem được"
    cells = {change["cell"]: change["after"] for change in shown["changes"]}
    assert cells["dành cho trẻ em"] == "có" and cells["nội dung tổng hợp/AI"] == "không"
    assert any("COPPA" in text for text in shown["warnings"]) and any("100 video" in text for text in shown["warnings"])
    assert not requests_to(fake, "/upload/")


def test_youtube_quota_exceeded_is_rate_limited_for_an_hour(fake):
    link(fake, "youtube")
    fake.sim.uploads_left = 0
    error = failed(fake, "youtube_upload_video", upload_args(), key="q1")
    assert error["code"] == errors.RATE_LIMITED and error["retry_after"] == 3600
    assert not requests_to(fake, "/upload/youtube/v3/videos", "PUT")


# --- Search Console ---


def test_search_console_reads(fake):
    link(fake, "search-console")
    sites = ok(fake, "search_console_sites")["sites"]
    assert [item["site_url"] for item in sites] == [sim_module.SITE_DOMAIN, sim_module.SITE_URL]
    missing = failed(fake, "search_console_search_analytics", {"start_date": "2026-09-01", "end_date": "2026-09-20"})
    assert missing["code"] == errors.INVALID_ARGUMENT and len(missing["details"]["sites"]) == 2
    body = ok(fake, "search_console_search_analytics", {"start_date": "2026-09-01", "end_date": "2026-09-20",
                                                        "dimensions": "query,device", "query_contains": "hoa",
                                                        "site_url": sim_module.SITE_DOMAIN})
    assert body["rows"][0] == {"query": "hoa tết", "device": "MOBILE", "clicks": 120, "impressions": 2400,
                               "ctr": 0.05, "position": 3.2}
    sent = requests_to(fake, "searchAnalytics/query")[0]
    assert "sc-domain%3Ahoamai.vn" in sent["url"]
    assert sent["json"]["dimensionFilterGroups"] == [{"filters": [{"dimension": "query", "operator": "contains",
                                                                   "expression": "hoa"}]}]
    assert failed(fake, "search_console_search_analytics", {"start_date": "2026-09-01", "end_date": "2026-09-20",
                                                            "dimensions": "keyword",
                                                            "site_url": sim_module.SITE_URL})["code"] == \
        errors.INVALID_ARGUMENT
    sitemaps = ok(fake, "search_console_sitemaps", {"site_url": sim_module.SITE_URL})["sitemaps"]
    assert sitemaps[0]["path"] == sim_module.SITE_URL + "sitemap.xml" and sitemaps[0]["contents"][0]["submitted"] == 42
    inspected = ok(fake, "search_console_inspect_url", {"url": sim_module.SITE_URL + "moi",
                                                        "site_url": sim_module.SITE_URL})
    assert inspected["verdict"] == "NEUTRAL" and inspected["coverage_state"] == "URL is unknown to Google"
    assert assets(fake, "search-console")[0] == {
        "id": sim_module.SITE_DOMAIN, "kind": "search_console_site", "name": sim_module.SITE_DOMAIN,
        "status": "owner", "url": "https://search.google.com/search-console?resource_id=sc-domain%3Ahoamai.vn"}


# --- Token, thu hồi, lỗi ---


def test_disconnect_revokes_only_the_last_google_account_of_the_user(fake):
    link(fake, "google-ads")
    link(fake, "google-analytics")
    link(fake, "google-analytics", org="org-marketing-b")
    # Ngắt Analytics ở org A: người dùng còn tài khoản khác trên server → không gọi /revoke (Spec 134 §2).
    assert disconnect(fake, "google-analytics")["revoked"] is False and not requests_to(fake, "/revoke")
    assert ok(fake, "google_ads_campaigns")["campaigns"]  # Google Ads vẫn chạy
    assert ok(fake, "google_analytics_properties", org="org-marketing-b")["properties"]
    assert failed(fake, "google_analytics_properties")["code"] == errors.NOT_CONNECTED
    disconnect(fake, "google-ads")
    assert not requests_to(fake, "/revoke")
    # Tài khoản cuối cùng của người dùng: thu hồi thật ở Google.
    assert disconnect(fake, "google-analytics", org="org-marketing-b")["revoked"] is True
    assert requests_to(fake, "/revoke")[0]["form"]["token"] == "<redacted>"
    assert not fake.sim.refreshes


def test_early_revoked_access_token_is_renewed_once(fake):
    link(fake, "youtube")
    for token in list(fake.sim.access):
        fake.sim.access.pop(token)
    assert ok(fake, "youtube_channel")["channel"]["title"] == "Hoa Mai Shop"
    refreshes = [item for item in requests_to(fake, "/token") if item["form"].get("grant_type") == "refresh_token"]
    assert len(refreshes) == 1


def test_user_revoking_access_marks_reauth(fake):
    link(fake, "search-console")
    fake.sim.expire("owner")
    assert failed(fake, "search_console_sites")["code"] == errors.REAUTH_REQUIRED
    [account] = accounts(fake, "search-console")
    assert account["status"] == "reauth_required" and account["health"]["action"] == "reconnect"


def test_short_rate_limit_is_retried(fake):
    link(fake, "google-analytics")
    fake.sim.inject(Fault("rate_limit", path_contains=":runReport", count=1))
    body = ok(fake, "google_analytics_report", {"metrics": "sessions"})
    assert len(body["rows"]) == 1 and len(requests_to(fake, ":runReport")) == 2


def test_server_error_on_ads_write_is_outcome_unknown(fake):
    link(fake, "google-ads")
    fake.sim.inject(Fault("server_error", path_contains="googleAds:mutate", status=503, count=5))
    error = failed(fake, "google_ads_create_search_campaign", campaign_args(), key="x")
    assert error["code"] == errors.OUTCOME_UNKNOWN
    assert len(requests_to(fake, "googleAds:mutate")) == 1  # lệnh tạo không thử lại khi không rõ kết quả
