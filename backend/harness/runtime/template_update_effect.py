"""`template_update` (Spec 065 §6): đề xuất thay mục Template là **effect của platform**, luôn chờ con người duyệt.

- Lời gọi function của model → đề xuất effect (`human_request` approval, `proposal.action = template_update`,
  `recipient_ref = tool:template_update`), cùng đường effect `kind: tool` như routine (Spec 063 §3): thẻ duyệt cho requester
  (admin), gate binding lúc thực thi, receipt/audit, kết quả tool vào context để agent làm tiếp.
- Effect khai `always_ask_human`: bộ duyệt tự động (ADR 014) không bao giờ xét — ở chế độ Tự động vẫn chờ người duyệt.
- `payload.fields` chỉ nhận scalar (Spec 009 §5): `changes` là chuỗi JSON danh sách thay đổi, `ticket_ids` là chuỗi
  `T-3,T-5`. Nội dung mới, `check_template`, diff trước → sau dựng ở `task_services.template_update` (cần DB).

Module thuần (không DB) để protocol native và catalog effect dùng chung.
"""

import json
from typing import Any

from harness.runtime.effects import EffectSpec
from harness.runtime.types import TEMPLATE_UPDATE_TOOL_ID

DESCRIPTION = "Sửa Template (luôn cần người duyệt)"
CHANGES_MAX_CHARS = 400_000
PAYLOAD_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "changes": {"type": "string", "minLength": 2, "maxLength": CHANGES_MAX_CHARS},
        "note": {"type": "string", "minLength": 1, "maxLength": 400},
        "ticket_ids": {"type": "string", "maxLength": 400},
    },
    "required": ["changes", "note"],
}


def template_update_effect_spec(validate=None) -> EffectSpec:
    """Spec catalog effect của built-in `template_update` (không khai trong `effects.yaml`; có khi agent bind tool).
    `validate(fields)` → câu lỗi trả model sửa (dựng nội dung mới + `check_template` theo Template hiện hành), None = hợp lệ."""
    return EffectSpec(effect_type=TEMPLATE_UPDATE_TOOL_ID, recipient_role="", payload_schema=PAYLOAD_SCHEMA,
                      description=DESCRIPTION, kind="tool", tool_id=TEMPLATE_UPDATE_TOOL_ID, risk_tier="W",
                      validate=validate)


def ticket_refs(values: Any) -> list[str]:
    """Danh sách ticket (`T-3`, `3`, `#3`) → `T-n` duy nhất theo thứ tự; giá trị không phải số ticket bị bỏ."""
    refs: list[str] = []
    for value in values or []:
        digits = str(value).strip().upper().removeprefix("T-").removeprefix("#").strip()
        if digits.isdigit() and int(digits) >= 1 and f"T-{int(digits)}" not in refs:
            refs.append(f"T-{int(digits)}")
    return refs


def _change_label(item: dict[str, Any]) -> str:
    section = str(item.get("section") or "?")
    label = f"{section}/{item['id']}" if item.get("id") else section
    if item.get("op"):
        return {"create": "tạo", "enable": "bật", "disable": "tắt"}.get(str(item["op"]), str(item["op"])) + f" {label}"
    return f"xóa {label}" if item.get("remove") else label


def template_update_proposal(args: dict[str, Any]) -> dict[str, Any]:
    """Đối số function → `ProposalDraft` (dạng JSON): tiêu đề/tóm tắt cho thẻ duyệt + `fields` scalar."""
    changes = [{key: value for key, value in dict(item).items() if value is not None}
               for item in args.get("changes") or []]
    refs = ticket_refs(args.get("ticket_ids"))
    note = str(args.get("note") or "").strip()
    labels = ", ".join(_change_label(item) for item in changes) or "?"
    title = f"Sửa Template: {labels}"
    summary = (f"{', '.join(refs)}: {note}" if refs else note) + f" — thay đổi: {labels}. Duyệt sẽ tạo Template version mới."
    return {"action": TEMPLATE_UPDATE_TOOL_ID, "recipient_ref": f"tool:{TEMPLATE_UPDATE_TOOL_ID}",
            "payload": {"title": title[:200], "summary": summary[:2000],
                        "fields": {"changes": json.dumps(changes, ensure_ascii=False), "note": note,
                                   "ticket_ids": ",".join(refs)}}}


def template_update_args_from_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """`payload.fields` → đối số function (dựng lại lời gọi của lượt trước)."""
    try:
        changes = json.loads(str(fields.get("changes") or "[]"))
    except ValueError:
        changes = []
    items = [{"section": item.get("section"), "id": item.get("id"), "content": item.get("content"),
              "remove": item.get("remove"), "op": item.get("op")} for item in changes if isinstance(item, dict)]
    refs = [item for item in str(fields.get("ticket_ids") or "").split(",") if item.strip()]
    return {"changes": items, "note": str(fields.get("note") or ""), "ticket_ids": refs}
