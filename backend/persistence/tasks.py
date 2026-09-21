"""Chuyển trạng thái task do root run điều phối (Spec 003 §3, quyết định P03.9).

Task trên board do "root workflow owner tổng hợp"; child run không tự complete task chung.
Task HR do CreateHRHandoff tạo không có run nào trỏ tới nên giữ `open` — demo tuần 1 dừng
ở đó, module này không đụng tới.

Mọi nhánh no-op đều im lặng: việc lưu run không được phép fail vì trạng thái task.
"""

from typing import Any

from sqlalchemy import Connection, func, select, update

from persistence.outbox import append_event
from persistence.schema import tasks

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
