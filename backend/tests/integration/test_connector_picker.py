"""Chọn file cho cAI bằng Google Picker (Spec 131 §5) trên PostgreSQL + HTTP: route lấy link trang chọn file của tài
khoản org (`connector.manage`) và của tài khoản cá nhân (`/my`, chính người dùng), mục đã chọn thành tài sản, audit
`connector.picker_opened`, mục danh mục không khai `picker` bị từ chối.

Server Google chạy chế độ fake trong thread của test (Google giả, trang Picker giả, không gọi mạng ngoài).
"""

import urllib.parse

import httpx2
import pytest
from sqlalchemy import select

from persistence.schema import audit_events
from task_services import connectors as connectors_module
from tests.mcp_support import GOOGLE_ENTRY, GOOGLE_TOKEN_ENV, load_google_server, use_directory
from test_effect_routing import DESK_HEAD, ORG_B, api, seed_template  # noqa: F401  (fixture `api`)

ADMIN_B = "user-b-admin"
GOOGLE = "google-workspace"
PERSONAL = "google-personal"
BASE = "/api/v1/connectors"
DOC = "fake-doc-quy-trinh-may-in"
GSM = "fake-folder-gsm"


@pytest.fixture
def google(api, engine, monkeypatch, tmp_path, mcp_fixture_server):
    client, headers = api
    server = load_google_server().start_in_thread(return_url="http://127.0.0.1:5999/connections")
    entries = {GOOGLE: GOOGLE_ENTRY | {"picker": True},
               PERSONAL: {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True, "allow_write": True,
                          "picker": True},
               "google-no-picker": GOOGLE_ENTRY}
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, GOOGLE: server.url,
                                          PERSONAL: server.url, "google-no-picker": server.url}, **entries)
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)
    yield client, headers, server
    connectors_module.DEFAULT_PROBE.clear()
    server.stop()


def sign_in(url):
    consent = httpx2.get(url)
    allow = urllib.parse.urljoin(url, consent.text.split('href="')[1].split('"')[0].replace("&amp;", "&"))
    back = httpx2.get(allow)
    assert back.status_code == 303 and "oauth=connected" in back.headers["location"], back.text


def pick(picker_url, ids):
    """Trình duyệt trên trang Picker giả: đánh dấu mục rồi bấm Chọn → server chuyển về trang Kết nối."""
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(picker_url).query)["state"][0]
    page = httpx2.get(picker_url)
    assert page.status_code == 200 and all(f'value="{item}"' in page.text for item in ids)
    origin = f"{urllib.parse.urlsplit(picker_url).scheme}://{urllib.parse.urlsplit(picker_url).netloc}"
    back = httpx2.post(f"{origin}/oauth/google/picker/picked",
                       content=urllib.parse.urlencode([("state", state)] + [("item", item) for item in ids]),
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert back.status_code == 303, back.text
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(back.headers["location"]).query))


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B, audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def test_admin_picks_drive_files_for_the_org_account(google, engine):
    client, headers, _ = google
    admin = headers(ADMIN_B)
    listing = {item["connector_id"]: item for item in client.get(BASE, headers=admin).json()["items"]}
    assert (listing[GOOGLE]["picker"], listing["google-no-picker"]["picker"], listing["servicedesk"]["picker"]) == (
        True, False, False)
    sign_in(client.post(f"{BASE}/{GOOGLE}/account-link", headers=admin).json()["authorization_url"])
    account = client.get(f"{BASE}/{GOOGLE}/accounts", headers=admin).json()["accounts"][0]["account_id"]
    path = f"{BASE}/{GOOGLE}/accounts/{account}/picker-link"
    assert client.post(path, headers=headers(DESK_HEAD)).status_code == 403
    link = client.post(path, headers=admin)
    assert link.status_code == 200, link.text
    body = link.json()
    assert (body["connector_id"], body["account_id"], body["expires_in"]) == (GOOGLE, account, 600)
    assert "/oauth/google/picker?state=" in body["picker_url"]
    back = pick(body["picker_url"], [DOC, GSM])
    assert (back["connector"], back["picker"], back["count"], back["account"]) == (GOOGLE, "picked", "2", account)
    assets = client.get(f"{BASE}/{GOOGLE}/assets", params={"account_id": account}, headers=admin).json()["assets"]
    assert [(item["id"], item["kind"], item.get("status")) for item in assets] == [
        (DOC, "drive_file", None), (GSM, "drive_folder", "listed")]
    audit = audits(engine, "connector.picker_opened")[-1]
    assert (audit["actor_id"], audit["resource_id"], audit["reason_code"], audit["decision"]) == (
        ADMIN_B, account, GOOGLE, "allow")


def test_picker_errors_unknown_account_and_entry_without_picker(google):
    client, headers, server = google
    admin = headers(ADMIN_B)
    missing = client.post(f"{BASE}/{GOOGLE}/accounts/{'a' * 16}/picker-link", headers=admin)
    assert missing.status_code == 404, missing.text
    sign_in(client.post(f"{BASE}/{GOOGLE}/account-link", headers=admin).json()["authorization_url"])
    account = client.get(f"{BASE}/{GOOGLE}/accounts", headers=admin).json()["accounts"][0]["account_id"]
    unsupported = client.post(f"{BASE}/google-no-picker/accounts/{account}/picker-link", headers=admin)
    assert (unsupported.status_code, unsupported.json()["code"]) == (422, "connector_picker_unsupported")
    server.workspace.revoke_all()
    client.get(f"{BASE}/{GOOGLE}/assets", params={"account_id": account}, headers=admin)  # Google trả invalid_grant
    reauth = client.post(f"{BASE}/{GOOGLE}/accounts/{account}/picker-link", headers=admin)
    assert (reauth.status_code, reauth.json()["code"]) == (409, "connector_account_not_connected")


def test_member_picks_files_for_own_personal_account(google, engine):
    client, headers, _ = google
    member = headers(DESK_HEAD)
    listing = client.get(f"{BASE}/my", headers=member).json()["items"]
    assert [(item["connector_id"], item["picker"]) for item in listing] == [(PERSONAL, True)]
    sign_in(client.post(f"{BASE}/my/{PERSONAL}/account-link", headers=member).json()["authorization_url"])
    account = client.get(f"{BASE}/my/{PERSONAL}/accounts", headers=member).json()["accounts"][0]["account_id"]
    assert client.get(f"{BASE}/my/{PERSONAL}/assets", headers=member).json()["assets"] == []
    link = client.post(f"{BASE}/my/{PERSONAL}/accounts/{account}/picker-link", headers=member)
    assert link.status_code == 200, link.text
    assert pick(link.json()["picker_url"], [DOC])["connector"] == PERSONAL
    mine = client.get(f"{BASE}/my/{PERSONAL}/assets", params={"account_id": account}, headers=member).json()
    assert (mine["account_id"], [item["id"] for item in mine["assets"]]) == (account, [DOC])
    # Người khác không xem được tài sản cá nhân này: route luôn trên principal của caller.
    other = client.get(f"{BASE}/my/{PERSONAL}/assets", headers=headers(ADMIN_B))
    assert (other.status_code, other.json()["code"]) == (409, "connector_account_not_connected")
    assert client.post(f"{BASE}/my/{GOOGLE}/accounts/{account}/picker-link", headers=member).status_code == 422
    audit = audits(engine, "connector.picker_opened")[-1]
    assert (audit["actor_id"], audit["resource_id"], audit["reason_code"]) == (DESK_HEAD, account, PERSONAL)
