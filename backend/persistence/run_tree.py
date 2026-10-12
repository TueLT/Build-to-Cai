"""Cây run của một run gốc: đọc trạng thái, kiểm điểm ổn định, đóng cả cây.

Dùng chung cho worker (lease/reclaim, proposal hết hạn), trạng thái hàng chờ (Spec 029 §2) và hủy request
đang chờ người (Spec 030 B1).
"""

from typing import Any

from sqlalchemy import Connection, select, text

from persistence.schema import assignments

TERMINAL_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
# `waiting_parent` (Spec 055 §5): run con đã hỏi agent cha; chỉ là chờ hợp lệ khi cha không `waiting_children` (cha
# đang chờ requester trả lời câu nó hỏi tiếp) — xem `tree_settled`.
WAITING_RUN_STATUSES = frozenset({"waiting_human", "waiting_children", "waiting_parent"})
IN_FLIGHT_RUN_STATUSES = frozenset({"queued", "running"})

_TREE_SQL = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, parent_run_id, status, guidance_revision, guidance_seen_revision, 0 AS depth
        FROM runs WHERE run_id = :root
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.status, r.guidance_revision, r.guidance_seen_revision, t.depth + 1
        FROM runs r JOIN tree t ON r.parent_run_id = t.run_id
    )
    SELECT run_id, parent_run_id, status, guidance_revision, guidance_seen_revision FROM tree ORDER BY depth, run_id
    """
)


def run_tree(conn: Connection, root_run_id: str) -> list[dict[str, Any]]:
    """Run gốc và mọi run con cháu, theo độ sâu tăng dần."""
    return [dict(row) for row in conn.execute(_TREE_SQL, {"root": root_run_id}).mappings().all()]


def tree_settled(conn: Connection, tree: list[dict[str, Any]]) -> bool:
    """Cây run ở điểm ổn định: không run nào đang chạy dở và không assignment nào dispatch dở.

    Dispatch dở = assignment `pending_dispatch` dưới run đang `waiting_children`, hoặc assignment
    agent đã `dispatched` mà chưa có child run. Assignment của người (task mở) là chờ hợp lệ. Câu hỏi dở (Spec 055 §5) =
    run con `waiting_parent` dưới run cha `waiting_children` (cha chưa được đánh thức hoặc chưa giao câu trả lời).
    """
    if any(run["status"] in IN_FLIGHT_RUN_STATUSES for run in tree):
        return False
    status_of = {run["run_id"]: run["status"] for run in tree}
    if _open_question(tree, status_of) is not None:
        return False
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


def _open_question(tree: list[dict[str, Any]], status_of: dict[str, str]) -> str | None:
    """Run cha `waiting_children` có run con `waiting_parent` (câu hỏi chưa được xử lý), sâu nhất trước."""
    for run in reversed(tree):
        if run["status"] == "waiting_parent" and status_of.get(run["parent_run_id"]) == "waiting_children":
            return run["parent_run_id"]
    return None


def interrupted_step(conn: Connection, root_run_id: str) -> tuple[str, str, str | None] | None:
    """Phần dở kế tiếp của cây cần resume sau lượt bị gián đoạn (C-1); None khi cây đã ổn định.

    - `("run", run_id, None)`: run `queued`/`running` sâu nhất (con trước cha, để kết quả con đánh thức cha như
      đường thường);
    - `("child", parent_run_id, assignment_id)`: assignment agent đã `dispatched` mà run con chưa được tạo;
    - `("dispatch", parent_run_id, None)`: assignment `pending_dispatch` dưới run cha đang `waiting_children`;
    - `("question", parent_run_id, None)`: run con `waiting_parent` dưới run cha `waiting_children` (Spec 055 §5);
    - `("guidance", run_id, None)`: run `waiting_children` có chỉ dẫn chưa thấy (Spec 066 §3), run cấp cao nhất trước.
    """
    tree = run_tree(conn, root_run_id)
    running = [run for run in tree if run["status"] in IN_FLIGHT_RUN_STATUSES]
    if running:
        return "run", running[-1]["run_id"], None
    status_of = {run["run_id"]: run["status"] for run in tree}
    parent = _open_question(tree, status_of)
    if parent is not None:
        return "question", parent, None
    guided = next((run["run_id"] for run in tree if run["status"] == "waiting_children"
                   and (run.get("guidance_revision") or 0) > (run.get("guidance_seen_revision") or 0)), None)
    if guided is not None:
        return "guidance", guided, None
    pending = conn.execute(select(
        assignments.c.assignment_id, assignments.c.parent_run_id, assignments.c.status, assignments.c.assignee_kind,
        assignments.c.child_run_id,
    ).where(assignments.c.parent_run_id.in_(list(status_of)), assignments.c.result.is_(None))
        .order_by(assignments.c.created_seq)).all()
    for item in pending:
        if item.status == "dispatched" and item.assignee_kind == "agent" and item.child_run_id not in status_of:
            return "child", item.parent_run_id, item.assignment_id
    for item in pending:
        if item.status == "pending_dispatch" and status_of.get(item.parent_run_id) == "waiting_children":
            return "dispatch", item.parent_run_id, None
    return None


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
    # Run đã đóng không resume nữa: effect tool còn `executing` của cây → `unconfirmed`, không gọi lại (C-1).
    from persistence.effect import mark_interrupted_effects

    mark_interrupted_effects(conn, [run["run_id"] for run in run_tree(conn, root_run_id)])
    return closed
