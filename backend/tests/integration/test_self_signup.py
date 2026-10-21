"""Tự đăng ký org cho admin mới, giới hạn mỗi ngày (Spec 098) trên PostgreSQL + HTTP thật.

Google giả (`tests.signin_support`), MCP server Google chế độ fake cho tool `personal_drive_*` của Template khởi đầu (danh
mục test có mục `google-personal`), email `*.example.test`. Luồng: tài khoản Google chưa liên kết đăng nhập → cookie
`cai_signup` + `/signup` → `GET /auth/signup` → `POST /auth/signup/orgs` → org gốc mới từ Template khởi đầu, người này là
`org-admin`, email + `sub` đã liên kết, có phiên. Giới hạn đếm org `created_by = 'self-signup'` từ đầu ngày giờ Việt Nam;
mỗi test đẩy org tự đăng ký của test trước về hôm qua để đếm độc lập. Không gọi model/network thật.
"""

import time
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from api.main import create_app
from persistence.schema import (
    audit_events, google_identities, orgs, principals, role_memberships, template_current, template_defs,
)
from task_services.auth import SESSION_COOKIE, SIGNUP_COOKIE, issue_signup_ticket
from task_services.platform import PlatformServices
from task_services.signup import SignupLimitReached, SignupServices
from template import cli
from template.repository import policy_repository
from tests.fleet_support import PERSONAL_ENTRY, PERSONAL_ID
from tests.mcp_support import use_directory
from tests.signin_support import SESSION_SECRET, SIGNIN_ENV, FakeGoogle
from test_google_sign_in import cookies, session, sign_in
from test_template_platform import CONFIG
from persistence.tenancy import in_current_scope

SIGNUP = "/api/v1/auth/signup"
CREATE = "/api/v1/auth/signup/orgs"


def age_self_signups(engine):
    """Org tự đăng ký của test trước sang hôm qua (giờ Việt Nam): suất hôm nay bắt đầu lại từ 0."""
    with engine.begin() as conn:
        conn.execute(text("UPDATE orgs SET created_at = created_at - interval '2 days' WHERE created_by = 'self-signup'"))


@pytest.fixture
def signup(engine, database_url, monkeypatch, tmp_path, google_fake_server):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", raising=False)
    monkeypatch.delenv("CAI_SIGNUP_DAILY_LIMIT", raising=False)
    use_directory(monkeypatch, tmp_path, {"google-workspace": google_fake_server.url, PERSONAL_ID: google_fake_server.url},
                  **{PERSONAL_ID: PERSONAL_ENTRY})
    age_self_signups(engine)
    google = FakeGoogle()
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    app.state.google_signin_client = google.client()
    with TestClient(app) as client:
        yield client, google, app.state.services


def unique(prefix):
    tag = uuid.uuid4().hex[:8]
    return f"sub-{prefix}-{tag}", f"{prefix}.{tag}@example.test"


def ticket(sub, email, *, name="Người Mới", secret=SESSION_SECRET, now=None):
    return issue_signup_ticket(secret, sub=sub, email=email, name=name, now=time.time() if now is None else now)


def with_ticket(token):
    return {"Cookie": f"{SIGNUP_COOKIE}={token}", "Idempotency-Key": uuid.uuid4().hex}


def create(client, token, org_name="Tổ chức thử", display_name="Admin thử"):
    return client.post(CREATE, json={"org_name": org_name, "display_name": display_name}, headers=with_ticket(token))


def audits(engine, event, org_id=None):
    query = select(audit_events).where(audit_events.c.event == event)
    if org_id is not None:
        query = query.where(audit_events.c.org_id == org_id)
    with engine.connect() as conn:
        return conn.execute(query.order_by(audit_events.c.created_seq)).mappings().all()


def test_unknown_google_account_creates_its_own_org(signup, engine):
    client, google, _ = signup
    sub, email = unique("founder")
    started = sign_in(client, google, sub=sub, email=email.upper(), name="Nguyễn Văn Lập")
    assert started.headers["location"] == "/signup"
    set_cookies = cookies(started)
    assert SESSION_COOKIE not in set_cookies
    header = next(h for h in started.headers.get_list("set-cookie") if h.startswith(f"{SIGNUP_COOKIE}="))
    assert "Path=/api/v1/auth/signup" in header and "HttpOnly" in header and "Max-Age=1800" in header
    token = set_cookies[SIGNUP_COOKIE]

    view = client.get(SIGNUP, headers=with_ticket(token)).json()
    templates = view.pop("templates")
    assert view == {"email": email, "display_name": "Nguyễn Văn Lập", "available": True}
    # Spec 162: Template chọn được khi đăng ký; danh mục của deployment chỉ có Template khởi đầu dùng được.
    assert [item["entry_id"] for item in templates] == ["starter"]
    assert templates[0]["title"]["en"] == "Start with an admin assistant" and templates[0]["agents"] == 1

    created = create(client, token, org_name="Trường Đông Đô Thử", display_name="Cô Lan")
    assert created.status_code == 201, created.text
    org_id, admin = created.json()["org_id"], "user-truong-dong-do-thu-admin"
    assert org_id.startswith("org-truong-dong-do-thu")
    if org_id != "org-truong-dong-do-thu":  # chạy lại trong cùng DB: id có hậu tố
        admin = f"user-truong-dong-do-thu{org_id.removeprefix('org-truong-dong-do-thu')}-admin"
    # Như lần đăng nhập đầu: org bật tài khoản Google cá nhân → mời kết nối bằng cùng tài khoản, rồi về Tổng quan.
    assert "/oauth/fake-consent?" in created.json()["next"] and "login_hint=founder." in created.json()["next"]
    new_cookies = cookies(created)
    assert SESSION_COOKIE in new_cookies
    assert any(h.startswith(f"{SIGNUP_COOKIE}=") and "Max-Age=0" in h for h in created.headers.get_list("set-cookie"))

    me = client.get("/api/v1/auth/me", headers={"Cookie": f"{SESSION_COOKIE}={new_cookies[SESSION_COOKIE]}"})
    assert me.status_code == 200, me.text
    assert me.json() == {"principal_id": admin, "org_id": org_id, "display_name": "Cô Lan", "auth_method": "google",
                         "google_email": email}
    with engine.connect() as conn:
        org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one()
        version = conn.execute(select(template_current.c.version).where(template_current.c.org_id == org_id)).scalar_one()
        roles = set(conn.execute(select(role_memberships.c.role_id).where(
            role_memberships.c.org_id == org_id, role_memberships.c.principal_id == admin)).scalars())
        linked = conn.execute(select(google_identities).where(google_identities.c.email == email)).mappings().one()
        members = set(conn.execute(select(principals.c.principal_id).where(principals.c.org_id == org_id)).scalars())
    assert (org["created_by"], org["parent_org_id"], org["name"], version) == ("self-signup", None, "Trường Đông Đô Thử", 1)
    assert roles == {"org-admin"} and members == {admin, "admin-assistant"}
    assert (linked["org_id"], linked["principal_id"], linked["sub"]) == (org_id, admin, sub)
    audit = audits(engine, "org.self_signup", org_id)[-1]
    assert (audit["actor_id"], audit["decision"], audit["resource_id"], audit["reason_code"]) == (
        admin, "allow", f"{email[:2]}***@example.test", "org_created")

    # Admin mới thấy trợ lý quản trị; lần đăng nhập Google sau vào thẳng org này.
    agents = client.get("/api/v1/agents", headers=session(created))
    assert agents.status_code == 200 and "admin-assistant" in {a["agent_id"] for a in agents.json()["items"]}
    again = sign_in(client, google, sub=sub, email=email)
    assert again.headers["location"] != "/signup" and SESSION_COOKIE in cookies(again)
    # Ticket cũ không tạo được org thứ hai; tài khoản Google khác cùng email vẫn bị từ chối như trước.
    assert create(client, token).json()["code"] == "google_email_taken"
    assert sign_in(client, google, sub=f"{sub}-khac", email=email).headers["location"] == "/login?error=google_not_linked"


def test_daily_limit_holds_under_concurrency_and_resets_next_day(signup, engine, monkeypatch, capsys):
    client, _, services = signup
    monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", "2")
    accounts = [unique(f"limit{i}") for i in range(4)]

    def attempt(index):
        sub, email = accounts[index]
        try:
            return SignupServices(services).create_org(ticket(sub, email), org_name=f"Giới hạn {index}",
                                                       display_name=f"Admin {index}").org_id
        except SignupLimitReached:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(in_current_scope(attempt), range(4)))
    assert sum(result is not None for result in results) == 2, results

    sub, email = unique("late")
    late = ticket(sub, email)
    assert client.get(SIGNUP, headers=with_ticket(late)).json()["available"] is False
    refused = create(client, late)
    assert (refused.status_code, refused.json()["code"]) == (429, "signup_limit_reached")
    assert audits(engine, "org.self_signup")[-1]["reason_code"] == "signup_limit_reached"

    # `npm run org:create` không bị giới hạn và không tiêu suất.
    tag = uuid.uuid4().hex[:6]
    assert cli.main(["create-org", "--org", f"org-cli-{tag}", "--admin", f"user-cli-{tag}-admin",
                     "--admin-name", "Admin CLI"]) == 0, capsys.readouterr().err
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.created_by).where(orgs.c.org_id == f"org-cli-{tag}")).scalar_one() == "org-cli"

    # Sang ngày mới (giờ Việt Nam) lại có suất.
    age_self_signups(engine)
    assert client.get(SIGNUP, headers=with_ticket(late)).json()["available"] is True
    assert create(client, late).status_code == 201


def test_disabled_invalid_and_taken(signup, engine, monkeypatch, capsys):
    client, google, _ = signup
    sub, email = unique("check")

    # Cookie thiếu, sửa tay, hết hạn, ký bằng secret khác → 401.
    good = ticket(sub, email)
    for token in ("", good[:-3] + "AAA", ticket(sub, email, now=time.time() - 1801),
                  ticket(sub, email, secret="another-session-secret-0123456789abcdef")):
        assert client.get(SIGNUP, headers=with_ticket(token)).status_code == 401
        assert create(client, token).json()["code"] == "signup_ticket_invalid"
    assert client.get(SIGNUP).status_code == 401
    # Tên rỗng/dài quá → 422, không tạo gì.
    assert client.post(CREATE, json={"org_name": "  ", "display_name": "A"}, headers=with_ticket(good)).status_code == 422
    assert client.post(CREATE, json={"org_name": "x" * 81, "display_name": "A"},
                       headers=with_ticket(good)).status_code == 422
    assert client.post(CREATE, json={"org_name": "A", "display_name": "A", "org_id": "org-sample"},
                       headers=with_ticket(good)).status_code == 422

    # Email vừa được admin của org khác liên kết (ticket cũ) → 409, không tạo org.
    tag = uuid.uuid4().hex[:6]
    assert cli.main(["create-org", "--org", f"org-taken-{tag}", "--admin", f"user-taken-{tag}-admin",
                     "--admin-name", "Người đã có", "--admin-email", email]) == 0, capsys.readouterr().err
    taken = create(client, good, org_name=f"Không tạo {tag}")
    assert (taken.status_code, taken.json()["code"]) == (409, "google_email_taken")
    with engine.connect() as conn:
        assert conn.execute(select(orgs.c.org_id).where(orgs.c.name == f"Không tạo {tag}")).first() is None

    # Tắt tự đăng ký: tài khoản lạ về google_not_linked như trước, hai route 404.
    monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", "0")
    stranger_sub, stranger_email = unique("off")
    assert sign_in(client, google, sub=stranger_sub, email=stranger_email).headers["location"] == (
        "/login?error=google_not_linked")
    off = ticket(stranger_sub, stranger_email)
    assert client.get(SIGNUP, headers=with_ticket(off)).json()["code"] == "signup_disabled"
    assert create(client, off).status_code == 404


def test_signup_can_start_from_another_catalog_template(signup, engine, monkeypatch):
    """Spec 162 §3: mục danh mục `signup` khác Template khởi đầu; mục không `signup` hoặc không có → 422."""
    from template import catalog

    monkeypatch.setenv(catalog.CATALOG_DIRS_ENV, str(Path(__file__).resolve().parents[1] / "fixtures" / "catalog"))
    catalog._cache.clear()
    client, _, _ = signup
    sub, email = unique("content")
    token = ticket(sub, email)
    templates = client.get(SIGNUP, headers=with_ticket(token)).json()["templates"]
    assert [item["entry_id"] for item in templates] == ["starter", "content_team"]

    for refused in ("green_sm_fleet", "khong-co"):
        response = client.post(CREATE, json={"org_name": "Đội nội dung", "display_name": "Chị Mai", "template": refused},
                               headers=with_ticket(token))
        assert (response.status_code, response.json()["code"]) == (422, "template_not_available")

    created = client.post(CREATE, json={"org_name": "Đội nội dung", "display_name": "Chị Mai",
                                        "template": "content_team"}, headers=with_ticket(token))
    assert created.status_code == 201, created.text
    org_id = created.json()["org_id"]
    with engine.connect() as conn:
        org = conn.execute(select(orgs).where(orgs.c.org_id == org_id)).mappings().one()
        source = conn.execute(select(template_defs.c.source).where(
            template_defs.c.owner_org_id == org_id, template_defs.c.template_id == org["template_id"])).scalar_one()
        members = set(conn.execute(select(principals.c.principal_id).where(principals.c.org_id == org_id)).scalars())
    assert org["template_id"] == org_id.removeprefix("org-") and org["name"] == "Đội nội dung"
    assert "content-editor" in members
    assert source == catalog.get_entry("content_team").source

