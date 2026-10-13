"""Evaluator thuần: authorize(context, action, resource, payload_digest) → Decision, fail closed."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from governance.auth.actions import Action, lookup_action
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef
from governance.auth.decision import (
    ApprovalRequirement,
    Authorization,
    Decision,
    ReasonCode,
)
from governance.auth.policy import Grant, PolicyDocument, PrincipalType
from governance.ports import ScopeLookup

# Obligations khởi điểm rỗng; obligation nào ngoài tập này → deny.
SUPPORTED_OBLIGATIONS: frozenset[str] = frozenset()

MAX_SCOPE_DEPTH = 16


class _Denied(Exception):
    def __init__(self, reason: ReasonCode, matched: tuple[str, ...] = ()) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.matched = matched


def check_delegation(parent: ExecutionScope, child: ExecutionScope) -> ReasonCode | None:
    """None khi child hợp lệ: cùng org/initiator, trỏ đúng parent, entries ⊆ parent."""
    if child.parent_scope_ref != parent.scope_ref:
        return ReasonCode.SCOPE_INVALID
    if child.org_id != parent.org_id or child.initiator_user_id != parent.initiator_user_id:
        return ReasonCode.SCOPE_INVALID
    if not child.entries <= parent.entries:
        return ReasonCode.DELEGATION_WIDENED
    return None


class PolicyEvaluator:
    """Chỉ quyết định, không đọc DB; scope được lookup qua ScopeLookup đã inject."""

    def __init__(
        self,
        policy: PolicyDocument,
        scopes: ScopeLookup,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        id_factory: Callable[[], str] = lambda: uuid4().hex,
    ) -> None:
        self._policy = policy
        self._scopes = scopes
        self._clock = clock
        self._id_factory = id_factory

    @property
    def policy_version(self) -> str:
        return self._policy.policy_version

    def authorize(
        self,
        context: ExecutionContext,
        action: Action | str,
        resource: ResourceRef,
        payload_digest: str | None = None,
    ) -> Decision:
        try:
            matched, approval = self._evaluate(context, action, resource, payload_digest)
        except _Denied as denied:
            return self._deny(denied.reason, denied.matched)
        except Exception:
            return self._deny(ReasonCode.EVALUATOR_ERROR)
        try:
            return Decision(
                decision_id=self._id_factory(),
                policy_version=self._policy.policy_version,
                evaluated_at=self._clock(),
                authorization=Authorization.ALLOW,
                approval=approval,
                reason_code=ReasonCode.ALLOWED,
                obligations=(),
                matched_policy=matched,
            )
        except Exception:
            return self._deny(ReasonCode.EVALUATOR_ERROR)

    def _evaluate(
        self,
        context: ExecutionContext,
        action: Action | str,
        resource: ResourceRef,
        payload_digest: str | None,
    ) -> tuple[tuple[str, ...], ApprovalRequirement]:
        if not isinstance(context, ExecutionContext) or not (
            context.context_id and context.org_id and context.initiator_user_id
        ):
            raise _Denied(ReasonCode.CONTEXT_INVALID)
        found = lookup_action(action)
        if found is None:
            raise _Denied(ReasonCode.ACTION_UNKNOWN)
        action, spec = found
        if not isinstance(resource, ResourceRef) or resource.resource_type is not spec.resource_type:
            raise _Denied(ReasonCode.RESOURCE_INVALID)
        if not (context.org_id == resource.org_id == self._policy.org_id):
            raise _Denied(ReasonCode.ORG_MISMATCH)
        if spec.requires_payload_digest and not payload_digest:
            raise _Denied(ReasonCode.PAYLOAD_DIGEST_REQUIRED)

        if context.is_agent_execution:
            matched = self._evaluate_agent_execution(context, action, resource)
        else:
            viewer = self._match_grants(
                PrincipalType.USER, context.initiator_user_id, context, action, resource
            )
            if not viewer:
                raise _Denied(self._user_denied(context.initiator_user_id, action, resource, ReasonCode.VIEWER_DENIED))
            matched = viewer

        self._check_obligations(matched)
        rule_ids = self._approval_rule_ids(action, resource)
        approval = ApprovalRequirement.REQUIRED if rule_ids else ApprovalRequirement.NOT_REQUIRED
        return tuple(grant.grant_id for grant in matched) + rule_ids, approval

    def _evaluate_agent_execution(
        self, context: ExecutionContext, action: Action, resource: ResourceRef
    ) -> list[Grant]:
        # Quyền caller = requester ∩ agent ∩ execution scope; không dùng quyền coordinator.
        if context.actor_agent_id is None:
            raise _Denied(ReasonCode.CONTEXT_INVALID)
        if context.execution_scope_ref is None:
            raise _Denied(ReasonCode.SCOPE_MISSING)
        scope = self._resolve_scope_chain(context)

        requester = self._match_grants(
            PrincipalType.USER, context.initiator_user_id, context, action, resource
        )
        if not requester:
            raise _Denied(self._user_denied(context.initiator_user_id, action, resource, ReasonCode.REQUESTER_DENIED))
        agent = self._match_grants(
            PrincipalType.AGENT, context.actor_agent_id, context, action, resource
        )
        if not agent:
            raise _Denied(ReasonCode.AGENT_DENIED)
        if not scope.permits(action, resource):
            raise _Denied(ReasonCode.SCOPE_DENIED)
        return requester + agent

    def _user_denied(self, user_id: str, action: Action, resource: ResourceRef, default: ReasonCode) -> ReasonCode:
        """Spec 069 D4: grant dùng tool bị policy role trên connector giữ lại → mã riêng để admin tra được lý do."""
        withholds = getattr(self._policy, "withholds", None)
        if withholds is not None and withholds(user_id, action, resource.resource_id):
            return ReasonCode.ROLE_CONNECTOR_DENIED
        return default

    def _resolve_scope_chain(self, context: ExecutionContext) -> ExecutionScope:
        assert context.execution_scope_ref is not None
        scope = self._scopes.resolve_scope(context.org_id, context.execution_scope_ref)
        if scope is None:
            raise _Denied(ReasonCode.SCOPE_UNRESOLVED)
        if not isinstance(scope, ExecutionScope) or (
            scope.scope_ref != context.execution_scope_ref
            or scope.org_id != context.org_id
            or scope.initiator_user_id != context.initiator_user_id
            or (scope.agent_id is not None and scope.agent_id != context.actor_agent_id)
        ):
            raise _Denied(ReasonCode.SCOPE_INVALID)

        seen = {scope.scope_ref}
        child = scope
        for _ in range(MAX_SCOPE_DEPTH):
            if child.parent_scope_ref is None:
                return scope
            if child.parent_scope_ref in seen:
                raise _Denied(ReasonCode.SCOPE_INVALID)
            parent = self._scopes.resolve_scope(context.org_id, child.parent_scope_ref)
            if parent is None:
                raise _Denied(ReasonCode.SCOPE_UNRESOLVED)
            problem = check_delegation(parent, child)
            if problem is not None:
                raise _Denied(problem)
            seen.add(parent.scope_ref)
            child = parent
        raise _Denied(ReasonCode.SCOPE_INVALID)

    def _match_grants(
        self,
        principal_type: PrincipalType,
        principal_id: str,
        context: ExecutionContext,
        action: Action,
        resource: ResourceRef,
    ) -> list[Grant]:
        return [
            grant
            for grant in self._policy.grants
            if grant.principal_type is principal_type
            and grant.principal_id == principal_id
            and grant.action is action
            and grant.resource_type is resource.resource_type
            and grant.resource_id == resource.resource_id
            and _condition_holds(grant, context)
        ]

    def _check_obligations(self, grants: list[Grant]) -> None:
        for grant in grants:
            if any(item not in SUPPORTED_OBLIGATIONS for item in grant.obligations):
                raise _Denied(ReasonCode.OBLIGATION_UNSUPPORTED, (grant.grant_id,))

    def _approval_rule_ids(self, action: Action, resource: ResourceRef) -> tuple[str, ...]:
        return tuple(
            rule.rule_id
            for rule in self._policy.approval_rules
            if rule.action is action and rule.resource_id in (None, resource.resource_id)
        )

    def _deny(self, reason: ReasonCode, matched: tuple[str, ...] = ()) -> Decision:
        try:
            evaluated_at = self._clock()
            decision_id = self._id_factory()
            return Decision(
                decision_id=decision_id,
                policy_version=self._policy.policy_version,
                evaluated_at=evaluated_at,
                authorization=Authorization.DENY,
                approval=ApprovalRequirement.NOT_REQUIRED,
                reason_code=reason,
                matched_policy=matched,
            )
        except Exception:
            return Decision(
                decision_id=uuid4().hex,
                policy_version=self._policy.policy_version,
                evaluated_at=datetime.now(UTC),
                authorization=Authorization.DENY,
                approval=ApprovalRequirement.NOT_REQUIRED,
                reason_code=ReasonCode.EVALUATOR_ERROR,
            )


def _condition_holds(grant: Grant, context: ExecutionContext) -> bool:
    coordinator = grant.condition.via_coordinator_agent_id
    if coordinator is None:
        return True
    return coordinator in context.actor_chain and coordinator != context.actor_agent_id
