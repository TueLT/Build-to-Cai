"""Ba gate của effect (Spec 005 §5, ADR 004 D01, Spec 009 §5): hàm thuần trên dữ liệu đã resolve.

Kết quả chỉ là pass, binding_failed hoặc waiting_access; không bao giờ tạo task/notification một phần.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

from governance.approvals.records import DispatchIntent, ProposalRecord, ProposalStatus
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.ports import Authorizer, PayloadDigest


class EffectGate(StrEnum):
    BINDING = "binding"
    CALLER_AUTHORITY = "caller_authority"
    RECIPIENT_ACCESS = "recipient_access"


class GateOutcome(StrEnum):
    PASS = "pass"
    BINDING_FAILED = "binding_failed"
    WAITING_ACCESS = "waiting_access"


class GateReason(StrEnum):
    """Lý do an toàn cho requester; không nêu nội dung hoặc resource bị chặn."""

    OK = "ok"
    PROPOSAL_NOT_APPROVED = "proposal_not_approved"
    PROPOSAL_MISMATCH = "proposal_mismatch"
    REVISION_MISMATCH = "revision_mismatch"
    RECIPIENT_MISMATCH = "recipient_mismatch"
    DIGEST_MISMATCH = "digest_mismatch"
    EXPIRED = "expired"
    BINDING_UNVERIFIABLE = "binding_unverifiable"
    CALLER_CONTEXT_INCOMPLETE = "caller_context_incomplete"
    CALLER_ACCESS_MISSING = "caller_access_missing"
    RECIPIENT_CONTEXT_INVALID = "recipient_context_invalid"
    RECIPIENT_ACCESS_MISSING = "recipient_access_missing"
    # Org Template: người nhận không còn giữ recipient_role của effect hoặc không khả dụng (Spec 009 §5).
    RECIPIENT_NOT_ELIGIBLE = "recipient_not_eligible"
    ACCESS_CHECK_FAILED = "access_check_failed"


class GateResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    gate: EffectGate
    outcome: GateOutcome
    reason: GateReason

    @property
    def passed(self) -> bool:
        return self.outcome is GateOutcome.PASS


class AccessRequirement(BaseModel):
    """Một read action người nhận cần có để hiểu nội dung effect (nội dung hoặc evidence provenance)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Action
    resource: ResourceRef

    @model_validator(mode="after")
    def _read_only(self) -> "AccessRequirement":
        if ACTION_REGISTRY[self.action].kind is not ActionKind.READ:
            raise ValueError("recipient requirement chỉ nhận read action")
        return self


def _result(gate: EffectGate, outcome: GateOutcome, reason: GateReason) -> GateResult:
    return GateResult(gate=gate, outcome=outcome, reason=reason)


def binding_gate(
    proposal: ProposalRecord | None,
    intent: DispatchIntent,
    approved_payload: Any,
    *,
    digest: PayloadDigest,
    now: datetime,
) -> GateResult:
    """Proposal approved và proposal/revision/digest/recipient/hạn khớp.

    Digest recompute trên {action, recipient_ref, canonical_payload} như Spec 004 §1,
    nên `digest` là hàm canonical digest tổng quát (api.schemas.canonical.content_digest).
    """
    gate = EffectGate.BINDING

    def fail(reason: GateReason) -> GateResult:
        return _result(gate, GateOutcome.BINDING_FAILED, reason)

    if proposal is None or proposal.status is not ProposalStatus.APPROVED:
        return fail(GateReason.PROPOSAL_NOT_APPROVED)
    if proposal.org_id != intent.org_id or proposal.proposal_id != intent.proposal_id:
        return fail(GateReason.PROPOSAL_MISMATCH)
    if proposal.revision != intent.revision:
        return fail(GateReason.REVISION_MISMATCH)
    if proposal.recipient_ref != intent.recipient_ref:
        return fail(GateReason.RECIPIENT_MISMATCH)
    if now.tzinfo is None:
        return fail(GateReason.BINDING_UNVERIFIABLE)
    if now >= proposal.expires_at:
        return fail(GateReason.EXPIRED)
    try:
        recomputed = digest(
            {
                "action": proposal.action,
                "recipient_ref": proposal.recipient_ref,
                "canonical_payload": approved_payload,
            }
        )
    except Exception:
        return fail(GateReason.BINDING_UNVERIFIABLE)
    if not isinstance(recomputed, str) or not recomputed:
        return fail(GateReason.BINDING_UNVERIFIABLE)
    if not (recomputed == proposal.content_digest == intent.payload_digest):
        return fail(GateReason.DIGEST_MISMATCH)
    return _result(gate, GateOutcome.PASS, GateReason.OK)


def caller_authority_gate(
    authorizer: Authorizer,
    caller: ExecutionContext,
    *,
    task_target: ResourceRef,
    notification_target: ResourceRef,
    payload_digest: str,
) -> GateResult:
    """Initiator + actor agent + execution_scope_ref của run được task.create và notification.create.

    Context người nhận không được dùng ở đây: quyền nhận không bù quyền create của caller.
    """
    gate = EffectGate.CALLER_AUTHORITY
    if caller.actor_agent_id is None or caller.execution_scope_ref is None or caller.run_id is None:
        return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.CALLER_CONTEXT_INCOMPLETE)
    if (
        task_target.resource_type is not ResourceType.TASK
        or notification_target.resource_type is not ResourceType.NOTIFICATION
    ):
        return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.ACCESS_CHECK_FAILED)
    checks = (
        (Action.TASK_CREATE, task_target),
        (Action.NOTIFICATION_CREATE, notification_target),
    )
    for action, target in checks:
        try:
            decision = authorizer.authorize(caller, action, target, payload_digest)
        except Exception:
            return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.ACCESS_CHECK_FAILED)
        if not decision.allowed:
            return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.CALLER_ACCESS_MISSING)
    return _result(gate, GateOutcome.PASS, GateReason.OK)


def recipient_access_gate(
    authorizer: Authorizer,
    recipient: ExecutionContext,
    *,
    content: Sequence[AccessRequirement],
    evidence: Sequence[AccessRequirement],
) -> GateResult:
    """Context người nhận (human, không run) đọc được toàn bộ nội dung và evidence provenance bắt buộc."""
    gate = EffectGate.RECIPIENT_ACCESS
    if recipient.is_agent_execution or recipient.execution_scope_ref is not None:
        return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.RECIPIENT_CONTEXT_INVALID)
    for requirement in (*content, *evidence):
        try:
            decision = authorizer.authorize(recipient, requirement.action, requirement.resource)
        except Exception:
            return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.ACCESS_CHECK_FAILED)
        if not decision.allowed:
            return _result(gate, GateOutcome.WAITING_ACCESS, GateReason.RECIPIENT_ACCESS_MISSING)
    return _result(gate, GateOutcome.PASS, GateReason.OK)


def evaluate_effect_gates(
    authorizer: Authorizer,
    *,
    proposal: ProposalRecord | None,
    intent: DispatchIntent,
    approved_payload: Any,
    digest: PayloadDigest,
    now: datetime,
    caller: ExecutionContext,
    task_target: ResourceRef,
    notification_target: ResourceRef,
    recipient: ExecutionContext,
    content: Sequence[AccessRequirement],
    evidence: Sequence[AccessRequirement],
) -> GateResult:
    """Chạy binding → caller → recipient; dừng ở gate đầu tiên không pass."""
    binding = binding_gate(proposal, intent, approved_payload, digest=digest, now=now)
    if not binding.passed:
        return binding
    caller_result = caller_authority_gate(
        authorizer,
        caller,
        task_target=task_target,
        notification_target=notification_target,
        payload_digest=intent.payload_digest,
    )
    if not caller_result.passed:
        return caller_result
    return recipient_access_gate(authorizer, recipient, content=content, evidence=evidence)
