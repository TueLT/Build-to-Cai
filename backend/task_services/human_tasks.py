"""Human task: admission cho runtime và API gửi kết quả/hủy (Spec 009 §3; S4, S5).

`PgHumanAssignmentPort` là `HumanAssignmentPort` của Coordinator:

1. Người nhận là principal `user` của org (kind từ `principals`); agent đi đường cũ.
2. Interaction rule của Template version run đã pin + member hiện hành (role, khả dụng, tuyến
   báo cáo) quyết định có được giao và có cần duyệt (`template.interactions`).
3. `task.create` trên người nhận trong requester ∩ agent: authorize bằng execution context của
   run cha (requester, agent, scope đã thu hẹp) — delegation không mở rộng quyền. Approval rule
   của policy trên `task.create` đưa assignment vào `pending_approval` như luồng duyệt giao việc.

`HumanTaskServices` phục vụ `POST /tasks/{id}/result` (chỉ assignee) và `POST /tasks/{id}/cancel`
(chỉ requester, S4). Service chỉ ghi kết quả bền; worker mới resume run cha.
"""

from typing import Any

from sqlalchemy import select

from domain.canonical import proposal_content_digest
from governance.auth.actions import Action, ResourceType
from governance.auth.decision import ApprovalRequirement
from harness.coordination.orchestrator import (
    HUMAN_TASK_ACTION, AssignmentRecord, HumanAdmission, InvalidRunState, RunRecord,
)
from harness.runtime.messages import platform_message
from harness.runtime.types import DelegationRequest, HumanTaskResult
from persistence.human_tasks import (
    CANCEL_OPERATION, RESULT_OPERATION, HumanTaskConflict, HumanTaskIdempotencyConflict, PgHumanTaskStore,
)
from persistence.run_configs import MissingRunConfiguration
from persistence.schema import member_profiles, principals, role_memberships
from persistence.user_preferences import user_locale
from task_services.platform import Conflict, Denied, PlatformServices
from template.effects import pinned_template
from template.interactions import decide_human_assignment
from template.repository import current_pin


class PgHumanAssignmentPort:
    def __init__(self, services: PlatformServices, store: PgHumanTaskStore | None = None) -> None:
        self._services = services
        self._engine = services.engine
        self._store = store or PgHumanTaskStore(services.engine)

    def admit(self, parent: RunRecord, request: DelegationRequest) -> HumanAdmission | None:
        target = request.target_agent_id
        with self._engine.connect() as conn:
            kind = conn.execute(select(principals.c.kind).where(
                principals.c.org_id == parent.org_id, principals.c.principal_id == target)).scalar_one_or_none()
            if kind != "user":
                return None
            try:
                template = pinned_template(conn, parent.run_id)
            except MissingRunConfiguration as exc:
                raise InvalidRunState("run thiếu cấu hình đã pin; không giao việc cho người") from exc
            pin = current_pin(conn, parent.org_id)
            if pin is None:
                raise InvalidRunState("org không còn Template hiện hành: không giao việc cho người")
            # Member hiện hành (cùng nguồn với routing effect): role, tuyến báo cáo, khả dụng.
            profiles = conn.execute(
                select(member_profiles.c.principal_id, member_profiles.c.reports_to_principal_id,
                       member_profiles.c.availability, principals.c.status)
                .join(principals, (principals.c.org_id == member_profiles.c.org_id)
                      & (principals.c.principal_id == member_profiles.c.principal_id))
                .where(member_profiles.c.org_id == parent.org_id, member_profiles.c.template_version == pin.version)
            ).all()
            roles = set(conn.execute(select(role_memberships.c.role_id).where(
                role_memberships.c.org_id == parent.org_id, role_memberships.c.template_version == pin.version,
                role_memberships.c.principal_id == target)).scalars())
        profile = next((row for row in profiles if row.principal_id == target), None)
        decision = decide_human_assignment(
            template.rules.interactions,
            agent_id=parent.agent_id,
            requester_id=parent.initiator_id,
            target_id=target,
            target_role_ids=roles,
            target_available=profile is not None and profile.availability == "available" and profile.status == "active",
            reports_to={row.principal_id: row.reports_to_principal_id for row in profiles},
        )
        if not decision.allowed:
            raise InvalidRunState(f"không được giao việc cho {target}: {decision.reason}")
        context = self._services.resolver.resolve_run_context(parent.org_id, parent.run_id)
        if context is None:
            raise Denied("context_unresolved")
        # task.create là action effect: bind đúng nội dung việc được giao (Spec 005 §3).
        digest = proposal_content_digest(action=HUMAN_TASK_ACTION, recipient_ref=target, canonical_payload={
            "delegation_key": request.delegation_key, "objective": request.objective, "input_refs": request.input_refs})
        authorization = self._services.authorize(context, Action.TASK_CREATE, ResourceType.TASK, target,
                                                 payload_digest=digest, approval_handled=True)
        # Approval rule của policy trên `task.create` đi cùng luồng duyệt giao việc sẵn có (proposal
        # trước khi tạo task), như interaction rule `requires_approval` hoặc người nhận ngoài chuỗi.
        if authorization.approval is ApprovalRequirement.REQUIRED:
            return HumanAdmission(requires_approval=True, reason="policy_approval_rule")
        return HumanAdmission(requires_approval=decision.requires_approval, reason=decision.reason)

    def dispatch(self, assignment: AssignmentRecord) -> str | None:
        return self._store.dispatch(assignment)


class HumanTaskServices:
    def __init__(self, services: PlatformServices, store: PgHumanTaskStore | None = None) -> None:
        self._services = services
        self._store = store or PgHumanTaskStore(services.engine)

    def submit_result(self, verified_user_id: str, *, task_id: str, outcome: str, summary: str,
                      refs: list[str], idempotency_key: str) -> dict[str, Any]:
        """Chỉ assignee gửi, một lần mỗi task; kết quả là dữ liệu cho agent, không phải chỉ dẫn."""
        context = self._services.viewer(verified_user_id)
        task = self._services.get_task(verified_user_id, task_id=task_id)
        if task["assignee_ref"] != verified_user_id:
            self._services.audit_membership_denial(context, "task_not_assignee", resource_type="task",
                                                   resource_id=task_id)
            raise Denied("task_not_assignee")
        digest = proposal_content_digest(action=RESULT_OPERATION, recipient_ref=task_id,
                                         canonical_payload={"outcome": outcome, "summary": summary, "refs": refs})
        # Owner rule (S2): assignee đọc/xử lý task giao cho chính mình.
        self._services.authorize(context, Action.TASK_READ, ResourceType.TASK, verified_user_id, payload_digest=digest)
        result = HumanTaskResult(task_id=task_id, assignee_ref=verified_user_id, outcome=outcome,
                                 summary=summary, refs=refs, reason="submitted")
        return self._record(context.org_id, task_id, verified_user_id, RESULT_OPERATION, idempotency_key,
                            digest, result, "completed" if outcome == "done" else "failed")

    def cancel(self, verified_user_id: str, *, task_id: str, reason: str | None,
               idempotency_key: str) -> dict[str, Any]:
        """Requester hủy human task (S4): không tự timeout; run cha nhận `cannot_do`."""
        context = self._services.viewer(verified_user_id)
        task = self._services.get_task(verified_user_id, task_id=task_id)
        if task["requester_id"] != verified_user_id:
            self._services.audit_membership_denial(context, "task_not_requester", resource_type="task",
                                                   resource_id=task_id)
            raise Denied("task_not_requester")
        digest = proposal_content_digest(action=CANCEL_OPERATION, recipient_ref=task_id,
                                         canonical_payload={"reason": reason or ""})
        self._services.authorize(context, Action.REQUEST_CANCEL, ResourceType.REQUEST, verified_user_id,
                                 payload_digest=digest)
        # Câu nói với người nhận nên theo ngôn ngữ tài khoản của người nhận (Spec 140 §8e).
        with self._services.engine.connect() as conn:
            locale = user_locale(conn, context.org_id, task["assignee_ref"])
        summary = platform_message("human_task.cancelled", locale=locale)
        if reason:
            summary = f"{summary} {platform_message('human_task.reason', locale=locale, reason=reason)}"
        result = HumanTaskResult(task_id=task_id, assignee_ref=task["assignee_ref"], outcome="cannot_do",
                                 summary=summary, reason="cancelled_by_requester")
        return self._record(context.org_id, task_id, verified_user_id, CANCEL_OPERATION, idempotency_key,
                            digest, result, "cancelled")

    def _record(self, org_id, task_id, actor_id, operation, key, digest, result, status) -> dict[str, Any]:
        try:
            return self._store.record_result(org_id=org_id, task_id=task_id, actor_id=actor_id, operation=operation,
                                             idempotency_key=key, payload_digest=digest, result=result, status=status)
        except HumanTaskIdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        except HumanTaskConflict as exc:
            raise Conflict(str(exc)) from exc
