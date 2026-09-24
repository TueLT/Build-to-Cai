"""Luật giao việc cho con người (Spec 009 §3 bước 2; S5).

Hàm thuần trên dữ liệu đã resolve; adapter (`task_services.human_tasks`) đọc Template version run
đã pin (interaction rule) và member hiện hành (role, tuyến báo cáo, khả dụng).

- Agent chỉ giao việc cho người khi có interaction rule `agent:<agent> → role:<role>` mà người
  nhận đang giữ role đó (fail closed: không có rule là không được giao).
- Người nhận phải khả dụng.
- Cần duyệt trước khi tạo task khi rule khai `requires_approval: true` **hoặc** người nhận nằm
  ngoài chuỗi của requester (S5): không phải requester và không nằm dưới requester trong tuyến
  báo cáo (`reports_to`).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from template.model import InteractionRule


@dataclass(frozen=True)
class InteractionDecision:
    allowed: bool
    requires_approval: bool = False
    reason: str = ""
    rule_id: str | None = None


def matching_rule(rules: Iterable[InteractionRule], *, agent_id: str,
                  target_role_ids: Iterable[str]) -> InteractionRule | None:
    """Rule đầu tiên cho phép agent giao việc cho một role mà người nhận đang giữ."""
    assignees = {f"role:{role_id}" for role_id in target_role_ids}
    return next((rule for rule in rules if rule.assigner == f"agent:{agent_id}" and rule.assignee in assignees), None)


def in_requester_chain(requester_id: str, target_id: str, reports_to: Mapping[str, str | None]) -> bool:
    """True khi người nhận là requester hoặc nằm dưới requester trong tuyến báo cáo."""
    current: str | None = target_id
    seen: set[str] = set()
    while current is not None and current not in seen:
        if current == requester_id:
            return True
        seen.add(current)
        current = reports_to.get(current)
    return False


def decide_human_assignment(
    rules: Iterable[InteractionRule],
    *,
    agent_id: str,
    requester_id: str,
    target_id: str,
    target_role_ids: Iterable[str],
    target_available: bool,
    reports_to: Mapping[str, str | None],
) -> InteractionDecision:
    rule = matching_rule(rules, agent_id=agent_id, target_role_ids=target_role_ids)
    if rule is None:
        return InteractionDecision(allowed=False, reason="no_interaction_rule")
    if not target_available:
        return InteractionDecision(allowed=False, reason="assignee_unavailable", rule_id=rule.rule_id)
    outside = not in_requester_chain(requester_id, target_id, reports_to)
    if outside:
        return InteractionDecision(allowed=True, requires_approval=True, reason="outside_requester_chain",
                                   rule_id=rule.rule_id)
    if rule.requires_approval:
        return InteractionDecision(allowed=True, requires_approval=True, reason="interaction_rule",
                                   rule_id=rule.rule_id)
    return InteractionDecision(allowed=True, rule_id=rule.rule_id)
