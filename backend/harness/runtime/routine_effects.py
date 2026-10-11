"""Routine do agent đề xuất (Spec 063 §3, C4): `routine_create` / `routine_update` / `routine_delete` là effect của platform.

- Lời gọi function của model thành **đề xuất effect** (`human_request` approval, `proposal.action` = tool id,
  `recipient_ref = tool:<tool_id>`), đi đúng đường effect `kind: tool` (Spec 022): thẻ duyệt cho requester, chế độ Tự động
  qua bộ duyệt tự động (ADR 014), gate binding lúc thực thi, receipt/audit, kết quả tool vào context để agent làm tiếp.
- `payload.fields` chỉ nhận scalar (Spec 009 §5) nên `weekdays` là chuỗi `"1,2,3,4,5"` (rỗng = mọi ngày); field vắng = giữ
  nguyên (update) / mặc định (create). Schema dưới đây là tập con JSON Schema của `domain.payload_schema`.
- Thực thi (`task_services.agent_routines`) gọi đúng `RoutineServices` của `/routines` dưới danh tính requester: chỉ routine
  của chính requester, quyền như route (`routine.configure`, `agent.execute`…), có audit. Agent đích mặc định là agent gọi.

Module thuần (không DB) để protocol native và catalog effect dùng chung.
"""

from typing import Any

from harness.runtime.effects import EffectSpec

WEEKDAY_NAMES = {1: "Thứ 2", 2: "Thứ 3", 3: "Thứ 4", 4: "Thứ 5", 5: "Thứ 6", 6: "Thứ 7", 7: "Chủ nhật"}

_TEXT = {"type": "string", "minLength": 1, "maxLength": 4000}
_SHORT = {"type": "string", "minLength": 1, "maxLength": 128}
_FIELDS = {
    "task_content": _TEXT, "schedule": {"type": "string", "minLength": 5, "maxLength": 5},
    "timezone": {"type": "string", "minLength": 1, "maxLength": 64}, "weekdays": {"type": "string", "maxLength": 20},
    "agent_id": {"type": "string", "minLength": 1, "maxLength": 63}, "enabled": {"type": "boolean"},
}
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


def describe_days(days: list[int] | None) -> str:
    if not days:
        return "mọi ngày"
    if days == [1, 2, 3, 4, 5]:
        return "Thứ 2–Thứ 6"
    return ", ".join(WEEKDAY_NAMES[day] for day in days)


def routine_proposal(tool_id: str, args: dict[str, Any]) -> dict[str, Any]:
    """Đối số function → `ProposalDraft` (dạng JSON): tiêu đề/tóm tắt cho thẻ duyệt + `fields` scalar."""
    fields: dict[str, Any] = {}
    for key, value in args.items():
        if value is None:
            continue
        if key == "weekdays":
            fields[key] = weekdays_text(value)
        else:
            fields[key] = value.strip() if isinstance(value, str) else value
    days = describe_days(parse_weekdays(fields.get("weekdays")))
    task = str(fields.get("task_content") or "")
    short = task if len(task) <= 80 else task[:79] + "…"
    if tool_id == "routine_create":
        title = f"Tạo lịch chạy {fields.get('schedule', '')} ({days}): {short}"
        summary = (f"Lịch chạy định kỳ mới: lúc {fields.get('schedule', '')} ({fields.get('timezone', '')}), {days}, "
                   f"agent {'`' + fields['agent_id'] + '`' if fields.get('agent_id') else 'này'} làm: “{task}”."
                   + (" Tạo ở trạng thái tắt." if fields.get("enabled") is False else ""))
    elif tool_id == "routine_update":
        changes = []
        if "schedule" in fields or "timezone" in fields:
            changes.append(f"giờ {fields.get('schedule', '(giữ)')} {fields.get('timezone', '')}".strip())
        if "weekdays" in fields:
            changes.append(f"ngày: {days}")
        if "task_content" in fields:
            changes.append(f"việc: “{task}”")
        if "agent_id" in fields:
            changes.append(f"agent: {fields['agent_id']}")
        if "enabled" in fields:
            changes.append("bật" if fields["enabled"] else "tắt")
        title = f"Sửa lịch chạy {fields.get('routine_id', '')}"
        summary = f"Sửa routine {fields.get('routine_id', '')}: " + ("; ".join(changes) or "không đổi gì") + "."
    else:
        title = f"Xóa lịch chạy {fields.get('routine_id', '')}"
        summary = f"Xóa routine {fields.get('routine_id', '')} (lịch sử các lần chạy vẫn giữ)."
    return {"action": tool_id, "recipient_ref": f"tool:{tool_id}",
            "payload": {"title": title[:200], "summary": summary, "fields": fields}}


def routine_args_from_fields(tool_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    """`payload.fields` → đối số function (dựng lại lời gọi của lượt trước)."""
    names = {"routine_create": ("task_content", "schedule", "timezone", "weekdays", "agent_id", "enabled"),
             "routine_update": ("routine_id", "task_content", "schedule", "timezone", "weekdays", "agent_id", "enabled"),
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
