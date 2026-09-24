"""Kiểm proposal theo catalog effect và routing theo role (Spec 009 §4, §5; ADR 009 §3).

Hàm thuần trên dữ liệu đã resolve; adapter (`template.effects.PgEffectCatalog`) đọc Template
version run đã pin và member hiện hành. Kết quả là một trong ba:

- `ok`: proposal hợp lệ, kèm danh sách ứng viên để ghi vào proposal;
- `repair`: model đề xuất sai (effect lạ, agent không được bind, payload sai schema, chọn người
  ngoài danh sách khi chỉ có một ứng viên) — trả model sửa như vi phạm evidence;
- `ask`: không chọn được người nhận hợp lệ (0 ứng viên, hoặc từ 2 ứng viên mà requester chưa
  xác nhận người được chọn) — hỏi requester bằng wait `input`, không đoán.

"Requester đã xác nhận" nghĩa là một lượt trả lời của requester trong history nêu đúng ID hoặc
tên hiển thị của ứng viên được chọn. Người duyệt vẫn xác nhận lần cuối trong phê duyệt.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from domain.payload_schema import validate_instance
from harness.runtime.legacy_effect import LEGACY_EFFECT_TYPE
from harness.runtime.messages import platform_message
from harness.runtime.types import EffectPayload, ProposalDraft


@dataclass(frozen=True)
class Candidate:
    principal_id: str
    display_name: str


@dataclass(frozen=True)
class EffectSpec:
    effect_type: str
    recipient_role: str
    payload_schema: dict[str, Any]
    description: str = ""


@dataclass(frozen=True)
class EffectCatalogView:
    """Catalog effect của một agent trong run: effect được bind + ứng viên theo role."""

    requester_id: str
    known_effect_types: frozenset[str]
    effects: Mapping[str, EffectSpec]
    candidates: Mapping[str, tuple[Candidate, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class EffectCheck:
    kind: Literal["ok", "repair", "ask"]
    message: str = ""
    candidates: tuple[str, ...] = ()


class EffectCatalogPort(Protocol):
    """None nghĩa là org legacy (không có Template): chỉ nhận alias legacy."""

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


def check_effect_proposal(
    draft: ProposalDraft,
    view: EffectCatalogView | None,
    history: Iterable[Mapping[str, Any]] = (),
) -> EffectCheck:
    if view is None:
        if draft.action != LEGACY_EFFECT_TYPE:
            return EffectCheck("repair", f"action '{draft.action}' không được hỗ trợ")
        return EffectCheck("ok")
    if draft.action not in view.known_effect_types:
        return EffectCheck("repair", f"effect_type '{draft.action}' không có trong catalog effect của Template")
    spec = view.effects.get(draft.action)
    if spec is None:
        return EffectCheck("repair", f"agent không được bind effect '{draft.action}'")
    issues = validate_instance(spec.payload_schema, task_content(draft.payload))
    if issues:
        return EffectCheck("repair", "payload không hợp lệ theo payload_schema: " + "; ".join(issues))

    candidates = view.candidates.get(spec.effect_type, ())
    ids = tuple(candidate.principal_id for candidate in candidates)
    if not candidates:
        return EffectCheck("ask", platform_message("effect.no_candidates", role=spec.recipient_role))
    listed = ", ".join(f"{c.display_name} ({c.principal_id})" for c in candidates)
    if draft.recipient_ref not in ids:
        if len(candidates) == 1:
            return EffectCheck("repair", f"recipient_ref phải là ứng viên duy nhất {ids[0]} của role {spec.recipient_role}")
        return EffectCheck("ask", platform_message("effect.choose_recipient", role=spec.recipient_role, candidates=listed))
    chosen = candidates[ids.index(draft.recipient_ref)]
    if len(candidates) > 1 and not _confirmed(chosen, view.requester_id, history):
        return EffectCheck("ask", platform_message("effect.choose_recipient", role=spec.recipient_role, candidates=listed))
    return EffectCheck("ok", candidates=ids)
