"""Kết nối Google Calendar ngay khi đăng nhập Google, bằng **cùng** tài khoản (Spec 057, sửa 06/10/2026) trên
PostgreSQL + HTTP + MCP server Google chế độ fake.

Org `_sample_b` có tool lịch cá nhân (`personal_calendar_*`, mục danh mục `google-personal`, `user_oauth`) — tên trung
tính, không phải Template GSM. Đăng nhập Google giả (`tests.signin_support`) → người chưa kết nối Calendar được chuyển
thẳng tới màn đồng ý (fake) có `login_hint` = email vừa đăng nhập → quay về `/api/v1/auth/google/calendar-return` →
`next?calendar=connected|skipped|error`. Chọn tài khoản khác → server không lưu token, `reason=account_mismatch`. Đã kết
nối / connector chưa bật / MCP không phản hồi → về thẳng `next`. Nút Kết nối ở trang Kết nối cũng gửi email yêu cầu.
Email `*.example.test`; không gọi Google.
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


def back_into_cai(client, mcp_redirect) -> str:
    """MCP server đưa trình duyệt về origin của trang trả về + return_path (proxy của web → API cAI)."""
    assert mcp_redirect.status_code == 303
    location = mcp_redirect.headers["location"]
    assert location.startswith(f"{RETURN_ORIGIN}/api/v1/auth/google/calendar-return?")
    landed = client.get(location[len(RETURN_ORIGIN):], follow_redirects=False)
    assert landed.status_code == 302
    return landed.headers["location"]


def personal_status(server) -> dict:
    return server.manager.status(ORG_B, DESK_HEAD)


def linked_audits(engine) -> list:
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG_B,
                                                       audit_events.c.event == "connector.account_linked")
                            .order_by(audit_events.c.created_seq)).mappings().all()


def test_signin_chains_to_calendar_consent_for_same_account_then_lands_at_next(chain, engine):
    client, google, server = chain
    before = len(linked_audits(engine))
    done = sign_in(client, google, email="Desk-Head.Chain@example.test")
    assert done.status_code == 302 and SESSION_COOKIE in cookies(done)  # đăng nhập xong, phiên đã có
    location = done.headers["location"]
    assert location.startswith(f"{server.origin}/oauth/fake-consent?")
    assert dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))["login_hint"] == EMAIL
    # Bắt đầu kết nối được audit như nút Kết nối (identity.link trên chính mình).
    audit = linked_audits(engine)[before:]
    assert [(row["actor_id"], row["resource_id"], row["reason_code"]) for row in audit] == [
        (DESK_HEAD, DESK_HEAD, "google-personal")]
    allow, _deny, _other = consent_links(location)
    assert back_into_cai(client, httpx2.get(allow)) == "/conversations?calendar=connected&connector=google-personal"
    assert (personal_status(server)["status"], personal_status(server)["email"]) == ("connected", EMAIL)
    # Đã kết nối → lần đăng nhập sau về thẳng `next`.
    again = sign_in(client, google)
    assert again.headers["location"] == "/conversations" and SESSION_COOKIE in cookies(again)
    # Hết hạn / bị thu hồi (reauth_required) → mời kết nối lại.
    server.workspace.revoke_all()
    with pytest.raises(google_module.BackendError) as revoked:
        server.workspace.backend_for(ORG_B, DESK_HEAD)  # lời gọi tool kế tiếp: làm mới token → invalid_grant
    assert revoked.value.code == "account_reauth_required"
    server.workspace.restore_all()
    assert personal_status(server)["status"] == "reauth_required"
    assert sign_in(client, google).headers["location"].startswith(f"{server.origin}/oauth/fake-consent?")


def test_cancel_lets_user_in_and_next_signin_offers_again(chain):
    client, google, server = chain
    done = sign_in(client, google, next_path="/tasks?tab=all")
    _allow, deny, _other = consent_links(done.headers["location"])
    assert back_into_cai(client, httpx2.get(deny)) == "/tasks?tab=all&calendar=skipped&connector=google-personal"
    assert personal_status(server)["status"] == "not_connected"
    # Phiên vẫn dùng được (người dùng đã vào cAI).
    assert client.get("/api/v1/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={cookies(done)[SESSION_COOKIE]}"}
                      ).json()["principal_id"] == DESK_HEAD
    assert sign_in(client, google).headers["location"].startswith(f"{server.origin}/oauth/fake-consent?")


def test_other_google_account_is_refused_and_not_stored(chain):
    client, google, server = chain
    done = sign_in(client, google)
    _allow, _deny, other = consent_links(done.headers["location"])
    assert back_into_cai(client, httpx2.get(other)) == \
        "/conversations?calendar=error&connector=google-personal&reason=account_mismatch"
    assert personal_status(server)["status"] == "not_connected"
    assert len(server.workspace.sim.revoked_tokens) == 1  # token của tài khoản khác bị thu hồi ngay


def test_no_chain_when_connector_not_enabled_or_mcp_down(chain, engine, tmp_path, monkeypatch, mcp_fixture_server):
    client, google, server = chain
    seed_org(engine, tmp_path, personal_tools=False)  # org chưa bật google-personal
    plain = sign_in(client, google)
    assert plain.headers["location"] == "/conversations" and SESSION_COOKIE in cookies(plain)
    seed_org(engine, tmp_path, personal_tools=True)
    server.stop()  # MCP server không phản hồi → đăng nhập vẫn xong, về `next`
    down = sign_in(client, google)
    assert down.headers["location"] == "/conversations" and SESSION_COOKIE in cookies(down)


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
