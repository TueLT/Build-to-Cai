"""Worker: lấy request từ queue, chạy run, và resume run sau khi human quyết định.

Worker là nơi duy nhất chạy execution; API chỉ ghi intent bền (request, decision). Mỗi vòng
đều resolve lại context và kiểm quyền hiện hành, vì quyền có thể đã đổi sau khi request xếp hàng.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Engine, and_, select, update

from governance.auth.actions import Action, ResourceType
from governance.auth.context import ResourceRef
from governance.auth.decision import ApprovalRequirement, Authorization
from governance.auth.evaluator import PolicyEvaluator
from governance.auth.repository import PolicyNotFound
from governance.ports import PolicyRepository
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.runtime.types import ChildResult, DecisionInput, HumanTaskResult
from persistence.human_tasks import TERMINAL_TASK_STATUSES, human_result_of
from persistence.identity import PgContextResolver
from persistence.queue import ClaimedRequest, TurnQueue
from persistence.run_configs import MissingRunConfiguration
from persistence.harness_stores import PgRunStore
from persistence.schema import (
    assignments, decisions, messages, proposals, runs, run_replies, routine_occurrences, routines, tasks,
)
from domain.canonical import proposal_content_digest
from task_services.platform import Denied, PlatformServices

CoordinatorFactory = Callable[[str], Coordinator]
logger = logging.getLogger("cai.worker")


@dataclass(frozen=True)
class Processed:
    request_id: str
    run_id: str | None
    status: str
    # Lý do khi request kết thúc mà không chạy (ví dụ `template_not_configured`).
    reason: str | None = None


class Worker:
    def __init__(
        self,
        engine: Engine,
        *,
        services: PlatformServices,
        policies: PolicyRepository,
        coordinator_for_agent: CoordinatorFactory,
        coordinator_for_run: CoordinatorFactory | None = None,
        org_id: str | None = None,
    ) -> None:
        self._engine = engine
        self._services = services
        self._policies = policies
        self._coordinator_for_agent = coordinator_for_agent
        self._coordinator_for_run = coordinator_for_run
        self._org_id = org_id
        self._queue: TurnQueue = services.queue
        self._resolver: PgContextResolver = services.resolver

    # --- Vòng lặp chính ---

    def poll_once(self) -> Processed | None:
        """Claim một request và chạy tới điểm dừng đầu tiên (kết thúc hoặc chờ human)."""
        claimed = self._queue.claim_next(org_id=self._org_id)
        if claimed is None:
            return None
        return self._process(claimed)

    def resume_decided_runs(self) -> list[Processed]:
        """Resume run đang chờ approval mà human đã quyết định (decision lưu trước wakeup)."""
        processed: list[Processed] = []
        for run_id, proposal_id, revision, choice, comment in self._decided_waits():
            try:
                coordinator = self._owner_for_run(run_id)
            except MissingRunConfiguration:
                self._fail_missing_config(run_id)
                processed.append(Processed(request_id=proposal_id, run_id=run_id, status="failed"))
                continue
            decision = DecisionInput(choice=choice, proposal_revision=revision, comment=comment)
            try:
                run = coordinator.decide(run_id, decision)
            except InvalidRunState:
                continue  # run đã được resume bởi vòng khác
            coordinator.dispatch_pending(run_id)
            status = self._runs_status(run_id)
            processed.append(Processed(request_id=proposal_id, run_id=run_id, status=status))
            self._release_request(run_id, status)
        return processed

    def resume_replied_runs(self) -> list[Processed]:
        statement = select(run_replies, messages.c.text).select_from(
            run_replies.join(runs, and_(
                run_replies.c.run_id == runs.c.run_id, run_replies.c.org_id == runs.c.org_id,
                run_replies.c.wait_id == runs.c.wait_id, run_replies.c.wait_revision == runs.c.wait_revision,
            )).join(messages, run_replies.c.message_id == messages.c.message_id)
        ).where(runs.c.status == "waiting_human", runs.c.wait_reason.in_(["input", "access"]))
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            replies = conn.execute(statement).all()
        processed = []
        for reply in replies:
            try:
                run = self._services.get_run(reply.actor_id, run_id=reply.run_id)
                context = self._services.viewer(reply.actor_id)
                self._services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, run["agent_id"])
                digest = proposal_content_digest(action="run.reply", recipient_ref=reply.run_id,
                    canonical_payload={"wait_id": reply.wait_id, "wait_revision": reply.wait_revision, "text": reply.text})
                self._services.authorize(context, Action.REQUEST_REPLY, ResourceType.REQUEST,
                    reply.actor_id, payload_digest=digest)
                coordinator = self._reply_coordinator(run)
                resumed = coordinator.reply(reply.run_id, wait_id=reply.wait_id,
                    wait_revision=reply.wait_revision, actor_id=reply.actor_id, text=reply.text)
            except MissingRunConfiguration:
                self._fail_missing_config(reply.run_id)
                processed.append(Processed(request_id=run["request_id"], run_id=reply.run_id, status="failed"))
                continue
            except PolicyNotFound:
                # Org không có Template hiện hành: không có policy để kiểm reply (fail closed).
                self._fail_missing_config(reply.run_id, code="template_not_configured",
                                          message="Org chưa có Template hiện hành. Cần seed Template rồi tạo request mới.")
                processed.append(Processed(request_id=reply.run_id, run_id=reply.run_id, status="failed",
                                           reason="template_not_configured"))
                continue
            except (Denied, InvalidRunState):
                continue
            coordinator.dispatch_pending(resumed.run_id)
            status = self._runs_status(resumed.run_id)
            self._release_request(resumed.run_id, status)
            processed.append(Processed(request_id=run["request_id"], run_id=resumed.run_id, status=status))
        return processed

    def resume_human_results(self) -> list[Processed]:
        """Đưa kết quả human task (người nhận gửi hoặc requester hủy, S4) vào run cha.

        API chỉ ghi kết quả lên task; worker ghi vào assignment như kết quả child rồi resume run cha
        khi mọi sibling xong (`deliver_child_result`, Spec 009 §3 bước 5). Idempotent: assignment
        đã có kết quả không được ghi lại.
        """
        statement = (
            select(assignments.c.assignment_id, assignments.c.parent_run_id, assignments.c.delegation_key,
                   assignments.c.target_agent_id, tasks.c.task_id, tasks.c.result_payload)
            .select_from(assignments.join(tasks, and_(tasks.c.org_id == assignments.c.org_id,
                                                      tasks.c.task_id == assignments.c.task_id)))
            .where(assignments.c.assignee_kind == "user", assignments.c.result.is_(None),
                   tasks.c.status.in_(sorted(TERMINAL_TASK_STATUSES)))
            .order_by(tasks.c.updated_at, tasks.c.task_id)
        )
        if self._org_id is not None:
            statement = statement.where(assignments.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            rows = conn.execute(statement).all()
        processed = []
        for row in rows:
            raw = human_result_of(row.result_payload)
            if raw is None:
                continue  # task đóng bởi đường khác, không có kết quả người nhận
            result = ChildResult(
                assignment_id=row.assignment_id, delegation_key=row.delegation_key, child_run_id=None,
                agent_id=row.target_agent_id, status="succeeded", assignee_kind="user",
                human_result=HumanTaskResult.model_validate(raw),
            )
            try:
                coordinator = self._owner_for_run(row.parent_run_id)
                coordinator.deliver_child_result(result)
            except MissingRunConfiguration:
                self._fail_missing_config(row.parent_run_id)
                processed.append(Processed(request_id=row.task_id, run_id=row.parent_run_id, status="failed"))
                continue
            status = self._runs_status(row.parent_run_id)
            self._release_request(row.parent_run_id, status)
            processed.append(Processed(request_id=row.task_id, run_id=row.parent_run_id, status=status))
        return processed

    def _reply_coordinator(self, run):
        # Kiểm chính child snapshot trước khi chọn graph owner của parent.
        if self._coordinator_for_run is not None and run["parent_run_id"]:
            from persistence.run_configs import load_snapshot
            with self._engine.connect() as conn:
                load_snapshot(conn, run["run_id"])
        if run["parent_run_id"]:
            parent_owner = self._owner_for_run(run["parent_run_id"])
            if parent_owner.owns_specialist(run["agent_id"]):
                return parent_owner
        return self._owner_for_run(run["run_id"])

    def _owner_for_run(self, run_id):
        if self._coordinator_for_run is not None:
            return self._coordinator_for_run(run_id)
        return self._coordinator_for_agent(self._agent_of(run_id))

    def _fail_missing_config(self, run_id, *, code="missing_run_configuration",
                             message="Không thể khôi phục cấu hình đã pin. Cần tạo request mới."):
        store = PgRunStore(self._engine)
        current = store.get(run_id)
        while True:
            if current.status not in {"succeeded", "failed"}:
                store.update(current.run_id, status="failed", wait_reason=None, wait_id=None,
                    wait_revision=None, failure={"code": code, "message": message})
            if current.parent_run_id is None:
                self._release_request(current.run_id, "failed")
                break
            current = store.get(current.parent_run_id)

    # --- Nội bộ ---

    def _process(self, claimed: ClaimedRequest) -> Processed:
        context = self._resolver.resolve_viewer_context(claimed.org_id, claimed.requester_id)
        agent_resource = ResourceRef(
            org_id=claimed.org_id, resource_type=ResourceType.AGENT, resource_id=claimed.target_agent_id
        )
        try:
            evaluator = PolicyEvaluator(self._policies.current_policy(claimed.org_id), self._resolver)
        except PolicyNotFound as exc:
            # Org chưa có Template hiện hành: không có policy/agent để chạy. Kết thúc request với lý
            # do rõ ràng thay vì lỗi lặp lại mỗi vòng (không có fallback file, Spec 009 Phase F).
            logger.warning("request %s thất bại: %s", claimed.request_id, exc)
            self._queue.finish(org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version)
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="failed",
                             reason="template_not_configured")
        allowed = context is not None and (
            evaluator.authorize(context, Action.AGENT_EXECUTE, agent_resource).authorization is Authorization.ALLOW
        )
        # Routine dùng quyền creator hiện hành, không authority riêng của scheduler.
        allowed = allowed and self._routine_allowed(claimed, context, evaluator)
        if not allowed:
            # Quyền có thể đã bị thu hồi sau khi request xếp hàng: không chạy, giải phóng slot.
            self._queue.finish(
                org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version
            )
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="denied")

        try:
            history = self._services.history_for_request(claimed.requester_id, request_id=claimed.request_id)
        except Denied:
            self._queue.finish(org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version)
            self._deny_routine_occurrence(claimed)
            return Processed(request_id=claimed.request_id, run_id=None, status="denied")
        scope_ref = self._services.prepare_execution_scope(
            org_id=claimed.org_id, requester_id=claimed.requester_id, agent_id=claimed.target_agent_id
        )
        coordinator = self._coordinator_for_agent(claimed.target_agent_id)
        run = coordinator.start_run(
            org_id=claimed.org_id,
            initiator_id=claimed.requester_id,
            objective=self._message_text(claimed.message_id),
            scope_ref=scope_ref,
            conversation_id=claimed.conversation_id,
            request_id=claimed.request_id,
            history=history,
        )
        self._queue.attach_run(claimed.request_id, run.run_id)
        coordinator.dispatch_pending(run.run_id)
        status = self._runs_status(run.run_id)
        if status in {"succeeded", "failed", "cancelled"}:
            self._queue.finish(
                org_id=claimed.org_id, request_id=claimed.request_id, expected_version=claimed.version
            )
        return Processed(request_id=claimed.request_id, run_id=run.run_id, status=status)

    def _routine_allowed(self, claimed, context, evaluator) -> bool:
        with self._engine.connect() as conn:
            occurrence = conn.execute(select(routine_occurrences.c.routine_id, routines.c.creator_id)
                .join(routines, and_(routines.c.org_id == routine_occurrences.c.org_id,
                    routines.c.routine_id == routine_occurrences.c.routine_id))
                .where(routine_occurrences.c.org_id == claimed.org_id,
                    routine_occurrences.c.request_id == claimed.request_id)).first()
        if occurrence is None:
            return True  # Ordinary human message; không phải scheduled/manual trigger.
        if occurrence.creator_id != claimed.requester_id:
            return False
        digest = proposal_content_digest(action="routine.trigger", recipient_ref="routine",
            canonical_payload={"routine_id": occurrence.routine_id})
        checks = [
            (Action.ROUTINE_TRIGGER, ResourceType.ROUTINE),
            (Action.CONVERSATION_WRITE, ResourceType.CONVERSATION),
        ]
        for action, resource_type in checks:
            decision = evaluator.authorize(context, action, ResourceRef(org_id=claimed.org_id,
                resource_type=resource_type, resource_id=claimed.requester_id), digest)
            if decision.authorization is not Authorization.ALLOW or decision.approval is ApprovalRequirement.REQUIRED:
                return False
        return True

    def _deny_routine_occurrence(self, claimed) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(routine_occurrences).where(routine_occurrences.c.org_id == claimed.org_id,
                routine_occurrences.c.request_id == claimed.request_id).values(status="failed"))

    def _decided_waits(self) -> list[tuple[str, str, int, str, str | None]]:
        """Run waiting_human mà proposal của đúng revision đó đã có decision."""
        statement = (
            select(
                runs.c.run_id,
                proposals.c.proposal_id,
                proposals.c.revision,
                decisions.c.choice,
                decisions.c.comment,
            )
            .select_from(
                runs.join(
                    proposals,
                    and_(proposals.c.org_id == runs.c.org_id, proposals.c.run_id == runs.c.run_id),
                ).join(
                    decisions,
                    and_(
                        decisions.c.org_id == proposals.c.org_id,
                        decisions.c.proposal_id == proposals.c.proposal_id,
                        decisions.c.revision == proposals.c.revision,
                    ),
                )
            )
            # Một run có thể có nhiều proposal (duyệt giao việc cho người, rồi effect): chỉ decision
            # của đúng proposal run đang chờ mới resume run.
            .where(runs.c.status == "waiting_human", runs.c.wait_reason == "approval",
                   proposals.c.proposal_id == runs.c.proposal["proposal_id"].astext)
            .order_by(decisions.c.created_at)
        )
        if self._org_id is not None:
            statement = statement.where(runs.c.org_id == self._org_id)
        with self._engine.connect() as conn:
            rows = conn.execute(statement).all()
        return [
            (row.run_id, row.proposal_id, row.revision, row.choice, row.comment)
            for row in rows
            if self._current_revision(row.run_id) == row.revision
        ]

    def _current_revision(self, run_id: str) -> int | None:
        with self._engine.connect() as conn:
            proposal = conn.execute(select(runs.c.proposal).where(runs.c.run_id == run_id)).scalar()
        return proposal["revision"] if proposal else None

    def _release_request(self, run_id: str, status: str) -> None:
        if status not in {"succeeded", "failed", "cancelled"}:
            return
        with self._engine.connect() as conn:
            run = conn.execute(select(runs).where(runs.c.run_id == run_id)).one()
        # Approval/reply có thể thuộc coordinator con; queue vẫn thuộc request root.
        while run.parent_run_id is not None:
            with self._engine.connect() as conn:
                run = conn.execute(select(runs).where(runs.c.run_id == run.parent_run_id)).one()
        if run.status not in {"succeeded", "failed", "cancelled"} or run.request_id is None:
            return
        from persistence.schema import turn_requests

        with self._engine.connect() as conn:
            request = conn.execute(
                select(turn_requests).where(turn_requests.c.request_id == run.request_id)
            ).one()
        self._queue.finish(org_id=run.org_id, request_id=run.request_id, expected_version=request.version)

    def _agent_of(self, run_id: str) -> str:
        with self._engine.connect() as conn:
            return conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()

    def _runs_status(self, run_id: str) -> str:
        with self._engine.connect() as conn:
            return conn.execute(select(runs.c.status).where(runs.c.run_id == run_id)).scalar_one()

    def _message_text(self, message_id: str) -> str:
        with self._engine.connect() as conn:
            return conn.execute(select(messages.c.text).where(messages.c.message_id == message_id)).scalar_one()
