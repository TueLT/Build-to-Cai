"""Lời mời vào tổ chức (Spec 114, AD-2) trên PostgreSQL + HTTP thật.

Org gốc dựng từ `_sample` (admin giữ `org-admin` có `role.manage` + `space.manage`), một space mở bằng API. Google giả
(`tests.signin_support`): trình duyệt mở `/invite#<token>` → web gửi token trong thân JSON → đăng nhập Google với
`next=/invite` → callback cấp cookie `cai_signup` (kể cả khi tự đăng ký tắt) → nhận lời mời → người mới ở org gốc và
space với đúng role, email + `sub` đã liên kết, có phiên. Email `*.example.test`; tự đăng ký tắt
(`CAI_SIGNUP_DAILY_LIMIT=0`) để thấy lời mời không phụ thuộc nó. Không gọi model/network thật.
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api.main import create_app
from persistence.schema import (
    audit_events, email_outbox, google_identities, org_invites, orgs, principals, role_memberships,
)
from task_services.auth import SESSION_COOKIE, SIGNUP_COOKIE, issue_signup_ticket
from task_services.invites import token_hash
from task_services.platform import PlatformServices
from template.loader import load_definition_dir
from template.people import MemberProfile
from template.repository import current_pin, policy_repository
from template.store import TemplateStore
from tests.signin_support import SESSION_SECRET, SIGNIN_ENV, FakeGoogle
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_google_sign_in import cookies, sign_in

# Lời mời là một đường vào bằng đăng nhập Google (check B5); hàng north-star AD-2 kiểm ở tests/e2e/invites.spec.ts.
pytestmark = pytest.mark.goal("B5")

REPO = Path(__file__).resolve().parents[3]
INVITES = "/api/v1/admin/invites"
PREVIEW = "/api/v1/auth/signup/invites/preview"
ACCEPT = "/api/v1/auth/signup/invites/accept"
BASE_URL = "https://app.example.test"


def member(principal_id: str, name: str, roles: list[str], supervisor: str | None = None,
           kind: str = "user") -> MemberProfile:
    return MemberProfile(principal_id=principal_id, kind=kind, display_name=name, position="", responsibilities="",
                         reports_to_principal_id=None, supervisor_principal_id=supervisor, availability="available",
                         role_ids=tuple(roles))


@pytest.fixture
def tenant(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(REPO / "configs"))
    monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", "0")
    monkeypatch.setenv("CAI_APP_BASE_URL", BASE_URL)
    for name, value in SIGNIN_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_GOOGLE_SIGNIN_REDIRECT_URI", raising=False)
    tag = uuid.uuid4().hex[:8]
    org, admin, lead, plain = f"org-inv-{tag}", f"user-inv-admin-{tag}", f"user-inv-lead-{tag}", f"user-inv-plain-{tag}"
    definition = load_definition_dir(FIXTURE_TEMPLATES / "_sample")
    template = definition.render(org, {})
    people = (member(admin, "Quản trị", ["org-admin", "ops-manager"]), member(lead, "Trưởng nhóm", []),
              member(plain, "Nhân viên", ["reviewer"]))
    agents = tuple(member(agent.member_id, agent.display_name, [], admin, "agent") for agent in template.agents)
    TemplateStore(engine).seed(template, people + agents, created_by="test", definition=definition, slot_values={})
    google = FakeGoogle()
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    app.state.google_signin_client = google.client()
    with TestClient(app) as client:
        with engine.connect() as conn:
            template_id = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one()
        opened = client.post("/api/v1/admin/spaces", headers=dev(admin, org), json={
            "name": "Nhóm nội dung", "template_id": template_id, "members": [
                {"member_id": lead, "role_ids": ["ops-manager"]}]})
        assert opened.status_code == 201, opened.text
        yield {"client": client, "google": google, "org": org, "admin": admin, "lead": lead, "plain": plain,
               "space": opened.json()["org_id"], "tag": tag}


def dev(user: str, org: str | None = None) -> dict[str, str]:
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex} | ({"X-CAI-Org": org} if org else {})


def unique(prefix: str, tag: str) -> tuple[str, str]:
    marker = uuid.uuid4().hex[:6]
    return f"sub-{prefix}-{marker}", f"{prefix}.{tag}{marker}@example.test"


def invite(t, **body):
    response = t["client"].post(INVITES, headers=dev(t["admin"], t["org"]), json=body)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["accept_path"].startswith("/invite#")
    return created["invite"], created["accept_path"].removeprefix("/invite#")


def with_cookie(name: str | None = None, value: str | None = None) -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex} | ({"Cookie": f"{name}={value}"} if name else {})


def google_ticket(t, *, sub: str, email: str, name: str = "Người Được Mời") -> str:
    """Đăng nhập Google từ trang `/invite`: callback về `/invite` kèm cookie `cai_signup`, chưa có phiên."""
    started = sign_in(t["client"], t["google"], sub=sub, email=email, next_path="/invite", name=name)
    assert started.headers["location"] == "/invite", started.headers.get("location")
    found = cookies(started)
    assert SESSION_COOKIE not in found
    return found[SIGNUP_COOKIE]


def accept(t, token: str, ticket: str | None):
    return t["client"].post(ACCEPT, json={"token": token},
                            headers=with_cookie(SIGNUP_COOKIE, ticket) if ticket else with_cookie())


def audits(engine, event: str, resource_id: str) -> list[dict]:
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.event == event,
                                                       audit_events.c.resource_id == resource_id)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def roles_of(engine, org: str, principal: str) -> list[str]:
    with engine.connect() as conn:
        version = current_pin(conn, org).version
        return sorted(conn.execute(select(role_memberships.c.role_id).where(
            role_memberships.c.org_id == org, role_memberships.c.principal_id == principal,
            role_memberships.c.template_version == version)).scalars())


def test_link_invite_brings_a_new_google_account_into_the_space(tenant, engine):
    t = tenant
    client = t["client"]
    view, token = invite(t, space_org_id=t["space"], space_role_ids=["ops-manager"])
    assert view | {"invite_id": None, "created_at": None, "expires_at": None} == {
        "invite_id": None, "kind": "link", "email": None, "role_ids": [], "space_org_id": t["space"],
        "space_name": "Nhóm nội dung", "space_role_ids": ["ops-manager"], "locale": "vi", "status": "pending",
        "created_by": t["admin"], "created_by_name": "Quản trị", "created_at": None, "expires_at": None,
        "accepted_at": None, "accepted_member_id": None, "accepted_member_name": None, "email_sent": False}
    with engine.connect() as conn:
        stored = conn.execute(select(org_invites).where(org_invites.c.invite_id == view["invite_id"])).one()
    # Chỉ hash của token nằm trong DB; hạn 7 ngày.
    assert stored.token_hash == token_hash(token) and token not in stored.token_hash
    assert 6.9 * 86400 < (stored.expires_at - stored.created_at).total_seconds() <= 7 * 86400 + 5

    # Trang /invite trước khi đăng nhập: không cần phiên.
    preview = client.post(PREVIEW, json={"token": token}, headers=with_cookie())
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert (shown["inviter_name"], shown["roles"], shown["space_name"], shown["email_hint"], shown["google_email"],
            shown["email_matches"]) == ("Quản trị", [], "Nhóm nội dung", None, None, None)
    assert shown["org_name"] and len(shown["space_roles"]) == 1 and shown["space_roles"] != ["ops-manager"]  # tên role

    sub, email = unique("moi", t["tag"])
    ticket = google_ticket(t, sub=sub, email=email.upper(), name="Trần Thị Mới")
    assert client.post(PREVIEW, json={"token": token}, headers=with_cookie(SIGNUP_COOKIE, ticket)).json()[
        "google_email"] == email
    accepted = accept(t, token, ticket)
    assert accepted.status_code == 200, accepted.text
    member_id = accepted.json()["member_id"]
    assert member_id.startswith("user-moi-") and accepted.json()["org_id"] == t["org"]
    new_cookies = cookies(accepted)
    assert any(h.startswith(f"{SIGNUP_COOKIE}=") and "Max-Age=0" in h for h in accepted.headers.get_list("set-cookie"))
    session = {"Cookie": f"{SESSION_COOKIE}={new_cookies[SESSION_COOKIE]}"}

    # Chỉ có role ở space → vào thẳng space (org gốc chỉ là nơi admin giữ Template).
    me = client.get("/api/v1/auth/me", headers=session).json()
    assert me["principal_id"] == member_id and me["google_email"] == email and me["display_name"] == "Trần Thị Mới"
    memberships = client.get("/api/v1/auth/memberships", headers=session).json()
    assert [item["org_id"] for item in memberships["items"]] == [t["space"]]
    assert roles_of(engine, t["space"], member_id) == ["ops-manager"] and roles_of(engine, t["org"], member_id) == []
    with engine.connect() as conn:
        identity = conn.execute(select(google_identities).where(google_identities.c.principal_id == member_id)).one()
    assert (identity.org_id, identity.email, identity.sub) == (t["org"], email, sub)

    listed = client.get(INVITES, headers=dev(t["admin"], t["org"])).json()
    row = next(item for item in listed["items"] if item["invite_id"] == view["invite_id"])
    assert (row["status"], row["accepted_member_id"], row["accepted_member_name"]) == (
        "accepted", member_id, "Trần Thị Mới")
    assert [a["actor_id"] for a in audits(engine, "invite.created", view["invite_id"])] == [t["admin"]]
    assert sorted(a["org_id"] for a in audits(engine, "invite.accepted", view["invite_id"])) == sorted(
        [t["org"], t["space"]])

    # Một lần: link đã dùng không còn dùng được, cả xem trước lẫn nhận.
    again_sub, again_email = unique("lan2", t["tag"])
    other = google_ticket(t, sub=again_sub, email=again_email)
    for path in (PREVIEW, ACCEPT):
        response = client.post(path, json={"token": token}, headers=with_cookie(SIGNUP_COOKIE, other))
        assert (response.status_code, response.json()["code"]) == (404, "invite_invalid")
    # Lần sau cùng tài khoản Google vào thẳng tổ chức, không qua lời mời.
    back = sign_in(client, t["google"], sub=sub, email=email)
    assert SESSION_COOKIE in cookies(back) and back.headers["location"] == "/conversations"


def test_email_invite_is_sent_and_only_that_google_account_can_accept(tenant, engine):
    t = tenant
    client = t["client"]
    sub, email = unique("an.nguyen", t["tag"])
    view, token = invite(t, email=email.upper(), role_ids=["reviewer"], locale="en")
    assert (view["kind"], view["email"], view["email_sent"], view["locale"]) == ("email", email, True, "en")
    with engine.connect() as conn:
        sent = conn.execute(select(email_outbox).where(email_outbox.c.dedupe_key == f"invite:{view['invite_id']}")).one()
    assert (sent.to_address, sent.template, sent.locale, sent.org_id) == (email, "invite", "en", t["org"])
    assert sent.subject.startswith("Quản trị invited you to ") and sent.subject.endswith(" on cAI")
    assert f"{BASE_URL}/invite#{token}" in sent.body_text and f"{BASE_URL}/invite#{token}" in sent.body_html
    # Token chỉ nằm trong email; không ở audit.
    assert all(token not in str(dict(a)) for a in audits(engine, "invite.created", view["invite_id"]))

    preview = client.post(PREVIEW, json={"token": token}, headers=with_cookie()).json()
    assert preview["email_hint"] == f"{email[:2]}***@example.test" and preview["roles"]

    wrong_sub, wrong_email = unique("nham", t["tag"])
    wrong = google_ticket(t, sub=wrong_sub, email=wrong_email)
    assert client.post(PREVIEW, json={"token": token}, headers=with_cookie(SIGNUP_COOKIE, wrong)).json()[
        "email_matches"] is False
    refused = accept(t, token, wrong)
    assert (refused.status_code, refused.json()["code"]) == (409, "invite_email_mismatch")
    assert email not in refused.json()["message"]  # chỉ email đã che

    right = google_ticket(t, sub=sub, email=email)
    accepted = accept(t, token, right)
    assert accepted.status_code == 200, accepted.text
    member_id = accepted.json()["member_id"]
    assert roles_of(engine, t["org"], member_id) == ["reviewer"]
    session = {"Cookie": f"{SESSION_COOKIE}={cookies(accepted)[SESSION_COOKIE]}"}
    assert [item["org_id"] for item in client.get("/api/v1/auth/memberships", headers=session).json()["items"]] == [
        t["org"]]


def test_admin_rules_for_creating_and_revoking_invites(tenant, engine):
    t = tenant
    client = t["client"]
    admin = dev(t["admin"], t["org"])
    # Người không có role.manage: không xem, không tạo.
    assert client.get(INVITES, headers=dev(t["plain"], t["org"])).status_code == 403
    assert client.post(INVITES, headers=dev(t["plain"], t["org"]), json={"role_ids": ["reviewer"]}).status_code == 403
    # Lựa chọn của form: role của org gốc (đánh dấu role quản lý space) và role của từng space.
    options = client.get(INVITES, headers=admin).json()["options"]
    assert {r["role_id"]: r["manages_spaces"] for r in options["roles"]}["org-admin"] is True
    assert [s["org_id"] for s in options["spaces"]] == [t["space"]] and options["spaces"][0]["roles"]

    for body, code in (({"role_ids": ["khong-co"]}, "invalid_configuration"),
                       ({"space_role_ids": ["ops-manager"]}, "invalid_configuration"),
                       ({"space_org_id": t["space"]}, "invalid_configuration"),
                       ({}, "invalid_configuration"),
                       ({"role_ids": ["org-admin"], "space_org_id": t["space"], "space_role_ids": ["ops-manager"]},
                        "invalid_configuration")):
        refused = client.post(INVITES, headers=admin, json=body)
        assert (refused.status_code, refused.json()["code"]) == (422, code), (body, refused.text)
    missing = client.post(INVITES, headers=admin, json={"space_org_id": "org-khong-co", "space_role_ids": ["x"]})
    assert missing.status_code == 404

    # Email đã thuộc một người (ở bất kỳ org nào) → 409.
    taken_email = f"lead.{t['tag']}@example.test"
    assert client.put(f"/api/v1/members/{t['lead']}/google-identity", headers=admin,
                      json={"email": taken_email}).status_code == 200
    taken = client.post(INVITES, headers=admin, json={"email": taken_email, "role_ids": ["reviewer"]})
    assert (taken.status_code, taken.json()["code"]) == (409, "google_email_taken")

    # Mời lại cùng email: lời mời cũ bị thu hồi, chỉ một lời mời đang chờ cho email đó.
    _, email = unique("lai", t["tag"])
    first, first_token = invite(t, email=email, role_ids=["reviewer"])
    second, _ = invite(t, email=email, role_ids=["reviewer"])
    statuses = {item["invite_id"]: item["status"] for item in client.get(INVITES, headers=admin).json()["items"]}
    assert (statuses[first["invite_id"]], statuses[second["invite_id"]]) == ("revoked", "pending")
    assert client.post(PREVIEW, json={"token": first_token}, headers=with_cookie()).status_code == 404

    # Thu hồi: link chết ngay; thu hồi lần nữa không đổi gì.
    link, link_token = invite(t, role_ids=["reviewer"])
    revoked = client.delete(f"{INVITES}/{link['invite_id']}", headers=admin)
    assert (revoked.status_code, revoked.json()["status"]) == (200, "revoked")
    assert client.delete(f"{INVITES}/{link['invite_id']}", headers=admin).json()["status"] == "revoked"
    assert len(audits(engine, "invite.revoked", link["invite_id"])) == 1
    assert client.post(PREVIEW, json={"token": link_token}, headers=with_cookie()).status_code == 404

    # Hết hạn: như lời mời không còn dùng được; danh sách báo `expired`. `created_at` theo đồng hồ Postgres, hạn được
    # so với đồng hồ của API: lùi hẳn một phút để đồng hồ DB chạy trước API vài trăm ms không làm lời mời còn hạn.
    old, old_token = invite(t, role_ids=["reviewer"])
    with engine.begin() as conn:
        conn.execute(update(org_invites).where(org_invites.c.invite_id == old["invite_id"])
                     .values(expires_at=org_invites.c.created_at - timedelta(minutes=1)))
    assert client.post(PREVIEW, json={"token": old_token}, headers=with_cookie()).json()["code"] == "invite_invalid"
    statuses = {item["invite_id"]: item["status"] for item in client.get(INVITES, headers=admin).json()["items"]}
    assert statuses[old["invite_id"]] == "expired"

    # Trong space: lời mời là việc của org gốc.
    in_space = client.get(INVITES, headers=dev(t["lead"], t["space"]))
    assert in_space.status_code in (403, 409)


def test_accept_needs_a_fresh_unlinked_google_account(tenant, engine):
    t = tenant
    client = t["client"]
    _, token = invite(t, role_ids=["reviewer"])
    # Chưa đăng nhập Google (hoặc cookie hết hạn/giả) → 401.
    assert accept(t, token, None).json()["code"] == "signup_ticket_invalid"
    expired = issue_signup_ticket(SESSION_SECRET, sub="sub-x", email="x@example.test", name=None,
                                  now=time.time() - 3600)
    assert accept(t, token, expired).status_code == 401
    forged = issue_signup_ticket("khoa-khac-0123456789abcdef0123456789", sub="sub-x", email="x@example.test",
                                 name=None, now=time.time())
    assert accept(t, token, forged).status_code == 401

    # Tài khoản đã thuộc một người: đăng nhập từ trang mời vào tổ chức của mình, trang báo; nhận lời mời → 409.
    email = f"plain.{t['tag']}@example.test"
    client.put(f"/api/v1/members/{t['plain']}/google-identity", headers=dev(t["admin"], t["org"]), json={"email": email})
    signed = sign_in(client, t["google"], sub=f"sub-plain-{t['tag']}", email=email, next_path="/invite")
    assert signed.headers["location"] == "/invite?account=member" and SESSION_COOKIE in cookies(signed)
    linked = issue_signup_ticket(SESSION_SECRET, sub=f"sub-plain-{t['tag']}", email=email, name=None, now=time.time())
    taken = accept(t, token, linked)
    assert (taken.status_code, taken.json()["code"]) == (409, "google_email_taken")

    # Role của lời mời không còn trong Template → 409 `invite_outdated`, không tạo gì (cả transaction rollback).
    sub, fresh_email = unique("cu", t["tag"])
    ticket = google_ticket(t, sub=sub, email=fresh_email)
    with engine.begin() as conn:
        conn.execute(update(org_invites).where(org_invites.c.token_hash == token_hash(token))
                     .values(role_ids=["role-da-go"]))
    outdated = accept(t, token, ticket)
    assert (outdated.status_code, outdated.json()["code"]) == (409, "invite_outdated")
    with engine.connect() as conn:
        assert conn.execute(select(google_identities).where(google_identities.c.email == fresh_email)).first() is None
        assert conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == t["org"], principals.c.principal_id.like("user-cu-%"))).first() is None
        assert conn.execute(select(org_invites.c.status).where(
            org_invites.c.token_hash == token_hash(token))).scalar_one() == "pending"


def test_two_people_racing_for_one_link_only_one_gets_in(tenant, engine):
    t = tenant
    _, token = invite(t, role_ids=["reviewer"])
    tickets = []
    for prefix in ("dua-a", "dua-b"):
        sub, email = unique(prefix, t["tag"])
        tickets.append(google_ticket(t, sub=sub, email=email))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda ticket: accept(t, token, ticket), tickets))
    assert sorted(response.status_code for response in results) == [200, 404]
    with engine.connect() as conn:
        joined = conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == t["org"], principals.c.principal_id.like("user-dua-%"))).scalars().all()
    assert len(joined) == 1
