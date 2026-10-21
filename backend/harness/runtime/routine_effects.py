"""Routine do agent đề xuất (Spec 063 §3, C4): `routine_create` / `routine_update` / `routine_delete` là effect của platform.

- Lời gọi function của model thành **đề xuất effect** (`human_request` approval, `proposal.action` = tool id,
  `recipient_ref = tool:<tool_id>`), đi đúng đường effect `kind: tool` (Spec 022): thẻ duyệt cho requester, chế độ Tự động
  qua bộ duyệt tự động (ADR 014), gate binding lúc thực thi, receipt/audit, kết quả tool vào context để agent làm tiếp.
- `payload.fields` chỉ nhận scalar (Spec 009 §5) nên `weekdays` là chuỗi `"1,2,3,4,5"` (rỗng = mọi ngày); field vắng = giữ
  nguyên (update) / mặc định (create). Schema dưới đây là tập con JSON Schema của `domain.payload_schema`.
- Spec 165 §5: bốn dạng lịch (`frequency`, `domain.routine_schedule`). Lịch sai bị từ chối ngay lúc đề xuất (ScheduleError →
  model sửa lại một lần), và thẻ duyệt nói đủ sáu điều: của ai, lịch bằng lời, lần chạy đầu, việc, kết quả về đâu, ranh giới
  duyệt. Với `routine_update`, chuỗi rỗng ở `until_time`/`ends_on` = bỏ giá trị đó.
- Thực thi (`task_services.agent_routines`) gọi đúng `RoutineServices` của `/routines` dưới danh tính requester: chỉ routine
  của chính requester, quyền như route (`routine.configure`, `agent.execute`…), có audit. Agent đích mặc định là agent gọi.

Module thuần (không DB) để protocol native và catalog effect dùng chung.
"""

from datetime import UTC, date, datetime
from typing import Any

from domain.routine_schedule import (
    FREQUENCIES,
    Schedule,
    ScheduleError,
    describe_days,
    format_local,
    normalize_times,
)
from harness.runtime.effects import EffectSpec

_TEXT = {"type": "string", "minLength": 1, "maxLength": 4000}
_SHORT = {"type": "string", "minLength": 1, "maxLength": 128}
_FIELDS = {
    "task_content": _TEXT,
    # Tối đa 6 giờ "HH:MM" nối bằng dấu phẩy (lịch hằng ngày).
    "schedule": {"type": "string", "minLength": 4, "maxLength": 35},
    "timezone": {"type": "string", "minLength": 1, "maxLength": 64}, "weekdays": {"type": "string", "maxLength": 20},
    "frequency": {"type": "string", "enum": list(FREQUENCIES)},
    "every_hours": {"type": "integer", "minimum": 1, "maximum": 12},
    "until_time": {"type": "string", "maxLength": 5}, "month_day": {"type": "integer", "minimum": 1, "maximum": 31},
    "run_on": {"type": "string", "format": "date"}, "ends_on": {"type": "string", "maxLength": 10},
    "agent_id": {"type": "string", "minLength": 1, "maxLength": 63}, "enabled": {"type": "boolean"},
}
_CREATE_FIELDS = ("task_content", "schedule", "timezone", "frequency", "weekdays", "every_hours", "until_time",
                  "month_day", "run_on", "ends_on", "agent_id", "enabled")
ROUTINE_PAYLOAD_SCHEMAS: dict[str, dict[str, Any]] = {
    "routine_create": {"type": "object", "additionalProperties": False, "properties": dict(_FIELDS),
                       "required": ["task_content", "schedule", "timezone"]},
    "routine_update": {"type": "object", "additionalProperties": False,
                       "properties": {"routine_id": _SHORT, **_FIELDS}, "required": ["routine_id"]},
    "routine_delete": {"type": "object", "additionalProperties": False, "properties": {"routine_id": _SHORT},
                       "required": ["routine_id"]},
}
_DESCRIPTIONS = {"routine_create": "Tạo lịch chạy định kỳ", "routine_update": "Sửa lịch chạy định kỳ",
                 "routine_delete": "Xóa lịch chạy định kỳ"}
# Ranh giới duyệt của lần chạy theo lịch (Spec 054 §1: routine chạy chế độ Tự động; Spec 165 §5: nói rõ trên thẻ).
APPROVAL_BOUNDARY = ("Lần chạy theo lịch dùng chế độ Tự động; hành động Template đặt “luôn hỏi” và lần chạy từ webhook vẫn "
                     "chờ bạn duyệt.")


def routine_effect_spec(tool_id: str) -> EffectSpec:
    """Spec catalog effect của built-in routine (không khai trong `effects.yaml`; có khi agent bind tool)."""
    return EffectSpec(effect_type=tool_id, recipient_role="", payload_schema=ROUTINE_PAYLOAD_SCHEMAS[tool_id],
                      description=_DESCRIPTIONS[tool_id], kind="tool", tool_id=tool_id, risk_tier="W")


def weekdays_text(days: Any) -> str:
    """Danh sách ngày → chuỗi field (`"1,2,3"`; rỗng = mọi ngày). Ngày ngoài 1–7 bị bỏ."""
    if not days:
        return ""
    values = sorted({int(day) for day in days if str(day).strip().isdigit() and 1 <= int(day) <= 7})
    return "" if len(values) == 7 else ",".join(str(day) for day in values)


def parse_weekdays(text: Any) -> list[int] | None:
    """Chuỗi field → danh sách ngày (None = mọi ngày)."""
    if text is None or not str(text).strip():
        return None
    days = sorted({int(part) for part in str(text).split(",") if part.strip().isdigit() and 1 <= int(part) <= 7})
    return days or None


def _date_text(value: Any, name: str) -> str:
    """"YYYY-MM-DD" (hoặc date) → chuỗi ISO; sai → ScheduleError cho model."""
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise ScheduleError(f"{name} phải là ngày dạng YYYY-MM-DD.") from None


def _fields(args: dict[str, Any], *, update: bool) -> dict[str, Any]:
    """Đối số → `payload.fields` scalar đã chuẩn hóa (giờ HH:MM, ngày ISO); chuỗi rỗng ở update = bỏ giá trị."""
    fields: dict[str, Any] = {}
    for key, value in args.items():
        if value is None:
            continue
        if key == "weekdays":
            fields[key] = weekdays_text(value)
        elif key == "schedule":
            fields[key] = normalize_times(value)
        elif key in ("until_time", "ends_on") and update and str(value).strip() == "":
            fields[key] = ""
        elif key == "until_time":
            fields[key] = normalize_times(value)
        elif key in ("run_on", "ends_on"):
            fields[key] = _date_text(value, key)
        else:
            fields[key] = value.strip() if isinstance(value, str) else value
    return fields


def schedule_of(fields: dict[str, Any]) -> Schedule:
    """`payload.fields` của `routine_create` → lịch đã kiểm (ScheduleError nếu sai)."""
    return Schedule.build(frequency=fields.get("frequency") or "daily", schedule=fields["schedule"],
                          timezone=fields["timezone"], weekdays=parse_weekdays(fields.get("weekdays")),
                          every_hours=fields.get("every_hours"), until_time=fields.get("until_time") or None,
                          month_day=fields.get("month_day"), run_on=fields.get("run_on"),
                          ends_on=fields.get("ends_on") or None)


def _short(task: str) -> str:
    return task if len(task) <= 80 else task[:79] + "…"


def routine_proposal(tool_id: str, args: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Đối số function → `ProposalDraft` (dạng JSON): tiêu đề/tóm tắt cho thẻ duyệt + `fields` scalar.

    `routine_create` có lịch sai hoặc không còn lần chạy nào → ScheduleError (model sửa lại trong cùng lượt)."""
    fields = _fields(args, update=tool_id == "routine_update")
    task = str(fields.get("task_content") or "")
    agent = f"`{fields['agent_id']}`" if fields.get("agent_id") else "agent này"
    if tool_id == "routine_create":
        schedule = schedule_of(fields)
        first = schedule.next_after(now or datetime.now(UTC))
        if first is None:
            raise ScheduleError("Lịch không còn lần chạy nào trong tương lai; đổi ngày hoặc giờ.")
        once = schedule.frequency == "once"
        title = f"Tạo lịch chạy {schedule.describe_vi(with_timezone=False)}: {_short(task)}"
        start = ("Tạo ở trạng thái tắt: chưa chạy cho tới khi bạn bật." if fields.get("enabled") is False
                 else f"Lần chạy đầu: {format_local(first, schedule.timezone)}.")
        destination = ("Kết quả: trong hội thoại này." if once
                       else "Kết quả: trong hội thoại riêng của lịch chạy (mở từ tab Routine của agent).")
        summary = "\n".join([
            "Lịch chạy mới của bạn (chạy bằng quyền của bạn):",
            f"- Lịch: {schedule.describe_vi()}.", f"- {start}", f"- Việc: {agent} làm “{task}”.",
            f"- {destination}", f"- Duyệt: {APPROVAL_BOUNDARY}"])
    elif tool_id == "routine_update":
        changes = []
        if "frequency" in fields:
            changes.append(f"dạng lịch: {fields['frequency']}")
        if "schedule" in fields or "timezone" in fields:
            changes.append(f"giờ {fields.get('schedule', '(giữ)')} {fields.get('timezone', '')}".strip())
        if "weekdays" in fields:
            changes.append(f"ngày: {describe_days(parse_weekdays(fields['weekdays']))}")
        if "every_hours" in fields:
            changes.append(f"mỗi {fields['every_hours']} giờ")
        if "until_time" in fields:
            changes.append(f"tới {fields['until_time']}" if fields["until_time"] else "bỏ giờ kết thúc trong ngày")
        if "month_day" in fields:
            changes.append(f"ngày {fields['month_day']} hằng tháng")
        if "run_on" in fields:
            changes.append(f"chạy ngày {fields['run_on']}")
        if "ends_on" in fields:
            changes.append(f"tới hết ngày {fields['ends_on']}" if fields["ends_on"] else "bỏ ngày kết thúc")
        if "task_content" in fields:
            changes.append(f"việc: “{task}”")
        if "agent_id" in fields:
            changes.append(f"agent: {fields['agent_id']}")
        if "enabled" in fields:
            changes.append("bật lại" if fields["enabled"] else "tạm dừng")
        title = f"Sửa lịch chạy {fields.get('routine_id', '')}"
        summary = f"Sửa routine {fields.get('routine_id', '')}: " + ("; ".join(changes) or "không đổi gì") + "."
    else:
        title = f"Xóa lịch chạy {fields.get('routine_id', '')}"
        summary = f"Xóa routine {fields.get('routine_id', '')} (lịch sử các lần chạy vẫn giữ)."
    return {"action": tool_id, "recipient_ref": f"tool:{tool_id}",
            "payload": {"title": title[:200], "summary": summary, "fields": fields}}


def routine_args_from_fields(tool_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    """`payload.fields` → đối số function (dựng lại lời gọi của lượt trước)."""
    names = {"routine_create": _CREATE_FIELDS, "routine_update": ("routine_id", *_CREATE_FIELDS),
             "routine_delete": ("routine_id",)}[tool_id]
    args: dict[str, Any] = {}
    for name in names:
        value = fields.get(name)
        if name == "weekdays":
            if tool_id == "routine_update" and name in fields:
                args[name] = parse_weekdays(value) or []
            else:
                args[name] = parse_weekdays(value)
        else:
            args[name] = value
    return args
