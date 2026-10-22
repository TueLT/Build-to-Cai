"""Run dài (Spec 125): output chạm trần token của lượt được báo đúng lý do (§3) — Responses API kết thúc stream bằng
`response.incomplete` (SDK `openai` thật trên fixture SSE), Claude dừng với `stop_reason: max_tokens`; model chính hết
thời gian chờ thì chuyển ngay sang model dự phòng (§4). Không gọi mạng."""

from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

from agents.snapshot import TemplatePin
from harness.coordination.graphs import _retry_notice
from harness.runtime.answer_stream import answer_sink
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.provider_errors import TransientPolicy
from harness.runtime.providers import ProviderRouter
from harness.runtime.transcript import transcript_capture
from harness.runtime.types import MODEL_OUTPUT_INVALID, PROVIDER_BACKOFF, FailureOutcome, FinalOutcome, ModelContext
from template.loader import template_digest
from template.runtime import TemplateAgentRegistry
from tests.provider_support import Reply, Script
from tests.sandbox_support import FakeOpenAI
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


class ClaudeOnly:
    def __init__(self, registry):
        self._registry = registry

    def __getattr__(self, name):
        return getattr(self._registry, name)

    def model_binding(self, model_ref):
        return self._registry.model_binding("model-claude-sonnet")


def context():
    return ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")


def port(registry, router):
    return OpenAIModelPort(None, registry, router=router, max_output_tokens=1000, request_timeout_seconds=30,
                           protocol="native", transient=NO_WAIT)


def assert_truncated(outcome):
    assert isinstance(outcome, FailureOutcome) and outcome.code == MODEL_OUTPUT_INVALID
    assert "1000 token output" in outcome.message and "Viết ngắn lại" in outcome.message
    # Graph trả câu này cho model sửa một lần (cùng đường với output sai contract).
    notice = _retry_notice(outcome.model_dump(mode="json"))
    assert "không hợp lệ" in notice and "bị cắt" in notice


def test_openai_turn_cut_at_the_output_cap_is_reported_as_truncated(registry, caplog):
    script = Script(Reply.stream("openai_responses_incomplete.sse"))
    with transcript_capture() as published:
        outcome = port(registry, ProviderRouter(openai=script.openai())).decide(context())
    assert_truncated(outcome)
    (sent,) = script.sent
    assert sent.path.endswith("/responses") and sent.body["stream"] is True
    assert sent.body["max_output_tokens"] == 1000
    assert "output_truncated" in caplog.text
    # Lời gọi dở dang nằm trong transcript và nhận `not_executed` ở lượt sau (không chạy).
    assert published[-1]["pending"] == [{"call_id": "call_fixture_01", "name": "final_answer"}]


def test_claude_turn_stopped_by_max_tokens_is_reported_as_truncated(registry):
    script = Script(Reply.stream("anthropic_max_tokens.sse"))
    router = ProviderRouter(openai=FakeOpenAI(), anthropic=script.anthropic())
    assert_truncated(port(ClaudeOnly(registry), router).decide(context()))
    assert script.sent[0].body["max_tokens"] == 1000


def timeout_error(*_):
    raise openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.fixture.test"))


def test_timeout_on_the_primary_fails_over_at_once_when_a_fallback_exists(registry):
    primary = FakeOpenAI()
    primary.responses.handler = timeout_error
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    steps: list = []
    router = ProviderRouter(openai=primary, anthropic=script.anthropic())
    port_ = OpenAIModelPort(None, registry, router=router, max_output_tokens=1000, request_timeout_seconds=30,
                            protocol="native", transient=NO_WAIT,
                            trace=lambda name, inputs, outputs, **_: steps.append((name, dict(inputs), dict(outputs))))
    assert port_.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert len(primary.responses.calls) == 1  # không chờ thêm 2 lần timeout trên model đang im lặng
    assert ("model.failover", {"from": "openai/gpt-5.6-luna", "error": "APITimeoutError"},
            {"to": "anthropic/claude-sonnet-5-5"}) in steps


def test_timeout_without_a_fallback_still_retries_then_waits_for_the_provider(registry):
    primary = FakeOpenAI()
    primary.responses.handler = timeout_error
    outcome = port(registry, ProviderRouter(openai=primary)).decide(context())
    assert isinstance(outcome, FailureOutcome) and outcome.code == PROVIDER_BACKOFF
    assert len(primary.responses.calls) == 3


class Stalled:
    """Stream của OpenAI phát một phần `summary` của final_answer rồi im lặng quá timeout."""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        yield SimpleNamespace(type="response.output_item.added", output_index=0,
                              item=SimpleNamespace(type="function_call", name="final_answer"))
        yield SimpleNamespace(type="response.function_call_arguments.delta", output_index=0,
                              delta='{"summary": "Bản nháp dở')
        timeout_error()


class RestartableSink:
    def __init__(self):
        self.events: list[tuple[str, str]] = []

    def emit(self, text):
        self.events.append(("emit", text))

    def restart(self):
        self.events.append(("restart", ""))

    def finish(self, *, final):
        self.events.append(("finish", str(final)))


def test_failover_after_partial_stream_drops_the_primary_text_before_the_fallback_streams(registry):
    primary = FakeOpenAI()
    primary.responses.stream = lambda **_: Stalled()
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    sink = RestartableSink()
    with answer_sink(sink):
        outcome = port(registry, ProviderRouter(openai=primary, anthropic=script.anthropic())).decide(context())
    assert outcome == FinalOutcome(summary="FIXTURE xong")
    kinds = [kind for kind, _ in sink.events]
    assert kinds.index("restart") > kinds.index("emit")  # phần tạm của OpenAI bỏ trước khi Claude phát
    restart = kinds.index("restart")
    assert "".join(text for kind, text in sink.events[:restart] if kind == "emit") == "Bản nháp dở"
    assert "".join(text for kind, text in sink.events[restart:] if kind == "emit") == "FIXTURE xong"


def test_unusable_key_switches_without_touching_the_answer_stream(registry):
    primary = FakeOpenAI()

    def rejected(_request):
        response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.fixture.test"))
        raise openai.AuthenticationError("FIXTURE", response=response, body={"error": {"code": "invalid_api_key"}})

    primary.responses.handler = rejected
    sink = RestartableSink()
    with answer_sink(sink):
        outcome = port(registry, ProviderRouter(openai=primary, anthropic=Script(
            Reply.stream("anthropic_tool_use.sse")).anthropic())).decide(context())
    assert outcome == FinalOutcome(summary="FIXTURE xong")
    assert "restart" not in [kind for kind, _ in sink.events]
