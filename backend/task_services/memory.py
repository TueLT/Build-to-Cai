"""Memory của agent nhìn từ ngoài run (F16): route/FE list, đọc, ghi đè, xóa.

Mỗi route một decision được audit qua `PlatformServices.authorize` với action riêng của memory:
`memory.read`/`memory.write` trên resource `agent:<agent_id>` (Template role khai; không có grant mặc định
nào — cả owner rule S2 cũng không tự cho xem memory của agent khác). Trong run, agent dùng tool `memory`
với quyền `source.read` sinh từ binding — hai đường khác nhau, không trộn.

Spec 063 §3 (C6): hai kho. Kho chung `/memories/shared/…` như trên (`memory.read`/`memory.write`). Kho riêng
`/memories/user/…` của **chính người xem** với agent đó: cần `agent.execute` trên agent (người dùng agent), không cần
`memory.*`; không ai (kể cả admin) xem/sửa được kho riêng của người khác — API chỉ nhận owner = người gọi.

Ghi của người là **ghi đè nguyên file** (tương đương lệnh `create` của tool): FE đọc nội dung, sửa, gửi
lại. Không sửa một phần từ API để tránh conflict với model đang ghi; version hiện chưa dùng optimistic
lock (bảng revisions giữ đầy đủ lịch sử).
"""
from governance.auth.actions import Action, ResourceType
from domain.canonical import content_digest
from memory.model import INDEX_PATH, USER_ROOT, MemorySettings
from memory.service import MemoryService
from task_services.platform import Denied, NotFound, PlatformServices


def _is_user_path(path: str) -> bool:
    path = (path or "").strip()
    return path == USER_ROOT or path.startswith(f"{USER_ROOT}/")


class MemoryServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine
        self.settings = MemorySettings.from_env()
        self._service = MemoryService(self.settings)

    def _authorize(self, context, agent_id: str, path: str, *, write: bool, digest: str | None = None) -> None:
        """Kho riêng của chính người gọi: `agent.execute` trên agent; kho chung: `memory.read`/`memory.write`."""
        if _is_user_path(path):
            self.services.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id)
        elif write:
            self.services.authorize(context, Action.MEMORY_WRITE, ResourceType.MEMORY, agent_id, payload_digest=digest)
        else:
            self.services.authorize(context, Action.MEMORY_READ, ResourceType.MEMORY, agent_id)

    def list(self, caller: str, agent_id: str) -> dict:
        """File kho chung (khi có `memory.read`) + file kho riêng của chính người gọi (khi dùng được agent)."""
        context = self.services.viewer(caller)
        items, denied, allowed = [], None, False
        for path, owner in (("/memories/shared", ""), (USER_ROOT, caller)):
            try:
                self._authorize(context, agent_id, path, write=False)
            except Denied as exc:
                denied = denied or exc
                continue
            allowed = True
            items += self._service.list_files(self.engine, context.org_id, agent_id, owner)
        if not allowed and denied is not None:
            raise denied
        return {"agent_id": agent_id,
                "items": [{"path": item["path"], "revision": item["revision"],
                           "size_bytes": item["size_bytes"], "updated_at": item["updated_at"]}
                          for item in sorted(items, key=lambda item: item["path"])],
                "limits": {"index_path": INDEX_PATH, "max_lines": self.settings.index_max_lines,
                           "max_chars": self.settings.index_max_chars}}

    def content(self, caller: str, agent_id: str, path: str) -> dict:
        context = self.services.viewer(caller)
        self._authorize(context, agent_id, path, write=False)
        row = self._service.read_file(self.engine, context.org_id, agent_id, path, principal_id=caller)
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
        self._authorize(context, agent_id, path, write=True, digest=digest)
        try:
            revision = self._service.write_file(self.engine, context.org_id, agent_id, path, content,
                                                edited_by=context.initiator_user_id, principal_id=caller)
        except ValueError as exc:
            raise NotFound(str(exc)) from exc
        row = self._service.read_file(self.engine, context.org_id, agent_id, path, principal_id=caller)
        return {"agent_id": agent_id, "path": path, "content": content,
                "revision": revision, "size_bytes": row["size_bytes"] if row else len(content.encode()),
                "updated_at": row["updated_at"] if row else None}

    def delete(self, caller: str, agent_id: str, path: str) -> dict:
        context = self.services.viewer(caller)
        digest = content_digest({"operation": "agent_memory.delete", "agent_id": agent_id, "path": path,
                                 "requester": caller})
        self._authorize(context, agent_id, path, write=True, digest=digest)
        try:
            deleted = self._service.delete_file(self.engine, context.org_id, agent_id, path,
                                                edited_by=context.initiator_user_id, principal_id=caller)
        except ValueError as exc:
            raise NotFound(str(exc)) from exc
        if not deleted:
            raise NotFound("file memory không tồn tại hoặc path sai hình dạng")
        return {"agent_id": agent_id, "deleted": deleted}
