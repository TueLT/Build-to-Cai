"""Catalog chỉ mô tả capability đã có; không cấp quyền dữ liệu/tool.

Tool built-in của runtime là `read_metrics`, `retrieve_evidence`, `code_sandbox` (Spec 024), `read_file`
(Spec 026) và `memory` (F16 — binding mặc định của mọi agent, Template không cần khai); các tool còn lại
Template binding tới qua `tools.yaml`. Skill (F17) là hướng dẫn quy trình khai trong `skills/` của
Template, không phải tool và không cấp quyền (Spec 009 §1).
"""

from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS

# Dẫn xuất từ định nghĩa chuẩn (một nguồn sự thật, ADR 011); `template.model.ToolId` dùng tuple này.
TOOL_IDS = tuple(sorted(BUILTIN_TOOL_DEFINITIONS))


def effective_tools(agent) -> tuple[str, ...]:
    """Tool hiệu lực của agent: binding của Template + `memory` (binding mặc định của platform, F16).

    Memory là kho riêng của chính agent (một file/agent, tự tạo, không đụng dữ liệu org) nên platform
    gắn mặc định cho mọi agent — Template không cần khai `tools: [memory]`; khai thừa vẫn hợp lệ.
    AgentConfig không khai tool_ids (chỉ khi dựng tay trong test): chỉ có `memory`, không có tool nào
    khác (fail closed với phần còn lại).
    """
    tools = agent.tool_ids if agent.tool_ids is not None else ()
    if "memory" in tools:
        return tools
    return (*tools, "memory")
