"""Quy tắc của yêu cầu sửa Template (Spec 058): action `template.propose`, resource `org:`, thao tác và trạng thái."""

import pytest

from domain.approval import TEMPLATE_CHANGE_ACTION
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from task_services.template_changes import OPERATIONS, TemplateChangePayload, _gate, _status, approver_ref
from governance.auth.scopes import derive_scope_entries
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS
from harness.runtime.types import PermissionChange, TemplateChangeQuery
from task_services.template_changes import TemplateChangeToolPort, _agent_changes, _merged_ids, _merged_permissions
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.model import ToolBinding
from template.people import bind_people, load_people_file
from template.policy import Member, build_template_policy
from tests.unit.test_admin_dashboard import ORG, _evaluator
from tests.unit.test_template_loader import PEOPLE, TEMPLATES
from tests.unit.test_template_loader import copy_sample, edit, errors


def test_template_propose_is_an_effect_action_on_template_resource():
    spec = ACTION_REGISTRY[Action.TEMPLATE_PROPOSE]
    assert (spec.resource_type, spec.kind) == (ResourceType.TEMPLATE, ActionKind.EFFECT)
    assert TEMPLATE_CHANGE_ACTION == "template.change" and approver_ref(ORG) == f"template-admins:{ORG}"


def _propose(evaluator, user, org=ORG):
    context = ExecutionContext(context_id=f"ctx-{user}", org_id=ORG, initiator_user_id=user)
    resource = ResourceRef(org_id=ORG, resource_type=ResourceType.TEMPLATE, resource_id=org)
    return evaluator.authorize(context, Action.TEMPLATE_PROPOSE, resource, "digest-probe").authorization


def test_only_declared_role_gets_template_propose_on_own_org():
    evaluator = _evaluator("_sample")
    for user in ("user-sample-director", "user-sample-manager"):
        assert _propose(evaluator, user) is Authorization.ALLOW
    # Admin lưu trực tiếp nên không khai template.propose; người không role cũng không có.
    for user in ("user-sample-admin", "user-sample-no-role"):
        assert _propose(evaluator, user) is Authorization.DENY
    assert _propose(evaluator, "user-sample-director", org="org-khac") is Authorization.DENY


@pytest.mark.parametrize("resource", ["self", "agent:sample-orchestrator"])
def test_template_propose_needs_org_resource(tmp_path, resource):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "roles.yaml", lambda data: data["roles"][0]["permissions"].append(
        {"action": "template.propose", "resource": resource}))
    assert "template.propose" in errors(directory)


def test_operations_map_to_write_gates():
    gates = {name: spec.gate[0] for name, spec in OPERATIONS.items()}
    assert gates == {
        "role.create": Action.ROLE_MANAGE, "role.update": Action.ROLE_MANAGE, "role.delete": Action.ROLE_MANAGE,
        "agent.configure": Action.AGENT_CONFIGURE, "agent.create": Action.AGENT_CREATE,
        "agent.set_status": Action.AGENT_CONFIGURE, "connector.enable": Action.CONNECTOR_MANAGE,
        "connector.disable": Action.CONNECTOR_MANAGE,
    }
    assert _gate(OPERATIONS["agent.configure"], ORG, "a1").resource_id == "a1"
    assert _gate(OPERATIONS["role.update"], ORG, "r1").resource_id == ORG


def test_payload_rejects_unknown_operation():
    gate = _gate(OPERATIONS["role.update"], ORG, "reviewer").model_dump(mode="json")
    base = {"title": "t", "operation": "role.update", "target": "reviewer", "body": {}, "base_template_version": 1,
            "gate": gate}
    assert TemplateChangePayload.model_validate(base).operation == "role.update"
    with pytest.raises(ValueError):
        TemplateChangePayload.model_validate(base | {"operation": "template.replace"})


@pytest.mark.parametrize(("proposal", "run", "failure", "expected"), [
    ("pending", "waiting_human", None, "pending"),
    ("approved", "waiting_human", None, "approved"),
    ("approved", "succeeded", None, "applied"),
    ("rejected", "cancelled", None, "rejected"),
    ("superseded", "waiting_human", None, "rejected"),
    ("approved", "failed", {"code": "template_changed"}, "failed"),
    ("pending", "failed", {"code": "approval_expired"}, "expired"),
])
def test_status_is_derived_from_proposal_and_run(proposal, run, failure, expected):
    assert _status(proposal, run, None, failure) == expected


# --- Built-in `template_request_change` cho agent (Spec 058 §8) ---


def _sample_policy():
    template = load_template_dir(TEMPLATES / "_sample")
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    return build_template_policy(template, template_digest=template_digest(template), members=members)


def _has(policy, principal_type, principal_id, action):
    return any(g.principal_type == principal_type and g.principal_id == principal_id and g.action is action
               and g.resource_id == ORG for g in policy.grants)


def test_bound_agent_gets_template_propose_but_requesters_do_not_inherit_it():
    policy = _sample_policy()
    assert _has(policy, "agent", "sample-orchestrator", Action.TEMPLATE_PROPOSE)
    assert not _has(policy, "agent", "stock-analyst", Action.TEMPLATE_PROPOSE)  # không bind tool
    # Admin chạy được sample-orchestrator nhưng không có template.propose từ role → không được nhờ agent gửi; người có
    # quyền gửi (manager, director) có grant từ role của chính mình, không lấy từ agent.
    assert not _has(policy, "user", "user-sample-admin", Action.TEMPLATE_PROPOSE)


def test_run_scope_contains_template_propose_only_for_requester_with_role_grant():
    policy = _sample_policy()

    def scoped(requester):
        return {(e.action, e.resource_id) for e in derive_scope_entries(policy, requester_id=requester,
                                                                       agent_id="sample-orchestrator")}
    assert (Action.TEMPLATE_PROPOSE, ORG) in scoped("user-sample-director")
    assert (Action.TEMPLATE_PROPOSE, ORG) in scoped("user-sample-manager")
    assert (Action.TEMPLATE_PROPOSE, ORG) not in scoped("user-sample-admin")


def test_template_change_binding_is_platform_tool():
    assert ToolBinding(tool_id="template_request_change").connector is None
    with pytest.raises(ValueError):
        ToolBinding(tool_id="template_request_change", connector="mcp")


def test_native_function_schema_is_strict():
    function = BUILTIN_FUNCTIONS["template_request_change"]()
    assert function.strict and function.tool_key == ("tool_request", "template_request_change")
    assert {"operation", "target", "add_permissions", "disabled"} <= set(function.parameters["properties"])


def test_partial_changes_merge_into_current_values():
    current = [{"action": "source.read", "resource": "tool:metrics_query"}]
    add = [PermissionChange(action="agent.read", resource="agent:x"), PermissionChange(action="source.read",
                                                                                      resource="tool:metrics_query")]
    remove = [PermissionChange(action="source.read", resource="tool:metrics_query")]
    assert _merged_permissions(current, add, None) == [*current, {"action": "agent.read", "resource": "agent:x"}]
    assert _merged_permissions(current, None, remove) == []
    assert _merged_ids(["a", "b"], ["c", "a"], ["b"]) == ["a", "c"]


@pytest.mark.parametrize(("operation", "changes", "message"), [
    ("role.update", {"target": "khong-co"}, "không tồn tại"),
    ("role.create", {"target": "reviewer", "title": "x"}, "đã tồn tại"),
    ("role.create", {"target": "role-moi"}, "cần title"),
])
def test_role_body_errors_are_reported_to_model(operation, changes, message):
    template = load_template_dir(TEMPLATES / "_sample")
    query = TemplateChangeQuery(operation=operation, **changes)
    with pytest.raises(ValueError, match=message):
        TemplateChangeToolPort._role_body(template, 1, query)


def test_role_update_body_keeps_unchanged_fields():
    template = load_template_dir(TEMPLATES / "_sample")
    reviewer = next(role for role in template.roles if role.role_id == "reviewer")
    body = TemplateChangeToolPort._role_body(template, 7, TemplateChangeQuery(
        operation="role.update", target="reviewer", title="Mới"))
    assert body == {"title": "Mới", "responsibilities": reviewer.responsibilities, "reports_to": reviewer.reports_to,
                    "permissions": [{"action": p.action.value, "resource": p.resource} for p in reviewer.permissions],
                    "expected_template_version": 7}


def _analyst_body(**changes):
    member = next(item for item in load_template_dir(TEMPLATES / "_sample").agents if item.member_id == "stock-analyst")
    return {"name": member.display_name, "role": member.position, "description": member.responsibilities,
            "instructions": member.instructions, "model_ref": member.model_ref} | changes


def test_agent_changes_lists_only_changed_fields_with_budget_flattened():
    template = load_template_dir(TEMPLATES / "_sample")
    assert _agent_changes(template, "stock-analyst", _analyst_body()) == []
    body = _analyst_body(reasoning_effort="high", budget={"max_model_steps": 4}, name="Tên mới")
    assert {change["field"]: (change["before"], change["after"]) for change in
            _agent_changes(template, "stock-analyst", body)} == {
        "reasoning_effort": (None, "high"), "budget.max_model_steps": (None, 4), "name": (
            next(item for item in template.agents if item.member_id == "stock-analyst").display_name, "Tên mới")}
    # `budget: null` (bỏ trần riêng) so với agent chưa có trần: không có gì đổi.
    assert _agent_changes(template, "stock-analyst", _analyst_body(budget=None)) == []
    assert _agent_changes(template, "ghost", _analyst_body(reasoning_effort="high")) == []
