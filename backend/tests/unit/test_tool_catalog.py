"""Định nghĩa tool chuẩn (ADR 011; dựa trên 9253e5c): built-in khớp runtime, Template và policy."""

from typing import get_args

import pytest
from pydantic import ValidationError

from agents.catalog import TOOL_IDS
from agents.tool_catalog import BUILTIN_TOOL_DEFINITIONS, ToolActionRequirement, ToolDefinition, ToolRiskTier
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import KnowledgeQuery, MetricQuery, ToolRequestOutcome
from template.model import AgentMember, Delegation, ToolId
from template.policy import agent_read_resources


def test_builtin_definitions_are_source_of_tool_ids():
    assert TOOL_IDS == ("read_metrics", "retrieve_evidence")
    assert tuple(sorted(BUILTIN_TOOL_DEFINITIONS)) == TOOL_IDS
    assert all(tool_id == d.tool_id for tool_id, d in BUILTIN_TOOL_DEFINITIONS.items())


def test_tool_ids_match_template_and_runtime_contract():
    # Template chỉ binding tool có định nghĩa; model chỉ được yêu cầu đúng các tool đó.
    assert get_args(ToolId) == TOOL_IDS
    assert get_args(ToolRequestOutcome.model_fields["tool"].annotation) == TOOL_IDS


def test_builtin_definitions_round_trip_json():
    for definition in BUILTIN_TOOL_DEFINITIONS.values():
        assert ToolDefinition.model_validate(definition.model_dump(mode="json")) == definition


def test_builtin_parameters_match_runtime_query_models():
    assert BUILTIN_TOOL_DEFINITIONS["read_metrics"].parameters == MetricQuery.model_json_schema()
    assert BUILTIN_TOOL_DEFINITIONS["retrieve_evidence"].parameters == KnowledgeQuery.model_json_schema()


def test_builtin_required_actions_match_binding_grants():
    # Grant của agent sinh từ binding (template.policy); định nghĩa tool phải khai đúng các quyền đó.
    agent = AgentMember(member_id="probe", display_name="Probe", position="Probe", supervisor_role="owner",
                        model_ref="default", delegation=Delegation(role="specialist"),
                        tools=TOOL_IDS, corpora=("corpus-a", "corpus-b"), instructions="probe")
    declared = set()
    for tool_id in agent.tools:
        for requirement in BUILTIN_TOOL_DEFINITIONS[tool_id].required_actions:
            targets = [requirement.resource_id] if requirement.resource_id else list(agent.corpora)
            declared |= {(requirement.action, target) for target in targets}
    assert declared == agent_read_resources(agent)
    assert all(d.risk_tier is ToolRiskTier.R for d in BUILTIN_TOOL_DEFINITIONS.values())


def test_definition_requires_object_json_schema():
    kwargs = dict(tool_id="lookup", name="Tra cứu", description="Tra cứu.", risk_tier=ToolRiskTier.RX)
    with pytest.raises(ValidationError):
        ToolDefinition(**kwargs, parameters={"type": "string"})
    assert ToolDefinition(**kwargs, parameters={"type": "object", "properties": {}}).schema_version == 1


def test_definition_rejects_bad_tier_extra_field_and_bad_id():
    base = dict(tool_id="t", name="n", description="d", parameters={"type": "object"})
    with pytest.raises(ValidationError):
        ToolDefinition(**base, risk_tier="Z")
    with pytest.raises(ValidationError):
        # Credential không nằm trong định nghĩa tool (ADR 011: `env:` ref trong tham số binding).
        ToolDefinition(**base, risk_tier=ToolRiskTier.R, auth_ref="env:TOKEN")
    with pytest.raises(ValidationError):
        ToolDefinition(**{**base, "tool_id": "Tool-X"}, risk_tier=ToolRiskTier.R)


def test_requirement_rejects_unknown_action_and_mismatched_resource_type():
    with pytest.raises(ValidationError):
        ToolActionRequirement(action="tool.execute", resource_type=ResourceType.SOURCE)
    with pytest.raises(ValidationError):
        ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.KNOWLEDGE)
    with pytest.raises(ValidationError):
        ToolActionRequirement(action=Action.SOURCE_READ, resource_type=ResourceType.SOURCE, resource_id="")
