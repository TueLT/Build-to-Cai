"""Connector Google marketing trên trang "Kết nối" (Spec 134 §1) trên PostgreSQL + HTTP: một server, bốn mục danh mục.

Server thật (`tools/mcp_google_marketing/server.py`) chạy chế độ fake trong thread của test (Google giả, không gọi
Google). Danh mục khai `google-ads`, `google-analytics`, `youtube`, `search-console` cùng origin, tách bằng
`tool_prefixes`: mỗi mục có tài khoản, tài sản và danh sách tool riêng; bật tool khác họ bị từ chối; mọi tool ghi đi
đường người duyệt (plan B3); GA4 và Search Console chỉ đọc.
"""

import httpx2
import pytest
from sqlalchemy import select

from persistence.schema import audit_events
from task_services import connectors as connectors_module
from tests.connector_support import TOOLS, consent_links, load_tool_module
from tests.mcp_support import use_directory
from test_effect_routing import DESK_HEAD, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

marketing = load_tool_module("cai_mcp_google_marketing_server", TOOLS / "mcp_google_marketing" / "server.py")
sim = __import__("google_marketing_sim")

ADMIN_B = "user-b-admin"
TOKEN_ENV = "CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN"
BASE = "/api/v1/connectors"
ADS, ANALYTICS, YOUTUBE, SEARCH_CONSOLE = "google-ads", "google-analytics", "youtube", "search-console"
PREFIXES = {ADS: "google_ads_", ANALYTICS: "google_analytics_", YOUTUBE: "youtube_", SEARCH_CONSOLE: "search_console_"}
ENTRIES = {
    ADS: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
          "preview_tool": "google_ads_preview_write", "tool_prefixes": ["google_ads_"], "human_approval": True},
    ANALYTICS: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "risk_tier": "R",
                "tool_prefixes": ["google_analytics_"]},
    YOUTUBE: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
              "preview_tool": "youtube_preview_write", "tool_prefixes": ["youtube_"], "human_approval": True},
    SEARCH_CONSOLE: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "risk_tier": "R",
                     "tool_prefixes": ["search_console_"]},
}


@pytest.fixture
def marketing_connectors(api, engine, monkeypatch, tmp_path, mcp_fixture_server):
    client, headers = api
    running = marketing.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(TOKEN_ENV, running.token)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url,
                                          **{connector_id: running.url for connector_id in ENTRIES}}, **ENTRIES)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    yield client, headers, running
    running.stop()
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def link(client, headers, running, connector_id: str, identity: str = sim.OWNER_EMAIL) -> dict[str, str]:
    """Admin bấm Kết nối ở mục `connector_id` → màn đồng ý giả chọn danh tính → callback; trả query trang Kết nối."""
    started = client.post(f"{BASE}/{connector_id}/account-link", headers=headers(ADMIN_B))
    assert started.status_code == 200, started.text
    href = next(href for text, href in consent_links(running, started.json()["authorization_url"])
                if text.startswith("Cho phép") and identity in text)
    back = httpx2.get(running.origin + href, follow_redirects=False)
    assert back.status_code == 303, back.text
    return dict(httpx2.URL(back.headers["location"]).params)


def preview(client, headers, connector_id: str) -> dict:
    response = client.get(f"{BASE}/{connector_id}/tools", headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    return response.json()


def enable(client, headers, connector_id: str, tools: list[str]):
    data = preview(client, headers, connector_id)
    body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
            "tools": tools}
    return client.post(f"{BASE}/{connector_id}/enable", json=body, headers=headers(ADMIN_B))


def test_four_entries_have_their_own_accounts_and_assets(marketing_connectors):
    client, headers, running = marketing_connectors
    admin = headers(ADMIN_B)
    assert link(client, headers, running, ADS, sim.AGENCY_EMAIL)["oauth"] == "connected"
    # Mỗi product đăng nhập riêng: kết nối Google Ads không kết nối Analytics của cùng người.
    assert client.get(f"{BASE}/{ANALYTICS}/accounts", headers=admin).json()["accounts"] == []
    ads = client.get(f"{BASE}/{ADS}/assets", headers=admin).json()["assets"]
    # Tài khoản người quản lý là loại riêng; tài khoản con có tiền tệ của nó.
    assert {(item["id"], item["kind"], item["currency"]) for item in ads} == {
        (sim.MANAGER_CUSTOMER, "google_ads_manager", "VND"), (sim.CLIENT_CUSTOMER, "google_ads_customer", "USD")}
    for connector_id in (ANALYTICS, YOUTUBE, SEARCH_CONSOLE):
        assert link(client, headers, running, connector_id)["oauth"] == "connected"
    kinds = {connector_id: [item["kind"] for item in
                            client.get(f"{BASE}/{connector_id}/assets", headers=admin).json()["assets"]]
             for connector_id in (ANALYTICS, YOUTUBE, SEARCH_CONSOLE)}
    assert kinds == {ANALYTICS: ["ga4_property"], YOUTUBE: ["youtube_channel"],
                     SEARCH_CONSOLE: ["search_console_site", "search_console_site"]}
    listing = {entry["connector_id"]: entry["account"] for entry in client.get(BASE, headers=admin).json()["items"]
               if entry["connector_id"] in ENTRIES}
    assert listing[ADS]["accounts"][0]["label"] == sim.AGENCY_EMAIL
    assert listing[YOUTUBE]["accounts"][0]["label"] == sim.OWNER_EMAIL
    # Member thường không xem được tài khoản/tài sản quản trị.
    assert client.get(f"{BASE}/{ADS}/assets", headers=headers(DESK_HEAD)).status_code == 403


def test_preview_lists_only_the_entry_tool_family_and_every_write_needs_a_human(marketing_connectors):
    client, headers, _ = marketing_connectors
    families = {connector_id: [tool["remote_tool"] for tool in preview(client, headers, connector_id)["tools"]]
                for connector_id in ENTRIES}
    for connector_id, names in families.items():
        assert names and all(name.startswith(PREFIXES[connector_id]) for name in names), connector_id
    assert all(tool["bindable"] for connector_id in ENTRIES for tool in preview(client, headers, connector_id)["tools"])
    assert {"google_ads_create_search_campaign", "google_ads_query", "google_ads_preview_write"} <= set(families[ADS])
    assert {"youtube_upload_video", "youtube_preview_write"} <= set(families[YOUTUBE])
    writes = [tool for connector_id in ENTRIES for tool in preview(client, headers, connector_id)["tools"]
              if tool["risk_tier"] in ("W", "X")]
    # Plan B3: tạo/bật chiến dịch, đổi ngân sách, tải video đi đường người duyệt; GA4 và Search Console không có tool ghi.
    assert {tool["remote_tool"] for tool in writes} == {
        "google_ads_create_search_campaign", "google_ads_set_status", "google_ads_update_budget",
        "youtube_upload_video"}
    assert all(tool["approval"] == "human" for tool in writes)


def test_enable_rejects_tools_of_another_entry(marketing_connectors):
    client, headers, running = marketing_connectors
    for connector_id in (ADS, ANALYTICS):
        link(client, headers, running, connector_id)
    for connector_id, tools in ((ADS, ["google_analytics_report"]), (ANALYTICS, ["google_ads_report"])):
        response = enable(client, headers, connector_id, tools)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "connector_family_mismatch"
    response = enable(client, headers, ADS, ["google_ads_list_customers", "google_ads_campaigns", "google_ads_report"])
    assert response.status_code == 200, response.text
    assert response.json()["enabled"] is True
    response = enable(client, headers, ANALYTICS, ["google_analytics_properties", "google_analytics_report"])
    assert response.status_code == 200, response.text


def test_admin_sets_spend_cap_on_an_ad_account(marketing_connectors, engine):
    """Spec 135: trần tháng của tài khoản quảng cáo đi qua cAI tới server, hiện ở tài sản, có audit; chỉ admin."""
    client, headers, running = marketing_connectors
    admin = headers(ADMIN_B)
    link(client, headers, running, ADS)
    [shop] = [item for item in client.get(f"{BASE}/{ADS}/assets", headers=admin).json()["assets"]
              if item["id"] == sim.SHOP_CUSTOMER]
    assert shop["monthly_cap"] is None and shop["currency"] == "VND"
    url = f"{BASE}/{ADS}/spend-caps/{sim.SHOP_CUSTOMER}"
    response = client.put(url, json={"monthly_cap": 5_000_000}, headers=admin)
    assert response.status_code == 200, response.text
    assert response.json() == {"connector_id": ADS, "ad_account_id": sim.SHOP_CUSTOMER, "monthly_cap": 5_000_000,
                               "currency": "VND"}
    [shop] = [item for item in client.get(f"{BASE}/{ADS}/assets", headers=admin).json()["assets"]
              if item["id"] == sim.SHOP_CUSTOMER]
    assert shop["monthly_cap"] == 5_000_000
    assert client.put(url, json={"monthly_cap": -5}, headers=admin).status_code == 422
    assert client.put(url, json={}, headers=admin).status_code == 422
    unknown = client.put(f"{BASE}/{ADS}/spend-caps/9999999999", json={"monthly_cap": 1}, headers=admin)
    assert unknown.status_code == 404, unknown.text
    assert client.put(url, json={"monthly_cap": 1}, headers=headers(DESK_HEAD)).status_code == 403
    cleared = client.put(url, json={"monthly_cap": None}, headers=admin)
    assert cleared.status_code == 200 and cleared.json()["monthly_cap"] is None
    with engine.connect() as conn:
        rows = conn.execute(select(audit_events.c.actor_id, audit_events.c.resource_id, audit_events.c.reason_code)
                            .where(audit_events.c.org_id == ORG_B, audit_events.c.event == "connector.spend_cap_set")
                            .order_by(audit_events.c.created_seq)).all()
    assert [tuple(row) for row in rows] == [(ADMIN_B, sim.SHOP_CUSTOMER, ADS)] * 2
