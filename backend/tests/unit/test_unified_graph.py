"""Graph hợp nhất (Spec 015): citation của con, evidence ở run gốc, cổng điều tra, budget cây.

Dùng harness in-memory của `test_harness_topology` (port giả, dữ liệu FIXTURE tổng hợp). Integration
trên PostgreSQL + Template: `tests/integration/test_unified_graph_flow.py`.
"""

import test_harness_topology as topo
from harness.coordination.graphs import TREE_BUDGET_EXCEEDED, thread_config
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome, ModelContext, Observation, Report,
)

KB_SOURCE = topo.FIXTURE_KB_SOURCE.source_id
METRIC_SOURCE = topo.FIXTURE_METRIC_SOURCE.source_id
GHOST = "FIXTURE_source_not_returned_in_tree"


def kb_final_with_citations(ctx: ModelContext):
    if not ctx.knowledge_results:
        return topo.kb_act(ctx)
    return FinalOutcome(summary="FIXTURE kb done", report=Report(
        observations=[Observation(statement="FIXTURE định nghĩa (mock)", source_refs=[KB_SOURCE])],
        source_refs=[KB_SOURCE, GHOST]))


def root_report(*source_ids: str):
    return lambda ctx: FinalOutcome(summary="FIXTURE tổng hợp", report=Report(
        observations=[Observation(statement="FIXTURE quan sát (mock)", source_refs=list(source_ids))],
        source_refs=list(source_ids)))


# --- Kết quả con: summary + citation + evidence thô (Q15.12, acceptance 4) ---


def test_child_returns_only_citations_returned_in_its_tree_and_parent_may_cite_them():
    h = topo.make_harness({(topo.KB, "act"): kb_final_with_citations,
                           (topo.COORDINATOR, "synthesize"): root_report(KB_SOURCE, METRIC_SOURCE)})
    root = topo.run_to_approval(h)

    assert root.status == "succeeded"
    stored = h.coordinator_graph.get_state(thread_config(root.run_id)).values["child_results"]
    kb_branch = next(v for v in stored.values() if v["delegation_key"] == "knowledge")
    # Con cite cả ID không có trong cây của nó: chỉ ID thật sự được trả về đi lên cha.
    assert kb_branch["citations"] == [KB_SOURCE]
    assert kb_branch["knowledge_results"][0]["evidence"][0]["source_ref"]["source_id"] == KB_SOURCE
    assert root.output["report"]["source_refs"] == [KB_SOURCE, METRIC_SOURCE]


def test_parent_citing_source_not_returned_in_tree_is_repaired_then_failed():
    h = topo.make_harness({(topo.KB, "act"): kb_final_with_citations,
                           (topo.COORDINATOR, "synthesize"): root_report(KB_SOURCE, GHOST),
                           (topo.COORDINATOR, "repair"): root_report(GHOST)})
    root = topo.run_to_approval(h)

    assert root.status == "failed" and root.failure["code"] == "unsupported_claim"
    assert GHOST in root.failure["message"]
    assert h.model.phases(topo.COORDINATOR) == ["act", "synthesize", "repair"]


# --- Evidence rule report cuối chỉ ở run gốc, mọi run gốc (Q15.11, acceptance 5) ---


def test_agent_without_delegates_chatting_directly_is_checked_as_root():
    h = topo.make_harness({(topo.SHAREPOINT, "act"): lambda ctx: (
        topo.sharepoint_act(ctx) if not ctx.metrics_results else root_report(GHOST)(ctx)),
        (topo.SHAREPOINT, "repair"): root_report(GHOST)})
    root_of_sharepoint = Coordinator(coordinator_agent_id=topo.SHAREPOINT, graphs=h.graphs, runs=h.runs,
                                     assignments=h.assignments)
    run = root_of_sharepoint.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
                                       objective="FIXTURE chat trực tiếp", scope_ref="FIXTURE_scope")

    assert run.status == "failed" and run.failure["code"] == "unsupported_claim"
    assert h.model.phases(topo.SHAREPOINT) == ["act", "act", "repair"]


def test_child_final_report_is_not_checked_at_child_level():
    h = topo.make_harness({(topo.KB, "act"): lambda ctx: (
        topo.kb_act(ctx) if not ctx.knowledge_results else root_report(GHOST)(ctx)),
        (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE xong")})
    root = topo.run_to_approval(h)

    kb_run = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    assert kb_run.status == "succeeded" and kb_run.output["citations"] == []
    assert root.status == "succeeded"
    assert "repair" not in h.model.phases(topo.KB)


# --- Cổng điều tra chỉ ở run gốc (Q15.10, acceptance 7) ---


def test_investigate_gate_only_asks_at_root_even_when_child_delegates():
    def sharepoint_delegates(ctx: ModelContext):
        if not ctx.child_results:
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="nested", target_agent_id=topo.KB, objective="FIXTURE nhờ KB", allowed_scope_ref="x")])
        return FinalOutcome(summary="FIXTURE nested done")

    h = topo.make_harness({(topo.SHAREPOINT, "act"): sharepoint_delegates,
                           (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE xong")},
                          investigate_gate=True)
    root = topo.start(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "input")
    assert root.wait_id == f"{root.run_id}:investigate"

    h.coordinator.reply(root.run_id, wait_id=root.wait_id, wait_revision=root.wait_revision,
                        actor_id=topo.FIXTURE_INITIATOR, text="Có")
    h.coordinator.dispatch_pending(root.run_id)

    runs = list(h.runs.rows.values())
    assert h.runs.get(root.run_id).status == "succeeded"
    # Run con (SHAREPOINT) delegate cho KB mà không hỏi lại requester.
    assert [r.wait_reason for r in runs if r.parent_run_id] == [None, None, None]
    assert {r.agent_id for r in runs if r.parent_run_id} == {topo.SHAREPOINT, topo.KB}


# --- Budget cả cây (Q15.13, acceptance 8) ---


class MemoryTreeBudget:
    """TreeBudgetPort in-memory: đếm theo run gốc (đi lên theo parent_run_id)."""

    def __init__(self, runs, limit):
        self.runs = runs
        self.limit = limit
        self.used: dict[str, int] = {}

    def consume(self, run_id):
        run = self.runs.get(run_id)
        while run.parent_run_id:
            run = self.runs.get(run.parent_run_id)
        if self.used.get(run.run_id, 0) >= self.limit:
            return False
        self.used[run.run_id] = self.used.get(run.run_id, 0) + 1
        return True


def test_tree_budget_exhausted_stops_whole_tree_with_clear_code():
    journal: list[str] = []
    runs = topo.FakeRunStore(journal)
    budget = MemoryTreeBudget(runs, limit=3)
    h = topo.make_harness(runs=runs, tree_budget=budget)
    root = topo.run_to_approval(h)

    # Lượt 1: coordinator giao việc; lượt 2–3: SHAREPOINT gọi tool rồi xong; KB không còn budget.
    kb_run = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    assert kb_run.status == "failed" and kb_run.failure["code"] == TREE_BUDGET_EXCEEDED
    assert root.status == "failed" and root.failure["code"] == TREE_BUDGET_EXCEEDED
    assert "3" in root.failure["message"]
    assert all(r.status in {"succeeded", "failed"} for r in h.runs.rows.values())
    assert budget.used[root.run_id] == 3
    assert len(h.model.calls) == 3 and h.effect.calls == []


def test_per_run_budget_still_applies_inside_tree_budget():
    looping = lambda ctx: HumanRequestOutcome(wait_reason="input", question="FIXTURE thêm?")
    runs = topo.FakeRunStore([])
    h = topo.make_harness({(topo.COORDINATOR, "act"): looping}, runs=runs, max_model_steps=1,
                          tree_budget=MemoryTreeBudget(runs, limit=100))
    run = topo.start(h)
    assert run.wait_reason == "input"
    again = h.coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                                actor_id=topo.FIXTURE_INITIATOR, text="thêm")
    assert again.status == "failed" and again.failure["code"] == "loop_budget_exceeded"
