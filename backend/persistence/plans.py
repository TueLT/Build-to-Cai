"""Lưu bền kế hoạch của run (Spec 042) để hiển thị thẻ kế hoạch và tiến độ theo bước.

Nguồn sự thật là checkpoint của run; orchestrator gọi `PgPlanStore.save` sau mỗi lượt graph của run có kế hoạch và ghi
đè bằng bản mới nhất. Khi trạng thái kế hoạch đổi (đề xuất, duyệt, lập lại, từ chối) ghi một dòng audit `plan.<status>`
(actor = agent lập kế hoạch; chỉ ID và revision, không nội dung). Quyết định của con người (kể cả bản sửa) được audit ở
`approval.decided` / `plan.edited` với actor là người duyệt. Spec 054: bản tự áp dụng ở chế độ duyệt `auto` ghi
`plan.auto_applied`; mỗi lần kế hoạch đổi (ghi, tự áp dụng, đổi trạng thái) `version` tăng và có event `run.plan_updated`.
"""

import logging
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

from harness.runtime.types import PlanState
from persistence.audit import append_audit
from persistence.lease_fence import check_in
from persistence.message_kinds import progress_message_id
from persistence.outbox import append_event
from persistence.run_activity import _RUN_META
from persistence.schema import messages, run_plans

logger = logging.getLogger("cai.plans")


class PgPlanStore:
    """`after_commit` (Spec 054): gọi sau khi transaction lưu kế hoạch commit (thường là `OutboxDispatcher.dispatch_once`)
    để event `run.plan_updated` tới người xem ngay, không đợi hết lượt worker; lỗi ở đó chỉ log."""

    def __init__(self, engine: Engine, *, after_commit: Callable[[], Any] | None = None) -> None:
        self._engine = engine
        self._after_commit = after_commit

    def save(self, run: Any, plan: dict[str, Any]) -> None:
        state = PlanState.model_validate(plan)
        values = {"org_id": run.org_id, "agent_id": run.agent_id, "status": state.status,
                  "plan": state.model_dump(mode="json")}
        changed = False
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            previous = conn.execute(select(run_plans.c.status, run_plans.c.plan, run_plans.c.version).where(
                run_plans.c.org_id == run.org_id, run_plans.c.run_id == run.run_id).with_for_update()).one_or_none()
            current = state.pending or state.approved
            revision = current.revision if current else 0
            before = PlanState.model_validate(previous.plan) if previous is not None else None
            before_current = (before.pending or before.approved) if before is not None else None
            before_revision = before_current.revision if before_current else 0
            approval = state.approved.approval if state.approved is not None and state.pending is None else None
            before_approval = (before.approved.approval if before is not None and before.approved is not None
                               and before.pending is None else None)
            changed = (previous is None or previous.status != state.status or before_revision != revision
                       or before_approval != approval)
            version = 1 if previous is None else previous.version + (1 if changed else 0)
            conn.execute(insert(run_plans).values(run_id=run.run_id, version=version, **values).on_conflict_do_update(
                index_elements=[run_plans.c.run_id], set_={**values, "version": version, "updated_at": func.now()}))
            if changed:
                # Spec 054 §2: bản tự áp dụng ở chế độ `auto` có audit riêng (không có quyết định của con người).
                event = "plan.auto_applied" if state.status == "approved" and approval == "auto" else f"plan.{state.status}"
                append_audit(conn, org_id=run.org_id, actor_id=run.agent_id, event=event,
                             resource_type="run", resource_id=run.run_id, decision="allow", run_id=run.run_id,
                             agent_id=run.agent_id, reason_code=f"r{revision}")
                self._event(conn, run, version=version, revision=revision, status=state.status, approval=approval)
        if changed and self._after_commit is not None:
            try:
                self._after_commit()
            except Exception:  # noqa: BLE001 — phát event chỉ là phụ; vòng worker phát lại ở lượt sau
                logger.exception("không phát được event kế hoạch của run %s", run.run_id)

    @staticmethod
    def _event(conn, run: Any, *, version: int, revision: int, status: str, approval: str | None) -> None:
        """`run.plan_updated` (Spec 054 §3): chỉ ID + trạng thái; web đọc lại `GET /runs/{id}/plan`. Run không thuộc
        conversation (task, test) chỉ lưu kế hoạch, không phát event."""
        meta = conn.execute(_RUN_META, {"run_id": run.run_id}).first()
        if meta is None or not meta.conversation_id:
            return
        append_event(conn, org_id=run.org_id, aggregate_type="run_plan", aggregate_id=run.run_id,
                     aggregate_version=version, event_type="run.plan_updated",
                     payload={"run_id": run.run_id, "root_run_id": meta.root_run_id, "revision": revision,
                              "status": status, "approval": approval},
                     audience={"conversation_id": meta.conversation_id}, correlation_id=meta.root_run_id)


class PgPlanPort:
    """`PlanStorePort` của graph (Spec 062, sửa đổi 12/10/2026 — F5/F6): giờ của database cho `created_at` của bản kế
    hoạch và lưu bản vừa áp dụng ngay trong node `record_plan` (cùng `PgPlanStore.save`; run đọc từ store của coordinator)."""

    def __init__(self, engine: Engine, store: PgPlanStore, runs: Any) -> None:
        self._engine = engine
        self._store = store
        self._runs = runs

    def now(self, run_id: str, step_no: int) -> datetime:
        """`clock_timestamp()`, nhưng không sớm hơn câu tiến độ của lượt (`msg:<run>:progress:<n>`, ghi trước bản kế
        hoạch) + 1 ms: đồng hồ database có thể bị chỉnh lùi giữa hai lần ghi; web xếp theo giờ (độ phân giải ms)."""
        note = (select(messages.c.created_at + text("interval '1 millisecond'"))
                .where(messages.c.message_id == progress_message_id(run_id, step_no)).scalar_subquery())
        with self._engine.connect() as conn:
            return conn.execute(select(func.greatest(func.clock_timestamp(), note))).scalar_one()

    def applied(self, run_id: str, plan: dict[str, Any]) -> None:
        self._store.save(self._runs.get(run_id), plan)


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
