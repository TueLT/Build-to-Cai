"""Context Builder cho tool connector (Spec 012 §4.1): tool definition từ manifest đã pin.

Thêm vào context tool connector mà agent được bind trong Template version run đã pin **và** quyền
hiện hành cho gọi, kèm `inputSchema` đã pin. Dữ liệu tham khảo cho model chọn `tool_call`; gate vẫn
kiểm lại quyền, args và drift lúc gọi.
"""

from collections.abc import Callable

from harness.runtime.types import ModelContext, ToolOption

ToolOptions = Callable[[str, str], list[ToolOption]]  # (agent_id, scope_ref) → tool


class ToolContextModel:
    def __init__(self, model, options: ToolOptions) -> None:
        self.model = model
        self._options = options

    def decide(self, context: ModelContext):
        tools = self._options(context.agent_id, context.scope_ref)
        return self.model.decide(context.model_copy(update={"tools": tools}) if tools else context)
