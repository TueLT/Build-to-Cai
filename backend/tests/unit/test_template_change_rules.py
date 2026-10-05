"""Quy tắc của yêu cầu sửa Template (Spec 057): action `template.propose`, resource `org:`, thao tác và trạng thái."""

import pytest

from domain.approval import TEMPLATE_CHANGE_ACTION
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from task_services.template_changes import OPERATIONS, TemplateChangePayload, _gate, _status, approver_ref
from tests.unit.test_admin_dashboard import ORG, _evaluator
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
    assert _propose(evaluator, "user-sample-director") is Authorization.ALLOW
    for user in ("user-sample-manager", "user-sample-admin", "user-sample-no-role"):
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
