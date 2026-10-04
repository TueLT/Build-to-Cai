"""Context Builder cho persistent memory (F16): nạp memory của agent một lần đầu run.

Mỗi agent có một file memory duy nhất (tự tạo khi lần đầu cần — `MemoryService.ensure_memory`); đầu
mỗi run, phần đầu của nó (trần theo `MemorySettings`) được đưa vào context. Khối nội dung + protocol
render vào **system instructions** (ổn định trong run — prefix prompt cache, Spec 046), nên builder
cache kết quả theo agent: lần `decide` đầu của mỗi agent trong run đọc store, các lượt sau dùng lại
byte đã đọc (model tự ghi giữa run không đổi phần này; nó thấy kết quả lệnh và có thể view lại).

Scope không trỏ tới run nào → không có khối. Khối là dữ liệu + chỉ dẫn quy trình, không cấp quyền.
"""

from collections.abc import Callable

from harness.runtime.types import ModelContext

# (agent_id, scope_ref) → khối memory cho system instructions; rỗng khi scope không hợp lệ.
MemoryBlockFor = Callable[[str, str], str]


class MemoryContextModel:
    def __init__(self, model, block_for: MemoryBlockFor) -> None:
        self.model = model
        self._block_for = block_for
        self._cache: dict[str, str] = {}

    def decide(self, context: ModelContext):
        block = self._cache.get(context.agent_id)
        if block is None:
            block = self._block_for(context.agent_id, context.scope_ref) or ""
            self._cache[context.agent_id] = block
        if not block:
            return self.model.decide(context)
        return self.model.decide(context.model_copy(update={"memory_block": block}))
