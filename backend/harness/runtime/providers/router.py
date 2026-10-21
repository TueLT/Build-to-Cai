"""Chọn client theo model binding và chuỗi dự phòng (Spec 120 §6).

`ProviderRouter` giữ client của từng provider mà worker có khóa (OpenAI, Anthropic, endpoint tương thích trong khối
`endpoints` của catalog), dựng facade đúng API cho mỗi binding (Responses passthrough, `AnthropicMessagesClient`,
`OpenAIChatClient`), bọc tracing, và giữ circuit breaker dùng chung của process. Binding của provider chưa có khóa thì
không gọi được (`available` = False): chuỗi dự phòng bỏ qua nó, model chính không có khóa thì lượt fail rõ ràng.

`FailoverClient` cho lời gọi phụ một lần (bộ duyệt tự động, tóm tắt hội thoại): lỗi tạm thời hoặc khóa/model không dùng
được của một model → thử ngay model kế tiếp trong cùng lần thử; hết chuỗi → raise lỗi cuối để caller thử lại theo
Spec 051. Lượt agent không dùng lớp này: port đổi model ở cấp lượt vì transcript phải dựng lại theo model.
"""

import logging
import os
from collections.abc import Callable, Mapping
from typing import Any

from agents.registry import ModelBinding, ModelEndpoint
from harness.runtime.provider_errors import classify
from harness.runtime.providers.anthropic_messages import AnthropicMessagesClient, AnthropicOptions
from harness.runtime.providers.circuit import CircuitBreaker
from harness.runtime.providers.openai_chat import ChatOptions, OpenAIChatClient
from harness.runtime.providers.openai_computer import OpenAIComputerClient

logger = logging.getLogger(__name__)

DEPLOYMENT_CREDENTIAL = "deployment"


class ProviderNotConfigured(LookupError):
    """Worker không có khóa (hoặc endpoint) cho provider của binding."""


def _identity(client: Any) -> Any:
    return client


def enforces_tool_choice(provider: str, tool_choice: Any) -> bool:
    """Provider có ép được `tool_choice` của lượt không. Không ép được thì port ghi ràng buộc vào chỉ dẫn bước: model
    Claude hiện hành từ chối ép tool; Chat Completions không giới hạn được tập con (`allowed_tools`)."""
    if provider == "anthropic":
        return tool_choice in (None, "auto", "none")
    if provider == "openai_compatible":
        return not (isinstance(tool_choice, Mapping) and tool_choice.get("type") == "allowed_tools")
    return True


class ProviderRouter:
    """`openai`/`anthropic`: client SDK (`max_retries=0`, event hook rate limit) hoặc None khi worker không có khóa.
    `compatible_factory(base_url, api_key)` dựng client cho endpoint tương thích."""

    def __init__(self, *, openai: Any | None = None, anthropic: Any | None = None,
                 endpoints: Mapping[str, ModelEndpoint] | None = None, env: Mapping[str, str] | None = None,
                 compatible_factory: Callable[[str, str | None], Any] | None = None,
                 wrap: Callable[[Any], Any] = _identity, breaker: CircuitBreaker | None = None) -> None:
        self._openai = openai
        self._anthropic = anthropic
        self._endpoints = dict(endpoints or {})
        self._env = os.environ if env is None else env
        self._compatible_factory = compatible_factory
        self._wrap = wrap
        self.breaker = breaker or CircuitBreaker()
        self._clients: dict[tuple[Any, ...], Any] = {}

    def available(self, binding: ModelBinding) -> bool:
        if binding.provider == "openai":
            return self._openai is not None
        if binding.provider == "anthropic":
            return self._anthropic is not None
        endpoint = self._endpoints.get(binding.endpoint or "")
        if endpoint is None or self._compatible_factory is None:
            return False
        return endpoint.api_key_env is None or bool(self._env.get(endpoint.api_key_env))

    def circuit_key(self, binding: ModelBinding, credential: str = DEPLOYMENT_CREDENTIAL) -> str:
        return f"{binding.route_key}@{credential}"

    def client(self, binding: ModelBinding) -> Any:
        """Facade `responses.create/parse/stream` của binding (đã bọc tracing); provider chưa cấu hình → lỗi."""
        if not self.available(binding):
            raise ProviderNotConfigured(f"worker chưa cấu hình provider {binding.provider} cho {binding.model}")
        image_input = binding.image_input is not False
        # Spec 170 §8 (G6): tool máy tính gốc của provider khi binding đặt `computer_tool: native`.
        native_computer = binding.computer_tool == "native"
        key: tuple[Any, ...] = (binding.provider, binding.endpoint, image_input, native_computer)
        cached = self._clients.get(key)
        if cached is not None:
            return cached
        if binding.provider == "openai":
            client = OpenAIComputerClient(self._openai) if native_computer else self._openai
        elif binding.provider == "anthropic":
            client = AnthropicMessagesClient(self._anthropic, options=AnthropicOptions(image_input=image_input,
                                                                                      toolsets=native_computer))
        else:
            endpoint = self._endpoints[binding.endpoint or ""]
            api_key = self._env.get(endpoint.api_key_env) if endpoint.api_key_env else None
            raw = self._compatible_factory(endpoint.base_url, api_key)  # type: ignore[misc]
            if endpoint.api == "responses":
                client = raw
            else:
                client = OpenAIChatClient(raw, options=ChatOptions(image_input=image_input))
        wrapped = self._wrap(client)
        self._clients[key] = wrapped
        return wrapped

    def failover_client(self, chain: list[ModelBinding]) -> "FailoverClient":
        return FailoverClient(self, chain)


def _for_candidate(request: Mapping[str, Any], binding: ModelBinding) -> dict[str, Any]:
    out = {**request, "model": binding.model}
    reasoning = dict(out.get("reasoning") or {})
    if "effort" in reasoning:
        if binding.reasoning_effort:
            reasoning["effort"] = binding.reasoning_effort
        else:
            reasoning.pop("effort")
    if reasoning:
        out["reasoning"] = reasoning
    else:
        out.pop("reasoning", None)
    return out


class _FailoverResponses:
    def __init__(self, owner: "FailoverClient") -> None:
        self._owner = owner

    def create(self, **request: Any) -> Any:
        return self._owner._call("create", request)

    def parse(self, **request: Any) -> Any:
        return self._owner._call("parse", request)


class FailoverClient:
    """Client của lời gọi phụ trên chuỗi [model chính, *dự phòng] (xem docstring module)."""

    def __init__(self, router: ProviderRouter, chain: list[ModelBinding]) -> None:
        if not chain:
            raise ValueError("chuỗi model rỗng")
        self._router = router
        self._chain = chain
        self.provider = chain[0].provider
        self.responses = _FailoverResponses(self)

    def _call(self, method: str, request: Mapping[str, Any]) -> Any:
        router = self._router
        candidates = [binding for binding in self._chain if router.available(binding)]
        if not candidates:
            raise ProviderNotConfigured(f"worker chưa cấu hình provider cho {self._chain[0].model}")
        last_error: Exception | None = None
        for index, binding in enumerate(candidates):
            key = router.circuit_key(binding)
            last = index == len(candidates) - 1
            if not router.breaker.allow(key) and not last:
                continue
            try:
                response = getattr(router.client(binding).responses, method)(**_for_candidate(request, binding))
            except Exception as exc:
                error = classify(exc)
                if not (error.transient or error.unusable):
                    router.breaker.release(key)
                    raise
                router.breaker.failure(key, unusable=error.unusable)
                last_error = exc
                if not last:
                    logger.warning("model %s lỗi (%s); thử model dự phòng", binding.route_key, error.describe())
                continue
            router.breaker.success(key)
            return response
        assert last_error is not None
        raise last_error
