"""Đọc dòng hoạt động của một run và các run con của nó (Spec 025 §3).

Quyền đọc theo run như `GET /runs/{id}` (`PlatformServices.get_run` → `authorize`, kế thừa quyền đọc
conversation/task của run). Quyết định của Project Lead (29/09/2026): mọi người đọc được run thấy các bước, args tool
rút gọn (Q2) và tóm tắt suy nghĩ của từng bước (Q1). Dòng hoạt động không mang kết quả tool; code/output đầy đủ của
lần chạy sandbox vẫn đọc qua `GET /runs/{id}/sandbox-executions` (kiểm `source.read`, Spec 024).
"""

from typing import Any

from sqlalchemy import text

from persistence.run_activity import root_of, steps_for_tree

_SUBTREE = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, 0 AS depth FROM runs WHERE run_id = :run_id AND org_id = :org_id
        UNION ALL
        SELECT r.run_id, t.depth + 1 FROM runs r JOIN tree t ON r.parent_run_id = t.run_id
        WHERE r.org_id = :org_id AND t.depth < 64
    )
    SELECT run_id FROM tree
    """
)

# Field trong `detail` của dòng được đưa ra view (phẳng, có kiểu); field khác không ra wire.
_DETAIL_FIELDS = ("tool_id", "args_preview", "activity_label", "quality_flag", "business_status", "result_chars", "call_id", "code_line",
                  "assignment_id", "child_run_id", "objective_preview", "tree_steps_used", "tree_budget",
                  "tree_tokens_used", "tree_token_budget", "connection_needed")


def item_view(row: dict[str, Any]) -> dict[str, Any]:
    detail = row.get("detail") or {}
    item = {
        "step_id": row["step_id"], "run_id": row["run_id"], "agent_ref": row["agent_id"], "kind": row["kind"],
        "step_no": row["step_no"], "status": row["status"], "outcome_kind": row["outcome_kind"],
        "reasoning_requested": bool(detail.get("reasoning")), "reasoning_summary": row["reasoning_summary"],
        "target_agent_ref": detail.get("target_agent_id"), "started_at": row["started_at"],
        "finished_at": row["finished_at"], "duration_ms": row["duration_ms"],
    }
    item.update({name: detail.get(name) for name in _DETAIL_FIELDS})
    return item


class RunActivityServices:
    def __init__(self, services: Any) -> None:
        self._services = services

    def list_for_run(self, verified_user_id: str, run_id: str) -> dict[str, Any]:
        """Các bước của run và mọi run con (mọi cấp) theo thứ tự bắt đầu."""
        self._services.get_run(verified_user_id, run_id=run_id)  # authorize theo quyền đọc run (404/403)
        context = self._services.viewer(verified_user_id)
        with self._services.engine.connect() as conn:
            root = root_of(conn, run_id) or run_id
            subtree = set(conn.execute(_SUBTREE, {"run_id": run_id, "org_id": context.org_id}).scalars())
            rows = steps_for_tree(conn, context.org_id, root)
        return {"run_id": run_id, "root_run_id": root,
                "items": [item_view(row) for row in rows if row["run_id"] in subtree]}
