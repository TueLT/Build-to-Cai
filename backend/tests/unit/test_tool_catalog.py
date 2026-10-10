"""Định nghĩa tool chuẩn (ADR 011; dựa trên 9253e5c): built-in khớp runtime, Template và policy."""

from typing import get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from agents.catalog import CONTROL_TOOL_IDS, TOOL_IDS
from agents.tool_catalog import (
    BUILTIN_TOOL_DEFINITIONS, ToolActionRequirement, ToolDefinition, ToolRiskTier, connector_tool_definition,
)
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import (
    BUILTIN_TOOL_IDS, LOAD_SKILL_TOOL_ID, SANDBOX_TOOL_ID, KnowledgeQuery, MetricQuery, ToolCallOutcome, ToolRequestOutcome,
)
from template.model import AgentMember, ToolId
from template.policy import agent_read_resources


def test_builtin_definitions_are_source_of_tool_ids():
    # `code_sandbox` (Spec 024 hosted, Spec 031 §2 docker) là built-in qua `tool_request` ở backend docker; backend
    # hosted code đi trong lượt model. `read_file` (Spec 026), `conversation_files` (Spec 031 §1), `memory` (Spec 054) và
    # `find_meeting_time` (Spec 057) cũng qua `tool_request`.
    # `plan` (Spec 062 sửa đổi 10/10/2026): kế hoạch / thẻ bước — lời gọi là hành động điều khiển, không qua tool_request.
    assert TOOL_IDS == ("code_sandbox", "conversation_files", "find_meeting_time", "memory", "plan", "read_file",
                        "read_metrics", "retrieve_evidence", "template_change")
    assert CONTROL_TOOL_IDS == {"plan"}
    assert tuple(sorted(BUILTIN_TOOL_DEFINITIONS)) == TOOL_IDS
    assert all(tool_id == d.tool_id for tool_id, d in BUILTIN_TOOL_DEFINITIONS.items())


def test_tool_ids_match_template_and_runtime_contract():
    # tool_request chỉ nhận built-in; Template nhận thêm tool connector (Spec 012), tool_call thì ngược lại.
    # `code_sandbox` backend docker (Spec 031 §2) cũng qua `tool_request` (backend hosted đi trong lượt model).
    # Spec 062 (D24): `load_skill` cũng qua `tool_request` nhưng không phải tool của Template (agent có skill là có).
    request_tools = (*(tool for tool in TOOL_IDS if tool not in CONTROL_TOOL_IDS), LOAD_SKILL_TOOL_ID)
    assert LOAD_SKILL_TOOL_ID not in TOOL_IDS
    assert frozenset(get_args(ToolRequestOutcome.model_fields["tool"].annotation)) == frozenset(request_tools)
    assert BUILTIN_TOOL_IDS == frozenset(request_tools)
    for tool_id in (*TOOL_IDS, "ticket_lookup"):
        assert TypeAdapter(ToolId).validate_python(tool_id) == tool_id
    for bad in ("Ticket", "ticket-lookup", "1tool", ""):
        with pytest.raises(ValidationError):
            TypeAdapter(ToolId).validate_python(bad)
    for tool_id in request_tools:
        with pytest.raises(ValidationError):
            ToolCallOutcome(tool_id=tool_id, args={})


def test_connector_tool_required_actions_match_binding_grants():
    agent = AgentMember(member_id="probe", display_name="Probe", position="Probe", supervisor_role="owner",
                        model_ref="default", tools=("ticket_lookup",), instructions="probe")
    definition = connector_tool_definition("ticket_lookup", description="Tra ticket",
                                           input_schema={"type": "object", "properties": {}}, risk_tier="RX")
    declared = {(requirement.action, requirement.resource_id) for requirement in definition.required_actions}
    assert declared == agent_read_resources(agent) == {
        (Action.TOOL_EXECUTE, "ticket_lookup"), (Action.SOURCE_READ, "ticket_lookup")}
    assert definition.risk_tier is ToolRiskTier.RX


def test_builtin_definitions_round_trip_json():
    for definition in BUILTIN_TOOL_DEFINITIONS.values():
        assert ToolDefinition.model_validate(definition.model_dump(mode="json")) == definition


def test_builtin_parameters_match_runtime_query_models():
    assert BUILTIN_TOOL_DEFINITIONS["read_metrics"].parameters == MetricQuery.model_json_schema()
    assert BUILTIN_TOOL_DEFINITIONS["retrieve_evidence"].parameters == KnowledgeQuery.model_json_schema()


def test_builtin_required_actions_match_binding_grants():
    # Grant của agent sinh từ binding (template.policy); định nghĩa tool phải khai đúng các quyền đó.
    agent = AgentMember(member_id="probe", display_name="Probe", position="Probe", supervisor_role="owner",
                        model_ref="default", tools=TOOL_IDS, corpora=("corpus-a", "corpus-b"), instructions="probe")
    declared = set()
    # `template_change` (Spec 058 §8): `template.propose` trên org là grant riêng của agent (policy), không phải quyền
    # đọc nguồn của binding.
    for tool_id in [tool for tool in agent.tools if tool != "template_change"]:
        for requirement in BUILTIN_TOOL_DEFINITIONS[tool_id].required_actions:
            targets = [requirement.resource_id] if requirement.resource_id else list(agent.corpora)
            declared |= {(requirement.action, target) for target in targets}
    assert declared == agent_read_resources(agent)
    # Built-in gọi trực tiếp đều tier R, trừ `memory` (Spec 054): ghi nhưng chỉ vào kho riêng của chính agent
    # (W, ghi nội bộ) — vẫn gọi trực tiếp như tool đọc, không qua effect.
    # `template_change` (Spec 058 §8) cũng W: chỉ tạo một yêu cầu chờ admin duyệt, không đổi Template.
    # `conversation_files` (Spec 031 §1) W: chỉ tạo file mới trong hội thoại (ngoại lệ không cần duyệt, 08/10/2026).
    # `plan` (Spec 062) W: chỉ ghi kế hoạch của chính run, không có grant riêng (quyền = agent.execute ∩ bind).
    assert all(d.risk_tier is ToolRiskTier.R for tool_id, d in BUILTIN_TOOL_DEFINITIONS.items()
               if tool_id not in {"memory", "template_change", "conversation_files", "plan"})
    assert BUILTIN_TOOL_DEFINITIONS["plan"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["plan"].required_actions == ()
    assert BUILTIN_TOOL_DEFINITIONS["memory"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["template_change"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["conversation_files"].risk_tier is ToolRiskTier.W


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
