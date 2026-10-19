"""`template_update` (Spec 065 §6, Spec 090 §3): đề xuất sửa file Template là **effect của platform**, luôn chờ con người
duyệt.

- Lời gọi function của model → đề xuất effect (`human_request` approval, `proposal.action = template_update`,
  `recipient_ref = tool:template_update`), cùng đường effect `kind: tool` như routine (Spec 063 §3): thẻ duyệt cho requester
  (admin), gate binding lúc thực thi, receipt/audit, kết quả tool vào context để agent làm tiếp.
- Effect khai `always_ask_human`: bộ duyệt tự động (ADR 014) không bao giờ xét — ở chế độ Tự động vẫn chờ người duyệt.
- `payload.fields` chỉ nhận scalar (Spec 009 §5): `edits` là chuỗi JSON danh sách edit theo file, `ticket_ids` là chuỗi
  `T-3,T-5`. Nội dung mới, `check_template`, diff theo file dựng ở `task_services.template_update` (cần DB). Proposal dạng cũ
  (`changes` theo mục, trước Spec 090) vẫn hiện được nhưng không áp được (`proposal_outdated`).

Module thuần (không DB) để protocol native và catalog effect dùng chung.
"""

import json
import re
from typing import Any

from harness.runtime.effects import EffectSpec
from harness.runtime.types import TEMPLATE_UPDATE_TOOL_ID

DESCRIPTION = "Sửa Template (luôn cần người duyệt)"
EDITS_MAX_CHARS = 400_000
PAYLOAD_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "edits": {"type": "string", "minLength": 2, "maxLength": EDITS_MAX_CHARS},
        "note": {"type": "string", "minLength": 1, "maxLength": 400},
        "ticket_ids": {"type": "string", "maxLength": 400},
        # Spec 087 §11 (19/10/2026): Template org sở hữu mà không dùng (Template của space); "" = Template org đang dùng.
        "template_id": {"type": "string", "maxLength": 100},
    },
    "required": ["edits", "note"],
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


_AGENT_FILE = re.compile(r"agents/([a-z0-9-]+)\.yaml")
_SKILL_FILE = re.compile(r"skills/([a-z0-9-]+)/SKILL\.md")


def _labels(edits: list[dict[str, Any]]) -> str:
    """Mỗi file một nhãn (nhiều edit trên một file gộp lại), theo thứ tự lần đầu xuất hiện. File agent và `SKILL.md` ghi
    bằng id (thẻ chat hiện id agent thành chip, nên không để id nằm giữa path)."""
    labels: dict[str, str] = {}
    for item in edits:
        path = str(item.get("path") or "?")
        agent, skill = _AGENT_FILE.fullmatch(path), _SKILL_FILE.fullmatch(path)
        name = f"agent {agent.group(1)}" if agent else f"skill {skill.group(1)}" if skill else path
        if item.get("create") is not None:
            labels[path] = f"tạo {name}"
        elif item.get("delete"):
            labels[path] = f"xóa {name}"
        else:
            labels.setdefault(path, name)
    return ", ".join(labels.values()) or "?"


def template_update_proposal(args: dict[str, Any]) -> dict[str, Any]:
    """Đối số function → `ProposalDraft` (dạng JSON): tiêu đề/tóm tắt cho thẻ duyệt + `fields` scalar."""
    edits = [{key: value for key, value in dict(item).items() if value is not None and value is not False}
             for item in args.get("edits") or []]
    refs = ticket_refs(args.get("ticket_ids"))
    note = str(args.get("note") or "").strip()
    template_id = str(args.get("template_id") or "").strip()
    labels = _labels(edits)
    title = f"Sửa Template {template_id}: {labels}" if template_id else f"Sửa Template: {labels}"
    summary = (f"{', '.join(refs)}: {note}" if refs else note) + f" — thay đổi: {labels}. Duyệt sẽ tạo Template version mới."
    fields = {"edits": json.dumps(edits, ensure_ascii=False), "note": note, "ticket_ids": ",".join(refs)}
    if template_id:
        fields["template_id"] = template_id
    return {"action": TEMPLATE_UPDATE_TOOL_ID, "recipient_ref": f"tool:{TEMPLATE_UPDATE_TOOL_ID}",
            "payload": {"title": title[:200], "summary": summary[:2000], "fields": fields}}


def template_update_args_from_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """`payload.fields` → đối số function (dựng lại lời gọi của lượt trước). Proposal dạng cũ (`changes`) → `edits` rỗng."""
    try:
        edits = json.loads(str(fields.get("edits") or "[]"))
    except ValueError:
        edits = []
    items = [{"path": str(item.get("path") or ""), "old_str": item.get("old_str"), "new_str": item.get("new_str"),
              "create": item.get("create"), "delete": item.get("delete")}
             for item in edits if isinstance(edits, list) and isinstance(item, dict)]
    refs = [item for item in str(fields.get("ticket_ids") or "").split(",") if item.strip()]
    return {"edits": items, "note": str(fields.get("note") or ""), "ticket_ids": refs,
            "template_id": str(fields.get("template_id") or "") or None}
