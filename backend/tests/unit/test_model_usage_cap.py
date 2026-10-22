"""Hạn mức chi tiêu khi run đang chạy (Spec 122 §4, quy tắc ST-7): tenant tiêu bằng khóa nền tảng quá hạn mức + phần du
di thì lượt trên khóa nền tảng dừng với `usage_cap_reached`; model trên khóa riêng của org vẫn chạy; lượt sandbox hosted
(luôn trên khóa nền tảng) dừng. Client giả, không gọi mạng."""

from types import SimpleNamespace

import pytest

from agents.registry import ModelBinding
from harness.runtime.messages import platform_message
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.providers import CircuitBreaker, ProviderRouter
from harness.runtime.providers.router import USAGE_CAP_REACHED
from harness.runtime.types import FailureOutcome, FinalOutcome
from tests.sandbox_support import FakeOpenAI
from test_model_byok import NO_WAIT, OPENAI_KEY, Keys, context, final, registry  # noqa: F401

pytestmark = pytest.mark.goal("C4")

CAPPED = SimpleNamespace(blocks_platform_turns=True)
OPEN = SimpleNamespace(blocks_platform_turns=False)


def build(registry, *, allowance, deployment, keys=None, credentials=None):
    router = ProviderRouter(openai=deployment, key_factory=keys or Keys(), breaker=CircuitBreaker())
    view = router.for_org("org-a", lambda: credentials or {}, allowance=lambda: allowance)
    port = OpenAIModelPort(None, registry, router=view, max_output_tokens=1000, request_timeout_seconds=30,
                           protocol="native", transient=NO_WAIT)
    return port, view


def test_platform_turns_stop_once_the_tenant_is_past_cap_and_grace(registry):
    deployment = FakeOpenAI()
    deployment.responses.handler = final
    port, view = build(registry, allowance=CAPPED, deployment=deployment)
    outcome = port.decide(context())
    assert outcome == FailureOutcome(code=USAGE_CAP_REACHED, message=platform_message("run.usage_cap_reached"))
    assert deployment.responses.calls == []
    binding = ModelBinding(provider="openai", model="gpt-5.6-luna")
    assert view.unavailable_reason(binding) == USAGE_CAP_REACHED and not view.available(binding)


def test_turns_on_the_org_key_keep_running_when_capped(registry):
    deployment, own = FakeOpenAI(), FakeOpenAI()
    own.responses.handler = final
    port, _ = build(registry, allowance=CAPPED, deployment=deployment, keys=Keys(openai=own),
                    credentials={"openai": OPENAI_KEY})
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")
    assert deployment.responses.calls == [] and len(own.responses.calls) == 1


def test_hosted_sandbox_turns_stop_when_capped_even_with_an_org_key(registry):
    port, _ = build(registry, allowance=CAPPED, deployment=FakeOpenAI(), keys=Keys(openai=FakeOpenAI()),
                    credentials={"openai": OPENAI_KEY})
    outcome = port._routes(context(), "model-specialist", turn=object())
    assert isinstance(outcome, FailureOutcome) and outcome.code == USAGE_CAP_REACHED


def test_under_the_cap_or_unreadable_ledger_turns_run_on_the_platform_key(registry):
    deployment = FakeOpenAI()
    deployment.responses.handler = final
    port, _ = build(registry, allowance=OPEN, deployment=deployment)
    assert port.decide(context()) == FinalOutcome(summary="FIXTURE xong")

    def broken():
        raise RuntimeError("sổ usage lỗi")

    router = ProviderRouter(openai=deployment, key_factory=Keys(), breaker=CircuitBreaker())
    view = router.for_org("org-a", lambda: {}, allowance=broken)
    assert not view.platform_capped()
