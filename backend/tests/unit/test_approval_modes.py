"""Chế độ duyệt theo request (Spec 054 §1, §2; slice 2) trên graph hợp nhất với port giả.

- `auto`: kế hoạch (và bản sửa đổi) agent gửi bằng tool `plan_update` tự áp dụng — không proposal `plan.approval`, không wait;
  bản ghi `approval: auto`; cổng "có điều tra không?" bỏ qua; run con nhận cùng chế độ.
- `plan_first` (và state không có chế độ — checkpoint cũ): hành vi của Spec 042.
- Chỉ dẫn platform theo chế độ: `auto` nêu giả định thay vì hỏi lại; câu chữ kế hoạch "áp dụng ngay" / "chờ duyệt".
- Slice 2 chưa có bộ duyệt tự động: effect ở `auto` vẫn chờ requester.

Mọi ID/nội dung là FIXTURE tổng hợp; port giả, không gọi DB/model thật.
"""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from test_plan_and_execute import COORD, KB, SP, Plans, Proposals, _both, _delegate, _plan, finish_children
from harness.coordination.approval_mode import APPROVAL_MODES, DEFAULT_APPROVAL_MODE
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime.native_protocol import _planning_rules
from harness.runtime.openai_model import _planning_block
from harness.runtime.planning import AUTO_MODE_RULE, PlanPolicy, approval_mode_rule
from harness.runtime.types import (
    PLAN_APPROVAL_ACTION, FinalOutcome, ModelContext, PlanningOption, PlanStep,
)


def make(script: dict, *, mode: str | None, planning: bool = True, investigate_gate: bool = False):
    journal: list[str] = []
    base = {(SP, "act"): topo.sharepoint_act, (KB, "act"): topo.kb_act}
    model = topo.FakeModel(journal, base | script)
    common = dict(model=model, checkpointer=InMemorySaver(), effect=topo.FakeEffectPort(),
                  effect_catalog=topo.FIXTURE_CATALOG)
    # `planning` = agent bind tool `plan_update` (Spec 062 sửa đổi 10/10/2026).
    policy = PlanPolicy(delegates=(SP, KB)) if planning else None
    graphs = {COORD: build_agent_graph(**common, planning=policy),
              SP: build_agent_graph(**common, metrics=topo.FakeMetricsPort()),
              KB: build_agent_graph(**common, knowledge=topo.FakeKnowledgePort())}
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    proposals, plans = Proposals(), Plans()
    asked: list[str] = []

    def modes(run_id: str) -> str:
        asked.append(run_id)
        return mode

    counter = iter(range(1, 1000))
    coordinator = Coordinator(coordinator_agent_id=COORD, graphs=graphs, runs=runs, assignments=assignments,
                              proposals=proposals, new_id=lambda prefix: f"{prefix}_{next(counter)}",
                              delegates={COORD: (SP, KB)}, investigate_gate=investigate_gate, plans=plans,
                              approval_modes=modes if mode is not None else None)
    return type("H", (), dict(coordinator=coordinator, model=model, runs=runs, assignments=assignments,
                              proposals=proposals, plans=plans, asked=asked))


def start(h):
    return h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE điều tra",
                                   scope_ref="FIXTURE_scope")


def test_modes_and_default():
    assert APPROVAL_MODES == ("auto", "plan_first") and DEFAULT_APPROVAL_MODE == "auto"


def test_auto_applies_plan_tool_call_without_proposal_or_wait():
    seen: list[ModelContext] = []

    def coordinator(ctx: ModelContext):
        seen.append(ctx)
        if ctx.plan is None:
            return _plan()  # lời gọi tool `plan_update`
        if not ctx.child_results:
            return _both(ctx)
        return FinalOutcome(summary="FIXTURE xong theo kế hoạch")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator}, mode="auto")
    run = start(h)
    # Kế hoạch tự áp dụng: không proposal, việc được giao ngay ở lượt sau.
    assert seen[0].approval_mode == "auto" and seen[0].planning.approval == "auto"
    assert run.status == "waiting_children" and h.proposals.recorded == []
    saved = h.plans.saved[run.run_id]
    assert saved["status"] == "approved" and saved["pending"] is None
    assert (saved["approved"]["revision"], saved["approved"]["approval"]) == (1, "auto")
    assert [a["step_id"] for a in saved["attempts"]] == ["s1", "s2"]
    applied = seen[1]
    assert applied.phase == "plan_decided" and "áp dụng ngay" in applied.feedback
    assert applied.planning.approval == "auto" and applied.plan.status == "approved"
    assert finish_children(h, run.run_id).status == "succeeded"
    # Run con nhận cùng chế độ (đọc qua request gốc).
    child_contexts = [ctx for ctx in h.model.calls if ctx.agent_id in (SP, KB)]
    assert child_contexts and all(ctx.approval_mode == "auto" for ctx in child_contexts)
    assert len(h.asked) == 3  # run gốc + 2 run con


def test_auto_structural_revision_applies_immediately():
    def coordinator(ctx: ModelContext):
        if ctx.plan is None:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP)])
        if ctx.plan.revision == 1:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP),
                                PlanStep(step_id="s2", title="FIXTURE tìm evidence", agent_ref=KB)])
        if not ctx.child_results:
            return _delegate(("knowledge", KB, "s2"))
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator}, mode="auto")
    run = start(h)
    assert run.status == "waiting_children" and h.proposals.recorded == []
    approved = h.plans.saved[run.run_id]["approved"]
    assert (approved["revision"], approved["approval"], approved["diff"]["added"]) == (2, "auto", ["s2"])
    # Spec 062 (D22): bản 1 giữ trong `history` (không bị ghi đè), mỗi bản có giờ gửi; bản sau không sớm hơn bản trước.
    (first,) = h.plans.saved[run.run_id]["history"]
    assert (first["revision"], [step["step_id"] for step in first["steps"]]) == (1, ["s1"])
    assert first["created_at"] and approved["created_at"] and first["created_at"] <= approved["created_at"]
    assert finish_children(h, run.run_id).status == "succeeded"


@pytest.mark.parametrize("mode", ["plan_first", None])
def test_plan_first_and_legacy_state_wait_for_plan_approval(mode):
    seen: list[ModelContext] = []

    def coordinator(ctx: ModelContext):
        seen.append(ctx)
        return _plan() if ctx.plan is None else FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator}, mode=mode)
    run = start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert [p["action"] for p in h.proposals.recorded] == [PLAN_APPROVAL_ACTION]
    assert seen[0].planning.approval == "required" and seen[0].approval_mode == mode


def test_auto_skips_investigate_gate_but_plan_first_keeps_it():
    def coordinator(ctx: ModelContext):
        return _delegate(("metrics", SP, None)) if not ctx.child_results else FinalOutcome(summary="FIXTURE xong")

    auto = make({(COORD, "act"): coordinator}, mode="auto", planning=False, investigate_gate=True)
    run = start(auto)
    assert run.status == "waiting_children"
    assert finish_children(auto, run.run_id).status == "succeeded"

    first = make({(COORD, "act"): coordinator}, mode="plan_first", planning=False, investigate_gate=True)
    waiting = start(first)
    assert (waiting.status, waiting.wait_reason) == ("waiting_human", "input")
    assert waiting.wait_id == f"{waiting.run_id}:investigate"


def test_auto_effect_still_waits_for_requester_in_slice_2():
    """Chưa có bộ duyệt tự động (slice 3): effect ở `auto` vẫn thành proposal chờ requester."""
    h = make({(COORD, "act"): topo.plan_delegate, (COORD, "synthesize"): topo.synthesize_ok},
             mode="auto", planning=False)
    run = start(h)
    run = finish_children(h, run.run_id) if run.status == "waiting_children" else run
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert h.proposals.recorded and h.proposals.recorded[-1]["action"] != PLAN_APPROVAL_ACTION


def _context(mode: str | None, approval: str = "required") -> ModelContext:
    return ModelContext(run_id="FIXTURE_run", agent_id=COORD, phase="act", objective="FIXTURE", scope_ref="FIXTURE",
                        approval_mode=mode,
                        planning=PlanningOption(revisions_left=3, approval=approval))


def test_platform_rule_states_assumptions_only_in_auto():
    assert approval_mode_rule(_context("auto")) == AUTO_MODE_RULE
    assert "giả định" in AUTO_MODE_RULE and "mơ hồ" in AUTO_MODE_RULE
    assert approval_mode_rule(_context("plan_first")) == "" and approval_mode_rule(_context(None)) == ""


@pytest.mark.parametrize("rules", [_planning_block, _planning_rules])
def test_planning_text_follows_approval(rules):
    auto = rules(_context("auto", "auto"))
    required = rules(_context("plan_first"))
    assert "áp dụng ngay" in auto and "run dừng chờ requester duyệt" not in auto
    assert "run dừng chờ requester duyệt" in required and "phải duyệt lại" in required
