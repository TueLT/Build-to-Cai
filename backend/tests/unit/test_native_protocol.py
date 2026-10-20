"""Function calling gốc (Spec 043): danh mục function theo agent/bước, schema strict, đổi lời gọi ↔ outcome nội bộ (cùng
outcome với protocol decision), luật một response (song song / điều khiển đứng một mình), ghép `function_call_output`
theo `call_id` trong input chỉ nối thêm (Spec 046), graph chạy từng lời gọi qua gate, sandbox gắn suốt run, pin protocol
theo run, model scripted.

Không gọi OpenAI: client giả `tests.sandbox_support`; dữ liệu FIXTURE tổng hợp.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from harness.runtime.transcript import check_transcript, transcript_capture

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from agents.snapshot import RuntimeSnapshot, TemplatePin
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime import native_protocol as native
from harness.runtime.answer_stream import answer_sink
from harness.runtime.openai_model import OpenAIModelPort, _Decision, _to_outcome
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.types import (
    MAX_PARALLEL_TOOL_CALLS, MODEL_OUTPUT_INVALID, OUTCOME_ADAPTER, DebateOption, DelegateOption, EffectOption,
    Evidence, FailureOutcome, FinalOutcome, MetricsResult, MetricWindow, ModelContext, NativeCallRecord, PlanningOption,
    Report, SourceRef, ToolBatchOutcome, ToolCallOutcome, ToolCallResult, ToolOption, ToolRequestOutcome,
)
from observability.tracing import _model_inputs, _model_outputs
from runtime_config import ConfigurationError, model_protocol
from template.loader import template_digest
from tests.template_fixtures import load_template_dir
from template.runtime import TemplateAgentRegistry
from tests.sandbox_support import FakeOpenAI, container_of, function_call, native_context, native_response
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
ORCH, ANALYST = "sample-orchestrator", "stock-analyst"
TOOL = "fixture_lookup"
TOOL_SCHEMA = {"type": "object", "properties": {
    "view": {"type": "string", "enum": ["a", "b"], "description": "FIXTURE view"},
    "limit": {"type": "integer", "minimum": 1, "maxLength": 3},
    "filters": {"type": "object", "properties": {"kho": {"type": "string"}}}},
    "required": ["view"]}
METRIC_ARGS = {"metric_id": "don-xuat-tre", "window_start": "2026-09-08", "window_end": "2026-09-10",
               "dimensions": [{"name": "kho", "values": ["kho-a"]}], "baseline_ref": None}
REPORT = {"observations": [{"statement": "FIXTURE 3 đơn trễ", "claim_type": "metric", "source_refs": ["src-1"],
                            "metric_id": "don-xuat-tre", "formula_ref": None}],
          "hypotheses": [{"statement": "FIXTURE giả thuyết", "basis": "b", "needs_verification": "n",
                          "source_refs": []}],
          "limitations": ["FIXTURE hạn chế"], "recommended_action": None, "source_refs": ["src-1"]}
PROPOSAL = {"action": "notify", "recipient_ref": "user-1", "payload": {
    "title": "FIXTURE", "summary": "FIXTURE tóm tắt", "observations": REPORT["observations"], "hypotheses": [],
    "limitations": [], "requested_followup": "", "source_refs": ["src-1"],
    "fields": [{"name": "muc_do", "value": "cao"}, {"name": "so_luong", "value": 3}]}}


def full_context(phase="act", **changes) -> ModelContext:
    """Context có mọi loại hành động: giao việc, effect, tranh luận, tool connector."""
    base = dict(
        run_id="run-1", agent_id=ORCH, phase=phase, objective="FIXTURE", scope_ref="s",
        delegates=[DelegateOption(agent_id="child-agent", display_name="Child")],
        effects=[EffectOption(effect_type="notify", recipient_role="r", payload_schema={})],
        debate_option=DebateOption(participants=["a", "b"], max_rounds=2, stop="max_rounds", judge="requester"),
        tools=[ToolOption(tool_id=TOOL, description="FIXTURE tra cứu", input_schema=TOOL_SCHEMA, risk_tier="R")],
        planning=PlanningOption(revisions_left=3),
    )
    return ModelContext(**{**base, **changes})


BOUND = {"metrics_query", "knowledge_search", "knowledge_read", "files_read"}


def catalog(context=None, bound=BOUND, models=None):
    return native.build_catalog(context or full_context(), bound, models)


def call(name, args, call_id="call_1"):
    return native.FunctionCall(name=name, arguments=json.dumps(args, ensure_ascii=False), call_id=call_id)


# --- Danh mục theo agent và bước ---


def test_catalog_has_only_bound_builtins_connector_tools_and_available_controls():
    bare = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    names = [item.name for item in native.build_catalog(bare, {"metrics_query"}).functions]
    assert names == ["metrics_query", "ask_requester", "request_step_approval", "report_missing_tool", "final_answer",
                     "report_failure"]  # không delegate/effect/tranh luận khi context không có
    full = [item.name for item in catalog().functions]
    assert full[:5] == ["metrics_query", "knowledge_search", "knowledge_read", "files_read", TOOL]
    assert {"delegate", "propose_effect", "open_debate", "assess_debate", "summarize_debate", "plan_update"} <= set(full)
    assert len(full) < 20  # hướng dẫn OpenAI: < 20 function mỗi lượt


def test_phase_limits_allowed_functions_without_changing_the_tool_list():
    cat = catalog()
    act = cat.tool_choice(full_context(), [])
    assert act["tool_choice"] == {"type": "allowed_tools", "mode": "required", "tools": [
        {"type": "function", "name": name} for name in cat.allowed(full_context())]}
    assert "assess_debate" not in cat.allowed(full_context()) and act["parallel_tool_calls"] is True
    final = cat.tool_choice(full_context("finalize"), [])
    assert final["tool_choice"] == {"type": "function", "name": "final_answer"}
    # `tools` và `parallel_tool_calls` thuộc khóa prompt cache: giữ nguyên mọi bước (Spec 046).
    assert final["parallel_tool_calls"] is True and final["tools"] == act["tools"]
    assess = cat.tool_choice(full_context("debate_assess"), [])
    assert assess["tool_choice"] == {"type": "function", "name": "assess_debate"}
    opened = full_context(debate_option=None, debate=None)
    assert "open_debate" not in [item.name for item in catalog(opened).functions]
    plain = native.build_catalog(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"),
                                 set())
    assert plain.tool_choice(plain_context := ModelContext(run_id="r", agent_id="a", phase="act", objective="o",
                                                           scope_ref="s"), [])["tool_choice"] == "required"
    assert plain.allowed(plain_context) == [item.name for item in plain.functions]


def test_connector_name_collision_gets_prefix():
    context = full_context(tools=[ToolOption(tool_id="final_answer", description="d", input_schema=TOOL_SCHEMA,
                                             risk_tier="R")])
    names = [item.name for item in catalog(context).functions]
    assert "tool_final_answer" in names and names.count("final_answer") == 1
    batch = catalog(context).parse([call("tool_final_answer", {"view": "a", "limit": None, "filters": None})],
                                   context)
    assert batch["calls"][0] == {"outcome_kind": "tool_call", "tool_id": "final_answer", "args": {"view": "a"}}


# --- Schema strict ---


def test_input_schema_is_strictified_optional_fields_become_nullable():
    schema = native.strict_schema(TOOL_SCHEMA)
    assert schema["required"] == ["view", "limit", "filters"] and schema["additionalProperties"] is False
    assert schema["properties"]["view"]["type"] == "string"
    assert schema["properties"]["limit"] == {"type": ["integer", "null"], "minimum": 1}  # maxLength bỏ
    nested = schema["properties"]["filters"]
    assert nested["type"] == ["object", "null"] and nested["additionalProperties"] is False
    assert nested["properties"]["kho"]["type"] == ["string", "null"]
    args = {"view": "a", "limit": None, "filters": {"kho": None}}
    assert native.strip_optional_nulls(args, TOOL_SCHEMA) == {"view": "a", "filters": {}}


@pytest.mark.parametrize("schema", [
    {"type": "object", "properties": {"q": {"type": "object"}}},  # object tự do
    {"type": "object", "properties": {"q": {"type": "object", "additionalProperties": {"type": "string"}}}},
    {"type": "object", "properties": {"q": {"allOf": [{"type": "string"}, {"minLength": 1}]}}},
    {"type": "object", "properties": {"q": {"type": ["string", "number"]}}},
    {"type": "object", "patternProperties": {"^x": {"type": "string"}}},
])
def test_unstrictable_schema_falls_back_to_strict_false_for_that_tool_only(schema):
    with pytest.raises(native.NotStrict):
        native.strict_schema(schema)
    context = full_context(tools=[ToolOption(tool_id="loose", description="d", input_schema=schema, risk_tier="R"),
                                  ToolOption(tool_id=TOOL, description="d", input_schema=TOOL_SCHEMA, risk_tier="R")])
    by_name = catalog(context).by_name
    assert by_name["loose"].strict is False and by_name["loose"].parameters == schema
    assert by_name[TOOL].strict is True and by_name["final_answer"].strict is True


def test_platform_functions_are_strict_and_hide_the_decision_envelope():
    tools = catalog().tools()
    assert all(tool["strict"] for tool in tools)
    text = json.dumps(tools, ensure_ascii=False)
    assert "outcome_kind" not in text and "tool_args_json" not in text and "allowed_scope_ref" not in text


# --- Đổi lời gọi ↔ outcome: cùng outcome với protocol decision ---


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary=None)
    return _Decision.model_validate({**body, **overrides})


ASSIGNMENT = {"delegation_key": "k1", "target_agent_id": "child-agent", "objective": "FIXTURE việc",
              "input_refs": ["file:f1"], "plan_step_id": None}
PLAN_STEPS = [{"step_id": "s1", "title": "FIXTURE đọc", "agent_ref": None, "expected_output": "số liệu"},
              {"step_id": "s2", "title": "FIXTURE giao", "agent_ref": "child-agent", "expected_output": "báo cáo"}]
TABLE = [
    ("act", dict(outcome_kind="tool_request", tool="metrics_query", metric_query=METRIC_ARGS),
     "metrics_query", METRIC_ARGS),
    ("act", dict(outcome_kind="tool_request", tool="knowledge_search",
                 knowledge_query={"query": "FIXTURE", "corpus_refs": ["c1"], "filter_refs": []}),
     "knowledge_search", {"query": "FIXTURE", "corpus_refs": ["c1"], "filter_refs": []}),
    # Spec 053 / Spec 063 §2: đọc section corpus outline — section_refs từ mục lục.
    ("act", dict(outcome_kind="tool_request", tool="knowledge_read",
                 knowledge_query={"query": "", "corpus_refs": [], "filter_refs": [], "section_refs": ["c1#2"]}),
     "knowledge_read", {"section_refs": ["c1#2"]}),
    # Spec 063 §2: `files_read` thay `read_file` (file đính kèm) và op read của `conversation_files`.
    ("act", dict(outcome_kind="tool_request", tool="files_read",
                 conversation_files_query={"op": "read", "file_id": "f1", "limit": 200}),
     "files_read", {"file_id": "f1", "name": None, "offset": None, "limit": 200}),
    ("act", dict(outcome_kind="tool_call", tool_id=TOOL, tool_args_json=json.dumps({"view": "b", "limit": 5})),
     TOOL, {"view": "b", "limit": 5, "filters": None}),
    ("act", dict(outcome_kind="delegate", delegations=[{**ASSIGNMENT, "allowed_scope_ref": "x"}]),
     "delegate", {"assignments": [ASSIGNMENT]}),
    ("synthesize", dict(outcome_kind="human_request", wait_reason="input", summary="FIXTURE chọn ai?"),
     "ask_requester", {"question": "FIXTURE chọn ai?"}),
    ("act", dict(outcome_kind="human_request", wait_reason="approval", proposal=PROPOSAL, report=REPORT),
     "propose_effect", {"proposal": PROPOSAL, "report": REPORT}),
    ("act", dict(outcome_kind="step_approval", step_description="FIXTURE bước", approval_reason="FIXTURE lý do",
                 step_action="delegate", delegations=[{**ASSIGNMENT, "allowed_scope_ref": "x"}]),
     "request_step_approval", {"description": "FIXTURE bước", "reason": "FIXTURE lý do",
                               "delegate": {"assignments": [ASSIGNMENT]}}),
    ("step_decided", dict(outcome_kind="step_approval", step_description="FIXTURE", approval_reason="FIXTURE"),
     "request_step_approval", {"description": "FIXTURE", "reason": "FIXTURE", "delegate": None}),
    ("act", dict(outcome_kind="plan_proposal", plan_title="FIXTURE kế hoạch", plan_scope="FIXTURE phạm vi",
                 plan_steps=PLAN_STEPS, plan_assumptions=["a"], plan_open_questions=[]),
     "plan_update", {"title": "FIXTURE kế hoạch", "scope": "FIXTURE phạm vi", "steps": PLAN_STEPS,
                      "assumptions": ["a"], "open_questions": []}),
    ("act", dict(outcome_kind="final", summary="FIXTURE xong", report=REPORT),
     "final_answer", {"summary": "FIXTURE xong", "report": REPORT}),
    ("finalize", dict(outcome_kind="final", summary="FIXTURE một phần", report=None),
     "final_answer", {"summary": "FIXTURE một phần", "report": None}),
    ("act", dict(outcome_kind="failure", failure_code=None, failure_message="impossible_request: FIXTURE mâu thuẫn"),
     "report_failure", {"category": "impossible_request", "blocker": "FIXTURE mâu thuẫn"}),
    ("act", dict(outcome_kind="open_debate", debate_question="FIXTURE?"), "open_debate", {"question": "FIXTURE?"}),
    ("debate_assess", dict(outcome_kind="debate_assessment", consensus=True, agreed_points=["x"], open_points=[]),
     "assess_debate", {"consensus": True, "agreed_points": ["x"], "open_points": []}),
    ("debate_summarize", dict(outcome_kind="debate_summary", agreed_points=["x"], disputed_points=[
        {"point": "p", "positions": [{"participant_id": "a", "position": "pa", "source_refs": ["src-1"]}]}],
        recommendation="r", conclusion=None, debate_limitations=["l"]),
     "summarize_debate", {"agreed_points": ["x"], "disputed_points": [
         {"point": "p", "positions": [{"participant_id": "a", "position": "pa", "source_refs": ["src-1"]}]}],
         "recommendation": "r", "conclusion": None, "limitations": ["l"]}),
]


def normalized(outcome):
    data = outcome.model_dump(mode="json")
    if data["outcome_kind"] == "tool_batch":
        (data,) = data["calls"]
    for item in [*data.get("assignments", []), *((data.get("action") or {}).get("assignments", []))]:
        item["allowed_scope_ref"] = "*"  # scope con do Coordination dẫn xuất, không theo model
    return data


@pytest.mark.parametrize("phase,decided,name,args", TABLE, ids=[row[2] + ":" + row[0] for row in TABLE])
def test_native_call_maps_to_the_same_outcome_as_decision(phase, decided, name, args):
    context = full_context(phase)
    expected = OUTCOME_ADAPTER.validate_python(_to_outcome(decision(**decided)))
    cat = catalog(context)
    got = OUTCOME_ADAPTER.validate_python(cat.parse([call(name, args)], context))
    assert normalized(got) == normalized(expected)
    # Đổi ngược (dựng function_call lượt trước, kịch bản test) rồi đọc lại: cùng outcome.
    pairs = cat.calls_for(expected.model_dump(mode="json"))
    again = cat.parse([call(n, a, f"c{i}") for i, (n, a) in enumerate(pairs)], context)
    assert normalized(OUTCOME_ADAPTER.validate_python(again)) == normalized(expected)


def test_missing_tool_answers_with_the_gap_instead_of_waiting():
    """Spec 094 §1: agent thiếu tool/nguồn trả lời ngay (outcome `final`), không còn `request_access` chờ quyền."""
    context = full_context()
    cat = catalog(context)
    assert "request_access" not in cat.by_name and "report_missing_tool" in cat.allowed(context)
    args = {"missing": "  đọc thư mục   Drive ", "summary": "FIXTURE đã tổng hợp số liệu; chưa đọc được thư mục Drive."}
    outcome = OUTCOME_ADAPTER.validate_python(cat.parse([call("report_missing_tool", args)], context))
    assert outcome == FinalOutcome(summary=args["summary"], report=Report(
        limitations=["Agent chưa có: đọc thư mục Drive"], missing_capability="đọc thư mục Drive"))
    dumped = outcome.model_dump(mode="json")
    assert cat.calls_for(dumped) == [("report_missing_tool", {"missing": "đọc thư mục Drive",
                                                              "summary": args["summary"]})]
    # Câu trả lời thường không mang field (bỏ qua khi null) và vẫn là final_answer.
    plain = FinalOutcome(summary="FIXTURE", report=Report(limitations=["FIXTURE"])).model_dump(mode="json")
    assert "missing_capability" not in plain["report"] and cat.calls_for(plain)[0][0] == "final_answer"
    for bad in ({**args, "missing": "   "}, {**args, "missing": "x" * 161}):
        with pytest.raises(native.NativeOutputError):
            cat.parse([call("report_missing_tool", bad)], context)
    # Chỉ dẫn native không còn nhắc request_access; report_missing_tool không có ở lượt cuối (finalize).
    assert "request_access" not in native.native_rules(context) and "report_missing_tool" in native.native_rules(context)
    assert "report_missing_tool" not in cat.allowed(full_context("finalize"))


def test_missing_tool_run_succeeds_with_the_gap_in_its_report():
    """Spec 094 AC1: run kết thúc `succeeded` (không chờ `access`), report mang limitation và `missing_capability`."""
    model = scripted([{"agent": "FIXTURE_agent", "calls": [{"name": "report_missing_tool", "arguments": {
        "missing": "đọc thư mục Drive", "summary": "FIXTURE chưa đọc được thư mục Drive."}}]}])
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), max_model_steps=5)
    config = thread_config("run-1", 40)
    graph.invoke({"run_id": "run-1", "agent_id": "FIXTURE_agent", "objective": "FIXTURE", "scope_ref": "s",
                  "is_root": True}, config)
    state = graph.get_state(config)
    values = state.values
    assert not state.next and values["status"] == "succeeded" and not values.get("wait_reason")
    assert values["result"]["summary"] == "FIXTURE chưa đọc được thư mục Drive."
    assert values["result"]["report"]["missing_capability"] == "đọc thư mục Drive"
    assert values["result"]["report"]["limitations"] == ["Agent chưa có: đọc thư mục Drive"]


# Spec 055 §5: trao đổi con ↔ cha chỉ có ở protocol native (envelope `_Decision` không đổi).
NATIVE_ONLY_KINDS = {"ask_parent", "answer_child", "task_join"}  # Spec 062 §5: task_join chỉ có ở protocol native
# Spec 066 §3: lượt chỉ dẫn lúc chờ con (`task_message`, `keep_waiting`) chỉ có ở protocol native.
NATIVE_ONLY_KINDS |= {"task_message", "keep_waiting"}


def test_every_outcome_kind_has_a_function():
    kinds = {native._kind_of(model) for model in native.outcome_models()} - {"tool_batch"}
    covered ={OUTCOME_ADAPTER.validate_python(_to_outcome(decision(**decided))).outcome_kind
               for _, decided, _, _ in TABLE}
    assert kinds - NATIVE_ONLY_KINDS == covered
    functions = catalog(full_context(can_ask_parent=True, can_join_task=True)).functions
    for kind in kinds - {"tool_request", "tool_call", "task_message"}:
        assert any(item.control and item.outcome_kind == kind for item in functions), kind
    # Spec 066 §3: task_message không "đứng một mình" (nhiều lời gọi gộp lại).
    assert any(not item.control and item.outcome_kind == "task_message" for item in functions)


def test_join_task_function_only_in_root_runs_and_only_called_with_running_tasks():
    """Spec 062 §5: `task_join` có trong danh mục của run gốc hội thoại (ổn định cả run — prompt cache), chỉ gọi được ở
    lượt có `running_tasks`; chỉ dẫn nhắc running_tasks chỉ khi agent dùng được task_join."""
    assert "task_join" not in [item.name for item in catalog().functions]
    first = full_context(can_join_task=True, running_tasks=["#2 · Lập lịch ca sáng · đang làm"])
    later = full_context(can_join_task=True)
    cat = catalog(first)
    assert "task_join" in [item.name for item in cat.functions]
    assert "task_join" in cat.allowed(first) and "task_join" not in cat.allowed(later)
    assert cat.tool_choice(first, [])["tools"] == catalog(later).tool_choice(later, [])["tools"]
    assert cat.parse([call("task_join", {"task_number": 2})], first) == {"outcome_kind": "task_join", "task_number": 2}
    assert "running_tasks" in native.native_rules(first) and "running_tasks" not in native.native_rules(full_context())


def test_child_parent_dialogue_functions():
    """Spec 055 §5: `ask_parent` chỉ có ở run con; `answer_child` chỉ gọi được trong lượt trả lời, cùng `ask_requester`;
    danh sách tool không đổi giữa các bước (prompt cache)."""
    root = [item.name for item in catalog().functions]
    assert "ask_parent" not in root and "answer_child" in root  # agent có delegates nhận được câu hỏi
    child = full_context(can_ask_parent=True, delegates=[])
    names = [item.name for item in catalog(child).functions]
    assert "ask_parent" in names and "answer_child" not in names
    assert "ask_parent" in catalog(child).allowed(child)
    turn = full_context("answer_child")
    cat = catalog(turn)
    assert cat.allowed(turn) == ["ask_requester", "answer_child"]
    assert cat.tool_choice(turn, [])["tools"] == cat.tool_choice(full_context(), [])["tools"]
    assert "answer_child" not in cat.allowed(full_context())
    assert cat.parse([call("answer_child", {"assignment_id": "asg-1", "answer": "Chỉ kho-a"})], turn) == {
        "outcome_kind": "answer_child", "assignment_id": "asg-1", "answer": "Chỉ kho-a"}
    asked = catalog(child).parse([call("ask_parent", {"question": "Kho nào?"})], child)
    assert OUTCOME_ADAPTER.validate_python(asked).outcome_kind == "ask_parent"
    with pytest.raises(native.NativeOutputError):
        cat.parse([call("delegate", {"assignments": [ASSIGNMENT]})], turn)  # không giao việc mới trong lượt trả lời
    assert "ask_parent" in native.native_rules(child) and "ask_parent" not in native.native_rules(full_context())


class _ReviewItem(BaseModel):
    item_id: str
    note: str | None = None


class FixtureReviewOutcome(BaseModel):
    """FIXTURE: đề xuất rà soát để requester duyệt."""

    outcome_kind: Literal["fixture_review"] = "fixture_review"
    title: str
    items: list[_ReviewItem]
    tags: list[str] = []


def test_new_outcome_kind_appears_as_function_automatically():
    models = [*native.outcome_models(), FixtureReviewOutcome]
    cat = catalog(models=models)
    review = cat.by_name["fixture_review"]  # không có trong FUNCTION_NAMES: tên = outcome_kind
    assert review.control and review.strict and review.outcome_kind == "fixture_review"
    assert "outcome_kind" not in review.parameters["properties"]
    assert set(review.parameters["required"]) == {"title", "items", "tags"}
    assert review.description.startswith("FIXTURE: đề xuất rà soát")
    args = {"title": "T", "tags": [], "items": [{"item_id": "1", "note": None}]}
    outcome = cat.parse([call("fixture_review", args)], full_context())
    assert outcome == {**args, "outcome_kind": "fixture_review"}
    assert cat.calls_for(outcome) == [("fixture_review", args)]
    with pytest.raises(native.NativeOutputError):  # điều khiển: phải đứng một mình
        cat.parse([call("fixture_review", args), call("metrics_query", METRIC_ARGS, "c2")], full_context())
    # Spec 042: `plan_proposal` có function đăng ký riêng (`plan_update`), chỉ khi agent bind tool `plan_update` (Spec 062).
    assert "plan_update" in catalog().by_name
    assert "plan_update" not in catalog(full_context(planning=None)).by_name


# --- Luật một response ---


def test_parallel_tool_calls_become_one_batch_with_call_refs():
    context = full_context()
    batch = catalog(context).parse([call("metrics_query", METRIC_ARGS, "c1"),
                                    call(TOOL, {"view": "a", "limit": None, "filters": None}, "c2")], context)
    parsed = OUTCOME_ADAPTER.validate_python(batch)
    assert isinstance(parsed, ToolBatchOutcome) and parsed.call_refs == ["c1", "c2"]
    assert isinstance(parsed.calls[0], ToolRequestOutcome) and parsed.calls[1].args == {"view": "a"}


@pytest.mark.parametrize("calls,message", [
    ([], "không có lời gọi function"),
    ([("final_answer", {"summary": "x", "report": None}), ("metrics_query", METRIC_ARGS)], "DUY NHẤT"),
    ([("ask_requester", {"question": "?"}), ("final_answer", {"summary": "x", "report": None})], "DUY NHẤT"),
    ([("khong_co", {})], "không có hoặc không được gọi"),
    ([("assess_debate", {"consensus": True, "agreed_points": [], "open_points": []})], "không được gọi ở bước act"),
    ([("metrics_query", METRIC_ARGS)] * (MAX_PARALLEL_TOOL_CALLS + 1), f"Tối đa {MAX_PARALLEL_TOOL_CALLS}"),
    ([("report_failure", {"category": "capability_missing", "blocker": "  "})], "trở ngại cụ thể"),
    ([("metrics_query", {"metric_id": "x"})], "metrics_query:"),
])
def test_invalid_responses_are_rejected_with_a_repair_message(calls, message):
    context = full_context()
    with pytest.raises(native.NativeOutputError, match=message):
        catalog(context).parse([call(name, args, f"c{i}") for i, (name, args) in enumerate(calls)], context)


# --- Port OpenAI protocol native ---


@pytest.fixture
def registry():
    template = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


def port(registry, client, **kwargs):
    return OpenAIModelPort(client, registry, max_output_tokens=1000, request_timeout_seconds=30, protocol="native",
                           **kwargs)


def source(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="c", provider="fixture", locator="l", source_version="1",
                     content_hash="h", citation_ref=source_id, synthetic=True, access_ref="a")


def metrics_result(source_id: str) -> MetricsResult:
    return MetricsResult(status="ok", metric_id="don-xuat-tre", window=MetricWindow(start="2026-09-08",
                                                                                     end="2026-09-10"),
                         value=3, unit="đơn", formula_ref="f", source_refs=[source(source_id)])


def tool_result(call_id: str, source_id: str, tool_id: str = "attachment") -> ToolCallResult:
    return ToolCallResult(tool_id=tool_id, call_id=call_id, status="ok", evidence=[Evidence(
        evidence_id="e", source_ref=source(source_id), passage_locator="p", excerpt="FIXTURE nội dung",
        retrieved_at=datetime(2026, 9, 10, tzinfo=timezone.utc))])


def test_request_has_functions_not_the_decision_schema(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: native_response(
        function_call("final_answer", {"summary": "FIXTURE xong", "report": None}, "c1"))
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    outcome = port(registry, client).decide(context)
    assert outcome == FinalOutcome(summary="FIXTURE xong")
    (request,) = client.responses.calls
    assert "text_format" not in request and request["tool_choice"] == "required"
    assert request["parallel_tool_calls"] is True
    assert [tool["name"] for tool in request["tools"]][:1] == ["metrics_query"]  # chỉ built-in được bind
    assert "knowledge_search" not in [tool["name"] for tool in request["tools"]]
    assert "outcome_kind" not in request["instructions"] and "final_answer" in request["instructions"]
    assert request["input"][-1]["role"] == "developer"


def test_function_call_outputs_pair_with_call_ids_in_the_appended_input(registry):
    """Spec 046: lượt sau nối `function_call_output` đúng `call_id` ngay sau lời gọi của lượt trước; kết quả đã ghép
    không lặp ở message khác; kết quả không đến từ lời gọi (file đính kèm) là message riêng."""
    client = FakeOpenAI()
    responses = iter([native_response(function_call("metrics_query", METRIC_ARGS, "call_metric")),
                      native_response(function_call("final_answer", {"summary": "FIXTURE", "report": None}, "c9"))])
    client.responses.handler = lambda request: next(responses)
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    with transcript_capture() as published:
        port(registry, client).decide(context)
    following = context.model_copy(update={
        "transcript": published[-1], "metrics_results": [metrics_result("src-metric")],
        "tool_results": [tool_result("att-1", "file:f1")],
        "native_calls": [NativeCallRecord(call_id="call_metric", result="metrics_results:0")]})
    with transcript_capture() as published:
        port(registry, client).decide(following)
    first, second = client.responses.calls
    items = second["input"]
    assert items[: len(first["input"])] == first["input"]
    check_transcript({"entries": [{"i": item} for item in items]}, second["tools"])  # input lúc gửi: đủ cặp
    # Hành động điều khiển hợp lệ: lượt sau nhận output `handled` (kết quả thật ở message sau).
    assert published[-1]["pending"] == [{"call_id": "c9", "name": "final_answer", "handled": True}]
    added = items[len(first["input"]):]
    kinds = [item.get("type") or item["role"] for item in added]
    assert kinds == ["function_call", "function_call_output", "user", "user", "developer"]
    call_item, output_item = added[0], added[1]
    assert call_item["call_id"] == output_item["call_id"] == "call_metric" and call_item["name"] == "metrics_query"
    # Spec 050: nguồn là handle; dòng chú giải đi cùng kết quả đầu tiên chứa nguồn đó.
    output = json.loads(output_item["output"])
    (handle,) = output["source_refs"]
    assert output["sources"] == [f"{handle}: src-metric (fixture)"]
    attachment = json.loads(added[2]["content"][0]["text"])
    assert [item["call_id"] for item in attachment["tool_results"]] == ["att-1"]
    turn = json.loads(added[3]["content"][0]["text"])
    assert "metrics_results" not in turn and turn["phase"] == "act" and "native_calls" not in turn
    stable = json.loads(items[0]["content"][0]["text"])
    assert "tools" not in stable and "phase" not in stable


def test_mixed_control_and_tool_calls_is_invalid_output(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: native_response(
        function_call("metrics_query", METRIC_ARGS, "c1"),
        function_call("final_answer", {"summary": "x", "report": None}, "c2"))
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    outcome = port(registry, client).decide(context)
    assert isinstance(outcome, FailureOutcome) and outcome.code == MODEL_OUTPUT_INVALID
    assert "DUY NHẤT" in outcome.message


def test_parallel_calls_from_the_provider_become_a_batch(registry):
    client = FakeOpenAI()
    second = {**METRIC_ARGS, "dimensions": [{"name": "kho", "values": ["kho-b"]}]}
    client.responses.handler = lambda request: native_response(
        function_call("metrics_query", METRIC_ARGS, "c1"), function_call("metrics_query", second, "c2"))
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    outcome = port(registry, client).decide(context)
    assert isinstance(outcome, ToolBatchOutcome) and outcome.call_refs == ["c1", "c2"]
    assert outcome.calls[1].metric_query.dimensions == {"kho": ["kho-b"]}


class Sink:
    def __init__(self):
        self.parts = []

    def emit(self, text):
        self.parts.append(text)

    def finish(self, *, final):
        pass


def test_final_answer_summary_streams_from_function_arguments(registry):
    arguments = json.dumps({"summary": "FIXTURE trả lời", "report": None}, ensure_ascii=False)
    final = native_response(SimpleNamespace(type="function_call", name="final_answer", arguments=arguments,
                                            call_id="c1"))
    events = [SimpleNamespace(type="response.output_item.added", output_index=0,
                              item=SimpleNamespace(type="function_call", name="final_answer")),
              *(SimpleNamespace(type="response.function_call_arguments.delta", output_index=0, delta=arguments[i:i + 7])
                for i in range(0, len(arguments), 7))]

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def __iter__(self):
            return iter(events)

        def get_final_response(self):
            return final

    client = FakeOpenAI()
    client.responses.stream = lambda **request: Stream()
    sink = Sink()
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    with answer_sink(sink):
        outcome = port(registry, client).decide(context)
    assert "".join(sink.parts) == "FIXTURE trả lời" and outcome.summary == "FIXTURE trả lời"


def test_propose_plan_streams_plan_drafting_with_step_titles(registry):
    """Spec 062 §3: lời gọi plan_update bắt đầu → plan.drafting rỗng; mỗi tên bước sinh xong → danh sách bước mới."""
    arguments = json.dumps({"title": "KH mẫu", "scope": "FIXTURE", "steps": [
        {"step_id": "a", "title": "Kiểm tra xe", "agent_ref": None, "expected_output": "x"},
        {"step_id": "b", "title": "Lập lịch", "agent_ref": None, "expected_output": "y"}],
        "assumptions": [], "open_questions": []}, ensure_ascii=False)
    final = native_response(function_call("final_answer", {"summary": "x", "report": None}, "c1"))
    events = [SimpleNamespace(type="response.output_item.added", output_index=0,
                              item=SimpleNamespace(type="function_call", name="plan_update")),
              *(SimpleNamespace(type="response.function_call_arguments.delta", output_index=0, delta=arguments[i:i + 5])
                for i in range(0, len(arguments), 5))]

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def __iter__(self):
            return iter(events)

        def get_final_response(self):
            return final

    class DraftSink(Sink):
        def __init__(self):
            super().__init__()
            self.drafts = []

        def plan_drafting(self, steps):
            self.drafts.append(list(steps))

    client = FakeOpenAI()
    client.responses.stream = lambda **request: Stream()
    sink = DraftSink()
    context = ModelContext(run_id="run-1", agent_id=ANALYST, phase="act", objective="FIXTURE", scope_ref="s")
    with answer_sink(sink):
        port(registry, client).decide(context)
    assert sink.drafts == [[], ["Kiểm tra xe"], ["Kiểm tra xe", "Lập lịch"]]
    assert sink.parts == []  # đối số kế hoạch không phải chữ câu trả lời


def test_plan_tool_rules_are_neutral_usage_policy_lives_in_the_skill():
    """Spec 062 (sửa đổi 10/10/2026): core chỉ mô tả cơ chế của tool `plan_update` (lời gọi tạo thẻ bước, cách áp dụng theo
    chế độ duyệt, plan_step_id); khi nào lập kế hoạch và cách đặt tên bước nằm trong skill của Template."""
    from harness.runtime.native_protocol import _PlanArgs, _planning_rules
    from harness.runtime.openai_model import _PlanStepDecision, _planning_block

    for rules in (_planning_rules(full_context()), _planning_block(full_context())):
        assert "thẻ bước" in rules and "plan_step_id" in rules and "chờ requester duyệt" in rules
        for policy in ("~50 ký tự", "động từ", "PHẢI", "platform chặn", "Câu hỏi đơn giản", "nhiều agent"):
            assert policy not in rules
    auto = full_context(planning=PlanningOption(revisions_left=3, approval="auto"))
    assert "áp dụng ngay" in _planning_rules(auto) and "áp dụng ngay" in _planning_block(auto)
    assert _planning_rules(full_context(planning=None)) == "" and _planning_block(full_context(planning=None)) == ""
    descriptions = [_PlanArgs.model_fields["steps"].description, _PlanStepDecision.model_fields["title"].description,
                    catalog().by_name["plan_update"].description]
    assert all("~50" not in item and "động từ" not in item for item in descriptions)


# --- Sandbox gắn suốt run ---


def test_code_interpreter_attached_for_the_whole_run_even_without_files(monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    from test_code_sandbox import ANALYST as SANDBOX_ANALYST, SANDBOX_TEMPLATE, MemoryStore, runtime_for

    template = load_template_dir(SANDBOX_TEMPLATE)
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    registry = TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                     active_agent_ids={agent.member_id for agent in template.agents})
    client = FakeOpenAI()
    client.responses.handler = lambda request: native_response(
        function_call("final_answer", {"summary": "x", "report": None}, "c1"))
    context = ModelContext(run_id="run-1", agent_id=SANDBOX_ANALYST, phase="act", objective="o", scope_ref="s")
    native_port = port(registry, client, sandbox=runtime_for(MemoryStore([]), client))
    native_port.decide(context)
    native_port.decide(context)
    first, second = client.responses.calls
    assert container_of(first) and container_of(first) == container_of(second)  # cùng tool hosted mọi lượt
    assert first["tools"] == second["tools"] and first["tools"][-1]["type"] == "code_interpreter"
    text = first["input"][-1]["content"][0]["text"]
    assert "chưa có file" in text and "print(\"noop\")" in text  # vẫn nhắc không chạy code giữ chỗ
    decision_port = OpenAIModelPort(client, registry, max_output_tokens=1000, request_timeout_seconds=30,
                                    sandbox=runtime_for(MemoryStore([]), client))
    client.responses.handler = lambda request: SimpleNamespace(output_parsed=decision(summary="x"), output=[],
                                                               usage=None)
    decision_port.decide(context)
    assert "tools" not in client.responses.calls[-1]  # protocol decision giữ hành vi cũ (Spec 024)


# --- Graph: từng lời gọi qua gate ---


class Tools:
    """Gate tool connector giả: ghi lại lời gọi; `deny` = các lần gọi bị từ chối (chờ quyền)."""

    def __init__(self, deny: int = 0):
        self.calls, self.deny = [], deny

    def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
        self.calls.append(request.args)
        if self.deny:
            self.deny -= 1
            return ToolCallResult(tool_id=request.tool_id, call_id="denied", status="denied")
        return tool_result(f"gate-{len(self.calls)}", f"mcp:{TOOL}:{len(self.calls)}", tool_id=request.tool_id)


class Metrics:
    def __init__(self):
        self.calls = []

    def read_metrics(self, query, *, scope_ref):
        self.calls.append(query)
        return metrics_result("src-metric")


class BatchModel:
    """Lượt 1: ba lời gọi song song; lượt 2: trả kết quả cite nguồn của cả ba."""

    def __init__(self):
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        if not context.native_calls:
            return ToolBatchOutcome(calls=[
                ToolCallOutcome(tool_id=TOOL, args={"view": "a"}), ToolCallOutcome(tool_id=TOOL, args={"view": "b"}),
                ToolRequestOutcome(tool="metrics_query", metric_query={
                    "metric_id": "don-xuat-tre", "window_start": "2026-09-08", "window_end": "2026-09-10"})],
                call_refs=["c1", "c2", "c3"])
        return FinalOutcome(summary="FIXTURE xong")


def run(graph, run_id="run-1"):
    config = thread_config(run_id, 40)
    graph.invoke({"run_id": run_id, "agent_id": "FIXTURE_agent", "objective": "FIXTURE", "scope_ref": "s",
                  "is_root": False}, config)
    return config


def test_parallel_calls_each_pass_the_gate_and_count_one_model_step():
    model, tools, metrics = BatchModel(), Tools(), Metrics()
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tools=tools, metrics=metrics,
                              max_model_steps=5)
    values = graph.get_state(run(graph)).values
    assert tools.calls == [{"view": "a"}, {"view": "b"}] and len(metrics.calls) == 1
    assert values["status"] == "succeeded" and values["model_steps"] == 2  # một response N lời gọi = một lượt
    assert [(item["call_id"], item["result"]) for item in values["native_calls"]] == [
        ("c1", "tool_results:0"), ("c2", "tool_results:1"), ("c3", "metrics_results:0")]
    second = model.contexts[1]
    assert [record.call_id for record in second.native_calls] == ["c1", "c2", "c3"]
    assert values.get("pending_tool_calls") is None and values.get("native_call_ref") is None


def test_access_wait_mid_batch_retries_that_call_then_continues():
    model, tools, metrics = BatchModel(), Tools(deny=1), Metrics()
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), tools=tools, metrics=metrics)
    config = run(graph)
    waiting = graph.get_state(config).values
    assert waiting["last_outcome"]["args"] == {"view": "a"} and waiting["native_call_ref"] == "c1"
    assert [item["call_ref"] for item in waiting["pending_tool_calls"]] == ["c2", "c3"]
    assert metrics.calls == []  # lời gọi sau chưa chạy khi lời gọi trước đang chờ quyền
    graph.invoke(Command(resume={"actor_id": "u", "text": "đã cấp quyền"}), config)
    values = graph.get_state(config).values
    assert tools.calls == [{"view": "a"}, {"view": "a"}, {"view": "b"}] and len(metrics.calls) == 1
    assert [item["call_id"] for item in values["native_calls"]] == ["c1", "c2", "c3"]
    assert values["status"] == "succeeded"


def test_mixed_response_is_repaired_once_through_the_graph(registry):
    client = FakeOpenAI()
    responses = iter([
        native_response(function_call("metrics_query", METRIC_ARGS, "c1"),
                        function_call("final_answer", {"summary": "x", "report": None}, "c2")),
        native_response(function_call("final_answer", {"summary": "FIXTURE xong", "report": None}, "c3")),
    ])
    client.responses.handler = lambda request: next(responses)
    graph = build_agent_graph(model=port(registry, client), checkpointer=InMemorySaver(), max_model_steps=5)
    config = thread_config("run-1", 40)
    graph.invoke({"run_id": "run-1", "agent_id": ANALYST, "objective": "FIXTURE", "scope_ref": "s",
                  "is_root": False}, config)
    values = graph.get_state(config).values
    assert values["status"] == "succeeded" and values["model_steps"] == 2
    retry = native_context(client.responses.calls[1])
    assert "DUY NHẤT" in retry["feedback"]


# --- Pin protocol theo run, cấu hình ---


def test_protocol_is_pinned_in_the_snapshot_only_when_native(registry):
    plain = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10)
    decided = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10,
                                      model_protocol="decision")
    pinned = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10,
                                     model_protocol="native")
    assert decided.version == plain.version and "model_protocol" not in plain.model_dump(mode="json")
    assert pinned.model_protocol == "native" and pinned.version != plain.version
    assert RuntimeSnapshot.model_validate(pinned.model_dump(mode="json")).model_protocol == "native"


def test_protocol_setting_is_validated(monkeypatch):
    monkeypatch.delenv("CAI_MODEL_PROTOCOL", raising=False)
    assert model_protocol() == "native"  # Spec 046: mặc định native
    monkeypatch.setenv("CAI_MODEL_PROTOCOL", "Decision")
    assert model_protocol() == "decision"
    monkeypatch.setenv("CAI_MODEL_PROTOCOL", "json")
    with pytest.raises(ConfigurationError, match="CAI_MODEL_PROTOCOL"):
        model_protocol()
    with pytest.raises(ValueError):
        OpenAIModelPort(FakeOpenAI(), None, max_output_tokens=1, request_timeout_seconds=1, protocol="json")


# --- Model scripted ---


def scripted(rules, protocol="native"):
    return ScriptedModelPort(ModelScript.model_validate({"rules": rules}), registry=None, protocol=protocol)


def test_scripted_native_supports_calls_and_translates_outcome_rules():
    context = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    two = scripted([{"agent": "a", "calls": [{"name": "metrics_query", "arguments": METRIC_ARGS},
                                             {"name": "files_read", "arguments": {"file_id": "f", "name": None,
                                                                                  "offset": None, "limit": None}}]}])
    batch = two.decide(context)
    assert isinstance(batch, ToolBatchOutcome) and len(set(batch.call_refs)) == 2
    assert batch.calls[1].conversation_files_query.file_id == "f"
    final = scripted([{"agent": "a", "outcome": {"outcome_kind": "final", "summary": "FIXTURE"}}]).decide(context)
    assert final == FinalOutcome(summary="FIXTURE")
    mixed = scripted([{"agent": "a", "calls": [{"name": "metrics_query", "arguments": METRIC_ARGS},
                                               {"name": "final_answer", "arguments": {"summary": "x",
                                                                                      "report": None}}]}])
    assert mixed.decide(context).code == MODEL_OUTPUT_INVALID
    one = scripted([{"agent": "a", "calls": [{"name": "metrics_query", "arguments": METRIC_ARGS}]}], "decision")
    assert isinstance(one.decide(context), ToolRequestOutcome)  # protocol decision nhận rule `calls` một lời gọi
    with pytest.raises(ValueError):
        ModelScript.model_validate({"rules": [{"agent": "a"}]})


# --- Tracing (Spec 038) ---


def test_trace_shows_function_calls_and_outputs():
    request = {"model": "m", "instructions": "i", "tools": [{"type": "function", "name": "metrics_query"},
                                                            {"type": "code_interpreter"}],
               "input": [{"role": "user", "content": [{"type": "input_text", "text": "{\"a\": 1}"}]},
                         {"type": "function_call", "call_id": "c1", "name": "metrics_query", "arguments": "{}"},
                         {"type": "function_call_output", "call_id": "c1", "output": "{\"status\": \"ok\"}"}]}
    inputs = _model_inputs(request)
    assert inputs["tools"] == ["function:metrics_query", "code_interpreter"]
    assert inputs["messages"][1]["content"][1:] == [
        {"function_call": "metrics_query", "call_id": "c1", "arguments": {}},
        {"function_call_output": "c1", "output": {"status": "ok"}}]
    response = native_response(function_call("final_answer", {"summary": "x", "report": None}, "c2"))
    response.status = "completed"
    response.output_text = ""
    assert _model_outputs(response)["function_calls"][0]["name"] == "final_answer"
