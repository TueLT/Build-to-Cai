"""Lỗi tạm thời của provider model (Spec 051): phân loại, retry trong lượt, bucket TPM, chờ provider rồi chạy tiếp cùng
run, kết thúc mềm khi hết lịch, env.

Client OpenAI giả ném lỗi của SDK (không gọi mạng); đồng hồ/sleep tiêm vào; graph + Coordinator in-memory của
`test_harness_topology` (dữ liệu FIXTURE tổng hợp). Integration trên PostgreSQL:
`tests/integration/test_transient_model_errors_flow.py`.
"""

from datetime import datetime, timedelta, timezone

import httpx2 as httpx
import openai
import pytest

import test_harness_topology as topo
from test_model_port import CONTEXT, decision, registry  # noqa: F401 (fixture)
from harness.coordination.graphs import WAIT_PROVIDER, thread_config
from harness.coordination.orchestrator import InvalidRunState
from harness.runtime.answer_stream import answer_sink
from harness.runtime.budget import InMemoryTreeBudget, TreeLimits, usage_capture
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.provider_errors import (
    RateHeaders, TransientPolicy, classify, current_turn, model_client, parse_duration, provider_turn, rate_headers,
    retry_after_seconds,
)
from harness.runtime.rate_limit import (
    CHILD_PRIORITY, ROOT_PRIORITY, InMemoryRateLimiter, Reservation, estimate_input_tokens,
)
from harness.runtime.types import (
    PAUSE_REQUESTED, PROVIDER_BACKOFF, PROVIDER_UNAVAILABLE, FailureOutcome, FinalOutcome,
)
from observability.tracing import _segment_input
from runtime_config import ConfigurationError, provider_retry_settings
from tests.stream_support import StreamViaCall

REQUEST = httpx.Request("POST", "https://api.openai.com/v1/responses")


def status_error(status: int, *, code: str | None = None, headers: dict | None = None, cls=None):
    cls = cls or {429: openai.RateLimitError, 400: openai.BadRequestError, 401: openai.AuthenticationError,
                  500: openai.InternalServerError}.get(status, openai.APIStatusError)
    body = {"code": code, "message": "tổng hợp"} if code else None
    return cls("tổng hợp", response=httpx.Response(status, headers=headers or {}, request=REQUEST), body=body)


def rate_limited(seconds: str = "2"):
    return status_error(429, code="rate_limit_exceeded", headers={"retry-after": seconds})


# --- §1 Phân loại ---


@pytest.mark.parametrize("error, transient", [
    (rate_limited(), True),
    (status_error(429, code="insufficient_quota"), False),
    (status_error(500), True), (status_error(502), True), (status_error(503), True), (status_error(504), True),
    (status_error(529), True),
    (openai.APIConnectionError(request=REQUEST), True),
    (openai.APITimeoutError(request=REQUEST), True),
    (status_error(400, code="context_length_exceeded"), False),
    (status_error(401), False), (status_error(403), False), (status_error(404), False), (status_error(422), False),
    (openai.APIError("stream", REQUEST, body={"code": "server_error"}), True),
    (openai.APIError("stream", REQUEST, body={"code": "invalid_prompt"}), False),
    (RuntimeError("không phân loại được"), False),
])
def test_classify_transient_vs_deterministic(error, transient):
    assert classify(error).transient is transient


def test_failure_message_has_status_and_provider_code_only():
    assert classify(status_error(429, code="insufficient_quota")).describe() == \
        "RateLimitError (HTTP 429, insufficient_quota)"
    assert classify(RuntimeError("bí mật trong nội dung")).describe() == "RuntimeError"


def test_retry_after_headers_and_rate_limit_headers():
    assert retry_after_seconds({"retry-after-ms": "1500"}) == 1.5
    assert retry_after_seconds({"retry-after": "2"}) == 2.0
    now = datetime(2026, 10, 3, 3, 0, tzinfo=timezone.utc)
    assert retry_after_seconds({"retry-after": "Sat, 03 Oct 2026 03:00:30 GMT"}, now=now) == 30.0
    assert retry_after_seconds({"retry-after": "không đọc được"}) is None
    assert classify(rate_limited("7")).retry_after == 7.0
    assert parse_duration("6m0s") == 360 and parse_duration("1.5s") == 1.5 and parse_duration("120ms") == 0.12
    assert parse_duration("1h2m") == 3720 and parse_duration("abc") is None
    parsed = rate_headers({"x-ratelimit-limit-tokens": "500000", "x-ratelimit-remaining-tokens": "1200",
                           "x-ratelimit-reset-tokens": "2m3s"})
    assert parsed == RateHeaders(limit_tokens=500000, remaining_tokens=1200, reset_tokens_seconds=123.0)


def test_model_client_disables_sdk_retries():
    client = model_client("test-only-not-sent")
    assert client.max_retries == 0


# --- §2 Retry trong lượt ở model port ---


class Usage:
    input_tokens = 100
    output_tokens = 20
    input_tokens_details = None

    def model_dump(self):
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


class FlakyResponses(StreamViaCall):
    """`responses.parse` ném lần lượt các lỗi trong `errors`, rồi trả decision `final`."""

    def __init__(self, errors, *, on_call=None):
        self.errors = list(errors)
        self.calls = 0
        self.on_call = on_call

    def parse(self, **kwargs):
        self.calls += 1
        if self.on_call is not None:
            self.on_call(self.calls)
        if self.errors:
            raise self.errors.pop(0)

        class Response:
            output_parsed = decision()
            output_text = None
            usage = Usage()
            output = []

        return Response()


class FakeClient:
    def __init__(self, responses):
        self.responses = responses


class Clock:
    def __init__(self):
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def flaky_port(registry, errors, *, clock=None, limiter=None, on_call=None, trace=None, **policy):
    clock = clock or Clock()
    responses = FlakyResponses(errors, on_call=on_call)
    port = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30,
                           transient=TransientPolicy(sleep=clock.sleep, random=lambda: 0.5, **policy),
                           rate_limiter=limiter, trace=trace)
    return port, responses, clock


def test_two_429_then_success_is_one_outcome_waiting_retry_after_plus_jitter(registry):
    port, responses, clock = flaky_port(registry, [rate_limited("2"), rate_limited("2")])
    spans = []
    port._trace = lambda name, inputs, outputs: spans.append((name, inputs, outputs))
    with usage_capture() as usage, provider_turn() as turn:
        outcome = port.decide(CONTEXT)
    assert isinstance(outcome, FinalOutcome)
    assert responses.calls == 3
    assert clock.sleeps == [2.5, 2.5]  # Retry-After 2 giây + jitter (0.5 × 1 giây)
    assert (usage.input_tokens, usage.output_tokens) == (100, 20)  # usage chỉ của response thành công
    assert turn.retries == 2 and turn.wait_ms == 5000
    assert [name for name, _, _ in spans] == ["model.attempt", "model.attempt"]
    assert spans[0][1]["status"] == 429 and spans[0][1]["retry_after"] == 2.0 and spans[0][2]["retry"] is True


def test_three_transient_errors_stop_without_a_fourth_call_and_signal_backoff(registry):
    port, responses, clock = flaky_port(registry, [rate_limited("2")] * 4)
    with provider_turn() as turn:
        outcome = port.decide(CONTEXT)
    assert (outcome.outcome_kind, outcome.code) == ("failure", PROVIDER_BACKOFF)
    assert responses.calls == 3 and len(clock.sleeps) == 2
    assert turn.retry_after == 2.0


def test_retry_after_beyond_turn_wait_goes_straight_to_backoff(registry):
    port, responses, clock = flaky_port(registry, [rate_limited("90")])
    with provider_turn() as turn:
        outcome = port.decide(CONTEXT)
    assert outcome.code == PROVIDER_BACKOFF
    assert responses.calls == 1 and clock.sleeps == []
    assert turn.retry_after == 90.0


@pytest.mark.parametrize("error", [
    status_error(400, code="invalid_request_error"), status_error(401), status_error(429, code="insufficient_quota"),
    RuntimeError("không phân loại được"),
])
def test_deterministic_errors_fail_at_once_as_before(registry, error):
    port, responses, clock = flaky_port(registry, [error])
    outcome = port.decide(CONTEXT)
    assert (outcome.outcome_kind, outcome.code) == ("failure", "model_call_failed")
    assert responses.calls == 1 and clock.sleeps == []
    assert outcome.message == classify(error).describe()


def test_lost_lease_between_attempts_raises_and_sends_no_next_attempt(registry):
    class LeaseLost(Exception):
        pass

    lost = {"value": False}

    def check():
        if lost["value"]:
            raise LeaseLost("lượt đã mất lease")

    def sleep(_seconds):
        lost["value"] = True  # heartbeat gia hạn thất bại trong lúc chờ

    responses = FlakyResponses([rate_limited("1"), rate_limited("1")])
    port = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30,
                           transient=TransientPolicy(sleep=sleep, random=lambda: 0.0))
    with provider_turn(check=check), pytest.raises(LeaseLost):
        port.decide(CONTEXT)
    assert responses.calls == 1


def test_pause_flag_between_attempts_stops_retrying(registry):
    port, responses, clock = flaky_port(registry, [openai.APIConnectionError(request=REQUEST)] * 3)
    with provider_turn(paused=lambda: True):
        outcome = port.decide(CONTEXT)
    assert outcome.code == PAUSE_REQUESTED
    assert responses.calls == 1 and clock.sleeps == []


class StreamSink:
    def __init__(self):
        self.events: list[str] = []

    def emit(self, text):
        self.events.append(f"emit:{text}")

    def restart(self):
        self.events.append("restart")

    def finish(self, *, final):
        self.events.append(f"finish:{final}")


def test_failed_stream_attempt_tells_the_sink_to_drop_partial_text_before_resending(registry):
    calls = {"count": 0}

    class Stream:
        def __init__(self, fail):
            self.fail = fail

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __iter__(self):
            class Delta:
                type = "response.output_text.delta"
                delta = '{"outcome_kind":"final","summary":"phần tạm'
            yield Delta()
            if self.fail:
                raise openai.APIConnectionError(request=REQUEST)

        def get_final_response(self):
            class Response:
                output_parsed = decision()
                output_text = None
                usage = Usage()
                output = []
            return Response()

    class StreamingResponses:
        def stream(self, **kwargs):
            calls["count"] += 1
            return Stream(fail=calls["count"] == 1)

    sink = StreamSink()
    port = OpenAIModelPort(FakeClient(StreamingResponses()), registry, max_output_tokens=1000,
                           request_timeout_seconds=30, transient=TransientPolicy(sleep=lambda _: None, random=lambda: 0))
    with answer_sink(sink):
        outcome = port.decide(CONTEXT)
    assert isinstance(outcome, FinalOutcome) and calls["count"] == 2
    assert "restart" in sink.events
    assert sink.events.index("restart") < len(sink.events) - 1  # lần thử sau phát lại sau khi bỏ phần cũ


# --- §5 Bộ giới hạn TPM ---


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_bucket_never_grants_more_than_capacity_in_a_window():
    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": 1000}, clock=clock)
    granted = [limiter.reserve("m", 300, holder=f"run-{index}", priority=CHILD_PRIORITY) for index in range(5)]
    reservations = [item for item in granted if isinstance(item, Reservation)]
    assert sum(item.tokens for item in reservations) <= 1000 and len(reservations) == 3
    waiting = granted[3]
    assert isinstance(waiting, float) and waiting > 0
    clock.now += 60  # bucket đầy lại sau một phút
    assert isinstance(limiter.reserve("m", 300, holder="run-3", priority=CHILD_PRIORITY), Reservation)


def model_of(port) -> str:
    return port._registry.model_binding(port._registry.get(CONTEXT.agent_id).model_ref).model


def test_waiting_for_room_counts_into_turn_wait_and_then_proceeds(registry):
    assert estimate_input_tokens({"instructions": "x" * 26}) == 10
    assert estimate_input_tokens({"input": [{"image_url": "data:image/png;base64," + "A" * 100_000}]}) < 2000
    clock = FakeTime()
    responses = FlakyResponses([])
    port = OpenAIModelPort(FakeClient(responses), registry, max_output_tokens=1000, request_timeout_seconds=30,
                           transient=TransientPolicy(sleep=clock.sleep, random=lambda: 0))
    model = model_of(port)
    limiter = InMemoryRateLimiter({model: 600_000}, clock=clock)
    limiter.reserve(model, 600_000, holder="other-run", priority=CHILD_PRIORITY)  # bucket vừa cạn
    port._limiter = limiter
    with provider_turn(holder="run-1") as turn:
        outcome = port.decide(CONTEXT)
    assert isinstance(outcome, FinalOutcome) and responses.calls == 1
    assert 0 < turn.rate_waited == turn.waited <= 60  # chờ chỗ tính vào thời gian chờ của lượt, không fail
    # Trần chưa biết (không env) thì học từ header; mức còn lại theo header provider.
    learned = InMemoryRateLimiter({}, clock=clock)
    assert learned.reserve("gpt-x", 10**9, holder="a", priority=CHILD_PRIORITY) == Reservation("gpt-x", 0)
    learned.observe("gpt-x", RateHeaders(limit_tokens=600, remaining_tokens=0))
    assert learned.level("gpt-x") == 0
    clock.now += 30
    assert learned.level("gpt-x") == pytest.approx(300)


def test_root_waiting_for_room_is_served_before_a_child_that_came_first():
    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": 600}, clock=clock)
    assert isinstance(limiter.reserve("m", 600, holder="filler", priority=CHILD_PRIORITY), Reservation)
    child = limiter.reserve("m", 300, holder="child", priority=CHILD_PRIORITY)
    root = limiter.reserve("m", 300, holder="root", priority=ROOT_PRIORITY)
    assert isinstance(child, float) and isinstance(root, float)
    clock.now += 30  # đủ chỗ cho đúng một lời gọi 300 token
    assert isinstance(limiter.reserve("m", 300, holder="child", priority=CHILD_PRIORITY), float)
    assert isinstance(limiter.reserve("m", 300, holder="root", priority=ROOT_PRIORITY), Reservation)
    clock.now += 30
    assert isinstance(limiter.reserve("m", 300, holder="child", priority=CHILD_PRIORITY), Reservation)


def test_env_limit_caps_capacity_learned_from_header():
    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": 250}, clock=clock)
    limiter.observe("m", RateHeaders(limit_tokens=500))  # provider cho 500 nhưng env đặt trần 250
    assert limiter.level("m") == 250
    assert isinstance(limiter.reserve("m", 300, holder="a", priority=CHILD_PRIORITY), Reservation)  # cost cắt ở trần
    assert isinstance(limiter.reserve("m", 1, holder="b", priority=CHILD_PRIORITY), float)
    limiter.observe("m", RateHeaders(limit_tokens=100))  # header thấp hơn env thì theo header
    clock.now += 60
    assert limiter.level("m") == 100
    other = InMemoryRateLimiter({"m": 250}, clock=clock)
    other.observe("x", RateHeaders(limit_tokens=500, remaining_tokens=500))  # model không khai: học nguyên từ header
    assert other.level("x") == 500


def test_provider_remaining_lower_than_ledger_lowers_ledger_and_settle_refunds_unused():
    clock = FakeTime()
    limiter = InMemoryRateLimiter({"m": 1000}, clock=clock)
    limiter.observe("m", RateHeaders(remaining_tokens=200))
    assert limiter.level("m") == 200
    reservation = limiter.reserve("m", 150, holder="a", priority=CHILD_PRIORITY)
    assert isinstance(reservation, Reservation) and limiter.level("m") == 50
    limiter.settle(reservation, 100)  # dùng thật 100 → trả 50
    assert limiter.level("m") == 100
    limiter.settle(limiter.reserve("m", 50, holder="b", priority=CHILD_PRIORITY), None)  # lời gọi lỗi: giữ phần đã đặt
    assert limiter.level("m") == 50


def test_bucket_wait_longer_than_turn_budget_parks_like_a_429(registry):
    clock = FakeTime()
    port = OpenAIModelPort(FakeClient(FlakyResponses([])), registry, max_output_tokens=1000,
                           request_timeout_seconds=30,
                           transient=TransientPolicy(sleep=clock.sleep, random=lambda: 0, max_wait_seconds=5))
    model = model_of(port)
    limiter = InMemoryRateLimiter({model: 2000}, clock=clock)
    limiter.reserve(model, 2000, holder="other", priority=CHILD_PRIORITY)
    port._limiter = limiter
    with provider_turn(holder="run-1") as turn:
        outcome = port.decide(CONTEXT)
    assert outcome.code == PROVIDER_BACKOFF
    assert 0 < turn.waited <= 5


# --- §3/§4 Graph + Coordinator: chờ provider, chạy tiếp cùng run, hết lịch ---


def backoff(retry_after: float | None = None):
    """Model giả trả tín hiệu hết retry trong lượt như port thật (Retry-After cuối ghi vào lượt)."""
    def outcome(_ctx):
        if retry_after is not None:
            current_turn().retry_after = retry_after
        return FailureOutcome(code=PROVIDER_BACKOFF, message="RateLimitError (HTTP 429, rate_limit_exceeded)")
    return outcome


class Flaky:
    """Kịch bản cho một (agent, phase): `failures` lượt đầu sau khi đã có kết quả tool trả backoff, rồi `then`."""

    def __init__(self, act, failures: int, *, guard=lambda ctx: True):
        self.act = act
        self.failures = failures
        self.guard = guard

    def __call__(self, ctx):
        if self.failures > 0 and self.guard(ctx):
            self.failures -= 1
            return backoff(12)(ctx)
        return self.act(ctx)


def tree_budget(h_runs):
    def root_of(run_id):
        run = h_runs.rows[run_id]
        while run.parent_run_id:
            run = h_runs.rows[run.parent_run_id]
        return run.run_id
    return root_of


def harness_with_budget(overrides):
    holder = {}
    budget = InMemoryTreeBudget(TreeLimits(steps=100), root_of=lambda run_id: holder["root_of"](run_id))
    h = topo.make_harness(overrides, tree_budget=budget)
    holder["root_of"] = tree_budget(h.runs)
    return h, budget


def kids(h, parent_run_id):
    return {item.target_agent_id: h.runs.get(item.child_run_id)
            for item in h.assignments.list_for_parent(parent_run_id) if item.child_run_id in h.runs.rows}


def test_child_waits_for_provider_then_same_run_continues_without_rerunning_tool_or_redelegating():
    flaky = Flaky(topo.sharepoint_act, 1, guard=lambda ctx: bool(ctx.metrics_results))
    h, budget = harness_with_budget({(topo.SHAREPOINT, "act"): flaky})
    before = datetime.now(timezone.utc)
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)

    child = kids(h, root.run_id)[topo.SHAREPOINT]
    assert (child.status, child.wait_reason) == ("waiting_human", WAIT_PROVIDER)
    assert (child.wait_id, child.wait_revision) == (f"{child.run_id}:provider_backoff:1", 1)
    assert child.resume_after >= before + timedelta(seconds=30)  # lịch mặc định 30,30,30 (Retry-After 12 < 30)
    assert h.runs.get(root.run_id).status == "waiting_children"
    metrics_port = h.specialist_graphs[topo.SHAREPOINT]
    assert budget.tree(child.run_id).run_steps[child.run_id] == 1  # lượt lỗi đã được hoàn
    assignments_before = len(h.assignments.rows)
    tool_calls_before = [c.phase for c in h.model.calls if c.agent_id == topo.SHAREPOINT]
    assert tool_calls_before == ["act", "act"]

    resumed = h.coordinator.resume_backoff(child.run_id, wait_id=child.wait_id, wait_revision=1)
    assert resumed.run_id == child.run_id and resumed.status == "succeeded"
    assert resumed.resume_after is None
    calls = [c for c in h.model.calls if c.agent_id == topo.SHAREPOINT]
    assert [c.phase for c in calls] == ["act", "act", "act"]
    assert len(calls[2].metrics_results) == 1  # kết quả tool trước lỗi còn trong checkpoint, tool không chạy lại
    assert len(h.assignments.rows) == assignments_before  # không giao lại
    assert budget.tree(child.run_id).run_steps[child.run_id] == 2  # lượt chạy lại tính một lần
    state = metrics_port.get_state(thread_config(child.run_id)).values
    assert state["provider_waits"] == 1 and len(state["metrics_results"]) == 1
    # Cây chạy tiếp như bình thường tới phiếu duyệt của run gốc.
    assert (h.runs.get(root.run_id).status, h.runs.get(root.run_id).wait_reason) == ("waiting_human", "approval")
    with pytest.raises(InvalidRunState):
        h.coordinator.resume_backoff(child.run_id, wait_id=child.wait_id, wait_revision=1)


def test_schedule_exhausted_with_tool_results_gives_partial_result_by_model_then_parent_continues():
    flaky = Flaky(topo.sharepoint_act, 10, guard=lambda ctx: bool(ctx.metrics_results) and ctx.phase == "act")
    h, _ = harness_with_budget({(topo.SHAREPOINT, "act"): flaky})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    child = kids(h, root.run_id)[topo.SHAREPOINT]
    for number in (1, 2, 3):
        child = h.runs.get(child.run_id)
        assert (child.wait_reason, child.wait_revision) == (WAIT_PROVIDER, number)
        h.coordinator.resume_backoff(child.run_id, wait_id=child.wait_id, wait_revision=number)
    child = h.runs.get(child.run_id)
    assert child.status == "succeeded"
    assert child.output["partial"] == {"reason": PROVIDER_UNAVAILABLE, "budget": None, "finished_by": "model"}
    assert "Dịch vụ model tạm thời không phản hồi — đây là kết quả một phần." in child.output["report"]["limitations"]
    assert h.model.phases(topo.SHAREPOINT)[-1] == "finalize"
    # Run cha nhận kết quả một phần như kết quả thường và chạy tiếp.
    assert h.runs.get(root.run_id).wait_reason == "approval"


def test_finalize_also_failing_falls_back_to_platform_summary():
    flaky = Flaky(topo.sharepoint_act, 10, guard=lambda ctx: bool(ctx.metrics_results))
    h, _ = harness_with_budget({(topo.SHAREPOINT, "act"): flaky, (topo.SHAREPOINT, "finalize"): backoff()})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    child = kids(h, root.run_id)[topo.SHAREPOINT]
    for number in (1, 2, 3):
        h.coordinator.resume_backoff(child.run_id, wait_id=f"{child.run_id}:provider_backoff:{number}",
                                     wait_revision=number)
    child = h.runs.get(child.run_id)
    assert child.status == "succeeded" and child.output["partial"]["finished_by"] == "platform"
    assert child.output["partial"]["reason"] == PROVIDER_UNAVAILABLE


def test_root_with_nothing_collected_fails_provider_unavailable_without_finalize():
    h, _ = harness_with_budget({(topo.COORDINATOR, "act"): backoff()})
    root = topo.start(h)
    for number in (1, 2, 3):
        root = h.runs.get(root.run_id)
        assert (root.status, root.wait_reason, root.wait_revision) == ("waiting_human", WAIT_PROVIDER, number)
        h.coordinator.resume_backoff(root.run_id, wait_id=root.wait_id, wait_revision=number)
    root = h.runs.get(root.run_id)
    assert root.status == "failed"
    assert root.failure["code"] == PROVIDER_UNAVAILABLE
    assert "Hãy gửi lại yêu cầu" in root.failure["message"]
    assert "finalize" not in h.model.phases(topo.COORDINATOR)
    assert h.model.phases(topo.COORDINATOR) == ["act"] * 4


def test_child_with_nothing_collected_returns_failed_to_parent():
    h, _ = harness_with_budget({(topo.SHAREPOINT, "act"): backoff()})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    child = kids(h, root.run_id)[topo.SHAREPOINT]
    for number in (1, 2, 3):
        h.coordinator.resume_backoff(child.run_id, wait_id=f"{child.run_id}:provider_backoff:{number}",
                                     wait_revision=number)
    child = h.runs.get(child.run_id)
    assert (child.status, child.failure["code"]) == ("failed", PROVIDER_UNAVAILABLE)
    assignment = next(item for item in h.assignments.rows.values() if item.child_run_id == child.run_id)
    assert assignment.result["status"] == "failed"


def test_pause_while_waiting_for_provider_then_guidance_reaches_history():
    flaky = Flaky(topo.sharepoint_act, 1, guard=lambda ctx: bool(ctx.metrics_results))
    h, _ = harness_with_budget({(topo.SHAREPOINT, "act"): flaky})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    child = kids(h, root.run_id)[topo.SHAREPOINT]
    # Như `request_waits.pause_backoff_runs`: CAS sang `paused` với lần dừng graph đã ghi.
    revision = child.output["provider_backoff"]["pause_revision"]
    assert revision == 1
    h.runs.update(child.run_id, expected_wait=(child.wait_id, child.wait_revision), wait_reason="paused",
                  wait_id=f"{child.run_id}:paused:{revision}", wait_revision=revision, resume_after=None)
    resumed = h.coordinator.resume_paused(child.run_id, wait_id=f"{child.run_id}:paused:1", wait_revision=1,
                                          actor_id=topo.FIXTURE_INITIATOR, guidance="Chỉ xét kho FIXTURE_B")
    assert resumed.status == "succeeded"
    last = [c for c in h.model.calls if c.agent_id == topo.SHAREPOINT][-1]
    assert "Chỉ xét kho FIXTURE_B" in last.history[-1].text
    state = h.specialist_graphs[topo.SHAREPOINT].get_state(thread_config(child.run_id)).values
    assert state["pause_revision"] == 1 and state["provider_waits"] == 1


def test_pause_requested_between_attempts_pauses_at_the_model_node_and_resumes_with_guidance():
    calls = {"count": 0}

    def act(ctx):
        calls["count"] += 1
        if calls["count"] == 1:
            return FailureOutcome(code=PAUSE_REQUESTED, message="pause")
        return topo.sharepoint_act(ctx)

    h, budget = harness_with_budget({(topo.SHAREPOINT, "act"): act})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    child = kids(h, root.run_id)[topo.SHAREPOINT]
    assert (child.wait_reason, child.wait_id) == ("paused", f"{child.run_id}:paused:1")
    assert budget.tree(child.run_id).run_steps.get(child.run_id, 0) == 0
    resumed = h.coordinator.resume_paused(child.run_id, wait_id=child.wait_id, wait_revision=1,
                                          actor_id=topo.FIXTURE_INITIATOR, guidance="Đổi hướng")
    assert resumed.status == "succeeded"
    assert "Đổi hướng" in [c for c in h.model.calls if c.agent_id == topo.SHAREPOINT][1].history[-1].text


def test_trace_segment_names_provider_resume():
    from langgraph.types import Command

    assert _segment_input(Command(resume={"provider_resume": 2}))[0] == "resume:provider_backoff"
    assert _segment_input(Command(resume={"provider_resume": 2, "pause_resume": 1, "guidance": None}))[0] == \
        "resume:paused"


# --- Env (ADR 007) ---


def test_env_defaults(monkeypatch):
    for name in ("CAI_MODEL_TRANSIENT_MAX_ATTEMPTS", "CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS",
                 "CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", "CAI_MODEL_TPM_LIMITS", "CAI_RUN_TREE_MAX_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    settings = provider_retry_settings()
    assert (settings.max_attempts, settings.max_wait_seconds, settings.backoff_schedule, settings.tpm_limits) == (
        3, 60.0, (30.0, 30.0, 30.0), {})
    monkeypatch.setenv("CAI_MODEL_TPM_LIMITS", "gpt-5.6-luna=500000, gpt-x=1000")
    assert provider_retry_settings().tpm_limits == {"gpt-5.6-luna": 500000, "gpt-x": 1000}


@pytest.mark.parametrize("name, value", [
    ("CAI_MODEL_TRANSIENT_MAX_ATTEMPTS", "-1"), ("CAI_MODEL_TRANSIENT_MAX_ATTEMPTS", "abc"),
    ("CAI_MODEL_TRANSIENT_MAX_ATTEMPTS", "11"),
    ("CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS", "0"), ("CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS", "901"),
    ("CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", ""), ("CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", "30,,30"),
    ("CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", "30,-1"), ("CAI_MODEL_BACKOFF_SCHEDULE_SECONDS", "x"),
    ("CAI_MODEL_TPM_LIMITS", "gpt-x"), ("CAI_MODEL_TPM_LIMITS", "gpt-x=0"), ("CAI_MODEL_TPM_LIMITS", "a=1,a=2"),
])
def test_invalid_env_refuses_to_start_without_echoing_value(monkeypatch, name, value):
    monkeypatch.delenv("CAI_RUN_TREE_MAX_SECONDS", raising=False)  # mặc định 900
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError) as error:
        provider_retry_settings()
    assert name in str(error.value)
    if value not in ("", "x"):
        assert value not in str(error.value)
