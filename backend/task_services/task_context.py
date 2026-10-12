"""Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng (Spec 066) — `TaskContextPort` của graph.

- `handed_tasks`: lượt đầu của run thấy các việc **đã xong** mà chính agent của run đã giao cho **chính requester** trong
  hội thoại (mới nhất trước, tối đa `CAI_HANDED_TASKS_LIMIT`, mặc định 10) để chọn `continue_task`. Việc của requester
  khác (phòng) không vào.
- `continue_problem`: `continue_task` phải là việc đã xong, giao cho đúng agent đích, do cùng agent giao trong cùng hội
  thoại cho cùng requester (requester gốc của việc cũ = requester hiện tại — đóng đường rò ngữ cảnh giữa người trong
  phòng). Sai → lý do chung (không nêu nội dung việc kia), model sửa.
- `running_children` / `message_problem` / `send`: lượt `guidance_waiting` nhắn vào việc **đang chạy** là con trực tiếp
  của run (`task_message`), qua `persistence.run_steering.record_parent_guidance` (tin điều hướng, tác giả = agent giao
  việc).

Không cấp quyền mới: chỉ đọc việc của chính requester trong hội thoại của run; quyền của run con vẫn là requester ∩ agent.
"""

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import aliased

from harness.runtime.conversation_files import DISPLAY_TIMEZONE
from harness.runtime.messages import platform_message
from persistence.run_steering import RunMissing, RunNotActive, record_parent_guidance
from persistence.run_tree import TERMINAL_RUN_STATUSES
from persistence.schema import assignments, principals, runs
from runtime_config import positive_number

TITLE_CHARS = 60


def handed_tasks_limit() -> int:
    """Số việc đã giao tối đa trong `handed_tasks` (Spec 066 §2; env `CAI_HANDED_TASKS_LIMIT`, mặc định 10)."""
    return positive_number("CAI_HANDED_TASKS_LIMIT", integer=True, default="10")


def task_messages_limit() -> int:
    """Số `task_message` tối đa của một run (Spec 066 §3; env `CAI_TASK_MESSAGES_PER_RUN`, mặc định 10)."""
    return positive_number("CAI_TASK_MESSAGES_PER_RUN", integer=True, default="10")


def _clip(text: str, limit: int = TITLE_CHARS) -> str:
    line = next((item.strip() for item in (text or "").splitlines() if item.strip()), "")
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _local_time(value: Any) -> str:
    moment = value if isinstance(value, datetime) else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(ZoneInfo(DISPLAY_TIMEZONE)).strftime("%H:%M %d/%m")


def _status(result: dict[str, Any] | None) -> str:
    result = result or {}
    if result.get("status") in {"failed", "cancelled"}:
        return "không xong"
    return "xong một phần" if result.get("partial") else "xong"


class PgTaskContext:
    """`TaskContextPort` trên PostgreSQL (cùng engine với PlatformServices)."""

    def __init__(self, services: Any, *, limit: int | None = None) -> None:
        self._engine = services.engine
        self._limit = limit

    def _run(self, conn, run_id: str) -> Any:
        return conn.execute(select(runs.c.org_id, runs.c.agent_id, runs.c.conversation_id, runs.c.initiator_id).where(
            runs.c.run_id == run_id)).one_or_none()

    def _names(self, conn, org_id: str, ids: set[str]) -> dict[str, str]:
        if not ids:
            return {}
        return dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == org_id, principals.c.principal_id.in_(sorted(ids)))).all())

    def handed_tasks(self, run_id: str) -> list[str]:
        owner = aliased(runs)
        with self._engine.connect() as conn:
            run = self._run(conn, run_id)
            if run is None or not run.conversation_id:
                return []
            rows = conn.execute(
                select(assignments.c.assignment_id, assignments.c.target_agent_id, assignments.c.objective,
                       assignments.c.result, assignments.c.created_at, assignments.c.reference_assignment_ids,
                       assignments.c.thread_root_id)
                .select_from(assignments.join(owner, (owner.c.org_id == assignments.c.org_id)
                                              & (owner.c.run_id == assignments.c.parent_run_id)))
                .where(assignments.c.org_id == run.org_id, assignments.c.assignee_kind == "agent",
                       assignments.c.status == "completed", owner.c.agent_id == run.agent_id,
                       owner.c.conversation_id == run.conversation_id, owner.c.initiator_id == run.initiator_id)
                .order_by(assignments.c.created_seq.desc()).limit(self._limit or handed_tasks_limit())).all()
            names = self._names(conn, run.org_id, {row.target_agent_id for row in rows})
        lines = []
        for row in rows:
            name = names.get(row.target_agent_id) or row.target_agent_id
            parts = [row.assignment_id, f"@{name} ({row.target_agent_id})", _clip(row.objective), _status(row.result),
                     _local_time(row.created_at)]
            if row.thread_root_id:
                parts.append(f"tiếp nối {row.reference_assignment_ids[0] if row.reference_assignment_ids else row.thread_root_id}")
            lines.append(" · ".join(part for part in parts if part))
        return lines

    def continue_problem(self, run_id: str, target_agent_id: str, assignment_id: str) -> str | None:
        owner = aliased(runs)
        with self._engine.connect() as conn:
            run = self._run(conn, run_id)
            row = conn.execute(
                select(assignments.c.target_agent_id, assignments.c.assignee_kind, assignments.c.status,
                       owner.c.agent_id, owner.c.conversation_id, owner.c.initiator_id)
                .select_from(assignments.join(owner, (owner.c.org_id == assignments.c.org_id)
                                              & (owner.c.run_id == assignments.c.parent_run_id)))
                .where(assignments.c.assignment_id == assignment_id,
                       assignments.c.org_id == (run.org_id if run is not None else None))).one_or_none()
        if run is None or row is None or not run.conversation_id or row.conversation_id != run.conversation_id:
            reason = "unknown"
        elif row.agent_id != run.agent_id or row.initiator_id != run.initiator_id:
            # Spec 066 Quyết định 1: chỉ tiếp nối việc của cùng requester (phòng); cùng agent giao.
            reason = "other_owner"
        elif row.assignee_kind != "agent" or row.target_agent_id != target_agent_id:
            reason = "other_agent"
        elif row.status != "completed":
            reason = "not_finished"
        else:
            return None
        return platform_message("continue.invalid", assignment=assignment_id,
                                reason=platform_message(f"continue.reason.{reason}"))

    def _children(self, conn, run_id: str) -> list[Any]:
        child = aliased(runs)
        return conn.execute(
            select(assignments.c.assignment_id, assignments.c.target_agent_id, assignments.c.objective,
                   assignments.c.result, assignments.c.org_id, child.c.status, child.c.wait_reason)
            .select_from(assignments.outerjoin(child, (child.c.org_id == assignments.c.org_id)
                                               & (child.c.run_id == assignments.c.child_run_id)))
            .where(assignments.c.parent_run_id == run_id, assignments.c.assignee_kind == "agent")
            .order_by(assignments.c.created_seq)).all()

    def running_children(self, run_id: str) -> list[str]:
        with self._engine.connect() as conn:
            rows = [row for row in self._children(conn, run_id)
                    if row.result is None and row.status not in TERMINAL_RUN_STATUSES]
            names = self._names(conn, rows[0].org_id, {row.target_agent_id for row in rows}) if rows else {}
        state = {"waiting_human": "chờ người", "waiting_parent": "đang hỏi bạn", "waiting_children": "đang giao việc"}
        return [" · ".join([row.assignment_id, f"@{names.get(row.target_agent_id) or row.target_agent_id}",
                            _clip(row.objective), state.get(row.status or "", "đang làm")]) for row in rows]

    def message_problem(self, run_id: str, assignment_id: str) -> str | None:
        with self._engine.connect() as conn:
            row = next((item for item in self._children(conn, run_id) if item.assignment_id == assignment_id), None)
        if row is None or row.status is None:
            return platform_message("task_message.not_child", assignment=assignment_id)
        if row.result is not None or row.status in TERMINAL_RUN_STATUSES:
            return platform_message("task_message.finished", assignment=assignment_id)
        return None

    def send(self, run_id: str, assignment_id: str, text: str, *, key: str) -> dict[str, Any]:
        try:
            return record_parent_guidance(self._engine, parent_run_id=run_id, assignment_id=assignment_id, text=text,
                                          key=key)
        except (RunMissing, RunNotActive) as exc:
            raise LookupError(f"không nhắn được việc {assignment_id}: {exc}") from exc
