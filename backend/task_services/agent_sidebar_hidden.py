"""Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4): người dùng gọn nhóm "Agent & cuộc trò chuyện" mà không mất agent.

- Đọc/ghi danh sách của chính mình qua owner rule S2 (`preference.read`/`preference.write` trên resource = principal của
  mình), như agent ghim (Spec 040) — route nào cũng có một decision được audit.
- Ẩn chỉ đổi cách hiện ở thanh bên của chính người đó: không đổi quyền, không ảnh hưởng người khác. Ẩn agent không dùng
  được nữa vô hại nên không kiểm `agent.execute`; giao diện chỉ hiện agent có trong danh bạ.
- Tối đa `MAX_HIDDEN` agent, không trùng; lưu đè cả danh sách. Lưu đè vốn idempotent nên không cần bảng replay.
"""
from api.schemas.configuration import MAX_HIDDEN_AGENTS
from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from persistence.agent_sidebar_hidden import hidden_agent_ids, replace_hidden
from task_services.platform import PlatformServices


class AgentSidebarHiddenServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def get(self, caller: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.PREFERENCE_READ, ResourceType.PREFERENCE, context.initiator_user_id)
        with self.engine.connect() as conn:
            agent_ids = hidden_agent_ids(conn, context.org_id, context.initiator_user_id)
        return {"agent_ids": agent_ids, "max_hidden": MAX_HIDDEN_AGENTS}

    def save(self, caller: str, agent_ids: list[str]) -> dict:
        """Lưu đè danh sách ẩn (đã qua validate schema: tối đa MAX_HIDDEN_AGENTS, không trùng)."""
        context = self.services.viewer(caller)
        digest = content_digest({"operation": "agent_sidebar_hidden.replace", "agent_ids": agent_ids, "requester": caller})
        self.services.authorize(context, Action.PREFERENCE_WRITE, ResourceType.PREFERENCE, context.initiator_user_id,
                                payload_digest=digest)
        with self.engine.begin() as conn:
            replace_hidden(conn, context.org_id, context.initiator_user_id, agent_ids)
            stored = hidden_agent_ids(conn, context.org_id, context.initiator_user_id)
        return {"agent_ids": stored, "max_hidden": MAX_HIDDEN_AGENTS}
