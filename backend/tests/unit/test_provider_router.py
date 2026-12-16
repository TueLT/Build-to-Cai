"""Router provider, circuit breaker, chuỗi dự phòng của lời gọi phụ và catalog model nhiều provider (Spec 120 §5–§6).
Client giả; không gọi mạng."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
import pytest

from agents.registry import AgentConfig, AgentRegistry, ModelBinding, fallback_chain, load_catalog
from agents.snapshot import RuntimeSnapshot
from harness.runtime.providers import CircuitBreaker, CircuitPolicy, ProviderNotConfigured, ProviderRouter
from harness.runtime.providers.anthropic_messages import AnthropicMessagesClient
from harness.runtime.providers.openai_chat import OpenAIChatClient

pytestmark = pytest.mark.goal("C2")

REPO = Path(__file__).resolve().parents[3]
OPENAI = ModelBinding(provider="openai", model="gpt-fixture", reasoning_effort="high", fallbacks=("claude",))
CLAUDE = ModelBinding(provider="anthropic", model="claude-fixture")
LOCAL = ModelBinding(provider="openai_compatible", model="qwen3-fixture", endpoint="local")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# --- Circuit breaker ---


def test_circuit_opens_after_consecutive_failures_then_lets_one_probe_through():
    clock = Clock()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=3, open_seconds=30), clock=clock)
    for _ in range(2):
        breaker.failure("k")
    assert breaker.state("k") == "closed" and breaker.allow("k")
    breaker.failure("k")
    assert breaker.state("k") == "open" and not breaker.allow("k")
    clock.now = 31
    assert breaker.state("k") == "half_open"
    assert breaker.allow("k") and not breaker.allow("k")  # đúng một lần thử nửa mở
    breaker.failure("k")  # lần thử lỗi: mở lại, thời gian gấp đôi
    clock.now = 31 + 59
    assert breaker.state("k") == "open"
    clock.now = 31 + 61
    assert breaker.allow("k")
    breaker.success("k")
    assert breaker.state("k") == "closed" and breaker.allow("k") and breaker.allow("k")


def test_failures_outside_the_window_do_not_add_up_and_unusable_opens_at_once():
    clock = Clock()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=2, window_seconds=60, unusable_open_seconds=300),
                             clock=clock)
    breaker.failure("k")
    clock.now = 61
    breaker.failure("k")
    assert breaker.state("k") == "closed"
    breaker.failure("auth", unusable=True)
    clock.now = 61 + 299
    assert breaker.state("auth") == "open"


def test_release_returns_the_probe_slot():
    clock = Clock()
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=1, open_seconds=10), clock=clock)
    breaker.failure("k")
    clock.now = 11
    assert breaker.allow("k") and not breaker.allow("k")
    breaker.release("k")
    assert breaker.allow("k")


# --- Router ---


def test_router_builds_one_facade_per_provider_and_reports_missing_credentials():
    raw_openai, raw_anthropic, made = object(), object(), []
    router = ProviderRouter(
        openai=raw_openai, anthropic=raw_anthropic, env={"LOCAL_KEY": "k"},
        endpoints=load_catalog_endpoints({"local": {"base_url": "http://vllm.internal:8000/v1",
                                                    "api_key_env": "LOCAL_KEY"}}),
        compatible_factory=lambda base_url, key: made.append((base_url, key)) or SimpleNamespace(chat=None),
        wrap=lambda client: SimpleNamespace(inner=client, provider=getattr(client, "provider", "openai")))
    assert router.client(OPENAI).inner is raw_openai
    assert isinstance(router.client(CLAUDE).inner, AnthropicMessagesClient)
    assert router.client(CLAUDE) is router.client(CLAUDE)
    assert isinstance(router.client(LOCAL).inner, OpenAIChatClient)
    assert made == [("http://vllm.internal:8000/v1", "k")]
    assert router.circuit_key(LOCAL) == "openai_compatible:local/qwen3-fixture@deployment"
    bare = ProviderRouter(openai=raw_openai, env={})
    assert not bare.available(CLAUDE) and not bare.available(LOCAL)
    with pytest.raises(ProviderNotConfigured):
        bare.client(CLAUDE)


def load_catalog_endpoints(raw):
    from agents.registry import ModelEndpoint

    return {key: ModelEndpoint.model_validate(value) for key, value in raw.items()}


class Responses:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def parse(self, **request):
        self.calls.append(request)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    create = parse


def connection_error():
    return openai.APIConnectionError(request=httpx.Request("POST", "https://api.fixture.test"))


def status_error(status, code):
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.fixture.test"))
    return openai.APIStatusError("FIXTURE", response=response, body={"error": {"code": code}})


def failover_router(primary: Responses, fallback: Responses, breaker=None):
    clients = {"openai": SimpleNamespace(provider="openai", responses=primary),
               "anthropic": SimpleNamespace(provider="anthropic", responses=fallback)}
    router = ProviderRouter(openai=object(), anthropic=object(), breaker=breaker)
    router.client = lambda binding: clients[binding.provider]  # type: ignore[method-assign]
    return router


def test_failover_client_moves_to_the_fallback_on_transient_and_unusable_errors():
    for error in (connection_error(), status_error(401, "invalid_api_key"), status_error(429, "insufficient_quota")):
        primary, fallback = Responses(error), Responses("ok")
        client = failover_router(primary, fallback).failover_client([OPENAI, CLAUDE])
        assert client.responses.parse(model="gpt-fixture", input="x", reasoning={"effort": "high"}) == "ok"
        # Model và effort theo mục của model dự phòng (không khai effort → không gửi).
        assert fallback.calls == [{"model": "claude-fixture", "input": "x"}]


def test_failover_client_raises_deterministic_errors_and_the_last_error_when_all_fail():
    primary, fallback = Responses(status_error(400, "invalid_request")), Responses()
    client = failover_router(primary, fallback).failover_client([OPENAI, CLAUDE])
    with pytest.raises(openai.APIStatusError):
        client.responses.parse(model="gpt-fixture", input="x")
    assert fallback.calls == []
    primary, fallback = Responses(connection_error()), Responses(connection_error())
    client = failover_router(primary, fallback).failover_client([OPENAI, CLAUDE])
    with pytest.raises(openai.APIConnectionError):
        client.responses.parse(model="gpt-fixture", input="x")


def test_failover_client_skips_an_open_circuit_but_always_tries_the_last_model():
    breaker = CircuitBreaker(CircuitPolicy(failure_threshold=1))
    router = failover_router(Responses(), Responses("ok", connection_error(), "again"), breaker)
    breaker.failure(router.circuit_key(OPENAI))
    client = router.failover_client([OPENAI, CLAUDE])
    assert client.responses.parse(model="gpt-fixture", input="x") == "ok"
    breaker.failure(router.circuit_key(CLAUDE))
    with pytest.raises(openai.APIConnectionError):
        client.responses.parse(model="gpt-fixture", input="x")  # mạch của cả hai mở: model cuối vẫn được gọi


# --- Catalog và snapshot ---


def test_repo_catalog_loads_with_fallbacks_to_claude_models():
    models, endpoints = load_catalog(REPO / "configs" / "models.json")
    assert models["model-coordinator"].fallbacks == ("model-claude-sonnet",)
    assert models["model-claude-opus"] == ModelBinding(
        provider="anthropic", model="claude-opus-5-5", context_window_tokens=1_000_000, max_input_tokens=872_000,
        note=models["model-claude-opus"].note)
    assert endpoints["openrouter"].base_url == "https://openrouter.ai/api/v1"
    assert endpoints["openrouter"].api == "chat_completions"
    assert endpoints["openrouter"].api_key_env == "OPENROUTER_API_KEY"
    assert models["model-openrouter-coordinator"].provider == "openai_compatible"


@pytest.mark.parametrize(("models", "message"), [
    ({"a": {"provider": "openai", "model": "m", "fallbacks": ["missing"]}}, "dự phòng"),
    ({"a": {"provider": "openai", "model": "m", "fallbacks": ["a"]}}, "dự phòng"),
    ({"a": {"provider": "openai_compatible", "model": "m", "endpoint": "nowhere"}}, "endpoint"),
])
def test_catalog_rejects_dangling_references(tmp_path, models, message):
    path = tmp_path / "models.json"
    path.write_text(json.dumps({"models": models}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_catalog(path)


def test_binding_validation_and_stable_serialization():
    with pytest.raises(ValueError):
        ModelBinding(provider="openai_compatible", model="m")
    with pytest.raises(ValueError):
        ModelBinding(provider="openai", model="m", endpoint="x")
    # Mục cũ chỉ có provider/model: không ghi field mới (digest snapshot đã pin không đổi).
    assert ModelBinding(provider="openai", model="m").model_dump() == {"provider": "openai", "model": "m",
                                                                       "note": None}
    assert OPENAI.route_key == "openai/gpt-fixture" and CLAUDE.route_key == "anthropic/claude-fixture"


def test_snapshot_pins_fallback_models_with_the_agent_model(tmp_path):
    path = tmp_path / "models.json"
    path.write_text(json.dumps({"models": {
        "main": {"provider": "openai", "model": "gpt-fixture", "fallbacks": ["backup"]},
        "backup": {"provider": "anthropic", "model": "claude-fixture"},
        "unused": {"provider": "anthropic", "model": "claude-other"}}}), encoding="utf-8")
    agent = AgentConfig(agent_id="a", display_name="A", role="r", model_ref="main", instructions="FIXTURE")
    registry = AgentRegistry(path, {"a": agent})
    snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10)
    assert set(snapshot.models) == {"main", "backup"}
    from agents.snapshot import SnapshotAgentRegistry

    chain = fallback_chain(SnapshotAgentRegistry(snapshot), "main")
    assert [ref for ref, _ in chain] == ["main", "backup"]


def test_worker_router_enables_anthropic_only_with_its_key():
    from harness.coordination.runner import provider_router

    settings = SimpleNamespace(config_dir=REPO / "configs")
    assert provider_router(settings, None) is None  # model scripted: không có client
    without = provider_router(settings, object(), env={})
    assert without.available(OPENAI) and not without.available(CLAUDE)
    with_key = provider_router(settings, object(), env={"ANTHROPIC_API_KEY": "test-only-not-sent"})
    assert with_key.available(CLAUDE)
    assert isinstance(with_key.client(CLAUDE), AnthropicMessagesClient)
    compatible = provider_router(settings, None, env={"OPENROUTER_API_KEY": "test-only-not-sent"})
    assert compatible is not None
    assert compatible.available(ModelBinding(provider="openai_compatible", endpoint="openrouter",
                                             model="openai/gpt-5.6-luna"))
