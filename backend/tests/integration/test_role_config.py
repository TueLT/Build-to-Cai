"""Tab Role config trên PostgreSQL + HTTP (Spec 056).

`_sample` + `_sample_b` seed từ people file local (`user-sample-admin`/`user-b-admin` giữ role
`org-admin`, được cấp `role.manage` trên org của mình). Kiểm:

- quyền: đọc cần `admin.view` (admin org mình 200; manager/no-role 403); org lấy từ record principal
  nên admin mỗi org chỉ thao tác trên org của mình;
- CRUD: tạo/sửa/xóa role mỗi lần ghi một Template version mới, member + role membership giữ nguyên
  qua version; `can_manage` đúng theo quyền;
- concurrency + idempotency: `expected_template_version` lệch → 409; cùng Idempotency-Key → replay
  cùng receipt, không tăng version;
- validate: `tool.execute` theo role → 422; trùng role_id/agent → 409; xóa role còn member giữ hay
  đang cấp `role.manage` → 409;
- gán người/agent đi kèm lần lưu: listing trả people/agents per role + available; gán người →
  membership của version mới (version cũ bất biến); gán agent = chuyển `supervisor_role`, gỡ agent
  không kèm role đích → 422; principal không tồn tại/không phải người → 422;
- audit `role.created`/`role.updated`/`role.deleted`; grant mới có hiệu lực ngay cho member giữ role.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from api.main import create_app
from governance.auth.actions import Action, ResourceType
from governance.auth.decision import Authorization
from persistence.schema import audit_events, role_memberships, template_versions
from task_services.platform import PlatformServices
from template.repository import policy_repository
from test_effect_routing import ORG_B, seed_template
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORG

ADMIN, ADMIN_B = "user-sample-admin", "user-b-admin"
V1 = "/api/v1/admin/roles"


def headers(user, key=None):
    return {"X-Dev-User": user, "Idempotency-Key": key or uuid.uuid4().hex}


@pytest.fixture(scope="module")
def roles_env(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        base_version = seed_template(engine, "_sample", ORG)
        seed_template(engine, "_sample_b", ORG_B)
        app = create_app()
        services = PlatformServices(engine, policies=policy_repository(engine))
        app.state.services = services
        with TestClient(app) as client:
            yield client, services, base_version


def listing(client, user=ADMIN):
    response = client.get(V1, headers=headers(user))
    assert response.status_code == 200, response.text[:300]
    return response.json()


def current_version(client) -> int:
    return listing(client)["template_version"]


def role_of(view, role_id):
    return next(role for role in view["roles"] if role["role_id"] == role_id)


# --- Quyền đọc (admin.view) ---


def test_listing_shape_and_can_manage(roles_env):
    client, _, base_version = roles_env
    view = listing(client)
    assert view["org_id"] == ORG and view["template_version"] == base_version
    assert view["can_manage"] is True
    assert {"org-admin", "ops-manager", "reviewer"} <= {role["role_id"] for role in view["roles"]}
    admin = role_of(view, "org-admin")
    assert {"action": "role.manage", "resource": f"org:{ORG}"} in admin["permissions"]


@pytest.mark.parametrize("user", [MANAGER, NO_ROLE])
def test_listing_needs_admin_view(roles_env, user):
    client, _, _ = roles_env
    response = client.get(V1, headers=headers(user))
    assert response.status_code == 403 and response.json()["code"] == "forbidden"


def test_admin_of_other_org_only_sees_own_org(roles_env):
    client, _, _ = roles_env
    view = listing(client, ADMIN_B)
    assert view["org_id"] == ORG_B and view["can_manage"] is True
    assert all(p["resource"] != f"org:{ORG}" for role in view["roles"] for p in role["permissions"])


def test_listing_includes_assignments_and_available(roles_env):
    """Mỗi role trả người giữ (role_memberships) + agent có supervisor_role = role, kèm danh sách gán được."""
    client, _, _ = roles_env
    view = listing(client)
    ops = role_of(view, "ops-manager")
    assert {person["id"] for person in ops["people"]} == {"user-sample-manager"}
    assert {agent["id"] for agent in ops["agents"]} == {"sample-orchestrator", "stock-analyst", "policy-reader"}
    reviewer = role_of(view, "reviewer")
    assert {person["id"] for person in reviewer["people"]} == {"user-sample-reviewer-1", "user-sample-reviewer-2"}
    assert reviewer["agents"] == []
    people_ids = {person["id"] for person in view["available_people"]}
    assert {"user-sample-admin", "user-sample-no-role"} <= people_ids
    assert all(not person_id.startswith("sample-") for person_id in people_ids)  # không lẫn agent vào người
    assert {agent["id"] for agent in view["available_agents"]} == {"sample-orchestrator", "stock-analyst", "policy-reader"}


# --- Ghi (role.manage): tạo / sửa / xóa = Template version mới ---


def test_create_update_delete_roundtrip(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    body = {"role_id": "role-moi", "title": "Role mẫu", "responsibilities": "Mô tả tổng hợp",
            "reports_to": "ops-manager",
            "permissions": [{"action": "agent.read", "resource": "agent:sample-orchestrator"}],
            "expected_template_version": base}
    created = client.post(V1, json=body, headers=headers(ADMIN))
    assert created.status_code == 200, created.text[:300]
    assert created.json() == {"role_id": "role-moi", "template_version": base + 1,
                              "digest": created.json()["digest"]}
    assert role_of(listing(client), "role-moi")["reports_to"] == "ops-manager"

    # Sửa: replace permissions — version mới nữa, role khác không đổi.
    update = {"title": "Role mẫu (sửa)", "responsibilities": "", "reports_to": None,
              "permissions": [{"action": "agent.execute", "resource": "agent:sample-orchestrator"}],
              "expected_template_version": base + 1}
    updated = client.put(f"{V1}/role-moi", json=update, headers=headers(ADMIN))
    assert updated.status_code == 200, updated.text[:300]
    assert updated.json()["template_version"] == base + 2
    view = listing(client)
    assert role_of(view, "role-moi")["permissions"] == [
        {"action": "agent.execute", "resource": "agent:sample-orchestrator"}]

    # Xóa: role mới không còn member/tham chiếu → version mới, listing không còn role.
    deleted = client.delete(f"{V1}/role-moi", params={"expected_template_version": base + 2},
                            headers=headers(ADMIN))
    assert deleted.status_code == 200, deleted.text[:300]
    assert deleted.json()["template_version"] == base + 3
    assert "role-moi" not in {role["role_id"] for role in listing(client)["roles"]}


def test_grant_from_new_role_takes_effect_after_save(roles_env):
    client, services, _ = roles_env
    base = current_version(client)
    body = {"role_id": "role-doc", "title": "Role chỉ đọc", "permissions": [
        {"action": "agent.read", "resource": "agent:stock-analyst"}], "expected_template_version": base}
    assert client.post(V1, json=body, headers=headers(ADMIN)).status_code == 200
    # Gắn member vào role mới ở version vừa ghi (seed people chỉ chạy lúc seed; Spec 056 không sửa member).
    with services.engine.begin() as conn:
        conn.execute(insert(role_memberships).values(
            org_id=ORG, template_version=base + 1, principal_id=NO_ROLE, role_id="role-doc"))
    context = services.viewer(NO_ROLE)
    decision = services.authorize(context, Action.AGENT_READ, ResourceType.AGENT, "stock-analyst")
    assert decision.authorization is Authorization.ALLOW
    # Xóa role khi member còn giữ → 409 nêu rõ member; version chưa đổi.
    denied = client.delete(f"{V1}/role-doc", params={"expected_template_version": base + 1},
                           headers=headers(ADMIN))
    assert denied.status_code == 409 and NO_ROLE in denied.json()["message"]
    assert current_version(client) == base + 1


# --- Gán người/agent đi kèm lần lưu ---


def test_update_assigns_people_and_agents_in_one_version(roles_env):
    client, services, _ = roles_env
    engine = services.engine
    base = current_version(client)
    body = {"role_id": "role-phan-loai", "title": "Phân loại hàng", "permissions": [
        {"action": "agent.read", "resource": "agent:stock-analyst"}],
        "people": ["user-sample-no-role"], "agents": ["stock-analyst"],
        "expected_template_version": base}
    created = client.post(V1, json=body, headers=headers(ADMIN))
    assert created.status_code == 200, created.text[:300]
    view = listing(client)
    role = role_of(view, "role-phan-loai")
    assert {person["id"] for person in role["people"]} == {"user-sample-no-role"}
    assert {agent["id"] for agent in role["agents"]} == {"stock-analyst"}
    # Gán agent là chuyển supervisor_role: ops-manager không còn stock-analyst.
    assert {agent["id"] for agent in role_of(view, "ops-manager")["agents"]} == {"sample-orchestrator", "policy-reader"}
    # role_memberships của version mới: thêm đúng một dòng, dòng cũ giữ nguyên (version base bất biến).
    with engine.connect() as conn:
        def memberships(version):
            return set(conn.execute(select(role_memberships.c.principal_id, role_memberships.c.role_id).where(
                role_memberships.c.org_id == ORG, role_memberships.c.template_version == version)).all())
        old, new = memberships(base), memberships(base + 1)
    assert old <= new
    assert new - old == {("user-sample-no-role", "role-phan-loai")}
    # Grant có hiệu lực ngay: người vừa gán đọc được agent trong quyền của role.
    context = services.viewer(NO_ROLE)
    decision = services.authorize(context, Action.AGENT_READ, ResourceType.AGENT, "stock-analyst")
    assert decision.authorization is Authorization.ALLOW


def test_update_remove_person_clears_membership_in_new_version(roles_env):
    client, services, _ = roles_env
    engine = services.engine
    base = current_version(client)
    body = {"title": "Chuyên viên rà soát tồn kho", "responsibilities": "Kiểm tra thực tế các mặt hàng",
            "reports_to": "ops-manager",
            "permissions": [{"action": "source.read", "resource": "tool:read_metrics"}],
            "people": ["user-sample-reviewer-1"],  # gỡ reviewer-2 khỏi role
            "expected_template_version": base}
    updated = client.put(f"{V1}/reviewer", json=body, headers=headers(ADMIN))
    assert updated.status_code == 200, updated.text[:300]
    view = listing(client)
    assert {person["id"] for person in role_of(view, "reviewer")["people"]} == {"user-sample-reviewer-1"}
    with engine.connect() as conn:
        def holders(version):
            return set(conn.execute(select(role_memberships.c.principal_id).where(
                role_memberships.c.org_id == ORG, role_memberships.c.template_version == version,
                role_memberships.c.role_id == "reviewer")).scalars())
        assert holders(base) == {"user-sample-reviewer-1", "user-sample-reviewer-2"}  # version cũ bất biến
        assert holders(base + 1) == {"user-sample-reviewer-1"}


def test_remove_agent_requires_move_target_then_moves(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    permissions = [{"action": p["action"], "resource": p["resource"]}
                   for p in role_of(listing(client), "ops-manager")["permissions"]]
    # Gỡ policy-reader khỏi ops-manager mà không chỉ role đích → 422 nêu rõ agent, version chưa đổi.
    orphan = {"title": "Trưởng vận hành kho",
              "permissions": permissions,
              "agents": ["sample-orchestrator"], "expected_template_version": base}
    denied = client.put(f"{V1}/ops-manager", json=orphan, headers=headers(ADMIN))
    assert denied.status_code == 422 and "policy-reader" in denied.json()["message"]
    assert current_version(client) == base
    # Có `agent_moves` → gỡ được: policy-reader chuyển sang reviewer, agent khác giữ nguyên.
    move = {"title": "Trưởng vận hành kho", "permissions": permissions,
            "agents": ["sample-orchestrator"], "agent_moves": {"policy-reader": "reviewer"},
            "expected_template_version": base}
    moved = client.put(f"{V1}/ops-manager", json=move, headers=headers(ADMIN))
    assert moved.status_code == 200, moved.text[:300]
    view = listing(client)
    assert {agent["id"] for agent in role_of(view, "ops-manager")["agents"]} == {"sample-orchestrator"}
    assert {agent["id"] for agent in role_of(view, "reviewer")["agents"]} == {"policy-reader"}


def test_unknown_person_and_agent_member_are_rejected(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    unknown = {"role_id": "role-sai-nguoi", "title": "Sai người", "people": ["user-khong-ton-tai"],
               "expected_template_version": base}
    response = client.post(V1, json=unknown, headers=headers(ADMIN))
    assert response.status_code == 422 and "user-khong-ton-tai" in response.json()["message"]
    # Agent member không phải người: không gán vào role người được.
    agent_as_person = {"role_id": "role-sai-nguoi", "title": "Sai người", "people": ["sample-orchestrator"],
                       "expected_template_version": base}
    response = client.post(V1, json=agent_as_person, headers=headers(ADMIN))
    assert response.status_code == 422 and "không phải người" in response.json()["message"]
    # Agent không tồn tại trong Template → 422.
    update = {"title": "Phân loại hàng", "agents": ["agent-khong-co"], "expected_template_version": base}
    response = client.put(f"{V1}/role-phan-loai", json=update, headers=headers(ADMIN))
    assert response.status_code == 422 and "agent-khong-co" in response.json()["message"]
    assert current_version(client) == base


# --- Concurrency, idempotency, validate ---


def test_stale_expected_version_is_conflict(roles_env):
    client, _, _ = roles_env
    stale = {"role_id": "role-moi", "title": "Role mẫu", "expected_template_version": current_version(client) - 1}
    response = client.post(V1, json=stale, headers=headers(ADMIN))
    assert response.status_code == 409, response.text


def test_same_idempotency_key_replays_same_receipt(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    body = {"role_id": "role-idem", "title": "Role idem", "expected_template_version": base}
    key = uuid.uuid4().hex
    first = client.post(V1, json=body, headers=headers(ADMIN, key))
    replay = client.post(V1, json=body, headers=headers(ADMIN, key))
    assert first.status_code == 200 and replay.status_code == 200
    assert first.json() == replay.json()
    # Version không tăng thêm ở lần replay.
    assert current_version(client) == first.json()["template_version"]


def test_duplicate_role_id_and_agent_namespace(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    for role_id in ("org-admin", "sample-orchestrator"):
        body = {"role_id": role_id, "title": "Trùng", "expected_template_version": base}
        response = client.post(V1, json=body, headers=headers(ADMIN))
        assert response.status_code == 409, (role_id, response.text)
        assert "đã tồn tại" in response.json()["message"] or "agent" in response.json()["message"]


def test_tool_execute_by_role_is_rejected(roles_env):
    client, _, _ = roles_env
    body = {"role_id": "role-tool", "title": "Role tool",
            "permissions": [{"action": "tool.execute", "resource": "tool:read_metrics"}],
            "expected_template_version": current_version(client)}
    response = client.post(V1, json=body, headers=headers(ADMIN))
    assert response.status_code == 422 and "tool.execute không khai theo role" in response.json()["message"]


def test_delete_role_that_grants_role_manage_is_protected(roles_env):
    client, _, _ = roles_env
    response = client.delete(f"{V1}/org-admin", params={"expected_template_version": current_version(client)},
                             headers=headers(ADMIN))
    assert response.status_code == 409 and "role.manage" in response.json()["message"]


def test_write_needs_role_manage(roles_env):
    client, _, _ = roles_env
    base = current_version(client)
    body = {"role_id": "role-moi", "title": "Role mẫu", "expected_template_version": base}
    assert client.post(V1, json=body, headers=headers(MANAGER)).status_code == 403
    assert client.put(f"{V1}/ops-manager", json={"title": "Sửa", "expected_template_version": base},
                      headers=headers(MANAGER)).status_code == 403
    assert client.delete(f"{V1}/reviewer", params={"expected_template_version": base},
                         headers=headers(MANAGER)).status_code == 403
    # Org A không đổi sau các lần ghi bị từ chối.
    assert current_version(client) == base


# --- Audit + bất biến version ---


def test_role_changes_are_audited_and_versions_immutable(roles_env, engine):
    client, _, _ = roles_env
    with engine.connect() as conn:
        events = set(conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG,
            audit_events.c.event.in_(("role.created", "role.updated", "role.deleted")))).scalars())
        assert {"role.created", "role.updated", "role.deleted"} <= events
        # Version bất biến: lịch sử từ đầu tới version hiện hành liên tục, không thiếu không sửa.
        all_versions = conn.execute(select(template_versions.c.version).where(
            template_versions.c.org_id == ORG).order_by(template_versions.c.version)).scalars().all()
        assert all_versions == list(range(1, len(all_versions) + 1))
        assert len(all_versions) >= current_version(client)
