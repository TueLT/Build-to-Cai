from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef, ScopeEntry
from governance.auth.decision import ApprovalRequirement, Authorization, ReasonCode
from governance.auth.evaluator import PolicyEvaluator, check_delegation
from governance.auth.policy import load_policy

# Policy chỉ dùng cho test; principal giả, không phải matrix demo.
ORG = "org-test"
OPS = "user-test-ops"
OUTSIDER = "user-test-outsider"
ANALYST = "agent-test-analyst"
COORDINATOR = "agent-test-coordinator"
SPECIALIST = "agent-test-specialist"
DIGEST = "sha256:test-payload"

SHEET = ResourceRef(org_id=ORG, resource_type=ResourceType.SOURCE, resource_id="source-test-sheet")
KB = ResourceRef(org_id=ORG, resource_type=ResourceType.KNOWLEDGE, resource_id="kb-test")
TASK_TARGET = ResourceRef(org_id=ORG, resource_type=ResourceType.TASK, resource_id="task-test-intake")
AGENT_TARGET = ResourceRef(org_id=ORG, resource_type=ResourceType.AGENT, resource_id=ANALYST)
NOTIFICATION = ResourceRef(
    org_id=ORG, resource_type=ResourceType.NOTIFICATION, resource_id="notification-test-1"
)


def grant(grant_id, principal_type, principal_id, action, resource, **extra):
    return {
        "grant_id": grant_id,
        "principal_type": principal_type,
        "principal_id": principal_id,
        "action": action.value,
        "resource_type": resource.resource_type.value,
        "resource_id": resource.resource_id,
        **extra,
    }


def policy_data():
    return {
        "org_id": ORG,
        "grants": [
            grant("g-ops-sheet", "user", OPS, Action.SOURCE_READ, SHEET),
            grant("g-ops-execute", "user", OPS, Action.AGENT_EXECUTE, AGENT_TARGET),
            grant("g-analyst-execute", "agent", ANALYST, Action.AGENT_EXECUTE, AGENT_TARGET),
            grant("g-outsider-notification", "user", OUTSIDER, Action.NOTIFICATION_READ, NOTIFICATION),
            grant("g-analyst-sheet", "agent", ANALYST, Action.SOURCE_READ, SHEET),
            grant("g-ops-kb", "user", OPS, Action.KNOWLEDGE_RETRIEVE, KB),
            grant("g-ops-task", "user", OPS, Action.TASK_CREATE, TASK_TARGET),
            grant("g-analyst-task", "agent", ANALYST, Action.TASK_CREATE, TASK_TARGET),
            grant("g-analyst-notification", "agent", ANALYST, Action.NOTIFICATION_READ, NOTIFICATION),
            grant("g-coordinator-kb", "agent", COORDINATOR, Action.KNOWLEDGE_RETRIEVE, KB),
            grant(
                "g-specialist-sheet",
                "agent",
                SPECIALIST,
                Action.SOURCE_READ,
                SHEET,
                condition={"via_coordinator_agent_id": COORDINATOR},
            ),
        ],
        "approval_rules": [{"rule_id": "r-task-create", "action": Action.TASK_CREATE.value}],
    }


def entry(action, resource):
    return ScopeEntry(action=action, resource_type=resource.resource_type, resource_id=resource.resource_id)


ROOT_SCOPE = ExecutionScope(
    scope_ref="scope-test-root",
    org_id=ORG,
    initiator_user_id=OPS,
    entries=frozenset(
        {
            entry(Action.SOURCE_READ, SHEET),
            entry(Action.AGENT_EXECUTE, AGENT_TARGET),
            entry(Action.KNOWLEDGE_RETRIEVE, KB),
            entry(Action.TASK_CREATE, TASK_TARGET),
        }
    ),
)
OUTSIDER_SCOPE = ROOT_SCOPE.model_copy(
    update={"scope_ref": "scope-test-outsider", "initiator_user_id": OUTSIDER}
)


class DictScopes:
    def __init__(self, *scopes):
        self._scopes = {scope.scope_ref: scope for scope in scopes}

    def resolve_scope(self, org_id, scope_ref):
        scope = self._scopes.get(scope_ref)
        return scope if scope is not None and scope.org_id == org_id else None


class ExplodingScopes:
    def resolve_scope(self, org_id, scope_ref):
        raise RuntimeError("repository down")


def evaluator(*scopes, data=None):
    return PolicyEvaluator(
        load_policy(data or policy_data()),
        DictScopes(ROOT_SCOPE, OUTSIDER_SCOPE, *scopes),
        clock=lambda: datetime(2026, 9, 19, tzinfo=UTC),
    )


def agent_context(initiator=OPS, agent=ANALYST, scope_ref="scope-test-root", chain=None):
    return ExecutionContext(
        context_id="ctx-test",
        org_id=ORG,
        initiator_user_id=initiator,
        actor_agent_id=agent,
        actor_chain=tuple(chain or (agent,)),
        run_id="run-test",
        execution_scope_ref=scope_ref,
    )


def viewer_context(user=OPS):
    return ExecutionContext(context_id="ctx-viewer", org_id=ORG, initiator_user_id=user)


def test_registry_classifies_every_action_and_effects_need_digest():
    assert set(ACTION_REGISTRY) == set(Action)
    for action, spec in ACTION_REGISTRY.items():
        assert action.value.split(".")[0] == spec.resource_type.value
        assert spec.requires_payload_digest == (spec.kind is ActionKind.EFFECT)


def test_agent_allowed_only_when_requester_agent_and_scope_allow():
    decision = evaluator().authorize(agent_context(), Action.SOURCE_READ, SHEET)
    assert decision.authorization is Authorization.ALLOW
    assert decision.approval is ApprovalRequirement.NOT_REQUIRED
    assert decision.obligations == ()


def test_requester_deny_even_if_agent_allows():
    decision = evaluator().authorize(
        agent_context(initiator=OUTSIDER, scope_ref="scope-test-outsider"), Action.SOURCE_READ, SHEET
    )
    assert decision.authorization is Authorization.DENY
    assert decision.reason_code is ReasonCode.REQUESTER_DENIED


def test_agent_deny_even_if_requester_allows():
    decision = evaluator().authorize(agent_context(), Action.KNOWLEDGE_RETRIEVE, KB)
    assert decision.authorization is Authorization.DENY
    assert decision.reason_code is ReasonCode.AGENT_DENIED


def test_scope_must_contain_resource():
    narrow = ExecutionScope(
        scope_ref="scope-test-narrow", org_id=ORG, initiator_user_id=OPS, entries=frozenset()
    )
    decision = evaluator(narrow).authorize(
        agent_context(scope_ref="scope-test-narrow"), Action.SOURCE_READ, SHEET
    )
    assert decision.reason_code is ReasonCode.SCOPE_DENIED


@pytest.mark.parametrize(
    ("scope_ref", "reason"),
    [(None, ReasonCode.SCOPE_MISSING), ("scope-test-unknown", ReasonCode.SCOPE_UNRESOLVED)],
)
def test_missing_or_unresolved_scope_denies(scope_ref, reason):
    decision = evaluator().authorize(agent_context(scope_ref=scope_ref), Action.SOURCE_READ, SHEET)
    assert decision.authorization is Authorization.DENY
    assert decision.reason_code is reason


def test_run_without_actor_agent_is_invalid_context():
    context = ExecutionContext(
        context_id="ctx-test",
        org_id=ORG,
        initiator_user_id=OPS,
        run_id="run-test",
        execution_scope_ref="scope-test-root",
    )
    decision = evaluator().authorize(context, Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.CONTEXT_INVALID


def test_human_read_uses_viewer_grant_without_scope():
    ev = evaluator()
    assert ev.authorize(viewer_context(), Action.SOURCE_READ, SHEET).allowed
    denied = ev.authorize(viewer_context(OUTSIDER), Action.SOURCE_READ, SHEET)
    assert denied.reason_code is ReasonCode.VIEWER_DENIED


def test_effect_without_digest_denied_and_approval_is_separate_field():
    ev = evaluator()
    missing = ev.authorize(agent_context(), Action.TASK_CREATE, TASK_TARGET)
    assert missing.reason_code is ReasonCode.PAYLOAD_DIGEST_REQUIRED
    allowed = ev.authorize(agent_context(), Action.TASK_CREATE, TASK_TARGET, DIGEST)
    assert allowed.allowed
    assert allowed.approval is ApprovalRequirement.REQUIRED
    assert allowed.obligations == ()


def test_approval_required_never_turns_deny_into_allow():
    decision = evaluator().authorize(
        agent_context(initiator=OUTSIDER, scope_ref="scope-test-outsider"),
        Action.TASK_CREATE,
        TASK_TARGET,
        DIGEST,
    )
    assert decision.authorization is Authorization.DENY
    assert decision.approval is ApprovalRequirement.NOT_REQUIRED


def test_read_action_ignores_digest():
    assert evaluator().authorize(agent_context(), Action.SOURCE_READ, SHEET, DIGEST).allowed


@pytest.mark.parametrize("action", ["task.delete", "", None, "SOURCE_READ"])
def test_unknown_action_denied(action):
    decision = evaluator().authorize(agent_context(), action, SHEET)
    assert decision.reason_code is ReasonCode.ACTION_UNKNOWN


def test_resource_type_must_match_action():
    decision = evaluator().authorize(agent_context(), Action.SOURCE_READ, KB)
    assert decision.reason_code is ReasonCode.RESOURCE_INVALID


def test_other_org_resource_denied():
    other = SHEET.model_copy(update={"org_id": "org-test-other"})
    assert evaluator().authorize(viewer_context(), Action.SOURCE_READ, other).reason_code is (
        ReasonCode.ORG_MISMATCH
    )


def test_evaluator_exception_fails_closed():
    ev = PolicyEvaluator(load_policy(policy_data()), ExplodingScopes())
    decision = ev.authorize(agent_context(), Action.SOURCE_READ, SHEET)
    assert decision.authorization is Authorization.DENY
    assert decision.reason_code is ReasonCode.EVALUATOR_ERROR


def test_invalid_context_object_fails_closed():
    decision = evaluator().authorize({"initiator_user_id": OPS}, Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.CONTEXT_INVALID


def test_unknown_obligation_fails_closed():
    data = policy_data()
    data["grants"][0]["obligations"] = ["redact_pii"]
    decision = evaluator(data=data).authorize(viewer_context(), Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.OBLIGATION_UNSUPPORTED


@pytest.mark.parametrize(
    ("field", "value"),
    [("resource_id", "*"), ("resource_id", "source-*"), ("principal_id", "*"), ("resource_id", " ")],
)
def test_wildcard_grant_rejected_on_load(field, value):
    data = policy_data()
    data["grants"][0][field] = value
    with pytest.raises(ValidationError):
        load_policy(data)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d["grants"][0].update(action="task.delete"),
        lambda d: d["grants"][0].update(resource_type="task"),
        lambda d: d["grants"][0].update(condition={"role": "admin"}),
        lambda d: d["grants"].append(dict(d["grants"][0])),
        lambda d: d.update(policy_version="sha256:typed-by-hand"),
    ],
)
def test_invalid_policy_rejected_on_load(mutation):
    data = policy_data()
    mutation(data)
    with pytest.raises(ValidationError):
        load_policy(data)


def test_policy_version_derives_from_content():
    base = load_policy(policy_data())
    assert base.policy_version.startswith("sha256:")
    assert load_policy(policy_data()).policy_version == base.policy_version

    reordered = policy_data()
    reordered["grants"].reverse()
    assert load_policy(reordered).policy_version == base.policy_version

    changed = policy_data()
    changed["grants"][0]["resource_id"] = "source-test-other"
    assert load_policy(changed).policy_version != base.policy_version

    rule_changed = policy_data()
    rule_changed["approval_rules"] = []
    assert load_policy(rule_changed).policy_version != base.policy_version


def test_decision_carries_policy_version_and_hides_matched_policy():
    ev = evaluator()
    decision = ev.authorize(agent_context(), Action.SOURCE_READ, SHEET)
    assert decision.policy_version == ev.policy_version
    assert set(decision.matched_policy) == {"g-ops-sheet", "g-analyst-sheet"}
    assert "matched_policy" not in decision.model_dump()
    assert "matched_policy" not in decision.model_dump_json()


def child_scope(entries, **update):
    values = {
        "scope_ref": "scope-test-child",
        "org_id": ORG,
        "initiator_user_id": OPS,
        "agent_id": SPECIALIST,
        "parent_scope_ref": ROOT_SCOPE.scope_ref,
        "entries": frozenset(entries),
    }
    values.update(update)
    return ExecutionScope(**values)


def specialist_context():
    return agent_context(agent=SPECIALIST, scope_ref="scope-test-child", chain=(COORDINATOR, SPECIALIST))


def test_child_scope_narrower_than_parent_allowed():
    child = child_scope({entry(Action.SOURCE_READ, SHEET)})
    assert check_delegation(ROOT_SCOPE, child) is None
    assert evaluator(child).authorize(specialist_context(), Action.SOURCE_READ, SHEET).allowed


def test_child_scope_wider_than_parent_denied():
    extra = ResourceRef(org_id=ORG, resource_type=ResourceType.SOURCE, resource_id="source-test-secret")
    child = child_scope({entry(Action.SOURCE_READ, SHEET), entry(Action.SOURCE_READ, extra)})
    assert check_delegation(ROOT_SCOPE, child) is ReasonCode.DELEGATION_WIDENED
    decision = evaluator(child).authorize(specialist_context(), Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.DELEGATION_WIDENED


def test_child_cannot_change_initiator():
    child = child_scope({entry(Action.SOURCE_READ, SHEET)}, initiator_user_id=OUTSIDER)
    assert check_delegation(ROOT_SCOPE, child) is ReasonCode.SCOPE_INVALID
    context = specialist_context().model_copy(update={"initiator_user_id": OUTSIDER})
    decision = evaluator(child).authorize(context, Action.SOURCE_READ, SHEET)
    assert decision.authorization is Authorization.DENY


def test_child_does_not_inherit_coordinator_grants():
    child = child_scope({entry(Action.KNOWLEDGE_RETRIEVE, KB)})
    decision = evaluator(child).authorize(specialist_context(), Action.KNOWLEDGE_RETRIEVE, KB)
    assert decision.reason_code is ReasonCode.AGENT_DENIED


def test_specialist_grant_requires_coordinator_in_chain():
    child = child_scope({entry(Action.SOURCE_READ, SHEET)})
    direct = specialist_context().model_copy(update={"actor_chain": (SPECIALIST,)})
    decision = evaluator(child).authorize(direct, Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.AGENT_DENIED


def test_scope_bound_to_other_agent_denied():
    child = child_scope({entry(Action.SOURCE_READ, SHEET)}, agent_id=ANALYST)
    decision = evaluator(child).authorize(specialist_context(), Action.SOURCE_READ, SHEET)
    assert decision.reason_code is ReasonCode.SCOPE_INVALID


def test_context_rejects_wildcard_and_missing_fields():
    with pytest.raises(ValidationError):
        ExecutionContext(context_id="ctx-test", org_id=ORG)
    with pytest.raises(ValidationError):
        ResourceRef(org_id=ORG, resource_type=ResourceType.SOURCE, resource_id="*")


def test_agent_execute_needs_scope_but_no_digest():
    assert ACTION_REGISTRY[Action.AGENT_EXECUTE].kind is ActionKind.EXECUTION
    allowed = evaluator().authorize(agent_context(), Action.AGENT_EXECUTE, AGENT_TARGET)
    assert allowed.authorization is Authorization.ALLOW
    no_scope = evaluator().authorize(agent_context(scope_ref=None), Action.AGENT_EXECUTE, AGENT_TARGET)
    assert no_scope.reason_code is ReasonCode.SCOPE_MISSING
    outsider = evaluator().authorize(
        agent_context(initiator=OUTSIDER, scope_ref="scope-test-outsider"), Action.AGENT_EXECUTE, AGENT_TARGET
    )
    assert outsider.authorization is Authorization.DENY
