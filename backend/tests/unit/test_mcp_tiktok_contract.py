"""Test hợp đồng của connector TikTok (Spec 130 §10, Spec 133): server TikTok thật, adapter Login Kit, Content Posting/
Display API và TikTok API for Business đi qua `ProviderClient` của kit trên cassette
(`tools/mcp_tiktok/cassettes/tiktok.json`, hình dạng theo tài liệu TikTok, giá trị tổng hợp), và smoke plan
(`tools/mcp_tiktok/smoke.py`) trên server fake.

Không gọi TikTok. Round 2 ghi lại cassette từ API thật bằng `RecordingTransport` rồi chạy lại đúng các test này.
"""

import importlib
import importlib.util
import urllib.parse

import httpx2
import pytest

from tests.connector_support import TOOLS, admin_headers, connect, load_tool_module, mcp_call

tiktok = load_tool_module("cai_mcp_tiktok_server", TOOLS / "mcp_tiktok" / "server.py")
api_module = __import__("tiktok_api")
sim_module = __import__("tiktok_sim")
kit_app = importlib.import_module("connector_kit.app")
kit_cassette = importlib.import_module("connector_kit.cassette")
kit_errors = importlib.import_module("connector_kit.errors")
kit_ledger = importlib.import_module("connector_kit.ledger")
kit_smoke = importlib.import_module("connector_kit.smoke")
kit_vault = importlib.import_module("connector_kit.vault")

CASSETTE = TOOLS / "mcp_tiktok" / "cassettes" / "tiktok.json"
NOW = 1792540800.0
ORG = "org-tiktok-contract"
ADS_APP_ID = "7400000000000000999"
ADVERTISER = "7300000000000000777"
REDIRECT = "http://127.0.0.1:8771/oauth/tiktok/callback"


@pytest.fixture
def contract():
    cassette = kit_cassette.CassetteTransport(CASSETTE)
    client = api_module.provider_client(cassette, sleep=lambda _seconds: None, jitter=lambda: 0.0)
    apps = api_module.TikTokApps("contract-client-key", "contract-client-secret", ADS_APP_ID, "contract-ads-secret",
                                 REDIRECT)
    runtime = tiktok.make_runtime(apps, client, kit_vault.MemoryVault(), fetcher=sim_module.FakeMediaFetcher(),
                                  clock=lambda: NOW, sleep=lambda _seconds: None,
                                  verified_prefixes=("https://media.hoamai.vn/tiktok/",), audited=True)
    running = kit_app.ThreadedServer(tiktok.build_connector(runtime, "contract-token",
                                                            ledger=kit_ledger.MemoryLedger())).start()
    yield running, cassette
    running.stop()


def login(running, product: str, field: str, code: str) -> dict[str, str]:
    """Trình duyệt về callback với mã của TikTok (`code` ở Login Kit, `auth_code` ở TikTok for Business)."""
    started = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": product},
                          headers=admin_headers(running, ORG, product))
    assert started.status_code == 200, started.text
    authorization = started.json()["authorization_url"]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(authorization).query))
    back = httpx2.get(f"{running.origin}/oauth/tiktok/callback", params={"state": query["state"], field: code},
                      follow_redirects=False)
    assert back.status_code == 303, back.text
    return query | {"authorization_url": authorization} | dict(
        urllib.parse.parse_qsl(urllib.parse.urlsplit(back.headers["location"]).query))


def accounts(running, product: str) -> list[dict]:
    return httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, ORG, product)).json()["accounts"]


def call(running, tool: str, args: dict, key: str | None = None) -> tuple[bool, dict]:
    return mcp_call(running, ORG, tool, args, idempotency_key=key)


def test_cassette_contract_for_content_posting_and_business_api(contract):
    running, cassette = contract
    content = login(running, "tiktok-content", "code", "code-content-contract")
    # Login Kit for Web: client_key (không phải client_id), scope cách nhau dấu phẩy.
    assert content["authorization_url"].startswith("https://www.tiktok.com/v2/auth/authorize/")
    assert content["client_key"] == "contract-client-key" and content["response_type"] == "code"
    assert set(content["scope"].split(",")) == {"user.info.basic", "user.info.profile", "user.info.stats",
                                                "video.list", "video.publish", "video.upload"}
    assert content["oauth"] == "connected"
    [account] = accounts(running, "tiktok-content")
    assert (account["label"], account["write_access"], account["assets_count"]) == ("@hoamai.shop", True, 1)

    is_error, profile = call(running, "tiktok_profile", {})
    assert not is_error, profile
    assert (profile["profile"]["username"], profile["profile"]["follower_count"]) == ("hoamai.shop", 5120)
    is_error, videos = call(running, "tiktok_videos_list", {})
    assert not is_error and videos["videos"][0]["id"] == "7360000000000000101" and videos["next_cursor"] is None
    is_error, creator = call(running, "tiktok_creator_info", {})
    assert not is_error and creator["creator"]["stitch_disabled"] is True

    # Đăng từ URL thuộc tiền tố đã xác minh: TikTok tự kéo file (PULL_FROM_URL), nội dung quảng bá của chính shop.
    is_error, posted = call(running, "tiktok_publish_video", {
        "video_url": "https://media.hoamai.vn/tiktok/tet.mp4", "title": "Bó hoa Tết #hoatuoi",
        "privacy_level": "PUBLIC_TO_EVERYONE", "ai_generated": False, "brand_organic": True}, "v1")
    assert not is_error, posted
    assert (posted["publish_id"], posted["status"], posted["source"]) == (
        "v_pub_url~v2-1.7360000000000000200", "PUBLISH_COMPLETE", "PULL_FROM_URL")
    assert posted["post_ids"] == ["7360000000000000201"]

    # Giới hạn tốc độ của Display API: HTTP 429 + retry-after → rate_limited, không chờ 10 phút trong lời gọi.
    is_error, limited = call(running, "tiktok_videos_query", {"video_ids": "7360000000000000101"})
    assert is_error and limited["error"]["code"] == kit_errors.RATE_LIMITED
    assert limited["error"]["retry_after"] == pytest.approx(600)

    ads = login(running, "tiktok-ads", "auth_code", "auth-code-ads-contract")
    assert ads["authorization_url"].startswith("https://business-api.tiktok.com/portal/auth")
    assert (ads["app_id"], ads["redirect_uri"], ads["oauth"]) == (ADS_APP_ID, REDIRECT, "connected")
    [ads_account] = accounts(running, "tiktok-ads")
    assert ads_account["label"] == "Trần Minh Anh" and ads_account["expires_at"] is None
    is_error, advertisers = call(running, "tiktok_ads_list_advertisers", {})
    assert not is_error, advertisers
    assert [(item["advertiser_id"], item["currency"], item["timezone"]) for item in advertisers["advertisers"]] == [
        (ADVERTISER, "VND", "Asia/Ho_Chi_Minh")]
    is_error, campaign = call(running, "tiktok_ads_create_campaign", {
        "name": "Hoa Tết 2027", "objective_type": "TRAFFIC", "budget_mode": "BUDGET_MODE_DAY", "budget": 300000},
        "c1")
    assert not is_error, campaign
    assert (campaign["campaign_id"], campaign["operation_status"], campaign["currency"]) == (
        "1800000000000000777", "DISABLE", "VND")
    # Mã 40100 (gọi quá nhanh) trong envelope HTTP 200: thử lại một lần rồi được kết quả.
    is_error, campaigns = call(running, "tiktok_ads_list_campaigns", {})
    assert not is_error, campaigns
    assert [(item["campaign_id"], item["budget"]) for item in campaigns["campaigns"]] == [
        ("1800000000000000777", 300000.0)]
    is_error, report = call(running, "tiktok_ads_report", {"start_date": "2026-10-15", "end_date": "2026-10-21"})
    assert not is_error and report["rows"][0]["metrics"]["spend"] == "125000.00"
    cassette.assert_exhausted()
    # Secret của app và token không bao giờ nằm trong bản ghi request.
    recorded = str(cassette.calls)
    for secret in ("contract-client-secret", "contract-ads-secret", "act.contract-access-0001",
                   "biz-contract-token-0001", "rft.contract-refresh-0001"):
        assert secret not in recorded


# --- Smoke plan (D5) trên server fake ---


def _smoke_plans():
    spec = importlib.util.spec_from_file_location("cai_connectors_smoke", TOOLS / "connectors_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.plans()


def test_smoke_plans_are_green_on_fake_and_red_for_an_unconnected_org(monkeypatch):
    monkeypatch.delenv("CAI_SMOKE_TIKTOK_VIDEO_URL", raising=False)
    plans = _smoke_plans()
    assert [step.write for step in plans["tiktok-content"].steps] == [False, False, True]
    assert [step.write for step in plans["tiktok-ads"].steps] == [False, False, True, True]
    fake = tiktok.start_fake()
    try:
        connect(fake, ORG, "tiktok-content")
        connect(fake, ORG, "tiktok-ads")
        for connector_id in ("tiktok-content", "tiktok-ads"):
            report = kit_smoke.run_plan(plans[connector_id], kit_smoke.mcp_caller(
                fake.url, admin_headers(fake, ORG, connector_id)))
            assert report["status"] == "green", report
        # Bản nháp nằm trong hộp thư (không công khai); có chiến dịch tắt sẵn thì dùng lại, không tạo thêm.
        assert [item.kind for item in fake.sim.uploads.values()] == ["inbox_video"]
        assert [item["operation_status"] for item in fake.sim.campaigns.values()] == ["DISABLE"]
        # Không còn chiến dịch tắt: tạo một chiến dịch smoke tắt, không đụng chiến dịch đang chạy.
        [seeded] = fake.sim.campaigns.values()
        seeded["operation_status"] = "ENABLE"
        report = kit_smoke.run_plan(plans["tiktok-ads"], kit_smoke.mcp_caller(
            fake.url, admin_headers(fake, ORG, "tiktok-ads")))
        assert report["status"] == "green", report
        assert sorted((item["campaign_name"], item["operation_status"]) for item in fake.sim.campaigns.values()) == [
            ("Ra mắt bó hoa Tết", "ENABLE"), ("cAI smoke (tắt, không chạy)", "DISABLE")]
        broken = kit_smoke.run_plan(plans["tiktok-content"], kit_smoke.mcp_caller(
            fake.url, admin_headers(fake, "org-tiktok-contract-b", "tiktok-content")))
        assert broken["status"] == "red" and broken["steps"][0]["code"] == kit_errors.NOT_CONNECTED
    finally:
        fake.stop()
