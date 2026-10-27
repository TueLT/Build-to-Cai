"""Plan B3 trên PostgreSQL + HTTP (Spec 111 §3, north-star AV-5): mọi tool ghi deployment cho bind chỉ chạy qua phiếu
duyệt; đăng bài, trả lời khách hàng và chi tiền luôn chờ người, kể cả khi Template khai `approval: auto`.

Nguồn là danh mục connector local và AWS của repo: mỗi mục `allow_write: true` phải có server trong test (fixture bàn dịch
vụ, Google giả, Meta giả và TikTok giả chạy trong thread). Trang Kết nối của `org-sample-b` liệt kê tool của từng mục như admin thấy, admin
bật mọi tool ghi, rồi test kiểm từng tool trên Template thật của org. Mỗi tool ghi phải có trong `WRITE_TOOLS` (loại hành
động): tool ghi mới chưa xếp loại làm test đỏ cho tới khi được xếp và có đúng sàn duyệt. Built-in ghi của platform
(`template_update`, routine) kiểm cùng chỗ.
"""

from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from harness.runtime.types import PLATFORM_EFFECT_TOOL_IDS, ToolCallOutcome
from integrations.mcp_client import McpSettings
from integrations.mcp_gateway import McpToolGateway
from persistence.schema import template_current
from task_services import connectors as connectors_module
from template.effects import approval_route, builtin_effect, human_floor, implicit_effect, rule_block
from template.model import Effect, ToolBinding
from template.repository import load_template
from tests.connector_support import TOOLS, load_tool_module
from tests.mcp_support import link_fake_account, use_directory
from test_connectors_meta import link, sim
from test_connectors_google_marketing import link as link_marketing, marketing, sim as marketing_sim
from test_connectors_tiktok import link as link_tiktok, sim as tiktok_sim, tiktok
from test_effect_routing import KB_RESEARCHER, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

pytestmark = pytest.mark.goal("B3")

meta = load_tool_module("cai_mcp_meta_server", TOOLS / "mcp_meta" / "server.py")

REPO = Path(__file__).resolve().parents[3]
DIRECTORIES = (REPO / "configs" / "environments" / "local" / "mcp-directory.yaml",
               REPO / "configs" / "environments" / "aws" / "mcp-directory.yaml")
ADMIN_B = "user-b-admin"
META_TOKEN_ENV = "CAI_META_MCP_SHARED_TOKEN"
TIKTOK_TOKEN_ENV = "CAI_TIKTOK_MCP_SHARED_TOKEN"
MARKETING_TOKEN_ENV = "CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN"
BASE = "/api/v1/connectors"
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=2_000_000, max_output_chars=20000)

# Hành động luôn chờ người (B3): mục danh mục của tool phải khai `human_approval: true`.
FLOOR = {"publish", "customer_message", "spend"}
# Mọi tool ghi của mọi mục danh mục cho ghi → loại hành động. `publish`: nội dung công khai (đăng, ẩn bình luận, xóa
# bài); `customer_message`: trả lời khách; `spend`: chiến dịch, ngân sách, bật quảng cáo; `invite`: sự kiện lịch gửi email
# mời/cập nhật/hủy cho người tham dự; `in_org`: ghi trong tài khoản của org (Sheet, Drive, ticket của fixture, bản nháp
# TikTok trong hộp thư người tạo).
_GOOGLE = {"calendar_create_event": "invite", "calendar_update_event": "invite", "calendar_delete_event": "invite",
           "drive_create_file": "in_org", "sheets_append_rows": "in_org", "sheets_update_cells": "in_org",
           "sheets_insert_rows": "in_org", "sheets_delete_rows": "in_org", "sheets_format_cells": "in_org",
           "sheets_set_note": "in_org"}
WRITE_TOOLS: dict[str, str] = {
    **_GOOGLE, **{f"personal_{name}": category for name, category in _GOOGLE.items()},
    "facebook_publish_post": "publish", "instagram_publish": "publish", "facebook_hide_comment": "publish",
    "instagram_hide_comment": "publish", "facebook_delete_post": "publish",
    "facebook_reply_comment": "customer_message", "instagram_reply_comment": "customer_message",
    "meta_ads_create_campaign": "spend", "meta_ads_set_status": "spend", "meta_ads_update_budget": "spend",
    "tiktok_publish_video": "publish", "tiktok_publish_photos": "publish", "tiktok_upload_draft": "in_org",
    "tiktok_ads_create_campaign": "spend", "tiktok_ads_set_status": "spend", "tiktok_ads_update_budget": "spend",
    "google_ads_create_search_campaign": "spend", "google_ads_set_status": "spend", "google_ads_update_budget": "spend",
    "youtube_upload_video": "publish",
    "update_ticket_status": "in_org", "slow_update_ticket": "in_org", "close_ticket": "in_org",
}


class Audit(list):
    def __call__(self, record):
        self.append(record)


def write_entries() -> dict[str, dict]:
    """Mục `allow_write: true` của mọi danh mục deployment trong repo, theo connector_id (mục trùng phải giống nhau). Bỏ
    mục ẩn (`listed: false`, Spec 175 §1: không bật được; `google-personal` cũ dùng chung server với `google-workspace`)."""
    entries: dict[str, dict] = {}
    for path in DIRECTORIES:
        for entry in yaml.safe_load(path.read_text(encoding="utf-8"))["connectors"]:
            if entry.get("allow_write") and entry.get("listed", True):
                entries.setdefault(entry["connector_id"], entry)
                assert entries[entry["connector_id"]].get("human_approval") == entry.get("human_approval"), entry
    return entries


@pytest.fixture
def deployment(api, engine, monkeypatch, tmp_path, mcp_fixture_server, google_fake_server):
    """Danh mục như của deployment, URL trỏ tới server trong test."""
    client, headers = api
    running = meta.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(META_TOKEN_ENV, running.token)
    running_tiktok = tiktok.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(TIKTOK_TOKEN_ENV, running_tiktok.token)
    running_marketing = marketing.start_fake(return_url="http://127.0.0.1:5999/connections")
    monkeypatch.setenv(MARKETING_TOKEN_ENV, running_marketing.token)
    servers = {"servicedesk": mcp_fixture_server.url, "google-workspace": google_fake_server.url,
               "google-personal": google_fake_server.url, "meta-pages": running.url, "meta-ads": running.url,
               "tiktok-content": running_tiktok.url, "tiktok-ads": running_tiktok.url,
               "google-ads": running_marketing.url, "youtube": running_marketing.url}
    entries = write_entries()
    assert set(entries) <= set(servers), f"mục cho ghi chưa có server trong test: {sorted(set(entries) - set(servers))}"
    extra = {key: {k: v for k, v in entry.items() if k not in {"connector_id", "name", "description", "url"}}
             for key, entry in entries.items()}
    use_directory(monkeypatch, tmp_path, {key: servers[key] for key in entries}, **extra)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    # Bật tool cần tài khoản của org đã kết nối (Google giả, Meta giả: Page + Instagram, tài khoản quảng cáo; TikTok giả:
    # tài khoản đăng bài, nhà quảng cáo).
    assert link_fake_account(google_fake_server, ORG_B).status_code == 303
    assert link(client, headers, running, "meta-pages", sim.BISU_LABEL)["oauth"] == "connected"
    assert link(client, headers, running, "meta-ads", sim.OWNER_LABEL)["oauth"] == "connected"
    assert link_tiktok(client, headers, running_tiktok, "tiktok-content", tiktok_sim.SHOP_LABEL)["oauth"] == "connected"
    assert link_tiktok(client, headers, running_tiktok, "tiktok-ads", tiktok_sim.ADS_OWNER_LABEL)["oauth"] == "connected"
    for connector_id in ("google-ads", "youtube"):
        assert link_marketing(client, headers, running_marketing, connector_id, marketing_sim.OWNER_EMAIL)["oauth"] == "connected"
    yield client, headers, entries
    google_fake_server.manager.disconnect(ORG_B)
    running.stop()
    running_tiktok.stop()
    running_marketing.stop()
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def preview(client, headers, connector_id: str) -> dict:
    response = client.get(f"{BASE}/{connector_id}/tools", headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    return response.json()


def current_template(engine):
    with engine.connect() as conn:
        version = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).scalar_one()
        return load_template(conn, ORG_B, version)


def test_every_write_tool_waits_for_approval_and_floor_actions_always_wait_for_a_person(deployment, engine):
    client, headers, entries = deployment
    unclassified, enabled = [], {}
    for connector_id, entry in sorted(entries.items()):
        listed = preview(client, headers, connector_id)
        if listed["enabled"]:  # `_sample_b` bind sẵn một tool của bàn dịch vụ: tắt rồi bật lại đủ bộ tool ghi
            body = {"expected_template_version": listed["template_version"]}
            response = client.post(f"{BASE}/{connector_id}/disable", json=body, headers=headers(ADMIN_B))
            assert response.status_code == 200, response.text
            listed = preview(client, headers, connector_id)
        writes = [tool for tool in listed["tools"] if tool["risk_tier"] in ("W", "X")]
        assert writes, f"{connector_id}: mục cho ghi mà server không có tool ghi"
        for tool in writes:
            category = WRITE_TOOLS.get(tool["remote_tool"])
            if category is None:
                unclassified.append((connector_id, tool["remote_tool"], tool["risk_tier"]))
                continue
            # Trang Kết nối hiện đúng đường duyệt trước khi admin bật.
            if category in FLOOR or category == "invite" or entry.get("human_approval"):
                assert tool["approval"] == "human", (connector_id, tool["remote_tool"])
            if category in FLOOR:
                assert entry.get("human_approval") is True, (connector_id, tool["remote_tool"])
        assert all(tool["bindable"] for tool in writes), [(t["remote_tool"], t["reason"]) for t in writes]
        body = {"expected_template_version": listed["template_version"], "manifest_digest": listed["manifest_digest"],
                "tools": [tool["tool_id"] for tool in writes]}
        response = client.post(f"{BASE}/{connector_id}/enable", json=body, headers=headers(ADMIN_B))
        assert response.status_code == 200, response.text
        enabled |= {tool["tool_id"]: (connector_id, tool) for tool in writes}
    assert not unclassified, f"tool ghi chưa xếp loại trong WRITE_TOOLS: {unclassified}"

    template = current_template(engine)
    floor_seen = set()
    for tool_id, (connector_id, tool) in sorted(enabled.items()):
        category = WRITE_TOOLS[tool["remote_tool"]]
        effect = implicit_effect(template, tool_id)
        assert effect is not None and effect.kind == "tool", tool_id
        loosened = effect.model_copy(update={"approval": "auto"})
        routes = {approval_route(template, candidate, recipient_ref=f"tool:{tool_id}", requester_id=KB_RESEARCHER)
                  for candidate in (effect, loosened)}
        # Mục khai `human_approval` (TikTok: cả bản nháp không công khai) chờ người như hành động của FLOOR.
        if category in FLOOR or entries[connector_id].get("human_approval"):
            floor_seen |= {category} & FLOOR
            assert routes == {"human"}, (tool_id, routes)
            assert human_floor(template, loosened) == rule_block(template, loosened) == "connector_floor"
            continue
        assert human_floor(template, effect) is None, tool_id
        assert routes <= {"human", "auto"}
        expected = "deletion" if tool["risk_tier"] == "X" else "outside_org" if category == "invite" else None
        if tool["remote_tool"] == "close_ticket":  # fixture: destructiveHint, không khai openWorldHint
            expected = "deletion"
        assert rule_block(template, effect) == expected, (tool_id, expected)
    assert floor_seen == FLOOR

    # Không tool ghi nào gọi trực tiếp được: agent có cả bộ tool ghi trong `tools` vẫn chỉ thấy chúng là effect.
    agents = [agent.model_copy(update={"tools": [*agent.tools, *enabled]}) if agent.member_id == KB_RESEARCHER else agent
              for agent in template.agents]
    gateway = McpToolGateway(template.model_copy(update={"agents": agents}), permits=lambda *args: True, audit=Audit(),
                             settings=SETTINGS)
    callable_tools = set(gateway.bound_tools(KB_RESEARCHER)) | {o.tool_id for o in gateway.tool_options(KB_RESEARCHER)}
    assert not callable_tools & set(enabled)
    assert set(enabled) <= set(gateway.write_tools(KB_RESEARCHER))
    for tool_id in enabled:
        direct = gateway.call_tool(ToolCallOutcome(tool_id=tool_id, args={}), run_id="run-b3", agent_id=KB_RESEARCHER,
                                   scope_ref="scope-b3", verify_manifest=True)
        assert direct.status == "error" and direct.error.code == "tool_not_bound", tool_id


def test_platform_write_built_ins_have_the_right_floor(deployment, engine):
    """`template_update` đổi role, người và quyền: luôn người duyệt. Routine (trong cAI): theo chế độ duyệt; luật duyệt
    không tự duyệt việc xóa routine."""
    template = current_template(engine)
    bound = {tool.tool_id for tool in template.tools}
    template = template.model_copy(update={"tools": [*template.tools, *(
        ToolBinding(tool_id=tool_id) for tool_id in sorted(PLATFORM_EFFECT_TOOL_IDS - bound))]})
    effects: dict[str, Effect] = {tool_id: builtin_effect(template, tool_id) for tool_id in PLATFORM_EFFECT_TOOL_IDS}
    update = effects["template_update"]
    assert human_floor(template, update) == "permission_change"
    assert approval_route(template, update.model_copy(update={"approval": "auto", "always_ask_human": False}),
                          recipient_ref="", requester_id=KB_RESEARCHER) == "human"
    assert rule_block(template, update) == "permission_change"
    for tool_id in ("routine_create", "routine_update", "routine_delete"):
        assert human_floor(template, effects[tool_id]) is None
        assert approval_route(template, effects[tool_id], recipient_ref="", requester_id=KB_RESEARCHER) == "auto"
    assert rule_block(template, effects["routine_create"]) is None
    assert rule_block(template, effects["routine_delete"]) == "deletion"
