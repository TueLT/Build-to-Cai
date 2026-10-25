"""Built-in `routine_*` và `notify` của agent (Spec 063 §3, C4–C5).

- `routine_list` (`RoutineToolPort`): routine của chính requester qua `RoutineServices.list` dưới danh tính requester
  (authorize + audit như `GET /routines`).
- `routine_create`/`routine_update`/`routine_delete`: effect của platform (`harness.runtime.routine_effects`). Sau khi được
  duyệt, `routine_effect_caller` gọi `RoutineServices.create`/`update`/`delete` dưới danh tính requester — chỉ routine của
  chính requester, cần đúng quyền của `POST/PATCH /routines` (`routine.configure`, `agent.execute`, đọc/ghi hội thoại), có
  audit. Idempotency key = `effect_key` (gọi lại không tạo routine thứ hai). Agent đích mặc định là agent gọi.
  Spec 165 §6: routine một lần (`once`, việc tiếp nối do agent đề xuất) chạy trong chính hội thoại của run đề xuất nó.
  Lần chạy của một routine (theo lịch hoặc "Chạy ngay") không tạo/sửa/xóa routine: lỗi `not_allowed` cho model.
- `notify` (`NotifyToolPort`): thông báo chuông `agent.message` cho **đúng** requester của run (`runs.initiator_id`: run con
  giữ initiator của run gốc; run của routine có initiator là người tạo routine). Không có đối số người nhận nên không gửi
  được cho ai khác; không cần duyệt; trần `CAI_NOTIFY_MAX_PER_RUN` (mặc định 3) thông báo mỗi run; audit `agent.notify`.
"""

import json
import os
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, insert, select

from api.errors import ApiError
from api.schemas.configuration import CreateRoutineCommand, UpdateRoutineCommand
from domain.routine_schedule import Schedule, ScheduleError, format_local
from harness.runtime.routine_effects import parse_weekdays
from harness.runtime.types import (
    NOTIFY_TOOL_ID,
    ROUTINE_LIST_TOOL_ID,
    ToolCallError,
    ToolCallResult,
)
from persistence.audit import append_audit
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.schema import notifications, principals, routine_occurrences, runs
from task_services.platform import Conflict, Denied, NotFound
from task_services.routines import RoutineServices

NOTIFY_MAX_ENV = "CAI_NOTIFY_MAX_PER_RUN"
# Field riêng của từng dạng lịch (Spec 165 §1); vắng = không dùng.
_SHAPE_FIELDS = ("every_hours", "until_time", "month_day", "run_on", "ends_on")
DEFAULT_NOTIFY_MAX = 3
NOTIFY_KIND = "agent.message"


def notify_max_per_run() -> int:
    try:
        value = int(os.environ.get(NOTIFY_MAX_ENV, "") or DEFAULT_NOTIFY_MAX)
    except ValueError:
        return DEFAULT_NOTIFY_MAX
    return max(value, 0)


def _run_row(engine, run_id: str, scope_ref: str | None = None):
    query = select(runs.c.org_id, runs.c.initiator_id, runs.c.agent_id, runs.c.conversation_id).where(
        runs.c.run_id == run_id)
    if scope_ref is not None:
        query = query.where(runs.c.execution_scope_ref == scope_ref)
    with engine.connect() as conn:
        return conn.execute(query).one_or_none()


def _from_routine(engine, run_id: str) -> bool:
    """Run (hoặc run gốc của nó, khi là run con) mở từ một lần chạy routine, theo lịch hoặc "Chạy ngay"."""
    query = select(runs.c.org_id, runs.c.request_id, runs.c.parent_run_id)
    with engine.connect() as conn:
        row, seen = conn.execute(query.where(runs.c.run_id == run_id)).one_or_none(), {run_id}
        while row is not None and row.parent_run_id is not None and row.parent_run_id not in seen:
            seen.add(row.parent_run_id)
            row = conn.execute(query.where(runs.c.run_id == row.parent_run_id)).one_or_none()
        if row is None or row.request_id is None:
            return False
        return conn.execute(select(routine_occurrences.c.occurrence_id).where(
            routine_occurrences.c.org_id == row.org_id,
            routine_occurrences.c.request_id == row.request_id)).first() is not None


def _error(tool_id: str, call_id: str, code: str, message: str, args: dict | None = None) -> ToolCallResult:
    return ToolCallResult(tool_id=tool_id, call_id=call_id, status="error",
                          error=ToolCallError(code=code, message=message), args=args)  # type: ignore[arg-type]


def _routine_line(view) -> dict[str, Any]:
    try:
        words = Schedule.from_row(view.model_dump()).describe_vi()
    except ScheduleError:
        words = f"{view.schedule} ({view.timezone})"
    return {"routine_id": view.routine_id, "agent_id": view.agent_id, "task_content": view.task_content,
            "frequency": view.frequency, "schedule": view.schedule, "timezone": view.timezone, "schedule_words": words,
            "state": view.state, "enabled": view.enabled,
            "next_run_at": view.next_scheduled_at.isoformat() if view.next_scheduled_at else None,
            "next_run_local": format_local(view.next_scheduled_at, view.timezone) if view.next_scheduled_at else None,
            "last_status": view.last_occurrence_status}


class RoutineToolPort:
    """`routine_list`: routine của requester (không phải của agent hay người khác)."""

    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    def run(self, query, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        run = _run_row(self.engine, run_id, scope_ref)
        if run is None:
            return ToolCallResult(tool_id=ROUTINE_LIST_TOOL_ID, call_id=call_id, status="denied")
        try:
            page = RoutineServices(self.services).list(run.initiator_id, limit=100)
        except Denied:
            return _error(ROUTINE_LIST_TOOL_ID, call_id, "not_allowed", "Requester không có quyền xem routine.")
        items = [_routine_line(view) for view in page.items]
        text = json.dumps({"routines": items}, ensure_ascii=False) if items else "Requester chưa có routine nào."
        return ToolCallResult(tool_id=ROUTINE_LIST_TOOL_ID, call_id=call_id, status="ok", limitations=[text], args={})


@dataclass(frozen=True)
class RoutineEffectOutcome:
    """Kết quả một lời gọi effect routine (cùng hình dạng `ToolCallOutcome` của `PgEffectPort`)."""

    result: ToolCallResult
    dispatched: bool = True
    drift: str | None = None

    @property
    def unconfirmed(self) -> bool:
        return False


def routine_effect_caller(services):
    """Thực thi effect `routine_create`/`routine_update`/`routine_delete` đã duyệt (gọi trong `PgEffectPort`)."""

    def call(request) -> RoutineEffectOutcome:
        tool_id, args = request.tool_id, dict(request.args)
        call_id = request.effect_key

        def failed(code: str, message: str) -> RoutineEffectOutcome:
            return RoutineEffectOutcome(result=_error(tool_id, call_id, code, message, args), dispatched=False)

        run = _run_row(services.engine, request.run_id)
        if run is None:
            return failed("not_allowed", "Không tìm thấy run của effect.")
        # Persona test 18/10: task_content viết kiểu "Mỗi sáng, tổng hợp…" làm lần chạy routine tạo thêm routine (mỗi lần
        # chạy lại nhân đôi lịch). Lần chạy routine không ai theo dõi nên không tạo/sửa/xóa routine; người dùng sửa ở chat.
        if _from_routine(services.engine, request.run_id):
            return failed("not_allowed", "Đang chạy một routine: lần chạy này không tạo, sửa hay xóa routine. Làm ngay "
                                         "việc trong tin nhắn và báo kết quả bằng notify nếu cần.")
        routines = RoutineServices(services)
        user = run.initiator_id
        try:
            if tool_id == "routine_create":
                frequency = args.get("frequency") or "daily"
                optional = {key: args[key] for key in _SHAPE_FIELDS if args.get(key) not in (None, "")}
                view = routines.create(user, CreateRoutineCommand(
                    agent_id=args.get("agent_id") or request.agent_id, task_content=args["task_content"],
                    schedule=args["schedule"], timezone=args["timezone"], frequency=frequency,
                    weekdays=parse_weekdays(args.get("weekdays")), **optional,
                    enabled=args.get("enabled") if args.get("enabled") is not None else True), request.effect_key,
                    conversation_id=run.conversation_id if frequency == "once" else None)
            elif tool_id == "routine_update":
                current = routines.get(user, args["routine_id"])
                changes: dict[str, Any] = {key: args[key] for key in ("agent_id", "task_content", "schedule",
                                                                      "timezone", "enabled", "frequency",
                                                                      *_SHAPE_FIELDS) if args.get(key) is not None}
                for key in ("until_time", "ends_on"):
                    if changes.get(key) == "":
                        changes[key] = None  # chuỗi rỗng = bỏ giá trị
                if "weekdays" in args and args["weekdays"] is not None:
                    changes["weekdays"] = parse_weekdays(args["weekdays"]) or []
                view = routines.update(user, args["routine_id"],
                                       UpdateRoutineCommand(expected_version=current.version, **changes),
                                       request.effect_key)
            elif tool_id == "routine_delete":
                view = routines.delete(user, args["routine_id"], request.effect_key)
            else:
                return failed("tool_not_bound", f"{tool_id} không phải tool routine")
        except Denied:
            return failed("not_allowed", "Requester không có quyền làm việc này với routine (routine.configure / chạy "
                                         "agent đích).")
        except NotFound:
            return failed("invalid_args", f"Không tìm thấy routine '{args.get('routine_id')}' của requester.")
        except (Conflict, ApiError) as exc:
            return failed("tool_error", getattr(exc, "message", None) or str(exc))
        except (ValidationError, ValueError, KeyError) as exc:
            return failed("invalid_args", f"Đối số routine không hợp lệ: {exc}")
        verb = {"routine_create": "Đã tạo", "routine_update": "Đã sửa", "routine_delete": "Đã xóa"}[tool_id]
        payload = {"status": verb.lower(), **_routine_line(view)}
        return RoutineEffectOutcome(result=ToolCallResult(
            tool_id=tool_id, call_id=call_id, status="ok", args=args,
            limitations=[f"{verb} routine {view.routine_id}: " + json.dumps(payload, ensure_ascii=False)]))

    return call


class NotifyToolPort:
    """`notify`: một thông báo chuông cho requester của run; không có người nhận khác."""

    def __init__(self, engine, *, max_per_run=notify_max_per_run) -> None:
        self.engine = engine
        self._max = max_per_run

    def send(self, query, *, run_id: str, agent_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        args = {"message": query.message}
        limit = self._max()
        with self.engine.begin() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id, runs.c.conversation_id).where(
                runs.c.run_id == run_id, runs.c.execution_scope_ref == scope_ref)).one_or_none()
            if run is None:
                return ToolCallResult(tool_id=NOTIFY_TOOL_ID, call_id=call_id, status="denied")
            prefix = f"ntf:agent:{run_id}:"
            sent = conn.execute(select(func.count()).select_from(notifications).where(
                notifications.c.org_id == run.org_id, notifications.c.notification_id.like(f"{prefix}%"))).scalar_one()
            if sent >= limit:
                return _error(NOTIFY_TOOL_ID, call_id, "not_allowed",
                              f"Đã gửi đủ {limit} thông báo trong lượt chạy này; gộp nội dung vào câu trả lời.", args)
            name = conn.execute(select(principals.c.display_name).where(
                principals.c.org_id == run.org_id, principals.c.principal_id == agent_id)).scalar_one_or_none() or agent_id
            recipient = run.initiator_id
            notification_id = f"{prefix}{call_id}"
            sequence = next_notification_sequence(conn, run.org_id, recipient)
            message = " ".join(query.message.split())
            conn.execute(insert(notifications).values(
                notification_id=notification_id, org_id=run.org_id, recipient_id=recipient, sequence=sequence,
                kind=NOTIFY_KIND, target_ref=run.conversation_id or run_id, summary=f"{name}: {message}"[:1000],
                source_agent_id=agent_id))
            append_event(conn, org_id=run.org_id, aggregate_type="notification", aggregate_id=notification_id,
                         event_type="notification.created",
                         payload={"notification_id": notification_id, "sequence": sequence},
                         audience={"user_ids": [recipient]}, correlation_id=run_id)
            append_audit(conn, org_id=run.org_id, actor_id=recipient, event="agent.notify",
                         resource_type="notification", resource_id=notification_id, decision="allow", run_id=run_id,
                         agent_id=agent_id, call_id=call_id)
        return ToolCallResult(tool_id=NOTIFY_TOOL_ID, call_id=call_id, status="ok", args=args,
                              limitations=["Đã gửi thông báo cho requester."])
