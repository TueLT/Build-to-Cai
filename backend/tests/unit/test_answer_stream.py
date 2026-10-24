"""Stream câu trả lời thật (Spec 021): extractor JSON dở, model port stream, scripted model, graph chỉ
stream run gốc, tách payload NOTIFY, cấu hình env. Không gọi mạng/DB; dữ liệu FIXTURE tổng hợp."""

import json

import pytest

import test_harness_topology as topo
from api.stream import delta_frame
from harness.runtime.answer_stream import FinalAnswerExtractor, answer_sink, current_answer_sink
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, ModelContext, Observation, Report
from persistence.answer_stream import NOTIFY_PAYLOAD_LIMIT, PgAnswerSink, parse_delta, publish_typing, split_payloads
from runtime_config import ConfigurationError, answer_streaming_enabled
from test_model_port import CONTEXT, decision, registry  # noqa: F401  (fixture registry)


class RecordingSink:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.emitted: list[str] = []
        self.finished: bool | None = None

    def emit(self, text: str) -> None:
        self.emitted.append(text)

    def finish(self, *, final: bool) -> None:
        self.finished = final

    @property
    def text(self) -> str:
        return "".join(self.emitted)


class RecordingStream:
    def __init__(self):
        self.sinks: list[RecordingSink] = []

    def open(self, run_id: str) -> RecordingSink:
        sink = RecordingSink(run_id)
        self.sinks.append(sink)
        return sink


def feed_all(payload: str, size: int) -> tuple[str, str | None]:
    extractor = FinalAnswerExtractor()
    out = "".join(extractor.feed(payload[index:index + size]) for index in range(0, len(payload), size))
    return out, extractor.kind


# --- Extractor ---


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
def test_extractor_streams_final_summary_across_any_chunking(size):
    summary = 'Dòng 1 "trích" \\ tab\tvà\nxuống dòng — 😀 FIXTURE'
    body = {"outcome_kind": "final", "delegations": None,
            "proposal": {"payload": {"summary": "không phải câu trả lời"}}, "summary": summary, "report": None}
    raw = json.dumps(body, ensure_ascii=True)  # \uXXXX + cặp surrogate cho emoji
    assert feed_all(raw, size) == (summary, "final")
    assert feed_all(json.dumps(body, ensure_ascii=False), size) == (summary, "final")


@pytest.mark.parametrize("kind", ["tool_request", "tool_call", "delegate", "human_request", "step_approval", "failure"])
def test_extractor_emits_nothing_for_non_final_outcome(kind):
    raw = json.dumps({"outcome_kind": kind, "summary": "câu hỏi cho requester", "wait_reason": "input"})
    assert feed_all(raw, 3) == ("", kind)


def test_extractor_fails_closed_when_summary_precedes_outcome_kind():
    raw = json.dumps({"summary": "chưa biết loại", "outcome_kind": "final"})
    assert feed_all(raw, 4) == ("", "final")


# --- OpenAI port: Responses streaming cùng schema ---


class Event:
    def __init__(self, type_: str, delta: str = ""):
        self.type = type_
        self.delta = delta


class FakeStreamingResponses:
    """Client giả: `responses.stream` phát delta JSON theo mảnh rồi trả response đã parse."""

    def __init__(self, parsed, raw_json: str, chunk: int = 5):
        self.parsed = parsed
        self.raw_json = raw_json
        self.chunk = chunk
        self.stream_calls: list[dict] = []
        self.parse_calls: list[dict] = []

    def parse(self, **kwargs):
        self.parse_calls.append(kwargs)
        return type("Response", (), {"output_parsed": self.parsed, "usage": None})()

    def stream(self, **kwargs):
        self.stream_calls.append(kwargs)
        owner = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield Event("response.created")
                for index in range(0, len(owner.raw_json), owner.chunk):
                    yield Event("response.output_text.delta", owner.raw_json[index:index + owner.chunk])
                yield Event("response.output_text.done")

            def get_final_response(self):
                return type("Response", (), {"output_parsed": owner.parsed, "usage": None})()

        return Stream()


def openai_port(registry, responses):
    return OpenAIModelPort(type("Client", (), {"responses": responses})(), registry, max_output_tokens=1000,
                           request_timeout_seconds=30)


def test_openai_port_streams_final_summary_with_same_schema_and_validates_result(registry):  # noqa: F811
    parsed = decision(summary="Kết quả FIXTURE đã tổng hợp.")
    responses = FakeStreamingResponses(parsed, parsed.model_dump_json())
    sink = RecordingSink("run-1")
    with answer_sink(sink):
        outcome = openai_port(registry, responses).decide(CONTEXT)

    assert outcome == FinalOutcome(summary="Kết quả FIXTURE đã tổng hợp.")
    assert len(sink.emitted) > 1 and sink.text == "Kết quả FIXTURE đã tổng hợp."
    assert responses.parse_calls == [] and responses.stream_calls[0]["text_format"].__name__ == "_Decision"


def test_openai_port_without_sink_still_streams_and_non_final_emits_nothing(registry):  # noqa: F811
    # Spec 125 §2: mọi lượt OpenAI đi qua stream (timeout là khoảng lặng giữa hai event, không phải cả lời gọi).
    parsed = decision(outcome_kind="human_request", wait_reason="input", summary="Kho nào?")
    responses = FakeStreamingResponses(parsed, parsed.model_dump_json())
    assert openai_port(registry, responses).decide(CONTEXT).outcome_kind == "human_request"
    assert responses.parse_calls == [] and len(responses.stream_calls) == 1
    assert responses.stream_calls[0]["timeout"] == 30

    sink = RecordingSink("run-1")
    with answer_sink(sink):
        assert openai_port(registry, responses).decide(CONTEXT).outcome_kind == "human_request"
    assert sink.emitted == []


def test_openai_port_invalid_streamed_output_is_still_a_failure(registry):  # noqa: F811
    parsed = decision(outcome_kind="human_request", wait_reason="input", summary=" ")
    raw = json.dumps({"outcome_kind": "final", "summary": "chữ tạm"})  # stream khác kết quả parse
    sink = RecordingSink("run-1")
    with answer_sink(sink):
        outcome = openai_port(registry, FakeStreamingResponses(parsed, raw)).decide(CONTEXT)
    assert outcome.outcome_kind == "failure" and outcome.code == "model_output_invalid"
    assert sink.text == "chữ tạm"  # phần tạm đã phát; graph báo bỏ (xem test graph bên dưới)


# --- Scripted model ---


def scripted(outcome, **rule):
    return ScriptedModelPort(ModelScript(rules=[{"agent": "coord", "outcome": outcome, **rule}]), registry=None)


def test_scripted_model_streams_final_summary_word_by_word_only_with_sink():
    context = ModelContext(run_id="run-1", agent_id="coord", phase="act", objective="FIXTURE", scope_ref="s")
    port = scripted({"outcome_kind": "final", "summary": "Một hai  ba\nbốn"})
    sink = RecordingSink("run-1")
    with answer_sink(sink):
        assert port.decide(context).summary == "Một hai  ba\nbốn"
    assert sink.emitted == ["Một ", "hai  ", "ba\n", "bốn"]
    assert current_answer_sink() is None and port.decide(context).summary == "Một hai  ba\nbốn"

    asking = scripted({"outcome_kind": "human_request", "wait_reason": "input", "question": "Kho nào?"})
    with answer_sink(sink := RecordingSink("run-1")):
        asking.decide(context)
    assert sink.emitted == []


# --- Graph: chỉ run gốc, mỗi lượt model một stream ---


def emitting(*parts: str, outcome):
    def decide(_ctx):
        sink = current_answer_sink()
        for part in parts:
            if sink is not None:
                sink.emit(part)
        return outcome
    return decide


def test_only_root_run_streams_and_children_or_non_final_turns_do_not():
    stream = RecordingStream()
    h = topo.make_harness({
        (topo.KB, "act"): lambda ctx: topo.kb_act(ctx) if not ctx.knowledge_results else emitting(
            "con ", outcome=FinalOutcome(summary="FIXTURE con"))(ctx),
        (topo.COORDINATOR, "synthesize"): emitting("FIXTURE ", "tổng hợp", outcome=FinalOutcome(summary="FIXTURE tổng hợp")),
    }, answer_stream=stream)
    root = topo.run_to_approval(h)

    assert root.status == "succeeded"
    assert {sink.run_id for sink in stream.sinks} == {root.run_id}
    # Lượt act (delegate) mở stream nhưng không phát chữ và bị báo bỏ; lượt synthesize là final.
    act, synth = stream.sinks
    assert act.emitted == [] and act.finished is False
    assert synth.text == "FIXTURE tổng hợp" and synth.finished is True


def test_invalid_streamed_output_is_discarded_and_retry_opens_new_stream():
    stream = RecordingStream()
    calls = iter([
        emitting("chữ ", "tạm", outcome={"outcome_kind": "human_request", "wait_reason": "input", "question": " "}),
        emitting("bản ", "thật", outcome=FinalOutcome(summary="bản thật")),
    ])
    h = topo.make_harness({(topo.COORDINATOR, "act"): lambda ctx: next(calls)(ctx)}, answer_stream=stream)
    root = topo.start(h)

    assert root.status == "succeeded" and root.output["summary"] == "bản thật"
    first, second = stream.sinks
    assert first.text == "chữ tạm" and first.finished is False
    assert second.text == "bản thật" and second.finished is True


def test_evidence_repair_streams_again_and_failed_run_keeps_no_temporary_answer():
    ghost = "FIXTURE_source_not_returned_in_tree"
    report = Report(observations=[Observation(statement="FIXTURE quan sát", source_refs=[ghost])], source_refs=[ghost])
    stream = RecordingStream()
    h = topo.make_harness({
        (topo.COORDINATOR, "act"): emitting("không ", "nguồn", outcome=FinalOutcome(summary="không nguồn", report=report)),
        (topo.COORDINATOR, "repair"): emitting("vẫn ", "sai", outcome=FinalOutcome(summary="vẫn sai", report=report)),
    }, answer_stream=stream)
    root = topo.start(h)

    # AB-14: còn vi phạm sau lượt sửa → lượt cuối không tool (kịch bản không khai: kết quả một phần tổng hợp).
    assert root.status == "succeeded" and root.output["partial"]["reason"] == "model_output_invalid"
    assert [sink.text for sink in stream.sinks][:2] == ["không nguồn", "vẫn sai"] and len(stream.sinks) == 3
    # Mỗi lượt một stream riêng: FE thay phần tạm theo stream mới; lượt bị chặn không thành tin nhắn final.
    assert all(sink.finished is True for sink in stream.sinks)


def test_graph_without_answer_stream_never_opens_a_sink():
    h = topo.make_harness({(topo.COORDINATOR, "act"): emitting("x", outcome=FinalOutcome(summary="x"))})
    assert topo.start(h).status == "succeeded"


# --- Payload NOTIFY ---


def test_split_payloads_respects_notify_limit_and_keeps_order():
    base = {"org_id": "o", "conversation_id": "c", "run_id": "r", "stream_id": "s", "done": False}
    text = ('"trích"\\' * 400) + ("ệ" * 3000) + ("\x01" * 500)
    payloads = split_payloads(base, text, 5)
    assert len(payloads) > 1
    assert [item["seq"] for item in payloads] == list(range(5, 5 + len(payloads)))
    assert "".join(item["delta"] for item in payloads) == text
    for item in payloads:
        encoded = json.dumps({**item, "done": True, "final": False}, ensure_ascii=False, separators=(",", ":"))
        assert len(encoded.encode("utf-8")) <= NOTIFY_PAYLOAD_LIMIT


class FakeEngine:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.notified: list[dict] = []

    def begin(self):
        engine = self

        class Conn:
            def __enter__(self):
                if engine.fail:
                    raise RuntimeError("db down")
                return self

            def __exit__(self, *_):
                return False

            def execute(self, _statement, params):
                engine.notified.append(json.loads(params["payload"]))

        return Conn()


def test_sink_batches_by_interval_and_marks_end_of_stream():
    now = [0.0]
    engine = FakeEngine()
    sink = PgAnswerSink(engine, org_id="o", conversation_id="c", run_id="r", flush_seconds=0.1, clock=lambda: now[0])
    sink.emit("a")
    sink.emit("b")
    assert engine.notified == []  # chưa tới nhịp gom
    now[0] = 0.15
    sink.emit("c")
    sink.emit("d")
    sink.finish(final=True)
    assert [(item["seq"], item["delta"], item["done"], item.get("final")) for item in engine.notified] == [
        (0, "abc", False, None), (1, "d", True, True)]
    assert {item["stream_id"] for item in engine.notified} == {sink.stream_id}
    assert all(parse_delta(json.dumps(item)) is not None for item in engine.notified)


def test_sink_discard_and_silent_cases():
    engine = FakeEngine()
    PgAnswerSink(engine, org_id="o", conversation_id="c", run_id="r").finish(final=False)
    assert engine.notified == []  # chưa phát gì: không cần frame kết thúc

    now = [0.0]
    sink = PgAnswerSink(engine, org_id="o", conversation_id="c", run_id="r", clock=lambda: now[0])
    now[0] = 1.0
    sink.emit("tạm")
    sink.finish(final=False)
    assert [(item["delta"], item["done"], item.get("final")) for item in engine.notified] == [
        ("tạm", False, None), ("", True, False)]

    broken = PgAnswerSink(FakeEngine(fail=True), org_id="o", conversation_id="c", run_id="r", clock=lambda: now[0])
    now[0] = 5.0
    broken.emit("x")  # lỗi DB không ném ra ngoài
    broken.finish(final=True)


def test_plan_drafting_frame_goes_out_immediately_and_passes_parser_and_wire():
    """Spec 062 §3: sink phát `plan.drafting` ngay (không gom nhịp); parser nhận, frame wire bỏ org_id."""
    engine = FakeEngine()
    sink = PgAnswerSink(engine, org_id="o", conversation_id="c", run_id="r", clock=lambda: 0.0)
    sink.plan_drafting([])
    sink.plan_drafting(["Kiểm tra xe", "Lập lịch"])
    assert [item["steps"] for item in engine.notified] == [[], ["Kiểm tra xe", "Lập lịch"]]
    item = parse_delta(json.dumps(engine.notified[-1], ensure_ascii=False))
    assert item is not None and item["frame"] == "plan.drafting"
    frame = delta_frame(item)
    assert frame.startswith("event: plan.drafting") and '"org_id"' not in frame and "Lập lịch" in frame
    assert parse_delta(json.dumps({**engine.notified[-1], "steps": "x"})) is None
    PgAnswerSink(FakeEngine(fail=True), org_id="o", conversation_id="c", run_id="r").plan_drafting(["x"])  # không ném


def test_draft_step_titles_reads_only_closed_titles_inside_steps():
    from harness.runtime.answer_stream import draft_step_titles

    partial = ('{"title":"Tiêu đề kế hoạch","scope":"s","steps":[{"step_id":"a","title":"Kiểm tra \\"xe\\"",'
               '"agent_ref":null},{"step_id":"b","title":"Lập lị')
    assert draft_step_titles(partial) == ['Kiểm tra "xe"']
    assert draft_step_titles('{"title":"Chỉ có tiêu đề"') == []


def test_parse_delta_rejects_malformed_payload_and_wire_frame_drops_org():
    good = {"org_id": "o", "conversation_id": "c", "run_id": "r", "stream_id": "s", "seq": 0, "delta": "x",
            "done": False}
    assert parse_delta(json.dumps(good)) == good
    for bad in ("not json", "[]", json.dumps({**good, "seq": -1}), json.dumps({**good, "run_id": ""}),
                json.dumps({**good, "delta": 3})):
        assert parse_delta(bad) is None
    frame = delta_frame(good)
    assert frame.startswith("event: message.delta\n") and "\nid:" not in frame and '"org_id"' not in frame


# --- Cấu hình ---


@pytest.mark.parametrize(("env", "raw", "expected"), [
    ("local", None, True), ("test", None, False), ("production", None, False),
    ("test", "true", True), ("local", "false", False), ("demo", "1", True), ("local", "0", False),
])
def test_answer_streaming_env(monkeypatch, env, raw, expected):
    monkeypatch.setenv("CAI_ENV", env)
    if raw is None:
        monkeypatch.delenv("CAI_ANSWER_STREAMING", raising=False)
    else:
        monkeypatch.setenv("CAI_ANSWER_STREAMING", raw)
    assert answer_streaming_enabled() is expected


def test_answer_streaming_env_rejects_unknown_value(monkeypatch):
    monkeypatch.setenv("CAI_ENV", "local")
    monkeypatch.setenv("CAI_ANSWER_STREAMING", "yes")
    with pytest.raises(ConfigurationError):
        answer_streaming_enabled()


def test_sink_restart_drops_partial_text_and_continues_on_a_new_stream():
    """Spec 051 §2: lần thử lỗi giữa stream → bỏ phần đã phát, lần thử sau phát trên stream mới."""
    now = [0.0]
    engine = FakeEngine()
    sink = PgAnswerSink(engine, org_id="o", conversation_id="c", run_id="r", clock=lambda: now[0])
    first = sink.stream_id
    now[0] = 1.0
    sink.emit("phần tạm")
    sink.restart()
    now[0] = 2.0
    sink.emit("bản mới")
    sink.finish(final=True)
    assert [(item["stream_id"] == first, item["seq"], item["delta"], item["done"], item.get("final"))
            for item in engine.notified] == [
        (True, 0, "phần tạm", False, None), (True, 1, "", True, False),
        (False, 0, "bản mới", False, None), (False, 1, "", True, True)]


def test_typing_frame_is_validated_and_has_no_delta_fields():
    base = {"frame": "conversation.typing", "org_id": "o", "conversation_id": "c", "user_id": "u", "typing": True}
    assert parse_delta(json.dumps(base)) == base
    assert parse_delta(json.dumps({**base, "typing": False}))["typing"] is False
    for broken in ({**base, "typing": "yes"}, {**base, "user_id": ""}, {k: v for k, v in base.items() if k != "org_id"},
                   {k: v for k, v in base.items() if k != "typing"}):
        assert parse_delta(json.dumps(broken)) is None
    frame = delta_frame(base)
    assert frame is not None and frame.startswith("event: conversation.typing\n")
    assert "id:" not in frame and "org_id" not in frame and '"user_id":"u"' in frame


def test_publish_typing_notifies_on_the_shared_channel_and_swallows_failures():
    engine = FakeEngine()
    publish_typing(engine, org_id="o", conversation_id="c", user_id="u", typing=True)
    assert engine.notified == [{"frame": "conversation.typing", "org_id": "o", "conversation_id": "c",
                                "user_id": "u", "typing": True}]
    publish_typing(FakeEngine(fail=True), org_id="o", conversation_id="c", user_id="u", typing=False)  # không raise
