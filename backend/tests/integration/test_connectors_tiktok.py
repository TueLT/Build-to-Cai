"""Connector TikTok trên trang "Kết nối" (Spec 133 §1) trên PostgreSQL + HTTP: một server, hai mục danh mục.

Server TikTok thật (`tools/mcp_tiktok/server.py`) chạy chế độ fake trong thread của test (TikTok giả, không gọi TikTok).
Danh mục khai `tiktok-content` (đăng video/ảnh, bản nháp, số liệu) và `tiktok-ads` (quảng cáo) cùng origin, tách bằng
`tool_prefixes`: mỗi mục có tài khoản, tài sản, bản xem trước và danh sách tool riêng; bật tool khác họ bị từ chối; mọi
tool ghi đi đường người duyệt (plan B3).
"""

import httpx2
import pytest

from task_services import connectors as connectors_module
from tests.connector_support import TOOLS, consent_links, load_tool_module
from tests.mcp_support import use_directory
from test_effect_routing import DESK_HEAD, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

tiktok = load_tool_module("cai_mcp_tiktok_server", TOOLS / "mcp_tiktok" / "server.py")
sim = __import__("tiktok_sim")

ADMIN_B = "user-b-admin"
TOKEN_ENV = "CAI_TIKTOK_MCP_SHARED_TOKEN"
BASE = "/api/v1/connectors"
CONTENT, ADS = "tiktok-content", "tiktok-ads"
CONTENT_PREFIXES = ["tiktok_content_", "tiktok_profile", "tiktok_videos_", "tiktok_creator_", "tiktok_publish_",
                    "tiktok_upload_", "tiktok_post_"]
ENTRIES = {
    CONTENT: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
              "preview_tool": "tiktok_content_preview_write", "tool_prefixes": CONTENT_PREFIXES,
              "human_approval": True},
    ADS: {"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True,
          "preview_tool": "tiktok_ads_preview_write", "tool_prefixes": ["tiktok_ads_"], "human_approval": True},
}


@pytest.fixture
def tiktok_connectors(api, engine, monkeypatch, tmp_path, mcp_fixture_server):
    client, headers = api
    running = tiktok.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(TOKEN_ENV, running.token)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, CONTENT: running.url,
                                          ADS: running.url}, **ENTRIES)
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


def test_content_and_ads_entries_have_their_own_accounts_and_assets(tiktok_connectors):
    client, headers, running = tiktok_connectors
    admin = headers(ADMIN_B)
    assert link(client, headers, running, CONTENT, sim.SHOP_LABEL)["oauth"] == "connected"
    content = client.get(f"{BASE}/{CONTENT}/accounts", headers=admin).json()["accounts"]
    assert [(item["label"], item["status"], item["health"]) for item in content] == [(sim.SHOP_LABEL, "connected",
                                                                                      "ok")]
    # Quảng cáo là product riêng (app TikTok for Business khác): kết nối đăng bài không kết nối quảng cáo.
    assert client.get(f"{BASE}/{ADS}/accounts", headers=admin).json()["accounts"] == []
    assets = client.get(f"{BASE}/{CONTENT}/assets", headers=admin).json()["assets"]
    assert [(item["id"], item["kind"], item["name"]) for item in assets] == [
        (sim.SHOP_OPEN_ID, "tiktok_account", sim.SHOP_LABEL)]

    assert link(client, headers, running, ADS, sim.ADS_OWNER_LABEL)["oauth"] == "connected"
    ads = client.get(f"{BASE}/{ADS}/assets", headers=admin).json()["assets"]
    assert {(item["id"], item["kind"], item["currency"], item["status"]) for item in ads} == {
        (sim.VND_ADVERTISER, "tiktok_advertiser", "VND", "active"),
        (sim.USD_ADVERTISER, "tiktok_advertiser", "USD", "active")}
    listing = {entry["connector_id"]: entry["account"] for entry in client.get(BASE, headers=admin).json()["items"]
               if entry["connector_id"] in (CONTENT, ADS)}
    # Nhãn TikTok là @username / tên người, không phải email.
    assert [(entry["accounts"][0]["label"], entry["email"]) for entry in (listing[CONTENT], listing[ADS])] == [
        (sim.SHOP_LABEL, None), (sim.ADS_OWNER_LABEL, None)]
    assert listing[CONTENT]["accounts"][0]["expires_at"]  # refresh token 365 ngày
    assert listing[ADS]["accounts"][0]["expires_at"] is None  # token dài hạn của Marketing API
    # Member thường không xem được tài khoản/tài sản quản trị.
    assert client.get(f"{BASE}/{ADS}/assets", headers=headers(DESK_HEAD)).status_code == 403


def test_preview_lists_only_the_entry_tool_family_and_every_write_needs_a_human(tiktok_connectors):
    client, headers, _ = tiktok_connectors
    content = [tool["remote_tool"] for tool in preview(client, headers, CONTENT)["tools"]]
    ads = [tool["remote_tool"] for tool in preview(client, headers, ADS)["tools"]]
    assert content and all(name.startswith(tuple(CONTENT_PREFIXES)) for name in content)
    assert ads and all(name.startswith("tiktok_ads_") for name in ads)
    assert {"tiktok_publish_video", "tiktok_upload_draft", "tiktok_creator_info",
            "tiktok_content_preview_write"} <= set(content)
    assert {"tiktok_ads_create_campaign", "tiktok_ads_report", "tiktok_ads_preview_write"} <= set(ads)
    assert not set(content) & set(ads)
    # Plan B3: mọi tool ghi (đăng, gửi bản nháp, tạo/bật chiến dịch, đổi ngân sách) đi đường người duyệt.
    writes = [tool for connector_id in (CONTENT, ADS) for tool in preview(client, headers, connector_id)["tools"]
              if tool["risk_tier"] in ("W", "X")]
    assert {tool["remote_tool"] for tool in writes} == {
        "tiktok_publish_video", "tiktok_publish_photos", "tiktok_upload_draft", "tiktok_ads_create_campaign",
        "tiktok_ads_set_status", "tiktok_ads_update_budget"}
    assert all(tool["approval"] == "human" for tool in writes)


def test_enable_rejects_tools_of_the_other_entry(tiktok_connectors):
    client, headers, running = tiktok_connectors
    link(client, headers, running, CONTENT, sim.SHOP_LABEL)
    link(client, headers, running, ADS, sim.ADS_OWNER_LABEL)
    for connector_id, tools in ((CONTENT, ["tiktok_ads_report"]), (ADS, ["tiktok_profile"])):
        response = enable(client, headers, connector_id, tools)
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "connector_family_mismatch"
    response = enable(client, headers, CONTENT, ["tiktok_profile", "tiktok_videos_list", "tiktok_upload_draft"])
    assert response.status_code == 200, response.text
    assert response.json()["enabled"] is True
    response = enable(client, headers, ADS, ["tiktok_ads_list_campaigns", "tiktok_ads_report"])
    assert response.status_code == 200, response.text
