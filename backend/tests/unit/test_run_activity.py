"""Dòng hoạt động của run (Spec 025): event theo bước/tool/giao việc/sandbox, tóm tắt suy nghĩ, cấu hình, rút gọn
args, delta tạm. Harness in-memory của `test_harness_topology`, client OpenAI giả; không gọi mạng/DB. Dữ liệu FIXTURE
tổng hợp. Bản PostgreSQL (bảng `run_steps`, outbox, GET activity, quyền): `tests/integration/test_run_activity_flow.py`.
"""

import json
from datetime import UTC, datetime

import httpx
import pytest
from openai import BadRequestError

import test_harness_topology as topo
from api.schemas.events import EPHEMERAL_FRAME_MODELS, EVENT_MODELS
from api.stream import build_wire_event, delta_frame
from harness.coordination.graphs import thread_config
from harness.runtime.activity import (
    TOOL_ARGS_PREVIEW_CHARS, ReasoningCapture, current_reasoning_sink, first_code_line, step_outcome,
    tool_args_preview, tool_result_facts,
)
from harness.runtime.sandbox import publish_results
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.types import FinalOutcome, ModelContext, SANDBOX_TOOL_ID, ToolCallResult
from harness.runtime.openai_model import OpenAIModelPort, reasoning_summary_text
from persistence.answer_stream import parse_delta
from runtime_config import ConfigurationError, reasoning_summary_max_chars, reasoning_summary_mode
from task_services.stream import EVENT_ACCESS
from test_model_port import CONTEXT, decision, registry  # noqa: F401  (fixture registry)

ACTIVITY_EVENTS = ("run.step_started", "run.step_finished", "tool.call_started", "tool.call_finished", "sandbox.exec",
                   "assignment.dispatched")
SECRET_THOUGHT = "FIXTURE suy nghĩ: cần giao số liệu cho chuyên viên trước khi tổng hợp"


class RecordingDeltaSink:
    def __init__(self):
        self.emitted: list[str] = []
        self.finished: bool | None = None

    def emit(self, text: str) -> None:
        self.emitted.append(text)

    def finish(self, *, final: bool) -> None:
        self.finished = final


class RecordingActivity:
    """ActivityPort giả: ghi (tên, kwargs) theo thứ tự; `reasoning=False` giống `CAI_REASONING_SUMMARY=off`."""

    def __init__(self, *, reasoning: bool = True, max_chars: int = 4000, fail: bool = False):
        self.reasoning = reasoning
        self.max_chars = max_chars
        self.fail = fail
        self.events: list[tuple[str, dict]] = []
        self.deltas: dict[tuple[str, int], RecordingDeltaSink] = {}

    def _record(self, name: str, **kwargs) -> None:
        if self.fail:
            raise RuntimeError("FIXTURE activity store down")
        self.events.append((name, kwargs))

    def open_reasoning(self, *, run_id, step_no):
        if self.fail:
            raise RuntimeError("FIXTURE activity store down")
        if not self.reasoning:
            return None
        sink = self.deltas[(run_id, step_no)] = RecordingDeltaSink()
        return ReasoningCapture(max_chars=self.max_chars, publish=sink)

    def step_started(self, **kwargs):
        self._record("run.step_started", **kwargs)

    def step_finished(self, **kwargs):
        self._record("run.step_finished", **kwargs)

    def tool_started(self, **kwargs):
        self._record("tool.call_started", **kwargs)

    def tool_finished(self, **kwargs):
        self._record("tool.call_finished", **kwargs)

    def sandbox_executed(self, **kwargs):
        self._record("sandbox.exec", **kwargs)

    def delegation_dispatched(self, **kwargs):
        self._record("assignment.dispatched", **kwargs)

    def of(self, name: str) -> list[dict]:
        return [kwargs for event, kwargs in self.events if event == name]


def run_id_of(h, agent_id: str) -> str:
    return next(run.run_id for run in h.runs.rows.values() if run.agent_id == agent_id)


# --- Event theo bước, tool, giao việc (acceptance 1) ---


def test_run_tree_emits_ordered_steps_tools_and_delegations():
    activity = RecordingActivity()
    h = topo.make_harness(activity=activity)
    root = topo.run_to_approval(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")

    names = [name for name, _ in activity.events]
    root_steps = [kwargs for name, kwargs in activity.events
                  if name.startswith("run.step") and kwargs["run_id"] == root.run_id]
    # Run gốc: bước 1 giao việc, bước 2 tổng hợp → đề xuất effect.
    assert [(k["step_no"], k.get("outcome_kind")) for k in root_steps] == [
        (1, None), (1, "delegate"), (2, None), (2, "effect")]
    dispatched = activity.of("assignment.dispatched")
    assert {(d["parent_run_id"], d["target_agent_id"]) for d in dispatched} == {
        (root.run_id, topo.SHAREPOINT), (root.run_id, topo.KB)}
    assert all(d["objective"] and d["child_run_id"] for d in dispatched)

    sharepoint = run_id_of(h, topo.SHAREPOINT)
    child = [(name, kwargs) for name, kwargs in activity.events if kwargs.get("run_id") == sharepoint]
    assert [name for name, _ in child] == ["run.step_started", "run.step_finished", "tool.call_started",
                                           "tool.call_finished", "run.step_started", "run.step_finished"]
    started, finished = child[2][1], child[3][1]
    assert started["tool_id"] == "metrics_query" and "FIXTURE_metric_a" in started["args_preview"]
    assert finished["status"] == "ok" and finished["result_chars"] > 0 and finished["duration_ms"] >= 0
    # Giao việc được ghi trước bước đầu của run con; tổng hợp của run gốc sau khi mọi con xong.
    first_child_step = names.index("run.step_started", names.index("assignment.dispatched"))
    assert names.index("assignment.dispatched") < first_child_step
    assert activity.events[-1][0] == "run.step_finished" and activity.events[-1][1]["run_id"] == root.run_id


def test_knowledge_tool_args_are_the_query_not_results():
    activity = RecordingActivity()
    h = topo.make_harness(activity=activity)
    topo.run_to_approval(h)
    kb = run_id_of(h, topo.KB)
    (started,) = [k for k in activity.of("tool.call_started") if k["run_id"] == kb]
    (finished,) = [k for k in activity.of("tool.call_finished") if k["run_id"] == kb]
    assert started["tool_id"] == "knowledge_search"
    assert json.loads(started["args_preview"]) == {"query": "FIXTURE query", "corpus_refs": ["FIXTURE_corpus"]}
    # Chỉ số ký tự kết quả; không có excerpt/nội dung kết quả trong event.
    assert set(finished) == {"run_id", "agent_id", "step_no", "tool_id", "status", "quality_flag", "business_status",
                             "result_chars", "duration_ms"}


def test_activity_port_errors_never_break_the_run():
    h = topo.make_harness(activity=RecordingActivity(fail=True))
    root = topo.run_to_approval(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")


# --- Tóm tắt suy nghĩ (acceptance 2, 5) ---


def thinking(outcome_fn, text: str = SECRET_THOUGHT):
    def decide(ctx):
        sink = current_reasoning_sink()
        if sink is not None:
            for word in text.split(" "):
                sink.emit(word + " ")
            sink.complete(text)
        return outcome_fn(ctx)
    return decide


def test_reasoning_summary_is_streamed_stored_per_step_and_never_fed_back_into_context():
    activity = RecordingActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): thinking(topo.plan_delegate)}, activity=activity)
    root = topo.run_to_approval(h)

    first = next(k for k in activity.of("run.step_finished") if k["run_id"] == root.run_id and k["step_no"] == 1)
    assert first["reasoning_summary"] == SECRET_THOUGHT
    delta = activity.deltas[(root.run_id, 1)]
    assert "".join(delta.emitted).strip() == SECRET_THOUGHT and delta.finished is True
    assert all(k["reasoning"] for k in activity.of("run.step_started"))
    # Bước không có tóm tắt: summary None (chỉ còn chữ "Đang suy nghĩ…").
    second = next(k for k in activity.of("run.step_finished") if k["run_id"] == root.run_id and k["step_no"] == 2)
    assert second["reasoning_summary"] is None
    # Không vào context lượt sau, không vào state/checkpoint của run.
    later = [ctx for ctx in h.model.calls[1:]]
    assert later and all(SECRET_THOUGHT not in ctx.model_dump_json() for ctx in later)
    state = h.coordinator_graph.get_state(thread_config(root.run_id)).values
    assert SECRET_THOUGHT not in json.dumps(state, ensure_ascii=False, default=str)


def test_reasoning_off_opens_no_capture_and_model_sees_no_sink():
    seen = []

    def decide(ctx):
        seen.append(current_reasoning_sink())
        return topo.plan_delegate(ctx)

    activity = RecordingActivity(reasoning=False)
    h = topo.make_harness({(topo.COORDINATOR, "act"): decide}, activity=activity)
    topo.run_to_approval(h)
    assert seen == [None]
    assert not any(k["reasoning"] for k in activity.of("run.step_started"))
    assert all(k["reasoning_summary"] is None for k in activity.of("run.step_finished"))


def test_reasoning_capture_truncates_and_prefers_complete_text():
    capture = ReasoningCapture(max_chars=10)
    capture.emit("một hai ba bốn năm")
    assert capture.summary() == "một hai b…" and len(capture.summary()) <= 10
    capture.complete("ngắn")
    assert capture.summary() == "ngắn"
    assert ReasoningCapture(max_chars=5).summary() is None
    with pytest.raises(ValueError):
        ReasoningCapture(max_chars=0)


def test_reasoning_capture_survives_broken_publisher():
    class Broken(RecordingDeltaSink):
        def emit(self, text):
            raise RuntimeError("FIXTURE notify down")

    capture = ReasoningCapture(max_chars=100, publish=Broken())
    capture.emit("a")
    capture.emit("b")
    capture.close()
    assert capture.summary() == "ab"


# --- Sandbox (Spec 024) trong dòng hoạt động ---


def test_sandbox_execution_is_reported_after_its_model_step():
    def run_code(ctx):
        publish_results([ToolCallResult(tool_id=SANDBOX_TOOL_ID, call_id="ci_FIXTURE_1", status="ok")])
        return FinalOutcome(summary="FIXTURE đã tính")

    activity = RecordingActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): run_code}, activity=activity)
    root = topo.start(h)
    assert root.status == "succeeded"
    assert [name for name, _ in activity.events] == ["run.step_started", "run.step_finished", "sandbox.exec"]
    (sandbox,) = activity.of("sandbox.exec")
    assert sandbox == {"run_id": root.run_id, "agent_id": topo.COORDINATOR, "step_no": 1, "call_id": "ci_FIXTURE_1",
                       "status": "ok"}


# --- Rút gọn args, facts của kết quả tool (acceptance 5) ---


def test_tool_args_preview_is_truncated():
    outcome = {"outcome_kind": "tool_call", "tool_id": "fixture_tool", "args": {"text": "x" * 1000}}
    tool_id, preview = tool_args_preview(outcome)
    assert tool_id == "fixture_tool" and len(preview) == TOOL_ARGS_PREVIEW_CHARS and preview.endswith("…")


def test_memory_and_skill_previews_are_safe_and_builtin_results_have_chars():
    """F14 (sửa đổi 12/10/2026): `memory` ghi lệnh + đường dẫn (nội dung chỉ còn số ký tự), `skill_load` bỏ field trống;
    kết quả built-in trả chữ trong `limitations` (không evidence) vẫn có số ký tự."""
    memory = {"outcome_kind": "tool_request", "tool": "memory", "memory_query": {
        "command": "str_replace", "path": "/memories/user/MEMORY.md", "old_str": "bí mật", "new_str": "mới hơn",
        "file_text": None, "view_range": None}}
    tool_id, preview = tool_args_preview(memory)
    assert tool_id == "memory" and json.loads(preview) == {
        "command": "str_replace", "path": "/memories/user/MEMORY.md", "old_str_chars": 6, "new_str_chars": 7}
    assert "bí mật" not in preview
    skill = {"outcome_kind": "tool_request", "tool": "skill_load", "skill_query": {"skill_id": "lap-ke-hoach", "path": None}}
    assert json.loads(tool_args_preview(skill)[1]) == {"skill_id": "lap-ke-hoach"}
    builtin = {"tool_id": "skill_load", "call_id": "c", "status": "ok", "evidence": [], "limitations": ["abc", "de"]}
    assert tool_result_facts(builtin) == ("ok", None, None, 5)


def test_tool_result_facts_flags_quality_without_keeping_content():
    def result(excerpt, status="ok"):
        return {"tool_id": "t", "call_id": "c", "status": status,
                "evidence": [{"excerpt": excerpt}] if excerpt is not None else []}

    ok = result('{"status": "OK", "quality_flag": "ok", "rows": [1, 2]}')
    assert tool_result_facts(ok) == ("ok", "ok", "OK", len(ok["evidence"][0]["excerpt"]))
    assert tool_result_facts(result('{"status": "PARTIAL", "quality_flag": "stale"}'))[:3] == (
        "warning", "stale", "PARTIAL")
    assert tool_result_facts(result(None, "error"))[0] == "error"
    assert tool_result_facts({"status": "denied"}) == ("denied", None, None, None)
    assert tool_result_facts({"status": "no_data", "metric_id": "m"})[0] == "warning"
    assert tool_result_facts(None)[0] == "error"


def test_step_outcome_vocabulary():
    assert step_outcome({"outcome_kind": "tool_request"}) == "tool_call"
    assert step_outcome({"outcome_kind": "open_debate"}) == "delegate"
    assert step_outcome({"outcome_kind": "human_request", "wait_reason": "input"}) == "ask"
    assert step_outcome({"outcome_kind": "human_request", "wait_reason": "approval"}) == "effect"
    assert step_outcome({"outcome_kind": "step_approval"}) == "ask"
    assert step_outcome({"outcome_kind": "plan_proposal"}) == "ask"  # Spec 042
    assert step_outcome({"outcome_kind": "debate_summary"}) == "final"
    assert step_outcome({"outcome_kind": "failure"}) == "failed" == step_outcome(None)
    assert first_code_line("\n\nimport pandas as pd\nprint(1)") == "import pandas as pd"


# --- OpenAI port: tham số reasoning, delta stream, bản đầy đủ, model không hỗ trợ ---


class Event:
    def __init__(self, type_: str, delta: str = "", summary_index: int = 0):
        self.type = type_
        self.delta = delta
        self.summary_index = summary_index


class Part:
    def __init__(self, text):
        self.type = "summary_text"
        self.text = text


class ReasoningItem:
    type = "reasoning"

    def __init__(self, *texts):
        self.summary = [Part(text) for text in texts]


class ReasoningResponses:
    """Client giả: stream phát delta tóm tắt suy nghĩ (2 đoạn) rồi output JSON; lỗi 400 khi `reject_reasoning`."""

    def __init__(self, parsed, *, reject_reasoning: bool = False):
        self.parsed = parsed
        self.reject_reasoning = reject_reasoning
        self.stream_calls: list[dict] = []
        self.parse_calls: list[dict] = []

    def _response(self):
        return type("Response", (), {"output_parsed": self.parsed, "usage": None,
                                     "output": [ReasoningItem("Đoạn một.", "Đoạn hai.")]})()

    def _reject(self, kwargs):
        if self.reject_reasoning and "reasoning" in kwargs:
            response = httpx.Response(400, request=httpx.Request("POST", "https://api.invalid/v1/responses"))
            raise BadRequestError("Unsupported parameter: 'reasoning.summary' is not supported with this model.",
                                  response=response, body=None)

    def parse(self, **kwargs):
        self.parse_calls.append(dict(kwargs))
        self._reject(kwargs)
        return self._response()

    def stream(self, **kwargs):
        self.stream_calls.append(dict(kwargs))
        self._reject(kwargs)
        owner = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                yield Event("response.reasoning_summary_part.added", summary_index=0)
                yield Event("response.reasoning_summary_text.delta", "Đoạn ")
                yield Event("response.reasoning_summary_text.delta", "một.")
                yield Event("response.reasoning_summary_part.added", summary_index=1)
                yield Event("response.reasoning_summary_text.delta", "Đoạn hai.")
                yield Event("response.output_text.delta", owner.parsed.model_dump_json())

            def get_final_response(self):
                return owner._response()

        return Stream()


def port(registry, responses, **kwargs):  # noqa: F811
    return OpenAIModelPort(type("Client", (), {"responses": responses})(), registry, max_output_tokens=1000,
                           request_timeout_seconds=30, **kwargs)


def test_openai_port_requests_reasoning_summary_and_streams_it_to_capture(registry):  # noqa: F811
    responses = ReasoningResponses(decision(summary="xong"))
    capture = ReasoningCapture(max_chars=1000, publish=(delta := RecordingDeltaSink()))
    from harness.runtime.activity import reasoning_sink
    with reasoning_sink(capture):
        outcome = port(registry, responses, reasoning_summary="auto").decide(CONTEXT)
    assert outcome.outcome_kind == "final" and outcome.summary == "xong"
    assert responses.stream_calls[0]["reasoning"] == {"summary": "auto"} and responses.parse_calls == []
    assert "".join(delta.emitted) == "Đoạn một.\n\nĐoạn hai."
    assert capture.summary() == "Đoạn một.\n\nĐoạn hai."
    # Tóm tắt không đi vào outcome.
    assert "Đoạn" not in outcome.model_dump_json()


def test_openai_port_without_capture_or_mode_sends_no_reasoning(registry):  # noqa: F811
    responses = ReasoningResponses(decision())
    port(registry, responses, reasoning_summary="detailed").decide(CONTEXT)  # không có capture
    from harness.runtime.activity import reasoning_sink
    with reasoning_sink(ReasoningCapture(max_chars=100)):
        port(registry, responses).decide(CONTEXT)  # mode off (không truyền)
    # Spec 125 §2: lượt nào cũng stream; không xin tóm tắt thì request không có `reasoning`.
    assert responses.parse_calls == [] and len(responses.stream_calls) == 2
    assert all("reasoning" not in call for call in responses.stream_calls)


def test_openai_port_skips_reasoning_when_model_rejects_it_and_remembers(registry):  # noqa: F811
    responses = ReasoningResponses(decision(summary="vẫn chạy"), reject_reasoning=True)
    model_port = port(registry, responses, reasoning_summary="auto")
    from harness.runtime.activity import reasoning_sink
    with reasoning_sink(capture := ReasoningCapture(max_chars=100)):
        outcome = model_port.decide(CONTEXT)
    assert outcome.summary == "vẫn chạy" and capture.summary() is None
    assert "reasoning" in responses.stream_calls[0] and "reasoning" not in responses.stream_calls[1]
    with reasoning_sink(ReasoningCapture(max_chars=100)):
        model_port.decide(CONTEXT)
    assert "reasoning" not in responses.stream_calls[2] and len(responses.stream_calls) == 3
    assert responses.parse_calls == []


def test_reasoning_summary_text_reads_reasoning_items_only():
    response = type("R", (), {"output": [ReasoningItem("A", " "), type("M", (), {"type": "message"})(),
                                         ReasoningItem("B")]})()
    assert reasoning_summary_text(response) == "A\n\nB"
    assert reasoning_summary_text(object()) == ""


# --- Model scripted (E2E): tóm tắt suy nghĩ giả ---


def test_scripted_model_emits_fake_reasoning_summary_only_into_open_capture():
    from harness.runtime.activity import reasoning_sink
    port_ = ScriptedModelPort(ModelScript(rules=[{
        "agent": "coord", "reasoning_summary": "FIXTURE nghĩ hai bước",
        "outcome": {"outcome_kind": "final", "summary": "xong"}}]), registry=None)
    context = ModelContext(run_id="run-1", agent_id="coord", phase="act", objective="FIXTURE", scope_ref="s")
    with reasoning_sink(capture := ReasoningCapture(max_chars=100, publish=(delta := RecordingDeltaSink()))):
        assert port_.decide(context).summary == "xong"
    assert delta.emitted == ["FIXTURE ", "nghĩ ", "hai ", "bước"] and capture.summary() == "FIXTURE nghĩ hai bước"
    assert port_.decide(context).summary == "xong"  # không có capture: không phát gì, không lỗi


# --- Cấu hình (ADR 007) ---


def test_reasoning_summary_config_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("CAI_REASONING_SUMMARY", raising=False)
    monkeypatch.delenv("CAI_REASONING_SUMMARY_MAX_CHARS", raising=False)
    for env, expected in (("local", "auto"), ("demo", "auto"), ("test", "auto"), ("production", "off")):
        monkeypatch.setenv("CAI_ENV", env)
        assert reasoning_summary_mode() == expected
    monkeypatch.setenv("CAI_REASONING_SUMMARY", "Detailed")
    assert reasoning_summary_mode() == "detailed"
    monkeypatch.setenv("CAI_REASONING_SUMMARY", "verbose")
    with pytest.raises(ConfigurationError, match="CAI_REASONING_SUMMARY"):
        reasoning_summary_mode()
    assert reasoning_summary_max_chars() == 8000
    monkeypatch.setenv("CAI_REASONING_SUMMARY_MAX_CHARS", "120")
    assert reasoning_summary_max_chars() == 120
    for bad in ("0", "-1", "abc", "50001"):
        monkeypatch.setenv("CAI_REASONING_SUMMARY_MAX_CHARS", bad)
        with pytest.raises(ConfigurationError, match="CAI_REASONING_SUMMARY_MAX_CHARS"):
            reasoning_summary_max_chars()


# --- Contract: event bền và frame tạm ---


def test_activity_events_have_wire_models_and_conversation_access():
    for name in ACTIVITY_EVENTS:
        assert name in EVENT_MODELS
        assert EVENT_ACCESS[name].audience_kind == "conversation" and EVENT_ACCESS[name].action is None
    assert "run.reasoning_delta" in EPHEMERAL_FRAME_MODELS


def test_wire_event_keeps_only_contract_fields():
    row = {"event_id": "evt1", "schema_version": "1", "aggregate_type": "run_step", "aggregate_id": "run-1:step:1",
           "aggregate_version": 2, "event_type": "run.step_finished", "created_at": datetime(2026, 9, 29, tzinfo=UTC),
           "correlation_id": "run-1", "causation_id": None,
           "payload": {"step_id": "run-1:step:1", "root_run_id": "run-1", "run_id": "run-1", "agent_id": "a",
                       "step_no": 1, "outcome_kind": "final", "duration_ms": 12, "reasoning_summary_ref": "run-1:step:1",
                       "reasoning_summary": "không được ra wire"}}
    event, reason = build_wire_event(row)
    assert reason is None and "reasoning_summary" not in event["payload"]
    assert event["payload"]["reasoning_summary_ref"] == "run-1:step:1"


def test_reasoning_delta_frame_parses_and_drops_org():
    good = {"org_id": "o", "conversation_id": "c", "run_id": "r", "stream_id": "s", "seq": 0, "delta": "nghĩ",
            "done": False, "frame": "run.reasoning_delta", "root_run_id": "root", "step_no": 2}
    assert parse_delta(json.dumps(good)) == good
    frame = delta_frame(good)
    assert frame.startswith("event: run.reasoning_delta\n") and "id:" not in frame and '"org_id"' not in frame
    assert '"step_no":2' in frame and '"root_run_id":"root"' in frame
    for bad in ({**good, "step_no": 0}, {**good, "step_no": True}, {**good, "root_run_id": ""},
                {**good, "frame": "khac"}):
        assert parse_delta(json.dumps(bad)) is None
    plain = {key: value for key, value in good.items() if key not in {"frame", "root_run_id", "step_no"}}
    assert delta_frame(plain).startswith("event: message.delta\n")
