"""Test hợp đồng của connector Google marketing (Spec 130 §10, Spec 134): server thật, OAuth Google và client của Google
Ads, GA4, YouTube, Search Console đi qua `ProviderClient` của kit trên cassette
(`tools/mcp_google_marketing/cassettes/google-marketing.json`, hình dạng theo tài liệu Google, giá trị tổng hợp), và
smoke plan (`tools/mcp_google_marketing/smoke.py`) trên server fake.

Không gọi Google. Round 2 ghi lại cassette từ API thật bằng `RecordingTransport` rồi chạy lại đúng các test này.
"""

import importlib
import importlib.util
import json
import urllib.parse

import httpx2
import pytest

from tests.connector_support import TOOLS, admin_headers, connect, load_tool_module, mcp_call

marketing = load_tool_module("cai_mcp_google_marketing_server", TOOLS / "mcp_google_marketing" / "server.py")
api_module = __import__("google_marketing_api")
kit_app = importlib.import_module("connector_kit.app")
kit_cassette = importlib.import_module("connector_kit.cassette")
kit_errors = importlib.import_module("connector_kit.errors")
kit_fetch = importlib.import_module("connector_kit.fetch")
kit_ledger = importlib.import_module("connector_kit.ledger")
kit_smoke = importlib.import_module("connector_kit.smoke")
kit_vault = importlib.import_module("connector_kit.vault")

CASSETTE = TOOLS / "mcp_google_marketing" / "cassettes" / "google-marketing.json"
NOW = 1792540800.0
ORG = "org-marketing-contract"
CLIENT_ID = "contract-client.apps.googleusercontent.com"
REDIRECT = "http://127.0.0.1:8772/oauth/google-marketing/callback"
CUSTOMER = "1234567890"


@pytest.fixture
def contract():
    cassette = kit_cassette.CassetteTransport(CASSETTE)
    client = api_module.provider_client(cassette, sleep=lambda _seconds: None, jitter=lambda: 0.0)
    app = api_module.GoogleApp(CLIENT_ID, "contract-client-secret", REDIRECT)
    runtime = marketing.make_runtime(app, client, kit_vault.MemoryVault(), fetcher=kit_fetch.FakeMediaFetcher(),
                                     clock=lambda: NOW)
    running = kit_app.ThreadedServer(marketing.build_connector(runtime, "contract-token",
                                                               ledger=kit_ledger.MemoryLedger())).start()
    yield running, cassette
    running.stop()


def login(running, product: str) -> dict[str, str]:
    """Trình duyệt về callback với `code` của Google."""
    started = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": product},
                          headers=admin_headers(running, ORG, product))
    assert started.status_code == 200, started.text
    authorization = started.json()["authorization_url"]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(authorization).query))
    back = httpx2.get(f"{running.origin}/oauth/google-marketing/callback",
                      params={"state": query["state"], "code": f"4/contract-code-{product}"}, follow_redirects=False)
    assert back.status_code == 303, back.text
    return query | {"authorization_url": authorization} | dict(
        urllib.parse.parse_qsl(urllib.parse.urlsplit(back.headers["location"]).query))


def accounts(running, product: str) -> list[dict]:
    return httpx2.get(f"{running.origin}/admin/accounts", headers=admin_headers(running, ORG, product)).json()["accounts"]


def call(running, tool: str, args: dict, key: str | None = None) -> tuple[bool, dict]:
    return mcp_call(running, ORG, tool, args, idempotency_key=key)


def disconnect(running, product: str) -> dict:
    return httpx2.post(f"{running.origin}/admin/oauth/disconnect", json={},
                       headers=admin_headers(running, ORG, product)).json()


def test_cassette_contract_for_ads_analytics_youtube_and_search_console(contract):
    running, cassette = contract
    ads = login(running, "google-ads")
    assert ads["authorization_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth")
    assert (ads["client_id"], ads["access_type"], ads["prompt"], ads["code_challenge_method"]) == (
        CLIENT_ID, "offline", "consent", "S256")
    assert ads["oauth"] == "connected" and "include_granted_scopes" not in ads
    [account] = accounts(running, "google-ads")
    # Google trả `email` thành URL userinfo.email: scope lưu chỉ gồm scope của product.
    assert (account["label"], account["write_access"], account["assets_count"]) == ("lan@hoamai.example", True, 1)

    is_error, customers = call(running, "google_ads_list_customers", {})
    assert not is_error, customers
    assert [(item["customer_id"], item["currency"], item["manager"]) for item in customers["customers"]] == [
        (CUSTOMER, "VND", False)]
    is_error, created = call(running, "google_ads_create_search_campaign", {
        "name": "Hoa Tết 2027", "daily_budget": 300000, "final_url": "https://hoamai.vn/hoa-tet",
        "headlines": json.dumps(["Hoa Tết giao trong ngày", "Hoa tươi TP.HCM", "Đặt hoa online"]),
        "descriptions": json.dumps(["Hoa tươi mỗi sáng, giao tận nơi.", "Chọn mẫu, đặt online, nhận đúng giờ."]),
        "keywords": json.dumps(["hoa tết", "đặt hoa online"])}, "c1")
    assert not is_error, created
    assert (created["campaign_id"], created["ad_group_id"], created["status"]) == ("21000000001", "14000000001",
                                                                                   "PAUSED")
    is_error, bad = call(running, "google_ads_query", {"query": "SELECT foo.bar FROM campaign"})
    assert is_error and bad["error"]["code"] == kit_errors.INVALID_ARGUMENT
    assert bad["error"]["details"] == {"google_status": "INVALID_ARGUMENT", "request_id": "q0Hn2mFv7ePa0x1Rk2rS3w",
                                       "google_ads_codes": ["UNRECOGNIZED_FIELD"]}
    assert "foo.bar" in bad["error"]["message"]

    analytics = login(running, "google-analytics")
    assert set(analytics["scope"].split()) == {"https://www.googleapis.com/auth/analytics.readonly", "openid", "email"}
    is_error, report = call(running, "google_analytics_report", {
        "metrics": "sessions,conversions", "dimensions": "sessionDefaultChannelGroup", "start_date": "7daysAgo"})
    assert not is_error, report
    assert report["property_id"] == "312345678" and report["row_count"] == 2
    assert report["rows"][1] == {"dimensions": {"sessionDefaultChannelGroup": "Paid Search"},
                                 "metrics": {"sessions": "820", "conversions": "41"}}
    assert report["quota_remaining"] == {"tokens_per_day": 199995, "tokens_per_hour": 39995}

    login(running, "youtube")
    is_error, channel = call(running, "youtube_channel", {})
    assert not is_error and channel["channel"]["handle"] == "@hoamaishop" and channel["channel"]["videos"] == 37
    is_error, uploaded = call(running, "youtube_upload_video", {
        "video_url": "https://cdn.example.com/tet.mp4?size=300000", "title": "Cách cắm hoa Tết",
        "privacy_status": "private", "made_for_kids": False}, "v1")
    assert not is_error, uploaded
    assert (uploaded["video_id"], uploaded["upload_status"]) == ("Kq0hoaTet01", "uploaded")
    put = next(item for item in cassette.calls if item["method"] == "PUT")
    assert put["query"]["upload_id"] == "contract-upload-0001"
    is_error, quota = call(running, "youtube_upload_video", {
        "video_url": "https://cdn.example.com/hai.mp4", "title": "Video thứ hai", "privacy_status": "public",
        "made_for_kids": False}, "v2")
    assert is_error and quota["error"]["code"] == kit_errors.RATE_LIMITED and quota["error"]["retry_after"] == 3600

    login(running, "search-console")
    is_error, search = call(running, "search_console_search_analytics", {
        "start_date": "2026-10-01", "end_date": "2026-10-14"})
    assert not is_error, search
    assert search["site_url"] == "sc-domain:hoamai.vn" and search["rows"][0]["query"] == "hoa tết"

    # Thu hồi gỡ quyền của người dùng cho cả client: chỉ gọi /revoke ở tài khoản Google cuối cùng (Spec 134 §2).
    for product in ("search-console", "youtube", "google-analytics"):
        assert disconnect(running, product)["revoked"] is False
    assert not [item for item in cassette.calls if item["url"].endswith("/revoke")]
    assert disconnect(running, "google-ads")["revoked"] is True
    cassette.assert_exhausted()
    # Secret của client và token không bao giờ nằm trong bản ghi request.
    recorded = str(cassette.calls)
    for secret in ("contract-client-secret", "ya29.contract-ads-0001", "1//contract-ads-refresh-0001",
                   "ya29.contract-yt-0001", "4/contract-code-google-ads"):
        assert secret not in recorded


# --- Smoke plan trên server fake ---


def _smoke_plans():
    spec = importlib.util.spec_from_file_location("cai_connectors_smoke", TOOLS / "connectors_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.plans()


def test_smoke_plans_are_green_on_fake_and_red_for_an_unconnected_org(monkeypatch):
    monkeypatch.delenv("CAI_SMOKE_YOUTUBE_VIDEO_URL", raising=False)
    plans = _smoke_plans()
    assert [step.write for step in plans["google-ads"].steps] == [False, False, True, True]
    assert [step.write for step in plans["youtube"].steps] == [False, False, True]
    assert not any(step.write for step in plans["google-analytics"].steps + plans["search-console"].steps)
    fake = marketing.start_fake()
    try:
        for connector_id in ("google-ads", "google-analytics", "youtube", "search-console"):
            connect(fake, ORG, connector_id)
            report = kit_smoke.run_plan(plans[connector_id], kit_smoke.mcp_caller(
                fake.url, admin_headers(fake, ORG, connector_id)))
            assert report["status"] == "green", report
        # Có chiến dịch tạm dừng thì giữ tạm dừng, không tạo thêm; video smoke luôn riêng tư.
        assert [item["status"] for item in fake.sim.campaigns.values()] == ["PAUSED"]
        assert [item["privacy"] for item in fake.sim.videos if item.get("meta")] == ["private"]
        broken = kit_smoke.run_plan(plans["google-ads"], kit_smoke.mcp_caller(
            fake.url, admin_headers(fake, "org-marketing-contract-b", "google-ads")))
        assert broken["status"] == "red" and broken["steps"][0]["code"] == kit_errors.NOT_CONNECTED
    finally:
        fake.stop()
