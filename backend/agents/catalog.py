"""Catalog chỉ mô tả capability đã có; không cấp quyền dữ liệu/tool.

Tool built-in của runtime là `read_metrics`, `retrieve_evidence`, `code_sandbox` (Spec 024) và `read_file`
(Spec 026); Template chỉ binding tới chúng (`tools.yaml`). Skill (F17) là hướng dẫn quy trình khai trong `skills/` của Template, không
phải tool và không cấp quyền (Spec 009 §1).
"""

from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS

# Dẫn xuất từ định nghĩa chuẩn (một nguồn sự thật, ADR 011); `template.model.ToolId` dùng tuple này.
TOOL_IDS = tuple(sorted(BUILTIN_TOOL_DEFINITIONS))


def effective_tools(agent) -> tuple[str, ...]:
    # AgentConfig không khai tool_ids (chỉ khi dựng tay trong test): không có tool nào (fail closed).
    return agent.tool_ids if agent.tool_ids is not None else ()
