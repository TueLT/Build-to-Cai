from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from governance.approvals.handoff_gates import (
    AccessRequirement,
    GateOutcome,
    GateReason,
    HandoffGate,
    binding_gate,
    caller_authority_gate,
    evaluate_hr_handoff_gates,
    recipient_access_gate,
)
from governance.approvals.records import DispatchIntent, ProposalRecord, ProposalStatus
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef, ScopeEntry
from governance.auth.evaluator import PolicyEvaluator
from governance.auth.policy import load_policy

# Policy chỉ dùng cho test; principal giả, không phải matrix demo.
ORG = "org-test"
OPS = "user-test-ops"
HR = "user-test-hr"
OUTSIDER = "user-test-outsider"
COORDINATOR = "agent-test-coordinator"
NOW = datetime(2026, 9, 19, 9, 0, tzinfo=UTC)

TASK_TARGET = ResourceRef(org_id=ORG, resource_type=ResourceType.TASK, resource_id="task-test-hr-intake")
NOTIFY_TARGET = ResourceRef(
    org_id=ORG, resource_type=ResourceType.NOTIFICATION, resource_id="notification-test-hr"
)
SOURCE_TASK = ResourceRef(org_id=ORG, resource_type=ResourceType.TASK, resource_id="task-test-investigation")
SHEET = ResourceRef(org_id=ORG, resource_type=ResourceType.SOURCE, resource_id="source-test-sheet")
KB = ResourceRef(org_id=ORG, resource_type=ResourceType.KNOWLEDGE, resource_id="kb-test")

PAYLOAD = {"recipient": HR, "body": "test handoff body"}


def fake_digest(payload):
    # Thay cho serializer Spec 004 (task khác); chỉ cần xác định.
    return "sha256:test-" + "|".join(f"{k}={payload[k]}" for k in sorted(payload))


ACTION = "hr_handoff.create"


def binding_digest(payload, recipient=HR, action=ACTION):
    return fake_digest({"action": action, "recipient_ref": recipient, "canonical_payload": payload})


APPROVED_DIGEST = binding_digest(PAYLOAD)


def grant(grant_id, principal_type, principal_id, action, resource):
    return {
        "grant_id": grant_id,
        "principal_type": principal_type,
        "principal_id": principal_id,
        "action": action.value,
        "resource_type": resource.resource_type.value,
        "resource_id": resource.resource_id,
    }


def policy_data():
    return {
        "org_id": ORG,
        "grants": [
            grant("g-ops-task", "user", OPS, Action.TASK_CREATE, TASK_TARGET),
            grant("g-ops-notify", "user", OPS, Action.NOTIFICATION_CREATE, NOTIFY_TARGET),
            grant("g-coord-task", "agent", COORDINATOR, Action.TASK_CREATE, TASK_TARGET),
            grant("g-coord-notify", "agent", COORDINATOR, Action.NOTIFICATION_CREATE, NOTIFY_TARGET),
            grant("g-outsider-task", "user", OUTSIDER, Action.TASK_CREATE, TASK_TARGET),
            grant("g-hr-sheet", "user", HR, Action.SOURCE_READ, SHEET),
            grant("g-hr-source-task", "user", HR, Action.TASK_READ, SOURCE_TASK),
            # HR có quyền create nhưng không được dùng để bù quyền caller.
            grant("g-hr-task", "user", HR, Action.TASK_CREATE, TASK_TARGET),
            grant("g-hr-notify", "user", HR, Action.NOTIFICATION_CREATE, NOTIFY_TARGET),
        ],
        "approval_rules": [
            {"rule_id": "r-task", "action": Action.TASK_CREATE.value},
            {"rule_id": "r-notify", "action": Action.NOTIFICATION_CREATE.value},
        ],
    }


def entry(action, resource):
    return ScopeEntry(action=action, resource_type=resource.resource_type, resource_id=resource.resource_id)


def scope(scope_ref, initiator):
    return ExecutionScope(
        scope_ref=scope_ref,
        org_id=ORG,
        initiator_user_id=initiator,
        entries=frozenset(
            {entry(Action.TASK_CREATE, TASK_TARGET), entry(Action.NOTIFICATION_CREATE, NOTIFY_TARGET)}
        ),
    )


class DictScopes:
    def __init__(self, *scopes):
        self._scopes = {item.scope_ref: item for item in scopes}

    def resolve_scope(self, org_id, scope_ref):
        return self._scopes.get(scope_ref)


EVALUATOR = PolicyEvaluator(
    load_policy(policy_data()),
    DictScopes(scope("scope-test-ops", OPS), scope("scope-test-outsider", OUTSIDER)),
)


def caller(initiator=OPS, scope_ref="scope-test-ops"):
    return ExecutionContext(
        context_id="ctx-caller",
        org_id=ORG,
        initiator_user_id=initiator,
        actor_agent_id=COORDINATOR,
        actor_chain=(COORDINATOR,),
        run_id="run-test",
        task_id=SOURCE_TASK.resource_id,
        execution_scope_ref=scope_ref,
    )


def hr_context(user=HR):
    return ExecutionContext(context_id="ctx-hr", org_id=ORG, initiator_user_id=user)


def proposal(**update):
    values = {
        "org_id": ORG,
        "proposal_id": "proposal-test-1",
        "revision": 2,
        "status": ProposalStatus.APPROVED,
        "action": ACTION,
        "content_digest": APPROVED_DIGEST,
        "recipient_ref": HR,
        "approver_ref": OPS,
        "payload_ref": "payload-test-1",
        "expires_at": NOW + timedelta(hours=1),
        "version": 3,
    }
    values.update(update)
    return ProposalRecord(**values)


def intent(**update):
    values = {
        "org_id": ORG,
        "proposal_id": "proposal-test-1",
        "revision": 2,
        "payload_digest": APPROVED_DIGEST,
        "recipient_ref": HR,
    }
    values.update(update)
    return DispatchIntent(**values)


CONTENT = [AccessRequirement(action=Action.SOURCE_READ, resource=SHEET)]
EVIDENCE = [AccessRequirement(action=Action.TASK_READ, resource=SOURCE_TASK)]


def test_binding_gate_passes_on_exact_match():
    result = binding_gate(proposal(), intent(), PAYLOAD, digest=fake_digest, now=NOW)
    assert result.passed
    assert result.gate is HandoffGate.BINDING


@pytest.mark.parametrize(
    ("record", "dispatch", "payload", "now", "reason"),
    [
        (proposal(status=ProposalStatus.PENDING), intent(), PAYLOAD, NOW, GateReason.PROPOSAL_NOT_APPROVED),
        (proposal(status=ProposalStatus.SUPERSEDED), intent(), PAYLOAD, NOW, GateReason.PROPOSAL_NOT_APPROVED),
        (None, intent(), PAYLOAD, NOW, GateReason.PROPOSAL_NOT_APPROVED),
        (proposal(), intent(proposal_id="proposal-test-2"), PAYLOAD, NOW, GateReason.PROPOSAL_MISMATCH),
        (proposal(), intent(revision=1), PAYLOAD, NOW, GateReason.REVISION_MISMATCH),
        (proposal(), intent(recipient_ref=OUTSIDER), PAYLOAD, NOW, GateReason.RECIPIENT_MISMATCH),
        (proposal(), intent(payload_digest="sha256:test-other"), PAYLOAD, NOW, GateReason.DIGEST_MISMATCH),
        (proposal(), intent(), {**PAYLOAD, "body": "edited"}, NOW, GateReason.DIGEST_MISMATCH),
        (proposal(), intent(), PAYLOAD, NOW + timedelta(hours=1), GateReason.EXPIRED),
        (proposal(), intent(), PAYLOAD, NOW.replace(tzinfo=None), GateReason.BINDING_UNVERIFIABLE),
    ],
)
def test_binding_gate_fails_on_mismatch(record, dispatch, payload, now, reason):
    result = binding_gate(record, dispatch, payload, digest=fake_digest, now=now)
    assert result.outcome is GateOutcome.BINDING_FAILED
    assert result.reason is reason


def test_binding_gate_fails_closed_when_digest_raises():
    def broken_digest(payload):
        raise ValueError("cannot serialize")

    result = binding_gate(proposal(), intent(), PAYLOAD, digest=broken_digest, now=NOW)
    assert result.reason is GateReason.BINDING_UNVERIFIABLE


def test_caller_gate_passes_with_requester_agent_and_scope():
    result = caller_authority_gate(
        EVALUATOR, caller(), task_target=TASK_TARGET, notification_target=NOTIFY_TARGET,
        payload_digest=APPROVED_DIGEST,
    )
    assert result.passed


def test_hr_recipient_allow_does_not_compensate_caller_deny():
    # Outsider có task.create nhưng không có notification.create; HR có cả hai.
    caller_result = caller_authority_gate(
        EVALUATOR,
        caller(initiator=OUTSIDER, scope_ref="scope-test-outsider"),
        task_target=TASK_TARGET,
        notification_target=NOTIFY_TARGET,
        payload_digest=APPROVED_DIGEST,
    )
    assert caller_result.outcome is GateOutcome.WAITING_ACCESS
    assert caller_result.reason is GateReason.CALLER_ACCESS_MISSING

    full = evaluate_hr_handoff_gates(
        EVALUATOR,
        proposal=proposal(),
        intent=intent(),
        approved_payload=PAYLOAD,
        digest=fake_digest,
        now=NOW,
        caller=caller(initiator=OUTSIDER, scope_ref="scope-test-outsider"),
        task_target=TASK_TARGET,
        notification_target=NOTIFY_TARGET,
        recipient=hr_context(),
        content=CONTENT,
        evidence=EVIDENCE,
    )
    assert full.gate is HandoffGate.CALLER_AUTHORITY
    assert full.outcome is GateOutcome.WAITING_ACCESS


def test_caller_gate_requires_run_scope():
    no_scope = caller().model_copy(update={"execution_scope_ref": None})
    result = caller_authority_gate(
        EVALUATOR, no_scope, task_target=TASK_TARGET, notification_target=NOTIFY_TARGET,
        payload_digest=APPROVED_DIGEST,
    )
    assert result.outcome is GateOutcome.WAITING_ACCESS
    assert result.reason is GateReason.CALLER_CONTEXT_INCOMPLETE


def test_recipient_gate_passes_when_hr_reads_everything():
    result = recipient_access_gate(EVALUATOR, hr_context(), content=CONTENT, evidence=EVIDENCE)
    assert result.passed


def test_missing_recipient_evidence_access_is_waiting_access():
    evidence = [*EVIDENCE, AccessRequirement(action=Action.KNOWLEDGE_RETRIEVE, resource=KB)]
    result = recipient_access_gate(EVALUATOR, hr_context(), content=CONTENT, evidence=evidence)
    assert result.outcome is GateOutcome.WAITING_ACCESS
    assert result.reason is GateReason.RECIPIENT_ACCESS_MISSING


def test_missing_recipient_content_access_is_waiting_access():
    result = recipient_access_gate(EVALUATOR, hr_context(OUTSIDER), content=CONTENT, evidence=[])
    assert result.outcome is GateOutcome.WAITING_ACCESS


def test_recipient_context_must_be_human_viewer():
    result = recipient_access_gate(EVALUATOR, caller(), content=CONTENT, evidence=EVIDENCE)
    assert result.reason is GateReason.RECIPIENT_CONTEXT_INVALID


def test_recipient_requirement_rejects_effect_action():
    with pytest.raises(ValidationError):
        AccessRequirement(action=Action.TASK_CREATE, resource=TASK_TARGET)


def test_all_gates_pass_end_to_end():
    result = evaluate_hr_handoff_gates(
        EVALUATOR,
        proposal=proposal(),
        intent=intent(),
        approved_payload=PAYLOAD,
        digest=fake_digest,
        now=NOW,
        caller=caller(),
        task_target=TASK_TARGET,
        notification_target=NOTIFY_TARGET,
        recipient=hr_context(),
        content=CONTENT,
        evidence=EVIDENCE,
    )
    assert result.passed
    assert result.gate is HandoffGate.RECIPIENT_ACCESS


def test_binding_failure_stops_before_access_checks():
    result = evaluate_hr_handoff_gates(
        EVALUATOR,
        proposal=proposal(),
        intent=intent(revision=1),
        approved_payload=PAYLOAD,
        digest=fake_digest,
        now=NOW,
        caller=caller(),
        task_target=TASK_TARGET,
        notification_target=NOTIFY_TARGET,
        recipient=hr_context(OUTSIDER),
        content=CONTENT,
        evidence=EVIDENCE,
    )
    assert result.gate is HandoffGate.BINDING
    assert result.outcome is GateOutcome.BINDING_FAILED


def test_binding_gate_digest_covers_recipient_and_action():
    other = "user-test-outsider"
    moved = binding_gate(
        proposal(recipient_ref=other), intent(recipient_ref=other), PAYLOAD, digest=fake_digest, now=NOW
    )
    assert moved.reason is GateReason.DIGEST_MISMATCH
    relabeled = binding_gate(proposal(action="task.create"), intent(), PAYLOAD, digest=fake_digest, now=NOW)
    assert relabeled.reason is GateReason.DIGEST_MISMATCH
