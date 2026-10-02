"""Lưu bền kế hoạch của run (Spec 042) để hiển thị thẻ kế hoạch và tiến độ theo bước.

Nguồn sự thật là checkpoint của run; orchestrator gọi `PgPlanStore.save` sau mỗi lượt graph của run có kế hoạch và ghi
đè bằng bản mới nhất. Khi trạng thái kế hoạch đổi (đề xuất, duyệt, lập lại, từ chối) ghi một dòng audit `plan.<status>`
(actor = agent lập kế hoạch; chỉ ID và revision, không nội dung). Quyết định của con người (kể cả bản sửa) được audit ở
`approval.decided` / `plan.edited` với actor là người duyệt.
"""

from collections.abc import Iterable
from typing import Any

from sqlalchemy import Engine, func, select
from sqlalchemy.dialects.postgresql import insert

from harness.runtime.types import PlanState
from persistence.audit import append_audit
from persistence.lease_fence import check_in
from persistence.schema import run_plans


class PgPlanStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def save(self, run: Any, plan: dict[str, Any]) -> None:
        state = PlanState.model_validate(plan)
        values = {"org_id": run.org_id, "agent_id": run.agent_id, "status": state.status,
                  "plan": state.model_dump(mode="json")}
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            previous = conn.execute(select(run_plans.c.status, run_plans.c.plan).where(
                run_plans.c.org_id == run.org_id, run_plans.c.run_id == run.run_id).with_for_update()).one_or_none()
            conn.execute(insert(run_plans).values(run_id=run.run_id, **values).on_conflict_do_update(
                index_elements=[run_plans.c.run_id], set_={**values, "updated_at": func.now()}))
            revision = (state.pending or state.approved).revision if (state.pending or state.approved) else 0
            before = PlanState.model_validate(previous.plan) if previous is not None else None
            before_revision = ((before.pending or before.approved).revision
                               if before is not None and (before.pending or before.approved) else 0)
            if previous is None or previous.status != state.status or before_revision != revision:
                append_audit(conn, org_id=run.org_id, actor_id=run.agent_id, event=f"plan.{state.status}",
                             resource_type="run", resource_id=run.run_id, decision="allow", run_id=run.run_id,
                             agent_id=run.agent_id, reason_code=f"r{revision}")


def load_plan(conn, org_id: str, run_id: str) -> dict[str, Any] | None:
    """Dòng `run_plans` của run (PlanState trong `plan`); None nếu run không có kế hoạch."""
    row = conn.execute(select(run_plans).where(run_plans.c.org_id == org_id,
                                               run_plans.c.run_id == run_id)).mappings().one_or_none()
    return dict(row) if row is not None else None


def load_plans(conn, org_id: str, run_ids: Iterable[str]) -> dict[str, PlanState]:
    """PlanState theo run cho các run có kế hoạch (một truy vấn)."""
    ids = list(dict.fromkeys(run_ids))
    if not ids:
        return {}
    rows = conn.execute(select(run_plans.c.run_id, run_plans.c.plan).where(
        run_plans.c.org_id == org_id, run_plans.c.run_id.in_(ids))).all()
    return {row.run_id: PlanState.model_validate(row.plan) for row in rows}
