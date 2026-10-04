"""Memory của agent nhìn từ ngoài run (F16): route/FE xem, ghi đè, reset.

Mỗi agent có đúng một file memory (path hằng `/memories/MEMORY.md`, **tự tạo** — đọc lúc nào cũng có
file). Mỗi route một decision được audit qua `PlatformServices.authorize` với action riêng của memory:
`memory.read`/`memory.write` trên resource `agent:<agent_id>` (Template role khai; không có grant mặc
định nào — cả owner rule S2 cũng không tự cho xem memory của agent khác). Trong run, agent dùng tool
`memory` với quyền `source.read` sinh từ binding mặc định — hai đường khác nhau, không trộn.

Ghi của người là **ghi đè nguyên file** (tương đương lệnh `replace` toàn phần của tool): FE đọc nội
dung, sửa, gửi lại. Không sửa một phần từ API để tránh conflict với model đang ghi; "reset" là xóa rồi
tự tạo lại stub (bảng revisions giữ đầy đủ lịch sử).
"""
from governance.auth.actions import Action, ResourceType
from domain.canonical import content_digest
from memory.model import MEMORY_PATH, MemorySettings
from memory.service import MemoryService
from task_services.platform import NotFound, PlatformServices


class MemoryServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine
        self.settings = MemorySettings.from_env()
        self._service = MemoryService(self.settings)

    def view(self, caller: str, agent_id: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.MEMORY_READ, ResourceType.MEMORY, agent_id)
        row = self._service.read_memory(self.engine, context.org_id, agent_id)
        return {"agent_id": agent_id, "path": MEMORY_PATH, "revision": row["revision"],
                "size_bytes": row["size_bytes"], "updated_at": row["updated_at"],
                "limits": {"memory_path": MEMORY_PATH, "max_lines": self.settings.memory_max_lines,
                           "max_chars": self.settings.memory_max_chars}}

    def content(self, caller: str, agent_id: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.MEMORY_READ, ResourceType.MEMORY, agent_id)
        row = self._service.read_memory(self.engine, context.org_id, agent_id)
        return {"agent_id": agent_id, "path": MEMORY_PATH, "content": row["content"],
                "revision": row["revision"], "size_bytes": row["size_bytes"], "updated_at": row["updated_at"]}

    def write(self, caller: str, agent_id: str, content: str) -> dict:
        context = self.services.viewer(caller)
        # `memory.write` là action effect: evaluator bắt buộc payload_digest (header Idempotency-Key
        # không thay thế được — digest bám nội dung ghi để audit đối chiếu được).
        digest = content_digest({"operation": "agent_memory.write", "agent_id": agent_id,
                                 "content": content, "requester": caller})
        self.services.authorize(context, Action.MEMORY_WRITE, ResourceType.MEMORY, agent_id,
                                payload_digest=digest)
        try:
            revision = self._service.write_memory(self.engine, context.org_id, agent_id, content,
                                                  edited_by=context.initiator_user_id)
        except ValueError as exc:
            raise NotFound(str(exc)) from exc
        row = self._service.read_memory(self.engine, context.org_id, agent_id)
        return {"agent_id": agent_id, "path": MEMORY_PATH, "content": content,
                "revision": revision, "size_bytes": row["size_bytes"], "updated_at": row["updated_at"]}

    def reset(self, caller: str, agent_id: str) -> dict:
        context = self.services.viewer(caller)
        digest = content_digest({"operation": "agent_memory.reset", "agent_id": agent_id,
                                 "requester": caller})
        self.services.authorize(context, Action.MEMORY_WRITE, ResourceType.MEMORY, agent_id,
                                payload_digest=digest)
        revision = self._service.reset_memory(self.engine, context.org_id, agent_id,
                                              edited_by=context.initiator_user_id)
        return {"agent_id": agent_id, "path": MEMORY_PATH, "revision": revision}
