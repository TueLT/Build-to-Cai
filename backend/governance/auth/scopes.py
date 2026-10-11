"""Dẫn xuất execution scope từ policy (đề xuất để review).

Spec 005 §2 yêu cầu scope của run và child scope bằng hoặc hẹp hơn parent, nhưng chưa quy định
cách chọn entry. Ở đây scope được vật chất hóa đúng nguyên tắc `requester ∩ agent`:

- Scope gốc: cặp (action, resource) mà **cả** requester và agent đều có grant.
- Scope con: giao của scope cha với grant của agent con, nên không bao giờ rộng hơn cha.

Dẫn xuất không thay enforcement: evaluator vẫn kiểm lại requester, agent và scope tại thời điểm
dùng, và quyền có thể đã bị thu hồi sau khi scope được ghi.
"""

from collections.abc import Iterable

from governance.auth.actions import ACTION_REGISTRY, Action
from governance.auth.context import ExecutionScope, ScopeEntry
from governance.auth.policy import PolicyDocument

# Action mà agent thực thi trong run; conversation/approval do human dùng qua API.
DELEGABLE_ACTIONS: frozenset[Action] = frozenset(
    {
        Action.SOURCE_READ,
        Action.KNOWLEDGE_RETRIEVE,
        Action.TASK_READ,
        Action.TASK_CREATE,
        Action.NOTIFICATION_CREATE,
        Action.REPORT_PUBLISH,
        Action.AGENT_EXECUTE,
        Action.TOOL_EXECUTE,
        # Spec 058 §8: agent gửi yêu cầu sửa Template thay requester (built-in `template_request_change`).
        Action.TEMPLATE_PROPOSE,
    }
)


def _grant_pairs(policy: PolicyDocument, principal_type: str, principal_id: str) -> set[tuple[Action, str, str]]:
    return {
        (grant.action, grant.resource_type.value, grant.resource_id)
        for grant in policy.grants
        if grant.principal_type == principal_type
        and grant.principal_id == principal_id
        and grant.action in DELEGABLE_ACTIONS
    }


def derive_scope_entries(policy: PolicyDocument, *, requester_id: str, agent_id: str) -> list[ScopeEntry]:
    """Entry mà cả requester và agent đều được cấp."""
    shared = _grant_pairs(policy, "user", requester_id) & _grant_pairs(policy, "agent", agent_id)
    return _to_entries(shared)


def narrow_scope_entries(parent: ExecutionScope, policy: PolicyDocument, *, agent_id: str) -> list[ScopeEntry]:
    """Scope con: giao scope cha với grant của agent con; không thêm quyền mới."""
    agent_pairs = _grant_pairs(policy, "agent", agent_id)
    shared = {
        (entry.action, entry.resource_type.value, entry.resource_id)
        for entry in parent.entries
        if (entry.action, entry.resource_type.value, entry.resource_id) in agent_pairs
    }
    return _to_entries(shared)


def _to_entries(pairs: Iterable[tuple[Action, str, str]]) -> list[ScopeEntry]:
    return sorted(
        (
            ScopeEntry(action=action, resource_type=resource_type, resource_id=resource_id)
            for action, resource_type, resource_id in pairs
            if ACTION_REGISTRY[action].resource_type.value == resource_type
        ),
        key=lambda entry: (entry.action.value, entry.resource_type.value, entry.resource_id),
    )
