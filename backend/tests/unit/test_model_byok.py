"""Lượt model trên khóa riêng của org (Spec 121 §5, C3): router nhìn từ org dùng client của khóa org, mạch và bucket TPM
riêng theo khóa; khóa org hỏng thì provider đó tắt cho org (không dùng khóa deployment thay); provider từ chối khóa org
lúc chạy (401/403) thì khóa được đánh dấu hỏng; lượt sandbox hosted và lời gọi phụ của platform dùng khóa deployment.
Client giả, không gọi mạng."""

from dataclasses import dataclass, field
from pathlib import Path

import httpx
import openai
import pytest

from agents.registry import ModelBinding
from agents.snapshot import TemplatePin
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.provider_errors import TransientPolicy
from harness.runtime.providers import CircuitBreaker, ProviderNotConfigured, ProviderRouter
from harness.runtime.rate_limit import InMemoryRateLimiter, Reservation
from harness.runtime.types import FailureOutcome, FinalOutcome, ModelContext
from template.loader import template_digest
from template.runtime import TemplateAgentRegistry
from tests.provider_support import Reply, Script
from tests.sandbox_support import FakeOpenAI, function_call, native_response
from tests.template_fixtures import FIXTURE_TEMPLATES, load_template_dir

pytestmark = pytest.mark.goal("C3")

REPO = Path(__file__).resolve().parents[3]
ANALYST = "stock-analyst"  # model-specialist (gpt-5.6-luna) → dự phòng model-claude-sonnet
NO_WAIT = TransientPolicy(sleep=lambda _: None, random=lambda: 0.0)


@dataclass(frozen=True)
class Key:
    provider: str
    credential_id: str
    limiter_key: str
    api_key: str = field(repr=False)


OPENAI_KEY = Key("openai", "byok:org-a:aaaaaaaaaaaa", "byok:org-a:openai", "sk-org-a-openai-0000")
ANTHROPIC_KEY = Key("anthropic", "byok:org-a:bbbbbbbbbbbb", "byok:org-a:anthropic", "sk-ant-org-a-0000")


@pytest.fixture
def registry():
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def context(**changes):
    return ModelContext(**{**dict(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s"),
                           **changes})


def final(_request):
    return native_response(function_call("final_answer", {"summary": "FIXTURE xong", "report": None}, "c1"))


def auth_error(*_):
    response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.fixture.test"))
    raise openai.AuthenticationError("FIXTURE", response=response, body={"error": {"code": "invalid_api_key"}})


class Keys:
    """Client SDK theo khóa (key_factory của router) + ghi lại khóa nào được dựng client."""

    def __init__(self, **clients):
        self.clients = clients
        self.built: list[tuple[str, str]] = []

    def __call__(self, provider: str, api_key: str):
        self.built.append((provider, api_key))
        return self.clients[provider]


class RecordingLimiter(InMemoryRateLimiter):
    def __init__(self, name="deployment", registry=None):
        super().__init__()
        self.name = name
        self.reserved: list[tuple[str, str]] = []
        self._children = registry if registry is not None else {}

    def for_key(self, key_id):
        return self._children.setdefault(key_id, RecordingLimiter(key_id, self._children))

    def reserve(self, model, tokens, *, holder, priority):
        self.reserved.append((self.name, model))
        return Reservation(model=model, tokens=0)


def build(registry, *, deployment, keys: Keys, credentials, anthropic=None, limiter=None, marked=None):
    router = ProviderRouter(openai=deployment, anthropic=anthropic, key_factory=keys, breaker=CircuitBreaker())
    view = router.for_org("org-a", lambda: credentials,
                          (lambda credential, reason: marked.append((credential.provider, reason)))
                          if marked is not None else None)
    port = OpenAIModelPort(None, registry, router=view, max_output_tokens=1000, request_timeout_seconds=30,
                           protocol="native", transient=NO_WAIT, rate_limiter=limiter)
    return port, router


def test_org_openai_key_serves_the_turn_and_has_its_own_bucket(registry):
    deployment, own = FakeOpenAI(), FakeOpenAI()
    own.responses.handler = final
    keys = Keys(openai=own)
    limiter = RecordingLimiter()
    port, router = build(registry, deployment=deployment, keys=keys, credentials={"openai": OPENAI_KEY},
                         limiter=limiter)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert deployment.responses.calls == [] and len(own.responses.calls) == 1
    assert keys.built == [("openai", "sk-org-a-openai-0000")]
    assert limiter.reserved == []
    assert limiter.for_key("byok:org-a:openai").reserved == [("byok:org-a:openai", "gpt-5.6-luna")]
    assert router.breaker.state("openai/gpt-5.6-luna@byok:org-a:aaaaaaaaaaaa") == "closed"
    port.decide(context())
    assert keys.built == [("openai", "sk-org-a-openai-0000")]  # client của khóa dùng lại


def test_org_without_keys_runs_on_the_deployment_key(registry):
    deployment = FakeOpenAI()
    deployment.responses.handler = final
    limiter = RecordingLimiter()
    port, _ = build(registry, deployment=deployment, keys=Keys(), credentials={}, limiter=limiter)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert len(deployment.responses.calls) == 1 and limiter.reserved == [("deployment", "gpt-5.6-luna")]


def test_org_anthropic_key_enables_the_claude_fallback_the_deployment_lacks(registry):
    deployment = FakeOpenAI()
    deployment.responses.handler = auth_error
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    keys = Keys(anthropic=script.anthropic())
    port, router = build(registry, deployment=deployment, keys=keys, credentials={"anthropic": ANTHROPIC_KEY})
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert keys.built == [("anthropic", "sk-ant-org-a-0000")]
    (sent,) = script.sent
    assert sent.body["model"] == "claude-sonnet-5-5"
    assert router.breaker.state("openai/gpt-5.6-luna@deployment") == "open"


def test_a_broken_org_key_turns_the_provider_off_instead_of_using_the_platform_key(registry):
    deployment = FakeOpenAI()
    deployment.responses.handler = final
    port, _ = build(registry, deployment=deployment, keys=Keys(), credentials={"openai": None})
    outcome = port.decide(context())
    assert outcome == FailureOutcome(code="model_unavailable",
                                     message="openai/gpt-5.6-luna: model chưa cấu hình provider trên worker")
    assert deployment.responses.calls == []


def test_provider_rejecting_the_org_key_marks_it_and_fails_over(registry):
    own = FakeOpenAI()
    own.responses.handler = auth_error
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    marked: list = []
    port, router = build(registry, deployment=FakeOpenAI(), keys=Keys(openai=own, anthropic=script.anthropic()),
                         credentials={"openai": OPENAI_KEY, "anthropic": ANTHROPIC_KEY}, marked=marked)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert marked == [("openai", "AuthenticationError (HTTP 401, invalid_api_key)")]
    assert router.breaker.state("openai/gpt-5.6-luna@byok:org-a:aaaaaaaaaaaa") == "open"
    assert router.breaker.state("openai/gpt-5.6-luna@deployment") == "closed"


def test_hosted_sandbox_turns_use_the_deployment_key(registry):
    deployment = FakeOpenAI()
    port, _ = build(registry, deployment=deployment, keys=Keys(openai=FakeOpenAI()),
                    credentials={"openai": OPENAI_KEY})
    (route,) = port._routes(context(), "model-specialist", turn=object())
    assert route.client is deployment and route.key == "openai/gpt-5.6-luna@deployment" and route.limiter_key is None
    (own, *_) = port._routes(context(), "model-specialist", turn=None)
    assert own.key == "openai/gpt-5.6-luna@byok:org-a:aaaaaaaaaaaa" and own.limiter_key == "byok:org-a:openai"


def test_a_router_without_a_key_factory_cannot_use_org_keys():
    router = ProviderRouter(openai=FakeOpenAI())
    view = router.for_org("org-a", lambda: {"openai": OPENAI_KEY})
    binding = ModelBinding(provider="openai", model="gpt-fixture")
    assert not view.available(binding)
    with pytest.raises(ProviderNotConfigured):
        router.key_client(binding, OPENAI_KEY)


def test_platform_calls_on_the_failover_client_report_only_auth_failures():
    marked: list = []
    own = FakeOpenAI()
    router = ProviderRouter(openai=FakeOpenAI(), key_factory=Keys(openai=own), breaker=CircuitBreaker())
    view = router.for_org("org-a", lambda: {"openai": OPENAI_KEY},
                          lambda credential, reason: marked.append(reason))
    chain = [ModelBinding(provider="openai", model="gpt-fixture")]

    def not_found(*_):
        response = httpx.Response(404, request=httpx.Request("POST", "https://api.openai.fixture.test"))
        raise openai.NotFoundError("FIXTURE", response=response, body={"error": {"code": "model_not_found"}})

    own.responses.handler = not_found
    with pytest.raises(openai.NotFoundError):
        view.failover_client(chain).responses.create(model="gpt-fixture", input=[])
    assert marked == []
    own.responses.handler = auth_error
    with pytest.raises(openai.AuthenticationError):
        view.failover_client(chain).responses.create(model="gpt-fixture", input=[])
    assert marked == ["AuthenticationError (HTTP 401, invalid_api_key)"]


def test_key_cache_window_is_configurable_and_bounded():
    from harness.coordination.runner import ConfigurationError, provider_key_cache_seconds

    assert provider_key_cache_seconds({}) == 60
    assert provider_key_cache_seconds({"CAI_PROVIDER_KEY_CACHE_SECONDS": "0"}) == 0
    for raw in ("-1", "3601", "soon"):
        with pytest.raises(ConfigurationError, match="CAI_PROVIDER_KEY_CACHE_SECONDS"):
            provider_key_cache_seconds({"CAI_PROVIDER_KEY_CACHE_SECONDS": raw})
