"""Bảng giá model (Spec 122 §2): mọi model của catalog có giá, công thức chi phí theo token và bậc ngữ cảnh dài."""

import json
from pathlib import Path

import pytest

from harness.runtime.metering import CODE_INTERPRETER_SESSION
from harness.runtime.pricing import PRICES_FILE, UsageCounts, load_prices, parse_prices, usage_counts

pytestmark = pytest.mark.goal("C4")

CONFIG = Path(__file__).resolve().parents[3] / "configs"


def test_every_catalog_model_and_the_embedding_model_have_a_price():
    catalog = json.loads((CONFIG / "models.json").read_text(encoding="utf-8"))
    prices = load_prices(str(CONFIG))
    missing = [f"{entry.get('provider') or 'openai'}/{entry['model']}" for entry in catalog["models"].values()
               if prices.price(entry.get("provider") or "openai", entry["model"]) is None]
    assert missing == []
    assert prices.price(catalog["embeddings"].get("provider") or "openai", catalog["embeddings"]["model"]) is not None
    assert prices.tools[CODE_INTERPRETER_SESSION] == 0.03
    assert prices.as_of


def test_price_file_records_a_source_for_every_entry():
    raw = json.loads((CONFIG / PRICES_FILE).read_text(encoding="utf-8"))
    assert all(entry.get("source", "").startswith("https://") for entry in raw["models"].values())
    assert all(entry.get("source", "").startswith("https://") for entry in raw["tools"].values())


def test_cost_splits_plain_cached_and_written_input():
    prices = parse_prices({"models": {"anthropic/m": {"input": 2.0, "cached_input": 0.1, "cache_write": 2.5,
                                                      "output": 10.0}}})
    usage = UsageCounts(input_tokens=1_000_000, cached_input_tokens=600_000, cache_write_tokens=100_000,
                        output_tokens=20_000)
    # 300K thường × 2 + 600K đọc cache × 0.1 + 100K ghi cache × 2.5 + 20K ra × 10 (micro-USD = giá/MTok × token)
    assert prices.cost_micros("anthropic", "m", usage) == (600_000 + 60_000 + 250_000 + 200_000, True)


def test_long_context_tier_applies_to_the_whole_call():
    prices = load_prices(str(CONFIG))
    short = UsageCounts(input_tokens=272_000, output_tokens=1_000)
    long = UsageCounts(input_tokens=272_001, output_tokens=1_000)
    assert prices.cost_micros("openai", "gpt-5.6-luna", short)[0] == round(272_000 * 0.20 + 1_000 * 1.20)
    assert prices.cost_micros("openai", "gpt-5.6-luna", long)[0] == round(272_001 * 0.40 + 1_000 * 1.80)
    haiku = prices.cost_micros("anthropic", "claude-haiku-5-5",
                               UsageCounts(input_tokens=150_000, cached_input_tokens=120_000, output_tokens=10))
    assert haiku[0] == round(30_000 * 0.50 + 120_000 * 0.05 + 10 * 2.50)


def test_missing_rates_default_and_unknown_models_are_unpriced():
    prices = parse_prices({"models": {"openai/embed": {"input": 0.02}}, "tools": {"t": {"per_call": 0.5}}})
    price = prices.price("openai", "embed")
    assert (price.base.cached_input, price.base.cache_write, price.base.output) == (0.02, 0.02, 0.0)
    assert prices.cost_micros("compatible", "llama", UsageCounts(input_tokens=10)) == (0, False)
    assert prices.tool_cost_micros("t", calls=2) == (1_000_000, True)
    assert prices.tool_cost_micros("nope") == (0, False)


@pytest.mark.parametrize("raw", [{"models": {"no-slash": {"input": 1}}}, {"models": {"a/b": {"input": -1}}},
                                 {"models": {"a/b": {}}}])
def test_invalid_price_entries_are_rejected(raw):
    with pytest.raises(ValueError):
        parse_prices(raw)


def test_usage_counts_reads_responses_chat_and_embedding_shapes():
    responses = {"input_tokens": 100, "output_tokens": 7,
                 "input_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 10}}
    assert usage_counts(responses) == UsageCounts(100, 40, 10, 7)
    assert usage_counts({"prompt_tokens": 12, "total_tokens": 12}) == UsageCounts(input_tokens=12)
    assert usage_counts(None) == UsageCounts()
    assert usage_counts({"input_tokens": True, "output_tokens": -3}) == UsageCounts()
