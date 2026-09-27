"""Trang "Kết nối": bật/tắt connector trong danh mục (Spec 016 §2–§4) trên PostgreSQL + HTTP + runner thật.

`_sample_b` (org-sample-b), `org-admin` = user-b-admin (có `connector.manage`). MCP server Google chạy chế độ
fake (dữ liệu tổng hợp, không gọi Google) trong thread riêng của test để tắt được giữa chừng; danh mục connector
của test trỏ tới server đó và fixture service desk của phiên. Model scripted; không gọi model/network thật.

Luồng dùng tool: triage-lead (gốc) giao kb-researcher; kb-researcher gọi `drive_search`; triage-lead cite kết quả
(citation đi theo lineage kết quả con như Spec 012).
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from domain.sources import parse_mcp_source_id
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, Observation, Report, ToolCallOutcome,
)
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

ADMIN_B = "user-b-admin"
NO_ROLE_B = "user-b-no-role"
GOOGLE = "google-workspace"
GOOGLE_TOOLS = ["drive_read", "drive_search", "sheets_read"]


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
    server = load_google_server().start_in_thread()
    yield server
    server.stop()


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
            "tools": tools or [t["remote_tool"] for t in data["tools"] if t["bindable"]]} | changes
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
    assert desk["enabled"] is True and [t["tool_id"] for t in desk["tools"]] == ["ticket_lookup"]
    assert desk["tools"][0]["bound_agents"] == [KB_RESEARCHER]
    google = item(body, GOOGLE)
    assert (google["enabled"], google["reachability"], google["origin"]) == (False, "reachable", google_server.origin)
    assert google_server.url not in json.dumps(body)  # chỉ origin, không URL đầy đủ
    for user in (DESK_HEAD, OPS_LEAD, NO_ROLE_B):
        assert client.get("/api/v1/connectors", headers=headers(user)).status_code == 403
        assert client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(user)).status_code == 403

    preview = client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(ADMIN_B)).json()
    assert [(t["remote_tool"], t["tool_id"], t["bindable"]) for t in preview["tools"]] == [
        (name, name, True) for name in GOOGLE_TOOLS]
    desk_preview = client.get("/api/v1/connectors/servicedesk/tools", headers=headers(ADMIN_B)).json()
    reasons = {t["remote_tool"]: t["reason"] for t in desk_preview["tools"]}
    assert reasons["close_ticket"] == "destructive_hint" and reasons["lookup_ticket"] is None
    # Server ngoài danh mục: không xem trước, không bật được.
    assert client.get("/api/v1/connectors/khong-co/tools", headers=headers(ADMIN_B)).status_code == 404
    assert client.post("/api/v1/connectors/khong-co/enable", headers=headers(ADMIN_B), json={
        "expected_template_version": version(client, headers), "manifest_digest": "x", "tools": ["x"]}).status_code == 404


def test_enable_writes_new_version_with_bindings_digest_and_audit(connectors, engine, google_server):
    client, headers, _ = connectors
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
                       "tool_ids": GOOGLE_TOOLS, "removed_from_agents": []}
    replay = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload,
                         headers=headers(ADMIN_B) | {"Idempotency-Key": key})
    assert (replay.status_code, replay.json()) == (200, receipt)  # cùng key + payload
    other = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload | {"tools": ["drive_read"]},
                        headers=headers(ADMIN_B) | {"Idempotency-Key": key})
    assert other.status_code == 409  # cùng key, khác nội dung
    again = client.post(f"/api/v1/connectors/{GOOGLE}/enable", json=payload | {"expected_template_version": before + 1},
                        headers=headers(ADMIN_B))
    assert again.status_code == 409 and "đã được bật" in again.json()["message"]

    # Tool mới chưa gắn cho agent nào: chọn được trong editor agent (tool_options), chưa ai dùng được.
    options = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    option = next(o for o in options["tool_options"] if o["tool_id"] == "drive_search")
    assert (option["connector"], option["risk_tier"]) == ("mcp", "RX")
    with engine.connect() as conn:
        stored = load_template(conn, ORG_B, before + 1)
    binding = next(t for t in stored.tools if t.tool_id == "drive_search")
    assert binding.params == {"server_ref": f"directory:{GOOGLE}", "remote_tool": "drive_search", "risk_tier": "RX"}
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


def test_enable_rejects_changed_manifest_stale_version_and_unbindable(connectors):
    client, headers, _ = connectors
    current = version(client, headers)
    stale = enable(client, headers, manifest_digest="sha256:" + "0" * 64)
    assert stale.status_code == 409 and "đã đổi" in stale.json()["message"]
    assert enable(client, headers, expected_template_version=current - 1).status_code == 409
    unknown = enable(client, headers, tools=["drive_write"])
    assert unknown.status_code == 422 and "không có tool 'drive_write'" in unknown.json()["message"]
    # servicedesk đang bật (ticket_lookup): ngắt rồi thử bật tool server tự khai destructiveHint → 422.
    assert client.post("/api/v1/connectors/servicedesk/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": current}).status_code == 200
    closed = enable(client, headers, connector_id="servicedesk", tools=["close_ticket"])
    assert closed.status_code == 422 and "destructive_hint" in closed.json()["message"]
    assert version(client, headers) == current + 1


def test_production_refuses_connector_routes(connectors, monkeypatch):
    client, headers, _ = connectors
    with monkeypatch.context() as patch:
        patch.setenv("CAI_ENV", "production")
        response = client.get("/api/v1/connectors", headers=headers(ADMIN_B))
    assert response.status_code == 403 and "demo_configuration_only" in response.json()["message"]


# --- Dùng tool, server tắt, tắt connector (acceptance 4–6) ---


def test_enable_attach_chat_cite_then_server_down(connectors, engine, google_server):
    client, headers, worker = connectors
    assert enable(client, headers).status_code == 200
    # Chỉ connector.manage đưa tool vào org; người giám sát gắn tool cho agent qua editor hiện có.
    attached = attach_tool(client, headers, KB_RESEARCHER, "drive_search", user=DESK_DEPUTY)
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


def test_disable_removes_bindings_and_tools_while_pinned_run_finishes(connectors, engine):
    client, headers, worker = connectors
    assert enable(client, headers).status_code == 200
    assert attach_tool(client, headers, KB_RESEARCHER, "drive_search", user=DESK_DEPUTY).status_code == 201
    chat(client, headers)  # request pin Template version còn drive_search
    waiting = worker.poll_once()  # run gốc chờ cổng điều tra, chưa giao việc
    assert waiting.status == "waiting_human", waiting
    before = version(client, headers)
    assert client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(DESK_HEAD),
                       json={"expected_template_version": before}).status_code == 403
    disabled = client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                           json={"expected_template_version": before})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json() == {"connector_id": GOOGLE, "template_version": before + 1, "enabled": False,
                               "tool_ids": GOOGLE_TOOLS, "removed_from_agents": [KB_RESEARCHER]}
    assert audits(engine, "connector.disabled")[-1]["reason_code"] == f"template_version_{before + 1}"
    template = client.get("/api/v1/templates/current", headers=headers(DESK_HEAD)).json()
    assert not {t["tool_id"] for t in template["tools"]} & set(GOOGLE_TOOLS)
    config = client.get(f"/api/v1/agents/{KB_RESEARCHER}/configuration", headers=headers(DESK_DEPUTY)).json()
    assert "drive_search" not in config["tool_ids"] and "ticket_lookup" in config["tool_ids"]
    # Run đang chạy (pin version còn drive_search) xong bình thường. Quyền không pin theo run (đổi có hiệu lực
    # ngay): binding hiện hành không còn nên model không được thấy tool và server không bị gọi.
    processed = answer_investigate_gate(client, headers, worker, DESK_HEAD, waiting.run_id, "Có")
    assert processed.status == "succeeded", processed
    child_id = child_of(client, headers, processed.run_id)
    assert [r for r in audits(engine, "tool_call") if r["run_id"] == child_id] == []
    child_context = next(c for c in DriveModel.contexts if c.agent_id == KB_RESEARCHER)
    assert "drive_search" not in [t.tool_id for t in child_context.tools]
    # Tắt lần nữa: chưa bật → 409; ngắt servicedesk gỡ ticket_lookup khỏi kb-researcher.
    assert client.post(f"/api/v1/connectors/{GOOGLE}/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": before + 1}).status_code == 409
    desk = client.post("/api/v1/connectors/servicedesk/disable", headers=headers(ADMIN_B),
                       json={"expected_template_version": before + 1})
    assert desk.status_code == 200 and desk.json()["removed_from_agents"] == [KB_RESEARCHER]
