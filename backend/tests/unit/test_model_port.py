"""Adapter model trên agent của Template `_sample`; không gọi mạng.

Adapter dữ liệu nằm ở source registry của Template (`test_evidence_viewer`, `test_knowledge_router`).
"""

import json

from tests.sandbox_support import request_context, request_text
from pathlib import Path

import pytest

from agents.registry import AgentConfig, UnknownAgent, UnknownModelRef
from agents.snapshot import TemplatePin
from harness.runtime.openai_model import OpenAIModelPort, _Decision
from harness.runtime.types import ModelContext
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.runtime import TemplateAgentRegistry
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
ORCH, ANALYST, READER = "sample-orchestrator", "stock-analyst", "policy-reader"
CONTEXT = ModelContext(run_id="run-1", agent_id=ORCH, phase="act", objective="phân tích", scope_ref="scope-1")


@pytest.fixture
def registry():
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


class FakeResponses:
    """Client giả: ghi lại tham số gọi và trả về decision dựng sẵn."""

    def __init__(self, decision, error: Exception | None = None):
        self.decision = decision
        self.error = error
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error

        class Response:
            output_parsed = self.decision
            usage = None

        return Response()


class FakeClient:
    def __init__(self, responses):
        self.responses = responses


def decision(**overrides) -> _Decision:
    body = {
        "outcome_kind": "final",
        "delegations": None,
        "tool": None,
        "tool_id": None,
        "tool_args_json": None,
        "metric_query": None,
        "knowledge_query": None,
        "wait_reason": None,
        "report": None,
        "proposal": None,
        "summary": "xong",
        "step_description": None,
        "approval_reason": None,
        "step_action": None,
        "failure_code": None,
        "failure_message": None,
        "debate_question": None,
        "consensus": None,
        "agreed_points": None,
        "open_points": None,
        "disputed_points": None,
        "recommendation": None,
        "conclusion": None,
        "debate_limitations": None,
    }
    return _Decision.model_validate({**body, **overrides})


def port(registry, responses):
    return OpenAIModelPort(
        FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30
    )


def test_template_agents_map_to_runtime_configs(registry):
    agents = registry.agents()
    assert set(agents) == {ORCH, ANALYST, READER}
    coordinator = agents[ORCH]
    assert set(coordinator.delegate_agent_ids) == {ANALYST, READER}
    assert agents[ANALYST].delegate_agent_ids == ()
    assert registry.binding_for_agent(ORCH).model  # model_ref phải có trong catalog
    with pytest.raises(UnknownAgent):
        registry.get("agent-khong-co")
    with pytest.raises(UnknownModelRef):
        registry.model_binding("model-khong-co")


def test_config_version_changes_with_content():
    base = AgentConfig(
        agent_id="a",
        display_name="A",
        role="r",
        model_ref="m",
        instructions="x",
    )
    assert base.config_version == base.model_copy().config_version
    assert base.config_version != base.model_copy(update={"instructions": "y"}).config_version


def test_model_call_uses_agent_instructions_and_pinned_model(registry):
    responses = FakeResponses(decision())
    result = port(registry, responses).decide(CONTEXT)

    call = responses.calls[0]
    assert result.outcome_kind == "final"
    assert call["model"] == registry.binding_for_agent(ORCH).model
    assert registry.get(ORCH).instructions.strip().splitlines()[0] in call["instructions"]
    assert ANALYST in call["instructions"]
    assert call["max_output_tokens"] == 1000 and call["timeout"] == 30
    assert "scope_ref" not in request_context(call)  # scope là chuyện của policy
    # Spec 041 §3: phase ở message developer cuối input, không ở system instructions (prefix ổn định).
    assert call["input"][-1]["role"] == "developer" and "Bước hiện tại: act" in request_text(call)
    assert "Bước hiện tại: act" not in call["instructions"]


def test_provider_error_becomes_failure_outcome_not_exception(registry):
    result = port(registry, FakeResponses(None, error=RuntimeError("provider down"))).decide(CONTEXT)
    assert result.outcome_kind == "failure" and result.code == "model_call_failed"


def test_invalid_model_output_becomes_failure(registry):
    # wait_reason=approval nhưng thiếu proposal: vi phạm contract outcome.
    result = port(registry, FakeResponses(decision(outcome_kind="human_request", wait_reason="approval"))).decide(
        CONTEXT
    )
    assert result.outcome_kind == "failure" and result.code == "model_output_invalid"


def test_delegate_outcome_is_mapped(registry):
    delegations = [
        {
            "delegation_key": "metrics",
            "target_agent_id": ANALYST,
            "objective": "lấy số liệu",
            "input_refs": [],
            "allowed_scope_ref": "model-noi-lung-tung",
        }
    ]
    result = port(registry, FakeResponses(decision(outcome_kind="delegate", delegations=delegations))).decide(
        CONTEXT
    )
    assert result.outcome_kind == "delegate"
    assert [a.delegation_key for a in result.assignments] == ["metrics"]


def test_step_approval_outcome_is_mapped_with_concrete_action(registry):
    """Phase H: model xin duyệt một bước; hành động cụ thể lấy từ field tool/delegations sẵn có."""
    responses = FakeResponses(decision(
        outcome_kind="step_approval", step_description="Đọc số liệu kho-a", approval_reason="Dữ liệu nhạy cảm",
        step_action="tool_request", tool="knowledge_search",
        knowledge_query={"query": "quy định", "corpus_refs": [], "filter_refs": []}, summary=None))
    result = port(registry, responses).decide(CONTEXT)
    assert (result.outcome_kind, result.description, result.reason) == (
        "step_approval", "Đọc số liệu kho-a", "Dữ liệu nhạy cảm")
    assert result.action.outcome_kind == "tool_request" and result.action.knowledge_query.query == "quy định"
    # Port chỉ map; graph trả lại bước chỉ đọc cho model sửa (AB-04, test_step_approval). Prompt chỉ mời xin duyệt
    # bước rủi ro, không mời xin duyệt khi "chưa rõ" hay bước chỉ đọc; nêu rõ chỉ dùng tool trong danh sách (AB-21).
    instructions = responses.calls[0]["instructions"]
    assert "step_approval" in instructions and "rủi ro hoặc chưa rõ" not in instructions
    assert "Không xin duyệt bước chỉ đọc" in instructions and "Chỉ gọi tool trong danh sách này" in instructions

    described = port(registry, FakeResponses(decision(
        outcome_kind="step_approval", step_description="Gửi báo cáo cuối", approval_reason="Chưa chắc kết luận",
        summary=None))).decide(CONTEXT)
    assert described.outcome_kind == "step_approval" and described.action is None
    # Thiếu mô tả/lý do: outcome sai hình dạng thành failure, không dừng chờ duyệt rỗng.
    blank = port(registry, FakeResponses(decision(outcome_kind="step_approval", step_description=" ",
                                                  approval_reason=None, summary=None))).decide(CONTEXT)
    assert blank.outcome_kind == "failure" and blank.code == "model_output_invalid"


def test_tool_request_drops_query_of_the_other_tool(registry):
    """Envelope phẳng bắt model điền cả hai query; query thừa của tool kia không làm hỏng lượt."""
    metric_query = {"metric_id": "ton-kho", "window_start": "2026-09-08", "window_end": "2026-09-10",
                    "dimensions": [{"name": "kho", "values": ["HCM-01"]}], "baseline_ref": None}
    result = port(registry, FakeResponses(decision(
        outcome_kind="tool_request", tool="metrics_query", metric_query=metric_query, summary=None,
        knowledge_query={"query": "", "corpus_refs": [], "filter_refs": []}))).decide(CONTEXT)
    assert result.outcome_kind == "tool_request" and result.knowledge_query is None
    assert result.metric_query.dimensions == {"kho": ["HCM-01"]}


KNOWLEDGE = {"query": "xe hết hạn đăng kiểm xử lý thế nào", "corpus_refs": ["gsm-doi-xe"], "filter_refs": []}


@pytest.mark.parametrize("confused", [
    {"outcome_kind": "tool_call", "tool": "knowledge_search"},
    {"outcome_kind": "tool_call", "tool_id": "knowledge_search"},
    {"outcome_kind": "tool_request", "tool": None},
])
def test_builtin_tool_confused_with_connector_call_is_normalized(registry, confused):
    """Trace 01/10: model gọi knowledge_search bằng tool_call, hoặc tool_request quên `tool` — ý định không mơ hồ
    (đúng một query) thì quy về tool_request của tool built-in thay vì làm hỏng lượt."""
    result = port(registry, FakeResponses(decision(
        **confused, knowledge_query=KNOWLEDGE, summary=None))).decide(CONTEXT)
    assert result.outcome_kind == "tool_request" and result.tool == "knowledge_search"
    assert list(result.knowledge_query.corpus_refs) == ["gsm-doi-xe"]


def test_connector_tool_call_with_stray_builtin_tool_field_stays_a_tool_call(registry):
    """Trace 01/10 (sau bản sửa đầu): tool_call `fleet_describe_vehicles` kèm `tool=metrics_query` thừa không được bị đổi
    thành tool_request metrics_query."""
    result = port(registry, FakeResponses(decision(
        outcome_kind="tool_call", tool="metrics_query", tool_id="fleet_describe_vehicles", tool_args_json="{}",
        summary=None))).decide(CONTEXT)
    assert result.outcome_kind == "tool_call" and result.tool_id == "fleet_describe_vehicles"


def test_tool_request_without_tool_and_two_queries_stays_invalid(registry):
    metric_query = {"metric_id": "ton-kho", "window_start": "2026-09-08", "window_end": "2026-09-10",
                    "dimensions": [], "baseline_ref": None}
    result = port(registry, FakeResponses(decision(
        outcome_kind="tool_request", tool=None, metric_query=metric_query, knowledge_query=KNOWLEDGE,
        summary=None))).decide(CONTEXT)
    assert result.outcome_kind != "tool_request"


def test_invalid_output_message_names_field_and_is_logged(registry, caplog):
    import logging

    with caplog.at_level(logging.WARNING, logger="cai.model"):
        result = port(registry, FakeResponses(decision(
            outcome_kind="human_request", wait_reason="input", summary=" "))).decide(CONTEXT)
    assert result.code == "model_output_invalid"
    assert result.message.startswith("1 lỗi validate outcome: human_request: ")
    assert "wait_reason=input cần câu hỏi" in result.message
    assert any("wait_reason=input cần câu hỏi" in record.getMessage() for record in caplog.records)


def test_decision_schema_documents_fields_per_outcome_kind():
    properties = _Decision.model_json_schema()["properties"]
    assert "knowledge_search" in properties["tool"]["description"]
    assert "wait_reason=input" in properties["summary"]["description"]


def test_plan_proposal_is_mapped_and_planning_block_only_when_enabled(registry):
    """Spec 042: envelope `_Decision` mang kế hoạch (plan_title/plan_steps…); chỉ dẫn kế hoạch chỉ có khi agent bind
    tool `plan_update` (Spec 062 sửa đổi 10/10/2026) và chỉ mô tả cơ chế; delegation mang `plan_step_id`."""
    from harness.runtime.types import PlanningOption

    steps = [{"step_id": "s1", "title": "Đọc số liệu", "agent_ref": ANALYST, "expected_output": "bảng số"},
             {"step_id": "s2", "title": "Tổng hợp", "agent_ref": None, "expected_output": ""}]
    responses = FakeResponses(decision(outcome_kind="plan_proposal", summary=None, plan_title="Rà soát",
                                       plan_scope="kho mẫu", plan_steps=steps, plan_assumptions=["tổng hợp"],
                                       plan_open_questions=[]))
    planning = CONTEXT.model_copy(update={"planning": PlanningOption(revisions_left=3)})
    result = port(registry, responses).decide(planning)
    assert (result.outcome_kind, result.title, result.scope) == ("plan_proposal", "Rà soát", "kho mẫu")
    assert [(step.step_id, step.agent_ref) for step in result.steps] == [("s1", ANALYST), ("s2", None)]
    instructions = responses.calls[0]["instructions"]
    assert "plan_proposal" in instructions and "thẻ bước" in instructions and "từ 2 việc trở lên" not in instructions
    assert '"planning"' in request_text(responses.calls[0])

    plain = FakeResponses(decision(outcome_kind="final"))
    port(registry, plain).decide(CONTEXT)
    assert "planning: bạn được bind tool plan_update" not in plain.calls[0]["instructions"]
    assert '"planning"' not in request_text(plain.calls[0]) and '"plan"' not in request_text(plain.calls[0])
    # Kế hoạch trùng step_id: output sai contract → failure (graph cho model sửa một lần).
    dup = port(registry, FakeResponses(decision(outcome_kind="plan_proposal", summary=None, plan_title="x",
                                                plan_steps=[steps[0], steps[0]]))).decide(planning)
    assert dup.outcome_kind == "failure" and dup.code == "model_output_invalid"
    properties = _Decision.model_json_schema()["properties"]
    assert "plan_proposal" in properties["plan_steps"]["description"]
    delegation_fields = _Decision.model_json_schema()["$defs"]["DelegationRequest"]["properties"]
    assert "plan_step_id" in delegation_fields


# --- AB-19: reasoning effort theo model trong catalog ---


def _effort_registry(tmp_path, effort):
    models = tmp_path / "models.json"
    source = (REPO / "configs" / "models.json").read_text(encoding="utf-8")
    models.write_text(source.replace('"model": "gpt-5.6-luna",', f'"model": "gpt-5.6-luna", "reasoning_effort": '
                                     f'{json.dumps(effort)},', 1), encoding="utf-8")
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, models, revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def test_reasoning_effort_from_catalog_is_sent_and_dropped_once_rejected(tmp_path):
    import httpx
    from openai import BadRequestError

    registry = _effort_registry(tmp_path, "medium")
    binding = registry.binding_for_agent(ORCH)
    assert binding.reasoning_effort == "medium" and binding.model_dump()["reasoning_effort"] == "medium"

    class Responses(FakeResponses):
        def parse(self, **kwargs):
            if "effort" in (kwargs.get("reasoning") or {}):
                self.calls.append(dict(kwargs))
                raise BadRequestError("Unsupported value: 'reasoning.effort' does not support 'medium' with this "
                                      "model.", response=httpx.Response(400, request=httpx.Request(
                                          "POST", "https://example.invalid")), body=None)
            return super().parse(**kwargs)

        def stream(self, **kwargs):
            raise AssertionError("không stream khi không xin tóm tắt")

    responses = Responses(decision(summary="ok"))
    port = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=10, request_timeout_seconds=1)
    assert port.decide(CONTEXT).summary == "ok"
    # Lần đầu gửi effort, bị từ chối → gọi lại không có tham số; lượt sau không gửi lại (nhớ theo model).
    assert [call.get("reasoning") for call in responses.calls] == [{"effort": "medium"}, None]
    port.decide(CONTEXT)
    assert len(responses.calls) == 3 and responses.calls[-1].get("reasoning") is None


def test_reasoning_effort_is_validated_and_absent_by_default(tmp_path, registry):
    from pydantic import ValidationError

    from agents.registry import ModelBinding

    assert "reasoning_effort" not in registry.binding_for_agent(ORCH).model_dump()  # digest snapshot không đổi
    with pytest.raises(ValidationError):
        ModelBinding(provider="openai", model="m", reasoning_effort="extreme")
    responses = FakeResponses(decision(summary="ok"))
    OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=10, request_timeout_seconds=1).decide(CONTEXT)
    assert "reasoning" not in responses.calls[0]


# --- Spec 054 §8: reasoning effort theo agent ---


def _agent_effort_registry(models_file: Path, effort: str | None):
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    agents = tuple(agent.model_copy(update={"reasoning_effort": effort}) if agent.member_id == ORCH else agent
                   for agent in template.agents)
    template = template.model_copy(update={"agents": agents})
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, models_file, revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def test_agent_reasoning_effort_overrides_catalog_and_is_pinned_in_config(tmp_path):
    _effort_registry(tmp_path, "medium")  # catalog khai medium cho model của ORCH
    registry = _agent_effort_registry(tmp_path / "models.json", "high")
    config = registry.get(ORCH)
    assert config.reasoning_effort == "high" and config.model_dump()["reasoning_effort"] == "high"
    responses = FakeResponses(decision(summary="ok"))
    OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=10, request_timeout_seconds=1).decide(CONTEXT)
    assert responses.calls[0]["reasoning"] == {"effort": "high"}
    assert registry.get(ANALYST).reasoning_effort is None  # agent không khai: theo catalog


def test_agent_reasoning_effort_without_catalog_value_and_absent_keeps_digest():
    registry = _agent_effort_registry(REPO / "configs" / "models.json", "low")
    responses = FakeResponses(decision(summary="ok"))
    OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=10, request_timeout_seconds=1).decide(CONTEXT)
    assert responses.calls[0]["reasoning"] == {"effort": "low"}
    plain = _agent_effort_registry(REPO / "configs" / "models.json", None)
    # Không khai thì không ghi vào snapshot/Template (digest giữ nguyên như trước Spec 054).
    assert "reasoning_effort" not in plain.get(ORCH).model_dump()
    assert all("reasoning_effort" not in agent.model_dump() for agent in plain.template.agents)


def test_template_agent_reasoning_effort_is_validated():
    from pydantic import ValidationError

    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    member = next(agent for agent in template.agents if agent.member_id == ORCH)
    with pytest.raises(ValidationError):
        type(member).model_validate(member.model_dump() | {"reasoning_effort": "extreme"})
    assert type(member).model_validate(member.model_dump() | {"reasoning_effort": "minimal"}).reasoning_effort == "minimal"
