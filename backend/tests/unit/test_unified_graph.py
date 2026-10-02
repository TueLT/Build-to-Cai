"""Graph hợp nhất (Spec 015): citation của con, evidence ở run gốc, cổng điều tra, budget cây.

Dùng harness in-memory của `test_harness_topology` (port giả, dữ liệu FIXTURE tổng hợp). Integration
trên PostgreSQL + Template: `tests/integration/test_unified_graph_flow.py`.
"""

import test_harness_topology as topo
from harness.coordination.graphs import thread_config
from harness.runtime.budget import InMemoryTreeBudget, TreeLimits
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


def test_parent_citing_source_not_returned_in_tree_is_repaired_then_finished_softly():
    h = topo.make_harness({(topo.KB, "act"): kb_final_with_citations,
                           (topo.COORDINATOR, "synthesize"): root_report(KB_SOURCE, GHOST),
                           (topo.COORDINATOR, "repair"): root_report(GHOST),
                           (topo.COORDINATOR, "finalize"): root_report(KB_SOURCE, GHOST)})
    root = topo.run_to_approval(h)

    # AB-14: còn vi phạm sau lượt sửa → lượt cuối không tool; claim trỏ nguồn không có bị bỏ kèm hạn chế.
    assert root.status == "succeeded" and root.output["partial"]["reason"] == "model_output_invalid"
    assert h.model.phases(topo.COORDINATOR) == ["act", "synthesize", "repair", "finalize"]
    assert GHOST in h.model.calls[-1].feedback  # lượt cuối biết vi phạm còn lại
    report = root.output["report"]
    assert report["observations"] == [] and report["source_refs"] == [KB_SOURCE]
    assert any(GHOST in item for item in report["limitations"])


def test_repair_feedback_names_violations_and_lists_citable_source_ids():
    """AB-05: lượt sửa nêu id sai và các source_id cite được (trước đây model phải đoán)."""
    h = topo.make_harness({(topo.KB, "act"): kb_final_with_citations,
                           (topo.COORDINATOR, "synthesize"): root_report(GHOST),
                           (topo.COORDINATOR, "repair"): root_report(KB_SOURCE)})
    root = topo.run_to_approval(h)

    assert root.status == "succeeded" and "partial" not in root.output
    repair = next(ctx for ctx in h.model.calls if ctx.phase == "repair")
    assert GHOST in repair.feedback and "source_id cite được" in repair.feedback
    assert KB_SOURCE in repair.feedback.split("source_id cite được", 1)[1]


def test_evidence_id_and_index_suffix_citations_resolve_to_source_id():
    """AB-05 (T6): model cite `evidence_id` hoặc `<source_id>:<n>` → quy đổi về source_id thật, không phải lượt sửa."""
    h = topo.make_harness({(topo.KB, "act"): kb_final_with_citations,
                           (topo.COORDINATOR, "synthesize"): root_report(f"{KB_SOURCE}:0", "FIXTURE_evidence")})
    root = topo.run_to_approval(h)

    assert root.status == "succeeded" and "repair" not in h.model.phases(topo.COORDINATOR)
    report = root.output["report"]
    assert report["observations"][0]["source_refs"] == [KB_SOURCE] and report["source_refs"] == [KB_SOURCE]


def test_citation_aliases_skip_ambiguous_and_unknown_ids():
    from harness.runtime.checks import citation_aliases, resolve_ref
    from harness.runtime.types import ChildResult, Evidence, KnowledgeResult

    def evidence(evidence_id: str, source) -> Evidence:
        return topo.FIXTURE_KNOWLEDGE_RESULT.evidence[0].model_copy(update={"evidence_id": evidence_id,
                                                                            "source_ref": source})

    other = topo.FIXTURE_KB_SOURCE.model_copy(update={"source_id": "FIXTURE_other_doc"})
    result = ChildResult(assignment_id="a", delegation_key="k", child_run_id="r", agent_id="x", status="succeeded",
                         knowledge_results=[
        KnowledgeResult(status="ok", query_id="q", evidence=[evidence("dup", topo.FIXTURE_KB_SOURCE),
                                                             evidence("dup", other),
                                                             evidence("only", other)])])
    aliases = citation_aliases([result])
    known = {KB_SOURCE, "FIXTURE_other_doc"}
    assert "dup" not in aliases and aliases["only"] == "FIXTURE_other_doc"
    assert resolve_ref("only:3", known, aliases) == "FIXTURE_other_doc"
    assert resolve_ref("dup", known, aliases) == "dup"  # mơ hồ: giữ nguyên để check chặn
    assert resolve_ref(GHOST + ":0", known, aliases) == GHOST + ":0"
    assert resolve_ref(KB_SOURCE, known, aliases) == KB_SOURCE


# --- Evidence rule report cuối chỉ ở run gốc, mọi run gốc (Q15.11, acceptance 5) ---


def test_agent_without_delegates_chatting_directly_is_checked_as_root():
    h = topo.make_harness({(topo.SHAREPOINT, "act"): lambda ctx: (
        topo.sharepoint_act(ctx) if not ctx.metrics_results else root_report(GHOST)(ctx)),
        (topo.SHAREPOINT, "repair"): root_report(GHOST)})
    root_of_sharepoint = Coordinator(coordinator_agent_id=topo.SHAREPOINT, graphs=h.graphs, runs=h.runs,
                                     assignments=h.assignments)
    run = root_of_sharepoint.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
                                       objective="FIXTURE chat trực tiếp", scope_ref="FIXTURE_scope")

    assert run.status == "succeeded" and run.output["partial"]["reason"] == "model_output_invalid"
    assert h.model.phases(topo.SHAREPOINT) == ["act", "act", "repair", "finalize"]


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


class MemoryTreeBudget(InMemoryTreeBudget):
    """TreeBudgetPort in-memory trên FakeRunStore: đếm theo run gốc (đi lên theo parent_run_id)."""

    def __init__(self, runs, limit, *, reserve_steps=0, tokens=None, seconds=None, reserve_tokens=0, clock=None):
        def root_of(run_id):
            run = runs.get(run_id)
            while run.parent_run_id:
                run = runs.get(run.parent_run_id)
            return run.run_id

        limits = TreeLimits(steps=limit, tokens=tokens, seconds=seconds, reserve_steps=reserve_steps,
                            reserve_tokens=reserve_tokens)
        super().__init__(limits, root_of, **({"clock": clock} if clock else {}))
        self.runs = runs

    @property
    def used(self) -> dict[str, int]:
        return {root: row.steps for root, row in self._rows.items()}


def test_tree_budget_exhausted_children_return_partial_and_root_still_answers():
    # Spec 036: hết budget cây không còn giết cả cây. Lượt 1: coordinator giao việc; 2: SHAREPOINT gọi tool; 3: lượt
    # cuối không tool của SHAREPOINT (chạm trần); KB không còn lượt → platform tự lập kết quả một phần; run gốc không
    # còn lượt → platform tổng hợp phần các nhánh đã có.
    journal: list[str] = []
    runs = topo.FakeRunStore(journal)
    budget = MemoryTreeBudget(runs, limit=3)
    h = topo.make_harness(runs=runs, tree_budget=budget)
    root = topo.run_to_approval(h)

    kb_run = next(r for r in h.runs.rows.values() if r.agent_id == topo.KB)
    sp_run = next(r for r in h.runs.rows.values() if r.agent_id == topo.SHAREPOINT)
    assert sp_run.status == "succeeded" and sp_run.output["partial"]["finished_by"] == "model"
    assert kb_run.status == "succeeded" and kb_run.output["partial"] == {
        "reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "platform"}
    assert root.status == "succeeded" and root.failure is None
    assert root.output["partial"] == {"reason": "budget_exhausted", "budget": "tree_steps", "finished_by": "platform"}
    assert f"FIXTURE kết quả một phần của {topo.SHAREPOINT}" in root.output["summary"]
    assert all(r.status == "succeeded" for r in h.runs.rows.values())
    assert budget.used[root.run_id] == 3
    assert len(h.model.calls) == 3 and h.effect.calls == []


def test_per_run_budget_still_applies_inside_tree_budget():
    looping = lambda ctx: HumanRequestOutcome(wait_reason="input", question="FIXTURE thêm?")
    runs = topo.FakeRunStore([])
    h = topo.make_harness({(topo.COORDINATOR, "act"): looping}, runs=runs, max_model_steps=2,
                          tree_budget=MemoryTreeBudget(runs, limit=100))
    run = topo.start(h)
    assert run.wait_reason == "input"
    again = h.coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                                actor_id=topo.FIXTURE_INITIATOR, text="thêm")
    # Lượt thứ hai là lượt cuối của run (không hỏi thêm được): run xong với kết quả một phần.
    assert again.status == "succeeded" and again.output["partial"]["budget"] == "run_steps"
    assert [c.phase for c in h.model.calls] == ["act", "finalize"]
