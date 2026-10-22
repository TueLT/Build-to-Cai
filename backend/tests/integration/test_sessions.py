"""Phiên đăng nhập của chính mình (Spec 112 §1–§3, hợp đồng Spec 140 §9) trên PostgreSQL + HTTP, Google giả.

Danh sách phiên (thiết bị, IP rút gọn, phiên hiện tại), đăng xuất một phiên, đăng xuất mọi thiết bị khác, hạn khi không
dùng và nhịp ghi `last_seen_at`. Phiên của người khác luôn là `session_not_found`; người mẫu không có phiên.
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from persistence.schema import user_sessions
from task_services.auth import SESSION_COOKIE
from test_google_sign_in import (MANAGER_EMAIL, REVIEWER_EMAIL, audits, cookies, dev, session, set_email, sign_in,
                                 signin)  # noqa: F401 (fixture)
from test_template_platform import MANAGER, REVIEWER

pytestmark = pytest.mark.goal("B5")  # Spec 112: xem và kết thúc phiên đăng nhập

SESSIONS = "/api/v1/me/sessions"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1"


def _device_sign_in(client, google, *, sub, email, user_agent, forwarded_for=None):
    client.headers["User-Agent"] = user_agent
    if forwarded_for:
        client.headers["X-Forwarded-For"] = forwarded_for
    try:
        done = sign_in(client, google, sub=sub, email=email)
    finally:
        client.headers.pop("X-Forwarded-For", None)
        client.headers["User-Agent"] = "testclient"
    assert done.status_code == 302 and SESSION_COOKIE in cookies(done), done.headers
    return session(done)


def _manager_devices(client, google, count=2):
    assert set_email(client, MANAGER, MANAGER_EMAIL).status_code == 200
    agents = [CHROME, IPHONE, CHROME][:count]
    return [_device_sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, user_agent=agent)
            for agent in agents]


def _session_id(engine, principal, user_agent=None):
    with engine.connect() as conn:
        query = select(user_sessions.c.session_id).where(user_sessions.c.principal_id == principal,
                                                         user_sessions.c.revoked_at.is_(None))
        if user_agent:
            query = query.where(user_sessions.c.user_agent == user_agent)
        return conn.execute(query.order_by(user_sessions.c.created_at.desc())).scalars().first()


def test_list_shows_own_live_sessions_with_device_and_current_flag(signin, engine, monkeypatch):
    client, google = signin
    monkeypatch.setenv("CAI_TRUSTED_PROXY_HOPS", "1")
    assert set_email(client, MANAGER, MANAGER_EMAIL).status_code == 200
    laptop = _device_sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, user_agent=CHROME,
                             forwarded_for="198.51.100.9, 203.0.113.77")
    phone = _device_sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, user_agent=IPHONE,
                            forwarded_for="2001:db8:abcd:12::1")

    listed = client.get(SESSIONS, headers=laptop)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["idle_timeout_seconds"] == 86400
    items = {item["user_agent"]: item for item in body["items"]}
    assert set(items) == {CHROME, IPHONE}
    assert items[CHROME]["current"] is True and items[IPHONE]["current"] is False
    # Chỉ phần tử XFF thứ N từ phải (proxy tin cậy nhìn thấy), rút gọn /24 và /48; không lưu IP đầy đủ.
    assert items[CHROME]["ip_hint"] == "203.0.113.0/24"
    assert items[IPHONE]["ip_hint"] == "2001:db8:abcd::/48"
    assert {item["auth_method"] for item in body["items"]} == {"google"}
    assert all(item["session_id"].startswith("ses_") for item in body["items"])
    assert [item["current"] for item in client.get(SESSIONS, headers=phone).json()["items"]].count(True) == 1

    # Người khác không thấy phiên của người này.
    assert set_email(client, REVIEWER, REVIEWER_EMAIL).status_code == 200
    reviewer = _device_sign_in(client, google, sub="google-sub-reviewer", email=REVIEWER_EMAIL, user_agent=CHROME)
    assert [item["current"] for item in client.get(SESSIONS, headers=reviewer).json()["items"]] == [True]


def test_without_trusted_proxy_hops_forwarded_header_is_ignored(signin, engine, monkeypatch):
    client, google = signin
    monkeypatch.delenv("CAI_TRUSTED_PROXY_HOPS", raising=False)
    assert set_email(client, MANAGER, MANAGER_EMAIL).status_code == 200
    cookie = _device_sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, user_agent=CHROME,
                             forwarded_for="203.0.113.77")
    # TestClient không có IP thật ("testclient") → không có ip_hint; XFF tự khai không được tin.
    assert client.get(SESSIONS, headers=cookie).json()["items"][0]["ip_hint"] is None


def test_revoke_one_session_signs_that_device_out(signin, engine):
    client, google = signin
    laptop, phone = _manager_devices(client, google)
    phone_id = _session_id(engine, MANAGER, IPHONE)

    revoked = client.delete(f"{SESSIONS}/{phone_id}", headers=laptop)
    assert revoked.status_code == 204, revoked.text
    assert SESSION_COOKIE not in cookies(revoked)
    assert client.get("/api/v1/auth/me", headers=phone).status_code == 401
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert [item["user_agent"] for item in client.get(SESSIONS, headers=laptop).json()["items"]] == [CHROME]
    events = audits(engine, "auth.session_revoked")
    assert (events[-1]["resource_id"], events[-1]["reason_code"], events[-1]["actor_id"]) == (phone_id, "self", MANAGER)

    again = client.delete(f"{SESSIONS}/{phone_id}", headers=laptop)
    assert (again.status_code, again.json()["code"]) == (404, "session_not_found")
    malformed = client.delete(f"{SESSIONS}/not-a-session", headers=laptop)
    assert malformed.status_code == 422


def test_cannot_revoke_or_see_another_persons_session(signin, engine):
    client, google = signin
    (laptop,) = _manager_devices(client, google, count=1)
    manager_session = _session_id(engine, MANAGER)
    assert set_email(client, REVIEWER, REVIEWER_EMAIL).status_code == 200
    reviewer = _device_sign_in(client, google, sub="google-sub-reviewer", email=REVIEWER_EMAIL, user_agent=CHROME)

    denied = client.delete(f"{SESSIONS}/{manager_session}", headers=reviewer)
    assert (denied.status_code, denied.json()["code"]) == (404, "session_not_found")
    assert client.delete(f"{SESSIONS}/{manager_session}", headers=dev(REVIEWER)).status_code == 404
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert client.post(f"{SESSIONS}/revoke-others", headers=reviewer).json() == {"revoked": 0}
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200


def test_revoke_others_keeps_only_the_current_session(signin, engine):
    client, google = signin
    laptop, phone, desktop = _manager_devices(client, google, count=3)

    done = client.post(f"{SESSIONS}/revoke-others", headers=laptop)
    assert done.status_code == 200, done.text
    assert done.json() == {"revoked": 2}
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert client.get("/api/v1/auth/me", headers=phone).status_code == 401
    assert client.get("/api/v1/auth/me", headers=desktop).status_code == 401
    assert len(client.get(SESSIONS, headers=laptop).json()["items"]) == 1
    event = audits(engine, "auth.sessions_revoked_others")[-1]
    assert (event["actor_id"], event["reason_code"]) == (MANAGER, "2")
    assert client.post(f"{SESSIONS}/revoke-others", headers=laptop).json() == {"revoked": 0}


def test_revoking_the_current_session_clears_the_cookie(signin, engine):
    client, google = signin
    (laptop,) = _manager_devices(client, google, count=1)
    current = client.get(SESSIONS, headers=laptop).json()["items"][0]["session_id"]

    revoked = client.delete(f"{SESSIONS}/{current}", headers=laptop)
    assert revoked.status_code == 204
    cleared = next(h for h in revoked.headers.get_list("set-cookie") if h.startswith(f"{SESSION_COOKIE}="))
    assert "Max-Age=0" in cleared or "expires=" in cleared.lower()
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 401
    assert audits(engine, "auth.session_revoked")[-1]["reason_code"] == "current"


def test_persona_has_no_sessions_and_cannot_revoke_others(signin):
    client, _ = signin
    listed = client.get(SESSIONS, headers=dev(MANAGER))
    assert listed.status_code == 200 and listed.json()["items"] == []
    refused = client.post(f"{SESSIONS}/revoke-others", headers=dev(MANAGER))
    assert (refused.status_code, refused.json()["code"]) == (409, "no_current_session")
    assert client.get(SESSIONS).status_code == 401


def test_idle_session_expires_and_activity_is_touched_at_most_every_five_minutes(signin, engine, monkeypatch):
    client, google = signin
    (laptop,) = _manager_devices(client, google, count=1)
    session_id = _session_id(engine, MANAGER)

    def last_seen_ago(delta):
        with engine.begin() as conn:
            conn.execute(update(user_sessions).where(user_sessions.c.session_id == session_id)
                         .values(last_seen_at=func.now() - delta))

    def last_seen_age():
        with engine.connect() as conn:
            return conn.execute(select(func.now() - user_sessions.c.last_seen_at)
                                .where(user_sessions.c.session_id == session_id)).scalar_one()

    last_seen_ago(timedelta(minutes=2))
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert last_seen_age() >= timedelta(minutes=2)  # chưa tới 5 phút: không ghi

    last_seen_ago(timedelta(minutes=10))
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 200
    assert last_seen_age() < timedelta(minutes=1)  # quá 5 phút: kéo lên bây giờ

    monkeypatch.setenv("CAI_SESSION_IDLE_SECONDS", "3600")
    last_seen_ago(timedelta(hours=2))
    assert client.get("/api/v1/auth/me", headers=laptop).status_code == 401
    other = _device_sign_in(client, google, sub="google-sub-manager", email=MANAGER_EMAIL, user_agent=IPHONE)
    listed = client.get(SESSIONS, headers=other).json()
    assert [item["user_agent"] for item in listed["items"]] == [IPHONE]
    assert listed["idle_timeout_seconds"] == 3600
    # Phiên đã quá hạn không dùng không thu hồi được nữa (như đã hết hạn).
    assert client.delete(f"{SESSIONS}/{session_id}", headers=other).status_code == 404


def test_failed_sign_in_is_logged_without_email(signin, monkeypatch, caplog):
    client, google = signin
    monkeypatch.setenv("CAI_TRUSTED_PROXY_HOPS", "1")
    client.headers["X-Forwarded-For"] = "203.0.113.77"
    try:
        with caplog.at_level("WARNING", logger="cai.security"):
            done = sign_in(client, google, sub="google-sub-stranger", email="stranger.s112@example.test")
    finally:
        client.headers.pop("X-Forwarded-For", None)
    assert done.headers["location"] == "/login?error=google_not_linked"
    messages = [record.getMessage() for record in caplog.records if record.name == "cai.security"]
    assert "security.signin_failed reason=google_not_linked ip_hint=203.0.113.0/24" in messages
    assert not any("stranger" in message for message in messages)
