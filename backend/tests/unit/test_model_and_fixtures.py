"""Adapter model và adapter dữ liệu fixture; không gọi mạng."""

import json
from datetime import date
from pathlib import Path

import pytest

from agents.registry import AgentConfig, FileAgentRegistry, UnknownAgent, UnknownModelRef
from harness.runtime.openai_model import OpenAIModelPort, _Decision
from harness.runtime.types import KnowledgeQuery, MetricQuery, ModelContext
from integrations.fixtures import FixtureKnowledgePort, FixtureMetricsPort

CONFIGS = Path(__file__).resolve().parents[3] / "configs"
CONTEXT = ModelContext(
    run_id="run-1", agent_id="agent-coordinator", phase="plan", objective="điều tra", scope_ref="scope-1"
)


@pytest.fixture
def registry():
    return FileAgentRegistry(CONFIGS / "agents", CONFIGS / "models.json")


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
        "metric_query": None,
        "knowledge_query": None,
        "wait_reason": None,
        "report": None,
        "proposal": None,
        "summary": "xong",
        "failure_code": None,
        "failure_message": None,
    }
    return _Decision.model_validate({**body, **overrides})


def port(registry, responses):
    return OpenAIModelPort(
        FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30
    )


def test_seed_agent_configs_are_valid(registry):
    agents = registry.agents()
    assert set(agents) == {"agent-headline", "agent-coordinator", "agent-sharepoint-specialist", "agent-kb-specialist"}
    coordinator = agents["agent-coordinator"]
    assert coordinator.delegation_role == "coordinator"
    assert set(coordinator.delegate_agent_ids) == {"agent-sharepoint-specialist", "agent-kb-specialist"}
    assert registry.binding_for_agent("agent-coordinator").model  # model_ref phải có trong catalog
    with pytest.raises(UnknownAgent):
        registry.get("agent-khong-co")
    with pytest.raises(UnknownModelRef):
        registry.model_binding("model-khong-co")


def test_config_version_changes_with_content():
    base = AgentConfig(
        agent_id="a",
        display_name="A",
        role="r",
        delegation_role="specialist",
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
    assert call["model"] == registry.binding_for_agent("agent-coordinator").model
    assert "coordinator" in call["instructions"].lower()
    assert "agent-sharepoint-specialist" in call["instructions"]
    assert call["max_output_tokens"] == 1000 and call["timeout"] == 30
    assert "scope_ref" not in json.loads(call["input"])  # scope là chuyện của policy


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
            "target_agent_id": "agent-sharepoint-specialist",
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


def test_fixture_metrics_are_marked_synthetic_and_computed_from_rows():
    metrics = FixtureMetricsPort(CONFIGS / "fixtures" / "metrics.json")
    result = metrics.read_metrics(
        MetricQuery(
            metric_id="tai_xe_khong_hoat_dong",
            window_start=date(2026, 9, 17),
            window_end=date(2026, 9, 18),
            region_ids=["khu-vuc-a"],
        ),
        scope_ref="scope-1",
    )
    assert result.status == "ok" and result.value == 535.0  # 260 + 275, tính từ bảng
    assert result.source_refs[0].synthetic and result.source_refs[0].provider == "fixture"
    assert any("mô phỏng" in item for item in result.limitations)


def test_fixture_ports_respect_execution_scope():
    def deny_all(*_):
        return False

    metrics = FixtureMetricsPort(CONFIGS / "fixtures" / "metrics.json", deny_all)
    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json", deny_all)
    metric_result = metrics.read_metrics(
        MetricQuery(
            metric_id="tai_xe_khong_hoat_dong",
            window_start=date(2026, 9, 17),
            window_end=date(2026, 9, 18),
            region_ids=[],
        ),
        scope_ref="scope-1",
    )
    knowledge_result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="định nghĩa", corpus_refs=["fixture-corpus-nghiep-vu"]), scope_ref="scope-1"
    )
    assert metric_result.status == "denied" and metric_result.value is None
    assert knowledge_result.status == "denied" and knowledge_result.evidence == []


def test_fixture_knowledge_returns_cited_passages():
    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json")
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế không hoạt động nghỉ việc", corpus_refs=["fixture-corpus-nghiep-vu"]),
        scope_ref="scope-1",
    )
    assert result.status == "ok" and result.evidence
    assert all(item.source_ref.synthetic for item in result.evidence)


def test_empty_corpus_refs_means_all_allowed_but_legacy_adapter_fails_closed():
    # ADR 010 §12: bỏ trống corpus_refs = tìm mọi corpus được phép (router của org Template).
    assert KnowledgeQuery(query="evidence").corpus_refs == []
    # Adapter legacy không có danh sách corpus theo agent nên vẫn từ chối danh sách rỗng.
    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json", lambda *_: True)
    result = knowledge.retrieve_evidence(KnowledgeQuery(query="tài xế", corpus_refs=[]), scope_ref="scope-1")
    assert result.status == "denied" and result.evidence == []


def test_allowed_unrelated_corpus_cannot_return_fixture_documents():
    knowledge = FixtureKnowledgePort(
        CONFIGS / "fixtures" / "knowledge.json",
        lambda scope, action, resource_type, resource_id: resource_id == "other-corpus",
    )
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế", corpus_refs=["other-corpus"]), scope_ref="scope-1"
    )
    assert result.status == "no_evidence" and result.evidence == []


def test_mixed_corpus_request_cannot_read_denied_fixture_corpus():
    calls = []

    def check(scope, action, resource_type, resource_id):
        calls.append((scope, action, resource_type, resource_id))
        return resource_id == "other-corpus"

    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json", check)
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế", corpus_refs=["other-corpus", "fixture-corpus-nghiep-vu"]),
        scope_ref="scope-1",
    )
    assert result.status == "denied" and result.evidence == []
    assert calls[-1] == ("scope-1", "knowledge.retrieve", "knowledge", "fixture-corpus-nghiep-vu")


def test_document_level_deny_filters_individual_evidence():
    """Corpus allowed nhưng một document bị deny → document đó bị loại, phần còn lại vẫn trả."""

    def check(scope, action, resource_type, resource_id):
        # Corpus OK; nhưng document fixture-ban-tin-thoi-tiet bị chặn ở source.read
        if action == "knowledge.retrieve":
            return True
        if action == "source.read" and resource_id == "fixture-ban-tin-thoi-tiet":
            return False
        return True

    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json", check)
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế không hoạt động mưa", corpus_refs=["fixture-corpus-nghiep-vu"]),
        scope_ref="scope-1",
    )
    assert result.status == "ok"
    doc_ids = {item.source_ref.source_id for item in result.evidence}
    assert "fixture-ban-tin-thoi-tiet" not in doc_ids
    assert any("thiếu quyền source.read" in lim for lim in result.limitations)


def test_all_documents_denied_returns_denied():
    """Corpus allowed, nhưng tất cả document khớp đều bị deny ở source.read → status=denied."""

    def check(scope, action, resource_type, resource_id):
        if action == "knowledge.retrieve":
            return True
        if action == "source.read":
            return False  # chặn mọi document
        return True

    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json", check)
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế", corpus_refs=["fixture-corpus-nghiep-vu"]),
        scope_ref="scope-1",
    )
    assert result.status == "denied" and result.evidence == []


def test_document_level_check_not_called_when_no_access_check():
    """Không có access_check → mọi document đều trả, không lỗi."""
    knowledge = FixtureKnowledgePort(CONFIGS / "fixtures" / "knowledge.json")
    result = knowledge.retrieve_evidence(
        KnowledgeQuery(query="tài xế không hoạt động", corpus_refs=["fixture-corpus-nghiep-vu"]),
        scope_ref="scope-1",
    )
    assert result.status == "ok" and result.evidence
    assert not any("thiếu quyền" in lim for lim in result.limitations)

