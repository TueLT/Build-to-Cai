"""Đăng nhập Google chỉ đăng nhập; kết nối Google cá nhân là bước riêng (Spec 174) trên PostgreSQL + HTTP + MCP server
Google chế độ fake.

Org `_sample_b` có tool lịch cá nhân (`personal_calendar_*`, mục danh mục `google-personal`, `user_oauth`). Đăng nhập
Google giả (`tests.signin_support`) → về thẳng `next` dù người này chưa kết nối, không qua màn đồng ý, không audit bắt đầu
kết nối; route cũ `/api/v1/auth/google/calendar-return` không còn (404). Nút Kết nối ở trang Kết nối gửi email đã liên kết
làm `login_hint` (luật cùng tài khoản giữ nguyên). Email `*.example.test`; không gọi Google.
"""

import urllib.parse
import uuid

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select

from api.main import create_app
from persistence.schema import audit_events, google_identities, template_current, user_sessions
from task_services import connectors as connectors_module
from task_services.auth import SESSION_COOKIE, STATE_COOKIE
from task_services.platform import PlatformServices
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from test_effect_routing import DESK_HEAD, ORG_B, PEOPLE, seed_template
from test_meeting_flow import PERSONAL, meeting_template
from test_template_platform import CONFIG
from tests.mcp_support import load_google_server, use_directory
from tests.signin_support import SIGNIN_ENV, FakeGoogle

google_module = load_google_server()
EMAIL = "desk-head.chain@example.test"
RETURN_ORIGIN = "http://127.0.0.1:5999"
START = "/api/v1/auth/google/start"
CALLBACK = "/api/v1/auth/google/callback"


@pytest.fixture
def mcp_google():
    running = google_module.start_in_thread(return_url=f"{RETURN_ORIGIN}/connections")
    yield running
    running.stop()


def seed_org(engine, tmp_path, *, personal_tools: bool) -> None:
    if not personal_tools:
        seed_template(engine, "_sample_b", ORG_B)
        return
    template = meeting_template(tmp_path / uuid.uuid4().hex)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG_B)).first()
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=seeded is not None)


@pytest.fixture
def chain(engine, monkeypatch, tmp_path, mcp_google, mcp_fixture_server):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", raising=False)
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url, "google-workspace": mcp_google.url,
                                          "google-personal": mcp_google.url}, **{"google-personal": PERSONAL})
    connectors_module.DEFAULT_PROBE.clear()
    seed_org(engine, tmp_path, personal_tools=True)
    with engine.begin() as conn:
        conn.execute(delete(user_sessions).where(user_sessions.c.org_id == ORG_B))
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG_B))
        conn.execute(insert(google_identities).values(org_id=ORG_B, principal_id=DESK_HEAD, email=EMAIL,
                                                      updated_by="test"))
    google = FakeGoogle()
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    app.state.google_signin_client = google.client()
    with TestClient(app) as client:
        yield client, google, mcp_google
    with engine.begin() as conn:
        conn.execute(delete(user_sessions).where(user_sessions.c.org_id == ORG_B))
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG_B))
    connectors_module.DEFAULT_PROBE.clear()
    seed_template(engine, "_sample_b", ORG_B)


def cookies(response) -> dict[str, str]:
    found = {}
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        found[name] = rest.split(";", 1)[0]
    return found


def sign_in(client, google, *, email=EMAIL, next_path="/conversations"):
    started = client.get(START, params={"next": next_path}, follow_redirects=False)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.headers["location"]).query))
    code = f"code-{uuid.uuid4().hex}"
    google.codes[code] = google.id_token(sub="google-sub-desk-head", email=email, nonce=query["nonce"])
    return client.get(CALLBACK, params={"state": query["state"], "code": code}, follow_redirects=False,
                      headers={"Cookie": f"{STATE_COOKIE}={cookies(started)[STATE_COOKIE]}"})


def consent_links(url: str) -> tuple[str, str, str]:
    """Màn đồng ý giả của server Google (connector kit): (Cho phép bằng tài khoản login_hint, Từ chối, Cho phép bằng
    tài khoản khác). Tài khoản theo login_hint đứng đầu danh sách, như Google chọn sẵn."""
    page = httpx2.get(url)
    assert page.status_code == 200, page.text
    links = []
    for part in page.text.split('<a href="')[1:]:
        href, _, rest = part.partition('">')
        links.append((rest.split("</a>")[0], urllib.parse.urljoin(url, href.replace("&amp;", "&"))))
    allows = [href for label, href in links if label.startswith("Cho phép bằng ")]
    (deny,) = [href for label, href in links if label == "Từ chối"]
    return allows[0], deny, allows[1]


def personal_status(server) -> dict:
    return server.manager.status(ORG_B, DESK_HEAD)


def linked_audits(engine) -> list:
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B,
                                                       audit_events.c.event == "connector.account_linked")
                            .order_by(audit_events.c.created_seq)).mappings().all()


def test_signin_lands_at_next_without_connector_consent(chain, engine):
    """Spec 174 tiêu chí 1: org đã bật Google cá nhân, người chưa kết nối → đăng nhập về đúng `next`."""
    client, google, server = chain
    before = len(linked_audits(engine))
    done = sign_in(client, google, email="Desk-Head.Chain@example.test", next_path="/tasks?tab=all")
    assert done.status_code == 302 and SESSION_COOKIE in cookies(done)
    assert done.headers["location"] == "/tasks?tab=all"
    assert linked_audits(engine)[before:] == []
    assert personal_status(server)["status"] == "not_connected"
    session = {"Cookie": f"{SESSION_COOKIE}={cookies(done)[SESSION_COOKIE]}"}
    accounts = client.get("/api/v1/connectors/my", headers=session)
    assert accounts.status_code == 200, accounts.text
    personal = next(item for item in accounts.json()["items"] if item["connector_id"] == "google-personal")
    assert personal["enabled"] and personal["account"]["status"] == "not_connected"


def test_calendar_return_route_is_gone(chain):
    client, _google, _server = chain
    gone = client.get("/api/v1/auth/google/calendar-return", params={"next": "/", "oauth": "connected"},
                      follow_redirects=False)
    assert gone.status_code == 404


def test_connections_page_link_sends_expected_email_only_for_linked_people(chain, engine):
    client, _google, server = chain
    headers = {"X-Dev-User": DESK_HEAD}
    listing = client.get("/api/v1/connectors/my", headers=headers)
    assert listing.status_code == 200, listing.text
    assert listing.json()["expected_email"] == EMAIL
    started = client.post("/api/v1/connectors/my/google-personal/account-link", headers=headers)
    assert started.status_code == 200, started.text
    url = started.json()["authorization_url"]
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["login_hint"] == EMAIL
    # Trang Kết nối: không có return_path → về trang Kết nối như cũ, chọn tài khoản khác → account_mismatch.
    _allow, _deny, other = consent_links(url)
    refused = httpx2.get(other)
    assert refused.headers["location"] == (f"{RETURN_ORIGIN}/connections?connector=google-personal&oauth=error"
                                           "&reason=account_mismatch")
    # Người chưa liên kết tài khoản Google (người mẫu): như trước, không login_hint.
    with engine.begin() as conn:
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG_B))
    assert client.get("/api/v1/connectors/my", headers=headers).json()["expected_email"] is None
    plain = client.post("/api/v1/connectors/my/google-personal/account-link", headers=headers).json()
    assert "login_hint" not in plain["authorization_url"]
    allow = consent_links(plain["authorization_url"])[0]
    assert "oauth=connected&account=" in httpx2.get(allow).headers["location"]
    assert personal_status(server)["email"] == google_module.FAKE_ACCOUNT_EMAIL
