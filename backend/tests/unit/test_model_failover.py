"""Lượt model trên chuỗi [model chính, *dự phòng] (Spec 120 §6, C2): OpenAI lỗi tạm thời hết retry, khóa không dùng được
hoặc mạch mở → lượt chạy trên Claude (SDK `anthropic` thật trên fixture SSE), transcript dựng lại theo model mới và
giữ nguyên cho lượt sau; protocol decision chỉ chạy OpenAI; từ chối của model không chuyển provider. Không gọi mạng."""

from pathlib import Path

import httpx
import openai
import pytest

from agents.snapshot import TemplatePin
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.provider_errors import TransientPolicy
from harness.runtime.providers import CircuitBreaker, CircuitPolicy, ProviderRouter
from harness.runtime.transcript import transcript_capture
from harness.runtime.types import PROVIDER_BACKOFF, FailureOutcome, FinalOutcome, ModelContext
from template.loader import template_digest
from template.runtime import TemplateAgentRegistry
from tests.provider_support import Reply, Script
from tests.sandbox_support import FakeOpenAI, function_call, native_response
from tests.template_fixtures import FIXTURE_TEMPLATES, load_template_dir

pytestmark = pytest.mark.goal("C2")

REPO = Path(__file__).resolve().parents[3]
ANALYST = "stock-analyst"  # model-specialist (gpt-5.6-luna) → dự phòng model-claude-sonnet
NO_WAIT = TransientPolicy(sleep=lambda _: None, random=lambda: 0.0)


@pytest.fixture
def registry():
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def context(**changes):
    return ModelContext(**{**dict(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s"),
                           **changes})


def connection_error(*_):
    raise openai.APIConnectionError(request=httpx.Request("POST", "https://api.openai.fixture.test"))


def auth_error(*_):
    response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.fixture.test"))
    raise openai.AuthenticationError("FIXTURE", response=response, body={"error": {"code": "invalid_api_key"}})


def build(registry, primary: FakeOpenAI, script: Script | None, *, protocol="native", breaker=None, steps=None):
    router = ProviderRouter(openai=primary, anthropic=script.anthropic() if script is not None else None,
                            breaker=breaker or CircuitBreaker())
    trace = (lambda name, inputs, outputs, **_: steps.append((name, dict(inputs), dict(outputs)))) \
        if steps is not None else None
    return OpenAIModelPort(None, registry, router=router, max_output_tokens=1000, request_timeout_seconds=30,
                           protocol=protocol, transient=NO_WAIT, trace=trace), router


def test_transient_outage_fails_over_to_claude_within_the_turn(registry):
    primary = FakeOpenAI()
    primary.responses.handler = connection_error
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    steps: list = []
    port, _ = build(registry, primary, script, steps=steps)
    with transcript_capture() as published:
        outcome = port.decide(context())
    assert outcome == FinalOutcome(summary="FIXTURE xong")
    assert len(primary.responses.calls) == 3  # hết 3 lần thử trong lượt (Spec 051) rồi mới chuyển
    (sent,) = script.sent
    assert sent.body["model"] == "claude-sonnet-5-5"
    # Claude không ép tool được: ràng buộc nằm trong chỉ dẫn bước (system cuối).
    assert sent.body["messages"][-1]["role"] == "system"
    assert "bắt buộc gọi ít nhất một function" in sent.body["messages"][-1]["content"][0]["text"]
    assert ("model.failover", {"from": "openai/gpt-5.6-luna", "error": "APIConnectionError"},
            {"to": "anthropic/claude-sonnet-5-5"}) in steps
    transcript = published[-1]
    assert transcript["model"] == "anthropic/claude-sonnet-5-5"
    replay = [entry["i"] for entry in transcript["entries"] if entry.get("o")]
    assert [item.get("type") or item["role"] for item in replay] == ["reasoning", "assistant", "function_call"]
    assert replay[0]["block"]["signature"] == "FIXTURE-signature-AAA"


def test_run_stays_on_the_fallback_and_the_next_request_extends_the_previous_one(registry):
    primary = FakeOpenAI()
    primary.responses.handler = connection_error
    script = Script(Reply.stream("anthropic_two_calls.sse"), Reply.stream("anthropic_tool_use.sse"))
    port, _ = build(registry, primary, script)
    with transcript_capture() as published:
        port.decide(context())
    following = context(transcript=published[-1])
    primary.responses.handler = None  # model chính đã hồi: run vẫn ở lại Claude
    with transcript_capture() as published:
        outcome = port.decide(following)
    assert outcome == FinalOutcome(summary="FIXTURE xong")
    assert len(primary.responses.calls) == 3
    first, second = script.sent
    # Input chỉ nối thêm (prompt cache và chữ ký thinking của lượt trước còn hiệu lực).
    assert second.body["messages"][: len(first.body["messages"])] == first.body["messages"]
    added = second.body["messages"][len(first.body["messages"]):]
    assert [message["role"] for message in added] == ["assistant", "user", "system"]
    assert [block["type"] for block in added[0]["content"]] == ["thinking", "tool_use", "tool_use"]
    assert [block["tool_use_id"] for block in added[1]["content"][:2]] == ["toolu_fixture_a", "toolu_fixture_b"]
    assert published[-1]["pending"] == [{"call_id": "toolu_fixture_01", "name": "final_answer", "handled": True}]


def test_unusable_key_fails_over_without_retrying(registry):
    primary = FakeOpenAI()
    primary.responses.handler = auth_error
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    port, router = build(registry, primary, script)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert len(primary.responses.calls) == 1
    assert router.breaker.state("openai/gpt-5.6-luna@deployment") == "open"


def test_open_circuit_skips_the_primary_model(registry):
    primary = FakeOpenAI()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=1))
    breaker.failure("openai/gpt-5.6-luna@deployment")
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    port, _ = build(registry, primary, script, breaker=breaker)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert primary.responses.calls == []


def test_circuit_opened_by_other_runs_moves_the_turn_on_before_the_retries_run_out(registry):
    primary = FakeOpenAI()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=1))

    def fail(_):
        breaker.failure("openai/gpt-5.6-luna@deployment")  # run khác cùng process làm mạch mở
        connection_error()

    primary.responses.handler = fail
    port, _ = build(registry, primary, Script(Reply.stream("anthropic_tool_use.sse")), breaker=breaker)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert len(primary.responses.calls) == 1


def test_without_a_usable_fallback_the_run_waits_for_the_provider(registry):
    primary = FakeOpenAI()
    primary.responses.handler = connection_error
    port, _ = build(registry, primary, None)  # worker không có khóa Anthropic
    outcome = port.decide(context())
    assert isinstance(outcome, FailureOutcome) and outcome.code == PROVIDER_BACKOFF
    assert len(primary.responses.calls) == 3


def test_decision_protocol_runs_only_on_openai(registry):
    primary = FakeOpenAI()
    primary.responses.handler = connection_error
    script = Script()
    port, _ = build(registry, primary, script, protocol="decision")
    outcome = port.decide(context())
    assert isinstance(outcome, FailureOutcome) and outcome.code == PROVIDER_BACKOFF
    assert script.sent == []


def test_refusal_is_the_turn_result_not_a_reason_to_switch_provider(registry):
    primary = FakeOpenAI()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=1))
    breaker.failure("openai/gpt-5.6-luna@deployment")
    script = Script(Reply.stream("anthropic_refusal.sse"))
    port, _ = build(registry, primary, script, breaker=breaker)
    outcome = port.decide(context())
    assert outcome == FailureOutcome(code="model_refused", message="anthropic/claude-sonnet-5-5: cyber")


class ClaudeOnly:
    """Registry của test: agent dùng thẳng model Claude (không dự phòng)."""

    def __init__(self, registry):
        self._registry = registry

    def __getattr__(self, name):
        return getattr(self._registry, name)

    def model_binding(self, model_ref):
        return self._registry.model_binding("model-claude-sonnet")


def test_primary_model_without_credentials_fails_clearly(registry):
    port, _ = build(ClaudeOnly(registry), FakeOpenAI(), None)
    outcome = port.decide(context())
    assert outcome == FailureOutcome(code="model_unavailable",
                                     message="anthropic/claude-sonnet-5-5: model chưa cấu hình provider trên worker")


def test_claude_as_the_primary_model_runs_native_turns(registry):
    script = Script(Reply.stream("anthropic_two_calls.sse"))
    port, _ = build(ClaudeOnly(registry), FakeOpenAI(), script)
    outcome = port.decide(context())
    assert outcome.outcome_kind == "tool_batch" and outcome.call_refs == ["toolu_fixture_a", "toolu_fixture_b"]


def test_without_a_router_the_single_client_serves_every_binding(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: native_response(
        function_call("final_answer", {"summary": "FIXTURE", "report": None}, "c1"))
    port = OpenAIModelPort(client, registry, max_output_tokens=1000, request_timeout_seconds=30, protocol="native")
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE")
    assert "bắt buộc gọi" not in client.responses.calls[0]["input"][-1]["content"][0]["text"]
