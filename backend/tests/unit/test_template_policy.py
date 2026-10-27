"""Policy sinh từ Template (Spec 009 §4, S2, S8) chạy qua evaluator thuần không đổi.

Dữ liệu là hai Template test `_sample`/`_sample_b` và people file demo tổng hợp.
"""

from pathlib import Path

import pytest

from agents.registry import AgentConfig
from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry, TemplatePin
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext, ExecutionScope, ResourceRef
from governance.auth.decision import ReasonCode
from governance.auth.evaluator import PolicyEvaluator
from governance.auth.owner import OWNER_ACTIONS
from governance.auth.scopes import derive_scope_entries, narrow_scope_entries
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from template.policy import Member, TemplatePolicyDocument, access_gaps, build_template_policy
from template.runtime import TemplateAgentRegistry
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
PEOPLE = FIXTURE_PEOPLE
MODELS = REPO / "configs" / "models.json"
DIGEST = "sha256:test-payload"

MANAGER, DIRECTOR, ADMIN = "user-sample-manager", "user-sample-director", "user-sample-admin"
REVIEWER_1, REVIEWER_2, NO_ROLE = "user-sample-reviewer-1", "user-sample-reviewer-2", "user-sample-no-role"
ORCH, ANALYST, READER = "sample-orchestrator", "stock-analyst", "policy-reader"


def _loaded(name):
    template = load_template_dir(FIXTURE_TEMPLATES / name)
    profiles = bind_people(load_people_file(PEOPLE), template)
    members = [Member(p.principal_id, p.kind, p.role_ids, p.supervisor_principal_id) for p in profiles]
    return template, members


def _policy(name="_sample", members=None):
    template, loaded = _loaded(name)
    return build_template_policy(template, template_digest=template_digest(template), members=members or loaded)


class _Scopes:
    def __init__(self, *scopes):
        self._scopes = {scope.scope_ref: scope for scope in scopes}

    def resolve_scope(self, org_id, scope_ref):
        return self._scopes.get(scope_ref)


def _viewer(user, org="org-sample"):
    return ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=user)


def _ref(resource_type, resource_id, org="org-sample"):
    return ResourceRef(org_id=org, resource_type=resource_type, resource_id=resource_id)


def _allows(policy, context, action, resource_type, resource_id, *, scopes=_Scopes(), digest=None):
    decision = PolicyEvaluator(policy, scopes).authorize(context, action, _ref(resource_type, resource_id, policy.org_id), digest)
    return decision


def _has(policy, principal, action, resource_id):
    return any(g.principal_id == principal and g.action is action and g.resource_id == resource_id for g in policy.grants)


def test_role_permissions_expand_to_each_member_holding_the_role():
    policy = _policy()
    # role:reviewer → cả hai người giữ role, kể cả người đang unavailable (availability chỉ dùng cho routing).
    for reviewer in (REVIEWER_1, REVIEWER_2):
        assert _has(policy, MANAGER, Action.TASK_CREATE, reviewer)
        assert _has(policy, MANAGER, Action.NOTIFICATION_CREATE, reviewer)
        # `self` → chính principal.
        assert _has(policy, reviewer, Action.TASK_READ, reviewer)
    assert not _has(policy, REVIEWER_1, Action.TASK_READ, REVIEWER_2)
    assert _has(policy, MANAGER, Action.SOURCE_READ, "metrics_query")
    assert _has(policy, MANAGER, Action.KNOWLEDGE_RETRIEVE, "stock-policy")
    assert _has(policy, DIRECTOR, Action.AGENT_READ, ORCH)
    assert not any(g.principal_id == NO_ROLE and not g.grant_id.startswith("platform:owner") for g in policy.grants)
    assert isinstance(policy, TemplatePolicyDocument)


def test_person_without_role_is_denied_but_role_member_allowed():
    policy = _policy()
    assert _allows(policy, _viewer(MANAGER), Action.AGENT_EXECUTE, ResourceType.AGENT, ORCH).allowed
    denied = _allows(policy, _viewer(NO_ROLE), Action.AGENT_EXECUTE, ResourceType.AGENT, ORCH)
    assert not denied.allowed and denied.reason_code is ReasonCode.VIEWER_DENIED
    assert not _allows(policy, _viewer(REVIEWER_1), Action.SOURCE_READ, ResourceType.SOURCE, "other-source").allowed


def test_agent_grants_derive_from_bindings_delegation_and_effects():
    policy = _policy()
    agent_grants = {(g.principal_id, g.action, g.resource_id) for g in policy.grants if g.principal_type == "agent"}
    assert (ANALYST, Action.SOURCE_READ, "metrics_query") in agent_grants
    assert (READER, Action.KNOWLEDGE_RETRIEVE, "stock-policy") in agent_grants
    assert (READER, Action.SOURCE_READ, "stock-policy") in agent_grants
    # Specialist chỉ đọc đúng binding của mình.
    assert (ANALYST, Action.KNOWLEDGE_RETRIEVE, "stock-policy") not in agent_grants
    assert (READER, Action.SOURCE_READ, "metrics_query") not in agent_grants
    # Coordinator kế thừa quyền đọc của delegate và được giao việc cho recipient_role của effect.
    for resource in [(Action.SOURCE_READ, "metrics_query"), (Action.KNOWLEDGE_RETRIEVE, "stock-policy")]:
        assert (ORCH, *resource) in agent_grants
    assert (ORCH, Action.TASK_CREATE, REVIEWER_1) in agent_grants
    assert (ORCH, Action.NOTIFICATION_CREATE, REVIEWER_1) in agent_grants
    assert not any(principal in {ANALYST, READER} and action is Action.TASK_CREATE for principal, action, _ in agent_grants)


def test_nested_delegation_and_interaction_rule_grants_in_second_template():
    policy = _policy("_sample_b")
    agent_grants = {(g.principal_id, g.action, g.resource_id) for g in policy.grants if g.principal_type == "agent"}
    # desk-orchestrator → triage-lead → kb-researcher: đọc bắc cầu.
    assert ("desk-orchestrator", Action.KNOWLEDGE_RETRIEVE, "service-handbook") in agent_grants
    assert ("triage-lead", Action.KNOWLEDGE_RETRIEVE, "service-handbook") in agent_grants
    # Interaction rule agent:triage-lead → role:field-tech.
    assert ("triage-lead", Action.TASK_CREATE, "user-b-tech-1") in agent_grants
    # Coordinator kế thừa quyền giao việc của delegate (phase E) để scope con không hẹp hơn cần thiết;
    # admission human task vẫn đòi interaction rule của chính agent giao việc.
    assert ("desk-orchestrator", Action.TASK_CREATE, "user-b-tech-1") in agent_grants
    assert ("kb-researcher", Action.TASK_CREATE, "user-b-tech-1") not in agent_grants


def test_owner_rule_covers_own_items_only():
    policy = _policy()
    for user in (MANAGER, REVIEWER_1, NO_ROLE):
        for action in OWNER_ACTIONS:
            resource_type = {"conversation": ResourceType.CONVERSATION, "request": ResourceType.REQUEST,
                             "notification": ResourceType.NOTIFICATION, "routine": ResourceType.ROUTINE,
                             "approval": ResourceType.APPROVAL, "effect": ResourceType.EFFECT,
                             "task": ResourceType.TASK, "identity": ResourceType.IDENTITY,
                             "preference": ResourceType.PREFERENCE,
                             "feedback": ResourceType.FEEDBACK}[action.value.split(".")[0]]
            digest = DIGEST if action not in {Action.CONVERSATION_READ, Action.REQUEST_READ, Action.NOTIFICATION_READ,
                                              Action.ROUTINE_READ, Action.APPROVAL_READ, Action.EFFECT_READ,
                                              Action.TASK_READ, Action.IDENTITY_READ,
                                              Action.PREFERENCE_READ} else None
            assert _allows(policy, _viewer(user), action, resource_type, user, digest=digest).allowed, (user, action)
    # Non-owner vẫn bị deny: grant owner khớp chính xác theo principal.
    for action, resource_type, digest in [
        (Action.CONVERSATION_READ, ResourceType.CONVERSATION, None),
        (Action.NOTIFICATION_READ, ResourceType.NOTIFICATION, None),
        (Action.APPROVAL_DECIDE, ResourceType.APPROVAL, DIGEST),
        (Action.ROUTINE_TRIGGER, ResourceType.ROUTINE, DIGEST),
        (Action.REQUEST_REPLY, ResourceType.REQUEST, DIGEST),
    ]:
        decision = _allows(policy, _viewer(REVIEWER_1), action, resource_type, MANAGER, digest=digest)
        assert not decision.allowed and decision.reason_code is ReasonCode.VIEWER_DENIED
    # Agent không có grant owner.
    assert not any(g.principal_type == "agent" and g.grant_id.startswith("platform:owner") for g in policy.grants)
    # Template không còn phải khai grant self cho các item này.
    template, _ = _loaded("_sample")
    covered = set(OWNER_ACTIONS)
    assert not [p for role in template.roles for p in role.permissions if p.resource == "self" and p.action in covered]


def test_supervisor_can_configure_own_agents_others_cannot():
    policy = _policy()
    # Người giám sát tự có agent.read nhưng KHÔNG tự có agent.configure (Spec 058 §12): sửa cấu hình qua yêu cầu gửi admin.
    for agent in (ORCH, ANALYST, READER):
        assert _allows(policy, _viewer(MANAGER), Action.AGENT_READ, ResourceType.AGENT, agent).allowed
        decision = _allows(policy, _viewer(MANAGER), Action.AGENT_CONFIGURE, ResourceType.AGENT, agent, digest=DIGEST)
        assert not decision.allowed and decision.reason_code is ReasonCode.VIEWER_DENIED
    # Quyền lưu trực tiếp chỉ đến từ roles.yaml: org-admin khai agent.configure trên từng agent.
    for agent in (ORCH, ANALYST, READER):
        assert _allows(policy, _viewer(ADMIN), Action.AGENT_CONFIGURE, ResourceType.AGENT, agent, digest=DIGEST).allowed
    for user in (DIRECTOR, REVIEWER_1, NO_ROLE):
        decision = _allows(policy, _viewer(user), Action.AGENT_CONFIGURE, ResourceType.AGENT, ORCH, digest=DIGEST)
        assert not decision.allowed and decision.reason_code is ReasonCode.VIEWER_DENIED
    # Effect action vẫn cần digest như mọi grant khác.
    assert _allows(policy, _viewer(ADMIN), Action.AGENT_CONFIGURE, ResourceType.AGENT, ORCH).reason_code is ReasonCode.PAYLOAD_DIGEST_REQUIRED

    b = _policy("_sample_b")
    # Role có hai người: người giám sát (quyền đọc agent) do people file chỉ định (S3), không phải cả role.
    deputy, head = _viewer("user-b-desk-deputy", "org-sample-b"), _viewer("user-b-desk-head", "org-sample-b")
    assert _allows(b, deputy, Action.AGENT_READ, ResourceType.AGENT, "kb-researcher").allowed
    assert not _allows(b, deputy, Action.AGENT_READ, ResourceType.AGENT, "triage-lead").allowed
    assert _allows(b, head, Action.AGENT_READ, ResourceType.AGENT, "triage-lead").allowed
    assert not _allows(b, head, Action.AGENT_READ, ResourceType.AGENT, "kb-researcher").allowed
    # Không ai trong role desk-manager tự lưu cấu hình: chỉ admin của org (Spec 058 §12).
    for viewer in (deputy, head):
        for agent in ("kb-researcher", "triage-lead", "desk-orchestrator"):
            assert not _allows(b, viewer, Action.AGENT_CONFIGURE, ResourceType.AGENT, agent, digest=DIGEST).allowed


def test_requester_and_agent_intersection_and_delegation_narrowing():
    policy = _policy()
    root_entries = derive_scope_entries(policy, requester_id=MANAGER, agent_id=ORCH)
    pairs = {(e.action, e.resource_id) for e in root_entries}
    assert (Action.SOURCE_READ, "metrics_query") in pairs and (Action.TASK_CREATE, REVIEWER_1) in pairs
    # Reviewer không có quyền giao việc nên scope của reviewer ∩ orchestrator không có quyền đó; reviewer là
    # reader của stock-policy (corpora.yaml `readers`, phase E) nên có quyền truy xuất corpus.
    reviewer_pairs = {(e.action, e.resource_id) for e in derive_scope_entries(policy, requester_id=REVIEWER_1, agent_id=ORCH)}
    assert (Action.TASK_CREATE, REVIEWER_1) not in reviewer_pairs
    assert (Action.KNOWLEDGE_RETRIEVE, "stock-policy") in reviewer_pairs
    director_pairs = {(e.action, e.resource_id) for e in derive_scope_entries(policy, requester_id="user-sample-director",
                                                                              agent_id=ORCH)}
    assert (Action.KNOWLEDGE_RETRIEVE, "stock-policy") not in director_pairs  # không phải reader

    root = ExecutionScope(scope_ref="scope-root", org_id="org-sample", initiator_user_id=MANAGER,
                          agent_id=ORCH, entries=frozenset(root_entries))
    child_entries = narrow_scope_entries(root, policy, agent_id=ANALYST)
    assert set(child_entries) <= set(root_entries)
    assert {(e.action, e.resource_id) for e in child_entries} == {(Action.SOURCE_READ, "metrics_query")}
    child = ExecutionScope(scope_ref="scope-child", org_id="org-sample", initiator_user_id=MANAGER, agent_id=ANALYST,
                           parent_scope_ref="scope-root", entries=frozenset(child_entries))
    scopes = _Scopes(root, child)
    context = ExecutionContext(context_id="ctx", org_id="org-sample", initiator_user_id=MANAGER, actor_agent_id=ANALYST,
                               actor_chain=(ORCH, ANALYST), run_id="run-child", execution_scope_ref="scope-child")
    assert _allows(policy, context, Action.SOURCE_READ, ResourceType.SOURCE, "metrics_query", scopes=scopes).allowed
    # Specialist không vượt binding dù requester và coordinator có quyền.
    denied = _allows(policy, context, Action.KNOWLEDGE_RETRIEVE, ResourceType.KNOWLEDGE, "stock-policy", scopes=scopes)
    assert denied.reason_code is ReasonCode.AGENT_DENIED
    denied = _allows(policy, context, Action.TASK_CREATE, ResourceType.TASK, REVIEWER_1, scopes=scopes, digest=DIGEST)
    assert denied.reason_code is ReasonCode.AGENT_DENIED
    # Child scope rộng hơn parent bị từ chối (delegation không mở rộng quyền).
    widened = ExecutionScope(scope_ref="scope-wide", org_id="org-sample", initiator_user_id=MANAGER, agent_id=READER,
                             parent_scope_ref="scope-child", entries=frozenset(narrow_scope_entries(root, policy, agent_id=READER)))
    context = context.model_copy(update={"actor_agent_id": READER, "execution_scope_ref": "scope-wide"})
    denied = _allows(policy, context, Action.KNOWLEDGE_RETRIEVE, ResourceType.KNOWLEDGE, "stock-policy",
                     scopes=_Scopes(root, child, widened))
    assert denied.reason_code is ReasonCode.DELEGATION_WIDENED


def test_policy_version_is_digest_of_template_version_and_members():
    template, members = _loaded("_sample")
    first = build_template_policy(template, template_digest=template_digest(template), members=members)
    same = build_template_policy(template, template_digest=template_digest(template), members=list(reversed(members)))
    assert first.policy_version == same.policy_version and first.policy_version.startswith("sha256:")
    moved = [m if m.principal_id != NO_ROLE else Member(m.principal_id, m.kind, ("reviewer",)) for m in members]
    changed = build_template_policy(template, template_digest=template_digest(template), members=moved)
    assert changed.policy_version != first.policy_version
    assert _has(changed, MANAGER, Action.TASK_CREATE, NO_ROLE)
    other_digest = build_template_policy(template, template_digest="other", members=members)
    assert other_digest.policy_version != first.policy_version
    assert {g.grant_id for g in other_digest.grants} == {g.grant_id for g in first.grants}


def test_template_agents_map_to_runtime_config_and_snapshot_pins_version():
    template, _ = _loaded("_sample")
    pin = TemplatePin(org_id="org-sample", version=3, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, MODELS, revisions={ANALYST: 2},
                                     active_agent_ids={ORCH, ANALYST, READER})
    agents = registry.agents()
    assert agents[ANALYST] == AgentConfig(
        agent_id=ANALYST, display_name="Phân tích số liệu kho", role="Specialist số liệu tồn kho",
        description="Đọc chỉ số tồn kho và đơn xuất theo kho, so với tuần trước",
        model_ref="model-specialist", delegate_agent_ids=(), instructions=agents[ANALYST].instructions,
        tool_ids=("metrics_query",), skill_ids=("stock-review",), config_revision=2, reports_to_agent_id=ORCH,
        corpus_ids=())
    # Spec 176: `corpora` của agent (stock-policy) không vào runtime.
    assert agents[ORCH].delegate_agent_ids == (ANALYST, READER) and agents[READER].corpus_ids == ()
    assert registry.tool_catalog == ["metrics_query", "memory", "template_request_change", "plan_update",
                                     "routine_list", "routine_create", "routine_update", "routine_delete", "files_save"]

    snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=5)
    assert snapshot.template == pin
    assert snapshot.model_dump(mode="json")["template"] == {"org_id": "org-sample", "version": 3, "digest": pin.digest}
    assert SnapshotAgentRegistry(snapshot).template_pin == pin
    # Snapshot chỉ giữ skill mà agent trong registry bind; văn bản skill pin theo version.
    assert set(snapshot.skills) == {"stock-review"}
    assert SnapshotAgentRegistry(snapshot).skills_for_agent(ANALYST) == [("stock-review", template.skills[0].prompt_text)]
    # Agent inactive bị loại khỏi registry.
    partial = TemplateAgentRegistry(template, pin, MODELS, revisions={}, active_agent_ids={ANALYST})
    assert set(partial.agents()) == {ANALYST}


def test_legacy_snapshot_digest_unchanged_without_template_fields():
    agent = AgentConfig(agent_id="a", display_name="A", role="r", model_ref="m", instructions="i")
    dumped = agent.model_dump(mode="json")
    assert "reports_to_agent_id" not in dumped and "corpus_ids" not in dumped
    snapshot = RuntimeSnapshot(context_contract_version=1, agents=(agent,),
                               models={"m": {"provider": "openai", "model": "x"}},
                               max_output_tokens=1, model_timeout_seconds=1)
    assert "template" not in snapshot.model_dump(mode="json")


@pytest.mark.parametrize("name", ["_sample", "_sample_b"])
def test_every_role_member_gets_owner_grants_and_policy_validates(name):
    template, members = _loaded(name)
    policy = build_template_policy(template, template_digest=template_digest(template), members=members)
    users = {m.principal_id for m in members if m.kind == "user"}
    owners = {g.principal_id for g in policy.grants if g.grant_id.startswith("platform:owner")}
    assert owners == users
    assert len({g.grant_id for g in policy.grants}) == len(policy.grants)


def test_model_payload_carries_member_directory_only_when_present():
    import json

    from harness.runtime.openai_model import _context_payload
    from harness.runtime.types import MemberCard, ModelContext

    legacy = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    assert "members" not in json.loads(_context_payload(legacy))
    card = MemberCard(principal_id=MANAGER, kind="user", display_name="M", position="p",
                      availability="available", relations=["requester", "approver"])
    body = json.loads(_context_payload(legacy.model_copy(update={"members": [card]})))
    assert body["members"][0]["principal_id"] == MANAGER and "scope_ref" not in body
    assert set(body["members"][0]) == {"principal_id", "kind", "display_name", "position", "responsibilities",
                                       "role_ids", "reports_to", "availability", "relations"}


def test_effect_grants_follow_agent_binding_only():
    policy = _policy()
    # sample-orchestrator khai effects: [assign_task] → giao việc tới mọi người giữ role reviewer.
    for reviewer in (REVIEWER_1, REVIEWER_2):
        for action in (Action.TASK_CREATE, Action.NOTIFICATION_CREATE):
            assert _has(policy, ORCH, action, reviewer)
            assert not _has(policy, ANALYST, action, reviewer) and not _has(policy, READER, action, reviewer)
    # Bỏ binding → coordinator không còn quyền giao việc tới role nhận (không suy ra theo vai coordinator).
    template, members = _loaded("_sample")
    content = template.model_dump(mode="json")
    next(a for a in content["agents"] if a["member_id"] == ORCH)["effects"] = []
    unbound = type(template).model_validate(content)
    policy = build_template_policy(unbound, template_digest=template_digest(unbound), members=members)
    assert not any(g.principal_id == ORCH and g.action in {Action.TASK_CREATE, Action.NOTIFICATION_CREATE}
                   for g in policy.grants)
    # _sample_b: chỉ desk-orchestrator giao được tới ops-lead; triage-lead chỉ theo interaction rule.
    policy_b = _policy("_sample_b")
    assert _has(policy_b, "desk-orchestrator", Action.TASK_CREATE, "user-b-ops-lead")
    assert not _has(policy_b, "triage-lead", Action.TASK_CREATE, "user-b-ops-lead")
    # desk-manager có cả task.create lẫn notification.create tới field-tech (human task cần cả hai).
    for tech in ("user-b-tech-1", "user-b-tech-2"):
        assert _has(policy_b, "user-b-desk-head", Action.TASK_CREATE, tech)
        assert _has(policy_b, "user-b-desk-head", Action.NOTIFICATION_CREATE, tech)


def test_assignee_reads_only_own_tasks_via_owner_rule():
    policy = _policy()
    assert _allows(policy, _viewer(REVIEWER_1), Action.TASK_READ, ResourceType.TASK, REVIEWER_1).allowed
    denied = _allows(policy, _viewer(REVIEWER_1), Action.TASK_READ, ResourceType.TASK, REVIEWER_2)
    assert not denied.allowed and denied.reason_code is ReasonCode.VIEWER_DENIED
    # Template mẫu không còn khai `task.read: self`.
    template, _ = _loaded("_sample")
    assert not any(p.action is Action.TASK_READ and p.resource == "self" for role in template.roles for p in role.permissions)


def test_corpus_readers_generate_retrieve_and_source_grants():
    """Phase E: `readers` trong corpora.yaml sinh knowledge.retrieve + source.read cho member giữ role."""
    policy = _policy("_sample_b")
    user_grants = {(g.principal_id, g.action, g.resource_id) for g in policy.grants if g.principal_type == "user"}
    for user in ("user-b-desk-head", "user-b-desk-deputy", "user-b-ops-lead"):
        for corpus in ("service-handbook", "service-glossary"):
            assert (user, Action.KNOWLEDGE_RETRIEVE, corpus) in user_grants
            assert (user, Action.SOURCE_READ, corpus) in user_grants
    # field-tech chỉ là reader của glossary.
    assert ("user-b-tech-1", Action.SOURCE_READ, "service-glossary") in user_grants
    assert ("user-b-tech-1", Action.SOURCE_READ, "service-handbook") not in user_grants
    assert ("user-b-no-role", Action.SOURCE_READ, "service-glossary") not in user_grants
    # Template không còn khai tay các grant này.
    template, _ = _loaded("_sample_b")
    assert not [p for role in template.roles for p in role.permissions
                if p.resource.startswith("corpus:") and p.action in {Action.KNOWLEDGE_RETRIEVE, Action.SOURCE_READ}]


def test_assign_to_role_rule_compiles_to_task_create_approval_without_granting():
    """Phase H: `approval_rules: [{kind: assign_to_role, role: reviewer}]` → approval rule `task.create`
    cho từng reviewer. Evaluator trả approval required khi đã được phép; không mở deny, không thêm grant."""
    from governance.auth.decision import ApprovalRequirement, Authorization

    policy = _policy()
    assert {(rule.action, rule.resource_id) for rule in policy.approval_rules} == {
        (Action.TASK_CREATE, REVIEWER_1), (Action.TASK_CREATE, REVIEWER_2)}
    required = _allows(policy, _viewer(MANAGER), Action.TASK_CREATE, ResourceType.TASK, REVIEWER_1, digest=DIGEST)
    assert (required.authorization, required.approval) == (Authorization.ALLOW, ApprovalRequirement.REQUIRED)
    # Người khác (không phải reviewer) không bị rule chạm tới.
    free = _allows(policy, _viewer(MANAGER), Action.NOTIFICATION_CREATE, ResourceType.NOTIFICATION, REVIEWER_1,
                   digest=DIGEST)
    assert free.allowed and free.approval is ApprovalRequirement.NOT_REQUIRED
    # Rule không cấp quyền: người không có grant vẫn bị deny (deny không mang approval).
    denied = _allows(policy, _viewer(NO_ROLE), Action.TASK_CREATE, ResourceType.TASK, REVIEWER_1, digest=DIGEST)
    assert denied.authorization is Authorization.DENY and denied.reason_code is ReasonCode.VIEWER_DENIED
    # Grant giống hệt Template không có rule; policy_version khác (rule nằm trong nội dung Template).
    template, members = _loaded("_sample")
    plain = template.model_copy(update={"rules": template.rules.model_copy(update={"approval_rules": ()})})
    without = build_template_policy(plain, template_digest=template_digest(plain), members=members)
    assert without.grants == policy.grants and without.approval_rules == ()
    assert without.policy_version != policy.policy_version
    # Corpus cần duyệt không sinh approval rule policy (runtime dừng trước truy xuất theo Template đã pin).
    assert _policy("_sample_b").approval_rules == ()


def _with(template, *, role=None, add=(), readers=None, disabled=()):
    """Bản sửa của Template: thêm `agent.execute` cho `role`, đặt `readers` theo corpus, tắt agent."""
    from template.model import Permission

    roles = tuple(item.model_copy(update={"permissions": (*item.permissions, *(
        Permission(action=Action.AGENT_EXECUTE, resource=f"agent:{agent}") for agent in add))})
                  if item.role_id == role else item for item in template.roles)
    corpora = tuple(item.model_copy(update={"readers": tuple(readers[item.corpus_id])})
                    if readers and item.corpus_id in readers else item for item in template.corpora)
    agents = tuple(item.model_copy(update={"disabled": True}) if item.member_id in disabled else item
                   for item in template.agents)
    return template.model_copy(update={"roles": roles, "corpora": corpora, "agents": agents})


def test_access_gaps_role_runs_agent_without_reading_its_corpora():
    """Spec 095 §1: `agent.execute` trực tiếp trên agent có corpus mà role không trong `readers` → (role, agent, corpus);
    agent tắt và corpus role đã đọc được thì không."""
    template, _ = _loaded("_sample")
    assert access_gaps(template) == set()  # fixture: role chạy policy-reader đều đọc được stock-policy
    granted = _with(template, role="area-director", add=(READER, ANALYST))
    assert access_gaps(granted) == {("area-director", READER, "stock-policy")}  # stock-analyst không có corpus
    assert access_gaps(_with(granted, readers={"stock-policy": ("ops-manager", "reviewer", "org-admin",
                                                                "area-director")})) == set()
    assert access_gaps(_with(granted, disabled=(READER,))) == set()
    # Bớt reader cũng mở khoảng hở cho role vẫn chạy agent.
    assert access_gaps(_with(template, readers={"stock-policy": ("org-admin",)})) == {
        ("ops-manager", READER, "stock-policy")}

    second, _ = _loaded("_sample_b")
    tech = _with(second, role="field-tech", add=("kb-researcher",))
    assert access_gaps(tech) == {("field-tech", "kb-researcher", "service-handbook")}  # đã đọc service-glossary
