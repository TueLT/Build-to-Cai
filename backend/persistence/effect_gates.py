"""Nối 3 gate của effect (Spec 005 §5, Spec 009 §5) với policy và dữ liệu thật.

Quy ước resource (đề xuất, cần chốt cùng registry ở T04):
- Quyền tạo việc cho người nhận: `task.create` và `notification.create` trên resource mang ID
  của người nhận, nghĩa là "được giao việc cho người này".
- Người nhận phải đọc được nội dung: task vừa tạo và mọi source được trích dẫn trong payload.
- Gate recipient còn kiểm người nhận vẫn giữ `recipient_role` của effect trong Template version
  run đã pin và vẫn khả dụng lúc thực thi (member có thể đổi sau khi proposal được duyệt).
"""

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import Engine

from domain.canonical import content_digest, proposal_content_digest
from domain.sources import source_resource_id
from governance.approvals.effect_gates import AccessRequirement, GateOutcome, GateReason, evaluate_effect_gates
from governance.approvals.records import DispatchIntent
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ResourceRef
from governance.auth.evaluator import PolicyEvaluator
from governance.ports import PolicyRepository
from persistence.audit import AuditedAuthorizer
from persistence.approvals import PgApprovalStore
from persistence.effect import EffectContext, GateVerdict
from persistence.identity import PgContextResolver
from template.effects import recipient_eligible


class PolicyEffectGates:
    """Callable dùng làm `gates` cho PgEffectPort."""

    def __init__(
        self,
        engine: Engine,
        *,
        policies: PolicyRepository,
        approvals: PgApprovalStore | None = None,
        resolver: PgContextResolver | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        eligibility: Callable[..., bool] = recipient_eligible,
    ) -> None:
        self._policies = policies
        self._approvals = approvals or PgApprovalStore(engine)
        self._resolver = resolver or PgContextResolver(engine)
        self._clock = clock
        self._eligibility = eligibility

    def __call__(self, conn, ctx: EffectContext) -> GateVerdict:
        request = ctx.request
        proposal = self._approvals.get_proposal(ctx.org_id, request.proposal_id, request.proposal_revision)
        if proposal is None:
            return GateVerdict(passed=False, status="failed", reason="proposal_missing")
        try:
            approved_payload = self._approvals.load_approved_payload(ctx.org_id, proposal.payload_ref)
        except LookupError:
            return GateVerdict(passed=False, status="failed", reason="proposal_not_approved")

        caller = self._resolver.resolve_run_context(ctx.org_id, request.run_id)
        recipient = self._resolver.resolve_viewer_context(ctx.org_id, request.recipient_ref)
        if caller is None or recipient is None:
            return GateVerdict(passed=False, reason="context_unresolved")

        authorizer = AuditedAuthorizer(PolicyEvaluator(self._policies.current_policy(ctx.org_id), self._resolver), conn)
        payload_body = request.payload.model_dump(mode="json")
        source_ids = set(payload_body.get("source_refs", []))
        for item in [*payload_body.get("observations", []), *payload_body.get("hypotheses", [])]:
            source_ids.update(item.get("source_refs", []))
        # Evidence tool connector (source_id theo lần gọi) kiểm quyền trên nguồn của tool (Spec 012).
        source_ids = {source_resource_id(source_id) for source_id in source_ids}
        intent = DispatchIntent(
            org_id=ctx.org_id,
            proposal_id=request.proposal_id,
            revision=request.proposal_revision,
            payload_digest=proposal_content_digest(
                action=proposal.action,
                recipient_ref=request.recipient_ref,
                canonical_payload=payload_body,
            ),
            recipient_ref=request.recipient_ref,
        )
        target = _ref(ctx.org_id, ResourceType.TASK, request.recipient_ref)
        result = evaluate_effect_gates(
            authorizer,
            proposal=proposal,
            intent=intent,
            approved_payload=approved_payload,
            digest=content_digest,
            now=self._clock(),
            caller=caller,
            task_target=target,
            notification_target=_ref(ctx.org_id, ResourceType.NOTIFICATION, request.recipient_ref),
            recipient=recipient,
            content=[AccessRequirement(action=Action.TASK_READ, resource=target)],
            evidence=[
                AccessRequirement(
                    action=Action.SOURCE_READ, resource=_ref(ctx.org_id, ResourceType.SOURCE, source_id)
                )
                for source_id in sorted(source_ids)
            ],
        )
        if result.outcome is GateOutcome.PASS:
            # Approval không giữ quyền nguồn: kiểm requester ∩ agent ∩ scope ngay trước effect.
            for source_id in sorted(source_ids):
                decision = authorizer.authorize(caller, Action.SOURCE_READ,
                    _ref(ctx.org_id, ResourceType.SOURCE, source_id))
                if not decision.allowed:
                    return GateVerdict(passed=False, status="waiting_access", reason="caller_source_access_missing")
            # Gate recipient: vẫn giữ recipient_role và vẫn khả dụng lúc thực thi.
            if not self._eligibility(conn, request.run_id, request.effect_type, request.recipient_ref):
                return GateVerdict(passed=False, status="waiting_access", reason=GateReason.RECIPIENT_NOT_ELIGIBLE.value)
            return GateVerdict(passed=True)
        status = "failed" if result.outcome is GateOutcome.BINDING_FAILED else "waiting_access"
        return GateVerdict(passed=False, status=status, reason=result.reason.value)


def _ref(org_id: str, resource_type: ResourceType, resource_id: str) -> ResourceRef:
    return ResourceRef(org_id=org_id, resource_type=resource_type, resource_id=resource_id)
