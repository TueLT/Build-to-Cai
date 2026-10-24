"""Response dạng Responses API mà adapter provider trả cho model port (Spec 120 §3).

Định dạng nội bộ của harness là item của OpenAI Responses API (transcript Spec 046, `native_protocol`, stream Spec 021).
Adapter Anthropic Messages và Chat Completions đổi response của provider về đúng các thuộc tính port đọc: `output` (item
`reasoning` / `message` / `function_call`), `output_text`, `output_parsed`, `usage` (token vào **gồm** phần cache, như
OpenAI) và `cai_replay` — item nối vào transcript nguyên văn để lượt sau gửi lại đúng block của provider (thinking có
chữ ký, tool_use theo id). Item output không có `id`: transcript không dùng `item_reference` (chỉ OpenAI lưu response).
"""

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any


class ProviderCapabilityError(ValueError):
    """Request cần tính năng provider/model không có (tool hosted, structured output của decision protocol...)."""


class ModelRefused(Exception):
    """Model từ chối trả lời (`stop_reason: refusal` của Anthropic, `refusal` của Chat Completions) sau fallback phía
    provider (nếu có). Không chuyển sang provider khác: từ chối là tín hiệu an toàn, không phải sự cố."""

    def __init__(self, category: str | None = None) -> None:
        super().__init__(category or "refusal")
        self.category = category


@dataclass
class InputTokensDetails:
    cached_tokens: int = 0
    # Token ghi vào prompt cache (Anthropic `cache_creation_input_tokens`); OpenAI không tính riêng (luôn 0).
    cache_write_tokens: int = 0


@dataclass
class OutputTokensDetails:
    reasoning_tokens: int | None = None


@dataclass
class Usage:
    """Usage chuẩn hóa: `input_tokens` = mọi token vào (thường + đọc cache + ghi cache), như Responses API."""

    input_tokens: int
    output_tokens: int
    input_tokens_details: InputTokensDetails = field(default_factory=InputTokensDetails)
    output_tokens_details: OutputTokensDetails = field(default_factory=OutputTokensDetails)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def model_dump(self, **_: Any) -> dict[str, Any]:
        out: dict[str, Any] = {
            "input_tokens": self.input_tokens, "output_tokens": self.output_tokens, "total_tokens": self.total_tokens,
            "input_tokens_details": {"cached_tokens": self.input_tokens_details.cached_tokens,
                                     "cache_write_tokens": self.input_tokens_details.cache_write_tokens}}
        if self.output_tokens_details.reasoning_tokens is not None:
            out["output_tokens_details"] = {"reasoning_tokens": self.output_tokens_details.reasoning_tokens}
        return out


def text_part(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="output_text", text=text, annotations=[])


def message_item(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="message", id=None, role="assistant", status="completed", content=[text_part(text)])


def function_call_item(*, call_id: str, name: str, arguments: str) -> SimpleNamespace:
    return SimpleNamespace(type="function_call", id=None, call_id=call_id, name=name, arguments=arguments,
                           status="completed")


def reasoning_item(summary: str) -> SimpleNamespace:
    parts = [SimpleNamespace(type="summary_text", text=summary)] if summary else []
    return SimpleNamespace(type="reasoning", id=None, summary=parts)


@dataclass
class ProviderResponse:
    """Response của adapter, đọc như `openai.types.responses.Response` ở những thuộc tính port dùng."""

    provider: str
    model: str
    output: list[Any]
    usage: Usage | None
    stop_reason: str | None = None
    output_parsed: Any = None
    # Item nối vào transcript (Spec 046) thay cho item dựng lại từ output: giữ nguyên block của provider.
    cai_replay: list[dict[str, Any]] = field(default_factory=list)
    id: str | None = None
    # Spec 172 §2: kiểm an toàn của provider theo `call_id` của lời gọi (OpenAI `pending_safety_checks` của tool
    # `computer`); port gắn vào `ComputerQuery.provider_checks` để hành động luôn chờ người duyệt.
    safety_checks: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    @property
    def output_text(self) -> str:
        parts: list[str] = []
        for item in self.output:
            if getattr(item, "type", None) != "message":
                continue
            for part in getattr(item, "content", None) or []:
                text = getattr(part, "text", None)
                if getattr(part, "type", None) == "output_text" and isinstance(text, str):
                    parts.append(text)
        return "".join(parts)


def event(kind: str, **fields: Any) -> SimpleNamespace:
    """Sự kiện stream dạng Responses API (`response.output_text.delta`...) mà `OpenAIModelPort._stream` đọc."""
    return SimpleNamespace(type=kind, **fields)
