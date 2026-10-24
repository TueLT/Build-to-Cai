"""Trang "Kết nối": bật/tắt connector trong danh mục (Spec 016 §2–§4) trên PostgreSQL + HTTP + runner thật.

`_sample_b` (org-sample-b), `org-admin` = user-b-admin (có `connector.manage`). MCP server Google chạy chế độ
fake (dữ liệu tổng hợp, không gọi Google) trong thread riêng của test để tắt được giữa chừng; danh mục connector
của test trỏ tới server đó và fixture service desk của phiên. Model scripted; không gọi model/network thật.

Luồng dùng tool: triage-lead (gốc) giao kb-researcher; kb-researcher gọi `drive_search`; triage-lead cite kết quả
(citation đi theo lineage kết quả con như Spec 012).

Spec 018: mục Google của danh mục có `org_oauth` + bearer; admin kết nối tài khoản của org qua luồng OAuth giả của
server (account-link → trang đồng ý giả → callback) trước khi bật; token chỉ nằm phía server.
"""

import json
import urllib.parse
import uuid

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from domain.sources import parse_mcp_source_id
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, Observation, Report, ToolCallOutcome,
)
from integrations import mcp_gateway
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events
from task_services import connectors as connectors_module
from task_services.platform import PlatformServices
from template.repository import load_template, policy_repository
from tests.mcp_support import load_google_server, use_directory
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_DEPUTY, DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, TRIAGE, answer_investigate_gate, api, seed_template,
    worker_for,
)
from tests.db_support import org_plan_first

ADMIN_B = "user-b-admin"
NO_ROLE_B = "user-b-no-role"
GOOGLE = "google-workspace"
# Tool đọc của server (Spec 016/024 + Spec 032: liệt kê thư mục, toàn văn, bố cục Sheet, xem trước tool ghi, Calendar;
# Spec 130 §3: liệt kê tài khoản), theo tên. Họ `personal_*` (Spec 032) thuộc mục `user_oauth` nên không có trong xem
# trước của mục org.
GOOGLE_TOOLS = ["calendar_list_calendars", "calendar_list_events", "drive_export_text", "drive_list", "drive_read",
                "drive_search", "google_list_accounts", "sheets_describe", "sheets_export", "sheets_preview_write",
                "sheets_read", "sheets_read_rendered"]
# Spec 091 §1, §3: tier và đường duyệt suy ra từ annotation của server Google (ghi Sheet/Drive trong org → bộ duyệt tự
# động; ghi lịch gửi lời mời, `openWorldHint: true` → người duyệt).
GOOGLE_WRITE_TOOLS = {"drive_create_file": ("W", "auto"), "sheets_append_rows": ("W", "auto"),
                      "sheets_update_cells": ("X", "auto"), "sheets_insert_rows": ("W", "auto"),
                      "sheets_delete_rows": ("X", "auto"), "sheets_format_cells": ("W", "auto"),
                      "sheets_set_note": ("W", "auto"), "calendar_create_event": ("W", "human"),
                      "calendar_update_event": ("X", "human"), "calendar_delete_event": ("X", "human")}


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG_B):
        yield


class DriveModel:
    """triage-lead giao kb-researcher; kb-researcher gọi drive_search khi được gắn tool; triage-lead cite kết quả."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == TRIAGE and not c.child_results:
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="drive", target_agent_id=KB_RESEARCHER, allowed_scope_ref="ignored",
                objective="Tìm quy trình xử lý máy in trên Drive (tổng hợp)")])
        if c.agent_id == KB_RESEARCHER:
            if not c.tool_results and any(t.tool_id == "drive_search" for t in c.tools):
                return ToolCallOutcome(tool_id="drive_search", args={"query": "máy in", "max_results": 3})
            codes = [result.error.code for result in c.tool_results if result.error]
            return FinalOutcome(summary=f"Đã tìm trên Drive ({', '.join(codes) or 'ok'}).")
        sources = sorted(item.source_ref.source_id for child in c.child_results.values()
                         for result in child.tool_results if result.status == "ok" for item in result.evidence)
        if not sources:
            return FinalOutcome(summary="Không đọc được Drive.")
        return FinalOutcome(summary="Có quy trình xử lý máy in trên Drive.", report=Report(observations=[Observation(
            statement="Drive có tài liệu quy trình xử lý sự cố máy in mạng", claim_type="observation",
            source_refs=sources)], source_refs=sources))


@pytest.fixture
def google_server():
    server = load_google_server().start_in_thread(return_url="http://127.0.0.1:5999/connections")
    yield server
    server.stop()


def refresh_of(server, org=ORG_B):
    """Refresh token đang lưu ở kho của server Google (kit) cho tài khoản org; None nếu chưa kết nối."""
    records = server.manager.records(org)
    return records[0][1]["credentials"].get("refresh_token") if records else None


def connect_account(client, headers, user=ADMIN_B):
    """Admin bấm Kết nối: cAI xin authorization URL, trình duyệt qua trang đồng ý giả → callback của server."""
    started = client.post(f"/api/v1/connectors/{GOOGLE}/account-link", headers=headers(user))
    if started.status_code != 200:
        return started
    url = started.json()["authorization_url"]
    consent = httpx2.get(url)
    allow = urllib.parse.urljoin(url, consent.text.split('href="')[1].split('"')[0].replace("&amp;", "&"))
    return httpx2.get(allow)


@pytest.fixture
def connectors(api, engine, database_url, monkeypatch, tmp_path, google_server, mcp_fixture_server):
    client, headers = api
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, GOOGLE: google_server.url})
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    DriveModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", DriveModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B, audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def item(listing, connector_id):
    return next(entry for entry in listing["items"] if entry["connector_id"] == connector_id)


def enable(client, headers, connector_id=GOOGLE, tools=None, key=None, **changes):
    preview = client.get(f"/api/v1/connectors/{connector_id}/tools", headers=headers(ADMIN_B))
    assert preview.status_code == 200, preview.text
    data = preview.json()
    body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
            # Như màn Kết nối (Spec 091 §4): mặc định chỉ chọn tool đọc (tool ghi có `approval`).
            "tools": tools or [t["remote_tool"] for t in data["tools"] if t["bindable"] and not t["approval"]]} | changes
    return client.post(f"/api/v1/connectors/{connector_id}/enable", json=body,
                       headers=headers(ADMIN_B) | ({"Idempotency-Key": key} if key else {}))


def version(client, headers, user=DESK_HEAD):
    return client.get("/api/v1/templates/current", headers=headers(user)).json()["version"]


def attach_tool(client, headers, agent_id, tool_id, user):
    config = client.get(f"/api/v1/agents/{agent_id}/configuration", headers=headers(user)).json()
    body = {key: config[key] for key in ("name", "description", "role", "instructions", "model_ref", "skill_ids",
                                         "delegate_agent_ids")}
    body |= {"expected_version": config["version"], "tool_ids": [*config["tool_ids"], tool_id]}
    return client.post(f"/api/v1/agents/{agent_id}/configuration-revisions", json=body, headers=headers(user))


def chat(client, headers, text="Tìm quy trình xử lý máy in trên Drive.", user=DESK_HEAD):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": TRIAGE}, headers=headers(user))
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": TRIAGE, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def run(client, headers, worker):
    """Chạy tới hết: cổng "có điều tra không?" của _sample_b trước khi triage-lead giao việc."""
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    return answer_investigate_gate(client, headers, worker, DESK_HEAD, processed.run_id, "Có")


def child_of(client, headers, run_id):
    (child_id,) = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()["child_refs"]
    return child_id


# --- Quyền, danh mục, xem trước (acceptance 2) ---


def test_directory_listing_and_preview_are_admin_only(connectors, google_server):
    client, headers, _ = connectors
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B))
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert [entry["connector_id"] for entry in body["items"]] == ["servicedesk", GOOGLE]
    # servicedesk đã bind trong Template mẫu (binding env: cùng origin với mục danh mục) → đang bật.
    desk = item(body, "servicedesk")
    # `_sample_b` còn bind tool ghi `update_desk_ticket` (Spec 022) của mục này qua effect của kb-researcher.
    assert desk["enabled"] is True and [t["tool_id"] for t in desk["tools"]] == ["ticket_lookup", "update_desk_ticket"]
    assert [(t["risk_tier"], t["bound_agents"], t["bound_effects"]) for t in desk["tools"]] == [
        ("R", [KB_RESEARCHER], []), ("W", [KB_RESEARCHER], ["update_ticket_status"])]
    assert desk["allow_write"] is True and item(body, GOOGLE)["allow_write"] is True  # Spec 023
    assert desk["limits"] == {"max_output_chars": 8000, "max_response_bytes": 1000000, "timeout_seconds": 20.0,
                              "custom": []}
    google = item(body, GOOGLE)
    assert (google["enabled"], google["reachability"], google["origin"]) == (False, "reachable", google_server.origin)
    assert google_server.url not in json.dumps(body)  # chỉ origin, không URL đầy đủ
    for user in (DESK_HEAD, OPS_LEAD, NO_ROLE_B):
        assert client.get("/api/v1/connectors", headers=headers(user)).status_code == 403
        assert client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(user)).status_code == 403

    preview = client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(ADMIN_B)).json()
    # Spec 091 §4: tool ghi của server (Spec 023) bật được khi mục danh mục cho ghi; xem trước kèm tier suy ra và
    # đường duyệt (chỉ tool ghi). Tool đọc lấy tier cao hơn giữa annotation (R) và mục danh mục (RX).
    assert [(t["remote_tool"], t["tool_id"], t["bindable"], t["reason"], t["risk_tier"], t["approval"])
            for t in preview["tools"]] == sorted(
        [(name, name, True, None, "RX", None) for name in GOOGLE_TOOLS]
        + [(name, name, True, None, tier, route) for name, (tier, route) in GOOGLE_WRITE_TOOLS.items()])
    desk_preview = client.get("/api/v1/connectors/servicedesk/tools", headers=headers(ADMIN_B)).json()
    desk_tools = {t["remote_tool"]: (t["reason"], t["risk_tier"], t["approval"]) for t in desk_preview["tools"]}
    # close_ticket chỉ khai destructiveHint (không khai openWorldHint) → X, luôn chờ người.
    assert desk_tools["close_ticket"] == (None, "X", "human") and desk_tools["lookup_ticket"] == (None, "RX", None)
    # Server ngoài danh mục: không xem trước, không bật được.
    assert client.get("/api/v1/connectors/khong-co/tools", headers=headers(ADMIN_B)).status_code == 404
    assert client.post("/api/v1/connectors/khong-co/enable", headers=headers(ADMIN_B), json={
        "expected_template_version": version(client, headers), "manifest_digest": "x", "tools": ["x"]}).status_code == 404


def test_enable_writes_new_version_with_bindings_digest_and_audit(connectors, engine, google_server):
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    before = version(client, headers)
    denied = client.post(f"/api/v1/connectors/{GOOGLE}/enable", headers=headers(DESK_HEAD), json={
        "expected_template_version": before, "manifest_digest": "x", "tools": ["drive_search"]})
    assert denied.status_code == 403
    key = uuid.uuid4().hex
    preview = client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(ADMIN_B)).json()
    payload = {"expected_template_version": before, "manifest_digest": preview["manifest_digest"],
               "tools": GOOGLE_TOOLS}
    enabled = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload,
                          headers=headers(ADMIN_B) | {"Idempotency-Key": key})
    assert enabled.status_code == 200, enabled.text
    receipt = enabled.json()
    assert receipt == {"connector_id": GOOGLE, "template_version": before + 1, "enabled": True,
                       "tool_ids": GOOGLE_TOOLS, "removed_from_agents": [], "account_unlinked": None, "removed_effects": []}
    replay = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload,
                         headers=headers(ADMIN_B) | {"Idempotency-Key": key})
    assert (replay.status_code, replay.json()) == (200, receipt)  # cùng key + payload
    other = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload | {"tools": ["drive_read"]},
                        headers=headers(ADMIN_B) | {"Idempotency-Key": key})
    assert other.status_code == 409  # cùng key, khác nội dung
    # Spec 163 §3: bật cộng dồn — tool đã bật hiện `already_enabled` và chọn lại → 422 (xem test thêm tool bên dưới).
    again = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload | {"expected_template_version": before + 1},
                        headers=headers(ADMIN_B))
    assert again.status_code == 422 and "already_enabled" in again.json()["message"]

    # Tool mới chưa gắn cho agent nào: chọn được trong editor agent (tool_options), chưa ai dùng được.
    options = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    option = next(o for o in options["tool_options"] if o["tool_id"] == "drive_search")
    assert (option["connector"], option["risk_tier"]) == ("mcp", "RX")
    with engine.connect() as conn:
        stored = load_template(conn, ORG_B, before + 1)
    binding = next(t for t in stored.tools if t.tool_id == "drive_search")
    # auth_ref của mục danh mục (bearer tới server, Spec 018) đi vào binding: chỉ tên biến, không giá trị.
    assert binding.params == {"server_ref": f"directory:{GOOGLE}", "remote_tool": "drive_search", "risk_tier": "RX",
                              "auth_ref": "env:CAI_GOOGLE_MCP_SHARED_TOKEN"}
    manifest = next(m for m in stored.tool_manifests if m.tool_id == "drive_search")
    assert manifest.server_origin == google_server.origin and len(manifest.input_schema_digest) == 64
    event = audits(engine, "connector.enabled")[-1]
    assert (event["actor_id"], event["resource_type"], event["resource_id"], event["reason_code"]) == (
        ADMIN_B, "connector", GOOGLE, f"template_version_{before + 1}")
    # Kết nối bền: app/service mới (như khởi động lại API) vẫn thấy connector đã bật.
    fresh = create_app()
    fresh.state.services = PlatformServices(engine, policies=policy_repository(engine))
    with TestClient(fresh) as restarted:
        listing = restarted.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, GOOGLE)["enabled"] is True


def test_enabled_connector_takes_more_tools_without_disconnecting(connectors, engine):
    """Spec 163 §3: connector có tài khoản đã bật (ngắt chỉ ngắt tài khoản, Spec 092) vẫn thêm được tool: xem trước đánh
    dấu tool đã bật, bật thêm chỉ ghi tool mới vào version mới, binding cũ giữ nguyên."""
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    before = version(client, headers)
    assert enable(client, headers, tools=["drive_search"]).status_code == 200
    preview = client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(ADMIN_B)).json()
    reasons = {t["remote_tool"]: (t["bindable"], t["reason"]) for t in preview["tools"]}
    assert preview["enabled"] is True and reasons["drive_search"] == (False, "already_enabled")
    assert reasons["drive_read"] == (True, None)
    added = client.post(f"/api/v1/connectors/{GOOGLE}/enable", headers=headers(ADMIN_B) | {
        "Idempotency-Key": uuid.uuid4().hex}, json={"expected_template_version": before + 1,
                                                     "manifest_digest": preview["manifest_digest"],
                                                     "tools": ["drive_read", "sheets_append_rows"]})
    assert added.status_code == 200, added.text
    assert added.json()["tool_ids"] == ["drive_read", "sheets_append_rows"]
    assert added.json()["template_version"] == before + 2
    with engine.connect() as conn:
        stored = load_template(conn, ORG_B, before + 2)
    google = sorted(t.tool_id for t in stored.tools if t.params.get("server_ref") == f"directory:{GOOGLE}")
    assert google == ["drive_read", "drive_search", "sheets_append_rows"]
    assert sorted(m.tool_id for m in stored.tool_manifests if m.tool_id in google) == google
    assert [e["reason_code"] for e in audits(engine, "connector.enabled")[-2:]] == [
        f"template_version_{before + 1}", f"template_version_{before + 2}"]
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert sorted(t["tool_id"] for t in item(listing, GOOGLE)["tools"]) == google
    # Chọn lại tool đã bật (kể cả lẫn tool mới) → 422, không ghi version.
    mixed = client.post(f"/api/v1/connectors/{GOOGLE}/enable", headers=headers(ADMIN_B), json={
        "expected_template_version": before + 2, "manifest_digest": preview["manifest_digest"],
        "tools": ["drive_list", "drive_search"]})
    assert mixed.status_code == 422 and "already_enabled" in mixed.json()["message"]
    assert version(client, headers) == before + 2


def test_enable_write_tools_binds_derived_tier_and_agent_can_attach_them(connectors, engine):
    """Spec 091 acceptance 5: tool ghi của mục `allow_write: true` bật được ở màn Kết nối với tier suy ra; agent gắn
    được tool đó (effect ngầm, không gọi trực tiếp)."""
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    before = version(client, headers)
    enabled = enable(client, headers, tools=["drive_search", "sheets_append_rows", "calendar_delete_event"])
    assert enabled.status_code == 200, enabled.text
    with engine.connect() as conn:
        stored = load_template(conn, ORG_B, before + 1)
    tiers = {t.tool_id: t.params["risk_tier"] for t in stored.tools
             if t.tool_id in {"drive_search", "sheets_append_rows", "calendar_delete_event"}}
    assert tiers == {"drive_search": "RX", "sheets_append_rows": "W", "calendar_delete_event": "X"}
    options = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    assert {o["tool_id"]: o["risk_tier"] for o in options["tool_options"]
            if o["tool_id"] in tiers} == tiers
    assert attach_tool(client, headers, KB_RESEARCHER, "sheets_append_rows", user=ADMIN_B).status_code == 201
    config = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    assert "sheets_append_rows" in config["tool_ids"]


def test_enable_rejects_changed_manifest_stale_version_and_unbindable(connectors, monkeypatch, tmp_path,
                                                                     mcp_fixture_server, google_server):
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    current = version(client, headers)
    stale = enable(client, headers, manifest_digest="sha256:" + "0" * 64)
    assert stale.status_code == 409 and "đã đổi" in stale.json()["message"]
    assert enable(client, headers, expected_template_version=current - 1).status_code == 409
    unknown = enable(client, headers, tools=["drive_write"])
    assert unknown.status_code == 422 and "không có tool 'drive_write'" in unknown.json()["message"]
    # servicedesk đang bật (ticket_lookup): ngắt rồi bật tool ghi khi deployment không cho ghi → 422 (Spec 091 §4).
    assert client.post("/api/v1/connectors/servicedesk/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": current}).status_code == 200
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, GOOGLE: google_server.url},
                  servicedesk={})
    closed = enable(client, headers, connector_id="servicedesk", tools=["close_ticket"])
    assert closed.status_code == 422 and "write_tool" in closed.json()["message"]
    assert version(client, headers) == current + 1
    # Trả danh mục mặc định cho bước dọn của fixture (seed lại `_sample_b` có tool ghi của servicedesk).
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, GOOGLE: google_server.url})


def test_production_allows_account_routes_and_template_writes_by_role(connectors, monkeypatch, engine):
    """Spec 130 §9.8, Spec 112 §3.8: ở production admin xem trang Kết nối, quản lý tài khoản và bật/tắt connector (ghi
    Template version) theo quyền `connector.manage`, có audit; người không có quyền bị từ chối."""
    client, headers, _ = connectors
    current = version(client, headers)
    with monkeypatch.context() as patch:
        patch.setenv("CAI_ENV", "production")
        listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B))
        accounts = client.get(f"/api/v1/connectors/{GOOGLE}/accounts", headers=headers(ADMIN_B))
        denied = client.post("/api/v1/connectors/servicedesk/disable", json={"expected_template_version": current},
                             headers=headers(NO_ROLE_B))
        disabled = client.post("/api/v1/connectors/servicedesk/disable", json={"expected_template_version": current},
                               headers=headers(ADMIN_B))
    assert listing.status_code == 200
    # Server fixture chạy http trên loopback: production không gọi được, trang báo "không hỏi được" thay vì lỗi 500.
    assert item(listing.json(), GOOGLE)["account"]["status"] == "unavailable"
    assert accounts.status_code == 422 and accounts.json()["code"] == "connector_not_allowed"
    assert denied.status_code == 403 and denied.json()["code"] == "forbidden"
    assert disabled.status_code == 200, disabled.text
    assert version(client, headers) == current + 1
    assert audits(engine, "connector.disabled")[-1]["actor_id"] == ADMIN_B


# --- Dùng tool, server tắt, tắt connector (acceptance 4–6) ---


def test_enable_attach_chat_cite_then_server_down(connectors, engine, google_server):
    client, headers, worker = connectors
    assert connect_account(client, headers).status_code == 303
    assert enable(client, headers).status_code == 200
    # Chỉ connector.manage đưa tool vào org; admin (người giữ agent.configure; người giám sát chỉ gửi yêu cầu, Spec 058 §12) gắn tool cho agent qua editor hiện có.
    attached = attach_tool(client, headers, KB_RESEARCHER, "drive_search", user=ADMIN_B)
    assert attached.status_code == 201, attached.text

    # Requester có agent.execute trên triage-lead (giao kb-researcher) dùng được tool; roles.yaml không có grant tool.
    conversation_id = chat(client, headers)
    processed = run(client, headers, worker)
    assert processed.status == "succeeded", processed
    child_id = child_of(client, headers, processed.run_id)
    (row,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_id]
    assert (row["actor_id"], row["agent_id"], row["resource_id"], row["decision"], row["reason_code"]) == (
        DESK_HEAD, KB_RESEARCHER, "drive_search", "allow", "ok")
    assert row["target_origin"] == google_server.origin
    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(DESK_HEAD)).json()["items"]
    cited = [s for m in messages if m["run_id"] == processed.run_id for s in m["source_refs"] if s["provider"] == "mcp"]
    assert len(cited) == 1 and parse_mcp_source_id(cited[0]["source_id"])[0] == "drive_search"
    view = client.get(f"/api/v1/sources/{cited[0]['source_id']}", params={"expected_hash": cited[0]["content_hash"]},
                      headers=headers(DESK_HEAD))
    assert view.status_code == 200, view.text
    assert "gdrive:fake-doc-quy-trinh-may-in@" in view.json()["body"]
    # Người không có agent.execute trên agent nào có tool: không mở được hội thoại, không đọc được kết quả tool.
    assert client.post("/api/v1/conversations", json={"target_agent_id": TRIAGE},
                       headers=headers(OPS_LEAD)).status_code == 403
    assert client.get(f"/api/v1/sources/{cited[0]['source_id']}", params={"expected_hash": cited[0]["content_hash"]},
                      headers=headers(OPS_LEAD)).status_code == 403

    # Server tắt: tool trả lỗi có cấu trúc, run không chết; trang Kết nối báo không truy cập được.
    google_server.stop()
    chat(client, headers)
    down = run(client, headers, worker)
    assert down.status == "succeeded", down
    (failed,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_of(client, headers, down.run_id)]
    assert failed["reason_code"] in {"unavailable", "timeout"}
    connectors_module.DEFAULT_PROBE.clear()
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, GOOGLE)["reachability"] == "unreachable" and item(listing, GOOGLE)["enabled"] is True


def test_disconnect_keeps_tools_and_only_unbinds_connectors_without_account(connectors, engine):
    """Spec 092 §1: ngắt Google (org_oauth) chỉ thu hồi token, không ghi version; agent giữ tool, lời gọi báo chưa kết nối
    kèm câu cố định cho model. Connector không có tài khoản (servicedesk) vẫn gỡ binding, tool và effect như Spec 016."""
    client, headers, worker = connectors
    assert connect_account(client, headers).status_code == 303
    assert enable(client, headers).status_code == 200
    assert attach_tool(client, headers, KB_RESEARCHER, "drive_search", user=ADMIN_B).status_code == 201
    chat(client, headers)  # request pin Template version còn drive_search và ticket_lookup
    waiting = worker.poll_once()  # run gốc chờ cổng điều tra, chưa giao việc
    assert waiting.status == "waiting_human", waiting
    before = version(client, headers)
    disabled_events = len(audits(engine, "connector.disabled"))
    assert client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(DESK_HEAD),
                       json={"expected_template_version": before}).status_code == 403
    disabled = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                           json={"expected_template_version": before})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json() == {"connector_id": GOOGLE, "template_version": before, "enabled": True,
                               "tool_ids": [], "removed_from_agents": [], "account_unlinked": True,
                               "removed_effects": []}
    assert version(client, headers) == before and len(audits(engine, "connector.disabled")) == disabled_events
    assert audits(engine, "connector.account_unlinked")[-1]["reason_code"] == "revoked"
    with engine.connect() as conn:
        assert set(GOOGLE_TOOLS) <= {t.tool_id for t in load_template(conn, ORG_B, before).tools}
    config = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    assert {"drive_search", "ticket_lookup"} <= set(config["tool_ids"])
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, GOOGLE)["enabled"] is True and item(listing, GOOGLE)["account"]["status"] == "not_connected"
    # Không còn tài khoản để ngắt: 409, không đổi gì.
    again = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                        json={"expected_template_version": before})
    assert again.status_code == 409 and version(client, headers) == before

    # Connector không có tài khoản: gỡ ticket_lookup khỏi kb-researcher và effect gọi tool ghi của nó (Spec 022).
    desk = client.post("/api/v1/connectors/servicedesk/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": before})
    assert desk.status_code == 200, desk.text
    assert (desk.json()["template_version"], desk.json()["enabled"], desk.json()["removed_from_agents"],
            desk.json()["removed_effects"], desk.json()["account_unlinked"]) == (
        before + 1, False, [KB_RESEARCHER], ["update_ticket_status"], None)
    assert audits(engine, "connector.disabled")[-1]["reason_code"] == f"template_version_{before + 1}"
    template = client.get("/api/v1/templates/current", headers=headers(DESK_HEAD)).json()
    assert "update_ticket_status" not in [e["effect_type"] for e in template["effects"]]
    assert client.post("/api/v1/connectors/servicedesk/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": before + 1}).status_code == 409

    # Run đang chạy (pin version cũ) xong bình thường. Quyền không pin theo run: binding hiện hành không còn
    # ticket_lookup nên model không thấy tool đó; drive_search còn binding, gọi được và báo chưa kết nối.
    processed = answer_investigate_gate(client, headers, worker, DESK_HEAD, waiting.run_id, "Có")
    assert processed.status == "succeeded", processed
    child_id = child_of(client, headers, processed.run_id)
    assert [(r["resource_id"], r["reason_code"]) for r in audits(engine, "tool_call") if r["run_id"] == child_id] == [
        ("drive_search", "tool_error")]
    child_context = [c for c in DriveModel.contexts if c.agent_id == KB_RESEARCHER][-1]
    tool_ids = [t.tool_id for t in child_context.tools]
    assert "drive_search" in tool_ids and "ticket_lookup" not in tool_ids
    (failed,) = [result for result in child_context.tool_results if result.error]
    assert failed.error.code == "tool_error" and "account_not_connected" in failed.error.message
    assert failed.limitations[0] == mcp_gateway.ORG_ACCOUNT_NOTE and "Kết nối lại" in failed.limitations[0]
    # Spec 137: dòng hoạt động của lời gọi mang thẻ "Kết nối" (tài khoản của tổ chức); model chỉ thấy câu cố định.
    assert mcp_gateway.CONNECT_CARD_NOTE in failed.limitations
    items = client.get(f"/api/v1/runs/{processed.run_id}/activity", headers=headers(DESK_HEAD)).json()["items"]
    (step,) = [item for item in items if item["kind"] == "tool_call" and item["tool_id"] == "drive_search"]
    need = step["connection_needed"]
    assert (need["connector_id"], need["account"], need["reason"]) == (GOOGLE, "org", "not_connected")
    assert need["connector_name"]


# --- Kết nối tài khoản của org bằng OAuth (Spec 018) ---


def _all_audit_text(engine) -> str:
    with engine.connect() as conn:
        rows = conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B)).mappings().all()
    return json.dumps([dict(row) for row in rows], default=str)


def test_account_link_is_admin_only_and_enable_needs_connected_account(connectors, engine, google_server):
    client, headers, _ = connectors
    for user in (DESK_HEAD, OPS_LEAD, NO_ROLE_B):
        assert client.post(f"/api/v1/connectors/{GOOGLE}/account-link", headers=headers(user)).status_code == 403
    # Connector không khai org_oauth: không có luồng kết nối tài khoản.
    desk = client.post("/api/v1/connectors/servicedesk/account-link", headers=headers(ADMIN_B))
    assert desk.status_code == 422 and desk.json()["code"] == "connector_oauth_unsupported"
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, "servicedesk")["account"] is None
    # Spec 032: account có `kind` (org/user); `linked_accounts` chỉ dùng cho mục `user_oauth`.
    assert item(listing, GOOGLE)["account"] == {"kind": "org", "status": "not_connected", "email": None,
                                                "error_code": None, "write_access": False, "linked_accounts": None,
                                                "accounts": [], "health": None}
    # Chưa kết nối tài khoản: xem trước được (chỉ tools/list), bật bị từ chối.
    not_linked = enable(client, headers)
    assert not_linked.status_code == 409 and not_linked.json()["code"] == "connector_account_not_connected"

    # Kết nối: URL của server (state một lần) → đồng ý giả → server chuyển về trang Kết nối của cAI.
    link = client.post(f"/api/v1/connectors/{GOOGLE}/account-link", headers=headers(ADMIN_B))
    assert link.status_code == 200 and link.json()["authorization_url"].startswith(f"{google_server.origin}/oauth/")
    back = connect_account(client, headers)
    assert back.status_code == 303
    email = load_google_server().FAKE_ACCOUNT_EMAIL
    account_id = google_server.manager.records(ORG_B)[0][1]["account_id"]
    assert back.headers["location"] == ("http://127.0.0.1:5999/connections?connector=google-workspace&oauth=connected"
                                        f"&account={account_id}")
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    account = item(listing, GOOGLE)["account"]
    assert {key: account[key] for key in ("kind", "status", "email", "error_code", "write_access", "health")} == {
        "kind": "org", "status": "connected", "email": email, "error_code": None, "write_access": True, "health": "ok"}
    # Spec 131: server Google trên connector kit báo tài khoản theo giao thức v2 (có account_id, sức khỏe).
    (only,) = account["accounts"]
    assert (only["account_id"], only["label"], only["default"], only["legacy"]) == (account_id, email, True, False)
    assert item(listing, GOOGLE)["enabled"] is False

    enabled = enable(client, headers)
    assert enabled.status_code == 200, enabled.text
    (linked,) = audits(engine, "connector.account_linked")[-1:]
    assert (linked["actor_id"], linked["resource_type"], linked["resource_id"], linked["reason_code"]) == (
        ADMIN_B, "connector_account", email, GOOGLE)
    # Token chỉ nằm phía server: không ở audit, không ở Template (DB cAI), không ở response.
    refresh = refresh_of(google_server)
    assert refresh not in _all_audit_text(engine)
    assert refresh not in client.get("/api/v1/templates/current", headers=headers(DESK_HEAD)).text
    assert refresh not in json.dumps(listing) and refresh not in enabled.text
    with engine.connect() as conn:
        stored = load_template(conn, ORG_B, enabled.json()["template_version"])
    assert refresh not in stored.model_dump_json()


def test_reauth_required_keeps_run_alive_and_page_asks_to_reconnect(connectors, engine, google_server):
    client, headers, worker = connectors
    assert connect_account(client, headers).status_code == 303
    assert enable(client, headers).status_code == 200
    assert attach_tool(client, headers, KB_RESEARCHER, "drive_search", user=ADMIN_B).status_code == 201
    google_server.workspace.revoke_all()  # Google trả invalid_grant (hết 7 ngày / bị thu hồi)
    chat(client, headers)
    processed = run(client, headers, worker)
    assert processed.status == "succeeded", processed
    (row,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_of(client, headers, processed.run_id)]
    assert (row["decision"], row["reason_code"]) == ("allow", "tool_error")
    child_context = [c for c in DriveModel.contexts if c.agent_id == KB_RESEARCHER][-1]
    (failed,) = [result for result in child_context.tool_results if result.error]
    assert failed.error.code == "tool_error" and "account_reauth_required" in failed.error.message
    # Lời giải thích của server (không tin cậy, cắt ngắn) đi trong limitations để model tự xử lý; không có token.
    # Spec 092 §1: câu cố định của cAI (admin kết nối lại, không phải thiếu quyền) đứng trước lời server.
    # Spec 137: câu về thẻ "Kết nối" ngay sau câu của cAI.
    note, card, said = failed.limitations
    assert (note, card) == (mcp_gateway.ORG_ACCOUNT_NOTE, mcp_gateway.CONNECT_CARD_NOTE)
    assert said.startswith("Server báo") and "hết hạn hoặc bị thu hồi" in said
    items = client.get(f"/api/v1/runs/{processed.run_id}/activity", headers=headers(DESK_HEAD)).json()["items"]
    (step,) = [entry for entry in items if entry["kind"] == "tool_call" and entry["tool_id"] == "drive_search"]
    assert step["connection_needed"]["reason"] == "reauth_required"
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    account = item(listing, GOOGLE)["account"]
    assert (account["status"], account["email"]) == ("reauth_required", load_google_server().FAKE_ACCOUNT_EMAIL)
    assert item(listing, GOOGLE)["enabled"] is True
    # Kết nối lại: cùng binding, tài khoản trở lại "đã kết nối".
    google_server.workspace.restore_all()
    assert connect_account(client, headers).status_code == 303
    assert item(client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json(), GOOGLE)["account"]["status"] == \
        "connected"


def test_disconnect_revokes_token_and_account_only_disconnect(connectors, engine, google_server):
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    refresh = refresh_of(google_server)
    before = version(client, headers)
    # Tài khoản đã kết nối nhưng chưa bật tool: Ngắt kết nối chỉ ngắt tài khoản, không tạo version mới.
    only_account = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                               json={"expected_template_version": before})
    assert only_account.status_code == 200, only_account.text
    assert only_account.json() == {"connector_id": GOOGLE, "template_version": before, "enabled": False,
                                   "tool_ids": [], "removed_from_agents": [], "account_unlinked": True, "removed_effects": []}
    assert google_server.workspace.sim.revoked_tokens == [refresh]
    assert google_server.manager.records(ORG_B) == []
    assert version(client, headers) == before
    (event,) = audits(engine, "connector.account_unlinked")[-1:]
    assert (event["resource_id"], event["reason_code"]) == (load_google_server().FAKE_ACCOUNT_EMAIL, "revoked")

    # Bật rồi ngắt: sai version → 409 và KHÔNG thu hồi; đúng version → thu hồi + xóa token, binding giữ (Spec 092).
    assert connect_account(client, headers).status_code == 303
    assert enable(client, headers).status_code == 200
    second = refresh_of(google_server)
    stale = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                        json={"expected_template_version": before})
    assert stale.status_code == 409 and google_server.workspace.sim.revoked_tokens == [refresh]
    done = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": before + 1})
    assert done.status_code == 200 and done.json()["account_unlinked"] is True
    assert (done.json()["template_version"], done.json()["enabled"], done.json()["tool_ids"]) == (before + 1, True, [])
    assert google_server.workspace.sim.revoked_tokens == [refresh, second]
    assert google_server.manager.records(ORG_B) == []
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, GOOGLE)["enabled"] is True and item(listing, GOOGLE)["account"]["status"] == "not_connected"
    assert refresh not in _all_audit_text(engine) and second not in _all_audit_text(engine)
    # Kết nối lại: chỉ đăng nhập, cùng binding (không version mới).
    assert connect_account(client, headers).status_code == 303
    assert version(client, headers) == before + 1
    assert item(client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json(), GOOGLE)["account"]["status"] == \
        "connected"


def test_disconnect_changes_nothing_when_server_is_down(connectors, google_server):
    client, headers, _ = connectors
    assert connect_account(client, headers).status_code == 303
    assert enable(client, headers).status_code == 200
    current = version(client, headers)
    google_server.stop()
    done = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": current})
    assert done.status_code == 503 and done.json()["code"] == "connector_unreachable", done.text
    assert version(client, headers) == current
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    assert item(listing, GOOGLE)["enabled"] is True
    assert item(listing, GOOGLE)["account"]["status"] == "unavailable"
