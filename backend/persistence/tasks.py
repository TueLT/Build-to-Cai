"""Chuyển trạng thái task do root run điều phối (Spec 003 §3, quyết định P03.9).

Task trên board do "root workflow owner tổng hợp"; child run không tự complete task chung.
Ngoài ra module này chứa sink tạo task điều tra cho agent top-level (P01.2, P01.6).
Task do effect (EffectPort) tạo không có run nào trỏ tới nên giữ `open`; kết quả của người
nhận thuộc human task (Spec 009 §3, phase sau), hàm transition không đụng tới.

Mọi nhánh no-op của transition đều im lặng: việc lưu run không được phép fail vì trạng thái task.
"""

import uuid
from typing import Any

from sqlalchemy import Connection, Engine, func, insert, select, update

from persistence.outbox import append_event
from persistence.schema import runs, tasks

# Run status (RUN_STATUSES) → task status tương ứng; `queued` chưa đổi task (giữ open).
_RUN_TO_TASK_STATUS = {
    "running": "in_progress",
    "waiting_children": "waiting",
    "waiting_human": "waiting",
    "succeeded": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}

# Task lifecycle đã duyệt (P03.9): open → in_progress → waiting → completed|failed|cancelled.
_TASK_TRANSITIONS = {
    "open": {"in_progress", "waiting", "cancelled"},
    "in_progress": {"waiting", "completed", "failed", "cancelled"},
    "waiting": {"in_progress", "completed", "failed", "cancelled"},
}


def transition_task_for_run(conn: Connection, run_row: Any) -> None:
    """Cập nhật task của root run theo run status và phát `task.status_changed` cùng transaction.

    No-op khi: run không gắn task, run là child, run status không ánh xạ sang task status,
    hoặc transition không nằm trong bảng lifecycle đã duyệt.
    """
    task_id = run_row.task_id
    if not task_id or run_row.parent_run_id is not None:
        return
    target = _RUN_TO_TASK_STATUS.get(run_row.status)
    if run_row.status == "waiting_human" and getattr(run_row, "wait_reason", None) == "provider_backoff":
        target = "in_progress"  # Spec 051: chờ provider không phải chờ người, task không vào "Cần xử lý"
    if target is None:
        return
    row = conn.execute(
        select(tasks.c.status, tasks.c.version, tasks.c.requester_id, tasks.c.assignee_ref).where(
            tasks.c.task_id == task_id, tasks.c.org_id == run_row.org_id
        )
    ).one_or_none()
    if row is None or target == row.status or target not in _TASK_TRANSITIONS.get(row.status, set()):
        return
    version = row.version + 1
    conn.execute(
        update(tasks)
        .where(tasks.c.task_id == task_id, tasks.c.org_id == run_row.org_id)
        .values(status=target, version=version, updated_at=func.now())
    )
    append_event(
        conn,
        org_id=run_row.org_id,
        aggregate_type="task",
        aggregate_id=task_id,
        aggregate_version=version,
        event_type="task.status_changed",
        payload={"task_id": task_id},
        audience={"user_ids": [row.requester_id, row.assignee_ref]},
        correlation_id=run_row.run_id,
    )


class PgInvestigationTaskSink:
    """Tạo task điều tra khi agent top-level trả outcome `delegate` (P01.2, P01.6).

    Gọi sau khi delegation được admit, trước khi run ghi `waiting_children`. Một transaction:
    khoá run row → chỉ root run chưa có task mới tạo → task `open` với requester là người
    giao, assignee là agent nhận việc → gắn `runs.task_id` để transition_task_for_run điều
    phối trạng thái → outbox `task.created` cho người giao. Gọi lại cùng run trả lại task
    đã có (idempotent theo run), child/nested run không tạo task.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def ensure_for_run(self, run_id: str) -> str | None:
        with self._engine.begin() as conn:
            run = conn.execute(
                select(
                    runs.c.run_id,
                    runs.c.org_id,
                    runs.c.initiator_id,
                    runs.c.agent_id,
                    runs.c.objective,
                    runs.c.parent_run_id,
                    runs.c.task_id,
                    runs.c.conversation_id,
                )
                .where(runs.c.run_id == run_id)
                .with_for_update()
            ).one_or_none()
            if run is None or run.parent_run_id is not None:
                return None
            if run.task_id:
                return run.task_id
            task_id = f"task_{uuid.uuid4().hex}"
            conn.execute(
                insert(tasks).values(
                    task_id=task_id,
                    org_id=run.org_id,
                    requester_id=run.initiator_id,
                    assignee_ref=run.agent_id,
                    objective=run.objective,
                    # Spec 140 §6: task của run trong hội thoại mang `conversation_id` để giao diện nối việc với hội
                    # thoại (mở hội thoại từ việc, không lặp dòng ở "Cần bạn xử lý"); task cũ giữ NULL.
                    conversation_id=run.conversation_id,
                    status="open",
                    result_payload={},
                )
            )
            conn.execute(update(runs).where(runs.c.run_id == run.run_id).values(task_id=task_id))
            append_event(
                conn,
                org_id=run.org_id,
                aggregate_type="task",
                aggregate_id=task_id,
                aggregate_version=0,
                event_type="task.created",
                payload={"task_id": task_id},
                audience={"user_ids": [run.initiator_id]},
                correlation_id=run.run_id,
            )
            return task_id
