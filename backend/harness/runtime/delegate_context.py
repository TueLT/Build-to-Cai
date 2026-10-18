"""Context Builder: danh sách agent được giao việc trong run (Spec 015 §2, Q15.1).

Chỉ gồm agent khai trong `delegates` của agent (snapshot đã pin) **và** được phép cho run này:
requester còn `agent.execute` trên agent đích (cùng kiểm tra khi ghi assignment,
`PlatformServices.narrow_child_scope`). Agent bị tắt (Spec 014) bị ẩn; bật lại thì hiện lại. Mô tả
lấy từ `responsibilities` của agent đích. Dữ liệu tham khảo, không cấp quyền: orchestrator vẫn kiểm
lại khi ghi assignment. Human task (người nhận là con người) nằm ở `members` (`task_candidate`).

Agent khai trong `delegates` mà requester thiếu `agent.execute` chỉ còn tên hiển thị trong `unavailable_delegates`, để
model nói rõ requester chưa có quyền thay vì khuyên requester tự hỏi agent đó (persona test 18/10).
"""

from collections.abc import Callable

from harness.runtime.types import DelegateOption, ModelContext


class DelegateContextModel:
    def __init__(self, model, registry, permits: Callable[[str, str], bool], *,
                 disabled: frozenset[str] = frozenset()) -> None:
        self.model = model
        self._registry = registry
        self._permits = permits
        self._disabled = frozenset(disabled)

    def decide(self, context: ModelContext):
        return self.model.decide(self.enrich(context))

    def enrich(self, context: ModelContext) -> ModelContext:
        agents = self._registry.agents()
        config = agents.get(context.agent_id)
        if config is None:
            return context
        options, unavailable = [], []
        for target in config.delegate_agent_ids:
            delegate = agents.get(target)
            if delegate is None or getattr(delegate, "disabled", False) or target in self._disabled:
                continue
            if not self._permits(context.run_id, target):
                unavailable.append(delegate.display_name or target)
                continue
            options.append(DelegateOption(agent_id=target, display_name=delegate.display_name,
                                          description=delegate.description))
        return context.model_copy(update={"delegates": options, "unavailable_delegates": unavailable})
