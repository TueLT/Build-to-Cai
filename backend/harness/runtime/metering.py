"""Đo usage và chi phí của mọi lời gọi provider (Spec 122 §1).

`MeteredClient` bọc client SDK hoặc facade (`responses.create/parse/stream`, `embeddings.create`,
`containers.create`): mỗi response có usage thành một `UsageEvent` gửi cho `Meter` (sổ PostgreSQL ở
`persistence.usage_ledger`). Bọc ở lớp client nên lời gọi nào đi qua router hay client OpenAI của worker cũng được đếm,
kể cả lời gọi phụ (duyệt tự động, tóm tắt, rerank, embedding) và lời gọi thêm sau này.

Ai trả tiền: `billing` của client (`platform` = khóa deployment, `byok` = khóa riêng của org, Spec 121). Tính cho ai:
`MeterScope` trong contextvar do worker đặt quanh lượt của một run (org, run, agent) và do lời gọi phụ đặt mục đích
(`purpose`). Thiếu org thì dùng org của client (router nhìn từ org), vẫn thiếu thì ghi không gán org (owner vẫn thấy).

Lỗi ghi sổ chỉ log, không bao giờ làm hỏng lời gọi model.
"""

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from harness.runtime.pricing import UsageCounts, usage_counts

logger = logging.getLogger(__name__)

Billing = Literal["platform", "byok"]
Purpose = Literal["agent", "approval", "summary", "rerank", "embedding", "sandbox", "other"]
CODE_INTERPRETER_SESSION = "openai/code_interpreter_session"
_SNAPSHOT = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8})$")


@dataclass(frozen=True)
class MeterScope:
    org_id: str | None = None
    run_id: str | None = None
    agent_id: str | None = None
    purpose: Purpose = "agent"


@dataclass(frozen=True)
class UsageEvent:
    provider: str
    model: str
    billing: Billing
    scope: MeterScope
    usage: UsageCounts = field(default_factory=UsageCounts)
    # Phí tool hosted (khóa trong `tools` của bảng giá) thay cho token, ví dụ phiên container Code Interpreter.
    tool: str | None = None


class Meter(Protocol):
    def record(self, event: UsageEvent) -> None: ...


_SCOPE: ContextVar[MeterScope] = ContextVar("cai_meter_scope", default=MeterScope())


def current_scope() -> MeterScope:
    return _SCOPE.get()


@contextmanager
def metering_scope(**changes: Any) -> Iterator[MeterScope]:
    """Đặt (đè) các trường của phạm vi hiện hành trong khối; trường None giữ giá trị cũ."""
    scope = replace(_SCOPE.get(), **{key: value for key, value in changes.items() if value is not None})
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def _record(meter: Meter, event: UsageEvent) -> None:
    try:
        meter.record(event)
    except Exception:  # sổ usage lỗi: không làm hỏng lời gọi model
        logger.warning("không ghi được usage %s/%s", event.provider, event.model, exc_info=True)


class MeteredClient:
    """Bọc client của một provider; thuộc tính khác đi thẳng xuống client gốc."""

    def __init__(self, client: Any, meter: Meter, *, provider: str, billing: Billing = "platform",
                 org_id: str | None = None, purpose: Purpose | None = None) -> None:
        self._client = client
        self._meter = meter
        self._provider = provider
        self._billing = billing
        self._org_id = org_id
        self._purpose = purpose

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._client, name)
        if name == "responses":
            return _MeteredResponses(value, self)
        if name == "embeddings":
            return _MeteredEmbeddings(value, self)
        if name == "containers":
            return _MeteredContainers(value, self)
        if name == "with_options":  # chỉ có khi client gốc có (caller kiểm `hasattr` như với client SDK)
            return lambda **options: self._copy(value(**options))
        return value

    def _copy(self, client: Any, **changes: Any) -> "MeteredClient":
        options = {"provider": self._provider, "billing": self._billing, "org_id": self._org_id,
                   "purpose": self._purpose, **changes}
        return MeteredClient(client, self._meter, **options)

    def for_org(self, org_id: str) -> "MeteredClient":
        """Cùng client, gán org mặc định khi phạm vi chưa có org (router nhìn từ org, Spec 121)."""
        return self._copy(self._client, org_id=org_id)

    def _scope(self, purpose: Purpose | None = None) -> MeterScope:
        scope = current_scope()
        if scope.org_id is None and self._org_id is not None:
            scope = replace(scope, org_id=self._org_id)
        purpose = purpose or self._purpose
        return replace(scope, purpose=purpose) if purpose is not None else scope

    def _emit(self, request: dict[str, Any], response: Any, *, purpose: Purpose | None = None) -> None:
        usage = usage_counts(getattr(response, "usage", None))
        if not usage.total:
            return
        # Giá theo model của request (tên trong catalog); response có thể trả tên snapshot có ngày.
        model = str(request.get("model") or _base_model(str(getattr(response, "model", None) or "")))
        _record(self._meter, UsageEvent(provider=self._provider, model=model, billing=self._billing,
                                        scope=self._scope(purpose), usage=usage))

    def _emit_tool(self, tool: str, model: str) -> None:
        _record(self._meter, UsageEvent(provider=self._provider, model=model, billing=self._billing,
                                        scope=self._scope("sandbox"), tool=tool))


def _base_model(model: str) -> str:
    """Tên snapshot có ngày (`gpt-5.6-luna-2026-07-30`, `claude-x-20260901`) → tên model để tra giá."""
    return _SNAPSHOT.sub("", model)


class _MeteredResponses:
    def __init__(self, responses: Any, owner: MeteredClient) -> None:
        self._responses = responses
        self._owner = owner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._responses, name)

    def create(self, **request: Any) -> Any:
        response = self._responses.create(**request)
        self._owner._emit(request, response)
        return response

    def parse(self, **request: Any) -> Any:
        response = self._responses.parse(**request)
        self._owner._emit(request, response)
        return response

    def stream(self, **request: Any) -> Any:
        return _MeteredStreamManager(self._responses.stream(**request), self._owner, request)


class _MeteredStreamManager:
    """Context manager của `responses.stream`: usage ghi lúc lấy response cuối (hoặc lúc thoát khối nếu caller không
    lấy); stream lỗi giữa chừng không có usage để ghi."""

    def __init__(self, manager: Any, owner: MeteredClient, request: dict[str, Any]) -> None:
        self._manager = manager
        self._owner = owner
        self._request = request
        self._stream: _MeteredStream | None = None

    def __enter__(self) -> Any:
        self._stream = _MeteredStream(self._manager.__enter__(), self._owner, self._request)
        return self._stream

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        if exc is None and self._stream is not None and not self._stream.recorded:
            try:
                self._stream.get_final_response()
            except Exception:
                logger.warning("không đọc được response cuối của stream để ghi usage", exc_info=True)
        return self._manager.__exit__(exc_type, exc, tb)


class _MeteredStream:
    def __init__(self, stream: Any, owner: MeteredClient, request: dict[str, Any]) -> None:
        self._stream = stream
        self._owner = owner
        self._request = request
        self._final: Any = None
        self.recorded = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._stream)

    def get_final_response(self) -> Any:
        if not self.recorded:
            self._final = self._stream.get_final_response()
            self.recorded = True
            self._owner._emit(self._request, self._final)
        return self._final


class _MeteredEmbeddings:
    def __init__(self, embeddings: Any, owner: MeteredClient) -> None:
        self._embeddings = embeddings
        self._owner = owner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._embeddings, name)

    def create(self, **request: Any) -> Any:
        response = self._embeddings.create(**request)
        self._owner._emit(request, response, purpose="embedding")
        return response


class _MeteredContainers:
    """Container Code Interpreter: một phiên 20 phút tính lúc tạo (Spec 122 §2)."""

    def __init__(self, containers: Any, owner: MeteredClient) -> None:
        self._containers = containers
        self._owner = owner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._containers, name)

    def create(self, *args: Any, **kwargs: Any) -> Any:
        container = self._containers.create(*args, **kwargs)
        self._owner._emit_tool(CODE_INTERPRETER_SESSION, "code-interpreter")
        return container
