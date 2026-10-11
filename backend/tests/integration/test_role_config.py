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
            "permissions": [{"action": "tool.execute", "resource": "tool:metrics_query"}],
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
