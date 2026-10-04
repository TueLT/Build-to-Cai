"""Memory của agent nhìn từ ngoài run (F16): route/FE list, đọc, ghi đè, xóa.

Mỗi route một decision được audit qua `PlatformServices.authorize` với action riêng của memory:
`memory.read`/`memory.write` trên resource `agent:<agent_id>` (Template role khai; không có grant mặc định
nào — cả owner rule S2 cũng không tự cho xem memory của agent khác). Trong run, agent dùng tool `memory`
với quyền `source.read` sinh từ binding — hai đường khác nhau, không trộn.

Ghi của người là **ghi đè nguyên file** (tương đương lệnh `create` của tool): FE đọc nội dung, sửa, gửi
lại. Không sửa một phần từ API để tránh conflict với model đang ghi; version hiện chưa dùng optimistic
lock (bảng revisions giữ đầy đủ lịch sử).
"""
from governance.auth.actions import Action, ResourceType
from domain.canonical import content_digest
from memory.model import INDEX_PATH, MemorySettings
from memory.service import MemoryService
from task_services.platform import NotFound, PlatformServices


class MemoryServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine
        self.settings = MemorySettings.from_env()
        self._service = MemoryService(self.settings)

    def list(self, caller: str, agent_id: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.MEMORY_READ, ResourceType.MEMORY, agent_id)
        items = self._service.list_files(self.engine, context.org_id, agent_id)
        return {"agent_id": agent_id,
                "items": [{"path": item["path"], "revision": item["revision"],
                           "size_bytes": item["size_bytes"], "updated_at": item["updated_at"]}
                          for item in items],
                "limits": {"index_path": INDEX_PATH, "max_lines": self.settings.index_max_lines,
                           "max_chars": self.settings.index_max_chars}}

    def content(self, caller: str, agent_id: str, path: str) -> dict:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.MEMORY_READ, ResourceType.MEMORY, agent_id)
        row = self._service.read_file(self.engine, context.org_id, agent_id, path)
        if row is None:
            raise NotFound("file memory không tồn tại hoặc path sai hình dạng")
        return {"agent_id": agent_id, "path": row["path"], "content": row["content"],
                "revision": row["revision"], "size_bytes": row["size_bytes"], "updated_at": row["updated_at"]}

    def write(self, caller: str, agent_id: str, path: str, content: str) -> dict:
        context = self.services.viewer(caller)
        # `memory.write` là action effect: evaluator bắt buộc payload_digest (header Idempotency-Key
        # không thay thế được — digest bám nội dung ghi để audit đối chiếu được).
        digest = content_digest({"operation": "agent_memory.write", "agent_id": agent_id, "path": path,
                                 "content": content, "requester": caller})
        self.services.authorize(context, Action.MEMORY_WRITE, ResourceType.MEMORY, agent_id,
                                payload_digest=digest)
        try:
            revision = self._service.write_file(self.engine, context.org_id, agent_id, path, content,
                                                edited_by=context.initiator_user_id)
        except ValueError as exc:
            raise NotFound(str(exc)) from exc
        row = self._service.read_file(self.engine, context.org_id, agent_id, path)
        return {"agent_id": agent_id, "path": path, "content": content,
                "revision": revision, "size_bytes": row["size_bytes"] if row else len(content.encode()),
                "updated_at": row["updated_at"] if row else None}

    def delete(self, caller: str, agent_id: str, path: str) -> dict:
        context = self.services.viewer(caller)
        digest = content_digest({"operation": "agent_memory.delete", "agent_id": agent_id, "path": path,
                                 "requester": caller})
        self.services.authorize(context, Action.MEMORY_WRITE, ResourceType.MEMORY, agent_id,
                                payload_digest=digest)
        try:
            deleted = self._service.delete_file(self.engine, context.org_id, agent_id, path,
                                                edited_by=context.initiator_user_id)
        except ValueError as exc:
            raise NotFound(str(exc)) from exc
        if not deleted:
            raise NotFound("file memory không tồn tại hoặc path sai hình dạng")
        return {"agent_id": agent_id, "deleted": deleted}
