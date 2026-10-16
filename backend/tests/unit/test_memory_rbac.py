"""RBAC của memory (F16): nhánh cho phép của `memory.read`/`memory.write` qua policy thật của `_sample`.

Route-coverage chỉ khẳng định 403 cho member không role; file này chốt chiều ngược lại — grant đúng
role thì được, sai agent hoặc thiếu grant thì denied (deny-by-default, không có quy tắc ngầm). Không cần
database: evaluator chạy trên policy dựng từ Template mẫu + people file local.
"""

from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from governance.auth.evaluator import PolicyEvaluator
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.policy import Member, build_template_policy
from template.people import bind_people, load_people_file
from tests.unit.test_template_loader import PEOPLE, TEMPLATES

ORG = "org-sample"
ORCH = "sample-orchestrator"
ANALYST = "stock-analyst"
ADMIN, MANAGER, NO_ROLE = "user-sample-admin", "user-sample-manager", "user-sample-no-role"


class _NoScopes:
    def resolve_scope(self, org_id, scope_ref):
        return None


def _evaluator() -> PolicyEvaluator:
    template = load_template_dir(TEMPLATES / "_sample")
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    policy = build_template_policy(template, template_digest=template_digest(template), members=members)
    return PolicyEvaluator(policy, _NoScopes())


def _authorize(evaluator: PolicyEvaluator, user: str, action: Action, agent_id: str,
               payload_digest: str | None = None) -> Authorization:
    context = ExecutionContext(context_id="ctx", org_id=ORG, initiator_user_id=user)
    resource = ResourceRef(org_id=ORG, resource_type=ResourceType.MEMORY, resource_id=agent_id)
    return evaluator.authorize(context, action, resource, payload_digest=payload_digest).authorization


DIGEST = "a" * 64


def test_admin_reads_and_writes_memory_of_bound_agent():
    evaluator = _evaluator()
    assert _authorize(evaluator, ADMIN, Action.MEMORY_READ, ORCH) is Authorization.ALLOW
    assert _authorize(evaluator, ADMIN, Action.MEMORY_WRITE, ORCH, payload_digest=DIGEST) is Authorization.ALLOW


def test_manager_has_the_grants_declared_for_the_role():
    evaluator = _evaluator()
    # ops-manager được khai cả đọc lẫn ghi trên sample-orchestrator (người chat với agent).
    assert _authorize(evaluator, MANAGER, Action.MEMORY_READ, ORCH) is Authorization.ALLOW
    assert _authorize(evaluator, MANAGER, Action.MEMORY_WRITE, ORCH, payload_digest=DIGEST) is Authorization.ALLOW


def test_write_is_an_effect_action_and_requires_payload_digest():
    evaluator = _evaluator()
    # Grant đúng mà thiếu digest (route gọi sai) vẫn bị deny — contract chống replay của action effect.
    assert _authorize(evaluator, ADMIN, Action.MEMORY_WRITE, ORCH) is Authorization.DENY


def test_no_role_member_is_denied_both_actions():
    evaluator = _evaluator()
    assert _authorize(evaluator, NO_ROLE, Action.MEMORY_READ, ORCH) is Authorization.DENY
    assert _authorize(evaluator, NO_ROLE, Action.MEMORY_WRITE, ORCH, payload_digest=DIGEST) is Authorization.DENY


def test_grant_is_per_agent_and_write_does_not_leak_across_agents():
    evaluator = _evaluator()
    # ops-manager chỉ được khai grant trên sample-orchestrator: agent khác của cùng org thì denied dù action khớp.
    assert _authorize(evaluator, MANAGER, Action.MEMORY_READ, ANALYST) is Authorization.DENY
    assert _authorize(evaluator, MANAGER, Action.MEMORY_WRITE, ANALYST, payload_digest=DIGEST) is Authorization.DENY


def test_admin_demo_account_has_memory_of_every_agent():
    evaluator = _evaluator()
    # Quyết định demo (Spec 056): org-admin được memory.read/write trên mọi agent để thử mọi màn hình;
    # role khác vẫn hẹp theo khai báo của Template.
    assert _authorize(evaluator, ADMIN, Action.MEMORY_READ, ANALYST) is Authorization.ALLOW
    assert _authorize(evaluator, ADMIN, Action.MEMORY_WRITE, ANALYST, payload_digest=DIGEST) is Authorization.ALLOW


def test_memory_actions_are_read_and_effect_kinds():
    # Đúng phân loại khung policy: đọc cho route xem, ghi là effect cho route sửa/xóa.
    registry = __import__("governance.auth.actions", fromlist=["ACTION_REGISTRY"]).ACTION_REGISTRY
    assert registry[Action.MEMORY_READ].kind.value == "read"
    assert registry[Action.MEMORY_WRITE].kind.value == "effect"
