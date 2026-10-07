"""Context gọn (Spec 041): kết quả con cô đọng, lược kết quả tool cũ, prefix ổn định cho prompt cache, trọng số token
cache trong ngân sách và báo cáo usage.

Port giả, dữ liệu FIXTURE tổng hợp; không gọi model/DB thật. Integration: `tests/integration/test_green_sm_flow.py`
(cây giao việc trên PostgreSQL + MCP fleet-db giả lập, đo context run cha) và `test_run_budgets_flow.py` (cột usage).
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from harness.coordination.graphs import _base_context, build_agent_graph, known_source_ids, thread_config
from harness.runtime.budget import InMemoryTreeBudget, StepUsage, TreeLimits, report_usage, usage_capture, weighted_tokens
from harness.runtime.context_window import (
    ContextPolicy, clear_consumed, cleared_keys, condense_child, note_new_results,
)
from harness.runtime.openai_model import _context_payload, context_breakdown
from harness.runtime.types import (
    ChildResult, DelegateOutcome, DelegationRequest, Evidence, FinalOutcome, KnowledgeResult, ModelContext,
    Observation, Report, SourceRef, ToolCallOutcome, ToolCallResult,
)
from runtime_config import ConfigurationError, cached_input_weight, context_policy_from_env
from task_services.usage_report import UsageRow, aggregate, render

NOW = datetime(2000, 1, 1, tzinfo=UTC)
BIG = "FIXTURE " * 1000  # 8000 ký tự


def source(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="FIXTURE", provider="fixture", locator=f"fixture://{source_id}",
                     source_version="v1", content_hash="h", citation_ref=f"FIXTURE/{source_id}", synthetic=True,
                     access_ref="FIXTURE")


def evidence(source_id: str, text: str = BIG) -> Evidence:
    return Evidence(evidence_id=f"ev-{source_id}", source_ref=source(source_id), passage_locator="p", excerpt=text,
                    retrieved_at=NOW)


def tool_result(call: str, tool: str = "fixture_lookup", text: str = BIG) -> ToolCallResult:
    return ToolCallResult(tool_id=tool, call_id=call, status="ok", evidence=[evidence(f"mcp:{tool}:{call}", text)])


def corpus(corpus_id: str, sections: int = 3) -> KnowledgeResult:
    return KnowledgeResult(corpus_refs=[corpus_id], strategy="full_context", status="ok", query_id=f"q-{corpus_id}",
                           evidence=[evidence(corpus_id) for _ in range(sections)])


def child(**overrides) -> ChildResult:
    cited = "mcp:fixture_lookup:c2"
    fields = dict(
        assignment_id="as-1", delegation_key="k", child_run_id="run-child", agent_id="FIXTURE_child",
        status="succeeded", summary="FIXTURE: tỷ lệ = 3/4", citations=[cited, "FIXTURE_corpus"],
        tool_results=[tool_result("c1"), tool_result("c2"), tool_result("c3")],
        knowledge_results=[corpus("FIXTURE_corpus"), corpus("FIXTURE_other")],
        report=Report(observations=[Observation(statement="Tỷ lệ = 3/4 = 75% (tử số 3, mẫu số 4)", claim_type="metric",
                                                source_refs=[cited], formula_ref="FIXTURE_ty_le")],
                      limitations=["FIXTURE hạn chế"], source_refs=[cited]))
    fields.update(overrides)
    return ChildResult(**fields)


# --- 1. Kết quả con cô đọng ---


def test_condensed_child_keeps_report_cited_excerpt_bounded_and_drops_raw_evidence():
    raw = child()
    view = condense_child(raw, 500)
    assert view.summary == raw.summary and view.report == raw.report and view.citations == raw.citations
    excerpts = {item.source_ref.source_id: item.excerpt for r in view.tool_results for item in r.evidence}
    # Nguồn đã cite: trích tối đa 500 ký tự + ghi chú; nguồn chưa cite (Spec 050 §7): chỉ còn trong `uncited_sources`
    # (view gửi model là danh sách handle), không stub, không nội dung thô.
    assert excerpts["mcp:fixture_lookup:c2"].startswith("FIXTURE") and "đã cắt" in excerpts["mcp:fixture_lookup:c2"]
    assert len(excerpts["mcp:fixture_lookup:c2"]) < 600
    assert set(excerpts) == {"mcp:fixture_lookup:c2"}
    assert [ref.source_id for ref in view.uncited_sources] == ["mcp:fixture_lookup:c1", "mcp:fixture_lookup:c3"]
    # Corpus full_context con nạp: chỉ corpus con đã cite, một evidence, không trích; corpus khác bỏ.
    (kept,) = view.knowledge_results
    assert kept.corpus_refs == ["FIXTURE_corpus"] and len(kept.evidence) == 1
    assert "Nội dung nằm ở run con" in kept.evidence[0].excerpt
    size = len(json.dumps(view.model_dump(mode="json"), ensure_ascii=False))
    assert size < len(json.dumps(raw.model_dump(mode="json"), ensure_ascii=False)) / 5
    # Mọi source_id của nhánh con vẫn có trong view (kiểm quyền trước lượt model, cite được).
    assert {i.source_ref.source_id for r in view.tool_results for i in r.evidence} | {
        ref.source_id for ref in view.uncited_sources} == {
        i.source_ref.source_id for r in raw.tool_results for i in r.evidence}


def test_condensed_child_with_zero_excerpt_budget_keeps_only_sources():
    view = condense_child(child(), 0)
    assert all("Nội dung nằm ở run con" in item.excerpt for r in view.tool_results for item in r.evidence)
    assert len(view.uncited_sources) == 2


def resume_parent(policy: ContextPolicy | None, final_refs: list[str]):
    """Run gốc giao việc, nhận kết quả con (evidence thô), rồi trả final cite `final_refs`."""
    seen: list[ModelContext] = []

    class Model:
        def decide(self, context):
            seen.append(context)
            if not context.child_results:
                return DelegateOutcome(assignments=[DelegationRequest(
                    delegation_key="k", target_agent_id="FIXTURE_child", objective="FIXTURE", allowed_scope_ref="s")])
            return FinalOutcome(summary="FIXTURE tổng hợp", report=Report(observations=[Observation(
                statement="FIXTURE theo con", claim_type="observation", source_refs=final_refs)],
                source_refs=final_refs))

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver(), context_policy=policy)
    config = thread_config("run-root")
    graph.invoke({"run_id": "run-root", "agent_id": "FIXTURE_root", "objective": "FIXTURE", "scope_ref": "s",
                  "is_root": True}, config)
    graph.invoke(Command(resume={"as-1": child().model_dump(mode="json")}), config)
    return seen, graph.get_state(config).values


def test_parent_context_excludes_raw_child_evidence_but_state_keeps_it_for_citation_checks():
    seen, values = resume_parent(ContextPolicy(child_evidence_chars=300), ["mcp:fixture_lookup:c2"])
    synthesize = seen[-1]
    assert synthesize.phase == "synthesize"
    sizes = context_breakdown(synthesize)
    full_seen, full_values = resume_parent(None, ["mcp:fixture_lookup:c2"])
    full = context_breakdown(full_seen[-1])
    assert sizes["child_results"] < full["child_results"] / 5
    # State (checkpoint) giữ evidence thô y nguyên: kiểm citation, luật evidence, kết quả trả cha không đổi.
    assert values["child_results"] == full_values["child_results"]
    assert values["status"] == "succeeded" and values["result"]["report"]["source_refs"] == ["mcp:fixture_lookup:c2"]


def test_parent_citation_validation_unchanged_for_uncited_child_sources():
    # Nguồn con trả về nhưng không cite: vẫn là nguồn hợp lệ của cây (như trước), view chỉ không kèm nội dung.
    _, values = resume_parent(ContextPolicy(), ["mcp:fixture_lookup:c1"])
    assert values["status"] == "succeeded"
    assert "mcp:fixture_lookup:c1" in known_source_ids(values)
    # Nguồn không có trong cây vẫn bị chặn: sửa một lần, rồi lượt cuối (AB-14) — claim trỏ nguồn không có bị bỏ.
    _, bad = resume_parent(ContextPolicy(), ["mcp:khong-co"])
    assert bad["status"] == "succeeded" and bad["partial"]["reason"] == "model_output_invalid"
    assert "mcp:khong-co" not in json.dumps(bad["report"]["observations"])


# --- 2. Lược kết quả tool cũ ---


def state_with_results(count: int, *, size: int = 2000, made=None) -> dict:
    results = [tool_result(f"t{i}", tool=f"fixture_tool_{i}", text="x" * size).model_dump(mode="json")
               for i in range(count)]
    notes = {f"tool_results:{i}": {"step": (made or (lambda i: i + 1))(i), "seq": i, "args": f'{{"i": {i}}}',
                                   "tool": f"fixture_tool_{i}"} for i in range(count)}
    return {"run_id": "r", "agent_id": "a", "objective": "o", "scope_ref": "s", "tool_results": results,
            "result_notes": notes, "model_steps": count,
            "knowledge_results": [corpus("FIXTURE_corpus").model_dump(mode="json")]}


def test_old_results_become_one_line_stubs_keeping_source_id_latest_n_full():
    state = state_with_results(6)
    out = clear_consumed(state, keep=2, trigger_chars=0)["tool_results"]
    stubs = [r for r in out if r["evidence"][0]["excerpt"].startswith("[Đã lược khỏi context")]
    assert len(stubs) == 4 and [r["call_id"] for r in out[-2:]] == ["t4", "t5"]
    first = out[0]["evidence"][0]
    assert first["source_ref"]["source_id"] == "mcp:fixture_tool_0:t0"  # vẫn cite được
    assert "fixture_tool_0" in first["excerpt"] and '{"i": 0}' in first["excerpt"] and "2000 ký tự" in first["excerpt"]
    assert "bước 1" in first["excerpt"]
    # State không đổi; corpus full_context không bị lược.
    assert state["tool_results"][0]["evidence"][0]["excerpt"] == "x" * 2000


def test_clearing_waits_for_trigger_then_clears_in_one_batch_and_stays_cleared():
    # 5 kết quả × 2000 ký tự = 10000 ≤ ngưỡng 12000: không lược (prefix giữ nguyên cho prompt cache).
    assert cleared_keys(state_with_results(5), keep=2, trigger_chars=12_000) == set()
    # Kết quả thứ 7 đưa tổng vượt ngưỡng ở lượt 8: lược một đợt mọi kết quả cũ trừ 2 gần nhất.
    seven = cleared_keys(state_with_results(7), keep=2, trigger_chars=12_000)
    assert seven == {("tool_results", i) for i in range(5)}
    # Lượt sau (thêm 1 kết quả, tổng còn nguyên dưới ngưỡng): tập đã lược giữ nguyên, không lược thêm.
    assert cleared_keys(state_with_results(8), keep=2, trigger_chars=12_000) == seven


def test_new_result_and_errors_attachments_never_cleared():
    state = state_with_results(3, made=lambda i: 3)  # cả ba vừa tạo sau lượt trước: model chưa xem
    assert cleared_keys(state, keep=1, trigger_chars=0) == set()
    error = ToolCallResult(tool_id="fixture_tool", call_id="e", status="error").model_dump(mode="json")
    state = state_with_results(4)
    state["tool_results"].insert(0, error)
    assert ("tool_results", 0) not in cleared_keys(state, keep=1, trigger_chars=0)


def test_note_new_results_records_step_and_args_only():
    state = {"tool_results": [], "model_steps": 3}
    update = {"tool_results": [tool_result("n").model_dump(mode="json")]}
    noted = note_new_results(state, update, step=3, args='{"view": "FIXTURE"}', tool="fixture_lookup")
    assert noted["result_notes"] == {"tool_results:0": {"step": 3, "seq": 0, "args": '{"view": "FIXTURE"}',
                                                        "tool": "fixture_lookup"}}


def test_graph_clears_old_results_but_final_step_sees_everything():
    calls = {"n": 0}
    seen: list[ModelContext] = []

    class Tools:
        def bound_tools(self, agent_id):
            return ["fixture_lookup"]

        def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
            calls["n"] += 1
            return tool_result(f"g{calls['n']}", text="y" * 3000)

    class Model:
        def decide(self, context):
            seen.append(context)
            if context.phase == "finalize":
                return FinalOutcome(summary="FIXTURE cuối")
            return ToolCallOutcome(tool_id="fixture_lookup", args={"n": len(seen)})

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver(), tools=Tools(), max_model_steps=6,
                              context_policy=ContextPolicy(keep_tool_results=2, clear_trigger_chars=0))
    config = thread_config("run-c", 40)
    graph.invoke({"run_id": "run-c", "agent_id": "a", "objective": "FIXTURE", "scope_ref": "s", "is_root": False},
                 config)
    values = graph.get_state(config).values
    stubbed = lambda ctx: sum(1 for r in ctx.tool_results if r.evidence[0].excerpt.startswith("[Đã lược"))  # noqa: E731
    acts = [ctx for ctx in seen if ctx.phase == "act"]
    assert [stubbed(ctx) for ctx in acts] == [0, 0, 0, 1, 2]
    assert '{"n":1}' in acts[3].tool_results[0].evidence[0].excerpt  # args của lời gọi trong dòng tóm tắt
    assert seen[-1].phase == "finalize" and stubbed(seen[-1]) == 0  # lượt cuối không gọi lại tool được
    assert all(r["evidence"][0]["excerpt"] == "y" * 3000 for r in values["tool_results"])  # state nguyên vẹn


# --- 3. Prefix ổn định ---


def test_payload_puts_stable_parts_first_and_per_step_parts_last():
    state = state_with_results(2)
    state["child_results"] = {"as-1": child().model_dump(mode="json")}
    context = _base_context(state, "synthesize", policy=ContextPolicy()).model_copy(update={"budget": "FIXTURE"})
    keys = list(json.loads(_context_payload(context)))
    assert keys.index("knowledge_results") < keys.index("objective") < keys.index("child_results")
    assert keys.index("child_results") < keys.index("tool_results") < keys.index("phase") < keys.index("budget")
    assert keys[-1] == "budget" and keys[0] == "agent_id"


def test_instructions_stable_across_phases_step_guidance_in_trailing_developer_message():
    from tests.sandbox_support import FakeOpenAI, FakeResponse
    from harness.runtime.openai_model import OpenAIModelPort, _Decision

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE agent", role="r", model_ref="m", tool_ids=(),
                                             skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model"))
    client = FakeOpenAI()
    body = dict.fromkeys(_Decision.model_fields)
    client.responses.handler = lambda request: FakeResponse(output_parsed=_Decision.model_validate(
        {**body, "outcome_kind": "final", "summary": "ok"}))
    port = OpenAIModelPort(client, registry, max_output_tokens=10, request_timeout_seconds=1)
    base = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    port.decide(base)
    port.decide(base.model_copy(update={"phase": "synthesize"}))
    first, second = client.responses.calls
    assert first["instructions"] == second["instructions"]  # prefix không đổi khi đổi phase
    assert first["input"][-1]["role"] == "developer" and "Bước hiện tại: synthesize" in json.dumps(
        second["input"][-1], ensure_ascii=False)


class _FlagPause:
    """Cờ tạm dừng giả (Spec 045): bật trong một lượt model, route resume xóa."""

    def __init__(self) -> None:
        self.flag = False

    def pause_requested(self, run_id: str) -> bool:
        return self.flag


def _append_only_run(protocol: str):
    """Run gốc qua graph + OpenAI port (client giả) ở `protocol`: lượt 1 gọi tool, lượt 2 gọi tool (người bấm tạm dừng
    trong lượt), tiếp tục kèm chỉ dẫn → lượt 3 giao việc, kết quả con về → lượt 4 trả kết quả. Trả các request."""
    from harness.runtime.openai_model import OpenAIModelPort, _Decision
    from harness.runtime.tool_context import ToolContextModel
    from harness.runtime.types import DelegateOption, ToolOption
    from tests.sandbox_support import FakeOpenAI, FakeResponse, function_call, native_response

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE agent " * 200, role="r", model_ref="m",
                                             tool_ids=("fixture_lookup",), skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model"),
        # Spec 048: quy ước chung của Template (pin theo run) đứng đầu instructions, không đổi giữa các lượt.
        shared_instructions="FIXTURE quy ước chung " * 50)
    client = FakeOpenAI()
    body = dict.fromkeys(_Decision.model_fields)
    pause = _FlagPause()
    turns = {"n": 0}

    def decided(**fields):
        return FakeResponse(output_parsed=_Decision.model_validate({**body, **fields}))

    def handler(request):
        turns["n"] += 1
        n = turns["n"]
        if n == 2:
            pause.flag = True  # người bấm tạm dừng lúc lượt 2 đang chạy: dừng trước lời gọi tool
        if protocol == "native":
            if n in (1, 2):
                return native_response(*(function_call("fixture_lookup", {"n": n * 10 + k}, f"c{n}{k}")
                                         for k in range(1 if n == 2 else 2)))
            if n == 3:
                return native_response(function_call("delegate", {"assignments": [{
                    "delegation_key": "k", "target_agent_id": "FIXTURE_child", "objective": "FIXTURE",
                    "input_refs": [], "plan_step_id": None}]}, "c30"))
            return native_response(function_call("final_answer", {"summary": "FIXTURE xong", "report": None}, "c40"))
        if n in (1, 2):
            return decided(outcome_kind="tool_call", tool_id="fixture_lookup", tool_args_json=json.dumps({"n": n}))
        if n == 3:
            return decided(outcome_kind="delegate", delegations=[{
                "delegation_key": "k", "target_agent_id": "FIXTURE_child", "objective": "FIXTURE", "input_refs": [],
                "allowed_scope_ref": "s", "plan_step_id": None}])
        return decided(outcome_kind="final", summary="FIXTURE xong")

    client.responses.handler = handler

    class Tools:
        def bound_tools(self, agent_id):
            return ["fixture_lookup"]

        def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
            return tool_result(f"g{request.args['n']}", text=f"FIXTURE kết quả {request.args['n']} " * 50)

    class Loader:
        def load(self, agent_id, scope_ref):
            return [corpus("FIXTURE_corpus")]

    option = ToolOption(tool_id="fixture_lookup", description="FIXTURE tra cứu", risk_tier="R",
                        input_schema={"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]})
    port = OpenAIModelPort(client, registry, max_output_tokens=10, request_timeout_seconds=1, protocol=protocol)
    tooled = ToolContextModel(port, lambda agent_id, scope_ref: [option])

    class Delegates:  # danh sách agent được giao việc (như DelegateContextModel)
        def decide(self, context):
            return tooled.decide(context.model_copy(update={"delegates": [
                DelegateOption(agent_id="FIXTURE_child", display_name="FIXTURE con")]}))

    graph = build_agent_graph(model=Delegates(), checkpointer=InMemorySaver(), tools=Tools(), context_loader=Loader(),
                              max_model_steps=8, context_policy=ContextPolicy(), pause=pause)
    run = "run-append"
    graph.invoke({"run_id": run, "agent_id": "a", "objective": "FIXTURE", "scope_ref": "s", "is_root": True},
                 thread_config(run, 60))
    paused = graph.get_state(thread_config(run)).tasks[0].interrupts[0].value
    assert paused["wait_reason"] == "paused"
    pause.flag = False
    graph.invoke(Command(resume={"guidance": "FIXTURE chỉ dẫn mới", "actor_id": "u-1"}),
                 thread_config(run, 60, pause_resume=1))
    waiting = graph.get_state(thread_config(run)).tasks[0].interrupts[0].value
    assert waiting["wait"] == "waiting_children"
    graph.invoke(Command(resume={"as-1": child().model_dump(mode="json")}), thread_config(run, 60))
    values = graph.get_state(thread_config(run)).values
    assert values["status"] == "succeeded", values.get("failure")
    return client.responses.calls, values


@pytest.mark.parametrize("protocol", ["decision", "native"])
def test_each_turn_input_starts_with_previous_turn_input_byte_identical(protocol):
    """AB-06 / Spec 046: OpenAI chỉ dùng lại phần đầu prompt đã từng là toàn bộ input của request trước. Qua lượt gọi
    tool, tạm dừng rồi tiếp tục kèm chỉ dẫn, và resume với kết quả con, input lượt N+1 bắt đầu bằng nguyên văn input lượt
    N (từng byte); instructions, danh mục tool và message ổn định đầu không đổi; phần mới (output lượt trước, kết quả,
    history thêm, kết quả con, ngân sách) chỉ nối ở cuối."""
    calls, values = _append_only_run(protocol)
    assert len(calls) == 4
    # Spec 048: quy ước chung đứng đầu instructions (trước instructions riêng của agent) ở mọi lượt — byte giống nhau.
    from harness.runtime.guardrails import PLATFORM_GUARDRAILS
    assert all(call["instructions"].startswith(PLATFORM_GUARDRAILS) for call in calls)
    assert all(call["instructions"][len(PLATFORM_GUARDRAILS):].startswith("Quy ước chung của team") for call in calls)
    assert calls[0]["instructions"].index("FIXTURE quy ước chung") < calls[0]["instructions"].index("FIXTURE agent")
    dump = lambda items: json.dumps(items, ensure_ascii=False)  # noqa: E731
    for before, after in zip(calls, calls[1:]):
        assert after["instructions"] == before["instructions"]
        assert dump(after["input"][: len(before["input"])]) == dump(before["input"])
        assert len(after["input"]) > len(before["input"])
        assert after.get("tools") == before.get("tools") and after.get("text_format") is before.get("text_format")
        assert after["input"][-1]["role"] == "developer"
    first = json.loads(calls[0]["input"][0]["content"][0]["text"])
    # Spec 050 §5: run_id không còn trong view (prefix giống nhau giữa các run của cùng agent).
    assert list(first)[0] == "agent_id" and "run_id" not in first
    assert "budget" not in first and "tool_results" not in first
    texts = [json.dumps(item, ensure_ascii=False) for item in calls[2]["input"][len(calls[1]["input"]):]]
    assert any("FIXTURE chỉ dẫn mới" in text for text in texts)  # history thêm của lần tiếp tục: nối, không dựng lại
    resumed = calls[3]["input"][len(calls[2]["input"]):]
    assert any("child_results" in json.loads(item["content"][0]["text"]) for item in resumed
               if item.get("role") == "user")
    transcript = values["model_transcript"]
    assert transcript["turns"] == 4 and transcript["rebuilds"] == 0 and transcript["protocol"] == protocol
    if protocol == "native":
        from harness.runtime.transcript import check_transcript

        check_transcript({"entries": [{"i": item} for item in calls[3]["input"]]})
        outputs = [item for item in calls[2]["input"] if item.get("type") == "function_call_output"]
        # Lượt 1 gọi song song hai tool (cả hai có kết quả); lời gọi của lượt 2 bị bỏ khi tiếp tục kèm chỉ dẫn.
        assert [json.loads(item["output"]).get("status") for item in outputs] == ["ok", "ok", "not_executed"]


def test_clearing_rewrites_only_cleared_items_in_place_then_stays_append_only():
    """Spec 041 trong transcript (Spec 046): đợt lược viết lại đúng item kết quả cũ tại chỗ; lượt sau đợt lược lại chỉ nối
    thêm; lượt cuối thấy lại đủ (viết lại về nguyên văn)."""
    from harness.runtime.transcript import begin_turn, finish_turn

    state = state_with_results(4, size=3000)
    policy = ContextPolicy(keep_tool_results=2, clear_trigger_chars=10_000)
    contexts = []
    transcript = None
    inputs = []
    for steps in (1, 4, 5):
        state["model_steps"] = steps
        context = _base_context(state, "act", policy=policy).model_copy(update={"transcript": transcript})
        drafted = begin_turn(context, protocol="decision", model="m", step="FIXTURE")
        inputs.append([entry["i"] for entry in drafted["entries"]])
        transcript = finish_turn(drafted, [{"role": "assistant", "content": "{}"}])
        contexts.append(context)
    cleared = [index for index, item in enumerate(inputs[1]) if "[Đã lược" in json.dumps(item, ensure_ascii=False)]
    assert cleared and all(inputs[0][index] != inputs[1][index] for index in cleared)
    assert all(inputs[0][index] == inputs[1][index] for index in range(len(inputs[0])) if index not in cleared)
    assert inputs[2][: len(inputs[1])] == inputs[1]  # sau đợt lược: append-only
    final = _base_context(state, "finalize", policy=policy).model_copy(update={"transcript": transcript})
    restored = [entry["i"] for entry in begin_turn(final, protocol="decision", model="m", step="F")["entries"]]
    assert not any("[Đã lược" in json.dumps(item, ensure_ascii=False) for item in restored)


def test_stable_change_that_is_not_an_append_rebuilds_transcript():
    """Danh bạ đổi / history bị lược (mất quyền nguồn) → dựng lại, không giữ nội dung cũ; history dài thêm → nối."""
    from harness.runtime.transcript import begin_turn, finish_turn
    from harness.runtime.types import HistoryMessage

    base = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s",
                        history=[HistoryMessage(author_ref="u", text="FIXTURE câu 1")])
    first = finish_turn(begin_turn(base, protocol="native", model="m", step="s"), [])
    grown = base.model_copy(update={"transcript": first, "history": [*base.history, HistoryMessage(
        author_ref="u", text="FIXTURE câu 2")]})
    second = begin_turn(grown, protocol="native", model="m", step="s")
    assert second["entries"][0] == first["entries"][0] and second["rebuilds"] == 0
    assert any("FIXTURE câu 2" in json.dumps(entry["i"], ensure_ascii=False) for entry in second["entries"][1:])
    redacted = base.model_copy(update={"transcript": first, "history": [HistoryMessage(author_ref="u", text="[lược]")]})
    rebuilt = begin_turn(redacted, protocol="native", model="m", step="s")
    assert rebuilt["rebuilds"] == 1 and "FIXTURE câu 1" not in json.dumps(rebuilt["entries"], ensure_ascii=False)
    assert begin_turn(base.model_copy(update={"transcript": first}), protocol="decision", model="m",
                      step="s")["rebuilds"] == 1  # đổi protocol/model: dựng lại


def test_reasoning_and_outputs_carried_by_reference_with_fallback_when_store_is_off():
    """Output có id (provider đã lưu response) → mỗi item một `item_reference` (reasoning được trả lại, không lưu nội dung
    cục bộ); provider từ chối tham chiếu → bỏ tham chiếu, dùng lời gọi dựng lại, gọi lại một lần."""
    import httpx
    from openai import BadRequestError

    from harness.runtime.openai_model import OpenAIModelPort
    from harness.runtime.transcript import transcript_capture
    from tests.sandbox_support import FakeOpenAI, FakeResponse

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE", role="r", model_ref="m", tool_ids=(),
                                             skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model", reasoning_effort="medium"))
    client = FakeOpenAI()
    responses = iter([
        FakeResponse(output_parsed=None, output=[
            SimpleNamespace(type="reasoning", id="rs_1", summary=[]),
            SimpleNamespace(type="function_call", id="fc_1", call_id="call_1", name="ask_requester",
                            arguments=json.dumps({"question": "FIXTURE?"}))]),
    ])
    client.responses.handler = lambda request: next(responses)
    port = OpenAIModelPort(client, registry, max_output_tokens=10, request_timeout_seconds=1, protocol="native")
    context = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    with transcript_capture() as published:
        port.decide(context)
    assert client.responses.calls[0]["reasoning"] == {"effort": "medium"}
    first = published[-1]
    entries = first["entries"]
    assert [entry["i"] for entry in entries[-2:]] == [{"type": "item_reference", "id": "rs_1"},
                                                      {"type": "item_reference", "id": "fc_1"}]
    assert entries[-1]["alt"]["call_id"] == "call_1"

    rejected = BadRequestError("Item with id 'rs_1' not found.", response=httpx.Response(
        400, request=httpx.Request("POST", "https://example.invalid")), body=None)
    client.responses.fail_next_request = rejected
    client.responses.handler = lambda request: FakeResponse(output_parsed=None, output=[SimpleNamespace(
        type="function_call", call_id="call_2", name="final_answer", arguments=json.dumps(
            {"summary": "FIXTURE", "report": None}))])
    with transcript_capture() as published:
        port.decide(context.model_copy(update={"transcript": first}))
    retried = client.responses.calls[-1]["input"]
    assert not any(item.get("type") == "item_reference" for item in retried)
    assert any(item.get("type") == "function_call" and item["call_id"] == "call_1" for item in retried)
    assert published[-1]["refs"] is False


# --- 4. Trọng số token cache ---


def test_weighted_tokens_count_cached_input_at_weight():
    assert weighted_tokens(1000, 100, 800, 0.1) == 200 + 80 + 100
    assert weighted_tokens(1000, 100, 800, 1.0) == 1100  # như Spec 036
    assert weighted_tokens(1000, 0, 5000, 0.1) == 100  # cache không vượt token vào
    with usage_capture() as usage:
        report_usage(input_tokens=1000, output_tokens=100, cached_input_tokens=800)
    assert (usage.total, usage.cached_input_tokens, usage.weighted(0.1)) == (1100, 800, 380)


def test_openai_port_reports_cached_tokens_from_usage_details():
    from tests.sandbox_support import FakeOpenAI, FakeResponse
    from harness.runtime.openai_model import OpenAIModelPort, _Decision

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE", role="r", model_ref="m", tool_ids=(), skill_ids=[],
                                             delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model"))
    client = FakeOpenAI()
    body = dict.fromkeys(_Decision.model_fields)
    usage = SimpleNamespace(input_tokens=2000, output_tokens=50,
                            input_tokens_details=SimpleNamespace(cached_tokens=1536), model_dump=lambda: {})
    client.responses.handler = lambda request: FakeResponse(
        output_parsed=_Decision.model_validate({**body, "outcome_kind": "final", "summary": "ok"}), usage=usage)
    port = OpenAIModelPort(client, registry, max_output_tokens=10, request_timeout_seconds=1)
    with usage_capture() as captured:
        port.decide(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"))
    assert (captured.input_tokens, captured.cached_input_tokens) == (2000, 1536)


def test_run_and_tree_budgets_use_weighted_tokens():
    class Model:
        def decide(self, context):
            report_usage(input_tokens=10_000, output_tokens=100, cached_input_tokens=9_000)
            return FinalOutcome(summary="FIXTURE")

    tree = InMemoryTreeBudget(TreeLimits(steps=10, tokens=100_000, cached_input_weight=0.1), root_of=lambda r: r)
    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver(), max_tokens=50_000, tree_budget=tree,
                              cached_input_weight=0.1)
    config = thread_config("run-w")
    graph.invoke({"run_id": "run-w", "agent_id": "a", "objective": "o", "scope_ref": "s", "is_root": True}, config)
    expected = 1_000 + 900 + 100
    assert graph.get_state(config).values["model_tokens"] == expected
    assert tree.tree("run-w").tokens == expected


def test_env_validation(monkeypatch):
    monkeypatch.delenv("CAI_BUDGET_CACHED_INPUT_WEIGHT", raising=False)
    assert cached_input_weight() == 0.1
    monkeypatch.setenv("CAI_BUDGET_CACHED_INPUT_WEIGHT", "1.5")
    with pytest.raises(ConfigurationError):
        cached_input_weight()
    for name in ("CAI_CONTEXT_KEEP_TOOL_RESULTS", "CAI_CONTEXT_CHILD_EVIDENCE_CHARS", "CAI_CONTEXT_CLEAR_TRIGGER_CHARS"):
        monkeypatch.delenv(name, raising=False)
    assert context_policy_from_env() == (3, 800, 40_000)
    monkeypatch.setenv("CAI_CONTEXT_KEEP_TOOL_RESULTS", "0")
    with pytest.raises(ConfigurationError):
        context_policy_from_env()


def test_usage_report_shows_cache_ratio_and_budget_tokens():
    runs = [("a", UsageRow("r1", steps=2, tokens=weighted_tokens(10_000, 100, 8_000, 0.1), seconds=1.0,
                           status="succeeded", input_tokens=10_000, cached_input_tokens=8_000))]
    report = aggregate(runs, [UsageRow("r1", steps=2, tokens=2_900, seconds=1.0, status="succeeded",
                                       input_tokens=10_000, cached_input_tokens=8_000)])
    report["cached_input_weight"] = 0.1
    assert report["runs"]["cache_ratio"] == 0.8 and report["runs"]["tokens"]["max"] == 2_900
    text = render(report, org_id="FIXTURE", since=NOW.date())
    assert "80%" in text and "vào đã cache × 0.1" in text


def test_step_usage_defaults_keep_spec036_behaviour():
    assert StepUsage(input_tokens=5, output_tokens=1).weighted(0.1) == 6


def test_root_answer_carries_own_cited_sources():
    """Retest 04/10: run gốc trả lời thẳng (không giao việc), chỉ cite trong report → tin vẫn có SourceRef của nguồn đã cite
    (không kèm nguồn không cite)."""
    from harness.coordination.graphs import own_cited_source_refs

    state = {"tool_results": [tool_result("a").model_dump(mode="json"), tool_result("b").model_dump(mode="json")],
             "knowledge_results": [corpus("FIXTURE_corpus", sections=1).model_dump(mode="json")]}
    refs = own_cited_source_refs(state, ["mcp:fixture_lookup:b", "FIXTURE_corpus", "mcp:unknown:x"])
    assert [ref.source_id for ref in refs] == ["mcp:fixture_lookup:b", "FIXTURE_corpus"]
