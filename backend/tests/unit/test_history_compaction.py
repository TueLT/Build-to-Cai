"""Spec 055 §7 (slice 5): ước lượng tổng input, quyết định theo ngưỡng, lọc dòng tóm tắt theo quyền, ánh xạ dòng của bộ
tóm tắt, catalog model có cửa sổ context. Không DB, không model thật."""
import json
import math
from pathlib import Path

import pytest

from agents.registry import AgentRegistry, ModelBinding
from harness.coordination.history_summarizer import (
    HISTORY_SUMMARIZER_MODEL_REF, OpenAIHistorySummarizer, SummaryFailed, SummaryInput, input_document, map_lines,
)
from harness.runtime.provider_errors import ProviderUnavailable, TransientPolicy
from harness.runtime.rate_limit import CHARS_PER_TOKEN
from persistence.conversation_summaries import ConversationSummary, HistoryItem, HistoryTurn
from runtime_config import ConfigurationError, history_compaction_enabled
from task_services.history_compaction import (
    HistoryBudget, estimate, estimate_tokens, fits_model, history_chars, needs_background_summary, start_decision,
    summary_history_items, turns_to_summarize, visible_lines,
)

REPO = Path(__file__).resolve().parents[3]


def ref(source_id: str) -> dict:
    return {"source_id": source_id, "source_version": "v1", "provider": "file", "title": source_id}


def turn(number: int, requester: str = "u1", chars: int = 100, sources=(), private: bool = False) -> HistoryTurn:
    question = HistoryItem(message_id=f"q{number}", sequence=number * 10, author_ref=requester, text="h" * chars)
    answer = HistoryItem(message_id=f"a{number}", sequence=number * 10 + 1, author_ref="agent", text="t" * chars,
                         source_refs=tuple(sources), private=private)
    return HistoryTurn(request_id=f"r{number}", requester_id=requester, enqueue_sequence=number,
                       items=(question, answer))


def summary(covers: int, lines=None, turns_covered: int = 1) -> ConversationSummary:
    return ConversationSummary(org_id="o", conversation_id="c", agent_id="a", version=1,
                               covers_through_sequence=covers, turns_covered=turns_covered,
                               lines=tuple(lines or ({"kind": "conclusion", "text": "x", "source_refs": []},)),
                               model="m")


# --- Ước lượng ---


def test_estimate_tokens_uses_platform_chars_per_token_rounded_up():
    assert estimate_tokens(0) == 0
    assert estimate_tokens(1) == 1
    assert estimate_tokens(260) == math.ceil(260 / CHARS_PER_TOKEN)


def test_history_chars_counts_text_handles_and_legend_once():
    one = turn(1, sources=[ref("s1")])
    two = turn(2, sources=[ref("s1")])
    single = history_chars([], [one], {})
    double = history_chars([], [one, two], {})
    # Lượt 2 dẫn lại cùng nguồn: chỉ cộng text + handle, không cộng chú giải lần nữa.
    assert double - single == 200 + len("S1") + 4
    assert single > 200


def test_estimate_skips_turns_covered_by_summary_and_adds_overhead():
    turns = [turn(1), turn(2), turn(3)]
    current = estimate(turns, summary(covers=21), {}, overhead_tokens=1000)
    assert [item.request_id for item in current.turns] == ["r3"]
    assert current.total_tokens == 1000 + current.history_tokens
    # Không có bản tóm tắt: mọi lượt.
    assert len(estimate(turns, None, {}, overhead_tokens=0).turns) == 3


def test_queued_message_of_next_turn_is_not_lost_by_coverage():
    """Tin của lượt sau xếp hàng trước câu trả lời của lượt trước: lượt sau vẫn chưa tóm (theo message cuối)."""
    first = HistoryTurn("r1", "u1", 1, (HistoryItem("q1", 1, "u1", "a"), HistoryItem("a1", 3, "agent", "b")))
    second = HistoryTurn("r2", "u1", 2, (HistoryItem("q2", 2, "u1", "c"), HistoryItem("a2", 4, "agent", "d")))
    current = estimate([first, second], summary(covers=3), {}, overhead_tokens=0)
    assert [item.request_id for item in current.turns] == ["r2"]


# --- Quyết định ---


def budget(**kwargs) -> HistoryBudget:
    values = dict(window_tokens=1000, input_limit_tokens=900, soft_pct=50, hard_pct=75, overhead_tokens=0)
    return HistoryBudget(**(values | kwargs))


def test_thresholds_are_percent_of_window():
    assert (budget().soft_tokens, budget().hard_tokens) == (500, 750)


@pytest.mark.parametrize("chars,background,decision", [
    (100, False, "send"),         # dưới mềm
    (1500, True, "send"),         # trên mềm, dưới cứng: gửi đầy đủ, tóm nền
    (2200, True, "summarize"),    # trên cứng: chờ tóm tắt
])
def test_soft_and_hard_threshold_decisions(chars, background, decision):
    current = estimate([turn(1, chars=chars // 2)], None, {}, overhead_tokens=0)
    assert needs_background_summary(current, budget()) is background
    assert start_decision(current, budget()) == decision


def test_overhead_counts_toward_thresholds():
    current = estimate([turn(1, chars=10)], None, {}, overhead_tokens=760)
    assert start_decision(current, budget()) == "summarize"


def test_nothing_left_to_summarize_sends():
    current = estimate([], summary(covers=11), {}, overhead_tokens=900)
    assert start_decision(current, budget()) == "send" and not needs_background_summary(current, budget())


def test_fits_model_uses_real_input_limit():
    assert fits_model(estimate([turn(1, chars=1000)], None, {}, overhead_tokens=0), budget())
    assert not fits_model(estimate([turn(1, chars=1000)], None, {}, overhead_tokens=200), budget())


def test_turns_to_summarize_covers_oldest_until_remainder_under_soft():
    turns = [turn(number, chars=130) for number in range(1, 11)]  # mỗi lượt ~100 token
    current = estimate(turns, None, {}, overhead_tokens=0)
    covered = turns_to_summarize(current, budget(), {})
    remainder = sum(estimate_tokens(260) for _ in turns[covered:])
    reserve = int(budget().soft_tokens * 0.05)
    assert remainder + reserve < budget().soft_tokens
    assert sum(estimate_tokens(260) for _ in turns[covered - 1:]) + reserve >= budget().soft_tokens


def test_turns_to_summarize_covers_everything_when_last_turn_alone_is_too_big():
    current = estimate([turn(1), turn(2, chars=5000)], None, {}, overhead_tokens=0)
    assert turns_to_summarize(current, budget(), {}) == 2


# --- Lọc dòng tóm tắt theo quyền ---


def test_summary_line_with_unreadable_source_is_dropped():
    lines = [{"kind": "conclusion", "text": "đọc được", "source_refs": [ref("ok")], "requester_ref": "u1"},
             {"kind": "decision", "text": "bí mật", "source_refs": [ref("secret"), ref("ok")], "requester_ref": "u1"},
             {"kind": "open_item", "text": "không nguồn", "source_refs": [], "requester_ref": "u1"}]
    visible = visible_lines(lines, readable=lambda source_id: source_id != "secret", requester_id="u1",
                            private_ids=set())
    assert [line["text"] for line in visible] == ["đọc được", "không nguồn"]


def test_summary_line_from_someone_elses_private_message_is_dropped():
    lines = [{"kind": "conclusion", "text": "riêng của u2", "source_refs": [], "requester_ref": "u2",
              "message_ids": ["m-private"]},
             {"kind": "conclusion", "text": "riêng của u1", "source_refs": [], "requester_ref": "u1",
              "message_ids": ["m-private-own"]},
             {"kind": "conclusion", "text": "chung", "source_refs": [], "requester_ref": "u2", "message_ids": ["m"]}]
    visible = visible_lines(lines, readable=lambda _: True, requester_id="u1",
                            private_ids={"m-private", "m-private-own"})
    assert [line["text"] for line in visible] == ["riêng của u1", "chung"]


def test_summary_history_items_are_one_per_line_with_kind_label():
    items = summary_history_items([{"kind": "decision", "text": "Chọn xe 51A", "source_refs": [ref("s")]}])
    assert items[0]["author_ref"] == "platform:history_summary"
    assert "quyết định" in items[0]["text"] and "Chọn xe 51A" in items[0]["text"]
    assert items[0]["source_refs"] == [ref("s")]


# --- Bộ tóm tắt: đầu vào và ánh xạ dòng ---


def test_input_document_uses_conversation_handles_and_maps_back():
    first = turn(1, sources=[ref("a")])
    second = turn(2, requester="u2", sources=[ref("b")])
    request = SummaryInput(previous_lines=(), turns=(first, second), handles={"a@v1": "S4"})
    document, by_handle = input_document(request)
    assert document["turns"][0]["messages"][1]["sources"] == ["S4"]
    assert document["turns"][1]["messages"][1]["sources"] == ["S5"]  # nguồn chưa có handle: số kế tiếp
    lines = map_lines([
        {"kind": "conclusion", "text": "Kết luận 12,5 kWh [S5]", "turns": [2], "previous_lines": [], "sources": ["S5"]},
        {"kind": "decision", "text": "Không nguồn", "turns": [1], "previous_lines": [], "sources": ["S99"]},
        {"kind": "open_item", "text": "Không biết lượt", "turns": [], "previous_lines": [], "sources": []},
    ], request, by_handle)
    assert lines[0]["source_refs"] == [ref("b")] and lines[0]["requester_ref"] == "u2"
    assert lines[0]["message_ids"] == ["q2", "a2"]
    # Handle bịa → nguồn của lượt dòng dựa vào (bảo thủ).
    assert lines[1]["source_refs"] == [ref("a")] and lines[1]["requester_ref"] == "u1"
    # Không biết dựa vào đâu → mọi nguồn của phần được tóm.
    assert lines[2]["source_refs"] == [ref("a"), ref("b")]


def test_previous_lines_keep_their_sources_requester_and_messages():
    previous = ({"kind": "decision", "text": "cũ", "source_refs": [ref("old")], "requester_ref": "u3",
                 "message_ids": ["m0"]},)
    request = SummaryInput(previous_lines=previous, turns=(turn(1),), handles={})
    _, by_handle = input_document(request)
    lines = map_lines([{"kind": "decision", "text": "gộp", "turns": [], "previous_lines": [1], "sources": []}],
                      request, by_handle)
    assert lines[0]["source_refs"] == [ref("old")] and lines[0]["requester_ref"] == "u3"
    assert lines[0]["message_ids"] == ["m0"]


class _Responses:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls = []

    def parse(self, **call):
        self.calls.append(call)
        return self.behaviour(call)


class _Client:
    def __init__(self, behaviour):
        self.responses = _Responses(behaviour)


def _status_error(status: int):
    import httpx
    import openai
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com/v1/responses"))
    return openai.APIStatusError("lỗi", response=response, body=None)


def test_summarizer_retries_transient_errors_then_raises_provider_unavailable():
    def fail(_call):
        raise _status_error(503)
    client = _Client(fail)
    summarizer = OpenAIHistorySummarizer(client, ModelBinding(provider="openai", model="gpt-5.6-luna"),
                                         max_output_tokens=100, request_timeout_seconds=5,
                                         policy=TransientPolicy(max_attempts=2, sleep=lambda _: None,
                                                                random=lambda: 0.0))
    with pytest.raises(ProviderUnavailable):
        summarizer.summarize(SummaryInput(previous_lines=(), turns=(turn(1),)))
    assert len(client.responses.calls) == 2


def test_summarizer_deterministic_error_is_summary_failed():
    def fail(_call):
        raise _status_error(400)
    summarizer = OpenAIHistorySummarizer(_Client(fail), ModelBinding(provider="openai", model="m"),
                                         max_output_tokens=100, request_timeout_seconds=5,
                                         policy=TransientPolicy(sleep=lambda _: None))
    with pytest.raises(SummaryFailed):
        summarizer.summarize(SummaryInput(previous_lines=(), turns=(turn(1),)))


def test_summarizer_prompt_keeps_numbers_and_handles():
    from harness.coordination.history_summarizer import SUMMARIZER_INSTRUCTIONS
    assert "con số" in SUMMARIZER_INSTRUCTIONS and "handle" in SUMMARIZER_INSTRUCTIONS
    assert all(kind in SUMMARIZER_INSTRUCTIONS for kind in ("conclusion", "decision", "open_item"))


# --- Catalog và env ---


def test_every_catalog_model_has_context_window_and_summarizer_entry_exists():
    catalog = json.loads((REPO / "configs" / "models.json").read_text(encoding="utf-8"))["models"]
    assert all(isinstance(item.get("context_window_tokens"), int) and item["context_window_tokens"] > 0
               for item in catalog.values())
    assert all(item.get("max_input_tokens", 0) <= item["context_window_tokens"] for item in catalog.values())
    assert catalog[HISTORY_SUMMARIZER_MODEL_REF]["model"] == "gpt-5.6-luna"
    binding = AgentRegistry(REPO / "configs" / "models.json").model_binding(HISTORY_SUMMARIZER_MODEL_REF)
    assert binding.context_window_tokens == 1_050_000 and binding.max_input_tokens == 922_000


def test_binding_without_context_window_serializes_unchanged():
    """Snapshot run cũ (không có cửa sổ) giữ nguyên digest: field không khai không được ghi."""
    assert ModelBinding(provider="openai", model="m").model_dump() == {"provider": "openai", "model": "m",
                                                                       "note": None}
    with pytest.raises(ValueError):
        ModelBinding(provider="openai", model="m", context_window_tokens=0)


@pytest.mark.parametrize("raw,expected", [(None, True), ("true", True), ("1", True), ("false", False), ("0", False)])
def test_history_compaction_env(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("CAI_HISTORY_COMPACTION", raising=False)
    else:
        monkeypatch.setenv("CAI_HISTORY_COMPACTION", raw)
    assert history_compaction_enabled() is expected


def test_history_compaction_env_rejects_unknown(monkeypatch):
    monkeypatch.setenv("CAI_HISTORY_COMPACTION", "maybe")
    with pytest.raises(ConfigurationError):
        history_compaction_enabled()
