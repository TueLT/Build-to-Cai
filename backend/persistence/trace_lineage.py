"""Vị trí của run trong trace (Spec 038 §2) đọc từ `runs` + `assignments`, không có bảng mới.

Chuỗi run gốc → … → run (theo `parent_run_id`), mỗi run kèm assignment đã tạo ra nó (`assignments.child_run_id`).
Thời điểm tạo (`created_at`) và id là bất biến nên `Tracer` cache kết quả; mọi process tính ra cùng `dotted_order`.
Chỉ đọc metadata (id, agent, conversation, request, thời điểm); không đọc nội dung run.
"""

from sqlalchemy import Engine, text

from observability.tracing import RunLineage

_CHAIN_SQL = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, agent_id, created_at, conversation_id, request_id, config_version,
               0 AS depth
        FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, r.agent_id, r.created_at, r.conversation_id, r.request_id,
               r.config_version, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT c.run_id, c.parent_run_id, c.org_id, c.agent_id, c.created_at, c.conversation_id, c.request_id,
           c.config_version, a.assignment_id, a.created_at AS assignment_created_at, a.delegation_key
    FROM chain c LEFT JOIN assignments a ON a.child_run_id = c.run_id
    ORDER BY c.depth DESC
    """
)


class PgTraceLineage:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def chain(self, run_id: str) -> list[RunLineage]:
        with self._engine.connect() as conn:
            rows = conn.execute(_CHAIN_SQL, {"run_id": run_id}).mappings().all()
        return [RunLineage(**dict(row)) for row in rows]
