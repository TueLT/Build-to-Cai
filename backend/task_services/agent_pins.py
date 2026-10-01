"""Agent ghim của người dùng (Spec 040): chọn nhanh agent đích khi mở hội thoại mới.

- Đọc/ghi danh sách của chính mình qua owner rule S2 (`preference.read`/`preference.write` trên resource = principal của
  mình; Template không khai action này) — route nào cũng có một decision được audit.
- Chỉ ghim được agent người dùng dùng được: mỗi agent khi lưu phải qua `agent.execute` (cùng quyền với mở hội thoại);
  thiếu một agent là 403, không lưu gì.
- Đọc: agent không còn `agent.execute` (đổi role, agent bị tắt/gỡ khỏi Template) bị bỏ khỏi danh sách và xóa khỏi DB
  (Project Lead: "bỏ khỏi pin").
- Tối đa `MAX_PINS` agent, không trùng; lưu đè cả danh sách theo thứ tự gửi lên. Lưu đè vốn idempotent nên không cần
  bảng replay: gửi lại cùng Idempotency-Key và cùng danh sách cho cùng kết quả.
"""
from api.schemas.configuration import MAX_AGENT_PINS
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.agent_pins import pinned_agent_ids, replace_pins
from task_services.platform import Denied, PlatformServices

MAX_PINS = MAX_AGENT_PINS


class AgentPinServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def _view(self, agent_ids: list[str]) -> dict:
        return {"agent_ids": agent_ids, "max_pins": MAX_PINS}

    def _can_execute(self, context, agent_id: str) -> bool:
        try:
            # approval_handled: ghim chỉ cần quyền dùng agent; approval rule (nếu có) áp lúc chạy, không lúc ghim.
            self.services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id, approval_handled=True)
        except Denied:
            return False
        return True

    def get(self, caller: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.PREFERENCE_READ, ResourceType.PREFERENCE, context.initiator_user_id)
        with self.engine.connect() as conn:
            stored = pinned_agent_ids(conn, context.org_id, context.initiator_user_id)
        kept = [agent_id for agent_id in stored if self._can_execute(context, agent_id)]
        if kept != stored:
            with self.engine.begin() as conn:
                replace_pins(conn, context.org_id, context.initiator_user_id, kept)
        return self._view(kept)

    def save(self, caller: str, agent_ids: list[str]) -> dict:
        """Lưu đè danh sách ghim (đã qua validate schema: tối đa MAX_PINS, không trùng)."""
        context = self.services.viewer(caller)
        digest = content_digest({"operation": "agent_pins.replace", "agent_ids": agent_ids, "requester": caller})
        self.services.authorize(context, Action.PREFERENCE_WRITE, ResourceType.PREFERENCE, context.initiator_user_id,
                                payload_digest=digest)
        for agent_id in agent_ids:
            self.services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id, approval_handled=True)
        with self.engine.begin() as conn:
            replace_pins(conn, context.org_id, context.initiator_user_id, agent_ids)
        return self._view(agent_ids)
