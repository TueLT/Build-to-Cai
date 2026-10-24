"""Quản trị thành viên từ `/members` trên PostgreSQL + HTTP (Spec 061 §3).

Kiểm: quyền (`role.manage`, manager/no-role 403); thêm/sửa/gỡ người = Template version mới, hồ sơ và role đúng,
grant mới hiệu lực; validate (role không có, vòng báo cáo, người giám sát không giữ role); ràng buộc gỡ (chính mình,
đang giám sát agent, còn người báo cáo); agent đổi agent cha và người giám sát; gỡ rồi thêm lại bật lại principal;
concurrency + idempotency; audit.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from datetime import UTC, datetime, timedelta

from sqlalchemy import insert

from persistence.schema import audit_events, principals, user_sessions
from task_services.platform import PlatformServices
from template.repository import policy_repository
from test_effect_routing import ORG_B, seed_template
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORG

ADMIN = "user-sample-admin"
DIRECTOR = "user-sample-director"
V1 = "/api/v1/admin/members"
CONFIG_V1 = "/api/v1/admin/template-config"
NEW = "user-sample-new"


def headers(user, key=None):
    return {"X-Dev-User": user, "Idempotency-Key": key or uuid.uuid4().hex}


@pytest.fixture(scope="module")
def members_env(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        seed_template(engine, "_sample", ORG)
        seed_template(engine, "_sample_b", ORG_B)
        app = create_app()
        services = PlatformServices(engine, policies=policy_repository(engine))
        app.state.services = services
        with TestClient(app) as client:
            yield client, services


def version(client) -> int:
    return client.get(CONFIG_V1, headers=headers(ADMIN)).json()["template_version"]


def member(client, member_id, user=ADMIN):
    response = client.get(f"/api/v1/members/{member_id}", headers={"X-Dev-User": user})
    assert response.status_code == 200, response.text[:300]
    return response.json()


def create(client, member_id=NEW, user=ADMIN, **fields):
    body = {"member_id": member_id, "display_name": "Chuyên viên mới", "role_ids": ["reviewer"],
            "reports_to": "user-sample-manager", "expected_template_version": version(client), **fields}
    return client.post(V1, json=body, headers=headers(user))


def update(client, member_id, user=ADMIN, **fields):
    return client.put(f"{V1}/{member_id}", json={"expected_template_version": version(client), **fields},
                      headers=headers(user))


def delete(client, member_id, user=ADMIN):
    return client.delete(f"{V1}/{member_id}", params={"expected_template_version": version(client)},
                         headers=headers(user))


# --- Quyền ---


@pytest.mark.parametrize("user", [MANAGER, NO_ROLE])
def test_writes_need_role_manage(members_env, user):
    client, _ = members_env
    assert create(client, user=user).status_code == 403
    assert update(client, "user-sample-reviewer-1", user=user, display_name="Tên khác").status_code == 403
    assert delete(client, "user-sample-reviewer-2", user=user).status_code == 403


# --- Thêm / sửa / gỡ ---


def test_create_update_delete_roundtrip(members_env):
    client, services = members_env
    base = version(client)
    created = create(client)
    assert created.status_code == 200, created.text[:300]
    assert created.json()["template_version"] == base + 1 and created.json()["member_id"] == NEW
    added = member(client, NEW)
    assert added["role_ids"] == ["reviewer"] and added["reports_to"] == "user-sample-manager"
    assert added["kind"] == "user" and added["availability"] == "available"
    assert added["position"], "position mặc định lấy từ role đầu tiên"

    # Người mới đăng nhập được và có grant của role (reviewer có source.read trên tool:metrics_query).
    assert services.viewer(NEW).initiator_user_id == NEW

    changed = update(client, NEW, display_name="Chuyên viên (đã sửa)", availability="unavailable",
                     role_ids=["reviewer", "ops-manager"], position="Chuyên viên cao cấp", reports_to=DIRECTOR)
    assert changed.status_code == 200, changed.text[:300]
    after = member(client, NEW)
    assert after["display_name"] == "Chuyên viên (đã sửa)" and after["availability"] == "unavailable"
    assert after["role_ids"] == ["ops-manager", "reviewer"] and after["position"] == "Chuyên viên cao cấp"
    assert after["reports_to"] == DIRECTOR
    # Người khác giữ nguyên qua version mới.
    assert member(client, "user-sample-manager")["role_ids"] == ["ops-manager"]
    assert member(client, "stock-analyst")["supervisor_ref"] == "user-sample-manager"

    session_id = f"ses_{uuid.uuid4().hex}"
    with services.engine.begin() as conn:
        conn.execute(insert(user_sessions).values(
            session_id=session_id, token_hash=f"tok-{uuid.uuid4().hex}", org_id=ORG, principal_id=NEW,
            auth_method="google", expires_at=datetime.now(UTC) + timedelta(days=1)))
    removed = delete(client, NEW)
    assert removed.status_code == 200, removed.text[:300]
    # Spec 113 §7: phiên đăng nhập của người bị gỡ bị thu hồi.
    with services.engine.connect() as conn:
        assert conn.execute(select(user_sessions.c.revoked_at).where(
            user_sessions.c.session_id == session_id)).scalar_one() is not None
    listing = client.get("/api/v1/members", headers={"X-Dev-User": ADMIN}).json()["items"]
    assert NEW not in {item["member_id"] for item in listing}
    # Principal bị vô hiệu: không còn đăng nhập được.
    assert client.get("/api/v1/members", headers={"X-Dev-User": NEW}).status_code == 403
    with services.engine.connect() as conn:
        assert conn.execute(select(principals.c.status).where(principals.c.org_id == ORG, principals.c.principal_id == NEW)).scalar_one() == "disabled"
        events = {row.event for row in conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG, audit_events.c.resource_id == NEW))}
    assert {"member.created", "member.updated", "member.deleted"} <= events


def test_recreating_deleted_member_reactivates_principal(members_env):
    client, services = members_env
    assert create(client, "user-sample-comeback").status_code == 200
    assert delete(client, "user-sample-comeback").status_code == 200
    again = create(client, "user-sample-comeback", display_name="Quay lại")
    assert again.status_code == 200, again.text[:300]
    assert member(client, "user-sample-comeback")["display_name"] == "Quay lại"
    assert services.viewer("user-sample-comeback").initiator_user_id == "user-sample-comeback"
    assert delete(client, "user-sample-comeback").status_code == 200


def test_create_conflicts(members_env):
    client, _ = members_env
    assert create(client, "user-sample-manager").status_code == 409  # đã là người của org
    assert create(client, "stock-analyst").status_code == 409  # đã là agent
    assert create(client, "user-b-desk-head").status_code == 409  # định danh của org khác
    assert create(client, "user-sample-x", role_ids=["role-khong-co"]).status_code == 422
    assert create(client, "user-sample-y", reports_to="stock-analyst").status_code == 422  # người không báo cáo cho agent
    assert create(client, "user-sample-z", reports_to="user-khong-co").status_code == 422


# --- Validate và ràng buộc ---


def test_reporting_cycle_is_rejected(members_env):
    client, _ = members_env
    # director không báo cáo cho ai; cho director báo cáo cho reviewer-1 (cấp dưới của manager) tạo vòng.
    response = update(client, DIRECTOR, reports_to="user-sample-reviewer-1")
    assert response.status_code == 422 and "vòng báo cáo" in response.json()["message"]


def test_delete_guards(members_env):
    client, _ = members_env
    own = delete(client, ADMIN)
    assert own.status_code == 409 and "chính mình" in own.json()["message"]
    supervisor = delete(client, "user-sample-manager")
    assert supervisor.status_code == 409 and "stock-analyst" in supervisor.json()["message"]
    boss = delete(client, DIRECTOR)
    assert boss.status_code == 409 and "báo cáo" in boss.json()["message"]
    assert delete(client, "stock-analyst").status_code == 404  # agent không gỡ ở đây
    assert delete(client, "user-khong-co").status_code == 404


def test_cannot_remove_own_admin_role(members_env):
    client, _ = members_env
    response = update(client, ADMIN, role_ids=[])
    assert response.status_code == 409 and "quản trị" in response.json()["message"]


def test_removing_role_of_supervisor_is_rejected(members_env):
    client, _ = members_env
    # user-sample-manager đang giám sát agent role ops-manager; bỏ role đó làm người giám sát không hợp lệ.
    response = update(client, "user-sample-manager", role_ids=[])
    assert response.status_code == 422 and "ops-manager" in response.json()["message"]


# --- Agent: agent cha và người giám sát ---


def test_agent_reports_to_and_supervisor(members_env):
    client, _ = members_env
    response = update(client, "policy-reader", reports_to="sample-orchestrator")
    assert response.status_code == 200, response.text[:300]
    assert member(client, "policy-reader")["reports_to"] == "sample-orchestrator"
    config = client.get(CONFIG_V1, headers=headers(ADMIN)).json()["content"]
    assert next(a for a in config["agents"] if a["member_id"] == "policy-reader")["reports_to"] == "sample-orchestrator"
    # Vòng báo cáo giữa agent bị từ chối.
    cycle = update(client, "sample-orchestrator", reports_to="policy-reader")
    assert cycle.status_code == 422, cycle.text[:300]
    # Người giám sát phải giữ supervisor_role của agent.
    wrong = update(client, "stock-analyst", supervisor_id="user-sample-reviewer-1")
    assert wrong.status_code == 422 and "ops-manager" in wrong.json()["message"]
    # Agent không nhận trường của người.
    assert update(client, "stock-analyst", display_name="Tên khác").status_code == 422


# --- Concurrency, idempotency ---


def test_stale_version_and_idempotent_replay(members_env):
    client, _ = members_env
    stale = client.post(V1, json={"member_id": "user-sample-stale", "display_name": "Cũ",
                                  "expected_template_version": version(client) - 1}, headers=headers(ADMIN))
    assert stale.status_code == 409
    body = {"member_id": "user-sample-idem", "display_name": "Idem", "expected_template_version": version(client)}
    key = uuid.uuid4().hex
    first = client.post(V1, json=body, headers=headers(ADMIN, key))
    replay = client.post(V1, json=body, headers=headers(ADMIN, key))
    assert first.status_code == 200 and replay.status_code == 200 and first.json() == replay.json()
    assert version(client) == first.json()["template_version"]
    assert delete(client, "user-sample-idem").status_code == 200
