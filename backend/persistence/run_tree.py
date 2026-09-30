"""Cây run của một run gốc: đọc trạng thái, kiểm điểm ổn định, đóng cả cây.

Dùng chung cho worker (lease/reclaim, proposal hết hạn), trạng thái hàng chờ (Spec 029 §2) và hủy request
đang chờ người (Spec 030 B1).
"""

from typing import Any

from sqlalchemy import Connection, select, text

from persistence.schema import assignments

TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
WAITING_RUN_STATUSES = frozenset({"waiting_human", "waiting_children"})
IN_FLIGHT_RUN_STATUSES = frozenset({"queued", "running"})

_TREE_SQL = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, parent_run_id, status, 0 AS depth FROM runs WHERE run_id = :root
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.status, t.depth + 1
        FROM runs r JOIN tree t ON r.parent_run_id = t.run_id
    )
    SELECT run_id, parent_run_id, status FROM tree ORDER BY depth, run_id
    """
)


def run_tree(conn: Connection, root_run_id: str) -> list[dict[str, Any]]:
    """Run gốc và mọi run con cháu, theo độ sâu tăng dần."""
    return [dict(row) for row in conn.execute(_TREE_SQL, {"root": root_run_id}).mappings().all()]


def tree_settled(conn: Connection, tree: list[dict[str, Any]]) -> bool:
    """Cây run ở điểm ổn định: không run nào đang chạy dở và không assignment nào dispatch dở.

    Dispatch dở = assignment `pending_dispatch` dưới run đang `waiting_children`, hoặc assignment
    agent đã `dispatched` mà chưa có child run. Assignment của người (task mở) là chờ hợp lệ.
    """
    if any(run["status"] in IN_FLIGHT_RUN_STATUSES for run in tree):
        return False
    status_of = {run["run_id"]: run["status"] for run in tree}
    pending = conn.execute(select(
        assignments.c.parent_run_id, assignments.c.status, assignments.c.assignee_kind,
        assignments.c.child_run_id,
    ).where(assignments.c.parent_run_id.in_(list(status_of)), assignments.c.result.is_(None))).all()
    for item in pending:
        if item.status == "pending_dispatch" and status_of.get(item.parent_run_id) == "waiting_children":
            return False
        if item.status == "dispatched" and item.assignee_kind == "agent" and item.child_run_id not in status_of:
            return False
    return True


def close_run_tree(conn: Connection, root_run_id: str, *, status: str, code: str, message: str) -> list[str]:
    """Đóng mọi run chưa kết thúc trong cây (con trước, cha sau) với `status` (`failed`/`cancelled`) và lý do,
    trong transaction của caller; trả run_id đã đóng.

    Mỗi run là một CAS qua `PgRunStore.update_in` (event/task đi cùng); human task do run đã dừng giao bị hủy
    theo `close_for_ended_parent`.
    """
    from persistence.harness_stores import PgRunStore

    closed = []
    for run in reversed(run_tree(conn, root_run_id)):
        if run["status"] in TERMINAL_RUN_STATUSES:
            continue
        row = PgRunStore.update_in(conn, run["run_id"], expected_status=set(IN_FLIGHT_RUN_STATUSES | WAITING_RUN_STATUSES),
                                   status=status, wait_reason=None, wait_id=None, wait_revision=None,
                                   failure={"code": code, "message": message})
        if row is not None:
            closed.append(row.run_id)
    return closed
