"""Tài khoản Google cá nhân trên trang Kết nối (Spec 032) trên PostgreSQL + HTTP + runner thật.

Danh mục test có mục `google-personal` (`user_oauth: true`) trỏ cùng server Google fake với `google-workspace`.
Member thường tự link/ngắt tài khoản của chính mình qua `/connectors/my` (owner rule S2); admin bật connector
không cần ai link; tool personal chạy với token của initiator (cAI gửi subject, model không thấy); chưa link →
`account_not_connected` (mã của connector kit, Spec 131), run không chết, không fallback org token. Tắt connector thu hồi token mọi user.
"""

import urllib.parse

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, ToolCallOutcome,
)
from integrations import mcp_gateway
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events
from task_services import connectors as connectors_module
from tests.mcp_support import GOOGLE_TOKEN_ENV, load_google_server, use_directory
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_DEPUTY, DESK_HEAD, KB_RESEARCHER, ORG_B, TRIAGE, api, seed_template, worker_for,
)
from test_connectors import ADMIN_B, attach_tool, chat, child_of, item, run, version
from tests.db_support import org_plan_first, personal_accounts_allowed

GOOGLE = "google-workspace"
PERSONAL = "google-personal"
NO_ROLE_B = "user-b-no-role"


@pytest.fixture(autouse=True)
def _legacy_plan_first(engine):
    """Test của luồng trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt): org chạy `plan_first`."""
    with org_plan_first(engine, ORG_B):
        yield


class PersonalModel:
    """triage-lead giao kb-researcher; kb-researcher gọi `personal_drive_search` khi được gắn tool."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        if c.agent_id == TRIAGE and not c.child_results:
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="personal-drive", target_agent_id=KB_RESEARCHER, allowed_scope_ref="ignored",
                objective="Tìm tài liệu trên Drive cá nhân (tổng hợp)")])
        if c.agent_id == KB_RESEARCHER:
            if not c.tool_results and any(t.tool_id == "personal_drive_search" for t in c.tools):
                return ToolCallOutcome(tool_id="personal_drive_search", args={"query": "máy in", "max_results": 3})
            codes = [result.error.code for result in c.tool_results if result.error]
            return FinalOutcome(summary=f"Đã tìm trên Drive cá nhân ({', '.join(codes) or 'ok'}).")
        return FinalOutcome(summary="Xong.")


@pytest.fixture
def google_server():
    server = load_google_server().start_in_thread(return_url="http://127.0.0.1:5999/connections")
    yield server
    server.stop()


@pytest.fixture
def personal(api, engine, database_url, monkeypatch, tmp_path, google_server, mcp_fixture_server):
    client, headers = api
    use_directory(monkeypatch, tmp_path,
                  {"servicedesk": mcp_fixture_server.url, GOOGLE: google_server.url, PERSONAL: google_server.url},
                  **{PERSONAL: {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True, "allow_write": True}})
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    PersonalModel.contexts = []
    monkeypatch.setattr(runner, "OpenAIModelPort", PersonalModel)
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def my_listing(client, headers, user=DESK_HEAD):
    return client.get("/api/v1/connectors/my", headers=headers(user))


def connect_my_account(client, headers, user=DESK_HEAD, connector_id=PERSONAL):
    """Member bấm Kết nối ở phần cá nhân: authorization URL (subject = user) → trang đồng ý giả → callback."""
    started = client.post(f"/api/v1/connectors/my/{connector_id}/account-link", headers=headers(user))
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    consent = httpx2.get(url)
    allow = urllib.parse.urljoin(url, consent.text.split('href="')[1].split('"')[0].replace("&amp;", "&"))
    return httpx2.get(allow)


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B, audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


# --- Route self-service: member thường dùng được, owner rule S2 (acceptance 3, 4) ---


def test_my_listing_is_self_service_and_personal_only(personal):
    client, headers, _ = personal
    response = my_listing(client, headers, NO_ROLE_B)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["subject"] == NO_ROLE_B
    assert [entry["connector_id"] for entry in body["items"]] == [PERSONAL]
    assert body["items"][0]["account"]["status"] == "not_connected"
    # Không đụng được danh mục quản trị.
    assert client.get("/api/v1/connectors", headers=headers(NO_ROLE_B)).status_code == 403


def test_member_links_and_unlinks_own_account(personal, engine):
    client, headers, _ = personal
    callback = connect_my_account(client, headers, NO_ROLE_B)
    assert callback.status_code == 303 and "oauth=connected" in callback.headers["location"]
    body = my_listing(client, headers, NO_ROLE_B).json()["items"][0]["account"]
    assert body["status"] == "connected" and body["email"]

    # Người khác không link/unlink hộ được (owner rule S2; route luôn trên principal của caller).
    other = my_listing(client, headers, DESK_HEAD).json()["items"][0]["account"]
    assert other["status"] == "not_connected"

    removed = client.delete(f"/api/v1/connectors/my/{PERSONAL}/account", headers=headers(NO_ROLE_B))
    assert removed.status_code == 200, removed.text
    assert removed.json()["revoked"] is True
    assert my_listing(client, headers, NO_ROLE_B).json()["items"][0]["account"]["status"] == "not_connected"
    again = client.delete(f"/api/v1/connectors/my/{PERSONAL}/account", headers=headers(NO_ROLE_B))
    assert again.status_code == 404  # chưa link gì để ngắt


def test_org_listing_shows_linked_count_for_personal_connector(personal):
    client, headers, _ = personal
    assert connect_my_account(client, headers, NO_ROLE_B).status_code == 303
    listing = client.get("/api/v1/connectors", headers=headers(ADMIN_B)).json()
    account = item(listing, PERSONAL)["account"]
    assert account["kind"] == "user" and account["linked_accounts"] == 1
    # Mục org vẫn là account của org.
    assert item(listing, GOOGLE)["account"]["kind"] == "org"


# --- Bật/tắt connector cá nhân (acceptance 2, 7) ---


def test_enable_personal_connector_without_any_linked_account(personal):
    client, headers, _ = personal
    preview = client.get(f"/api/v1/connectors/{PERSONAL}/tools", headers=headers(ADMIN_B))
    assert preview.status_code == 200, preview.text
    data = preview.json()
    # Xem trước chỉ liệt kê họ `personal_*` của mục cá nhân (tool org cùng server thuộc mục google-workspace).
    assert data["tools"] and all(t["remote_tool"].startswith("personal_") for t in data["tools"])
    personal_tools = [t["remote_tool"] for t in data["tools"] if t["bindable"]]
    body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
            "tools": personal_tools[:2]}
    response = client.post(f"/api/v1/connectors/{PERSONAL}/enable", json=body, headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    assert response.json()["enabled"] is True


def test_enable_rejects_family_mismatch(personal):
    client, headers, _ = personal
    from test_connectors import connect_account
    assert connect_account(client, headers).status_code == 303  # org account cần cho nhánh GOOGLE
    for connector_id, tools in ((PERSONAL, ["drive_read"]), (GOOGLE, ["personal_drive_read"])):
        preview = client.get(f"/api/v1/connectors/{connector_id}/tools", headers=headers(ADMIN_B))
        data = preview.json()
        body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
                "tools": tools}
        response = client.post(f"/api/v1/connectors/{connector_id}/enable", json=body, headers=headers(ADMIN_B))
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "connector_family_mismatch"


def test_disable_revokes_every_linked_account(personal, engine):
    client, headers, _ = personal
    data = client.get(f"/api/v1/connectors/{PERSONAL}/tools", headers=headers(ADMIN_B)).json()
    body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
            "tools": ["personal_drive_search"]}
    assert client.post(f"/api/v1/connectors/{PERSONAL}/enable", json=body,
                       headers=headers(ADMIN_B)).status_code == 200
    assert connect_my_account(client, headers, DESK_HEAD).status_code == 303
    assert connect_my_account(client, headers, NO_ROLE_B).status_code == 303
    current = version(client, headers, ADMIN_B)
    before_unlinked = len(audits(engine, "connector.account_unlinked"))
    response = client.post(f"/api/v1/connectors/{PERSONAL}/disable",
                           json={"expected_template_version": current}, headers=headers(ADMIN_B))
    assert response.status_code == 200, response.text
    receipt = response.json()
    # Spec 092 §1: chỉ thu hồi token, không ghi version; binding tool cá nhân giữ nguyên.
    assert (receipt["account_unlinked"], receipt["template_version"], receipt["enabled"], receipt["tool_ids"]) == (
        True, current, True, [])
    assert version(client, headers, ADMIN_B) == current
    unlinked = audits(engine, "connector.account_unlinked")
    # Fake OAuth dùng chung một email demo nên hai dòng audit trùng resource_id; so với trước disable có đúng +2 dòng.
    assert len(unlinked) - before_unlinked == 2
    # Token đã bị xóa khỏi server: link lại được và trạng thái của từng user về not_connected.
    mine = my_listing(client, headers, DESK_HEAD).json()["items"][0]
    assert (mine["account"]["status"], mine["enabled"], mine["tool_ids"]) == (
        "not_connected", True, ["personal_drive_search"])
    # Không còn ai liên kết: không có gì để ngắt → 409.
    again = client.post(f"/api/v1/connectors/{PERSONAL}/disable",
                        json={"expected_template_version": current}, headers=headers(ADMIN_B))
    assert again.status_code == 409, again.text


# --- Run với tool personal: subject = initiator, không fallback (acceptance 3, 5) ---


def _enable_personal_search_and_attach(client, headers):
    data = client.get(f"/api/v1/connectors/{PERSONAL}/tools", headers=headers(ADMIN_B)).json()
    body = {"expected_template_version": data["template_version"], "manifest_digest": data["manifest_digest"],
            "tools": ["personal_drive_search"]}
    enabled = client.post(f"/api/v1/connectors/{PERSONAL}/enable", json=body, headers=headers(ADMIN_B))
    assert enabled.status_code == 200, enabled.text
    attached = attach_tool(client, headers, KB_RESEARCHER, "personal_drive_search", ADMIN_B)
    assert attached.status_code in (200, 201), attached.text


def _run_personal_search(client, headers, worker, user=DESK_HEAD) -> str:
    """Chat → điều tra → child run kb-researcher gọi personal_drive_search; trả summary của child run."""
    conversation_id = chat(client, headers, user=user)
    finished = run(client, headers, worker)
    child_id = child_of(client, headers, finished.run_id)
    child = client.get(f"/api/v1/runs/{child_id}", headers=headers(user)).json()
    assert child["status"] in {"succeeded", "completed"}
    return child.get("result", {}).get("summary", "")


def test_personal_tool_fails_closed_without_linked_requester_account(personal, engine):
    client, headers, worker = personal
    _enable_personal_search_and_attach(client, headers)
    chat(client, headers, user=DESK_HEAD)
    with personal_accounts_allowed(engine, ORG_B, [DESK_HEAD], PERSONAL):  # Spec 164: đã cho phép, chưa kết nối
        processed = run(client, headers, worker)
    assert processed.status == "succeeded", processed  # run không chết
    child_id = child_of(client, headers, processed.run_id)
    (row,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_id]
    assert (row["decision"], row["reason_code"], row["subject_id"]) == ("allow", "tool_error", DESK_HEAD)
    child_context = [c for c in PersonalModel.contexts if c.agent_id == KB_RESEARCHER][-1]
    (failed,) = [result for result in child_context.tool_results if result.error]
    error = failed.error
    # DESK_HEAD chưa link account cá nhân: lỗi có cấu trúc account_not_connected, KHÔNG fallback org token.
    assert error.code == "tool_error" and "account_not_connected" in error.message
    # Spec 092: câu "admin kết nối lại" chỉ dành cho tài khoản của tổ chức.
    assert mcp_gateway.ORG_ACCOUNT_NOTE not in failed.limitations
    # Spec 137: thẻ "Kết nối" cho tài khoản riêng của người yêu cầu.
    assert failed.limitations[:2] == [mcp_gateway.USER_ACCOUNT_NOTE, mcp_gateway.CONNECT_CARD_NOTE]
    items = client.get(f"/api/v1/runs/{processed.run_id}/activity", headers=headers(DESK_HEAD)).json()["items"]
    (step,) = [item for item in items if item["kind"] == "tool_call" and item["run_id"] == child_id]
    assert step["connection_needed"]["account"] == "user" and step["connection_needed"]["reason"] == "not_connected"


def test_personal_tool_runs_with_linked_requester_account(personal, engine):
    client, headers, worker = personal
    _enable_personal_search_and_attach(client, headers)
    # DESK_HEAD tự link tài khoản cá nhân của mình (luồng OAuth giả, subject = principal của họ).
    assert connect_my_account(client, headers, DESK_HEAD).status_code == 303
    chat(client, headers, user=DESK_HEAD)
    with personal_accounts_allowed(engine, ORG_B, [DESK_HEAD], PERSONAL):  # Spec 164: đã cho phép
        processed = run(client, headers, worker)
    assert processed.status == "succeeded", processed
    child_id = child_of(client, headers, processed.run_id)
    (row,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_id]
    assert (row["decision"], row["reason_code"], row["subject_id"]) == ("allow", "ok", DESK_HEAD)
    child_context = [c for c in PersonalModel.contexts if c.agent_id == KB_RESEARCHER][-1]
    (result,) = [result for result in child_context.tool_results if result.status == "ok"]
    # Token cá nhân trả dữ liệu fixture cho requester đã link; evidence cite được.
    assert result.evidence and result.evidence[0].source_ref.provider == "mcp"
