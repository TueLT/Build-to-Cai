"""R-02 (review 03/10/2026): exception của tool không làm sập cây run.

- Ranh giới tool trong graph: connector/MCP (gồm lưu file sandbox của kết quả `result: file`), `knowledge_search`,
  `metrics_query`, `read_file`, nạp tài liệu nền → kết quả lỗi model thấy (không stack trace/nội dung lỗi), đếm như lỗi tool
  (loop guard). Exception điều khiển luồng (mất lease, interrupt) lan nguyên.
- Run con raise trong lượt của cha → run con `failed` (`child_crashed`), cha nhận kết quả con lỗi và làm tiếp.
- `Coordinator.partial_answer`: phần đã xong của cây cho dead letter (luồng worker: integration test).

Port giả, dữ liệu FIXTURE; không gọi model/network.
"""

from datetime import date

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.exc import OperationalError

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph, recursion_limit_for, thread_config
from harness.runtime.provider_errors import TurnInterrupted
from harness.runtime.types import (
    ConversationFilesQuery, FinalOutcome, KnowledgeQuery, MetricQuery, ModelContext, ToolCallOutcome, ToolRequestOutcome,
)
from persistence.lease_fence import LeaseLost
from test_run_budgets import Scripted

AGENT = "FIXTURE_agent"
TOOL = "fixture_export"
SECRET = "FIXTURE-secret-token-https://internal.example/x"


class RaisingTools:
    """Tool connector giả raise exception (kiểu lỗi ngoài dự kiến của gateway/kho file sandbox)."""

    def __init__(self, error: BaseException) -> None:
        self.error = error
        self.calls = 0

    def bound_tools(self, agent_id):
        return [TOOL]

    def call_tool(self, request, *, run_id, agent_id, scope_ref, verify_manifest):
        self.calls += 1
        raise self.error


class RaisingKnowledge:
    def retrieve_evidence(self, query, *, scope_ref, approved_corpora=frozenset(), outlines=()):
        raise RuntimeError(f"embedder 400 {SECRET}")


class RaisingMetrics:
    def read_metrics(self, query, *, scope_ref):
        raise ConnectionError(f"sheets down {SECRET}")


class RaisingFiles:
    def serves(self, run_id, file_id):
        return True  # file văn bản đính kèm được đưa cho run: `files_read` đọc qua port này (Spec 063)

    def read_file(self, query, *, run_id, scope_ref, call_id):
        raise OSError(f"storage {SECRET}")


class RaisingContext:
    def load(self, agent_id, scope_ref):
        raise RuntimeError(f"drive {SECRET}")


def once_then_final(first):
    """Lượt 1 gọi tool; lượt sau trả final (model đã thấy kết quả lỗi)."""
    return lambda ctx, n: first() if n == 1 else FinalOutcome(summary="FIXTURE xong với phần đã có")


def run_graph(model, **ports):
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), **ports)
    config = thread_config("run-1", recursion_limit_for(20))
    graph.invoke({"run_id": "run-1", "agent_id": AGENT, "objective": "FIXTURE", "scope_ref": "s", "is_root": True},
                 config)
    return graph.get_state(config).values


def connector_call():
    return ToolCallOutcome(tool_id=TOOL, args={"q": "FIXTURE"})


@pytest.mark.parametrize("error", [
    RuntimeError(f"gateway {SECRET}"),
    # Kho file sandbox của kết quả `result: file` lỗi DB (không phải `RunFileRejected` đã có cấu trúc).
    OperationalError("INSERT INTO run_files", {}, Exception(SECRET)),
    KeyError(SECRET),
], ids=["runtime", "sandbox_file_store", "key"])
def test_connector_exception_becomes_error_result_the_model_sees(error):
    tools = RaisingTools(error)
    model = Scripted(once_then_final(connector_call))
    values = run_graph(model, tools=tools)

    assert values["status"] == "succeeded" and "partial" not in values["result"]
    (result,) = values["tool_results"]
    assert result["status"] == "error" and result["error"]["code"] == "internal_error"
    assert result["tool_id"] == TOOL and result["args"] == {"q": "FIXTURE"}
    assert type(error).__name__ in result["error"]["message"] and SECRET not in result["error"]["message"]
    # Lượt sau của model thấy kết quả lỗi (không có exception, không có stack trace).
    seen = model.contexts[1].tool_results[-1]
    assert seen.status == "error" and seen.error.code == "internal_error"
    assert "Traceback" not in str(values)


def test_repeated_tool_exception_counts_like_other_tool_errors():
    tools = RaisingTools(RuntimeError(SECRET))
    model = Scripted(lambda ctx, n: connector_call())
    values = run_graph(model, tools=tools, max_model_steps=20)
    assert tools.calls == 3 and model.phases == ["act", "act", "act", "finalize"]
    assert any("lặp lại đúng lời gọi tool lỗi" in item for item in values["tool_results"][1]["limitations"])
    assert values["result"]["partial"] == {"reason": "repeated_tool_error", "budget": None, "finished_by": "model"}


def test_knowledge_exception_becomes_error_knowledge_result():
    model = Scripted(once_then_final(lambda: ToolRequestOutcome(
        tool="knowledge_search", knowledge_query=KnowledgeQuery(query="FIXTURE", corpus_refs=["FIXTURE_corpus"]))))
    values = run_graph(model, knowledge=RaisingKnowledge())
    assert values["status"] == "succeeded"
    (result,) = values["knowledge_results"]
    assert (result["status"], result["strategy"], result["corpus_refs"]) == ("error", "indexed", ["FIXTURE_corpus"])
    assert "RuntimeError" in result["limitations"][0] and SECRET not in str(result)
    assert model.contexts[1].knowledge_results[-1].status == "error"


def test_metrics_exception_becomes_error_metrics_result():
    query = MetricQuery(metric_id="FIXTURE_metric", window_start=date(2000, 1, 1), window_end=date(2000, 1, 7))
    model = Scripted(once_then_final(lambda: ToolRequestOutcome(tool="metrics_query", metric_query=query)))
    values = run_graph(model, metrics=RaisingMetrics())
    assert values["status"] == "succeeded"
    (result,) = values["metrics_results"]
    assert (result["status"], result["metric_id"], result["window"]) == (
        "error", "FIXTURE_metric", {"start": "2000-01-01", "end": "2000-01-07"})
    assert "ConnectionError" in result["limitations"][0] and SECRET not in str(result)
    assert model.contexts[1].metrics_results[-1].status == "error"


def test_files_read_exception_becomes_error_tool_result():
    model = Scripted(once_then_final(lambda: ToolRequestOutcome(
        tool="files_read", conversation_files_query=ConversationFilesQuery(op="read", file_id="f1"))))
    values = run_graph(model, files=RaisingFiles())
    (result,) = values["tool_results"]
    assert (result["tool_id"], result["status"], result["error"]["code"]) == ("files_read", "error", "internal_error")
    assert values["status"] == "succeeded"


def test_context_loader_exception_runs_without_preloaded_documents():
    model = Scripted(lambda ctx, n: FinalOutcome(summary="FIXTURE xong"))
    values = run_graph(model, context_loader=RaisingContext())
    assert values["status"] == "succeeded"
    (card,) = values["knowledge_results"]
    assert (card["status"], card["strategy"]) == ("error", "full_context") and SECRET not in str(card)
    assert model.contexts[0].knowledge_results[0].status == "error"


@pytest.mark.parametrize("error", [LeaseLost("req-1", 3), TurnInterrupted(LeaseLost("req-1", 3))],
                         ids=["lease_lost", "turn_interrupted"])
def test_lease_lost_inside_a_tool_is_never_turned_into_a_tool_error(error):
    model = Scripted(once_then_final(connector_call))
    with pytest.raises(LeaseLost):
        run_graph(model, tools=RaisingTools(error))
    assert len(model.contexts) == 1  # không có lượt model nào thấy "kết quả lỗi"


# --- Run con raise trong lượt của cha ---


def crash(ctx: ModelContext):
    raise RuntimeError(f"FIXTURE lỗi graph con {SECRET}")


def test_child_whose_graph_raises_is_failed_and_parent_continues_with_other_children():
    h = topo.make_harness({(topo.KB, "act"): crash})
    root = topo.run_to_approval(h)

    kb = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    sharepoint = next(r for r in h.runs.rows.values() if r.agent_id == topo.SHAREPOINT)
    assert kb.status == "failed" and kb.failure["code"] == "child_crashed" and SECRET not in kb.failure["message"]
    assert sharepoint.status == "succeeded"
    # Cha nhận đủ kết quả (một con lỗi) và làm tiếp tới kết thúc; đề xuất kịch bản cite nguồn của KB (không có) nên
    # lượt cuối kết thúc với phần đã có — không exception nào lan khỏi lượt của cha.
    synthesize = next(c for c in h.model.calls if c.agent_id == topo.COORDINATOR and c.phase == "synthesize")
    results = {r.agent_id: r for r in synthesize.child_results.values()}
    assert results[topo.KB].status == "failed" and results[topo.KB].failure.code == "child_crashed"
    assert results[topo.SHAREPOINT].status == "succeeded"
    assert root.status == "succeeded"


def test_crashed_child_still_hands_its_finished_tool_results_to_the_parent():
    def kb_then_crash(ctx: ModelContext):
        return topo.kb_act(ctx) if not ctx.knowledge_results else crash(ctx)

    h = topo.make_harness({(topo.KB, "act"): kb_then_crash})
    topo.run_to_approval(h)
    synthesize = next(c for c in h.model.calls if c.agent_id == topo.COORDINATOR and c.phase == "synthesize")
    kb = next(r for r in synthesize.child_results.values() if r.agent_id == topo.KB)
    assert kb.status == "failed" and kb.knowledge_results  # phần đã truy xuất không mất


def test_lease_lost_in_a_child_still_abandons_the_whole_pass():
    def lost(ctx: ModelContext):
        raise LeaseLost("req-1", 3)

    h = topo.make_harness({(topo.KB, "act"): lost})
    parent = topo.start(h)
    with pytest.raises(LeaseLost):
        h.coordinator.dispatch_pending(parent.run_id)
    kb = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    assert kb.status == "running"  # không ghi trạng thái cuối khi mất lease


# --- Kết quả một phần cho dead letter ---


def test_partial_answer_lists_finished_and_unfinished_branches(monkeypatch):
    h = topo.make_harness()
    real = h.coordinator._start_child

    def start_child(assignment):
        if assignment.target_agent_id == topo.KB:
            raise RuntimeError("FIXTURE lỗi ngoài graph con (tạo run con)")
        return real(assignment)

    monkeypatch.setattr(h.coordinator, "_start_child", start_child)
    parent = topo.start(h)
    with pytest.raises(RuntimeError):
        h.coordinator.dispatch_pending(parent.run_id)

    output = h.coordinator.partial_answer(parent.run_id, "FIXTURE ghi chú dừng sớm")
    assert output["summary"].splitlines() == [
        "FIXTURE ghi chú dừng sớm", f"Kết quả từ {topo.SHAREPOINT}: FIXTURE metrics done", f"Chưa xong: {topo.KB}."]
    assert output["report"]["limitations"] == ["FIXTURE ghi chú dừng sớm"]
    assert h.runs.get(parent.run_id).status == "waiting_children"  # chỉ đọc, không ghi


def test_partial_answer_is_none_when_nothing_finished(monkeypatch):
    h = topo.make_harness()
    monkeypatch.setattr(h.coordinator, "_start_child", lambda assignment: (_ for _ in ()).throw(RuntimeError("x")))
    parent = topo.start(h)
    with pytest.raises(RuntimeError):
        h.coordinator.dispatch_pending(parent.run_id)
    assert h.coordinator.partial_answer(parent.run_id, "FIXTURE") is None
