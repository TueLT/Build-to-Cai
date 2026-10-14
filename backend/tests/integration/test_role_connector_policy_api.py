"""Ma trận "Policy theo actor" trên PostgreSQL + HTTP (Spec 069).

`_sample_b` seed từ people file local: `user-b-admin` (org-admin, `admin.view` + `role.manage`), `user-b-desk-head`
(desk-manager, `agent.execute` trên `kb-researcher` — agent đọc `ticket_lookup` và ghi `update_desk_ticket` qua
effect). Kiểm: đọc cần `admin.view`; lưu = một Template version; policy role có hiệu lực ngay cho member giữ role với
mã `role_connector_denied`; `null` xóa ô; 409/422; idempotency; sửa role ở tab Danh sách giữ nguyên policy; audit.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from governance.auth.actions import Action, ResourceType
from governance.auth.decision import ReasonCode
from persistence.schema import audit_events
from task_services.platform import Denied, PlatformServices
from template.repository import policy_repository
from test_effect_routing import ORG_B, seed_template
from test_template_platform import CONFIG

ADMIN, HEAD = "user-b-admin", "user-b-desk-head"
V1 = "/api/v1/admin/role-connector-policy"
ROLES = "/api/v1/admin/roles"
READ_UNIT, WRITE_UNIT = "env:MCP_SERVICEDESK_URL", "directory:servicedesk"
WRITE_TOOL = "update_desk_ticket"


def headers(user, key=None):
    return {"X-Dev-User": user, "Idempotency-Key": key or uuid.uuid4().hex}


@pytest.fixture(scope="module")
def policy_env(engine, database_url):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
        seed_template(engine, "_sample_b", ORG_B)
        app = create_app()
        services = PlatformServices(engine, policies=policy_repository(engine))
        app.state.services = services
        with TestClient(app) as client:
            yield client, services


def matrix(client, user=ADMIN):
    response = client.get(V1, headers=headers(user))
    assert response.status_code == 200, response.text[:300]
    return response.json()


def save(client, roles, version=None, key=None):
    version = version if version is not None else matrix(client)["template_version"]
    return client.put(V1, json={"roles": roles, "expected_template_version": version}, headers=headers(ADMIN, key))


def write_decision(services) -> str:
    """`allowed` hoặc mã từ chối của quyết định `tool.execute` trên tool ghi cho desk-head (có audit)."""
    context = services.viewer(HEAD)
    try:
        services.authorize(context, Action.TOOL_EXECUTE, ResourceType.TOOL, WRITE_TOOL)
    except Denied as denied:
        return str(denied)
    return "allowed"


def levels_of(view, role_id):
    return next(role["levels"] for role in view["roles"] if role["role_id"] == role_id)


def test_matrix_shape(policy_env):
    client, _ = policy_env
    view = matrix(client)
    assert view["org_id"] == ORG_B and view["can_manage"] is True
    columns = {column["key"]: column for column in view["columns"]}
    assert set(columns) == {READ_UNIT, WRITE_UNIT}
    assert columns[WRITE_UNIT] == {"key": WRITE_UNIT, "label": "servicedesk", "kind": "other", "product": None,
                                   "tool_ids": [WRITE_TOOL]}
    agent = next(row for row in view["agents"] if row["agent_id"] == "kb-researcher")
    assert agent["cells"][READ_UNIT]["access"] == "read"
    assert agent["cells"][WRITE_UNIT]["access"] == "write"


def test_matrix_needs_admin_view(policy_env):
    client, _ = policy_env
    response = client.get(V1, headers=headers(HEAD))
    assert response.status_code == 403 and response.json()["code"] == "forbidden"
    denied = client.put(V1, json={"roles": {"desk-manager": {WRITE_UNIT: "read"}}, "expected_template_version": 1},
                        headers=headers(HEAD))
    assert denied.status_code == 403


def test_save_applies_policy_and_null_clears_it(policy_env):
    client, services = policy_env
    assert write_decision(services) == "allowed"
    base = matrix(client)["template_version"]
    saved = save(client, {"desk-manager": {WRITE_UNIT: "read", READ_UNIT: "write"}}, base)
    assert saved.status_code == 200, saved.text[:300]
    assert saved.json()["template_version"] == base + 1
    assert levels_of(matrix(client), "desk-manager") == {WRITE_UNIT: "read", READ_UNIT: "write"}
    assert write_decision(services) == ReasonCode.ROLE_CONNECTOR_DENIED.value

    # Sửa role ở tab Danh sách (form không có policy) không làm mất policy.
    role = next(r for r in client.get(ROLES, headers=headers(ADMIN)).json()["roles"] if r["role_id"] == "desk-manager")
    edited = client.put(f"{ROLES}/desk-manager", headers=headers(ADMIN), json={
        "title": role["title"] + " (sửa)", "responsibilities": role["responsibilities"], "reports_to": role["reports_to"],
        "permissions": role["permissions"], "expected_template_version": base + 1})
    assert edited.status_code == 200, edited.text[:300]
    assert levels_of(matrix(client), "desk-manager") == {WRITE_UNIT: "read", READ_UNIT: "write"}

    cleared = save(client, {"desk-manager": {WRITE_UNIT: None, READ_UNIT: None}})
    assert cleared.status_code == 200, cleared.text[:300]
    assert levels_of(matrix(client), "desk-manager") == {}
    assert write_decision(services) == "allowed"
    with services.engine.connect() as conn:
        events = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == ORG_B, audit_events.c.event == "role.connector_policy_updated")).scalars().all()
    assert len(events) >= 2


@pytest.mark.parametrize(("roles", "expected"), [
    ({"desk-manager": {"google:gmail": "read"}}, "không phải đơn vị connector"),
    ({"khong-co": {WRITE_UNIT: "read"}}, "Role không tồn tại"),
])
def test_invalid_cells_are_rejected(policy_env, roles, expected):
    client, _ = policy_env
    base = matrix(client)["template_version"]
    response = save(client, roles, base)
    assert response.status_code == 422 and expected in response.json()["message"], response.text[:300]
    assert matrix(client)["template_version"] == base


def test_bad_level_is_rejected_by_schema(policy_env):
    client, _ = policy_env
    response = save(client, {"desk-manager": {WRITE_UNIT: "admin"}})
    assert response.status_code in (400, 422)


def test_stale_version_conflicts_and_key_replays(policy_env):
    client, _ = policy_env
    base = matrix(client)["template_version"]
    assert save(client, {"desk-manager": {WRITE_UNIT: "none"}}, base - 1).status_code == 409
    key = uuid.uuid4().hex
    first = save(client, {"desk-manager": {WRITE_UNIT: "none"}}, base, key)
    replay = save(client, {"desk-manager": {WRITE_UNIT: "none"}}, base, key)
    assert first.status_code == 200 and replay.json() == first.json()
    assert matrix(client)["template_version"] == base + 1
    assert save(client, {"desk-manager": {WRITE_UNIT: None}}).status_code == 200
