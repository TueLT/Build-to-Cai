"""Cấu hình demo trong repo phải khớp nhau: policy, agent, fixture và scope dẫn xuất.

Test này bắt lỗi cấu hình trước khi chạy thật (sai agent_id, thiếu grant, sai corpus/source id).
"""

import json
from pathlib import Path

import pytest

from agents.registry import FileAgentRegistry
from governance.auth.actions import Action
from governance.auth.context import ExecutionScope
from governance.auth.repository import FilePolicyRepository
from governance.auth.scopes import derive_scope_entries, narrow_scope_entries

CONFIGS = Path(__file__).resolve().parents[3] / "configs"
ORG = "org-cai-demo"
OPS = "user-van-hanh"
HR = "user-nhan-luc"


@pytest.fixture(scope="module")
def policy():
    return FilePolicyRepository(CONFIGS / "policies").current_policy(ORG)


@pytest.fixture(scope="module")
def registry():
    return FileAgentRegistry(CONFIGS / "agents", CONFIGS / "models.json")


def _scope(entries, agent_id: str) -> ExecutionScope:
    return ExecutionScope(
        scope_ref="scope-test", org_id=ORG, initiator_user_id=OPS, agent_id=agent_id, entries=frozenset(entries)
    )


def test_every_grant_principal_exists_as_user_or_agent(policy, registry):
    agent_ids = set(registry.agents())
    for grant in policy.grants:
        if grant.principal_type == "agent":
            assert grant.principal_id in agent_ids, grant.grant_id
        else:
            assert grant.principal_id in {OPS, HR}, grant.grant_id


def test_coordinator_scope_covers_what_specialists_need(policy, registry):
    entries = derive_scope_entries(policy, requester_id=OPS, agent_id="agent-coordinator")
    actions = {entry.action for entry in entries}
    # Scope con là giao của scope cha với grant agent con, nên cha phải chứa sẵn các quyền này.
    assert {Action.SOURCE_READ, Action.KNOWLEDGE_RETRIEVE, Action.TASK_CREATE, Action.NOTIFICATION_CREATE} <= actions

    parent = _scope(entries, "agent-coordinator")
    metrics_scope = narrow_scope_entries(parent, policy, agent_id="agent-sharepoint-specialist")
    kb_scope = narrow_scope_entries(parent, policy, agent_id="agent-kb-specialist")

    assert {entry.action for entry in metrics_scope} == {Action.SOURCE_READ}
    assert {entry.action for entry in kb_scope} == {Action.KNOWLEDGE_RETRIEVE, Action.SOURCE_READ}
    assert set(metrics_scope) <= set(parent.entries) and set(kb_scope) <= set(parent.entries)


def test_scope_ids_match_fixture_ids(policy):
    metrics = json.loads((CONFIGS / "fixtures" / "metrics.json").read_text(encoding="utf-8"))
    knowledge = json.loads((CONFIGS / "fixtures" / "knowledge.json").read_text(encoding="utf-8"))
    entries = derive_scope_entries(policy, requester_id=OPS, agent_id="agent-coordinator")
    resources = {(entry.action, entry.resource_id) for entry in entries}

    assert (Action.SOURCE_READ, metrics["source_id"]) in resources
    assert (Action.KNOWLEDGE_RETRIEVE, knowledge["corpus_id"]) in resources


def test_recipient_can_read_every_fixture_source(policy):
    """HR phải đọc được mọi nguồn có thể bị trích dẫn, nếu không handoff sẽ waiting_access."""
    knowledge = json.loads((CONFIGS / "fixtures" / "knowledge.json").read_text(encoding="utf-8"))
    metrics = json.loads((CONFIGS / "fixtures" / "metrics.json").read_text(encoding="utf-8"))
    hr_sources = {
        grant.resource_id
        for grant in policy.grants
        if grant.principal_type == "user" and grant.principal_id == HR and grant.action is Action.SOURCE_READ
    }
    expected = {metrics["source_id"]} | {document["document_id"] for document in knowledge["documents"]}
    assert expected <= hr_sources


def test_agents_reference_ids_that_exist(registry):
    agents = registry.agents()
    for config in agents.values():
        assert registry.model_binding(config.model_ref).provider == "openai"
        for delegate in config.delegate_agent_ids:
            assert delegate in agents, delegate


def test_demo_users_and_negative_access(policy):
    from governance.auth.actions import ResourceType
    from governance.auth.context import ExecutionContext, ResourceRef
    from governance.auth.decision import Authorization
    from governance.auth.evaluator import PolicyEvaluator

    users = json.loads((CONFIGS / "demo-users.json").read_text(encoding="utf-8"))["users"]
    ids = [user["principal_id"] for user in users]
    assert len(ids) == len(set(ids))
    assert {OPS, HR, "user-khong-quyen"} <= set(ids)
    evaluator = PolicyEvaluator(policy, None)  # Viewer read không cần execution scope.
    resource = ResourceRef(org_id=ORG, resource_type=ResourceType.CONVERSATION, resource_id=OPS)
    for user, expected in [(OPS, Authorization.ALLOW), (HR, Authorization.DENY), ("user-khong-quyen", Authorization.DENY)]:
        context = ExecutionContext(context_id="test", org_id=ORG, initiator_user_id=user)
        assert evaluator.authorize(context, Action.CONVERSATION_READ, resource).authorization is expected
    assert not any(g.principal_type == "agent" and g.action is Action.APPROVAL_DECIDE for g in policy.grants)
