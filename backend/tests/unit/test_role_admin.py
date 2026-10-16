"""Quyền `role.manage` và validate permission của tab Role config (Spec 056).

Không cần database. Template mẫu + people file local là dữ liệu tổng hợp. Kiểm:

- `role.manage` là action effect trên resource ROLE; chỉ `org-admin` của Template mẫu giữ (cấp qua
  `org:<org_id>` của chính Template); không kéo theo quyền đọc nội dung;
- validate `roles.yaml`: `role.manage` chỉ nhận `org:<org_id>` của chính Template;
- lệnh lưu của service (`RoleConfigServices`) dựng nội dung Template mới đúng và reject tổ hợp sai:
  `tool.execute` theo role, role trùng ID/chung namespace agent, xóa role còn tham chiếu.
"""

import pytest

from api.errors import ApiError
from api.schemas.role_config import CreateRoleCommand, DeleteRoleCommand, UpdateRoleCommand
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.policy import Member, build_template_policy
from task_services.role_config import (
    _deletable_role, _role_model, _validated, _with_roles,
)
from tests.unit.test_admin_dashboard import ORG, ORG_B, _evaluator, _only_admin_permissions
from tests.unit.test_template_loader import PEOPLE, TEMPLATES, copy_sample, edit, errors


def _manage(evaluator, user, org, resource_org=None):
    context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=user)
    resource = ResourceRef(org_id=org, resource_type=ResourceType.ROLE, resource_id=resource_org or org)
    return evaluator.authorize(context, Action.ROLE_MANAGE, resource, payload_digest="d").authorization


# --- Quyền ---


def test_role_manage_is_effect_on_role_resource():
    spec = ACTION_REGISTRY[Action.ROLE_MANAGE]
    assert (spec.resource_type, spec.kind) == (ResourceType.ROLE, ActionKind.EFFECT)


@pytest.mark.parametrize(("name", "org", "admin", "others"), [
    ("_sample", ORG, "user-sample-admin", ["user-sample-manager", "user-sample-director", "user-sample-no-role"]),
    ("_sample_b", ORG_B, "user-b-admin", ["user-b-desk-head", "user-b-ops-lead", "user-b-no-role"]),
])
def test_only_org_admin_gets_role_manage(name, org, admin, others):
    evaluator = _evaluator(name)
    assert _manage(evaluator, admin, org) is Authorization.ALLOW
    for user in others:
        assert _manage(evaluator, user, org) is Authorization.DENY
    # Grant chỉ trên org của chính Template; resource org khác không khớp (fail closed).
    assert _manage(evaluator, admin, org, resource_org="org-khac") is Authorization.DENY


def test_role_manage_does_not_grant_content_reads(tmp_path):
    evaluator = _evaluator("_sample", _only_admin_permissions(tmp_path, "_sample", {"role.manage"}))
    context = ExecutionContext(context_id="ctx", org_id=ORG, initiator_user_id="user-sample-admin")
    for action, resource_type, resource_id in (
        (Action.AGENT_READ, ResourceType.AGENT, "sample-orchestrator"),
        (Action.SOURCE_READ, ResourceType.SOURCE, "metrics_query"),
        (Action.ADMIN_VIEW, ResourceType.ADMIN, ORG),
        (Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, ORG),
    ):
        resource = ResourceRef(org_id=ORG, resource_type=resource_type, resource_id=resource_id)
        assert evaluator.authorize(context, action, resource).authorization is Authorization.DENY


# --- Validate permission khai `role.manage` trong roles.yaml ---


@pytest.mark.parametrize(("resource", "message"), [
    ("org:org-khac", "định nghĩa không khai org cụ thể; dùng org:self"),
    ("self", "action role.manage cần resource org:self"),
    ("agent:sample-orchestrator", "action role.manage không áp dụng cho resource agent:"),
    ("role:reviewer", "action role.manage không áp dụng cho resource role:"),
])
def test_role_manage_resource_is_validated(tmp_path, resource, message):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "roles.yaml",
         lambda d: d["roles"][3]["permissions"].append({"action": "role.manage", "resource": resource}))
    assert message in errors(directory)


# --- Command + helper của service ---


def _create_command(role_id="role-moi", **overrides):
    payload = {"role_id": role_id, "title": "Role mẫu", "responsibilities": "Mô tả tổng hợp",
               "reports_to": None, "permissions": [], "expected_template_version": 2}
    payload.update(overrides)
    return CreateRoleCommand.model_validate(payload)


def test_create_command_rejects_bad_shape():
    with pytest.raises(ValueError, match="role_id"):
        _create_command(role_id="Role_Mới")
    with pytest.raises(ValueError):
        _create_command(permissions=[{"action": "khong.co", "resource": "agent:sample-orchestrator"}])


def _sample_template(name="_sample"):
    template = load_template_dir(TEMPLATES / name)
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    return template, members


def test_role_model_roundtrip_from_command(tmp_path):
    from task_services.role_config import _role_model, _validated, _with_roles

    template, members = _sample_template()
    body = _create_command(permissions=[{"action": "agent.read", "resource": "agent:sample-orchestrator"}])
    updated = _validated(_with_roles(template, [*template.roles, _role_model(body.role_id, body)]))
    assert [r.role_id for r in updated.roles] == [*(r.role_id for r in template.roles), "role-moi"]
    # Policy sinh được từ nội dung mới và grant mới khớp principal giữ role (chưa ai giữ → không grant nào).
    policy = build_template_policy(updated, template_digest=template_digest(updated), members=members)
    assert policy.org_id == ORG


def test_update_rejects_tool_execute_by_role():
    from task_services.role_config import _role_model, _validated, _with_roles

    template, _ = _sample_template()
    body = UpdateRoleCommand.model_validate({
        "title": "Reviewer", "permissions": [{"action": "tool.execute", "resource": "tool:metrics_query"}],
        "expected_template_version": 1,
    })
    roles = [_role_model("reviewer", body) if role.role_id == "reviewer" else role for role in template.roles]
    with pytest.raises(ApiError) as denied:
        _validated(_with_roles(template, roles))
    assert "tool.execute không khai theo role" in denied.value.message


def test_update_rejects_duplicate_role_id_across_agents():
    template, _ = _sample_template()
    body = UpdateRoleCommand.model_validate({"title": "Trùng agent", "permissions": [], "expected_template_version": 1})
    roles = [_role_model("sample-orchestrator", body), *(r for r in template.roles)]
    with pytest.raises(ApiError) as denied:
        _validated(_with_roles(template, roles))
    assert "ID" in denied.value.message  # role và agent chung một không gian tên member


def test_deletable_role_guards(tmp_path):
    from task_services.platform import Conflict, NotFound

    template, _ = _sample_template()
    with pytest.raises(NotFound):
        _deletable_role(template, "role-khong-co", [])
    # Role đang cấp role.manage (org-admin) không xóa được qua tab này.
    with pytest.raises(Conflict) as guarded:
        _deletable_role(template, "org-admin", [])
    assert "role.manage" in guarded.value.args[0]
    # Role còn member giữ cũng không xóa được.
    with pytest.raises(Conflict) as held:
        _deletable_role(template, "reviewer", ["user-sample-reviewer-1"])
    assert "user-sample-reviewer-1" in held.value.args[0]
    # Role còn tham chiếu Template (effect/corpus) bị chặn kèm danh sách tham chiếu.
    with pytest.raises(Conflict) as referenced:
        _deletable_role(template, "reviewer", [])
    assert "Role 'reviewer' còn được tham chiếu" in referenced.value.args[0]


def test_delete_command_shape():
    command = DeleteRoleCommand.model_validate({"expected_template_version": 3})
    assert command.expected_template_version == 3
    with pytest.raises(ValueError):
        DeleteRoleCommand.model_validate({})
