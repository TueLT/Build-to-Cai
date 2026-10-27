"""Chế độ tài khoản của connector (Spec 175 §2, §5) trên PostgreSQL + HTTP thật.

Danh mục test: `google-workspace` có cả `org_oauth` và `user_oauth` (mặc định Của từng người), trỏ server Google fake
trong thread của test; `servicedesk` không có tài khoản. Org `_sample_b` (org gốc), admin `user-b-admin` có
`connector.manage`. Không gọi Google/OpenAI.
"""

import uuid

import pytest
from sqlalchemy import delete, select

from persistence.connector_modes import mode_reader
from persistence.schema import audit_events, org_connector_modes
from task_services import connectors as connectors_module
from tests.mcp_support import GOOGLE_TWO_MODES, load_google_server, use_directory
from test_connectors import ADMIN_B, NO_ROLE_B, connect_account, item
from test_connectors_personal import connect_my_account, my_listing
from test_effect_routing import ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

GOOGLE = "google-workspace"
MODE = f"/api/v1/connectors/{GOOGLE}/account-mode"


@pytest.fixture
def google_server():
    server = load_google_server().start_in_thread(return_url="http://127.0.0.1:5999/connections")
    yield server
    server.stop()


@pytest.fixture
def modes(api, engine, monkeypatch, tmp_path, google_server, mcp_fixture_server):
    client, headers = api
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, GOOGLE: google_server.url},
                  **{GOOGLE: GOOGLE_TWO_MODES})
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    clear = delete(org_connector_modes).where(org_connector_modes.c.org_id == ORG_B)
    with engine.begin() as conn:
        conn.execute(clear)
    yield client, headers
    with engine.begin() as conn:
        conn.execute(clear)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def listing(client, headers, user=ADMIN_B):
    response = client.get("/api/v1/connectors", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()


def put_mode(client, headers, mode, version, *, user=ADMIN_B, key=None, connector=GOOGLE):
    return client.put(f"/api/v1/connectors/{connector}/account-mode",
                      headers=headers(user) | {"Idempotency-Key": key or uuid.uuid4().hex},
                      json={"mode": mode, "expected_version": version})


def mode_audits(engine):
    with engine.connect() as conn:
        return conn.execute(select(audit_events.c.actor_id, audit_events.c.resource_id, audit_events.c.reason_code)
                            .where(audit_events.c.org_id == ORG_B,
                                   audit_events.c.event == "connector.account_mode_changed")
                            .order_by(audit_events.c.created_seq)).all()


def test_default_mode_then_admin_switches_with_version_and_idempotency(modes, engine):
    client, headers = modes
    google = item(listing(client, headers), GOOGLE)
    assert (google["account_modes"], google["account_mode"], google["account_mode_version"]) == (
        ["personal", "shared"], "personal", 0)
    assert google["account_mode_editable"] is True and google["account"]["kind"] == "user"
    assert item(listing(client, headers), "servicedesk")["account_modes"] == []

    key = uuid.uuid4().hex
    changed = put_mode(client, headers, "shared", 0, key=key)
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"connector_id": GOOGLE, "account_mode": "shared", "account_mode_version": 1,
                              "previous_mode": "personal"}
    assert put_mode(client, headers, "shared", 0, key=key).json() == changed.json()  # replay: không ghi lần hai
    assert mode_audits(engine) == [(ADMIN_B, GOOGLE, "personal->shared")]
    google = item(listing(client, headers), GOOGLE)
    assert (google["account_mode"], google["account_mode_version"], google["account"]["kind"]) == ("shared", 1, "org")
    assert mode_reader(engine, ORG_B)(GOOGLE) == "shared"

    stale = put_mode(client, headers, "personal", 0)
    assert stale.status_code == 409, stale.text
    back = put_mode(client, headers, "personal", 1)
    assert back.status_code == 200 and back.json()["account_mode_version"] == 2
    assert mode_audits(engine)[-1] == (ADMIN_B, GOOGLE, "shared->personal")


def test_mode_route_permission_and_validation(modes):
    client, headers = modes
    assert put_mode(client, headers, "shared", 0, user=NO_ROLE_B).status_code == 403
    unsupported = put_mode(client, headers, "shared", 0, connector="servicedesk")
    assert (unsupported.status_code, unsupported.json()["code"]) == (422, "account_mode_unsupported")
    assert put_mode(client, headers, "shared", 0, connector="khong-co").status_code == 404
    assert client.put(MODE, headers=headers(ADMIN_B) | {"Idempotency-Key": uuid.uuid4().hex},
                      json={"mode": "everyone", "expected_version": 0}).status_code == 422


def test_only_the_root_org_changes_the_mode(modes, monkeypatch):
    """Spec 175 §2: chế độ ở org gốc (cùng chỗ với tài khoản); space chỉ đọc, đổi → 403 `account_mode_root_only`."""
    client, headers = modes
    monkeypatch.setattr(connectors_module.ConnectorServices, "_connection_org", lambda self, org_id: "org-root-other")
    assert item(listing(client, headers), GOOGLE)["account_mode_editable"] is False
    refused = put_mode(client, headers, "shared", 0)
    assert refused.status_code == 403 and "account_mode_root_only" in refused.text


def test_enable_needs_the_org_account_only_in_shared_mode(modes):
    """Spec 175 §5: Của từng người không cần tài khoản của tổ chức để bật tool; Dùng chung vẫn cần như Spec 018."""
    client, headers = modes
    preview = client.get(f"/api/v1/connectors/{GOOGLE}/tools", headers=headers(ADMIN_B)).json()
    assert "drive_search" in [tool["remote_tool"] for tool in preview["tools"]]
    assert not [tool for tool in preview["tools"] if tool["remote_tool"].startswith("personal_")]
    body = {"expected_template_version": preview["template_version"], "manifest_digest": preview["manifest_digest"],
            "tools": ["drive_search"]}
    assert put_mode(client, headers, "shared", 0).status_code == 200
    refused = client.post(f"/api/v1/connectors/{GOOGLE}/enable", headers=headers(ADMIN_B), json=body)
    assert refused.status_code == 409 and refused.json()["code"] == "connector_account_not_connected"
    assert put_mode(client, headers, "personal", 1).status_code == 200
    enabled = client.post(f"/api/v1/connectors/{GOOGLE}/enable", headers=headers(ADMIN_B), json=body)
    assert enabled.status_code == 200, enabled.text
    google = item(listing(client, headers), GOOGLE)
    assert google["enabled"] and [tool["tool_id"] for tool in google["tools"]] == ["drive_search"]


def test_my_connectors_follow_the_mode(modes):
    """Spec 175 §5: `/connectors/my` liệt kê mục ở chế độ Của từng người; Dùng chung chỉ còn khi người đó có tài khoản
    riêng cũ (để ngắt), kèm `account_mode`."""
    client, headers = modes
    mine = my_listing(client, headers).json()["items"]
    assert [(entry["connector_id"], entry["account_mode"]) for entry in mine] == [(GOOGLE, "personal")]
    assert connect_my_account(client, headers, connector_id=GOOGLE).status_code == 303
    assert put_mode(client, headers, "shared", 0).status_code == 200
    mine = my_listing(client, headers).json()["items"]
    assert [(entry["connector_id"], entry["account_mode"], entry["account"]["status"]) for entry in mine] == [
        (GOOGLE, "shared", "connected")]
    assert my_listing(client, headers, NO_ROLE_B).json()["items"] == []  # chưa có tài khoản riêng: không còn gì để làm
    # Đổi chế độ không ngắt tài khoản nào.
    assert put_mode(client, headers, "personal", 1).status_code == 200
    mine = my_listing(client, headers).json()["items"]
    assert mine[0]["account"]["status"] == "connected"


def test_org_account_stays_listed_in_personal_mode(modes):
    """Ở chế độ Của từng người tài khoản của tổ chức còn kết nối vẫn hiện (để admin ngắt), kèm số người đã kết nối."""
    client, headers = modes
    assert connect_account(client, headers).status_code == 303
    assert connect_my_account(client, headers, connector_id=GOOGLE).status_code == 303
    account = item(listing(client, headers), GOOGLE)["account"]
    assert account["kind"] == "user" and account["linked_accounts"] == 1
    assert account["status"] == "connected" and len(account["accounts"]) == 1
