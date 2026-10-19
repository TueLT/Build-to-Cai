"""Context Builder cho persistent memory (F16): nạp chỉ mục `/memories/MEMORY.md` một lần đầu run.

Cơ chế auto memory của Claude: đầu mỗi session, phần đầu của chỉ mục memory được đưa vào context; file
chi tiết model tự đọc on-demand bằng tool `memory`. Ở đây khối chỉ mục + protocol đi trong message của
yêu cầu (khóa `memory`, sau history — Spec 046 §7: chỉ mục theo requester và đổi khi agent ghi, nên không nằm
trong system instructions dùng chung), ổn định trong run, nên builder cache kết quả theo agent:
lần `decide` đầu của mỗi agent trong run đọc store, các lượt sau dùng lại byte đã đọc (model tự ghi giữa
run không đổi phần này; nó thấy kết quả lệnh và có thể view lại).

Agent không bind tool `memory` hoặc kho còn rỗng thì không có khối (loader trả rỗng) — protocol nằm kèm
chỉ mục nên kho rỗng không cần nhắc gì. Khối là dữ liệu + chỉ dẫn quy trình, không cấp quyền.
"""

from collections.abc import Callable

from harness.runtime.types import ModelContext

# (agent_id, scope_ref) → khối memory cho system instructions; rỗng khi agent không bind memory hoặc kho rỗng.
MemoryIndexFor = Callable[[str, str], str]


class MemoryContextModel:
    def __init__(self, model, index_for: MemoryIndexFor) -> None:
        self.model = model
        self._index_for = index_for
        self._cache: dict[str, str] = {}

    def decide(self, context: ModelContext):
        block = self._cache.get(context.agent_id)
        if block is None:
            block = self._index_for(context.agent_id, context.scope_ref) or ""
            self._cache[context.agent_id] = block
        if not block:
            return self.model.decide(context)
        return self.model.decide(context.model_copy(update={"memory_block": block}))
