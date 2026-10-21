"""Facade Responses API cho binding OpenAI có `computer_tool: native` (Spec 170 §8, G6).

Bọc client OpenAI: request dạng chuẩn (function `computer_<member>`) → tool `{type: "computer"}` (`native_tools`), input
gửi lại `computer_call` gốc và gộp kết quả thành `computer_call_output`; response có `computer_call` → `ProviderResponse`
với function `computer_<member>` (mỗi action một lời gọi), `cai_replay` giữ item gốc và `safety_checks` theo `call_id`
của lời gọi. Response không có `computer_call` đi qua nguyên vẹn (transcript vẫn dùng `item_reference` như cũ).
"""

from collections.abc import Iterator, Mapping
from typing import Any

from harness.runtime.providers import native_tools
from harness.runtime.providers.shapes import ProviderResponse, function_call_item


def _get(value: Any, key: str, default: Any = None) -> Any:
    return value.get(key, default) if isinstance(value, Mapping) else getattr(value, key, default)


def to_request(request: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(request)
    if out.get("tools"):
        out["tools"] = native_tools.openai_tools(out["tools"])
    if "tool_choice" in out:
        out["tool_choice"] = native_tools.openai_tool_choice(out["tool_choice"])
    raw_input = out.get("input")
    if isinstance(raw_input, list):
        out["input"] = native_tools.openai_input(raw_input)
    return out


def _dump(item: Any) -> dict[str, Any]:
    return dict(item) if isinstance(item, Mapping) else item.model_dump(mode="json", exclude_none=True)


def from_response(response: Any) -> Any:
    items = list(_get(response, "output") or [])
    if not any(_get(item, "type") == "computer_call" for item in items):
        return response
    output: list[Any] = []
    replay: list[dict[str, Any]] = []
    checks: dict[str, list[dict[str, str | None]]] = {}
    for item in items:
        kind = _get(item, "type")
        if kind == "computer_call":
            pending = native_tools.safety_checks(item)
            for index, call in enumerate(native_tools.openai_calls(item)):
                output.append(function_call_item(call_id=call["call_id"], name=call["name"],
                                                 arguments=call["arguments"]))
                replay.append(call)
                if pending and index == 0:  # một lần duyệt cho cả `computer_call`, trước action đầu tiên
                    checks[call["call_id"]] = pending
            continue
        output.append(item)
        if kind in ("function_call", "message"):
            data = _dump(item)
            if kind == "function_call":
                data.pop("id", None)
            replay.append(data)
        elif _get(item, "id"):
            replay.append({"type": "item_reference", "id": _get(item, "id")})
    return ProviderResponse(provider="openai", model=str(_get(response, "model") or ""), output=output,
                            usage=_get(response, "usage"), stop_reason=_get(response, "status"),
                            output_parsed=_get(response, "output_parsed"), cai_replay=replay,
                            id=_get(response, "id"), safety_checks=checks)


class _Stream:
    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._stream: Any = None

    def __enter__(self) -> "_Stream":
        self._stream = self._manager.__enter__()
        return self

    def __exit__(self, *exc: Any) -> Any:
        return self._manager.__exit__(*exc)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._stream)

    def get_final_response(self) -> Any:
        return from_response(self._stream.get_final_response())


class _Responses:
    def __init__(self, client: Any) -> None:
        self._client = client

    def create(self, **request: Any) -> Any:
        return from_response(self._client.responses.create(**to_request(request)))

    def parse(self, **request: Any) -> Any:
        return from_response(self._client.responses.parse(**to_request(request)))

    def stream(self, **request: Any) -> _Stream:
        return _Stream(self._client.responses.stream(**to_request(request)))


class OpenAIComputerClient:
    """Client OpenAI với tool `computer` gốc; mọi thuộc tính khác chuyển thẳng cho client gốc."""

    provider = "openai"

    def __init__(self, client: Any) -> None:
        self._client = client
        self.responses = _Responses(client)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)
