"""Context Builder cho org dùng Template: thêm profile member liên quan tới flow (Spec 009 §2).

Chỉ đưa vào context:

- requester (người khởi tạo run); hiện cũng là người duyệt (`persistence/approvals.py`, policy
  decisions: approval về người trực tiếp giao việc);
- agent mà agent hiện tại được phép giao việc (delegate trong snapshot đã pin);
- ứng viên người nhận của effect agent được bind (Spec 009 §4, §5): member khả dụng giữ
  `recipient_role` theo member hiện hành; agent chọn `recipient_ref` trong danh sách này.

Giới hạn requester ∩ agent: trường danh bạ (tên, vị trí, trách nhiệm, role, tuyến báo cáo, khả
dụng) mọi member của org đọc được nên cả requester lẫn agent đều thấy. Instructions/model/tools
của agent cần `agent.read`; `agent.read` không nằm trong execution scope nên không bao giờ vào
context của agent. Profile đọc theo Template version run đã pin, không theo version hiện hành.
"""

from sqlalchemy import Engine, select

from harness.runtime.effects import EffectCatalogPort
from harness.runtime.types import EffectOption, MemberCard, ModelContext
from persistence.schema import runs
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
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id).where(
                runs.c.run_id == context.run_id)).one_or_none()
            if run is None or run.org_id != pin.org_id:
                return context  # không suy đoán member khi run không thuộc org của snapshot
            relations: dict[str, list[str]] = {run.initiator_id: ["requester", "approver"]}
            for delegate in self._registry.get(context.agent_id).delegate_agent_ids:
                relations.setdefault(delegate, []).append("delegate")
            entries = load_directory_entries(conn, pin.org_id, pin.version, set(relations))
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
                    )
                    for spec in view.effects.values()
                ]
        members = [
            _card(entry, relations[entry.principal_id])
            for principal_id in relations
            if (entry := entries.get(principal_id)) is not None
        ]
        return context.model_copy(update={"members": members, "effects": effects})


def _card(entry: DirectoryEntry, relations: list[str]) -> MemberCard:
    return MemberCard(
        principal_id=entry.principal_id, kind=entry.kind, display_name=entry.display_name,
        position=entry.position, responsibilities=entry.responsibilities,
        role_ids=list(entry.role_ids), reports_to=entry.reports_to,
        availability=entry.availability, relations=relations,
    )
