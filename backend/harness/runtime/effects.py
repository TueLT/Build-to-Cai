"""Kiểm proposal theo catalog effect và routing theo role (Spec 009 §4, §5; ADR 009 §3).

Hàm thuần trên dữ liệu đã resolve; adapter (`template.effects.PgEffectCatalog`) đọc Template
version run đã pin và member hiện hành. Kết quả là một trong ba:

- `ok`: proposal hợp lệ, kèm danh sách ứng viên để ghi vào proposal;
- `repair`: model đề xuất sai (effect lạ, agent không được bind, payload sai schema, chọn người
  ngoài danh sách khi chỉ có một ứng viên) — trả model sửa như vi phạm evidence;
- `ask`: không chọn được người nhận hợp lệ (0 ứng viên, hoặc từ 2 ứng viên mà requester chưa
  xác nhận người được chọn) — hỏi requester bằng wait `input`, không đoán.

Từ 2 ứng viên: nếu lượt MỚI NHẤT của requester nêu đích danh (ID, tên hiển thị hoặc chức danh) đúng một ứng viên thì
harness đặt `recipient_ref` theo người đó (không phụ thuộc model điền đúng); nêu nhiều người thì hỏi; không nêu ai thì
chỉ nhận lựa chọn của model nếu một lượt của requester trong history đã nêu ID/tên của người đó. Người duyệt vẫn xác
nhận lần cuối trong phê duyệt.

Effect `kind: tool` (Spec 022 §2): không có người nhận. `payload.fields` là đối số tool, validate theo
`input_schema` đã pin (`payload_schema` của spec); `recipient_ref` luôn là `tool:<tool_id>` (harness đặt, không
tin model). Requester không còn quyền dùng tool (`denied`) → trả model sửa, không tạo proposal.

Spec 057 §5: effect tool khai `attendee_field` (đối số chứa chuỗi JSON mảng email người được mời) → mọi email phải là
email Google đã liên kết của người trong org (`EffectCatalogView.invitees`); không thì trả model sửa với mã
`attendee_not_in_org` (Q12: chỉ mời thành viên org).
"""

import json

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from domain.payload_schema import validate_instance
from harness.runtime.messages import platform_message
from harness.runtime.types import EffectPayload, ProposalDraft


@dataclass(frozen=True)
class Candidate:
    principal_id: str
    display_name: str
    # Chức danh trong profile (vd "Trưởng xưởng kỹ thuật"): requester hay gọi người nhận theo chức danh thay vì ID/tên.
    position: str = ""


@dataclass(frozen=True)
class EffectSpec:
    effect_type: str
    recipient_role: str
    payload_schema: dict[str, Any]
    description: str = ""
    # Spec 022: `tool` = gọi tool ghi `tool_id` (tier `risk_tier`) sau khi duyệt; `payload_schema` = input_schema.
    kind: Literal["task", "tool"] = "task"
    tool_id: str | None = None
    risk_tier: str | None = None
    # Spec 057 §5: đối số chứa email người được mời (chuỗi JSON mảng email); None = effect không mời ai.
    attendee_field: str | None = None


def tool_recipient(tool_id: str) -> str:
    """`recipient_ref` của proposal effect tool: tool đích, không phải người."""
    return f"tool:{tool_id}"


@dataclass(frozen=True)
class EffectCatalogView:
    """Catalog effect của một agent trong run: effect được bind + ứng viên theo role."""

    requester_id: str
    known_effect_types: frozenset[str]
    effects: Mapping[str, EffectSpec]
    candidates: Mapping[str, tuple[Candidate, ...]] = field(default_factory=dict)
    # Effect tool mà requester hiện không có quyền dùng tool (`tool.execute`): không đề xuất được (Spec 022).
    denied: frozenset[str] = frozenset()
    # Spec 057: email Google (lowercase) của người trong org mời được; None = không có effect nào cần kiểm.
    invitees: frozenset[str] | None = None


@dataclass(frozen=True)
class EffectCheck:
    kind: Literal["ok", "repair", "ask"]
    message: str = ""
    candidates: tuple[str, ...] = ()
    # Effect tool: `recipient_ref` harness đặt cho proposal (`tool:<tool_id>`); None = giữ của model.
    recipient_ref: str | None = None


class EffectCatalogPort(Protocol):
    """Catalog effect theo Template version run đã pin; None = không có catalog (fail closed)."""

    def view(self, run_id: str, agent_id: str) -> EffectCatalogView | None: ...


def task_content(payload: EffectPayload) -> dict[str, Any]:
    """Nội dung task validate theo payload_schema: title, summary và field riêng của effect."""
    return {"title": payload.title, "summary": payload.summary, **payload.fields}


def _confirmed(candidate: Candidate, requester_id: str, history: Iterable[Mapping[str, Any]]) -> bool:
    names = {candidate.principal_id.casefold(), candidate.display_name.casefold()}
    return any(
        message.get("author_ref") == requester_id
        and any(name and name in str(message.get("text", "")).casefold() for name in names)
        for message in history
    )


def _mentions(candidate: Candidate, text: str) -> bool:
    return any(name and name.casefold() in text for name in
               (candidate.principal_id, candidate.display_name, candidate.position))


def _named_by_requester(candidates: tuple[Candidate, ...], requester_id: str,
                        history: Iterable[Mapping[str, Any]]) -> list[Candidate]:
    """Ứng viên được nêu đích danh (ID, tên hiển thị hoặc chức danh) trong lượt MỚI NHẤT của requester.

    Chỉ xét lượt cuối để lời nhắc ở lượt trước không bị coi là lựa chọn của yêu cầu hiện tại; lượt trả lời câu hỏi
    "giao cho ai?" cũng là lượt cuối nên vẫn được nhận."""
    last = next((str(m.get("text", "")).casefold() for m in reversed(list(history))
                 if m.get("author_ref") == requester_id), "")
    return [c for c in candidates if _mentions(c, last)]


def check_effect_proposal(
    draft: ProposalDraft,
    view: EffectCatalogView | None,
    history: Iterable[Mapping[str, Any]] = (),
) -> EffectCheck:
    if view is None:
        # Không có catalog (run không pin Template): không đề xuất được effect nào.
        return EffectCheck("repair", f"effect_type '{draft.action}' không có catalog effect để kiểm")
    if draft.action not in view.known_effect_types:
        return EffectCheck("repair", f"effect_type '{draft.action}' không có trong catalog effect của Template")
    spec = view.effects.get(draft.action)
    if spec is None:
        return EffectCheck("repair", f"agent không được bind effect '{draft.action}'")
    if spec.kind == "tool":
        return _check_tool_effect(draft, spec, view)
    issues = validate_instance(spec.payload_schema, task_content(draft.payload))
    if issues:
        return EffectCheck("repair", "payload không hợp lệ theo payload_schema: " + "; ".join(issues))

    candidates = view.candidates.get(spec.effect_type, ())
    ids = tuple(candidate.principal_id for candidate in candidates)
    if not candidates:
        return EffectCheck("ask", platform_message("effect.no_candidates", role=spec.recipient_role))
    listed = ", ".join(f"{c.display_name} ({c.principal_id})" for c in candidates)
    if len(candidates) > 1:
        history = list(history)
        named = _named_by_requester(candidates, view.requester_id, history)
        if len(named) == 1:
            # Requester đã chỉ đích danh đúng một người: harness tự đặt recipient_ref, không phụ thuộc model điền đúng.
            return EffectCheck("ok", candidates=ids, recipient_ref=named[0].principal_id)
        if len(named) > 1:
            # Lượt mới nhất nêu nhiều ứng viên: chưa chọn ai, không đoán.
            return EffectCheck("ask", platform_message("effect.choose_recipient", role=spec.recipient_role,
                                                       candidates=listed))
    if draft.recipient_ref not in ids:
        if len(candidates) == 1:
            return EffectCheck("repair", f"recipient_ref phải là ứng viên duy nhất {ids[0]} của role {spec.recipient_role}")
        return EffectCheck("ask", platform_message("effect.choose_recipient", role=spec.recipient_role, candidates=listed))
    chosen = candidates[ids.index(draft.recipient_ref)]
    if len(candidates) > 1 and not _confirmed(chosen, view.requester_id, history):
        return EffectCheck("ask", platform_message("effect.choose_recipient", role=spec.recipient_role, candidates=listed))
    return EffectCheck("ok", candidates=ids)


ATTENDEE_NOT_IN_ORG = "attendee_not_in_org"


def attendee_emails(value: Any) -> list[str] | None:
    """Đối số người được mời (chuỗi JSON mảng email, hoặc mảng) → email lowercase; rỗng/không khai → []; sai dạng →
    None."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return [item.strip().lower() for item in value if item.strip()]


def outside_org(value: Any, invitees: frozenset[str] | None) -> list[str] | None:
    """Email không thuộc người trong org (Q12); None = đối số sai dạng."""
    emails = attendee_emails(value)
    if emails is None:
        return None
    return [email for email in emails if invitees is None or email not in invitees]


def _check_tool_effect(draft: ProposalDraft, spec: EffectSpec, view: EffectCatalogView) -> EffectCheck:
    """Effect gọi tool ghi: quyền dùng tool hiện hành + đối số (`payload.fields`) đúng input_schema đã pin."""
    if spec.effect_type in view.denied:
        return EffectCheck("repair", f"requester không có quyền dùng tool '{spec.tool_id}' của effect "
                                     f"'{spec.effect_type}'; không đề xuất effect này")
    issues = validate_instance(spec.payload_schema, dict(draft.payload.fields))
    if issues:
        return EffectCheck("repair", "payload.fields (đối số tool) không hợp lệ theo input_schema: " + "; ".join(issues))
    if spec.attendee_field is not None:
        outside = outside_org(draft.payload.fields.get(spec.attendee_field), view.invitees)
        if outside is None:
            return EffectCheck("repair", f"{spec.attendee_field} phải là chuỗi JSON mảng email")
        if outside:
            return EffectCheck("repair", f"{ATTENDEE_NOT_IN_ORG}: chỉ mời được người trong org có email Google đã "
                                         f"liên kết; không mời được {', '.join(outside)}")
    return EffectCheck("ok", recipient_ref=tool_recipient(spec.tool_id or ""))
