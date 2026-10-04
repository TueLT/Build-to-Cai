"""R-05 (review 03/10/2026): bucket TPM dùng chung không để lọt 429.

- Ước lượng token vào của lời gọi sau = usage thật của lời gọi trước cùng transcript + output được tham chiếu lại + phần
  ký tự mới (`input_estimate`); lời gọi đầu theo ký tự.
- Mô phỏng tất định: nhiều người gọi song song (3 request × 4 run con), cỡ token như S1, input nối thêm bằng
  `item_reference`; provider mô phỏng là bucket cùng trần, tính token thật lúc nhận request. Ước lượng mới không bao giờ
  để provider vượt trần; ước lượng chỉ theo ký tự (trước R-05) thì vượt.
- Rerank, bộ duyệt tự động, bộ tóm tắt hội thoại đặt chỗ qua cùng bucket; log debug cho thấy khi bucket cho qua quá tay.

Client OpenAI giả, đồng hồ tiêm vào; dữ liệu FIXTURE tổng hợp, không gọi mạng/DB.
"""

import json
import logging
import math
from types import SimpleNamespace

import pytest

from harness.runtime.provider_errors import RateHeaders, TransientPolicy, record_rate_headers
from harness.runtime.rate_limit import (
    CHILD_PRIORITY, InMemoryRateLimiter, Reservation, estimate_input_tokens, input_estimate, measured_usage,
    request_tokens,
)
from harness.runtime.types import ModelContext

CAPACITY = 500_000
MAX_OUTPUT = 4_000


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def usage(input_tokens: int, output_tokens: int):
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens, input_tokens_details=None,
                           model_dump=lambda: {"input_tokens": input_tokens, "output_tokens": output_tokens})


# --- Ước lượng ---


def test_first_call_estimates_by_characters_later_calls_from_previous_actual_usage():
    first = {"instructions": "x" * 2600, "input": [{"role": "user", "content": "y" * 26_000}], "max_output_tokens": 10}
    assert input_estimate(first) == estimate_input_tokens(first)
    assert request_tokens(first) == estimate_input_tokens(first) + 10
    measured = measured_usage(first, SimpleNamespace(usage=usage(30_000, 3_000)))
    assert measured == {"input_tokens": 30_000, "output_tokens": 3_000, "chars": estimate_input_tokens(first),
                        "items": 1}
    # Lượt sau: output lượt trước nối lại bằng tham chiếu (vài chục ký tự) + một kết quả tool mới.
    second = {**first, "input": [*first["input"], {"type": "item_reference", "id": "rs_1"},
                                 {"role": "user", "content": "z" * 2_600}]}
    grown = estimate_input_tokens(second) - estimate_input_tokens(first)
    assert input_estimate(second, measured) == 30_000 + 3_000 + grown
    assert input_estimate(second) < 20_000  # chỉ theo ký tự: thiếu cả phần server-side lẫn output được tham chiếu
    # Output không được tham chiếu (nối message dựng lại, đã có trong ký tự) → không cộng token ra lần trước.
    rebuilt = {**first, "input": [*first["input"], {"role": "assistant", "content": "a" * 260}]}
    assert input_estimate(rebuilt, measured) == 30_000 + estimate_input_tokens(rebuilt) - estimate_input_tokens(first)
    # Input ngắn đi (transcript đổi) hoặc số đo hỏng → theo ký tự.
    assert input_estimate({**first, "input": []}, measured) == estimate_input_tokens({**first, "input": []})
    assert input_estimate(second, {"input_tokens": "?"}) == estimate_input_tokens(second)
    # Không bao giờ thấp hơn ước lượng ký tự.
    assert input_estimate(second, {**measured, "input_tokens": 1}) == estimate_input_tokens(second)


def _port_with(handler, limiter=None):
    from harness.runtime.openai_model import OpenAIModelPort
    from tests.sandbox_support import FakeOpenAI

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE", role="r", model_ref="m", tool_ids=(),
                                             skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model"))
    client = FakeOpenAI()
    client.responses.handler = handler
    port = OpenAIModelPort(client, registry, max_output_tokens=MAX_OUTPUT, request_timeout_seconds=1,
                           protocol="native", rate_limiter=limiter,
                           transient=TransientPolicy(sleep=lambda _: None, random=lambda: 0))
    return port, client


class SpyLimiter(InMemoryRateLimiter):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reserved: list[int] = []

    def reserve(self, model, tokens, *, holder, priority):
        self.reserved.append(tokens)
        return super().reserve(model, tokens, holder=holder, priority=priority)


def test_port_reserves_from_previous_actual_input_tokens_carried_in_the_transcript():
    from harness.runtime.transcript import transcript_capture
    from tests.sandbox_support import FakeResponse

    answers = iter([
        FakeResponse(output_parsed=None, usage=usage(48_000, 3_000), output=[
            SimpleNamespace(type="reasoning", id="rs_1", summary=[]),
            SimpleNamespace(type="function_call", id="fc_1", call_id="call_1", name="ask_requester",
                            arguments=json.dumps({"question": "FIXTURE?"}))]),
        FakeResponse(output_parsed=None, usage=usage(51_500, 200), output=[SimpleNamespace(
            type="function_call", id="fc_2", call_id="call_2", name="final_answer",
            arguments=json.dumps({"summary": "FIXTURE", "report": None}))]),
    ])
    limiter = SpyLimiter({"fixture-model": CAPACITY}, clock=FakeTime())
    port, client = _port_with(lambda request: next(answers), limiter)
    context = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    with transcript_capture() as published:
        port.decide(context)
    first = published[-1]
    assert first["usage"]["input_tokens"] == 48_000 and first["usage"]["output_tokens"] == 3_000
    assert limiter.reserved[0] == estimate_input_tokens(client.responses.calls[0]) + MAX_OUTPUT  # lượt đầu: ký tự
    with transcript_capture() as published:
        port.decide(context.model_copy(update={"transcript": first}))
    sent = client.responses.calls[1]
    grown = estimate_input_tokens(sent) - first["usage"]["chars"]
    assert limiter.reserved[1] == 48_000 + 3_000 + grown + MAX_OUTPUT
    assert limiter.reserved[1] > estimate_input_tokens(sent) + MAX_OUTPUT + 40_000  # trước R-05 thiếu chừng này
    assert published[-1]["usage"]["input_tokens"] == 51_500
    # Settle theo usage thật: bucket chỉ còn trừ đúng token đã dùng của hai lời gọi.
    assert limiter.level("fixture-model") == pytest.approx(CAPACITY - (48_000 + 3_000) - (51_500 + 200), abs=1)


# --- Mô phỏng nhiều người gọi song song ---


def _simulate(*, measured_estimate: bool) -> tuple[float, int]:
    """3 request × 4 run con (12 người gọi), mỗi người 10 lượt: instructions + context ~60k ký tự, mỗi lượt thêm một kết
    quả tool 10k ký tự và tham chiếu output lượt trước (3 000 token, kể cả suy nghĩ); 1 500 token server-side không nằm
    trong ký tự (schema tool…). Mỗi lời gọi kéo dài 20 giây. Provider = bucket cùng trần, đầy lại tuyến tính, tính
    `token vào thật + max_output_tokens` lúc nhận, trả phần ra không dùng khi xong. Trả (mức thấp nhất của provider, số
    lời gọi đã chạy)."""
    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": CAPACITY}, clock=clock)
    hidden, output, duration, turns = 1_500, 3_000, 20.0, 10
    provider = {"level": float(CAPACITY), "at": 0.0, "lowest": float(CAPACITY)}

    def provider_level() -> float:
        provider["level"] = min(CAPACITY, provider["level"] + CAPACITY * (clock.now - provider["at"]) / 60)
        provider["at"] = clock.now
        return provider["level"]

    def actual_input(request) -> int:
        text = {**request, "input": [item for item in request["input"] if item.get("type") != "item_reference"]}
        references = sum(1 for item in request["input"] if item.get("type") == "item_reference")
        return estimate_input_tokens(text) + hidden + references * output

    callers = [{"holder": f"req{r}-child{c}", "turn": 0, "busy_until": None, "reservation": None, "measured": None,
                "request": {"instructions": "FIXTURE " * 1_000, "max_output_tokens": MAX_OUTPUT,
                            "input": [{"role": "user", "content": "FIXTURE context " * 3_250}]}}
               for r in range(3) for c in range(4)]
    calls = 0
    while any(caller["turn"] < turns for caller in callers):
        for caller in callers:
            if caller["busy_until"] is not None and clock.now >= caller["busy_until"]:
                used_input = actual_input(caller["request"])
                provider_level()
                provider["level"] += MAX_OUTPUT - output  # provider trả phần ra không dùng
                limiter.settle(caller["reservation"], used_input + output)
                response = SimpleNamespace(usage=usage(used_input, output))
                caller["measured"] = measured_usage(caller["request"], response)
                caller["request"] = {**caller["request"], "input": [
                    *caller["request"]["input"], {"type": "item_reference", "id": f"rs_{caller['turn']}"},
                    {"role": "user", "content": f"FIXTURE kết quả tool {caller['turn']} " * 400}]}
                caller["busy_until"], caller["turn"] = None, caller["turn"] + 1
            if caller["busy_until"] is None and caller["turn"] < turns:
                tokens = request_tokens(caller["request"], caller["measured"] if measured_estimate else None)
                granted = limiter.reserve("m", tokens, holder=caller["holder"], priority=CHILD_PRIORITY)
                if isinstance(granted, Reservation):
                    provider_level()
                    provider["level"] -= actual_input(caller["request"]) + MAX_OUTPUT  # provider nhận request
                    provider["lowest"] = min(provider["lowest"], provider["level"])
                    caller["reservation"], caller["busy_until"] = granted, clock.now + duration
                    calls += 1
        clock.now += 0.5
    return provider["lowest"], calls


def test_concurrent_callers_never_push_the_provider_past_its_tpm():
    lowest, calls = _simulate(measured_estimate=True)
    assert calls == 120
    assert lowest >= 0  # provider không bao giờ thiếu chỗ → không 429


def test_character_only_estimate_lets_the_provider_overflow_as_in_s1():
    lowest, calls = _simulate(measured_estimate=False)
    assert calls == 120
    assert lowest < -50_000  # trước R-05: bucket cho qua khi provider đã hết chỗ (429 "Used ~470k, Requested ~40k")


# --- Lời gọi phụ cùng model qua bucket ---


class ParseResponses:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        # Như event hook của client model: header rate limit của response vào lượt đang gom.
        record_rate_headers(SimpleNamespace(headers={"x-ratelimit-limit-tokens": str(CAPACITY),
                                                     "x-ratelimit-remaining-tokens": "100000"}))
        return self.response


def test_rerank_reserves_in_the_shared_bucket_and_settles_with_actual_usage():
    from knowledge.retrieval import OpenAIReranker, _RerankOutput
    from test_knowledge_retrieval import _p

    clock = FakeTime()
    limiter = SpyLimiter({"m": CAPACITY}, clock=clock)
    responses = ParseResponses(SimpleNamespace(usage=usage(9_000, 300), output_parsed=_RerankOutput.model_validate(
        {"scores": [{"id": 0, "score": 3}]})))
    reranker = OpenAIReranker(SimpleNamespace(responses=responses), model="m", timeout_seconds=7, limiter=limiter)
    result = reranker.rerank("FIXTURE câu hỏi", [_p("FIXTURE-1")])
    assert result.scores == {0: 3}
    assert limiter.reserved == [request_tokens(responses.calls[0])]
    # Header của response hạ sổ về mức provider báo, rồi settle thu phần dùng thật vượt phần đặt.
    assert limiter.level("m") <= 100_000


def test_rerank_waiting_longer_than_its_timeout_falls_back_to_rrf():
    from knowledge.retrieval import OpenAIReranker, RerankError
    from test_knowledge_retrieval import _p

    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": 10_000}, clock=clock)
    limiter.reserve("m", 10_000, holder="other", priority=CHILD_PRIORITY)
    responses = ParseResponses(None)
    reranker = OpenAIReranker(SimpleNamespace(responses=responses), model="m", timeout_seconds=7, limiter=limiter,
                              policy=TransientPolicy(max_attempts=1, max_wait_seconds=7, sleep=clock.sleep))
    with pytest.raises(RerankError, match="local_tpm_limit"):
        reranker.rerank("FIXTURE", [_p("FIXTURE-1")])
    assert responses.calls == [] and 0 < clock.now <= 7


def test_classifier_and_summarizer_reserve_in_the_shared_bucket():
    from harness.coordination.approval_classifier import (
        OpenAIApprovalClassifier, _VerdictOutput, classifier_input, effect_card,
    )
    from harness.coordination.history_summarizer import OpenAIHistorySummarizer, SummaryFailed, SummaryInput

    limiter = SpyLimiter({"m": CAPACITY})
    binding = SimpleNamespace(model="m", reasoning_effort=None)
    verdict = ParseResponses(SimpleNamespace(usage=usage(2_000, 50), output_parsed=_VerdictOutput(
        decision="approve", reason="FIXTURE")))
    classifier = OpenAIApprovalClassifier(SimpleNamespace(responses=verdict), binding, max_output_tokens=500,
                                          request_timeout_seconds=5, limiter=limiter)
    card = effect_card(action="notify", kind="task", description="FIXTURE", recipient_ref="u-1",
                       recipient_label="FIXTURE", payload={})
    assert classifier.classify(classifier_input(["FIXTURE"], card)).verdict == "approve"
    assert limiter.reserved == [request_tokens(verdict.calls[0])]

    summary = ParseResponses(SimpleNamespace(usage=usage(3_000, 80), output_parsed=None))
    summarizer = OpenAIHistorySummarizer(SimpleNamespace(responses=summary), binding, max_output_tokens=500,
                                         request_timeout_seconds=5, limiter=limiter)
    with pytest.raises(SummaryFailed):  # output rỗng: lỗi của bộ tóm tắt, lời gọi vẫn qua bucket
        summarizer.summarize(SummaryInput(previous_lines=(), turns=()))
    assert len(limiter.reserved) == 2 and limiter.reserved[1] == request_tokens(summary.calls[0])


def test_debug_log_shows_over_admission(caplog):
    limiter = InMemoryRateLimiter({"m": 1_000}, clock=FakeTime())
    with caplog.at_level(logging.DEBUG, logger="cai.rate_limit"):
        reservation = limiter.reserve("m", 100, holder="a", priority=CHILD_PRIORITY)
        limiter.observe("m", RateHeaders(remaining_tokens=300))  # sổ còn 900, provider báo 300
        from harness.runtime.rate_limit import settle_call
        settle_call(limiter, "m", reservation, 450, [])
    messages = [record.getMessage() for record in caplog.records]
    assert any("cấp 100 token cho a" in message for message in messages)
    assert any("sổ cho qua quá 600" in message for message in messages)
    assert any("ước lượng thiếu 350" in message for message in messages)
    assert math.isclose(limiter.level("m"), 300 + 100 - 450)
