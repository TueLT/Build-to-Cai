"""Cấu hình Template trong `/admin/` trên PostgreSQL + HTTP (Spec 061 §2).

`_sample` + `_sample_b` seed từ people file local (`user-sample-admin`/`user-b-admin` giữ role `org-admin`, có
`role.manage` và `agent.configure` trên agent của org mình). Kiểm:

- quyền: đọc/ghi cần `role.manage` (manager/no-role 403), org lấy từ principal nên admin mỗi org chỉ thấy org mình;
- lưu = Template version mới: đổi văn bản, instructions agent, skill, corpus, effect, rule, trigger; đọc lại đúng;
- khóa: không thêm/bớt agent, không đổi `disabled`, không thêm/bớt hay đổi kết nối tool; chỉ mô tả tool sửa được;
- validate: tham chiếu hỏng → 422 `invalid_configuration` kèm đường dẫn; không đổi gì → 422 `no_changes`;
- concurrency + idempotency: `expected_template_version` lệch → 409; cùng Idempotency-Key → replay, không tăng version;
- `triggers` đồng bộ routine; audit `template_config.saved`;
- `roles` + `people` (người, role được gắn, người giám sát) lưu cùng một version: grant mới hiệu lực ngay, người bị gỡ
  chuyển `disabled`, chặn gỡ role còn người giữ, tự gỡ mình và người quản trị cuối.

Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import copy
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from api.main import create_app
from governance.auth.actions import Action, ResourceType
from governance.auth.decision import Authorization
from persistence.schema import audit_events, principals, routines
from task_services.platform import PlatformServices
from template.repository import policy_repository
from test_effect_routing import ORG_B, seed_template
from test_template_platform import CONFIG, MANAGER, NO_ROLE, ORG

ADMIN, ADMIN_B = "user-sample-admin", "user-b-admin"
V1 = "/api/v1/admin/template-config"


def headers(user, key=None):
    return {"X-Dev-User": user, "Idempotency-Key": key or uuid.uuid4().hex}


@pytest.fixture(scope="module")
def config_env(engine, database_url):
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


def view(client, user=ADMIN):
    response = client.get(V1, headers=headers(user))
    assert response.status_code == 200, response.text[:300]
    return response.json()


def save(client, version, user=ADMIN, key=None, **sections):
    return client.put(V1, json={"expected_template_version": version, **sections}, headers=headers(user, key))


def by_id(items, key, value):
    return next(item for item in items if item[key] == value)


# --- Quyền ---


def test_view_shape(config_env):
    client, _ = config_env
    current = view(client)
    assert current["org_id"] == ORG and current["template_version"] >= 1
    content = current["content"]
    assert {"sample-orchestrator", "stock-analyst", "policy-reader"} <= {a["member_id"] for a in content["agents"]}
    assert content["triggers"][0]["trigger_id"] == "daily-stock-review"
    assert "AGENTS" in current["content"]["shared_instructions"] or content["shared_instructions"] is not None
    assert "model-specialist" in current["options"]["model_refs"]
    assert "knowledge_search" in current["options"]["builtin_tools"]
    assert {role["role_id"] for role in current["options"]["roles"]} >= {"org-admin", "ops-manager"}
    assert "tool_manifests" not in content and {"roles", "people"} <= content.keys()


@pytest.mark.parametrize("user", [MANAGER, NO_ROLE])
def test_view_and_save_need_role_manage(config_env, user):
    client, _ = config_env
    assert client.get(V1, headers=headers(user)).status_code == 403
    assert save(client, 1, user=user, name="Tên mới").status_code == 403


def test_admin_of_other_org_only_sees_own_org(config_env):
    client, _ = config_env
    other = view(client, ADMIN_B)
    assert other["org_id"] == ORG_B
    assert {a["member_id"] for a in other["content"]["agents"]}.isdisjoint({"stock-analyst"})


# --- Lưu = Template version mới ---


def test_save_text_sections_creates_new_version_and_audit(config_env):
    client, services = config_env
    base = view(client)
    response = save(client, base["template_version"], description="Mô tả sửa từ admin",
                    shared_instructions="# Quy ước chung\nTrả lời ngắn gọn.\n")
    assert response.status_code == 200, response.text[:300]
    receipt = response.json()
    assert receipt["template_version"] == base["template_version"] + 1
    assert sorted(receipt["changed_sections"]) == ["description", "shared_instructions"]
    after = view(client)
    assert after["template_version"] == receipt["template_version"] and after["digest"] == receipt["digest"]
    assert after["content"]["description"] == "Mô tả sửa từ admin"
    assert after["content"]["shared_instructions"].startswith("# Quy ước chung")
    # Mục không gửi giữ nguyên.
    assert after["content"]["agents"] == base["content"]["agents"]
    with services.engine.connect() as conn:
        events = conn.execute(select(audit_events.c.reason_code, audit_events.c.actor_id).where(
            audit_events.c.event == "template_config.saved", audit_events.c.org_id == ORG)).all()
    assert (f"template_version_{receipt['template_version']}", ADMIN) in [tuple(row) for row in events]


def test_default_scopes_section_saves_and_clears(config_env):
    """Spec 047: `default_scopes` là một mục của màn Template; gửi `{}` thì bỏ mặc định (nội dung như trước)."""
    client, _ = config_env
    base = view(client)
    assert base["content"]["default_scopes"] == {}
    scopes = {"google-workspace": {"read": ["thu-muc-chung"], "write": []}}
    response = save(client, base["template_version"], default_scopes=scopes)
    assert response.status_code == 200, response.text[:300]
    assert response.json()["changed_sections"] == ["default_scopes"]
    assert view(client)["content"]["default_scopes"] == scopes
    bad = save(client, response.json()["template_version"], default_scopes={"google-workspace": {"read": ["../x"]}})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_configuration"
    cleared = save(client, response.json()["template_version"], default_scopes={})
    assert cleared.status_code == 200, cleared.text[:300]
    after = view(client)
    assert after["content"]["default_scopes"] == {} and after["content"]["agents"] == base["content"]["agents"]


def test_edit_agent_skill_and_rules(config_env):
    client, _ = config_env
    base = view(client)
    agents = copy.deepcopy(base["content"]["agents"])
    analyst = by_id(agents, "member_id", "stock-analyst")
    analyst["instructions"] = "Chỉ báo số liệu có trong kết quả tool, kèm nguồn.\n"
    analyst["position"] = "Chuyên viên số liệu"
    skills = copy.deepcopy(base["content"]["skills"])
    skills[0]["description"] = "Dùng khi rà soát tồn kho (sửa)."
    rules = copy.deepcopy(base["content"]["rules"])
    rules["investigate_gate"] = True
    response = save(client, base["template_version"], agents=agents, skills=skills, rules=rules)
    assert response.status_code == 200, response.text[:300]
    assert sorted(response.json()["changed_sections"]) == ["agents", "rules", "skills"]
    after = view(client)["content"]
    assert by_id(after["agents"], "member_id", "stock-analyst")["instructions"].startswith("Chỉ báo số liệu")
    assert by_id(after["agents"], "member_id", "stock-analyst")["position"] == "Chuyên viên số liệu"
    assert after["skills"][0]["description"] == "Dùng khi rà soát tồn kho (sửa)."
    assert after["rules"]["investigate_gate"] is True
    # Hồ sơ danh bạ của agent cập nhật theo nội dung mới.
    member = client.get("/api/v1/members/stock-analyst", headers={"X-Dev-User": ADMIN}).json()
    assert member["position"] == "Chuyên viên số liệu"


def test_tool_description_editable_but_binding_locked(config_env):
    client, _ = config_env
    base = view(client)
    tools = copy.deepcopy(base["content"]["tools"])
    metrics = by_id(tools, "tool_id", "metrics_query")
    metrics["description"] = "Đọc số liệu kho (mô tả sửa)."
    ok = save(client, base["template_version"], tools=tools)
    assert ok.status_code == 200, ok.text[:300]
    version = ok.json()["template_version"]
    # Đổi params (kết nối) → bị khóa.
    locked = copy.deepcopy(tools)
    params = by_id(locked, "tool_id", "metrics_query")["params"]
    params["path"] = f"{params['path']}-khac"
    response = save(client, version, tools=locked)
    assert response.status_code == 422 and response.json()["code"] == "tool_binding_locked", response.text[:300]
    # Bớt binding → bị khóa.
    response = save(client, version, tools=tools[:-1])
    assert response.status_code == 422 and response.json()["code"] == "tool_binding_locked"


def test_agent_set_is_locked(config_env):
    client, _ = config_env
    base = view(client)
    agents = [a for a in base["content"]["agents"] if a["member_id"] != "policy-reader"]
    response = save(client, base["template_version"], agents=agents)
    # Bớt agent bị khóa; nếu validate tham chiếu bắt trước thì cũng là 422 (không bao giờ ghi).
    assert response.status_code == 422, response.text[:300]
    disabled = copy.deepcopy(base["content"]["agents"])
    by_id(disabled, "member_id", "policy-reader")["disabled"] = True
    response = save(client, base["template_version"], agents=disabled)
    assert response.status_code == 422 and response.json()["code"] == "agent_set_locked"
    assert view(client)["template_version"] == base["template_version"]


# --- Validate, concurrency, idempotency ---


def test_invalid_reference_is_422_with_path(config_env):
    client, _ = config_env
    base = view(client)
    agents = copy.deepcopy(base["content"]["agents"])
    by_id(agents, "member_id", "stock-analyst")["skills"] = ["skill-khong-ton-tai"]
    response = save(client, base["template_version"], agents=agents)
    assert response.status_code == 422 and response.json()["code"] == "invalid_configuration"
    assert "skill-khong-ton-tai" in response.json()["message"]
    assert view(client)["template_version"] == base["template_version"]


def test_admin_binds_plan_tool_and_planning_skill(config_env):
    """Spec 062 (sửa đổi 10/10/2026): admin bật lập kế hoạch cho agent bằng màn Template — bind built-in `plan_update` (đã khai
    trong tools.yaml) + thêm skill hướng dẫn lập kế hoạch (`required_tools: [plan_update]`); skill thiếu tool thì 422; khối
    `planning` cũ bị từ chối."""
    client, _ = config_env
    base = view(client)
    assert "plan_update" in base["options"]["builtin_tools"]
    assert "plan_update" in {tool["tool_id"] for tool in base["content"]["tools"]}
    skill = {"skill_id": "planning-work", "name": "Lập kế hoạch", "description": "Khi yêu cầu cần nhiều bước",
             "required_tools": ["plan_update"], "instructions": "Gọi tool plan_update trước lần giao việc đầu; mỗi bước một agent.\n"}
    skills = [*copy.deepcopy(base["content"]["skills"]), skill]
    agents = copy.deepcopy(base["content"]["agents"])
    orchestrator = by_id(agents, "member_id", "sample-orchestrator")
    orchestrator["skills"] = [*orchestrator.get("skills", []), "planning-work"]
    missing = save(client, base["template_version"], agents=agents, skills=skills)
    assert missing.status_code == 422 and "cần tool plan_update nhưng agent chưa được bind" in missing.json()["message"]
    legacy = copy.deepcopy(agents)
    by_id(legacy, "member_id", "sample-orchestrator").update(planning={"mode": "required", "min_steps": 2},
                                                             tools=[*orchestrator["tools"], "plan_update"])
    rejected = save(client, base["template_version"], agents=legacy, skills=skills)
    assert rejected.status_code == 422 and rejected.json()["code"] == "invalid_configuration"
    orchestrator["tools"] = [*orchestrator["tools"], "plan_update"]
    response = save(client, base["template_version"], agents=agents, skills=skills)
    assert response.status_code == 200, response.text[:300]
    after = view(client)
    saved = by_id(after["content"]["agents"], "member_id", "sample-orchestrator")
    assert "plan_update" in saved["tools"] and "planning-work" in saved["skills"] and "planning" not in saved
    assert by_id(after["content"]["skills"], "skill_id", "planning-work")["required_tools"] == ["plan_update"]
    # Trả lại như cũ cho các test sau (cùng module).
    restored = save(client, after["template_version"], agents=base["content"]["agents"],
                    skills=base["content"]["skills"])
    assert restored.status_code == 200, restored.text[:300]


def test_malformed_item_is_422(config_env):
    client, _ = config_env
    base = view(client)
    response = save(client, base["template_version"], corpora=[{"corpus_id": "Sai Slug"}])
    assert response.status_code == 422 and response.json()["code"] == "invalid_configuration"


def test_no_changes_is_rejected(config_env):
    client, _ = config_env
    base = view(client)
    response = save(client, base["template_version"], name=base["content"]["name"],
                    agents=base["content"]["agents"])
    assert response.status_code == 422 and response.json()["code"] == "no_changes"


def test_stale_version_is_conflict(config_env):
    client, _ = config_env
    base = view(client)
    # Lưu một lần để version tiến lên, rồi gửi lại version cũ (đã có thật). Không dùng `version - 1`: DB mới của worker
    # đang ở version 1 thì thành 0, bị schema chặn (422, `ge=1`) trước khi tới kiểm tra lệch version.
    bumped = save(client, base["template_version"], description=f"Mô tả trước khi thử version cũ {uuid.uuid4().hex}")
    assert bumped.status_code == 200, bumped.text[:300]
    response = save(client, base["template_version"], name="Tên khác")
    assert response.status_code == 409, response.text[:300]


def test_same_idempotency_key_replays_same_receipt(config_env):
    client, _ = config_env
    base = view(client)
    key = uuid.uuid4().hex
    first = save(client, base["template_version"], key=key, description="Mô tả idem")
    replay = save(client, base["template_version"], key=key, description="Mô tả idem")
    assert first.status_code == 200 and replay.status_code == 200 and first.json() == replay.json()
    assert view(client)["template_version"] == first.json()["template_version"]
    other = save(client, base["template_version"], key=key, description="Mô tả khác")
    assert other.status_code == 409


# --- Triggers → routine ---


def routine_rows(services):
    with services.engine.connect() as conn:
        return {row["routine_id"]: row for row in conn.execute(
            select(routines).where(routines.c.org_id == ORG)).mappings().all()}


def test_triggers_sync_routines(config_env):
    client, services = config_env
    base = view(client)
    triggers = copy.deepcopy(base["content"]["triggers"])
    triggers[0]["schedule"] = "08:15"
    triggers.append({"trigger_id": "weekly-check", "kind": "routine", "schedule": "09:00",
                     "timezone": "Asia/Ho_Chi_Minh", "target": "stock-analyst",
                     "task_content": "Kiểm tra tồn kho cuối tuần."})
    response = save(client, base["template_version"], triggers=triggers)
    assert response.status_code == 200, response.text[:300]
    rows = routine_rows(services)
    assert rows["routine_tpl_org-sample__daily-stock-review"]["schedule"] == "08:15"
    # Spec 165 (RT-6): routine mới từ Template bắt đầu tắt.
    assert rows["routine_tpl_org-sample__weekly-check"]["enabled"] is False
    with services.engine.begin() as conn:
        conn.execute(update(routines).where(routines.c.routine_id == "routine_tpl_org-sample__weekly-check").values(
            enabled=True, next_scheduled_at=datetime.now(UTC) + timedelta(hours=1)))
    # Bỏ trigger → routine bị tắt, không xóa.
    after = view(client)
    response = save(client, after["template_version"], triggers=[t for t in after["content"]["triggers"]
                                                                  if t["trigger_id"] != "weekly-check"])
    assert response.status_code == 200, response.text[:300]
    assert routine_rows(services)["routine_tpl_org-sample__weekly-check"]["enabled"] is False


# --- Role + người trong cùng một version (Spec 061 §2) ---


def person(principal_id, **fields):
    return {"principal_id": principal_id, "display_name": f"Người {principal_id}", "org_id": ORG, "role_ids": [],
            "reports_to": None, "availability": "available", "position": "Vị trí mẫu", "responsibilities": "", **fields}


def test_view_has_roles_and_people(config_env):
    client, _ = config_env
    content = view(client)["content"]
    assert {"org-admin", "ops-manager", "reviewer"} <= {role["role_id"] for role in content["roles"]}
    people = {item["principal_id"]: item for item in content["people"]["people"]}
    assert people[ADMIN]["role_ids"] == ["org-admin"] and people[ADMIN]["org_id"] == ORG
    assert people["user-sample-reviewer-1"]["reports_to"] == "user-sample-manager"
    assert {"org_id": ORG, "agent": "stock-analyst", "principal_id": "user-sample-manager"} in content["people"]["supervisors"]


def test_role_and_person_saved_in_one_version_and_grant_is_effective(config_env):
    client, services = config_env
    base = view(client)
    roles = copy.deepcopy(base["content"]["roles"])
    roles.append({"role_id": "role-moi", "title": "Role mới", "responsibilities": "", "reports_to": None,
                  "permissions": [{"action": "agent.read", "resource": "agent:stock-analyst"}]})
    people = copy.deepcopy(base["content"]["people"])
    people["people"].append(person("user-sample-moi", role_ids=["role-moi"], reports_to="user-sample-manager"))
    response = save(client, base["template_version"], roles=roles, people=people)
    assert response.status_code == 200, response.text[:300]
    assert response.json()["template_version"] == base["template_version"] + 1
    assert sorted(response.json()["changed_sections"]) == ["people", "roles"]
    after = view(client)["content"]
    assert "role-moi" in {role["role_id"] for role in after["roles"]}
    assert "user-sample-moi" in {item["principal_id"] for item in after["people"]["people"]}
    decision = services.authorize(services.viewer("user-sample-moi"), Action.AGENT_READ, ResourceType.AGENT, "stock-analyst")
    assert decision.authorization is Authorization.ALLOW
    # Gỡ người và role trong một lần lưu: principal bị vô hiệu, người khác giữ nguyên.
    version = view(client)["template_version"]
    roles = [role for role in after["roles"] if role["role_id"] != "role-moi"]
    people = copy.deepcopy(after["people"])
    people["people"] = [item for item in people["people"] if item["principal_id"] != "user-sample-moi"]
    removed = save(client, version, roles=roles, people=people)
    assert removed.status_code == 200, removed.text[:300]
    with services.engine.connect() as conn:
        assert conn.execute(select(principals.c.status).where(principals.c.org_id == "org-sample", principals.c.principal_id == "user-sample-moi")).scalar_one() == "disabled"
    assert client.get("/api/v1/members", headers={"X-Dev-User": "user-sample-moi"}).status_code == 403


def test_people_only_change_and_supervisor_assignment(config_env):
    client, _ = config_env
    base = view(client)
    people = copy.deepcopy(base["content"]["people"])
    by_pid = {item["principal_id"]: item for item in people["people"]}
    by_pid["user-sample-reviewer-2"]["availability"] = "available"
    response = save(client, base["template_version"], people=people)
    assert response.status_code == 200, response.text[:300]
    assert response.json()["changed_sections"] == ["people"]
    member = client.get("/api/v1/members/user-sample-reviewer-2", headers={"X-Dev-User": ADMIN}).json()
    assert member["availability"] == "available"
    # Người giám sát phải giữ role giám sát của agent.
    version = view(client)["template_version"]
    wrong = copy.deepcopy(people)
    for item in wrong["supervisors"]:
        if item["agent"] == "stock-analyst":
            item["principal_id"] = "user-sample-reviewer-1"
    response = save(client, version, people=wrong)
    assert response.status_code == 422 and "ops-manager" in response.json()["message"]


def test_people_validation_and_guards(config_env):
    client, _ = config_env
    base = view(client)
    version = base["template_version"]
    people = base["content"]["people"]

    unknown_role = copy.deepcopy(people)
    unknown_role["people"].append(person("user-sample-x", role_ids=["role-khong-co"]))
    response = save(client, version, people=unknown_role)
    assert response.status_code == 422 and "role-khong-co" in response.json()["message"]

    cycle = copy.deepcopy(people)
    by_pid = {item["principal_id"]: item for item in cycle["people"]}
    by_pid["user-sample-director"]["reports_to"] = "user-sample-reviewer-1"
    assert save(client, version, people=cycle).status_code == 422

    duplicate = copy.deepcopy(people)
    duplicate["people"].append(person("user-sample-manager"))
    assert save(client, version, people=duplicate).status_code == 422

    foreign = copy.deepcopy(people)
    foreign["people"].append({**person("user-sample-y"), "org_id": ORG_B})
    assert save(client, version, people=foreign).status_code == 422

    own = copy.deepcopy(people)
    own["people"] = [item for item in own["people"] if item["principal_id"] != ADMIN]
    response = save(client, version, people=own)
    assert response.status_code == 409 and "chính mình" in response.json()["message"]

    lockout = copy.deepcopy(people)
    for item in lockout["people"]:
        if item["principal_id"] == ADMIN:
            item["role_ids"] = []
    response = save(client, version, people=lockout)
    assert response.status_code == 409 and "quản trị" in response.json()["message"]

    assert view(client)["template_version"] == version


def test_removing_role_still_held_or_referenced_is_rejected(config_env):
    client, _ = config_env
    base = view(client)
    roles = [role for role in base["content"]["roles"] if role["role_id"] != "reviewer"]
    response = save(client, base["template_version"], roles=roles)
    assert response.status_code == 422 and "reviewer" in response.json()["message"]
    assert view(client)["template_version"] == base["template_version"]


def test_note_is_saved_with_the_version_and_listed_in_history(config_env):
    client, _ = config_env
    base = view(client)
    response = save(client, base["template_version"], description="Mô tả có ghi chú", note="  Đổi mô tả cho rõ  ")
    assert response.status_code == 200, response.text[:300]
    versions = client.get("/api/v1/admin/template-versions", headers=headers(ADMIN)).json()["items"]
    latest = max(versions, key=lambda item: item["version"])
    assert latest["version"] == response.json()["template_version"] and latest["note"] == "Đổi mô tả cho rõ"
    assert next(item for item in versions if item["version"] == base["template_version"])["note"] is None
    too_long = save(client, latest["version"], description="Mô tả khác", note="x" * 501)
    assert too_long.status_code == 422


def test_read_old_version_is_read_only_and_restorable(config_env):
    client, _ = config_env
    base = view(client)
    first = base["template_version"]
    saved = save(client, first, description="Mô tả mới để thử khôi phục", note="Đổi mô tả")
    assert saved.status_code == 200, saved.text[:300]
    current = view(client)
    assert current["template_version"] == first + 1
    old = client.get(V1, params={"version": first}, headers=headers(ADMIN))
    assert old.status_code == 200, old.text[:300]
    assert old.json()["template_version"] == first
    assert old.json()["content"]["description"] == base["content"]["description"]
    assert view(client)["template_version"] == first + 1  # đọc không tạo version
    missing = client.get(V1, params={"version": 999}, headers=headers(ADMIN))
    assert missing.status_code == 404
    # Khôi phục = lưu lại nội dung cũ thành version mới (không đổi version cũ).
    restored = save(client, current["template_version"], description=base["content"]["description"], note="Khôi phục v1")
    assert restored.status_code == 200, restored.text[:300]
    assert restored.json()["template_version"] == first + 2


def test_delete_agent_only_when_disabled_and_unreferenced(config_env):
    client, _ = config_env
    base = view(client)
    version = base["template_version"]
    # Agent đang bật: không xóa được.
    enabled = client.delete(f"{V1}/agents/policy-reader", params={"expected_template_version": version}, headers=headers(ADMIN))
    assert enabled.status_code == 409 and "Tắt agent trước" in enabled.json()["message"]
    # Tắt rồi nhưng orchestrator vẫn giao việc cho agent này: vẫn không xóa được.
    off = client.post("/api/v1/agents/policy-reader/status", json={"expected_template_version": version, "disabled": True},
                      headers=headers(ADMIN))
    assert off.status_code == 200, off.text[:300]
    version = off.json()["template_version"]
    referenced = client.delete(f"{V1}/agents/policy-reader", params={"expected_template_version": version}, headers=headers(ADMIN))
    assert referenced.status_code == 409 and "giao việc của 'sample-orchestrator'" in referenced.json()["message"]
    assert "quyền của vai trò" in referenced.json()["message"]
    # Gỡ tham chiếu (bỏ khỏi delegates của orchestrator) rồi xóa được; version mới, agent biến mất khỏi Template.
    content = view(client)["content"]
    agents = copy.deepcopy(content["agents"])
    by_id(agents, "member_id", "sample-orchestrator")["delegates"] = ["stock-analyst"]
    roles = copy.deepcopy(content["roles"])
    for role in roles:
        role["permissions"] = [item for item in role["permissions"] if item["resource"] != "agent:policy-reader"]
    fixed = save(client, version, agents=agents, roles=roles)
    assert fixed.status_code == 200, fixed.text[:600]
    version = fixed.json()["template_version"]
    deleted = client.delete(f"{V1}/agents/policy-reader", params={"expected_template_version": version}, headers=headers(ADMIN))
    assert deleted.status_code == 200, deleted.text[:600]
    assert deleted.json()["template_version"] == version + 1
    assert "policy-reader" not in {a["member_id"] for a in view(client)["content"]["agents"]}
