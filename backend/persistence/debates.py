"""Lưu bền tranh luận có điều phối (Spec 019 §2) để hiển thị và audit.

Nguồn sự thật của vòng chạy là checkpoint của run moderator; orchestrator gọi `PgDebateStore.save` sau mỗi
lượt graph. Lập luận của một (vòng, participant) ghi một lần (`ON CONFLICT DO NOTHING`, không ghi đè);
phần trạng thái (đánh giá, tổng hợp, phân xử) cập nhật theo bản mới nhất. Mỗi vòng mới ghi thêm một dòng
audit `debate.round_recorded` (chỉ ID, không nội dung).
"""

from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert

from harness.runtime.types import DebateState
from persistence.audit import append_audit
from persistence.lease_fence import check_in
from persistence.schema import run_debate_arguments, run_debates


class PgDebateStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, run: Any, debate: dict[str, Any]) -> None:
        state = DebateState.model_validate(debate)
        values = {
            "org_id": run.org_id, "moderator_id": run.agent_id, "question": state.question,
            "config": state.config.model_dump(mode="json"), "status": state.status, "end_reason": state.end_reason,
            "rounds_completed": state.rounds_completed,
            "assessments": [item.model_dump(mode="json") for item in state.assessments],
            "summary": state.summary.model_dump(mode="json") if state.summary else None,
            "judgments": [item.model_dump(mode="json") for item in state.judgments],
        }
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            conn.execute(insert(run_debates).values(run_id=run.run_id, **values).on_conflict_do_update(
                index_elements=[run_debates.c.run_id], set_={**values, "updated_at": func.now()}))
            for item in state.rounds:
                if not item.arguments:
                    continue
                recorded = conn.execute(insert(run_debate_arguments).values([
                    {"run_id": run.run_id, "round": item.round, "participant_id": argument.participant_id,
                     "org_id": run.org_id, "child_run_id": argument.child_run_id, "status": argument.status,
                     "argument": argument.argument,
                     "citations": [citation.model_dump(mode="json") for citation in argument.citations],
                     "failure_code": argument.failure_code}
                    for argument in item.arguments
                ]).on_conflict_do_nothing().returning(run_debate_arguments.c.participant_id)).all()
                if recorded:
                    append_audit(conn, org_id=run.org_id, actor_id=run.initiator_id, event="debate.round_recorded",
                                 resource_type="run", resource_id=run.run_id, decision="allow", run_id=run.run_id,
                                 agent_id=run.agent_id, reason_code=f"round_{item.round}")


def load_debate(conn, org_id: str, run_id: str) -> dict[str, Any] | None:
    """Tranh luận của run (dòng `run_debates` + lập luận theo vòng); None nếu run không có tranh luận."""
    row = conn.execute(select(run_debates).where(run_debates.c.org_id == org_id,
                                                 run_debates.c.run_id == run_id)).mappings().one_or_none()
    if row is None:
        return None
    arguments = conn.execute(select(run_debate_arguments).where(
        run_debate_arguments.c.org_id == org_id, run_debate_arguments.c.run_id == run_id,
    ).order_by(run_debate_arguments.c.round, run_debate_arguments.c.participant_id)).mappings().all()
    return {**dict(row), "arguments": [dict(item) for item in arguments]}
