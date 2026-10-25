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
    BUILTIN_TOOL_IDS, LOAD_SKILL_TOOL_ID, SANDBOX_TOOL_ID, KnowledgeQuery, KnowledgeReadQuery, KnowledgeSearchQuery,
    MetricQuery, ToolCallOutcome, ToolRequestOutcome,
)
from template.model import AgentMember, ToolId
from template.policy import agent_read_resources


def test_builtin_definitions_are_source_of_tool_ids():
    # Spec 063: tên `<namespace>_<verb>[_<object>]`. `sandbox_run` (Spec 024 hosted, Spec 031 §2 docker) là built-in qua
    # `tool_request` ở backend docker; backend hosted code đi trong lượt model. `files_list`/`files_read`/`files_save`
    # (Spec 026, 031 §1), `knowledge_search`/`knowledge_read`, `memory` (Spec 054) và `calendar_find_free_slots`
    # (Spec 057) cũng qua `tool_request`.
    # `plan_update` (Spec 062 sửa đổi 10/10/2026): kế hoạch / thẻ bước — lời gọi là hành động điều khiển, không qua
    # tool_request.
    # Spec 063 §3: `routine_list`/`notify` qua tool_request; `routine_create`/`routine_update`/`routine_delete` là đề xuất
    # effect của platform (hành động điều khiển, requester duyệt).
    # Spec 065: ticket_* / template_read / trace_read qua tool_request; template_update là effect của platform (luôn người
    # duyệt).
    # Spec 065 (sửa đổi 13/10/2026): admin_overview / run_list / approval_list / connector_status / audit_search — công cụ đọc
    # của trợ lý quản trị, cũng qua tool_request.
    # Spec 170: `browser`/`computer` là máy tính riêng của agent, chạy trong lượt model qua port máy tính.
    assert TOOL_IDS == ("admin_overview", "approval_list", "artifact_render", "audit_search", "browser",
                        "calendar_find_free_slots", "computer",
                        "connector_status", "files_list", "files_read", "files_save", "knowledge_read", "knowledge_search",
                        "memory", "metrics_query", "notify", "plan_update", "routine_create", "routine_delete",
                        "routine_list", "routine_update", "run_list", "sandbox_run", "template_read",
                        "template_request_change", "template_update", "ticket_comment", "ticket_create", "ticket_list",
                        "ticket_read", "ticket_update_status", "trace_read")
    assert CONTROL_TOOL_IDS == {"plan_update", "routine_create", "routine_update", "routine_delete", "template_update"}
    assert tuple(sorted(BUILTIN_TOOL_DEFINITIONS)) == TOOL_IDS
    assert all(tool_id == d.tool_id for tool_id, d in BUILTIN_TOOL_DEFINITIONS.items())


def test_tool_ids_match_template_and_runtime_contract():
    # tool_request chỉ nhận built-in; Template nhận thêm tool connector (Spec 012), tool_call thì ngược lại.
    # `sandbox_run` backend docker (Spec 031 §2) cũng qua `tool_request` (backend hosted đi trong lượt model).
    # Spec 062 (D24): `skill_load` cũng qua `tool_request` nhưng không phải tool của Template (agent có skill là có).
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
    assert BUILTIN_TOOL_DEFINITIONS["metrics_query"].parameters == MetricQuery.model_json_schema()
    # Spec 063 §2: hai tool knowledge có đối số riêng; runtime chạy cả hai bằng `KnowledgeQuery`.
    assert BUILTIN_TOOL_DEFINITIONS["knowledge_search"].parameters == KnowledgeSearchQuery.model_json_schema()
    assert BUILTIN_TOOL_DEFINITIONS["knowledge_read"].parameters == KnowledgeReadQuery.model_json_schema()
    assert set(KnowledgeSearchQuery.model_fields) | set(KnowledgeReadQuery.model_fields) == set(KnowledgeQuery.model_fields)


def test_builtin_required_actions_match_binding_grants():
    # Grant của agent sinh từ binding (template.policy); định nghĩa tool phải khai đúng các quyền đó.
    agent = AgentMember(member_id="probe", display_name="Probe", position="Probe", supervisor_role="owner",
                        model_ref="default", tools=TOOL_IDS, corpora=("corpus-a", "corpus-b"), instructions="probe")
    declared = set()
    # `template_request_change` (Spec 058 §8): `template.propose` trên org là grant riêng của agent (policy), không phải
    # quyền đọc nguồn của binding.
    for tool_id in [tool for tool in agent.tools if tool != "template_request_change"]:
        for requirement in BUILTIN_TOOL_DEFINITIONS[tool_id].required_actions:
            targets = [requirement.resource_id] if requirement.resource_id else list(agent.corpora)
            declared |= {(requirement.action, target) for target in targets}
    assert declared == agent_read_resources(agent)
    # Built-in gọi trực tiếp đều tier R, trừ `memory` (Spec 054): ghi nhưng chỉ vào kho riêng của chính agent
    # (W, ghi nội bộ) — vẫn gọi trực tiếp như tool đọc, không qua effect.
    # `template_request_change` (Spec 058 §8) cũng W: chỉ tạo một yêu cầu chờ admin duyệt, không đổi Template.
    # `files_save` (Spec 031 §1, Spec 063) W: chỉ tạo file mới trong hội thoại (ngoại lệ không cần duyệt, 08/10/2026);
    # `files_list`/`files_read` là R (đọc và ghi là tool riêng).
    # `plan_update` (Spec 062) W: chỉ ghi kế hoạch của chính run, không có grant riêng (quyền = agent.execute ∩ bind).
    # Spec 063 §3: `routine_create`/`routine_update`/`routine_delete` W (requester duyệt như effect); `notify` W (chỉ gửi
    # cho requester, có trần mỗi run). Không grant riêng: quyền = agent.execute ∩ bind ∩ quyền routine của requester.
    # Spec 065: `ticket_create`/`ticket_comment`/`ticket_update_status` W (ghi ticket thay requester, quyền ticket của
    # requester kiểm ở service), `template_update` W (luôn thẻ duyệt của người); không grant riêng.
    ticket_writes = {"ticket_create", "ticket_comment", "ticket_update_status", "template_update"}
    assert all(d.risk_tier is ToolRiskTier.R for tool_id, d in BUILTIN_TOOL_DEFINITIONS.items()
               # `artifact_render` W như files_save: tạo file thẻ mới của hội thoại (bản thử Intelligent UI).
               if tool_id not in {"memory", "template_request_change", "files_save", "artifact_render", "plan_update",
                                  "routine_create",
                                  "routine_update", "routine_delete", "notify", "browser", "computer", *ticket_writes})
    # Spec 170: nội dung trang/màn hình là input bên ngoài (RX); hành động hệ quả dừng chờ người duyệt (Spec 172).
    assert all(BUILTIN_TOOL_DEFINITIONS[tool].risk_tier is ToolRiskTier.RX for tool in ("browser", "computer"))
    assert all(BUILTIN_TOOL_DEFINITIONS[tool].risk_tier is ToolRiskTier.W for tool in ticket_writes)
    assert all(BUILTIN_TOOL_DEFINITIONS[tool].required_actions == ()
               for tool in ("routine_list", "routine_create", "routine_update", "routine_delete", "notify",
                            "ticket_create", "ticket_list", "ticket_read", "ticket_comment", "ticket_update_status",
                            "template_read", "trace_read", "template_update", "admin_overview", "run_list",
                            "approval_list", "connector_status", "audit_search"))
    assert BUILTIN_TOOL_DEFINITIONS["plan_update"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["plan_update"].required_actions == ()
    assert BUILTIN_TOOL_DEFINITIONS["memory"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["template_request_change"].risk_tier is ToolRiskTier.W
    assert BUILTIN_TOOL_DEFINITIONS["files_save"].risk_tier is ToolRiskTier.W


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
