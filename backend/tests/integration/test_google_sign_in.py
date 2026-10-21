"""Đăng nhập bằng Google + liên kết tài khoản ↔ người + công tắc rảnh/bận (Spec 057 §1, §2, Q14) trên PostgreSQL + HTTP.

Google giả (`tests.signin_support`: khóa RSA tổng hợp, JWKS + token endpoint tiêm vào client), Template `_sample`
(org-sample), email `*.example.test`. Luồng: admin (`role.manage`) nhập email Google cho người → trình duyệt bắt đầu đăng
nhập (state/nonce một lần, PKCE) → callback giả lập Google trả code → ID token được xác minh → khớp email, lưu `sub` →
cookie phiên `cai_session` dùng ở mọi route như `X-Dev-User` → đăng xuất / gỡ liên kết thu hồi phiên; `production` không
nhận `X-Dev-User` nhưng nhận cookie. Không gọi Google.
"""

import urllib.parse
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from api.main import create_app
from persistence.schema import audit_events, google_identities, user_sessions
from task_services.auth import SESSION_COOKIE, STATE_COOKIE
from tests.db_support import set_approval_mode
from tests.signin_support import SIGNIN_ENV, FakeGoogle
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORCH, ORG, REVIEWER, seed

ADMIN = "user-sample-admin"
MANAGER_EMAIL = "manager.s057@example.test"
REVIEWER_EMAIL = "reviewer.s057@example.test"
START = "/api/v1/auth/google/start"
CALLBACK = "/api/v1/auth/google/callback"


def clean(engine):
    with engine.begin() as conn:
        conn.execute(delete(user_sessions).where(user_sessions.c.org_id == ORG))
        conn.execute(delete(google_identities).where(google_identities.c.org_id == ORG))
    for user in (MANAGER, REVIEWER):
        set_approval_mode(engine, ORG, user, None)


@pytest.fixture
def signin(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", raising=False)
    # Spec 098: tài khoản lạ ở đây kiểm hành vi khi tắt tự đăng ký (luồng bật: test_self_signup.py).
    monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", "0")
    seed(engine)
    clean(engine)
    from task_services.platform import PlatformServices
    from template.repository import policy_repository

    google = FakeGoogle()
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    app.state.google_signin_client = google.client()
    with TestClient(app) as client:
        yield client, google
    clean(engine)


def dev(user):
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


def cookies(response) -> dict[str, str]:
    """Cookie đặt bởi response (đọc header: cookie `Secure` không đi lại qua http của TestClient)."""
    found = {}
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        found[name] = rest.split(";", 1)[0]
    return found


def set_email(client, member, email, user=ADMIN):
    return client.put(f"/api/v1/members/{member}/google-identity", json={"email": email}, headers=dev(user))


def sign_in(client, google, *, sub, email, next_path="/conversations", **claims):
    """Trình duyệt: start → (Google) → callback với code giả; trả response của callback."""
    started = client.get(START, params={"next": next_path}, follow_redirects=False)
    assert started.status_code == 302, started.text
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.headers["location"]).query))
    state_cookie = cookies(started)[STATE_COOKIE]
    code = f"code-{uuid.uuid4().hex}"
    google.codes[code] = google.id_token(sub=sub, email=email, nonce=query["nonce"], **claims)
    return client.get(CALLBACK, params={"state": query["state"], "code": code}, follow_redirects=False,
                      headers={"Cookie": f"{STATE_COOKIE}={state_cookie}"})


def session(response) -> dict[str, str]:
    return {"Cookie": f"{SESSION_COOKIE}={cookies(response)[SESSION_COOKIE]}"}


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def test_config_and_disabled_routes(signin, monkeypatch):
    client, _ = signin
    assert client.get("/api/v1/auth/config").json() == {"google_enabled": True, "dev_identity_enabled": True,
                                                        "status_page_url": None, "help_center_url": None}
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_CLIENT_SECRET")
    assert client.get("/api/v1/auth/config").json()["google_enabled"] is False
    disabled = client.get(START, follow_redirects=False)
    assert (disabled.status_code, disabled.json()["code"]) == (404, "google_signin_disabled")
    assert client.get(CALLBACK, params={"state": "x", "code": "y"}, follow_redirects=False).status_code == 404


def test_start_redirects_to_google_with_pkce_and_one_time_state(signin, engine):
    client, _ = signin
    started = client.get(START, params={"next": "https://evil.example.test"}, follow_redirects=False)
    assert started.status_code == 302
    location = urllib.parse.urlsplit(started.headers["location"])
    query = dict(urllib.parse.parse_qsl(location.query))
    assert location.netloc == "accounts.google.com"
    assert (query["scope"], query["prompt"], query["code_challenge_method"]) == (
        "openid email profile", "select_account", "S256")
    set_cookie = next(h for h in started.headers.get_list("set-cookie") if h.startswith(STATE_COOKIE))
    assert "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie and "Path=/api/v1/auth/google" in set_cookie
    # Callback không có cookie state của chính trình duyệt (login CSRF) → thất bại, state không tiêu thụ được.
    failed = client.get(CALLBACK, params={"state": query["state"], "code": "c"}, follow_redirects=False)
    assert failed.headers["location"] == "/login?error=google_failed"


def test_admin_links_email_then_first_sign_in_stores_sub_and_session_works(signin, engine):
    client, google = signin
    assert set_email(client, MANAGER, MANAGER, user=MANAGER).status_code == 422  # không phải email
    assert set_email(client, MANAGER, MANAGER_EMAIL, user=MANAGER).status_code == 403  # thiếu role.manage
    linked = set_email(client, MANAGER, "Manager.S057@Example.test")
    assert linked.status_code == 200, linked.text
    assert (linked.json()["google_email"], linked.json()["google_linked"]) == (MANAGER_EMAIL, False)
    # Mọi member thấy email đồng nghiệp ở danh bạ (cần để mời họp).
    listed = {item["member_id"]: item for item in client.get("/api/v1/members", headers=dev(NO_ROLE)).json()["items"]}
    assert listed[MANAGER]["google_email"] == MANAGER_EMAIL and listed[ORCH]["google_email"] is None

    done = sign_in(client, google, sub="google-sub-manager", email="MANAGER.s057@example.test")
    assert (done.status_code, done.headers["location"]) == (302, "/conversations")
    cookie = next(h for h in done.headers.get_list("set-cookie") if h.startswith(SESSION_COOKIE))
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" in cookie and "Max-Age=604800" in cookie
    me = client.get("/api/v1/auth/me", headers=session(done))
    assert me.json() == {"principal_id": MANAGER, "org_id": ORG, "display_name": me.json()["display_name"],
                         "auth_method": "google", "google_email": MANAGER_EMAIL}
    # Cookie dùng được ở route nghiệp vụ như X-Dev-User; có cả hai → cookie thắng.
    tasks = client.get("/api/v1/conversations", headers=session(done) | {"X-Dev-User": NO_ROLE})
    assert tasks.status_code == 200
    assert client.get("/api/v1/auth/me", headers=session(done) | {"X-Dev-User": NO_ROLE}).json()["principal_id"] == MANAGER
    assert client.get("/api/v1/auth/me", headers=dev(NO_ROLE)).json()["auth_method"] == "dev"
    with engine.connect() as conn:
        assert conn.execute(select(google_identities.c.sub).where(
            google_identities.c.principal_id == MANAGER)).scalar_one() == "google-sub-manager"
        stored = conn.execute(select(user_sessions.c.token_hash, user_sessions.c.expires_at,
                                     user_sessions.c.created_at)).all()
    assert cookies(done)[SESSION_COOKIE] not in {row.token_hash for row in stored}  # chỉ lưu HMAC
    assert client.get(f"/api/v1/members/{MANAGER}", headers=dev(NO_ROLE)).json()["google_linked"] is True
    assert audits(engine, "auth.signed_in")[-1]["actor_id"] == MANAGER

    # Lần sau khớp theo `sub` dù email của tài khoản Google đã đổi.
    again = sign_in(client, google, sub="google-sub-manager", email="ten-moi.s057@example.test")
    assert again.headers["location"] == "/conversations" and SESSION_COOKIE in cookies(again)


def test_unknown_account_and_bad_tokens_are_denied_without_leaking(signin, engine):
    client, google = signin
    set_email(client, MANAGER, MANAGER_EMAIL)
    stranger = sign_in(client, google, sub="google-sub-la", email="nguoi-la.s057@example.test")
    assert stranger.headers["location"] == "/login?error=google_not_linked"
    assert SESSION_COOKIE not in cookies(stranger)
    denied = audits(engine, "auth.signin_denied")[-1]
    assert (denied["resource_id"], denied["reason_code"]) == ("ng***@example.test", "google_account_not_linked")
    # Email đúng nhưng chưa xác minh / aud sai → không vào được.
    unverified = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, email_verified=False)
    assert unverified.headers["location"] == "/login?error=google_not_linked"
    wrong_aud = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, aud="khac.apps.example.test")
    assert wrong_aud.headers["location"] == "/login?error=google_failed"
    # Email đã gắn tài khoản Google khác (sub khác) không bị chiếm.
    assert sign_in(client, google, sub="sub-1", email=MANAGER_EMAIL).headers["location"] == "/conversations"
    taken = sign_in(client, google, sub="sub-2", email=MANAGER_EMAIL)
    assert taken.headers["location"] == "/login?error=google_not_linked"
    # Hủy ở Google → về trang đăng nhập.
    started = client.get(START, follow_redirects=False)
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started.headers["location"]).query))["state"]
    cancelled = client.get(CALLBACK, params={"state": state, "error": "access_denied"}, follow_redirects=False,
                           headers={"Cookie": f"{STATE_COOKIE}={cookies(started)[STATE_COOKIE]}"})
    assert cancelled.headers["location"] == "/login?error=google_cancelled"
    # State một lần: dùng lại → thất bại.
    replay = client.get(CALLBACK, params={"state": state, "code": "x"}, follow_redirects=False,
                        headers={"Cookie": f"{STATE_COOKIE}={cookies(started)[STATE_COOKIE]}"})
    assert replay.headers["location"] == "/login?error=google_failed"


def test_logout_and_unlink_revoke_sessions(signin, engine):
    client, google = signin
    set_email(client, MANAGER, MANAGER_EMAIL)
    first = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL)
    out = client.post("/api/v1/auth/logout", json={}, headers=session(first))
    assert out.json() == {"signed_out": True}
    assert any(h.startswith(f"{SESSION_COOKIE}=") and "Max-Age=0" in h for h in out.headers.get_list("set-cookie"))
    assert client.get("/api/v1/auth/me", headers=session(first)).status_code == 401
    assert client.post("/api/v1/auth/logout", json={}, headers=session(first)).json() == {"signed_out": False}
    assert audits(engine, "auth.signed_out")[-1]["actor_id"] == MANAGER

    second = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL)
    assert client.get("/api/v1/auth/me", headers=session(second)).status_code == 200
    removed = client.delete(f"/api/v1/members/{MANAGER}/google-identity", headers=dev(ADMIN))
    assert removed.status_code == 200 and removed.json()["google_email"] is None
    assert client.get("/api/v1/auth/me", headers=session(second)).status_code == 401
    assert audits(engine, "identity.google_unlinked")[-1]["reason_code"] == "sessions_revoked_1"
    assert sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL).headers["location"] == (
        "/login?error=google_not_linked")


def test_email_conflicts_and_changes(signin, engine):
    client, google = signin
    assert set_email(client, MANAGER, MANAGER_EMAIL).status_code == 200
    taken = set_email(client, REVIEWER, MANAGER_EMAIL.upper())
    assert (taken.status_code, taken.json()["code"]) == (409, "google_email_taken")
    assert set_email(client, ORCH, "agent.s057@example.test").status_code == 404  # agent không có tài khoản Google
    assert set_email(client, "user-khong-ton-tai", "x.s057@example.test").status_code == 404
    assert client.delete(f"/api/v1/members/{MANAGER}/google-identity", headers=dev(REVIEWER)).status_code == 403
    # Cùng email → không đổi; đổi email → bỏ `sub` cũ và thu hồi phiên đang mở.
    signed = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL)
    assert set_email(client, MANAGER, MANAGER_EMAIL).json()["google_linked"] is True
    changed = set_email(client, MANAGER, "manager-moi.s057@example.test")
    assert (changed.json()["google_email"], changed.json()["google_linked"]) == ("manager-moi.s057@example.test", False)
    assert client.get("/api/v1/auth/me", headers=session(signed)).status_code == 401
    assert [row["reason_code"] for row in audits(engine, "identity.google_linked")][-2:] == ["email_set", "email_changed"]


def test_production_accepts_session_cookie_but_not_dev_header(signin, engine, monkeypatch):
    client, google = signin
    set_email(client, MANAGER, MANAGER_EMAIL)
    done = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL)
    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.delenv("CAI_DEV_IDENTITY")
    monkeypatch.setenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", "https://cai.example.test/api/v1/auth/google/callback")
    app = create_app()
    app.state.services = client.app.state.services
    with TestClient(app) as production:
        assert production.get("/api/v1/auth/me", headers={"X-Dev-User": MANAGER}).status_code == 401
        assert production.get("/api/v1/auth/me", headers=session(done)).json()["principal_id"] == MANAGER
        assert production.get("/api/v1/auth/config").json() == {"google_enabled": True, "dev_identity_enabled": False,
                                                                "status_page_url": None, "help_center_url": None}


def test_expired_or_disabled_principal_session_is_rejected(signin, engine):
    client, google = signin
    set_email(client, MANAGER, MANAGER_EMAIL)
    done = sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL)
    with engine.begin() as conn:
        conn.execute(update(user_sessions).where(user_sessions.c.principal_id == MANAGER)
                     .values(expires_at=user_sessions.c.created_at))
    assert client.get("/api/v1/auth/me", headers=session(done)).status_code == 401


def test_freebusy_sharing_preference_defaults_on_and_is_self_service(signin):
    client, _ = signin
    url = "/api/v1/me/preferences"
    current = client.get(url, headers=dev(MANAGER)).json()
    assert current["calendar_freebusy_shared"] is True and current["version"] == 0
    saved = client.put(url, headers=dev(MANAGER), json={"approval_mode": "auto", "expected_version": 0,
                                                       "calendar_freebusy_shared": False})
    assert saved.status_code == 200 and saved.json()["calendar_freebusy_shared"] is False
    # Không gửi → giữ nguyên; người khác không đổi hộ (mỗi người chỉ ghi preference của chính mình).
    kept = client.put(url, headers=dev(MANAGER), json={"approval_mode": "plan_first", "expected_version": 1})
    assert (kept.json()["calendar_freebusy_shared"], kept.json()["approval_mode"]) == (False, "plan_first")
    assert client.get(url, headers=dev(REVIEWER)).json()["calendar_freebusy_shared"] is True
