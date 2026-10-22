"""Bảng giá model và chi phí một lời gọi (Spec 122 §2).

Giá đọc từ `configs/prices.json`: USD cho 1 triệu token theo `provider/model`, nên chi phí tính bằng micro-USD
(1e-6 USD) là `giá × số token`. Token vào của usage gồm cả phần đọc cache và ghi cache (Spec 120 §1), nên phần vào
thường = vào − đọc cache − ghi cache. Bậc `long_context` áp cho cả lời gọi khi token vào vượt ngưỡng (OpenAI > 272K,
Claude Haiku 5.5 > 100K tính cả cache). Model không có giá (endpoint tự host chưa khai giá) → chi phí 0, `priced=False`
để báo cáo đếm được lời gọi chưa có giá.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

PRICES_FILE = "prices.json"


@dataclass(frozen=True)
class UsageCounts:
    """Token của một lời gọi: `input_tokens` gồm cả `cached_input_tokens` (đọc cache) và `cache_write_tokens`."""

    input_tokens: int = 0
    cached_input_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class Rates:
    input: float
    cached_input: float
    cache_write: float
    output: float


@dataclass(frozen=True)
class ModelPrice:
    base: Rates
    long_context: Rates | None = None
    above_input_tokens: int | None = None

    def rates(self, input_tokens: int) -> Rates:
        if self.long_context is not None and self.above_input_tokens is not None \
                and input_tokens > self.above_input_tokens:
            return self.long_context
        return self.base


@dataclass(frozen=True)
class PriceTable:
    as_of: str
    models: Mapping[str, ModelPrice]
    tools: Mapping[str, float]

    def price(self, provider: str, model: str) -> ModelPrice | None:
        return self.models.get(f"{provider}/{model}")

    def cost_micros(self, provider: str, model: str, usage: UsageCounts) -> tuple[int, bool]:
        """(chi phí micro-USD, có giá hay không)."""
        price = self.price(provider, model)
        if price is None:
            return 0, False
        rates = price.rates(usage.input_tokens)
        cached = min(max(0, usage.cached_input_tokens), max(0, usage.input_tokens))
        written = min(max(0, usage.cache_write_tokens), max(0, usage.input_tokens - cached))
        plain = max(0, usage.input_tokens - cached - written)
        cost = (plain * rates.input + cached * rates.cached_input + written * rates.cache_write
                + max(0, usage.output_tokens) * rates.output)
        return round(cost), True

    def tool_cost_micros(self, tool: str, calls: int = 1) -> tuple[int, bool]:
        per_call = self.tools.get(tool)
        if per_call is None:
            return 0, False
        return round(per_call * 1_000_000 * max(0, calls)), True


def _rates(raw: Mapping[str, Any], *, fallback: Rates | None = None) -> Rates:
    def value(name: str, default: float | None) -> float:
        item = raw.get(name, default)
        if item is None:
            raise ValueError(f"thiếu giá `{name}`")
        number = float(item)
        if number < 0:
            raise ValueError(f"giá `{name}` âm")
        return number

    # Không khai giá đọc/ghi cache → như token vào thường (provider không giảm giá); không khai output → 0 (embedding).
    input_rate = value("input", fallback.input if fallback else None)
    return Rates(input=input_rate, cached_input=value("cached_input", input_rate),
                 cache_write=value("cache_write", input_rate),
                 output=value("output", fallback.output if fallback else 0.0))


def parse_prices(raw: Mapping[str, Any]) -> PriceTable:
    models: dict[str, ModelPrice] = {}
    for key, entry in (raw.get("models") or {}).items():
        if "/" not in key:
            raise ValueError(f"giá `{key}`: khóa phải là provider/model")
        try:
            base = _rates(entry)
            long = entry.get("long_context")
            models[key] = ModelPrice(base=base, long_context=_rates(long, fallback=base) if long else None,
                                     above_input_tokens=int(long["above_input_tokens"]) if long else None)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"giá `{key}`: {exc}") from None
    tools = {key: float(entry["per_call"]) for key, entry in (raw.get("tools") or {}).items()}
    return PriceTable(as_of=str(raw.get("as_of") or ""), models=models, tools=tools)


# Bảng giá đi kèm repo (và image): dùng khi thư mục cấu hình riêng chỉ có catalog model.
BUNDLED_PRICES = Path(__file__).resolve().parents[3] / "configs" / PRICES_FILE


@lru_cache(maxsize=8)
def load_prices(config_dir: str) -> PriceTable:
    path = Path(config_dir) / PRICES_FILE
    if not path.exists() and BUNDLED_PRICES.exists():
        path = BUNDLED_PRICES
    return parse_prices(json.loads(path.read_text(encoding="utf-8")))


def _field(source: Any, name: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def usage_counts(usage: Any) -> UsageCounts:
    """Usage của Responses API (OpenAI), `ProviderResponse` (facade Anthropic/Chat Completions) hoặc embeddings."""
    if usage is None:
        return UsageCounts()
    details = _field(usage, "input_tokens_details")
    inputs = _int(_field(usage, "input_tokens"))
    if not inputs:  # embeddings: `prompt_tokens`
        inputs = _int(_field(usage, "prompt_tokens"))
    return UsageCounts(input_tokens=inputs, cached_input_tokens=_int(_field(details, "cached_tokens")),
                       cache_write_tokens=_int(_field(details, "cache_write_tokens")),
                       output_tokens=_int(_field(usage, "output_tokens")))
