"""Catalog chỉ mô tả capability đã có; không cấp quyền dữ liệu/tool.

Tool built-in của runtime khai ở `agents.tool_catalog` (tên theo quy ước Spec 063: `metrics_query`, `knowledge_search`,
`knowledge_read`, `sandbox_run`, `files_list`/`files_read`/`files_save`, `memory`, `calendar_find_free_slots`,
`template_request_change`, `plan_update`); Template chỉ binding tới chúng (`tools.yaml`). Skill (F17) là hướng dẫn quy
trình khai trong `skills/` của Template, không phải tool và không cấp quyền (Spec 009 §1).
"""

from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS

# Dẫn xuất từ định nghĩa chuẩn (một nguồn sự thật, ADR 011); `template.model.ToolId` dùng tuple này.
TOOL_IDS = tuple(sorted(BUILTIN_TOOL_DEFINITIONS))
# Built-in mà lời gọi là hành động điều khiển của graph (function riêng của protocol native, outcome riêng của protocol
# decision), không qua `tool_request`: `plan_update` (Spec 062 sửa đổi 10/10/2026; tool id = tên function, Spec 063;
# outcome `plan_proposal`).
# Spec 063 §3 (C4): `routine_create`/`routine_update`/`routine_delete` là đề xuất effect của platform (requester duyệt).
# Spec 065 §6: `template_update` cũng vậy (luôn người duyệt).
CONTROL_TOOL_IDS = frozenset({"plan_update", "routine_create", "routine_update", "routine_delete", "template_update"})


def effective_tools(agent) -> tuple[str, ...]:
    # AgentConfig không khai tool_ids (chỉ khi dựng tay trong test): không có tool nào (fail closed).
    return agent.tool_ids if agent.tool_ids is not None else ()
