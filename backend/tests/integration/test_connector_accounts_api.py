"""Trang "Kết nối" với connector nhiều tài khoản (Spec 130 §9.2) trên PostgreSQL + HTTP: route tài khoản org (admin) và
tài khoản cá nhân (`/my`, chính người dùng), mặc định, ngắt một tài khoản, tài sản, audit.

Server là connector đồ chơi "Sổ ghi chú" dựng bằng `tools/connector_kit` (simulator, OAuth giả, không gọi mạng ngoài)
chạy trong thread của test; danh mục của test khai `notes` (org_oauth) và `notes-personal` (user_oauth) cùng origin.
"""

import json

import httpx2
import pytest
from sqlalchemy import select

from persistence.schema import audit_events
from tests.connector_support import consent_links
from tests.mcp_support import use_directory
from tests.notes_connector import NotesApi, build
from test_effect_routing import DESK_DEPUTY, DESK_HEAD, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

ADMIN_B = "user-b-admin"
TOKEN_ENV = "CAI_NOTES_MCP_TOKEN"
BASE = "/api/v1/connectors"


@pytest.fixture
def notes(api, engine, monkeypatch, tmp_path, mcp_fixture_server):
    client, headers = api
    running, _, _ = build(NotesApi())
    monkeypatch.setenv(TOKEN_ENV, running.token)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, "notes": running.url,
                                          "notes-personal": running.url},
                  notes={"auth_ref": f"env:{TOKEN_ENV}", "org_oauth": True, "allow_write": True},
                  **{"notes-personal": {"auth_ref": f"env:{TOKEN_ENV}", "user_oauth": True}})
    seed_template(engine, "_sample_b", ORG_B)
    yield client, headers, running
    running.stop()


def sign_in(running, authorization_url: str, identity: str | None = None) -> dict[str, str]:
    """Trình duyệt: màn đồng ý giả của server → chọn danh tính → callback; trả query của trang Kết nối."""
    allows = [(text, href) for text, href in consent_links(running, authorization_url) if text.startswith("Cho phép")]
    href = next(href for text, href in allows if identity is None or identity in text)
    back = httpx2.get(running.origin + href, follow_redirects=False)
    assert back.status_code == 303, back.text
    return dict(httpx2.URL(back.headers["location"]).params)


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B, audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def test_org_accounts_default_assets_reconnect_and_unlink_one(notes, engine):
    client, headers, running = notes
    admin = headers(ADMIN_B)
    for path in ("notes/accounts", "notes/assets"):
        assert client.get(f"{BASE}/{path}", headers=headers(DESK_HEAD)).status_code == 403
    assert client.get(f"{BASE}/notes/accounts", headers=admin).json() == {"connector_id": "notes", "accounts": [],
                                                                          "health": None}
    # Thêm hai tài khoản (body rỗng = thêm tài khoản mới).
    for identity in ("chu-shop@", "marketing@"):
        link = client.post(f"{BASE}/notes/account-link", headers=admin)
        assert link.status_code == 200, link.text
        assert sign_in(running, link.json()["authorization_url"], identity)["oauth"] == "connected"
    view = client.get(f"{BASE}/notes/accounts", headers=admin).json()
    first, second = view["accounts"]
    assert (first["label"], first["default"], first["health"], first["status"]) == (
        "chu-shop@example.test", True, "ok", "connected")
    assert (second["label"], second["default"]) == ("marketing@example.test", False)
    assert view["health"] == "ok" and first["connected_at"] and first["legacy"] is False
    # Danh sách trang Kết nối có tài khoản và sức khỏe gộp; email = nhãn của tài khoản mặc định.
    listing = client.get(BASE, headers=admin).json()
    account = next(entry for entry in listing["items"] if entry["connector_id"] == "notes")["account"]
    assert (account["status"], account["email"], account["health"], len(account["accounts"])) == (
        "connected", "chu-shop@example.test", "ok", 2)

    # Đổi mặc định: audit `connector.account_default`.
    flipped = client.post(f"{BASE}/notes/accounts/{second['account_id']}/default", headers=admin)
    assert flipped.status_code == 200, flipped.text
    assert [item["default"] for item in flipped.json()["accounts"]] == [False, True]
    (audit,) = audits(engine, "connector.account_default")[-1:]
    assert (audit["actor_id"], audit["resource_id"], audit["reason_code"]) == (ADMIN_B, second["account_id"], "notes")
    assert client.post(f"{BASE}/notes/accounts/{'0' * 16}/default", headers=admin).status_code == 404
    assert client.post(f"{BASE}/notes/accounts/NOT-AN-ID/default", headers=admin).status_code == 422

    # Tài sản: theo tài khoản (mặc định nếu không truyền) và loại.
    assets = client.get(f"{BASE}/notes/assets", headers=admin, params={"account_id": first["account_id"],
                                                                         "kind": "notebook"})
    assert assets.status_code == 200, assets.text
    assert assets.json() == {"connector_id": "notes", "account_id": first["account_id"], "assets": [
        {"id": "nb-1", "name": "Cửa hàng chính", "kind": "notebook", "currency": "VND", "timezone": None,
         "status": None, "url": None, "monthly_cap": None}]}
    assert client.get(f"{BASE}/notes/assets", headers=admin).json()["account_id"] == second["account_id"]
    # Connector không có danh sách tài sản (servicedesk không có luồng tài khoản) → 422.
    assert client.get(f"{BASE}/servicedesk/assets", headers=admin).status_code == 422

    # Kết nối lại đúng tài khoản: server từ chối danh tính khác, tài khoản cũ giữ nguyên.
    again = client.post(f"{BASE}/notes/account-link", headers=admin, json={"account_id": first["account_id"]})
    assert again.status_code == 200
    assert sign_in(running, again.json()["authorization_url"], "marketing@")["reason"] == "account_mismatch"
    missing = client.post(f"{BASE}/notes/account-link", headers=admin, json={"account_id": "f" * 16})
    assert missing.status_code == 404

    # Ngắt một tài khoản: thu hồi ở nhà cung cấp, tài khoản còn lại thành mặc định; audit không chứa nhãn hay token.
    removed = client.delete(f"{BASE}/notes/accounts/{second['account_id']}", headers=admin)
    assert removed.status_code == 200, removed.text
    assert removed.json()["revoked"] is True
    assert [(item["label"], item["default"]) for item in removed.json()["accounts"]] == [("chu-shop@example.test", True)]
    (unlinked,) = audits(engine, "connector.account_unlinked")[-1:]
    assert (unlinked["resource_id"], unlinked["reason_code"]) == (second["account_id"], "revoked")
    assert "marketing@example.test" not in json.dumps(dict(unlinked), default=str)
    assert client.delete(f"{BASE}/notes/accounts/{second['account_id']}", headers=admin).status_code == 404
    assert client.delete(f"{BASE}/notes/accounts/{first['account_id']}", headers=headers(DESK_HEAD)).status_code == 403


def test_personal_accounts_are_per_user(notes, engine):
    client, headers, running = notes
    me, other = headers(DESK_HEAD), headers(DESK_DEPUTY)
    # Route cá nhân chỉ cho mục user_oauth; mục org_oauth trả 422.
    assert client.get(f"{BASE}/my/notes/accounts", headers=me).status_code == 422
    link = client.post(f"{BASE}/my/notes-personal/account-link", headers=me)
    assert link.status_code == 200, link.text
    assert sign_in(running, link.json()["authorization_url"])["oauth"] == "connected"
    (mine,) = client.get(f"{BASE}/my/notes-personal/accounts", headers=me).json()["accounts"]
    assert mine["label"] == "chu-shop@example.test" and mine["default"]
    assert client.get(f"{BASE}/my/notes-personal/accounts", headers=other).json()["accounts"] == []
    # Người khác không ngắt được tài khoản của tôi (server chỉ thấy tài khoản của subject đó).
    assert client.delete(f"{BASE}/my/notes-personal/accounts/{mine['account_id']}", headers=other).status_code == 404
    listing = client.get(f"{BASE}/my", headers=me).json()
    account = next(entry for entry in listing["items"] if entry["connector_id"] == "notes-personal")["account"]
    assert (account["kind"], account["status"], account["health"]) == ("user", "connected", "ok")

    gone = client.delete(f"{BASE}/my/notes-personal/accounts/{mine['account_id']}", headers=me)
    assert gone.status_code == 200 and gone.json()["accounts"] == [] and gone.json()["revoked"] is True
    (unlinked,) = audits(engine, "connector.account_unlinked")[-1:]
    assert unlinked["actor_id"] == DESK_HEAD
