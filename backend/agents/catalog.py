"""Catalog chỉ mô tả capability đã có; không cấp quyền dữ liệu/tool.

Tool built-in của runtime là `read_metrics` và `retrieve_evidence`; Template chỉ binding tới
chúng (`tools.yaml`). Skill (F17) là hướng dẫn quy trình khai trong `skills/` của Template, không
phải tool và không cấp quyền (Spec 009 §1).
"""

TOOL_IDS = ("read_metrics", "retrieve_evidence")


def effective_tools(agent) -> tuple[str, ...]:
    if agent.tool_ids is not None:
        return agent.tool_ids
    # AgentConfig không khai tool_ids (dựng tay trong test): leaf specialist có hai port.
    return TOOL_IDS if agent.delegation_role == "specialist" and not agent.supervisor_agent_id else ()
