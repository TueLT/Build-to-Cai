"""Context Builder cho org dùng Template: thêm profile member liên quan tới flow (Spec 009 §2).

Chỉ đưa vào context:

- requester (người khởi tạo run); hiện cũng là người duyệt (`persistence/approvals.py`, policy
  decisions: approval về người trực tiếp giao việc);
- agent mà agent hiện tại được phép giao việc (delegate trong snapshot đã pin);
- ứng viên người nhận của effect agent được bind (Spec 009 §4, §5): member khả dụng giữ
  `recipient_role` theo member hiện hành; agent chọn `recipient_ref` trong danh sách này.
- người agent được giao việc trực tiếp (human task, Spec 009 §3): member khả dụng giữ role mà
  interaction rule `agent:<agent> → role:<role>` cho phép (relation `task_candidate`). Server vẫn
  kiểm lại rule, chuỗi requester và quyền lúc ghi assignment.
- Spec 057 §4: agent bind `calendar_find_free_slots` thấy thêm người trong org mời họp được (người có email Google đã liên kết,
  relation `invitee`) để chọn `attendee_ids`; chỉ trường danh bạ, không email/lịch. Tool kiểm lại lúc gọi.
- Spec 140 §8c (ST-3): múi giờ requester đã chọn trong Tùy chọn (`requester_timezone`, message của yêu cầu), cho đối số
  timezone của tool lịch chạy/giờ hẹn; chưa chọn thì không gửi (model dùng múi giờ của org).

Giới hạn requester ∩ agent: trường danh bạ (tên, vị trí, trách nhiệm, role, tuyến báo cáo, khả
dụng) mọi member của org đọc được nên cả requester lẫn agent đều thấy. Instructions/model/tools
của agent cần `agent.read`; `agent.read` không nằm trong execution scope nên không bao giờ vào
context của agent. Profile đọc theo Template version run đã pin, không theo version hiện hành.
"""

from sqlalchemy import Engine, select

from agents.catalog import effective_tools
from harness.runtime.effects import EffectCatalogPort
from persistence.google_identities import invitees
from persistence.user_preferences import user_timezone
from harness.runtime.types import EffectOption, MemberCard, ModelContext
from persistence.schema import runs
from template.effects import resolve_candidates, template_version
from template.repository import DirectoryEntry, current_pin, load_directory_entries


class MemberContextModel:
    def __init__(self, model, engine: Engine, registry, *, effect_catalog: EffectCatalogPort | None = None) -> None:
        self.model = model
        self._engine = engine
        self._registry = registry
        self._effect_catalog = effect_catalog

    def decide(self, context: ModelContext):
        return self.model.decide(self.enrich(context))

    def enrich(self, context: ModelContext) -> ModelContext:
        pin = getattr(self._registry, "template_pin", None)
        if pin is None:
            return context
        with self._engine.connect() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id, runs.c.conversation_id).where(
                runs.c.run_id == context.run_id)).one_or_none()
            if run is None or run.org_id != pin.org_id:
                return context  # không suy đoán member khi run không thuộc org của snapshot
            relations: dict[str, list[str]] = {run.initiator_id: ["requester", "approver"]}
            for delegate in self._registry.get(context.agent_id).delegate_agent_ids:
                relations.setdefault(delegate, []).append("delegate")
            for member in _room_members(conn, pin.org_id, run.conversation_id, run.initiator_id):
                relations.setdefault(member, []).append("room_member")
            if "calendar_find_free_slots" in effective_tools(self._registry.get(context.agent_id)):
                for invitee in sorted(item.principal_id for item in invitees(conn, pin.org_id).values()):
                    if invitee != run.initiator_id:
                        relations.setdefault(invitee, []).append("invitee")
            entries = load_directory_entries(conn, pin.org_id, pin.version, set(relations))
            requester_timezone = user_timezone(conn, pin.org_id, run.initiator_id)
            task_cards = self._task_candidates(conn, pin, context.agent_id)
            view = self._effect_catalog.view(context.run_id, context.agent_id) if self._effect_catalog else None
            effects: list[EffectOption] = []
            if view is not None and view.effects:
                # Ứng viên theo member hiện hành (cùng nguồn với kiểm tra ở server).
                current = current_pin(conn, pin.org_id)
                ids = {c.principal_id for candidates in view.candidates.values() for c in candidates}
                cards = load_directory_entries(conn, pin.org_id, current.version, ids) if current else {}
                effects = [
                    EffectOption(
                        effect_type=spec.effect_type, description=spec.description,
                        recipient_role=spec.recipient_role, payload_schema=spec.payload_schema,
                        candidates=[_card(cards[c.principal_id], ["effect_candidate"])
                                    for c in view.candidates.get(spec.effect_type, ()) if c.principal_id in cards],
                        kind=spec.kind, tool_id=spec.tool_id, risk_tier=spec.risk_tier,
                    )
                    for spec in view.effects.values()
                    # Effect tool requester không còn quyền dùng: model không thấy (Spec 022).
                    if spec.effect_type not in view.denied
                ]
        members = [
            _card(entry, relations[entry.principal_id] + (["task_candidate"] if principal_id in task_cards else []))
            for principal_id in relations
            if (entry := entries.get(principal_id)) is not None
        ]
        members += [card for principal_id, card in task_cards.items() if principal_id not in relations]
        return context.model_copy(update={"members": members, "effects": effects,
                                          "requester_timezone": requester_timezone})

    @staticmethod
    def _task_candidates(conn, pin, agent_id: str) -> dict[str, MemberCard]:
        """Member khả dụng (member hiện hành) mà interaction rule của Template đã pin cho agent giao việc."""
        template = template_version(conn, pin.org_id, pin.version)
        roles = sorted({rule.assignee.split(":", 1)[1] for rule in template.rules.interactions
                        if rule.assigner == f"agent:{agent_id}" and rule.assignee.startswith("role:")})
        current = current_pin(conn, pin.org_id)
        if not roles or current is None:
            return {}
        ids = {candidate.principal_id for role in roles for candidate in resolve_candidates(conn, pin.org_id, role)}
        cards = load_directory_entries(conn, pin.org_id, current.version, ids)
        return {principal_id: _card(cards[principal_id], ["task_candidate"]) for principal_id in sorted(cards)}


def _room_members(conn, org_id: str, conversation_id: str | None, requester_id: str) -> list[str]:
    """Spec 055 §6: thành viên khác requester của phòng chứa run (theo role của phòng ở Template hiện hành); hội thoại
    riêng → []. Chỉ là danh bạ để chọn người hỏi bằng `ask_member`; quyền kiểm lại lúc hỏi (`MemberQuestionPort`)."""
    from persistence.schema import conversations
    from task_services.rooms import ROOM_KIND, room_member_ids

    if conversation_id is None:
        return []
    row = conn.execute(select(conversations.c.kind, conversations.c.room_id).where(
        conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)).one_or_none()
    if row is None or row.kind != ROOM_KIND:
        return []
    return [member for member in room_member_ids(conn, org_id, row.room_id) if member != requester_id]


def _card(entry: DirectoryEntry, relations: list[str]) -> MemberCard:
    return MemberCard(
        principal_id=entry.principal_id, kind=entry.kind, display_name=entry.display_name,
        position=entry.position, responsibilities=entry.responsibilities,
        role_ids=list(entry.role_ids), reports_to=entry.reports_to,
        availability=entry.availability, relations=relations,
    )
