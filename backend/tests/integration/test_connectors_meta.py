"""Connector Meta trên trang "Kết nối" (Spec 132 §1) trên PostgreSQL + HTTP: một server, hai mục danh mục.

Server Meta thật (`tools/mcp_meta/server.py`) chạy chế độ fake trong thread của test (Graph giả, không gọi Meta). Danh
mục khai `meta-pages` (Page + Instagram) và `meta-ads` (quảng cáo) cùng origin, tách bằng `tool_prefixes`: mỗi mục có
tài khoản, tài sản, bản xem trước và danh sách tool riêng; bật tool khác họ bị từ chối.
"""

import httpx2
import pytest

from task_services import connectors as connectors_module
from tests.connector_support import TOOLS, consent_links, load_tool_module
from tests.mcp_support import use_directory
from test_effect_routing import DESK_HEAD, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

meta = load_tool_module("cai_mcp_meta_server", TOOLS / "mcp_meta" / "server.py")
sim = __import__("meta_sim")

ADMIN_B = "user-b-admin"
TOKEN_ENV = "CAI_META_MCP_SHARED_TOKEN"
BASE = "/api/v1/connectors"
PAGES, ADS = "meta-pages", "meta-ads"
ENTRIES = {
    PAGES: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
            "preview_tool": "meta_pages_preview_write", "tool_prefixes": ["facebook_", "instagram_", "meta_pages_"],
            "human_approval": True},
    ADS: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
          "preview_tool": "meta_ads_preview_write", "tool_prefixes": ["meta_ads_"], "human_approval": True},
}


@pytest.fixture
def meta_connectors(api, engine, monkeypatch, tmp_path, mcp_fixture_server):
    client, headers = api
    running = meta.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(TOKEN_ENV, running.token)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, PAGES: running.url, ADS: running.url},
                  **ENTRIES)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    yield client, headers, running
    running.stop()
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def link(client, headers, running, connector_id: str, identity: str) -> dict[str, str]:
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


def test_pages_and_ads_entries_have_their_own_accounts_and_assets(meta_connectors):
    client, headers, running = meta_connectors
    admin = headers(ADMIN_B)
    assert link(client, headers, running, PAGES, sim.BISU_LABEL)["oauth"] == "connected"
    pages = client.get(f"{BASE}/{PAGES}/accounts", headers=admin).json()["accounts"]
    assert [(item["label"], item["status"], item["health"]) for item in pages] == [(sim.BISU_LABEL, "connected", "ok")]
    # Mục quảng cáo là product riêng: kết nối Page không kết nối quảng cáo.
    assert client.get(f"{BASE}/{ADS}/accounts", headers=admin).json()["accounts"] == []
    assets = client.get(f"{BASE}/{PAGES}/assets", headers=admin).json()["assets"]
    assert {(item["id"], item["kind"]) for item in assets} == {(sim.SHOP_PAGE, "facebook_page"),
                                                              (sim.SHOP_IG, "instagram_account")}

    assert link(client, headers, running, ADS, sim.OWNER_LABEL)["oauth"] == "connected"
    ads = client.get(f"{BASE}/{ADS}/assets", headers=admin).json()["assets"]
    assert {(item["id"], item["kind"], item["currency"], item["status"]) for item in ads} == {
        (sim.VND_ACCOUNT, "ad_account", "VND", "active"), (sim.USD_ACCOUNT, "ad_account", "USD", "active")}
    listing = {entry["connector_id"]: entry["account"] for entry in client.get(BASE, headers=admin).json()["items"]
               if entry["connector_id"] in (PAGES, ADS)}
    # Nhãn Meta là tên doanh nghiệp/người, không phải email: trang Kết nối hiện nhãn của từng tài khoản.
    assert [(entry["accounts"][0]["label"], entry["email"]) for entry in (listing[PAGES], listing[ADS])] == [
        (sim.BISU_LABEL, None), (sim.OWNER_LABEL, None)]
    assert listing[PAGES]["accounts"][0]["expires_at"] is None  # token hệ thống không hết hạn
    assert listing[ADS]["accounts"][0]["expires_at"]  # token người dùng 60 ngày
    # Member thường không xem được tài khoản/tài sản quản trị.
    assert client.get(f"{BASE}/{ADS}/assets", headers=headers(DESK_HEAD)).status_code == 403


def test_preview_lists_only_the_entry_tool_family(meta_connectors):
    client, headers, _ = meta_connectors
    pages = [tool["remote_tool"] for tool in preview(client, headers, PAGES)["tools"]]
    ads = [tool["remote_tool"] for tool in preview(client, headers, ADS)["tools"]]
    assert pages and all(name.startswith(("facebook_", "instagram_", "meta_pages_")) for name in pages)
    assert ads and all(name.startswith("meta_ads_") for name in ads)
    assert {"facebook_publish_post", "instagram_publish", "meta_pages_preview_write"} <= set(pages)
    assert {"meta_ads_create_campaign", "meta_ads_insights", "meta_ads_preview_write"} <= set(ads)
    assert not set(pages) & set(ads)
    # Plan B3: mọi tool ghi (đăng, trả lời, ẩn, xóa, tạo/bật chiến dịch, đổi ngân sách) đi đường người duyệt.
    writes = [tool for connector_id in (PAGES, ADS) for tool in preview(client, headers, connector_id)["tools"]
              if tool["risk_tier"] in ("W", "X")]
    assert {tool["remote_tool"] for tool in writes} == {
        "facebook_publish_post", "facebook_reply_comment", "facebook_hide_comment", "facebook_delete_post",
        "instagram_publish", "instagram_reply_comment", "instagram_hide_comment", "meta_ads_create_campaign",
        "meta_ads_set_status", "meta_ads_update_budget"}
    assert all(tool["approval"] == "human" for tool in writes)


def test_enable_rejects_tools_of_the_other_entry(meta_connectors):
    client, headers, running = meta_connectors
    link(client, headers, running, PAGES, sim.BISU_LABEL)
    link(client, headers, running, ADS, sim.OWNER_LABEL)
    for connector_id, tools in ((PAGES, ["meta_ads_insights"]), (ADS, ["facebook_list_pages"])):
        response = enable(client, headers, connector_id, tools)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "connector_family_mismatch"
    response = enable(client, headers, PAGES, ["facebook_list_pages", "facebook_page_insights"])
    assert response.status_code == 200, response.text
    assert response.json()["enabled"] is True
    response = enable(client, headers, ADS, ["meta_ads_list_campaigns", "meta_ads_insights"])
    assert response.status_code == 200, response.text
