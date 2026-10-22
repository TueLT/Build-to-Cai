"""Hoạt động của chính viewer (Spec 166, AC-1): việc đang làm, lịch đang bật, việc đã xong trong 7 ngày.

- "Việc" là turn request (việc `#n` của hội thoại) do viewer gửi (`turn_requests.requester_id`); run con không thành dòng
  riêng (mở hội thoại để xem). Lịch là routine viewer tạo, đang bật và có lần chạy tới.
- Quyền: owner rule S2 `request.read` và `routine.read` trên principal của chính mình (như `/agent-activity`, `/routines`);
  không lộ việc của người khác (admin xem cả org ở G13).
- Trạng thái và cách dừng suy từ cây run như khi hủy/tạm dừng (`persistence.request_waits`), nên nút Dừng gọi đúng route
  sẵn có: hủy request xếp hàng, dừng run gốc đang chạy, hoặc hủy request đang chờ người/tạm dừng.
"""
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from api.schemas.configuration import ActivityView, ActivityWorkItem
from governance.auth.actions import Action, ResourceType
from persistence.request_waits import blocking_state, pause_info
from persistence.schema import (
    conversations,
    messages,
    routine_occurrences,
    routines,
    turn_requests,
)
from task_services.pagination import (
    InvalidCursor,
    decode_cursor,
    encode_cursor,
    resolve_limit,
)
from task_services.platform import PlatformServices
from task_services.routines import RoutineServices

IN_PROGRESS = ("queued", "active")
DONE = ("finished", "failed", "cancelled")
IN_PROGRESS_LIMIT = 50
COMPLETED_DAYS = 7
TEXT_LIMIT = 180
CURSOR_KIND = "activity.completed"


def _preview(value: str | None) -> str:
    flat = " ".join((value or "").split())
    return flat if len(flat) <= TEXT_LIMIT else flat[: TEXT_LIMIT - 1].rstrip() + "…"


def work_state(conn, row: Any) -> tuple[str, str | None]:
    """(`state`, `stop`) của request đang làm: xếp hàng / đang chạy / chờ bạn / tạm dừng."""
    if row.status == "queued":
        return "queued", "cancel"
    paused, _ = pause_info(conn, row)
    if paused == "paused":
        return "paused", "cancel_waiting"
    blocking = blocking_state(conn, row)
    if blocking.status == "waiting_human":
        return "waiting_you", "cancel_waiting"
    if blocking.status == "waiting_provider":
        return "working", "cancel_waiting"
    # Đang chạy: dừng run gốc = hủy request (Spec 055); lượt chưa có run thì chưa dừng được.
    return "working", "stop_run" if row.run_id else None


class ActivityServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def list(self, caller: str, *, agent_id: str | None = None, cursor: str | None = None,
             limit: int | None = None) -> ActivityView:
        context = self.services.viewer(caller)
        viewer = context.initiator_user_id
        self.services.authorize(context, Action.REQUEST_READ, ResourceType.REQUEST, viewer)
        self.services.authorize(context, Action.ROUTINE_READ, ResourceType.ROUTINE, viewer)
        limit = resolve_limit(limit)
        key = decode_cursor(CURSOR_KIND, cursor)
        if key and not isinstance(key.get("seq"), int):
            raise InvalidCursor(CURSOR_KIND)
        mine = [turn_requests.c.org_id == context.org_id, turn_requests.c.requester_id == viewer]
        if agent_id:
            mine.append(turn_requests.c.target_agent_id == agent_id)
        with self.engine.connect() as conn:
            active = self._rows(conn, mine + [turn_requests.c.status.in_(IN_PROGRESS)], IN_PROGRESS_LIMIT)
            done_filter = mine + [turn_requests.c.status.in_(DONE),
                                  turn_requests.c.created_at >= func.now() - timedelta(days=COMPLETED_DAYS)]
            if key:
                done_filter.append(turn_requests.c.created_seq < key["seq"])
            done = self._rows(conn, done_filter, limit + 1)
            next_cursor = encode_cursor(CURSOR_KIND, {"seq": done[limit - 1].created_seq}) if len(done) > limit else None
            routine_of = self._routines_of(conn, context.org_id, [row.request_id for row in active + done[:limit]])
            in_progress = [self._item(row, *work_state(conn, row), routine_of) for row in active]
            completed = [self._item(row, row.status, None, routine_of) for row in done[:limit]]
            scheduled = self._scheduled(conn, context.org_id, caller, agent_id)
        return ActivityView(in_progress=in_progress, scheduled=scheduled, completed=completed, next_cursor=next_cursor)

    @staticmethod
    def _rows(conn, where: Sequence[Any], limit: int) -> Sequence[Any]:
        return conn.execute(
            select(turn_requests, conversations.c.title.label("conversation_title"), messages.c.text.label("opening"))
            .join(conversations, (conversations.c.org_id == turn_requests.c.org_id)
                  & (conversations.c.conversation_id == turn_requests.c.conversation_id))
            .outerjoin(messages, (messages.c.org_id == turn_requests.c.org_id)
                       & (messages.c.message_id == turn_requests.c.message_id))
            .where(*where, conversations.c.deleted_at.is_(None))
            .order_by(turn_requests.c.created_seq.desc()).limit(limit)
        ).all()

    @staticmethod
    def _routines_of(conn, org_id: str, request_ids: Sequence[str]) -> dict[str, str]:
        if not request_ids:
            return {}
        return dict(conn.execute(select(routine_occurrences.c.request_id, routine_occurrences.c.routine_id).where(
            routine_occurrences.c.org_id == org_id, routine_occurrences.c.request_id.in_(request_ids))).all())

    @staticmethod
    def _item(row: Any, state: str, stop: str | None, routine_of: dict[str, str]) -> ActivityWorkItem:
        return ActivityWorkItem(
            request_id=row.request_id, version=row.version, conversation_id=row.conversation_id,
            conversation_title=row.conversation_title or None, agent_id=row.target_agent_id,
            task_number=row.task_number, text=_preview(row.opening), state=state, run_id=row.run_id,
            created_at=row.created_at, started_at=row.claimed_at,
            finished_at=row.updated_at if row.status in DONE else None, stop=stop,
            routine_id=routine_of.get(row.request_id))

    def _scheduled(self, conn, org_id: str, caller: str, agent_id: str | None) -> Sequence[Any]:
        where = [routines.c.org_id == org_id, routines.c.creator_id == caller, routines.c.deleted_at.is_(None),
                 routines.c.enabled.is_(True), routines.c.next_scheduled_at.is_not(None)]
        if agent_id:
            where.append(routines.c.agent_id == agent_id)
        rows = conn.execute(select(routines).where(*where).order_by(
            routines.c.next_scheduled_at, routines.c.routine_id)).mappings().all()
        view = RoutineServices(self.services)._view
        return [view(conn, row) for row in rows]
