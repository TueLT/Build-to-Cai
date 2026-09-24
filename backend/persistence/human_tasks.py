"""Human task trên PostgreSQL (Spec 009 §3 bước 3–6; S4).

- `dispatch`: một transaction — khóa assignment → tạo task cho người nhận (`source_run_id` = run
  cha) + notification `task.assigned` → assignment `dispatched` + `task_id` → outbox. Idempotent
  theo assignment: lượt dispatch trùng trả lại task đã tạo.
- `record_result`: ghi kết quả người nhận gửi (hoặc requester hủy, S4) lên task, một lần cho mỗi
  task, idempotent theo (org, actor, operation, Idempotency-Key). Không resume run: worker đọc
  task đã có kết quả rồi gọi `deliver_child_result` (API không chạy execution, Spec 003 §5).

Kiểm quyền/membership do tầng service làm trước khi gọi store.
"""

import uuid
from typing import Any

from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from harness.coordination.orchestrator import AssignmentRecord
from harness.runtime.types import HumanTaskResult
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.schema import assignments, idempotency_keys, notifications, runs, tasks

TERMINAL_TASK_STATUSES = frozenset({"completed", "failed", "cancelled"})
HUMAN_RESULT_KEY = "human_result"
RESULT_OPERATION = "task.result"
CANCEL_OPERATION = "task.cancel"


class HumanTaskConflict(Exception):
    """Task không phải human task, hoặc đã có kết quả (HTTP 409)."""


class HumanTaskIdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


def human_result_of(result_payload: dict[str, Any] | None) -> dict[str, Any] | None:
    return (result_payload or {}).get(HUMAN_RESULT_KEY)


class PgHumanTaskStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def dispatch(self, assignment: AssignmentRecord) -> str | None:
        with self._engine.begin() as conn:
            row = conn.execute(select(assignments).where(
                assignments.c.assignment_id == assignment.assignment_id).with_for_update()).one()
            if row.status != "pending_dispatch" or row.assignee_kind != "user":
                return None
            parent = conn.execute(select(runs.c.initiator_id, runs.c.task_id).where(
                runs.c.org_id == row.org_id, runs.c.run_id == row.parent_run_id)).one()
            task_id, notification_id = f"task_{uuid.uuid4().hex}", f"ntf_{uuid.uuid4().hex}"
            conn.execute(insert(tasks).values(
                task_id=task_id, org_id=row.org_id, requester_id=parent.initiator_id,
                assignee_ref=row.target_agent_id, objective=row.objective,
                source_task_id=parent.task_id, source_run_id=row.parent_run_id, status="open",
                result_payload={"human_task": {"assignment_id": row.assignment_id, "input_refs": row.input_refs}},
            ))
            sequence = next_notification_sequence(conn, row.org_id, row.target_agent_id)
            conn.execute(insert(notifications).values(
                notification_id=notification_id, org_id=row.org_id, recipient_id=row.target_agent_id,
                sequence=sequence, kind="task.assigned", target_ref=task_id, summary=row.objective[:500],
            ))
            conn.execute(update(assignments).where(assignments.c.assignment_id == row.assignment_id)
                         .values(status="dispatched", task_id=task_id, updated_at=func.now()))
            append_event(conn, org_id=row.org_id, aggregate_type="task", aggregate_id=task_id,
                         aggregate_version=0, event_type="task.created", payload={"task_id": task_id},
                         audience={"user_ids": sorted({parent.initiator_id, row.target_agent_id})},
                         correlation_id=row.parent_run_id)
            append_event(conn, org_id=row.org_id, aggregate_type="notification", aggregate_id=notification_id,
                         event_type="notification.created",
                         payload={"notification_id": notification_id, "sequence": sequence},
                         audience={"user_ids": [row.target_agent_id]}, correlation_id=row.parent_run_id)
        return task_id

    def record_result(
        self,
        *,
        org_id: str,
        task_id: str,
        actor_id: str,
        operation: str,
        idempotency_key: str,
        payload_digest: str,
        result: HumanTaskResult,
        status: str,
    ) -> dict[str, Any]:
        try:
            return self._record_result(org_id=org_id, task_id=task_id, actor_id=actor_id, operation=operation,
                                       idempotency_key=idempotency_key, payload_digest=payload_digest,
                                       result=result, status=status)
        except IntegrityError as exc:
            # Cùng key đang được dùng song song cho task khác: coi như payload khác.
            raise HumanTaskIdempotencyConflict(idempotency_key) from exc

    def _record_result(self, *, org_id, task_id, actor_id, operation, idempotency_key, payload_digest,
                       result: HumanTaskResult, status: str) -> dict[str, Any]:
        with self._engine.begin() as conn:
            # Khóa task trước idempotency để hai request cùng key/cùng task tuần tự hóa.
            task = conn.execute(select(tasks).where(tasks.c.org_id == org_id, tasks.c.task_id == task_id)
                                .with_for_update()).one()
            replay = conn.execute(select(idempotency_keys).where(
                idempotency_keys.c.org_id == org_id, idempotency_keys.c.requester_id == actor_id,
                idempotency_keys.c.operation == operation, idempotency_keys.c.idempotency_key == idempotency_key,
            )).one_or_none()
            if replay is not None:
                if replay.payload_digest != payload_digest:
                    raise HumanTaskIdempotencyConflict(idempotency_key)
                return dict(replay.result_ref)
            assignment = conn.execute(select(assignments.c.assignee_kind, assignments.c.result).where(
                assignments.c.org_id == org_id, assignments.c.task_id == task_id)).one_or_none()
            if assignment is None or assignment.assignee_kind != "user":
                raise HumanTaskConflict("task không phải việc giao cho người từ một run")
            if (task.status in TERMINAL_TASK_STATUSES or assignment.result is not None
                    or human_result_of(task.result_payload) is not None):
                raise HumanTaskConflict("task đã có kết quả hoặc đã đóng")
            version = task.version + 1
            conn.execute(update(tasks).where(tasks.c.org_id == org_id, tasks.c.task_id == task_id).values(
                status=status, version=version, updated_at=func.now(), result_ref=f"{task_id}:result",
                result_payload={**(task.result_payload or {}), HUMAN_RESULT_KEY: result.model_dump(mode="json")},
            ))
            receipt = {"task_id": task_id, "status": status, "outcome": result.outcome, "version": version}
            conn.execute(insert(idempotency_keys).values(
                org_id=org_id, requester_id=actor_id, operation=operation, idempotency_key=idempotency_key,
                payload_digest=payload_digest, result_ref=receipt,
            ))
            append_event(conn, org_id=org_id, aggregate_type="task", aggregate_id=task_id,
                         aggregate_version=version, event_type="task.status_changed", payload={"task_id": task_id},
                         audience={"user_ids": sorted({task.requester_id, task.assignee_ref})},
                         correlation_id=task.source_run_id or task_id)
        return receipt
