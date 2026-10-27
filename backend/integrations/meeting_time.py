"""Built-in `calendar_find_free_slots` (Spec 057 §4, Q6, Q11, Q12, Q14): khung giờ trống chung để họp với đồng nghiệp.

Mỗi lần gọi (run của requester, scope của run):

1. `source.read` trên `calendar_find_free_slots` (grant sinh từ binding của agent, requester ∩ agent ∩ scope) — không có →
   `denied` (run chờ quyền).
2. Người được mời phải là người (principal user active) của org và có email Google đã liên kết (Q12); không thì nằm trong
   `not_invitable` kèm lý do, run không lỗi.
3. Subject được hỏi khối bận = requester (initiator của run, luôn) + người được mời **đã bật** chia sẻ rảnh/bận (Q14,
   `user_preferences.calendar_freebusy_shared`, mặc định bật) **và** đã kết nối Google cá nhân (mục danh mục `user_oauth`
   khai ở binding: `calendar_connector`). Server Google lấy khối bận bằng token của **chính** từng subject
   (`POST /admin/calendar/freebusy`).
4. Trả tối đa 5 khung trống chung (không chồng nhau, sớm nhất trước, lưới 30 phút) trong giờ làm việc của tổ chức của
   run (`runtime_config.meeting_settings`, Cài đặt › Tổ chức, Spec 177: múi giờ, giờ làm việc, ngày làm việc — mặc định
   Asia/Ho_Chi_Minh 09:30–17:30, thứ Hai–thứ Sáu), không trước thời điểm hiện tại; kèm danh sách người được mời `{principal_id, display_name, email,
   availability_known}`. **Không** trả khối bận của ai (tránh lộ lịch từng người qua model).
5. Audit `calendar.freebusy_checked` (requester, số subject; không có thời gian bận).

Kết quả là `ToolCallResult` (`tool_id = calendar_find_free_slots`), nội dung JSON trong `limitations` (như lệnh không có file
của `memory`); lỗi đối số → `status=error` để model sửa.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from harness.runtime.types import MeetingQuery, ToolCallError, ToolCallResult
from integrations.mcp_account import SubjectBusy, freebusy, linked_subjects
from integrations.mcp_client import McpCallError
from integrations.mcp_directory import DirectoryError, load_directory
from persistence.audit import append_audit
from persistence.google_identities import invitees
from persistence.orgs import root_org
from persistence.schema import principals, runs
from persistence.user_preferences import freebusy_sharing
from runtime_config import ConfigurationError, MeetingSettings, clock_minutes, meeting_settings
from template.model import MEETING_CONNECTOR_PARAM, Template

TOOL_ID = "calendar_find_free_slots"
MAX_SLOTS = 5
DEFAULT_WORKDAYS = 5
MAX_WINDOW_DAYS = 14
SLOT_STEP = timedelta(minutes=30)


def current_time() -> datetime:
    """Đồng hồ thật (test thay bằng mốc cố định)."""
    return datetime.now(UTC)


class MeetingArgsError(ValueError):
    """Đối số sai (model sửa được)."""


@dataclass(frozen=True)
class Window:
    """Khoảng tìm theo ngày (gồm cả hai đầu) + mốc thời gian chính xác nếu model đưa RFC3339."""

    first_day: date
    last_day: date
    not_before: datetime
    not_after: datetime | None


def _point(text: str, zone: ZoneInfo) -> tuple[date, datetime | None]:
    value = text.strip()
    try:
        if len(value) == 10 and "T" not in value:
            return date.fromisoformat(value), None
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise MeetingArgsError(f"'{value}' không phải ngày YYYY-MM-DD hoặc RFC3339") from None
    local = (parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=zone)).astimezone(zone)
    return local.date(), local


def window_of(query: MeetingQuery, settings: MeetingSettings, now: datetime) -> Window:
    zone = ZoneInfo(settings.timezone)
    local_now = now.astimezone(zone)
    first, start_at = _point(query.window_start, zone) if query.window_start else (local_now.date(), None)
    if query.window_end:
        last, end_at = _point(query.window_end, zone)
    else:
        last, end_at, counted, day = first, None, 0, first
        while counted < DEFAULT_WORKDAYS and (day - first).days <= MAX_WINDOW_DAYS:
            if day.isoweekday() in settings.workdays:
                counted, last = counted + 1, day
            day += timedelta(days=1)
    if last < first:
        raise MeetingArgsError("window_end phải sau window_start")
    if (last - first).days > MAX_WINDOW_DAYS:
        raise MeetingArgsError(f"khoảng tìm tối đa {MAX_WINDOW_DAYS} ngày")
    return Window(first_day=first, last_day=last, not_before=max(local_now, start_at or local_now), not_after=end_at)


def _ceil(moment: datetime, base: datetime) -> datetime:
    """Mốc lưới 30 phút (tính từ 0h của ngày) đầu tiên không trước `moment`."""
    steps = -(-(moment - base) // SLOT_STEP)
    return base + steps * SLOT_STEP


def free_slots(window: Window, settings: MeetingSettings, busy: list[tuple[datetime, datetime]], *, duration: timedelta,
               earliest: int | None = None, latest: int | None = None, limit: int = MAX_SLOTS) -> list[tuple[datetime, datetime]]:
    """Khung trống chung trong giờ làm việc, không chồng nhau, sớm nhất trước."""
    zone = ZoneInfo(settings.timezone)
    day_start = max(settings.workday_start_minutes, earliest if earliest is not None else 0)
    day_end = min(settings.workday_end_minutes, latest if latest is not None else 24 * 60)
    slots: list[tuple[datetime, datetime]] = []
    day = window.first_day
    while day <= window.last_day and len(slots) < limit:
        if day.isoweekday() in settings.workdays and day_start < day_end:
            midnight = datetime.combine(day, time(0), tzinfo=zone)
            low = midnight + timedelta(minutes=day_start)
            high = midnight + timedelta(minutes=day_end)
            if window.not_after is not None:
                high = min(high, window.not_after)
            cursor = _ceil(max(low, window.not_before), midnight)
            while cursor + duration <= high and len(slots) < limit:
                end = cursor + duration
                clash = [stop for begin, stop in busy if begin < end and stop > cursor]
                if clash:
                    cursor = _ceil(max(clash), midnight)
                    continue
                slots.append((cursor, end))
                cursor = end if (end - midnight) % SLOT_STEP == timedelta(0) else _ceil(end, midnight)
        day += timedelta(days=1)
    return slots


def _busy_blocks(results: dict[str, SubjectBusy]) -> list[tuple[datetime, datetime]]:
    blocks = []
    for item in results.values():
        for start, end in item.busy:
            try:
                begin = datetime.fromisoformat(start.replace("Z", "+00:00"))
                finish = datetime.fromisoformat(end.replace("Z", "+00:00"))
            except ValueError:
                continue
            if begin.tzinfo is None or finish.tzinfo is None:
                continue
            blocks.append((begin, finish))
    return blocks


def _clock(name: str, value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return clock_minutes(name, value)
    except ConfigurationError:
        raise MeetingArgsError(f"{name} phải có dạng HH:MM (24 giờ)") from None


class MeetingTimePort:
    """`MeetingPort` của graph; một instance dùng chung các run. `template` = Template version run đã pin (binding
    `calendar_find_free_slots` khai mục danh mục `calendar_connector`)."""

    def __init__(self, engine, guard, template: Template, *, settings: Callable[[str], MeetingSettings] = meeting_settings,
                 now: Callable[[], datetime] | None = None,
                 directory: Callable[[], Any] = load_directory) -> None:
        self._engine = engine
        self._guard = guard
        self._template = template
        self._settings = settings
        self._now = now or (lambda: current_time())
        self._directory = directory

    def _entry(self):
        binding = next((tool for tool in self._template.tools if tool.tool_id == TOOL_ID), None)
        ref = str((binding.params if binding is not None else {}).get(MEETING_CONNECTOR_PARAM, ""))
        try:
            entry = self._directory().get(ref.removeprefix("directory:"))
        except DirectoryError:
            entry = None
        return entry if entry is not None and entry.user_oauth else None

    def find(self, query: MeetingQuery, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        def result(status: str, *, payload: dict[str, Any] | None = None, error: ToolCallError | None = None):
            return ToolCallResult(tool_id=TOOL_ID, call_id=call_id, status=status, error=error,  # type: ignore[arg-type]
                                  limitations=[json.dumps(payload, ensure_ascii=False)] if payload else [],
                                  args=query.model_dump(mode="json", exclude_none=True))

        def failed(code: str, message: str) -> ToolCallResult:
            return result("error", error=ToolCallError(code=code, message=message))  # type: ignore[arg-type]

        with self._engine.connect() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id, runs.c.agent_id).where(
                runs.c.run_id == run_id, runs.c.execution_scope_ref == scope_ref)).one_or_none()
        if run is None or not self._guard.permits(scope_ref, "source.read", "source", TOOL_ID):
            return result("denied")
        try:
            settings = self._settings(run.org_id)
        except ConfigurationError as exc:
            return failed("config_error", str(exc))
        now = self._now()
        try:
            window = window_of(query, settings, now)
            earliest = _clock("earliest", query.earliest)
            latest = _clock("latest", query.latest)
        except MeetingArgsError as exc:
            return failed("invalid_args", str(exc))
        entry = self._entry()
        if entry is None:
            return failed("config_error", "binding calendar_find_free_slots không trỏ tới mục danh mục user_oauth (Google cá "
                                          "nhân) của deployment")
        org, requester = run.org_id, run.initiator_id
        wanted = [item for item in dict.fromkeys(query.attendee_ids) if item != requester]
        with self._engine.connect() as conn:
            people = {row.principal_id: row.display_name for row in conn.execute(
                select(principals.c.principal_id, principals.c.display_name).where(
                    principals.c.org_id == org, principals.c.principal_id.in_(wanted),
                    principals.c.kind == "user", principals.c.status == "active"))}
            by_principal = {item.principal_id: item for item in invitees(conn, org).values()}
            sharing = freebusy_sharing(conn, org, [item for item in wanted if item in by_principal])
            connection = root_org(conn, org)  # Spec 087 §8: tài khoản Google cá nhân nằm ở org gốc
        not_invitable = [{"principal_id": item, "reason": "not_in_org" if item not in people else "no_google_email"}
                         for item in wanted if item not in by_principal]
        invited = [by_principal[item] for item in wanted if item in by_principal]
        notes: list[str] = []
        try:
            connected = {account.subject for account in linked_subjects(entry, connection) if account.status == "connected"}
            subjects = [requester, *(item.principal_id for item in invited
                                     if sharing.get(item.principal_id) and item.principal_id in connected)]
            zone = settings.timezone
            low = datetime.combine(window.first_day, time(0), tzinfo=ZoneInfo(zone))
            high = datetime.combine(window.last_day + timedelta(days=1), time(0), tzinfo=ZoneInfo(zone))
            answers = freebusy(entry, connection, subjects, time_min=low.isoformat(), time_max=high.isoformat(),
                               timezone=zone)
        except McpCallError:
            subjects, answers = [], {}
            notes.append("Không đọc được lịch (server Google không truy cập được): khung giờ dưới đây chưa xét lịch "
                         "bận của ai.")
        known = {subject for subject, item in answers.items() if item.status == "ok"}
        slots = free_slots(window, settings, _busy_blocks({key: value for key, value in answers.items()
                                                          if key in known}),
                           duration=timedelta(minutes=query.duration_minutes), earliest=earliest, latest=latest)
        if requester not in known:
            notes.append("Chưa biết lịch của chính requester (chưa kết nối Google Calendar ở Cài đặt › Kết nối).")
        unknown = [item.display_name for item in invited if item.principal_id not in known]
        if unknown:
            notes.append("Chưa biết lịch rảnh của: " + ", ".join(unknown)
                         + " (chưa cho xem lúc rảnh/bận hoặc chưa kết nối Google Calendar).")
        with self._engine.begin() as conn:
            append_audit(conn, org_id=org, actor_id=requester, event="calendar.freebusy_checked",
                         resource_type="calendar", resource_id=run_id, decision="allow", run_id=run_id,
                         agent_id=run.agent_id, reason_code=f"subjects_{len(subjects)}")
        payload = {
            # Giờ thật hiện tại theo múi giờ của org: agent tính "hôm nay", "thứ Năm tới" theo mốc này.
            "now": now.astimezone(ZoneInfo(settings.timezone)).isoformat(timespec="minutes"),
            "timezone": settings.timezone,
            "duration_minutes": query.duration_minutes,
            "working_hours": f"{settings.workday_start_minutes // 60:02d}:{settings.workday_start_minutes % 60:02d}"
                             f"–{settings.workday_end_minutes // 60:02d}:{settings.workday_end_minutes % 60:02d}",
            "window": {"first_day": window.first_day.isoformat(), "last_day": window.last_day.isoformat()},
            "slots": [{"start": start.isoformat(), "end": end.isoformat()} for start, end in slots],
            "requester_availability_known": requester in known,
            "attendees": [{"principal_id": item.principal_id, "display_name": item.display_name, "email": item.email,
                           "availability_known": item.principal_id in known} for item in invited],
            "not_invitable": not_invitable,
            "notes": notes,
        }
        return result("ok", payload=payload)


def meeting_time_port(engine, guard, template: Template) -> MeetingTimePort:
    """Adapter dựng theo Template version của run (binding `calendar_find_free_slots`)."""
    return MeetingTimePort(engine, guard, template)
