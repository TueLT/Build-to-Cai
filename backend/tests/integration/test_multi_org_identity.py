"""Một người ở nhiều org, agent cùng id ở nhiều org (Spec 087 §7, giai đoạn 2 bước 1) trên PostgreSQL + HTTP thật.

Hai org gốc `org-mo-a`, `org-mo-b` dựng từ cùng Template `_sample` (cùng id agent) + một phòng. `user-mo-both` ở cả
hai org với role khác nhau; header `X-CAI-Org` chọn org của request, chỉ trong các org người đó là thành viên.
"""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from api.main import create_app
from persistence.schema import audit_events, notifications, orgs, principals, template_current
from task_services.member_admin import reactivate_or_reject
from task_services.org_context import acting_in_org
from task_services.platform import Conflict, PlatformServices
from task_services.rooms import (current_room, ensure_room_conversation, notify_mentions, room_conversation_id,
                                 room_member_ids)
from template.loader import check_template
from template.model import Template
from template.people import MemberProfile
from template.repository import current_pin, load_members, policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES, load_template_dir

REPO = Path(__file__).resolve().parents[3]
ORG_A, ORG_B = "org-mo-a", "org-mo-b"
BOTH, ONLY_A, ADMIN_B = "user-mo-both", "user-mo-only-a", "user-mo-admin-b"
LEAD = "sample-orchestrator"
ROOM = "phong-chung"


def template_for(org: str) -> Template:
    content = load_template_dir(FIXTURE_TEMPLATES / "_sample", org_id=org).model_dump(mode="json")
    content["rooms"] = [{"id": ROOM, "name": "Phòng chung", "roles": ["ops-manager", "org-admin"], "agents": [LEAD],
                         "lead": LEAD}]
    return check_template(Template.model_validate(content))


def user(principal_id: str, name: str, roles: list[str]) -> MemberProfile:
    return MemberProfile(principal_id=principal_id, kind="user", display_name=name, position="Người mẫu",
                         responsibilities="", reports_to_principal_id=None, supervisor_principal_id=None,
                         availability="available", role_ids=tuple(roles))


def seed(engine, org: str, people: tuple[MemberProfile, ...], supervisor: str) -> None:
    template = template_for(org)
    agents = tuple(MemberProfile(principal_id=a.member_id, kind="agent", display_name=a.display_name,
                                 position=a.position, responsibilities="", reports_to_principal_id=None,
                                 supervisor_principal_id=supervisor, availability="available", role_ids=())
                   for a in template.agents)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == org)).scalar_one_or_none()
    TemplateStore(engine).seed(template, people + agents, created_by="test", force_new_version=seeded is not None)


def seed_both(engine, *, name_in_b: str = "Người hai org") -> None:
    seed(engine, ORG_A, (user(BOTH, "Người hai org", ["ops-manager"]), user(ONLY_A, "Chỉ ở A", ["ops-manager"])), BOTH)
    seed(engine, ORG_B, (user(BOTH, name_in_b, ["reviewer"]), user(ADMIN_B, "Quản trị B", ["org-admin"])), ADMIN_B)


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(REPO / "configs"))
    seed_both(engine)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as test_client:
        yield test_client, services


def h(principal: str, org: str | None = None) -> dict[str, str]:
    headers = {"X-Dev-User": principal, "Idempotency-Key": uuid.uuid4().hex}
    return headers | ({"X-CAI-Org": org} if org else {})


def test_same_agent_ids_and_person_live_in_both_orgs(client, engine):
    """Khóa (principal_id, org_id): seed cùng Template vào org thứ hai không còn `PrincipalConflict`; policy mỗi org chỉ có
    member của chính nó (không trùng member khi người/agent cùng id ở org khác)."""
    api, services = client
    with engine.connect() as conn:
        rows = conn.execute(select(principals.c.principal_id, principals.c.org_id).where(
            principals.c.principal_id.in_([BOTH, LEAD]))).all()
    assert {(row.principal_id, row.org_id) for row in rows} >= {(BOTH, ORG_A), (BOTH, ORG_B), (LEAD, ORG_A),
                                                                  (LEAD, ORG_B)}
    for org in (ORG_A, ORG_B):
        with engine.connect() as conn:
            members = [member.principal_id for member in load_members(conn, org, current_pin(conn, org).version)]
        assert len(members) == len(set(members)) and BOTH in members and LEAD in members
        response = api.get("/api/v1/agents", headers=h(BOTH, org))
        assert response.status_code == 200, response.text


def test_header_selects_org_among_memberships(client):
    api, _ = client
    listing = api.get("/api/v1/auth/memberships", headers=h(BOTH)).json()["items"]
    assert [(item["org_id"], item["current"]) for item in listing] == [(ORG_A, True), (ORG_B, False)]
    assert api.get("/api/v1/auth/me", headers=h(BOTH)).json()["org_id"] == ORG_A

    assert api.get("/api/v1/auth/me", headers=h(BOTH, ORG_B)).json()["org_id"] == ORG_B
    listing = api.get("/api/v1/auth/memberships", headers=h(BOTH, ORG_B)).json()["items"]
    assert [item["org_id"] for item in listing if item["current"]] == [ORG_B]

    only = api.get("/api/v1/auth/memberships", headers=h(ONLY_A)).json()["items"]
    assert [item["org_id"] for item in only] == [ORG_A]


def test_header_for_an_org_the_person_is_not_in_is_denied_and_audited(client, engine):
    api, _ = client
    for org in (ORG_B, "org-khong-co"):
        response = api.get("/api/v1/auth/me", headers=h(ONLY_A, org))
        assert response.status_code == 403
        assert "org_not_member" in response.json()["message"]
    with engine.connect() as conn:
        reasons = conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.actor_id == ONLY_A, audit_events.c.event == "authorization:identity")).scalars().all()
    assert reasons.count("org_not_member") >= 2
    # Bộ chuyển org vẫn trả danh sách khi org đang chọn không còn hợp lệ: web dùng nó để về org gốc.
    listing = api.get("/api/v1/auth/memberships", headers=h(ONLY_A, ORG_B))
    assert listing.status_code == 200 and [i["current"] for i in listing.json()["items"]] == [False]


def test_display_name_and_roles_are_per_org(client, engine):
    api, _ = client
    seed_both(engine, name_in_b="Tên ở B")
    assert api.get("/api/v1/auth/me", headers=h(BOTH)).json()["display_name"] == "Người hai org"
    assert api.get("/api/v1/auth/me", headers=h(BOTH, ORG_B)).json()["display_name"] == "Tên ở B"
    with engine.connect() as conn:
        # BOTH giữ role của phòng ở A (ops-manager), không ở B (reviewer).
        assert room_member_ids(conn, ORG_A, ROOM) == sorted([BOTH, ONLY_A])
        assert room_member_ids(conn, ORG_B, ROOM) == [ADMIN_B]


def test_mention_uses_the_author_name_of_the_room_org(client, engine):
    seed_both(engine, name_in_b="Tên ở B")
    with engine.begin() as conn:
        _, room = current_room(conn, ORG_A, ROOM)
        conversation = ensure_room_conversation(conn, ORG_A, room)
        message_id = f"msg_{uuid.uuid4().hex}"
        notified = notify_mentions(conn, org_id=ORG_A, conversation_id=conversation, message_id=message_id,
                                   author_id=BOTH, addressed_to=[f"user:{ONLY_A}"])
        summary = conn.execute(select(notifications.c.summary).where(
            notifications.c.notification_id == f"ntf:mention:{message_id}:{ONLY_A}")).scalar_one()
    assert conversation == room_conversation_id(ORG_A, ROOM) and notified == [ONLY_A]
    assert summary.startswith("Người hai org nhắc bạn")


def test_admin_cannot_pull_in_a_person_of_another_org_tree(client, engine):
    """Admin của org-mo-b thêm `user-mo-only-a` (người của cây org khác) → 409; trong cùng cây (org con của org-mo-a) thì
    thêm được người của org cha, còn id của agent vẫn là xung đột."""
    api, _ = client
    version = api.get("/api/v1/admin/template-config", headers=h(ADMIN_B)).json()["template_version"]
    response = api.post("/api/v1/admin/members", headers=h(ADMIN_B), json={
        "member_id": ONLY_A, "display_name": "Chỉ ở A", "role_ids": ["reviewer"], "expected_template_version": version})
    assert response.status_code == 409 and "đã được dùng" in response.json()["message"]

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(insert(orgs).values(org_id="org-mo-a-space", parent_org_id=ORG_A, name="Space của A",
                                             created_by="test"))
            reactivate_or_reject(conn, "org-mo-a-space", BOTH, "Người hai org")
            for member in (ADMIN_B, LEAD):
                with pytest.raises(Conflict):
                    reactivate_or_reject(conn, "org-mo-a-space", member, "x")
        finally:
            transaction.rollback()


def test_worker_and_explicit_org_resolve_the_run_org(client):
    """Ngoài request HTTP (worker): org của lượt (`acting_in_org`) hoặc org truyền thẳng chọn org của requester."""
    _, services = client
    assert services.viewer(BOTH).org_id == ORG_A
    assert services.viewer(BOTH, ORG_B).org_id == ORG_B
    with acting_in_org(ORG_B):
        assert services.viewer(BOTH).org_id == ORG_B
    assert services.viewer(BOTH).org_id == ORG_A


def test_dev_personas_list_people_per_root_org_with_template_and_role_titles(client):
    test_client, _ = client
    response = test_client.get("/api/v1/auth/dev-personas")
    assert response.status_code == 200
    groups = {group["org_id"]: group for group in response.json()["items"]}
    assert {ORG_A, ORG_B} <= set(groups)
    titles = {role.role_id: role.title for role in template_for(ORG_A).roles}
    people_a = {person["principal_id"]: person for person in groups[ORG_A]["people"]}
    assert set(people_a) == {BOTH, ONLY_A}
    assert people_a[BOTH] == {"principal_id": BOTH, "display_name": "Người hai org", "roles": [titles["ops-manager"]]}
    people_b = {person["principal_id"]: person["roles"] for person in groups[ORG_B]["people"]}
    assert people_b[BOTH] == [titles["reviewer"]] and people_b[ADMIN_B] == [titles["org-admin"]]
    assert groups[ORG_A]["template_name"] == template_for(ORG_A).name
    # Agent không phải người mẫu.
    assert LEAD not in people_a


def test_dev_personas_are_hidden_when_dev_identity_is_off(client, monkeypatch):
    test_client, _ = client
    monkeypatch.delenv("CAI_DEV_IDENTITY")
    response = test_client.get("/api/v1/auth/dev-personas")
    assert response.status_code == 404
    assert response.json()["code"] == "dev_identity_disabled"
