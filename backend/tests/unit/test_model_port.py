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
from template.loader import load_template_dir, template_digest
from template.runtime import TemplateAgentRegistry

REPO = Path(__file__).resolve().parents[3]
ORCH, ANALYST, READER = "sample-orchestrator", "stock-analyst", "policy-reader"
CONTEXT = ModelContext(run_id="run-1", agent_id=ORCH, phase="act", objective="phân tích", scope_ref="scope-1")


@pytest.fixture
def registry():
    template = load_template_dir(REPO / "templates" / "_sample")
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
        step_action="tool_request", tool="retrieve_evidence",
        knowledge_query={"query": "quy định", "corpus_refs": [], "filter_refs": []}, summary=None))
    result = port(registry, responses).decide(CONTEXT)
    assert (result.outcome_kind, result.description, result.reason) == (
        "step_approval", "Đọc số liệu kho-a", "Dữ liệu nhạy cảm")
    assert result.action.outcome_kind == "tool_request" and result.action.knowledge_query.query == "quy định"
    assert "step_approval" in responses.calls[0]["instructions"]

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
        outcome_kind="tool_request", tool="read_metrics", metric_query=metric_query, summary=None,
        knowledge_query={"query": "", "corpus_refs": [], "filter_refs": []}))).decide(CONTEXT)
    assert result.outcome_kind == "tool_request" and result.knowledge_query is None
    assert result.metric_query.dimensions == {"kho": ["HCM-01"]}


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
    assert "retrieve_evidence" in properties["tool"]["description"]
    assert "wait_reason=input" in properties["summary"]["description"]
