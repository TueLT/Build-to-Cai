"""Context Builder cho org dùng Template: thêm profile member liên quan tới flow (Spec 009 §2).

Chỉ đưa vào context:

- requester (người khởi tạo run); hiện cũng là người duyệt (`persistence/approvals.py`, policy
  decisions: approval về người trực tiếp giao việc);
- agent mà agent hiện tại được phép giao việc (delegate trong snapshot đã pin).

Giới hạn requester ∩ agent: trường danh bạ (tên, vị trí, trách nhiệm, role, tuyến báo cáo, khả
dụng) mọi member của org đọc được nên cả requester lẫn agent đều thấy. Instructions/model/tools
của agent cần `agent.read`; `agent.read` không nằm trong execution scope nên không bao giờ vào
context của agent. Profile đọc theo Template version run đã pin, không theo version hiện hành.
"""

from sqlalchemy import Engine, select

from harness.runtime.types import MemberCard, ModelContext
from persistence.schema import runs
from template.repository import load_directory_entries


class MemberContextModel:
    def __init__(self, model, engine: Engine, registry) -> None:
        self.model = model
        self._engine = engine
        self._registry = registry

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
        members = [
            MemberCard(
                principal_id=entry.principal_id, kind=entry.kind, display_name=entry.display_name,
                position=entry.position, responsibilities=entry.responsibilities,
                role_ids=list(entry.role_ids), reports_to=entry.reports_to,
                availability=entry.availability, relations=relations[entry.principal_id],
            )
            for principal_id in relations
            if (entry := entries.get(principal_id)) is not None
        ]
        return context.model_copy(update={"members": members})
