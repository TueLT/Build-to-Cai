"""Spec 014: action `agent.create` trên `org:<org_id>`, cờ `disabled` của agent (không cần database)."""

import json

import pytest

from agents.snapshot import RuntimeSnapshot, SnapshotAgentRegistry
from governance.auth.actions import ACTION_REGISTRY, Action, ActionKind, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import Authorization
from harness.runtime.delegate_context import DelegateContextModel
from harness.runtime.types import FinalOutcome, ModelContext
from tests.template_fixtures import load_template_dir
from template.runtime import agent_config
from tests.unit.test_admin_dashboard import ORG, ORG_B, _evaluator
from tests.unit.test_template_loader import TEMPLATES, copy_sample, edit, errors


def _create(evaluator, user, org, resource_org=None):
    context = ExecutionContext(context_id="ctx", org_id=org, initiator_user_id=user)
    resource = ResourceRef(org_id=org, resource_type=ResourceType.AGENT, resource_id=resource_org or org)
    return evaluator.authorize(context, Action.AGENT_CREATE, resource, "digest").authorization


def test_agent_create_is_an_effect_action_on_agent_resource():
    spec = ACTION_REGISTRY[Action.AGENT_CREATE]
    assert (spec.resource_type, spec.kind) == (ResourceType.AGENT, ActionKind.EFFECT)


@pytest.mark.parametrize(("name", "org", "creator", "others"), [
    ("_sample", ORG, "user-sample-manager", ["user-sample-director", "user-sample-no-role"]),
    ("_sample_b", ORG_B, "user-b-desk-head", ["user-b-ops-lead", "user-b-no-role"]),
])
def test_only_manager_roles_get_agent_create_on_own_org(name, org, creator, others):
    evaluator = _evaluator(name)
    assert _create(evaluator, creator, org) is Authorization.ALLOW
    # org-admin mẫu có toàn quyền để kiểm thử, kể cả agent.create.
    assert _create(evaluator, "user-sample-admin" if name == "_sample" else "user-b-admin", org) is Authorization.ALLOW
    for user in others:
        assert _create(evaluator, user, org) is Authorization.DENY
    assert _create(evaluator, creator, org, resource_org="org-khac") is Authorization.DENY


@pytest.mark.parametrize(("resource", "expected"), [
    ("self", "roles.yaml: roles[1].permissions[7].resource: action agent.create cần resource org:self"),
    ("agent:sample-orchestrator", "roles.yaml: roles[1].permissions[7].resource: action agent.create không áp dụng cho resource agent:"),
    ("org:org-khac", "roles.yaml: roles[1].permissions[7].resource: định nghĩa không khai org cụ thể; dùng org:self"),
])
def test_agent_create_resource_is_validated(tmp_path, resource, expected):
    directory = copy_sample(tmp_path, "_sample")
    # permissions[7] của ops-manager là `agent.create` trên org:self.
    edit(directory / "roles.yaml", lambda d: d["roles"][1]["permissions"][7].update(resource=resource))
    assert expected in errors(directory)


def test_disabled_flag_round_trips_to_runtime_config(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "agents/stock-analyst.yaml", lambda d: d.update(disabled=True))
    template = load_template_dir(directory)
    analyst = next(a for a in template.agents if a.member_id == "stock-analyst")
    assert analyst.disabled and agent_config(analyst, revision=0).disabled
    # Mặc định không ghi field: agent chưa tắt giữ nguyên dạng snapshot.
    orch = next(a for a in template.agents if a.member_id == "sample-orchestrator")
    assert "disabled" not in agent_config(orch, revision=0).model_dump(mode="json")
    assert load_template_dir(TEMPLATES / "_sample").agents[0].disabled is False


class _Capture:
    def __init__(self):
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        return FinalOutcome(summary="ok")


def test_disabled_delegate_is_hidden_but_stays_in_parent_delegates():
    template = load_template_dir(TEMPLATES / "_sample")
    configs = [agent_config(a, revision=0).model_copy(update={"skill_ids": ()}) for a in template.agents]
    configs = [c.model_copy(update={"disabled": True}) if c.agent_id == "stock-analyst" else c for c in configs]
    snapshot = RuntimeSnapshot(context_contract_version=1, agents=tuple(configs),
                               models={c.model_ref: {"provider": "openai", "model": "x"} for c in configs},
                               max_output_tokens=1, model_timeout_seconds=1)
    registry = SnapshotAgentRegistry(snapshot)
    inner = _Capture()
    context = ModelContext(run_id="r", agent_id="sample-orchestrator", phase="act", objective="o", scope_ref="s")
    DelegateContextModel(inner, registry, lambda run_id, target: True).decide(context)
    assert [d.agent_id for d in inner.contexts[-1].delegates] == ["policy-reader"]
    assert registry.get("sample-orchestrator").delegate_agent_ids == ("stock-analyst", "policy-reader")
    # Tắt ở Template hiện hành (sau khi run pin) cũng ẩn: fail closed.
    DelegateContextModel(inner, registry, lambda run_id, target: True,
                         disabled=frozenset({"policy-reader"})).decide(context)
    assert inner.contexts[-1].delegates == []


def test_delegate_the_requester_cannot_use_is_named_for_the_model_only():
    """Persona test 18/10: requester thiếu `agent.execute` trên agent đích → agent đó không vào `delegates` (không giao việc
    được) nhưng còn tên trong `unavailable_delegates`, để model nói rõ là thiếu quyền. Spec 046 §7: tên đi trong message
    của yêu cầu (cạnh objective); instructions giống nhau dù requester đủ quyền hay không (prefix prompt cache dùng chung)."""
    from harness.runtime.openai_model import OpenAIModelPort, _payload_body
    from harness.runtime.transcript import begin_turn
    template = load_template_dir(TEMPLATES / "_sample")
    configs = [agent_config(a, revision=0).model_copy(update={"skill_ids": ()}) for a in template.agents]
    snapshot = RuntimeSnapshot(context_contract_version=1, agents=tuple(configs),
                               models={c.model_ref: {"provider": "openai", "model": "x"} for c in configs},
                               max_output_tokens=1, model_timeout_seconds=1)
    registry = SnapshotAgentRegistry(snapshot)
    inner = _Capture()
    context = ModelContext(run_id="r", agent_id="sample-orchestrator", phase="act", objective="o", scope_ref="s")
    DelegateContextModel(inner, registry, lambda run_id, target: target != "stock-analyst").decide(context)
    seen = inner.contexts[-1]
    assert [d.agent_id for d in seen.delegates] == ["policy-reader"]
    assert seen.unavailable_delegates == [registry.get("stock-analyst").display_name]
    model = OpenAIModelPort(None, registry, max_output_tokens=1, request_timeout_seconds=1)
    text = model._instructions("x", seen)
    name = registry.get("stock-analyst").display_name
    assert "unavailable_delegates trong message của yêu cầu" in text and "ticket_create" in text and name not in text
    assert _payload_body(seen)["unavailable_delegates"] == [name]
    entries = begin_turn(seen, protocol="native", model="m", step="s")["entries"]
    request = next(entry for entry in entries if entry.get("r") == "request")
    assert json.loads(request["i"]["content"][0]["text"])["unavailable_delegates"] == [name]
    assert "unavailable_delegates" not in entries[0]["i"]["content"][0]["text"]
    # Đủ quyền: không có danh sách thiếu quyền; instructions không đổi.
    DelegateContextModel(inner, registry, lambda run_id, target: True).decide(context)
    assert inner.contexts[-1].unavailable_delegates == []
    assert "unavailable_delegates" not in _payload_body(inner.contexts[-1])
    assert model._instructions("x", inner.contexts[-1]) == text
