"""Chọn client theo model binding và chuỗi dự phòng (Spec 120 §6).

`ProviderRouter` giữ client của từng provider mà worker có khóa (OpenAI, Anthropic, endpoint tương thích trong khối
`endpoints` của catalog), dựng facade đúng API cho mỗi binding (Responses passthrough, `AnthropicMessagesClient`,
`OpenAIChatClient`), bọc tracing, và giữ circuit breaker dùng chung của process. Binding của provider chưa có khóa thì
không gọi được (`available` = False): chuỗi dự phòng bỏ qua nó, model chính không có khóa thì lượt fail rõ ràng.

Khóa riêng của org (BYOK, Spec 121 §5): `for_org(org_id, credentials, on_unusable)` trả `OrgProviders`, cùng giao diện
với router nhưng binding OpenAI/Anthropic dùng khóa của org khi org đã đặt khóa (client riêng theo khóa, mạch theo
`route_key@byok:<org>:<vân tay>`, bucket TPM riêng). Org đặt khóa mà khóa không dùng được → provider đó tắt cho org,
không dùng khóa deployment thay (chi phí không đổ sang platform). Org chưa đặt khóa → khóa deployment như cũ.

`FailoverClient` cho lời gọi phụ một lần (bộ duyệt tự động, tóm tắt hội thoại): lỗi tạm thời hoặc khóa/model không dùng
được của một model → thử ngay model kế tiếp trong cùng lần thử; hết chuỗi → raise lỗi cuối để caller thử lại theo
Spec 051. Lượt agent không dùng lớp này: port đổi model ở cấp lượt vì transcript phải dựng lại theo model.

Đo usage (Spec 122 §1): có `meter` thì mọi client router trả ra được bọc `MeteredClient` (`platform` cho khóa deployment,
`byok` cho khóa của org). Hạn mức (Spec 122 §4): `OrgProviders` nhận `allowance` của tenant; khi chi tiêu bằng khóa nền
tảng đã quá hạn mức + phần du di, binding trả bằng khóa nền tảng không gọi được (`unavailable_reason` =
`usage_cap_reached`), binding trên khóa riêng của org vẫn chạy.
"""

import logging
import os
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from agents.registry import ModelBinding, ModelEndpoint
from harness.runtime.metering import Billing, Meter, MeteredClient
from harness.runtime.provider_errors import ProviderError, classify
from harness.runtime.providers.anthropic_messages import AnthropicMessagesClient, AnthropicOptions
from harness.runtime.providers.circuit import CircuitBreaker
from harness.runtime.providers.openai_chat import ChatOptions, OpenAIChatClient
from harness.runtime.providers.openai_computer import OpenAIComputerClient

logger = logging.getLogger(__name__)

DEPLOYMENT_CREDENTIAL = "deployment"
USAGE_CAP_REACHED = "usage_cap_reached"
BYOK_PROVIDERS = ("openai", "anthropic")
# Client SDK của khóa riêng giữ trong process (LRU): mỗi khóa một client (connection pool riêng).
MAX_KEY_CLIENTS = 256


class KeyCredential(Protocol):
    """Khóa riêng của org đã giải mã (`persistence.provider_keys.Credential`)."""

    provider: str
    credential_id: str
    limiter_key: str
    api_key: str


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
                 key_factory: Callable[[str, str], Any] | None = None,
                 wrap: Callable[[Any], Any] = _identity, breaker: CircuitBreaker | None = None,
                 meter: Meter | None = None) -> None:
        self._openai = openai
        self._anthropic = anthropic
        self._endpoints = dict(endpoints or {})
        self._env = os.environ if env is None else env
        self._compatible_factory = compatible_factory
        self._key_factory = key_factory
        self._wrap = wrap
        self._meter = meter
        self.breaker = breaker or CircuitBreaker()
        self._clients: dict[tuple[Any, ...], Any] = {}
        self._key_clients: OrderedDict[tuple[Any, ...], Any] = OrderedDict()

    @property
    def deployment(self) -> "ProviderRouter":
        return self

    def limiter_key(self, binding: ModelBinding) -> str | None:
        """Bucket TPM của lời gọi: None = bucket của khóa deployment."""
        return None

    def report_unusable(self, binding: ModelBinding, error: ProviderError) -> None:
        """Khóa deployment bị từ chối: chỉ mạch ghi nhận (owner thay khóa trong env)."""

    def byok_enabled(self) -> bool:
        return self._key_factory is not None

    def for_org(self, org_id: str, credentials: Callable[[], Mapping[str, "KeyCredential | None"]],
                on_unusable: Callable[["KeyCredential", str], None] | None = None,
                allowance: Callable[[], Any] | None = None) -> "OrgProviders":
        return OrgProviders(self, org_id, credentials, on_unusable, allowance)

    def unavailable_reason(self, binding: ModelBinding) -> str | None:
        return None

    def _metered(self, client: Any, provider: str, billing: Billing) -> Any:
        return client if self._meter is None else MeteredClient(client, self._meter, provider=provider,
                                                                billing=billing)

    def key_client(self, binding: ModelBinding, credential: KeyCredential) -> Any:
        """Facade của binding trên khóa riêng của org (đã bọc tracing)."""
        if self._key_factory is None:
            raise ProviderNotConfigured("worker chưa bật khóa riêng của org")
        image_input = binding.image_input is not False
        key = (binding.provider, image_input, credential.credential_id)
        cached = self._key_clients.get(key)
        if cached is not None:
            self._key_clients.move_to_end(key)
            return cached
        raw = self._key_factory(binding.provider, credential.api_key)
        if binding.provider == "anthropic":
            raw = AnthropicMessagesClient(raw, options=AnthropicOptions(image_input=image_input))
        wrapped = self._wrap(self._metered(raw, binding.provider, "byok"))
        self._key_clients[key] = wrapped
        while len(self._key_clients) > MAX_KEY_CLIENTS:
            self._key_clients.popitem(last=False)
        return wrapped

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
        wrapped = self._wrap(self._metered(client, binding.provider, "platform"))
        self._clients[key] = wrapped
        return wrapped

    def failover_client(self, chain: list[ModelBinding]) -> "FailoverClient":
        return FailoverClient(self, chain)


class OrgProviders:
    """Router nhìn từ một org (Spec 121 §5); xem docstring module. `credentials()` đọc mỗi lần hỏi (keyring cache ngắn)
    để thay/gỡ khóa có hiệu lực ở lượt sau; lỗi đọc khóa raise (fail closed, không đoán dùng khóa deployment)."""

    def __init__(self, router: ProviderRouter, org_id: str,
                 credentials: Callable[[], Mapping[str, KeyCredential | None]],
                 on_unusable: Callable[[KeyCredential, str], None] | None = None,
                 allowance: Callable[[], Any] | None = None) -> None:
        self._router = router
        self.org_id = org_id
        self._credentials = credentials
        self._on_unusable = on_unusable
        self._allowance = allowance

    @property
    def breaker(self) -> CircuitBreaker:
        return self._router.breaker

    @property
    def deployment(self) -> ProviderRouter:
        """Router của khóa deployment (lượt sandbox hosted: container thuộc khóa deployment)."""
        return self._router

    def _own(self, binding: ModelBinding) -> tuple[bool, KeyCredential | None]:
        """(org đã đặt khóa cho provider của binding, khóa dùng được hoặc None)."""
        if binding.provider not in BYOK_PROVIDERS:
            return False, None
        found = self._credentials()
        if binding.provider not in found:
            return False, None
        return True, found[binding.provider]

    def platform_capped(self) -> bool:
        """Tenant đã tiêu bằng khóa nền tảng quá hạn mức + phần du di (Spec 122 §4); lỗi đọc sổ thì không chặn (sổ là
        ước lượng chi phí, không phải cổng an toàn)."""
        if self._allowance is None:
            return False
        try:
            return bool(self._allowance().blocks_platform_turns)
        except Exception:
            logger.warning("org %s: không đọc được hạn mức chi tiêu", self.org_id, exc_info=True)
            return False

    def unavailable_reason(self, binding: ModelBinding) -> str | None:
        own, _ = self._own(binding)
        return USAGE_CAP_REACHED if not own and self._router.available(binding) and self.platform_capped() else None

    def available(self, binding: ModelBinding) -> bool:
        own, credential = self._own(binding)
        if not own:
            return self._router.available(binding) and not self.platform_capped()
        return credential is not None and self._router.byok_enabled()

    def client(self, binding: ModelBinding) -> Any:
        own, credential = self._own(binding)
        if not own:
            return self._router.client(binding)
        if credential is None:
            raise ProviderNotConfigured(f"khóa {binding.provider} của org {self.org_id} không dùng được")
        return self._router.key_client(binding, credential)

    def circuit_key(self, binding: ModelBinding, credential: str | None = None) -> str:
        own, found = self._own(binding)
        return self._router.circuit_key(binding, found.credential_id if own and found is not None
                                        else credential or DEPLOYMENT_CREDENTIAL)

    def limiter_key(self, binding: ModelBinding) -> str | None:
        own, found = self._own(binding)
        return found.limiter_key if own and found is not None else None

    def report_unusable(self, binding: ModelBinding, error: ProviderError) -> None:
        """Provider từ chối khóa của org lúc chạy (401/403: khóa sai, bị thu hồi, thiếu quyền): đánh dấu khóa hỏng cho
        admin thấy và tắt provider cho org tới khi admin lưu khóa mới. Hết quota/model không tồn tại không đánh dấu (mạch
        mở 300 giây rồi thử lại)."""
        if error.status not in (401, 403):
            return
        own, found = self._own(binding)
        if own and found is not None and self._on_unusable is not None:
            self._on_unusable(found, error.describe())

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

    def __init__(self, router: "ProviderRouter | OrgProviders", chain: list[ModelBinding]) -> None:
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
                if error.unusable:
                    router.report_unusable(binding, error)
                last_error = exc
                if not last:
                    logger.warning("model %s lỗi (%s); thử model dự phòng", binding.route_key, error.describe())
                continue
            router.breaker.success(key)
            return response
        assert last_error is not None
        raise last_error
