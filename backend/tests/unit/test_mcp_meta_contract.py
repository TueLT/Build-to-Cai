"""Test hợp đồng của connector Meta (Spec 130 §10, Spec 132): server Meta thật, adapter Facebook Login for Business và
Graph đi qua `ProviderClient` của kit trên cassette (`tools/mcp_meta/cassettes/graph.json`, hình dạng theo tài liệu
Meta, giá trị tổng hợp), và smoke plan (`tools/mcp_meta/smoke.py`) trên server fake.

Không gọi Meta. Round 2 ghi lại cassette từ API thật bằng `RecordingTransport` rồi chạy lại đúng các test này.
"""

import importlib
import importlib.util
import urllib.parse

import httpx2
import pytest

from tests.connector_support import TOOLS, admin_headers, connect, load_tool_module, mcp_call

meta = load_tool_module("cai_mcp_meta_server", TOOLS / "mcp_meta" / "server.py")
graph_module = __import__("meta_graph")
kit_app = importlib.import_module("connector_kit.app")
kit_cassette = importlib.import_module("connector_kit.cassette")
kit_errors = importlib.import_module("connector_kit.errors")
kit_ledger = importlib.import_module("connector_kit.ledger")
kit_smoke = importlib.import_module("connector_kit.smoke")
kit_vault = importlib.import_module("connector_kit.vault")

CASSETTE = TOOLS / "mcp_meta" / "cassettes" / "graph.json"
NOW = 1792540800.0
ORG = "org-meta-contract"
PAGE, IG, ACT = "1110000000000001", "17841400000000001", "act_1001"


@pytest.fixture
def contract():
    cassette = kit_cassette.CassetteTransport(CASSETTE)
    client = graph_module.provider_client(cassette, sleep=lambda _seconds: None, jitter=lambda: 0.0)
    app = graph_module.MetaApp("100000000000099", "secret-contract", "http://127.0.0.1:8770/oauth/meta/callback",
                               "cfg-pages-contract")
    runtime = meta.make_runtime(app, client, kit_vault.MemoryVault(), clock=lambda: NOW, sleep=lambda _seconds: None,
                                ads_config_id="cfg-ads-contract")
    running = kit_app.ThreadedServer(meta.build_connector(runtime, "contract-token",
                                                          ledger=kit_ledger.MemoryLedger())).start()
    yield running, cassette
    running.stop()


def login(running, product: str, code: str) -> dict[str, str]:
    """Trình duyệt về callback với `code` của Facebook (màn đăng nhập thật không chạy trong test)."""
    started = httpx2.post(f"{running.origin}/admin/oauth/start", json={"return_hint": product},
                          headers=admin_headers(running, ORG, product))
    assert started.status_code == 200, started.text
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.json()["authorization_url"]).query))
    back = httpx2.get(f"{running.origin}/oauth/meta/callback", params={"state": query["state"], "code": code},
                      follow_redirects=False)
    assert back.status_code == 303, back.text
    return query | dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(back.headers["location"]).query))


def call(running, tool: str, args: dict, key: str | None = None) -> tuple[bool, dict]:
    return mcp_call(running, ORG, tool, args, idempotency_key=key)


def test_cassette_contract_for_pages_instagram_and_ads(contract):
    running, cassette = contract
    pages = login(running, "meta-pages", "code-pages-contract")
    # Facebook Login for Business: dialog dùng config_id của product, không tự liệt kê scope.
    assert pages["config_id"] == "cfg-pages-contract" and pages["override_default_response_type"] == "true"
    assert "scope" not in pages and pages["oauth"] == "connected"
    [account] = httpx2.get(f"{running.origin}/admin/accounts",
                           headers=admin_headers(running, ORG, "meta-pages")).json()["accounts"]
    assert (account["label"], account["expires_at"], account["write_access"], account["assets_count"]) == (
        "Hoa Mai Shop", None, True, 2)

    is_error, listed = call(running, "facebook_list_pages", {})
    assert not is_error and listed["pages"][0]["page_id"] == PAGE
    assert listed["pages"][0]["instagram_account"] == {"ig_user_id": IG, "username": "hoamai.shop"}
    is_error, post = call(running, "facebook_publish_post", {"page_id": PAGE, "message": "Bộ sưu tập thu đã về"}, "p1")
    assert not is_error and post["post_id"] == f"{PAGE}_122100000000000042" and post["published"] is True
    is_error, media = call(running, "instagram_publish", {"media_type": "IMAGE", "ig_user_id": IG,
                                                          "image_url": "https://cdn.example.test/thu.jpg",
                                                          "caption": "Thu về #hoamai"}, "ig1")
    assert not is_error, media
    assert (media["media_id"], media["permalink"]) == ("17920238422030506", "https://www.instagram.com/p/DContract01/")

    ads = login(running, "meta-ads", "code-ads-contract")
    assert ads["config_id"] == "cfg-ads-contract" and ads["oauth"] == "connected"
    [ads_account] = httpx2.get(f"{running.origin}/admin/accounts",
                               headers=admin_headers(running, ORG, "meta-ads")).json()["accounts"]
    assert ads_account["label"] == "Trần Minh Anh" and ads_account["expires_at"] == pytest.approx(NOW + 5183944, abs=1)
    is_error, accounts = call(running, "meta_ads_list_ad_accounts", {})
    assert not is_error
    assert (accounts["ad_accounts"][0]["currency"], accounts["ad_accounts"][0]["amount_spent"],
            accounts["ad_accounts"][0]["spend_cap"]) == ("VND", 1250000, 50000000)
    is_error, campaign = call(running, "meta_ads_create_campaign", {
        "ad_account_id": ACT, "name": "Thu 2026 - lưu lượng", "objective": "OUTCOME_TRAFFIC", "daily_budget": 200000},
        "c1")
    assert not is_error and (campaign["campaign_id"], campaign["status"]) == ("120210000000000001", "PAUSED")
    is_error, insights = call(running, "meta_ads_insights", {"object_id": ACT, "date_preset": "last_7d"})
    assert not is_error and insights["rows"][0]["spend"] == "1250000"

    # Giới hạn tốc độ: header BUC 5 phút → rate_limited kèm retry_after, không thử lại trong lời gọi.
    is_error, limited = call(running, "meta_ads_list_campaigns", {"ad_account_id": ACT})
    assert is_error and limited["error"]["code"] == kit_errors.RATE_LIMITED
    assert limited["error"]["retry_after"] == pytest.approx(300)
    cassette.assert_exhausted()
    # Token và appsecret_proof không bao giờ nằm trong bản ghi request.
    recorded = str(cassette.calls)
    assert "EAAG-" not in recorded and "secret-contract" not in recorded


# --- Smoke plan (D5) trên server fake ---


def _smoke_plans():
    spec = importlib.util.spec_from_file_location("cai_connectors_smoke", TOOLS / "connectors_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.plans()


def test_smoke_plans_are_green_on_fake_and_red_for_an_unconnected_org():
    plans = _smoke_plans()
    assert [step.write for step in plans["meta-pages"].steps] == [False, False, True, True]
    assert [step.write for step in plans["meta-ads"].steps] == [False, False, True]
    fake = meta.start_fake()
    try:
        connect(fake, ORG, "meta-pages")
        connect(fake, ORG, "meta-ads")
        for connector_id in ("meta-pages", "meta-ads"):
            report = kit_smoke.run_plan(plans[connector_id], kit_smoke.mcp_caller(
                fake.url, admin_headers(fake, ORG, connector_id)))
            assert report["status"] == "green", report
        # Bước ghi dọn sạch: không còn bài smoke; validate_only không tạo chiến dịch.
        assert not [post for post in fake.sim.posts.values() if post.get("message") == "cAI smoke (bài ẩn, tự xóa)"
                    and not post.get("deleted")]
        assert not [item for item in fake.sim.campaigns.values() if item["name"].startswith("cAI smoke")]
        broken = kit_smoke.run_plan(plans["meta-pages"], kit_smoke.mcp_caller(
            fake.url, admin_headers(fake, "org-meta-contract-b", "meta-pages")))
        assert broken["status"] == "red" and broken["steps"][0]["code"] == kit_errors.NOT_CONNECTED
    finally:
        fake.stop()
