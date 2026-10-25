"""Sửa bản nháp trước khi duyệt (Spec 167 §6, CV-10): trường chữ sửa được của một phiếu effect và dựng bản đã sửa.

- Effect giao việc: `title`, `summary`, `requested_followup` và mọi `fields.<tên>` kiểu chuỗi.
- Effect tool ghi: mọi `fields.<tên>` kiểu chuỗi (đối số của tool), trừ trường người được mời (`attendee_field`: gate kiểm
  người trong org) và effect của platform (routine, sửa Template: nội dung có cấu trúc).

Bản đã sửa giữ khóa và kiểu, được kiểm lại như lúc agent đề xuất (`payload_schema` / `input_schema` đã pin). Không đổi
người nhận, hành động hay tool.
"""

from dataclasses import dataclass
from typing import Any

from domain.canonical import proposal_content_digest
from domain.payload_schema import validate_instance
from harness.runtime.effects import task_content
from harness.runtime.types import PLATFORM_EFFECT_TOOL_IDS, EffectPayload
from template.effects import effect_spec, write_tool
from template.model import Effect, Template

TASK_TEXT_FIELDS = ("title", "summary", "requested_followup")
MAX_TITLE_CHARS = 300
MAX_TEXT_CHARS = 20000


class EditRejected(ValueError):
    """Bản sửa không hợp lệ (HTTP 422); thông điệp đọc được."""


@dataclass(frozen=True)
class EditableField:
    path: str
    value: str
    multiline: bool
    label: str


def _attendee_field(template: Template, effect: Effect) -> str | None:
    if effect.attendee_field:
        return effect.attendee_field
    tool = write_tool(template, effect.tool or "")
    return tool[0].attendee_field if tool is not None else None


def editable_fields(template: Template | None, effect: Effect | None, payload: dict[str, Any]) -> list[EditableField]:
    if template is None or effect is None:
        return []
    fields = payload.get("fields") or {}
    if effect.kind == "tool" and (effect.tool in PLATFORM_EFFECT_TOOL_IDS or write_tool(template, effect.tool or "") is None):
        return []
    spec = effect_spec(effect, template)
    schema = ((spec.payload_schema if spec is not None else None) or {}).get("properties") or {}
    skip = _attendee_field(template, effect) if effect.kind == "tool" else None
    items = [] if effect.kind == "tool" else [
        EditableField(path=name, value=str(payload.get(name) or ""), multiline=name != "title", label=name)
        for name in TASK_TEXT_FIELDS if isinstance(payload.get(name, ""), str)]
    items += [_field(name, value, schema.get(name) or {}) for name, value in fields.items()
              if isinstance(value, str) and name != skip]
    return items


def _field(name: str, value: str, schema: dict[str, Any]) -> EditableField:
    """Trường `fields.<tên>`: nhãn là `title` của schema (không có thì tên trường); chuỗi có `format` (ngày, email…) một dòng."""
    return EditableField(path=f"fields.{name}", value=value, multiline="format" not in schema,
                         label=str(schema.get("title") or name))


def apply_edits(template: Template | None, effect: Effect | None, *, action: str, recipient_ref: str,
                payload: dict[str, Any], edits: dict[str, str]) -> tuple[dict[str, Any], str, list[str]] | None:
    """(payload đã sửa, digest, các đường dẫn đã đổi); None khi không đổi gì. EditRejected khi đường dẫn không sửa được,
    quá dài hoặc bản sửa sai schema."""
    allowed = {item.path: item for item in editable_fields(template, effect, payload)}
    unknown = sorted(set(edits) - set(allowed))
    if unknown:
        raise EditRejected(f"không sửa được: {', '.join(unknown)}")
    changed = [path for path, value in edits.items() if value != allowed[path].value]
    if not changed:
        return None
    edited = dict(payload)
    edited["fields"] = dict(payload.get("fields") or {})
    for path in changed:
        value = edits[path]
        limit = MAX_TITLE_CHARS if path == "title" else MAX_TEXT_CHARS
        if len(value) > limit:
            raise EditRejected(f"{path} dài quá {limit} ký tự")
        if path.startswith("fields."):
            edited["fields"][path.removeprefix("fields.")] = value
        else:
            edited[path] = value
    try:
        model = EffectPayload.model_validate(edited)
    except ValueError as exc:
        raise EditRejected(f"nội dung không hợp lệ: {exc}") from exc
    spec = effect_spec(effect, template)
    content = dict(model.fields) if effect.kind == "tool" else task_content(model)
    issues = validate_instance(spec.payload_schema if spec is not None else {}, content)
    if issues:
        raise EditRejected("nội dung không hợp lệ: " + "; ".join(issues))
    normalized = model.model_dump(mode="json")
    digest = proposal_content_digest(action=action, recipient_ref=recipient_ref, canonical_payload=normalized)
    return normalized, digest, sorted(changed)
