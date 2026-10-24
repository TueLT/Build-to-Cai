"""Adapter Chat Completions cho endpoint tương thích OpenAI (Spec 120 §5): vLLM, Ollama, LM Studio, model tự host hoặc
endpoint riêng của tổ chức. Request dạng Responses API → `client.chat.completions.create(stream=True)`, response về dạng
Responses (`shapes.ProviderResponse`).

Quy đổi input: `instructions` → message `system` đầu; message `developer` (chỉ dẫn bước) → text `<system-reminder>` trong
lượt user (chat template của nhiều model mở chỉ nhận system ở đầu); `function_call` → `tool_calls` của assistant,
`function_call_output` → message `tool` (ảnh chụp của tool máy tính → message user ngay sau); reasoning và `item_reference` bị bỏ. Message user liền nhau được gộp (template
đòi luân phiên user/assistant). Tham số server không nhận (400/422 nêu tên tham số: `stream_options`, `strict`,
`tool_choice`, `parallel_tool_calls`, `reasoning_effort`, `response_format`, ảnh) được tắt theo model rồi gửi lại.
"""

import json
import logging
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from harness.runtime.providers.anthropic_messages import STEP_REMINDER, parse_text
from harness.runtime.providers.shapes import (
    InputTokensDetails, ModelRefused, OutputTokensDetails, ProviderCapabilityError, ProviderResponse, Usage, event,
    function_call_item, message_item, reasoning_item,
)

logger = logging.getLogger(__name__)

PROVIDER = "openai_compatible"
DEFAULT_MAX_TOKENS = 4096
FEATURES = ("stream_options", "strict", "tool_choice", "parallel_tool_calls", "reasoning_effort", "response_format",
            "images")
_HINTS = {
    "stream_options": ("stream_options", "include_usage"),
    "strict": ("strict",),
    "tool_choice": ("tool_choice",),
    "parallel_tool_calls": ("parallel_tool_calls",),
    "reasoning_effort": ("reasoning_effort",),
    "response_format": ("response_format", "json_schema"),
    "images": ("image_url", "image", "vision", "multimodal"),
}


@dataclass(frozen=True)
class ChatOptions:
    image_input: bool = True


def _content(content: Any, images: bool) -> str | list[dict[str, Any]]:
    """Content Responses → content Chat: chỉ có chữ thì là chuỗi (server cũ chỉ nhận chuỗi)."""
    if isinstance(content, str):
        return content
    parts: list[dict[str, Any]] = []
    for part in content or []:
        kind = part.get("type")
        if kind in ("input_text", "output_text", "text") and part.get("text"):
            parts.append({"type": "text", "text": str(part["text"])})
        elif kind == "input_image":
            url = part.get("image_url")
            if images and url:
                parts.append({"type": "image_url", "image_url": {"url": url}})
            else:
                parts.append({"type": "text", "text": "[Ảnh đính kèm không gửi được cho model này]"})
    if all(part["type"] == "text" for part in parts):
        return "\n\n".join(part["text"] for part in parts)
    return parts


def _join(left: Any, right: Any) -> Any:
    if isinstance(left, str) and isinstance(right, str):
        return "\n\n".join(text for text in (left, right) if text)
    as_parts = lambda value: [{"type": "text", "text": value}] if isinstance(value, str) else list(value)  # noqa: E731
    return [*as_parts(left), *as_parts(right)]


def to_messages(instructions: str | None, items: list[Mapping[str, Any]], *, images: bool = True) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": instructions}] if instructions else []
    # Spec 170 §7: message `tool` chỉ mang chữ (server tương thích chỉ nhận chuỗi); ảnh chụp của kết quả tool máy tính
    # đi trong một message user ngay sau dãy message `tool` của lô.
    shots: list[dict[str, Any]] = []

    def flush() -> None:
        if shots:
            messages.append({"role": "user", "content": _content(list(shots), images)})
            shots.clear()

    for item in items:
        kind = item.get("type")
        role = item.get("role")
        if kind in ("item_reference", "reasoning", "anthropic_block"):
            continue
        if kind != "function_call_output":
            flush()
        if kind == "function_call":
            call = {"id": str(item.get("call_id") or ""), "type": "function",
                    "function": {"name": str(item.get("name") or ""), "arguments": str(item.get("arguments") or "{}")}}
            if messages and messages[-1]["role"] == "assistant":
                messages[-1].setdefault("tool_calls", []).append(call)
            else:
                messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
            continue
        if kind == "function_call_output":
            output = item.get("output")
            call_id = str(item.get("call_id") or "")
            if isinstance(output, list):
                text = "\n\n".join(str(part.get("text") or "") for part in output if part.get("type") == "input_text")
                pictures = [part for part in output if part.get("type") == "input_image"]
                if pictures:
                    shots.extend([{"type": "input_text", "text": f"Ảnh của kết quả {call_id}:"}, *pictures])
                output = text or "{}"
            messages.append({"role": "tool", "tool_call_id": call_id,
                             "content": output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)})
            continue
        if role in ("developer", "system"):
            text = _content(item.get("content"), False)
            role, content = "user", STEP_REMINDER.format(text=text if isinstance(text, str) else "")
        elif role == "assistant":
            content = _content(item.get("content"), False)
            if messages and messages[-1]["role"] == "assistant" and not messages[-1].get("tool_calls"):
                messages[-1]["content"] = _join(messages[-1]["content"] or "", content)
            else:
                messages.append({"role": "assistant", "content": content})
            continue
        else:
            role, content = "user", _content(item.get("content"), images)
        if not content:
            continue
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"] = _join(messages[-1]["content"], content)
        else:
            messages.append({"role": role, "content": content})
    flush()
    return messages


def _tools(tools: list[Mapping[str, Any]], strict: bool) -> list[dict[str, Any]]:
    out = []
    for tool in tools:
        if tool.get("type") != "function":
            raise ProviderCapabilityError(f"endpoint Chat Completions không có tool hosted `{tool.get('type')}`")
        function: dict[str, Any] = {"name": tool["name"], "description": tool.get("description") or "",
                                    "parameters": tool.get("parameters") or {"type": "object", "properties": {}}}
        if strict and tool.get("strict"):
            function["strict"] = True
        out.append({"type": "function", "function": function})
    return out


def _tool_choice(choice: Any) -> Any:
    if choice in (None, "auto", "none", "required"):
        return choice
    if isinstance(choice, Mapping) and choice.get("type") == "function" and choice.get("name"):
        return {"type": "function", "function": {"name": choice["name"]}}
    return "required"  # allowed_tools: Chat Completions không giới hạn tập con; port ghi ràng buộc vào chỉ dẫn bước


def build_request(request: Mapping[str, Any], *, options: ChatOptions = ChatOptions(),
                  disabled: frozenset[str] = frozenset()) -> dict[str, Any]:
    raw_input = request.get("input") or []
    items = [{"role": "user", "content": raw_input}] if isinstance(raw_input, str) else list(raw_input)
    kwargs: dict[str, Any] = {
        "model": request["model"],
        "messages": to_messages(request.get("instructions"), items,
                                images=options.image_input and "images" not in disabled),
        "max_tokens": int(request.get("max_output_tokens") or DEFAULT_MAX_TOKENS),
        "stream": True,
    }
    if "stream_options" not in disabled:
        kwargs["stream_options"] = {"include_usage": True}
    if request.get("timeout") is not None:
        kwargs["timeout"] = request["timeout"]
    tools = request.get("tools") or []
    if tools:
        kwargs["tools"] = _tools(tools, "strict" not in disabled)
        choice = _tool_choice(request.get("tool_choice"))
        if choice is not None and "tool_choice" not in disabled:
            kwargs["tool_choice"] = choice
        if request.get("parallel_tool_calls") is not None and "parallel_tool_calls" not in disabled:
            kwargs["parallel_tool_calls"] = bool(request["parallel_tool_calls"])
    effort = (request.get("reasoning") or {}).get("effort")
    if effort and "reasoning_effort" not in disabled:
        kwargs["reasoning_effort"] = effort
    text_format = request.get("text_format")
    if text_format is not None:
        schema = text_format.model_json_schema()
        if "response_format" not in disabled:
            kwargs["response_format"] = {"type": "json_schema", "json_schema": {
                "name": text_format.__name__.strip("_") or "output", "schema": schema}}
        else:
            note = ("Trả lời đúng một object JSON theo schema sau, không thêm chữ khác: "
                    + json.dumps(schema, ensure_ascii=False))
            kwargs["messages"].insert(0 if not kwargs["messages"] or kwargs["messages"][0]["role"] != "system" else 1,
                                      {"role": "system", "content": note})
    return kwargs


def rejected_feature(exc: Exception, kwargs: Mapping[str, Any], disabled: frozenset[str]) -> str | None:
    if getattr(exc, "status_code", None) not in (400, 422):
        return None
    text = str(exc).lower()
    used = {
        "stream_options": "stream_options" in kwargs,
        "strict": any(tool["function"].get("strict") for tool in kwargs.get("tools", [])),
        "tool_choice": "tool_choice" in kwargs,
        "parallel_tool_calls": "parallel_tool_calls" in kwargs,
        "reasoning_effort": "reasoning_effort" in kwargs,
        "response_format": "response_format" in kwargs,
        "images": any(isinstance(message.get("content"), list) and any(
            part.get("type") == "image_url" for part in message["content"]) for message in kwargs.get("messages", [])),
    }
    for feature in FEATURES:
        if feature not in disabled and used[feature] and any(hint in text for hint in _HINTS[feature]):
            return feature
    return None


class _Accumulator:
    """Gom chunk của stream thành response cuối và phát sự kiện dạng Responses API."""

    def __init__(self, model: str) -> None:
        self.model = model
        self.text: list[str] = []
        self.reasoning: list[str] = []
        self.calls: dict[int, dict[str, Any]] = {}
        self.finish: str | None = None
        self.usage: Any = None
        self.refusal: list[str] = []

    def feed(self, chunk: Any) -> Iterator[Any]:
        if getattr(chunk, "usage", None) is not None:
            self.usage = chunk.usage
        for choice in getattr(chunk, "choices", None) or []:
            if getattr(choice, "finish_reason", None):
                self.finish = choice.finish_reason
            delta = getattr(choice, "delta", None)
            if delta is None:
                continue
            reasoning = getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None)
            if isinstance(reasoning, str) and reasoning:
                self.reasoning.append(reasoning)
                yield event("response.reasoning_summary_text.delta", delta=reasoning)
            refusal = getattr(delta, "refusal", None)
            if isinstance(refusal, str) and refusal:
                self.refusal.append(refusal)
            if isinstance(getattr(delta, "content", None), str) and delta.content:
                self.text.append(delta.content)
                yield event("response.output_text.delta", output_index=0, delta=delta.content)
            for call in getattr(delta, "tool_calls", None) or []:
                index = int(getattr(call, "index", 0) or 0)
                function = getattr(call, "function", None)
                state = self.calls.get(index)
                if state is None:
                    state = self.calls[index] = {"id": getattr(call, "id", None) or f"call_{uuid.uuid4().hex[:24]}",
                                                 "name": getattr(function, "name", None) or "", "arguments": []}
                    yield event("response.output_item.added", output_index=index + 1,
                                item=function_call_item(call_id=state["id"], name=state["name"], arguments=""))
                elif getattr(function, "name", None) and not state["name"]:
                    state["name"] = function.name
                arguments = getattr(function, "arguments", None)
                if arguments:
                    state["arguments"].append(arguments)
                    yield event("response.function_call_arguments.delta", output_index=index + 1, delta=arguments)

    def response(self, text_format: Any) -> ProviderResponse:
        if self.refusal or self.finish == "content_filter":
            raise ModelRefused("content_filter" if self.finish == "content_filter" else None)
        output: list[Any] = []
        replay: list[dict[str, Any]] = []
        reasoning = "".join(self.reasoning)
        if reasoning:
            output.append(reasoning_item(reasoning))
        text = "".join(self.text)
        if text:
            output.append(message_item(text))
            replay.append({"role": "assistant", "content": text})
        if self.finish != "length":  # bị cắt giữa đối số: bỏ lời gọi, port cho model sửa
            for index in sorted(self.calls):
                state = self.calls[index]
                arguments = "".join(state["arguments"]) or "{}"
                output.append(function_call_item(call_id=state["id"], name=state["name"], arguments=arguments))
                replay.append({"type": "function_call", "call_id": state["id"], "name": state["name"],
                               "arguments": arguments})
        response = ProviderResponse(provider=PROVIDER, model=self.model, output=output, usage=_usage(self.usage),
                                    stop_reason=self.finish, cai_replay=replay)
        if text_format is not None:
            response.output_parsed = parse_text(text, text_format)
        return response


def _usage(usage: Any) -> Usage | None:
    if usage is None:
        return None
    prompt = getattr(usage, "prompt_tokens_details", None)
    completion = getattr(usage, "completion_tokens_details", None)
    cached = getattr(prompt, "cached_tokens", None)
    reasoning = getattr(completion, "reasoning_tokens", None)
    return Usage(input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                 output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                 input_tokens_details=InputTokensDetails(cached_tokens=cached if isinstance(cached, int) else 0),
                 output_tokens_details=OutputTokensDetails(reasoning_tokens=reasoning if isinstance(reasoning, int)
                                                           else None))


class _Stream:
    def __init__(self, owner: "OpenAIChatClient", request: Mapping[str, Any]) -> None:
        self._owner = owner
        self._request = request
        self._stream: Any = None
        self._acc = _Accumulator(str(request["model"]))

    def __enter__(self) -> "_Stream":
        self._stream = self._owner._open(self._request)
        return self

    def __exit__(self, *exc: Any) -> None:
        close = getattr(self._stream, "close", None)
        if callable(close):
            close()

    def __iter__(self) -> Iterator[Any]:
        for chunk in self._stream:
            yield from self._acc.feed(chunk)

    def get_final_response(self) -> ProviderResponse:
        return self._acc.response(self._request.get("text_format"))


class _Responses:
    def __init__(self, owner: "OpenAIChatClient") -> None:
        self._owner = owner

    def create(self, **request: Any) -> ProviderResponse:
        with self.stream(**request) as stream:
            for _ in stream:
                pass
            return stream.get_final_response()

    def parse(self, **request: Any) -> ProviderResponse:
        return self.create(**request)

    def stream(self, **request: Any) -> _Stream:
        return _Stream(self._owner, request)


class OpenAIChatClient:
    """Facade `responses.create/parse/stream` trên client `openai.OpenAI(base_url=...)` gọi Chat Completions."""

    provider = PROVIDER

    def __init__(self, client: Any, *, options: ChatOptions = ChatOptions()) -> None:
        self._client = client
        self._options = options
        self._disabled: dict[str, frozenset[str]] = {}
        self.responses = _Responses(self)

    def disabled(self, model: str) -> frozenset[str]:
        return self._disabled.get(model, frozenset())

    def _open(self, request: Mapping[str, Any]) -> Any:
        model = str(request["model"])
        for _ in range(len(FEATURES) + 1):
            disabled = self.disabled(model)
            kwargs = build_request(request, options=self._options, disabled=disabled)
            try:
                return self._client.chat.completions.create(**kwargs)
            except Exception as exc:
                feature = rejected_feature(exc, kwargs, disabled)
                if feature is None:
                    raise
                logger.info("endpoint model %s không nhận %s; gửi lại không có tham số này", model, feature)
                self._disabled[model] = disabled | {feature}
        raise RuntimeError("chat completions: quá số lần gửi lại khi tắt tham số")  # pragma: no cover
