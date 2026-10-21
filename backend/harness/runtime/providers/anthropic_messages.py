"""Adapter Anthropic Messages API (Spec 120 §4): request dạng Responses API → `client.beta.messages.stream`, response về
dạng Responses (`shapes.ProviderResponse`).

Quy đổi input (item của transcript Spec 046):

- `instructions` → `system` (một block, `cache_control` tường minh: prefix ổn định của mọi lượt);
- message `user` → block text/ảnh (`input_image` data URL → ảnh base64); text có `prompt_cache_breakpoint` (Spec 046 §7)
  → `cache_control` (tối đa 2), cộng cache tự động ở cấp request cho phần đuôi đang dài ra — đủ 4 breakpoint;
- message `developer` (chỉ dẫn bước) → message `role: system` giữa hội thoại khi hợp lệ (ngay sau user, cuối mảng hoặc
  trước assistant), không thì text `<system-reminder>` trong lượt user;
- `function_call` → `tool_use`, `function_call_output` → `tool_result` (đứng đầu message user kế tiếp; output dạng danh
  sách chữ + ảnh của tool máy tính, Spec 170 §7 → block text/image trong `tool_result`);
- item mang block gốc của Anthropic (`cai_replay`: thinking có chữ ký, text, tool_use) → gửi lại nguyên văn;
  `item_reference` và item reasoning của OpenAI bị bỏ (transcript dựng lại khi đổi model, nên thực tế không gặp).

Model Claude hiện hành (Opus/Sonnet/Haiku 5.5, Fable 5.1) luôn suy nghĩ (`thinking: adaptive`), không cho ép tool
(`tool_choice` any/tool trả 400: port ghi ràng buộc vào chỉ dẫn bước) và kiểm chữ ký thinking theo hội thoại (preserved
thinking): transcript chỉ nối thêm, trừ lược kết quả cũ của Spec 041 — nên request bật beta
`thinking-binding-controls-2026-08-01` với `prefix_mismatch_behavior: drop_block` (block thinking hỏng bị bỏ, request
vẫn chạy). Tính năng model/tổ chức không nhận (400 nêu đúng tham số) được tắt theo model và gửi lại — như AB-19 ở port
OpenAI. `stop_reason: refusal` (sau fallback phía server `fallbacks: "default"`) → `ModelRefused`.
"""

import json
import logging
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from harness.runtime.providers import native_tools
from harness.runtime.providers.shapes import (
    InputTokensDetails, ModelRefused, OutputTokensDetails, ProviderCapabilityError, ProviderResponse, Usage, event,
    function_call_item, message_item, reasoning_item,
)

logger = logging.getLogger(__name__)

PROVIDER = "anthropic"
THINKING_BINDING_BETA = "thinking-binding-controls-2026-08-01"
REFUSAL_FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MAX_TOKENS = 4096
# Ảnh Anthropic nhận (base64); loại khác gửi thành ghi chú chữ.
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
EPHEMERAL = {"type": "ephemeral"}
# Breakpoint tường minh trong messages (system 1 + messages 2 + cache tự động 1 = trần 4 của API).
MAX_MESSAGE_BREAKPOINTS = 2
# Mức effort của catalog (theo Responses API) → `output_config.effort`.
EFFORT = {"minimal": "low", "low": "low", "medium": "medium", "high": "high", "xhigh": "xhigh", "max": "max"}
STEP_REMINDER = "<system-reminder>\n{text}\n</system-reminder>"
_ID = re.compile(r"[^A-Za-z0-9_-]")

# Tính năng tắt được theo model khi API từ chối (400 nêu tên tham số).
FEATURES = ("system_role", "eager_streaming", "strict", "binding", "fallbacks", "effort", "thinking", "auto_cache",
            "format", "toolsets")

# Tool hosted (type của Responses API) → tool Anthropic; step 5 (computer use) đăng ký mapper tại đây.
ToolMapper = Callable[[Mapping[str, Any]], dict[str, Any]]
_TOOL_MAPPERS: dict[str, ToolMapper] = {}


def register_tool_mapper(tool_type: str, mapper: ToolMapper) -> None:
    _TOOL_MAPPERS[tool_type] = mapper


def tool_call_id(value: str) -> str:
    """Id của tool_use theo luật của Anthropic (`[A-Za-z0-9_-]`, tối đa 64 ký tự); id do Anthropic cấp giữ nguyên."""
    cleaned = _ID.sub("_", value or "call")[:64]
    return cleaned or "call"


@dataclass(frozen=True)
class AnthropicOptions:
    """`refusal_fallback`: gửi `fallbacks: "default"` (model từ chối thì server chạy lại trên model dự phòng do
    Anthropic chọn); `thinking_binding`: beta drop_block; `image_input`: model nhận ảnh; `toolsets`: tool máy tính
    dạng `browser_toolset_20260801` / `computer_toolset_20260801` (`native_tools`)."""

    refusal_fallback: bool = True
    thinking_binding: bool = True
    image_input: bool = True
    # Spec 170 §8 (G6): binding `computer_tool: native` — function máy tính gửi dạng toolset gốc của Anthropic.
    toolsets: bool = False


# --- Request ---


def _text(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return []


def _image(part: Mapping[str, Any], image_input: bool) -> dict[str, Any]:
    url = str(part.get("image_url") or "")
    if image_input and url.startswith("data:") and ";base64," in url:
        mime, data = url[5:].split(";base64,", 1)
        if mime in IMAGE_TYPES:
            return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
    elif image_input and url.startswith(("https://", "http://")):
        return {"type": "image", "source": {"type": "url", "url": url}}
    return {"type": "text", "text": "[Ảnh đính kèm không gửi được cho model này]"}


def _parts(content: Any, image_input: bool) -> list[dict[str, Any]]:
    """Content của message Responses → block Anthropic; `prompt_cache_breakpoint` → `cache_control` (lọc lại sau)."""
    if isinstance(content, str):
        return _text(content)
    blocks: list[dict[str, Any]] = []
    for part in content or []:
        kind = part.get("type")
        if kind in ("input_text", "output_text", "text"):
            text = str(part.get("text") or "")
            if not text:
                continue
            block: dict[str, Any] = {"type": "text", "text": text}
            if "prompt_cache_breakpoint" in part:
                block["cache_control"] = dict(EPHEMERAL)
            blocks.append(block)
        elif kind == "input_image":
            blocks.append(_image(part, image_input))
    return blocks


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {"_invalid_arguments": str(raw)}
    return value if isinstance(value, dict) else {"_invalid_arguments": str(raw)}


def _native(item: Mapping[str, Any]) -> dict[str, Any] | None:
    native = item.get("native")
    if isinstance(native, Mapping) and native.get("provider") == PROVIDER and isinstance(native.get("block"), Mapping):
        return dict(native["block"])
    return None


def _tool_use(item: Mapping[str, Any], toolsets: bool) -> dict[str, Any]:
    """`function_call` → `tool_use`: block gốc nếu có (toolset tắt thì bỏ `toolset_name`, đổi lại tên function); function
    của member toolset dựng thành lời gọi toolset khi toolset đang bật."""
    native = _native(item)
    call_id = tool_call_id(str(item.get("call_id") or ""))
    name = str(item.get("name") or "")
    if native is not None and native.get("toolset_name") and not toolsets:
        function, args = native_tools.from_toolset_call(str(native["toolset_name"]), str(native.get("name") or ""),
                                                        native.get("input") or {})
        return {"type": "tool_use", "id": native.get("id") or call_id, "name": function, "input": args}
    if native is not None:
        return native
    arguments = _arguments(item.get("arguments"))
    member = native_tools.to_toolset_call(name, arguments) if toolsets else None
    if member is not None:
        return {"type": "tool_use", "id": call_id, **member}
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


def _segments(items: list[Mapping[str, Any]], image_input: bool, toolsets: bool = False) -> list[dict[str, Any]]:
    """Item của transcript → đoạn (role, blocks) theo thứ tự; `step` = message developer (quyết định dạng sau)."""
    out: list[dict[str, Any]] = []
    members: dict[str, tuple[str, str]] = {}  # tool_use id → (toolset, member) của lời gọi toolset
    for item in items:
        kind = item.get("type")
        role = item.get("role")
        if kind == "item_reference":
            continue
        if kind == "reasoning":
            block = item.get("block") if item.get("provider") == PROVIDER else None
            if isinstance(block, Mapping):
                out.append({"role": "assistant", "blocks": [dict(block)]})
            continue
        if kind == "anthropic_block" and isinstance(item.get("block"), Mapping):
            out.append({"role": "assistant", "blocks": [dict(item["block"])]})
            continue
        if kind == "function_call":
            block = _tool_use(item, toolsets)
            if block.get("toolset_name"):
                members[str(block.get("id"))] = (str(block["toolset_name"]), str(block.get("name") or ""))
            out.append({"role": "assistant", "blocks": [block]})
            continue
        if kind == "function_call_output":
            output = item.get("output")
            if isinstance(output, list):  # Spec 170 §7: chữ + ảnh chụp → block text/image trong tool_result
                content: Any = [{key: value for key, value in block.items() if key != "cache_control"}
                                for block in _parts(output, image_input)] or "{}"
            else:
                text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, default=str)
                content = text or "{}"
            use_id = tool_call_id(str(item.get("call_id") or ""))
            block = {"type": "tool_result", "tool_use_id": use_id, "content": content}
            if use_id in members:  # Spec 170 §8: kết quả của member toolset theo luật toolset
                block = native_tools.toolset_result(*members[use_id], block, output)
            out.append({"role": "user", "blocks": [block]})
            continue
        if role == "developer" or role == "system":
            text = "\n".join(block["text"] for block in _parts(item.get("content"), False) if block["type"] == "text")
            if text:
                out.append({"role": "step", "text": text})
            continue
        if role == "assistant":
            native = _native(item)
            blocks = [native] if native is not None else [
                {"type": "text", "text": block["text"]} for block in _parts(item.get("content"), False)
                if block["type"] == "text"]
            if blocks:
                out.append({"role": "assistant", "blocks": blocks})
            continue
        if role == "user" or role is None:
            blocks = _parts(item.get("content"), image_input)
            if blocks:
                out.append({"role": "user", "blocks": blocks})
    return out


def to_messages(items: list[Mapping[str, Any]], *, system_role: bool = True,
                image_input: bool = True, toolsets: bool = False) -> list[dict[str, Any]]:
    """Input Responses → `messages` của Messages API (đã gộp role liền nhau, tool_result ghép đúng tool_use)."""
    segments = _segments(items, image_input, toolsets)
    resolved: list[dict[str, Any]] = []
    for index, segment in enumerate(segments):
        if segment["role"] != "step":
            resolved.append(segment)
            continue
        previous = next((item["role"] for item in reversed(resolved)), None)
        following = next((item["role"] for item in segments[index + 1:] if item["role"] != "step"), None)
        if system_role and previous == "user" and following in (None, "assistant"):
            resolved.append({"role": "system", "blocks": [{"type": "text", "text": segment["text"]}]})
        else:
            resolved.append({"role": "user", "blocks": [{"type": "text",
                                                         "text": STEP_REMINDER.format(text=segment["text"])}]})
    messages: list[dict[str, Any]] = []
    for segment in resolved:
        if messages and messages[-1]["role"] == segment["role"] and segment["role"] != "system":
            messages[-1]["content"].extend(segment["blocks"])
        else:
            messages.append({"role": segment["role"], "content": list(segment["blocks"])})
    _pair_tool_results(messages)
    _limit_breakpoints(messages)
    return messages


def _pair_tool_results(messages: list[dict[str, Any]]) -> None:
    """`tool_result` đứng đầu message user ngay sau assistant có `tool_use` cùng id; kết quả mồ côi (lời gọi không còn
    trong input) thành chữ để không bị API từ chối."""
    for index, message in enumerate(messages):
        if message["role"] != "user":
            continue
        previous = messages[index - 1] if index else None
        calls = {block.get("id") for block in (previous or {}).get("content", [])
                 if previous and previous["role"] == "assistant" and block.get("type") == "tool_use"}
        results, others = [], []
        for block in message["content"]:
            if block.get("type") != "tool_result":
                others.append(block)
            elif block.get("tool_use_id") in calls:
                results.append(block)
            else:
                others.append({"type": "text", "text": f"Kết quả lời gọi {block.get('tool_use_id')}: "
                                                       f"{block.get('content')}"})
        message["content"] = [*results, *others]


def _limit_breakpoints(messages: list[dict[str, Any]]) -> None:
    marked = [block for message in messages for block in message["content"] if "cache_control" in block]
    for block in marked[:-MAX_MESSAGE_BREAKPOINTS] if len(marked) > MAX_MESSAGE_BREAKPOINTS else []:
        block.pop("cache_control", None)


def _tools(tools: list[Mapping[str, Any]], disabled: frozenset[str], toolsets: bool = False) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tool in native_tools.anthropic_tools(tools) if toolsets else tools:
        kind = tool.get("type")
        if kind in (native_tools.BROWSER_TOOLSET, native_tools.COMPUTER_TOOLSET):
            out.append(dict(tool))
            continue
        if kind == "function":
            item: dict[str, Any] = {"name": tool["name"], "description": tool.get("description") or "",
                                    "input_schema": tool.get("parameters") or {"type": "object", "properties": {}}}
            if tool.get("strict") and "strict" not in disabled:
                item["strict"] = True
            if "eager_streaming" not in disabled:
                item["eager_input_streaming"] = True
            out.append(item)
            continue
        mapper = _TOOL_MAPPERS.get(str(kind))
        if mapper is None:
            raise ProviderCapabilityError(f"Anthropic không có tool tương ứng với tool hosted `{kind}`")
        out.append(mapper(tool))
    return out


def build_request(request: Mapping[str, Any], *, options: AnthropicOptions = AnthropicOptions(),
                  disabled: frozenset[str] = frozenset()) -> dict[str, Any]:
    """kwargs của `client.beta.messages.stream` từ request dạng Responses (không gồm `output_format`)."""
    raw_input = request.get("input") or []
    items = [{"role": "user", "content": raw_input}] if isinstance(raw_input, str) else list(raw_input)
    toolsets = options.toolsets and "toolsets" not in disabled
    kwargs: dict[str, Any] = {
        "model": request["model"],
        "max_tokens": int(request.get("max_output_tokens") or DEFAULT_MAX_TOKENS),
        "messages": to_messages(items, system_role="system_role" not in disabled, image_input=options.image_input,
                                toolsets=toolsets),
    }
    if not kwargs["messages"] or kwargs["messages"][0]["role"] != "user":
        kwargs["messages"].insert(0, {"role": "user", "content": [{"type": "text", "text": "(bắt đầu)"}]})
    instructions = request.get("instructions")
    if instructions:
        kwargs["system"] = [{"type": "text", "text": str(instructions), "cache_control": dict(EPHEMERAL)}]
    if "auto_cache" not in disabled:
        kwargs["cache_control"] = dict(EPHEMERAL)
    if request.get("timeout") is not None:
        kwargs["timeout"] = request["timeout"]
    tools = request.get("tools") or []
    if tools:
        kwargs["tools"] = _tools(tools, disabled, toolsets)
        # Model hiện hành từ chối ép tool (any/tool): luôn `auto`; port ghi ràng buộc vào chỉ dẫn bước.
        choice = request.get("tool_choice")
        kwargs["tool_choice"] = {"type": "none"} if choice == "none" else {"type": "auto"}
        if request.get("parallel_tool_calls") is False:
            kwargs["tool_choice"]["disable_parallel_tool_use"] = True
    reasoning = request.get("reasoning") or {}
    betas: list[str] = []
    if "thinking" not in disabled:
        thinking: dict[str, Any] = {"type": "adaptive", "display": "summarized" if reasoning.get("summary") else "omitted"}
        if options.thinking_binding and "binding" not in disabled:
            thinking["block_binding"] = {"prefix_mismatch_behavior": "drop_block"}
            betas.append(THINKING_BINDING_BETA)
        kwargs["thinking"] = thinking
    effort = EFFORT.get(str(reasoning.get("effort"))) if reasoning.get("effort") else None
    if effort and "effort" not in disabled:
        kwargs["output_config"] = {"effort": effort}
    if options.refusal_fallback and "fallbacks" not in disabled:
        kwargs["fallbacks"] = "default"
        betas.append(REFUSAL_FALLBACK_BETA)
    if betas:
        kwargs["betas"] = betas
    return kwargs


_REJECT_HINTS = (
    ("binding", ("block_binding", THINKING_BINDING_BETA)),
    ("fallbacks", ("fallbacks", REFUSAL_FALLBACK_BETA)),
    ("system_role", ("role 'system'", 'role "system"', "system role", "roles: system")),
    ("eager_streaming", ("eager_input_streaming",)),
    ("strict", ("strict",)),
    ("effort", ("effort",)),
    ("format", ("output_format", "output_config.format", "json_schema")),
    ("auto_cache", ("cache_control",)),
    ("thinking", ("thinking",)),
    ("toolsets", (native_tools.BROWSER_TOOLSET, native_tools.COMPUTER_TOOLSET, "toolset_name", "toolset")),
)


def rejected_feature(exc: Exception, kwargs: Mapping[str, Any], disabled: frozenset[str],
                     *, structured: bool = False) -> str | None:
    """Tính năng mà lỗi 400 của API nêu tên (và request đang dùng); None = lỗi khác (raise nguyên)."""
    if getattr(exc, "status_code", None) != 400:
        return None
    text = str(exc).lower()
    if "signature" in text or "bound to a different conversation" in text:
        return None
    used = {
        "binding": "block_binding" in (kwargs.get("thinking") or {}),
        "fallbacks": "fallbacks" in kwargs,
        "system_role": any(message.get("role") == "system" for message in kwargs.get("messages", [])),
        "eager_streaming": any(tool.get("eager_input_streaming") for tool in kwargs.get("tools", [])),
        "strict": any(tool.get("strict") for tool in kwargs.get("tools", [])),
        "effort": "effort" in (kwargs.get("output_config") or {}),
        "format": structured,
        "auto_cache": "cache_control" in kwargs,
        "thinking": "thinking" in kwargs,
        "toolsets": any(str(tool.get("type", "")).endswith("_toolset_20260801") for tool in kwargs.get("tools", [])),
    }
    for feature, hints in _REJECT_HINTS:
        if feature not in disabled and used[feature] and any(hint.lower() in text for hint in hints):
            return feature
    return None


def signature_rejected(exc: Exception) -> bool:
    text = str(exc).lower()
    return getattr(exc, "status_code", None) == 400 and "signature" in text and "thinking" in text


def strip_thinking(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bỏ mọi block thinking của lịch sử (phục hồi khi API báo chữ ký hỏng, beta drop_block không dùng được)."""
    out = []
    for message in messages:
        content = [block for block in message["content"]
                   if not (isinstance(block, Mapping) and block.get("type") in ("thinking", "redacted_thinking"))]
        if content:
            out.append({**message, "content": content})
    return out


# --- Response ---


def _dump(block: Any) -> dict[str, Any]:
    if isinstance(block, Mapping):
        return dict(block)
    return block.model_dump(mode="json", exclude_none=True)


def to_usage(usage: Any) -> Usage | None:
    if usage is None:
        return None
    base = int(getattr(usage, "input_tokens", 0) or 0)
    write = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    read = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    details = getattr(usage, "output_tokens_details", None)
    thinking = getattr(details, "thinking_tokens", None)
    return Usage(input_tokens=base + write + read, output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                 input_tokens_details=InputTokensDetails(cached_tokens=read, cache_write_tokens=write),
                 output_tokens_details=OutputTokensDetails(reasoning_tokens=thinking if isinstance(thinking, int)
                                                           else None))


def to_response(message: Any) -> ProviderResponse:
    """Message cuối của stream → `ProviderResponse`. Hết `max_tokens` giữa lời gọi tool: bỏ tool_use (đối số có thể
    bị cắt) — port coi là lượt không có lời gọi hợp lệ và cho model sửa."""
    stop = getattr(message, "stop_reason", None)
    if stop == "refusal":
        details = getattr(message, "stop_details", None)
        raise ModelRefused(getattr(details, "category", None))
    truncated = stop in ("max_tokens", "model_context_window_exceeded")
    output: list[Any] = []
    replay: list[dict[str, Any]] = []
    for block in getattr(message, "content", None) or []:
        kind = getattr(block, "type", None) if not isinstance(block, Mapping) else block.get("type")
        raw = _dump(block)
        if kind in ("thinking", "redacted_thinking"):
            output.append(reasoning_item(str(raw.get("thinking") or "")))
            replay.append({"type": "reasoning", "provider": PROVIDER, "block": raw})
        elif kind == "text":
            text = str(raw.get("text") or "")
            if not text:
                continue
            output.append(message_item(text))
            replay.append({"role": "assistant", "content": [{"type": "output_text", "text": text}],
                           "native": {"provider": PROVIDER, "block": raw}})
        elif kind == "tool_use":
            if truncated:
                continue
            name, args = str(raw.get("name") or ""), raw.get("input") or {}
            if raw.get("toolset_name") in native_tools.TOOLSET_TYPES:  # Spec 170 §8: member toolset → function chuẩn
                name, args = native_tools.from_toolset_call(str(raw["toolset_name"]), name, args)
            arguments = json.dumps(args, ensure_ascii=False)
            call_id = str(raw.get("id") or "")
            output.append(function_call_item(call_id=call_id, name=name, arguments=arguments))
            replay.append({"type": "function_call", "call_id": call_id, "name": name,
                           "arguments": arguments, "native": {"provider": PROVIDER, "block": raw}})
        else:  # block khác của provider (ví dụ đánh dấu fallback phía server): gửi lại nguyên văn
            replay.append({"type": "anthropic_block", "provider": PROVIDER, "block": raw})
    return ProviderResponse(provider=PROVIDER, model=str(getattr(message, "model", "") or ""), output=output,
                            usage=to_usage(getattr(message, "usage", None)), stop_reason=stop, cai_replay=replay,
                            id=getattr(message, "id", None))


def parse_text(text: str, text_format: Any) -> Any:
    """Structured output dự phòng (model không nhận `output_config.format`): object JSON đầu tiên trong chữ."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return text_format.model_validate_json(text[start:end + 1])
    except Exception:  # noqa: BLE001 — sai schema = không có output (caller xử lý như model không trả)
        return None


# --- Client ---


class _Stream:
    """Context manager như `client.responses.stream`: mở stream Anthropic (thử lại khi tính năng bị từ chối), phát sự
    kiện dạng Responses API, `get_final_response()` trả `ProviderResponse`."""

    def __init__(self, owner: "AnthropicMessagesClient", request: Mapping[str, Any]) -> None:
        self._owner = owner
        self._request = request
        self._manager: Any = None
        self._stream: Any = None

    def __enter__(self) -> "_Stream":
        self._manager, self._stream = self._owner._open(self._request)
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._manager is not None:
            self._manager.__exit__(*exc)

    def __iter__(self) -> Iterator[Any]:
        thinking_blocks = 0
        for raw in self._stream:
            kind = getattr(raw, "type", None)
            if kind == "content_block_start":
                block = raw.content_block
                block_type = getattr(block, "type", None)
                if block_type == "tool_use":
                    yield event("response.output_item.added", output_index=raw.index,
                                item=function_call_item(call_id=getattr(block, "id", ""),
                                                        name=getattr(block, "name", ""), arguments=""))
                elif block_type == "thinking":
                    if thinking_blocks:
                        yield event("response.reasoning_summary_part.added", summary_index=thinking_blocks)
                    thinking_blocks += 1
            elif kind == "content_block_delta":
                delta = raw.delta
                delta_type = getattr(delta, "type", None)
                if delta_type == "text_delta":
                    yield event("response.output_text.delta", output_index=raw.index, delta=delta.text)
                elif delta_type == "input_json_delta":
                    yield event("response.function_call_arguments.delta", output_index=raw.index,
                                delta=delta.partial_json)
                elif delta_type == "thinking_delta":
                    yield event("response.reasoning_summary_text.delta", delta=delta.thinking)

    def get_final_response(self) -> ProviderResponse:
        message = self._stream.get_final_message()
        return self._owner._finish(message, self._request)


class _Responses:
    def __init__(self, owner: "AnthropicMessagesClient") -> None:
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


class AnthropicMessagesClient:
    """Facade như client OpenAI ở phần port dùng (`responses.create/parse/stream`) trên client `anthropic.Anthropic`.

    Luôn stream bên trong (request dài/`max_tokens` lớn không vướng timeout của request thường). Tính năng bị model
    từ chối nhớ theo model trong process (`_disabled`)."""

    provider = PROVIDER

    def __init__(self, client: Any, *, options: AnthropicOptions = AnthropicOptions()) -> None:
        self._client = client
        self._options = options
        self._disabled: dict[str, frozenset[str]] = {}
        self.responses = _Responses(self)

    def disabled(self, model: str) -> frozenset[str]:
        return self._disabled.get(model, frozenset())

    def _open(self, request: Mapping[str, Any]) -> tuple[Any, Any]:
        model = str(request["model"])
        text_format = request.get("text_format")
        stripped = False
        for _ in range(len(FEATURES) + 2):
            disabled = self.disabled(model)
            kwargs = build_request(request, options=self._options, disabled=disabled)
            if stripped:
                kwargs["messages"] = strip_thinking(kwargs["messages"])
            structured = text_format is not None and "format" not in disabled
            if structured:
                from anthropic import transform_schema

                kwargs["output_config"] = {**kwargs.get("output_config", {}), "format": {
                    "type": "json_schema", "schema": transform_schema(text_format.model_json_schema())}}
            elif text_format is not None:
                schema = json.dumps(text_format.model_json_schema(), ensure_ascii=False)
                kwargs.setdefault("system", []).append(
                    {"type": "text", "text": f"Trả lời đúng một object JSON theo schema sau, không thêm chữ khác: "
                                             f"{schema}"})
            manager = self._client.beta.messages.stream(**kwargs)
            try:
                return manager, manager.__enter__()
            except Exception as exc:
                feature = rejected_feature(exc, kwargs, disabled, structured=structured)
                if feature is not None:
                    logger.info("model %s không nhận %s; gửi lại không có tính năng này", model, feature)
                    self._disabled[model] = disabled | {feature}
                    continue
                if signature_rejected(exc) and not stripped:
                    logger.warning("model %s báo chữ ký thinking không hợp lệ; gửi lại không có block thinking cũ",
                                   model)
                    stripped = True
                    continue
                raise
        raise RuntimeError("anthropic: quá số lần gửi lại khi tắt tính năng")  # pragma: no cover - FEATURES hữu hạn

    def _finish(self, message: Any, request: Mapping[str, Any]) -> ProviderResponse:
        response = to_response(message)
        text_format = request.get("text_format")
        if text_format is not None:
            response.output_parsed = parse_text(response.output_text, text_format)
        return response
