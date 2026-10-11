"""Kế hoạch của run — plan & execute (Spec 042) trên graph hợp nhất với port giả.

- Agent bind tool `plan_update` (Spec 062 sửa đổi 10/10/2026) gọi tool → run chờ con người duyệt (proposal `plan.approval`),
  chưa giao việc nào.
- Duyệt / sửa rồi duyệt (bản sửa là bản được duyệt) / yêu cầu lập lại (có giới hạn) / từ chối.
- Không có cổng: giao việc trước khi có kế hoạch hoặc ngoài kế hoạch vẫn chạy (không gắn bước, không có thẻ bước).
- Kế hoạch đã duyệt vào context kèm trạng thái từng bước (lỗi → giao lại vẫn trong bước đó; kết quả một phần).
- Bản sửa đổi giữa chừng: đổi bước/agent → duyệt lại; chỉ đổi câu chữ → áp dụng ngay.
- Agent không bind tool `plan_update` giữ nguyên hành vi, lời gọi kế hoạch bị trả lại.

Mọi ID/nội dung là FIXTURE tổng hợp; port giả, không gọi DB/model thật.
"""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime.planning import (
    PlanPolicy, child_outcome, link_delegations, plan_diff, step_statuses, validate_plan,
)
from harness.runtime.types import (
    PLAN_APPROVAL_ACTION, ChildResult, DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome,
    ModelContext, PartialResult, PlanAttempt, PlanContent, PlanProposalOutcome, PlanState, PlanStep, PlanVersion,
)

COORD, SP, KB = topo.COORDINATOR, topo.SHAREPOINT, topo.KB


class Proposals:
    def __init__(self) -> None:
        self.recorded: list[dict[str, Any]] = []

    def record_proposal(self, run, proposal) -> None:
        self.recorded.append(proposal)


class Plans:
    def __init__(self) -> None:
        self.saved: dict[str, dict[str, Any]] = {}

    def save(self, run, plan) -> None:
        self.saved[run.run_id] = plan


def _plan(title: str = "FIXTURE kế hoạch điều tra", steps: list[PlanStep] | None = None) -> PlanProposalOutcome:
    return PlanProposalOutcome(
        title=title, scope="FIXTURE phạm vi",
        steps=steps or [PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP, expected_output="số liệu"),
                        PlanStep(step_id="s2", title="FIXTURE tìm evidence", agent_ref=KB, expected_output="evidence"),
                        PlanStep(step_id="s3", title="FIXTURE tổng hợp", agent_ref=None)],
        assumptions=["FIXTURE giả định"], open_questions=["FIXTURE câu hỏi mở"])


def _delegate(*items: tuple[str, str, str | None]) -> DelegateOutcome:
    return DelegateOutcome(assignments=[DelegationRequest(
        delegation_key=key, target_agent_id=target, objective=f"FIXTURE việc {key}", allowed_scope_ref="x",
        plan_step_id=step) for key, target, step in items])


def _both(_: ModelContext) -> DelegateOutcome:
    return _delegate(("metrics", SP, "s1"), ("knowledge", KB, "s2"))


def make(script: dict, *, max_revisions: int = 3, planning: bool = True, investigate_gate: bool = False):
    journal: list[str] = []
    base = {(SP, "act"): topo.sharepoint_act, (KB, "act"): topo.kb_act}
    model = topo.FakeModel(journal, base | script)
    checkpointer = InMemorySaver()
    common = dict(model=model, checkpointer=checkpointer, effect=topo.FakeEffectPort(),
                  effect_catalog=topo.FIXTURE_CATALOG)
    # `planning` = agent bind tool `plan_update` (runner: `plan_policy_for`).
    policy = PlanPolicy(delegates=(SP, KB), max_revisions=max_revisions) if planning else None
    graphs = {COORD: build_agent_graph(**common, planning=policy),
              SP: build_agent_graph(**common, metrics=topo.FakeMetricsPort()),
              KB: build_agent_graph(**common, knowledge=topo.FakeKnowledgePort())}
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    proposals, plans = Proposals(), Plans()
    counter = iter(range(1, 1000))
    coordinator = Coordinator(coordinator_agent_id=COORD, graphs=graphs, runs=runs, assignments=assignments,
                              proposals=proposals, new_id=lambda prefix: f"{prefix}_{next(counter)}",
                              delegates={COORD: (SP, KB)}, investigate_gate=investigate_gate, plans=plans)
    return type("H", (), dict(coordinator=coordinator, model=model, runs=runs, assignments=assignments,
                              proposals=proposals, plans=plans))


def start(h):
    return h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE điều tra",
                                   scope_ref="FIXTURE_scope")


def decide(h, run_id: str, choice: str, comment: str | None = None, plan: PlanContent | None = None):
    run = h.runs.get(run_id)
    return h.coordinator.decide(run_id, DecisionInput(choice=choice, proposal_revision=run.proposal["revision"],
                                                      comment=comment, plan=plan))


def finish_children(h, run_id: str):
    h.coordinator.dispatch_pending(run_id)
    return h.runs.get(run_id)


# --- Kiểm kế hoạch (hàm thuần) ---


def test_plan_content_validation_rejects_duplicate_ids_empty_and_too_many_steps():
    with pytest.raises(ValueError):
        PlanContent(title="FIXTURE", steps=[PlanStep(step_id="a", title="x"), PlanStep(step_id="a", title="y")])
    with pytest.raises(ValueError):
        PlanContent(title="FIXTURE", steps=[])
    with pytest.raises(ValueError):
        PlanContent(title="FIXTURE", steps=[PlanStep(step_id=f"s{i}", title="x") for i in range(13)])
    with pytest.raises(ValueError):
        PlanContent(title="FIXTURE", steps=[PlanStep(step_id="a", title="   ")])
    with pytest.raises(ValueError):
        PlanStep(step_id="bước 1", title="x")  # step_id không có khoảng trắng
    with pytest.raises(ValueError):
        DecisionInput(choice="revise", proposal_revision=1, comment="x",
                      plan=PlanContent(title="FIXTURE", steps=[PlanStep(step_id="a", title="x")]))


def test_validate_plan_checks_agent_refs_and_normalizes_self():
    content = PlanContent(title="FIXTURE", steps=[PlanStep(step_id="a", title="x", agent_ref=COORD),
                                                  PlanStep(step_id="b", title="y", agent_ref=SP),
                                                  PlanStep(step_id="c", title="z", agent_ref="FIXTURE_other")])
    cleaned, errors = validate_plan(content, agent_id=COORD, allowed=[COORD, SP])
    assert cleaned.steps[0].agent_ref is None and cleaned.steps[1].agent_ref == SP
    assert len(errors) == 1 and "FIXTURE_other" in errors[0]


def test_plan_diff_structural_vs_wording():
    old = _plan()
    wording = _plan(title="FIXTURE tiêu đề mới")
    assert not plan_diff(old, wording).structural
    retitled = _plan(steps=[*_plan().steps[:2], PlanStep(step_id="s3", title="FIXTURE tổng hợp kỹ hơn")])
    diff = plan_diff(old, retitled)
    assert diff.changed == ["s3"] and not diff.structural
    reassigned = _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=KB), *_plan().steps[1:]])
    assert plan_diff(old, reassigned).reassigned == ["s1"] and plan_diff(old, reassigned).structural
    added = _plan(steps=[*_plan().steps, PlanStep(step_id="s4", title="FIXTURE thêm")])
    assert plan_diff(old, added).added == ["s4"]
    reordered = _plan(steps=[_plan().steps[1], _plan().steps[0], _plan().steps[2]])
    assert plan_diff(old, reordered).reordered


def test_link_delegations_explicit_auto_and_off_plan():
    plan = _plan()
    linked, unmatched = link_delegations(plan, [{"target_agent_id": SP, "plan_step_id": None, "delegation_key": "k"}])
    assert linked[0]["plan_step_id"] == "s1" and not unmatched
    # Không có cổng (Spec 062 sửa đổi 10/10): việc không khớp bước vẫn giữ trong danh sách, không gắn bước.
    linked, unmatched = link_delegations(plan, [{"target_agent_id": KB, "plan_step_id": "s1", "delegation_key": "k"}])
    assert unmatched == [KB] and linked == [{"target_agent_id": KB, "plan_step_id": None, "delegation_key": "k"}]
    linked, unmatched = link_delegations(plan, [{"target_agent_id": COORD, "plan_step_id": "s3", "delegation_key": "k"},
                                                {"target_agent_id": SP, "plan_step_id": None, "delegation_key": "m"}])
    assert unmatched == [COORD] and [item["plan_step_id"] for item in linked] == [None, "s1"]


def test_step_statuses_retry_partial_self_steps_and_failure():
    plan = _plan()
    results = {"a1": ChildResult(assignment_id="x1", delegation_key="a1", child_run_id="r1", agent_id=SP,
                                 status="failed"),
               "a2": ChildResult(assignment_id="x2", delegation_key="a2", child_run_id="r2", agent_id=SP,
                                 status="succeeded"),
               "b1": ChildResult(assignment_id="x3", delegation_key="b1", child_run_id="r3", agent_id=KB,
                                 status="succeeded", partial=PartialResult(reason="budget_exhausted",
                                                                           budget="run_steps"))}
    outcome = lambda key: child_outcome(results.get(key))  # noqa: E731
    first = [PlanAttempt(step_id="s1", delegation_key="a1", target_agent_id=SP)]
    assert [s.status for s in step_statuses(plan, first, outcome, run_status="running")] == [
        "failed", "pending", "pending"]
    retried = [*first, PlanAttempt(step_id="s1", delegation_key="a2", target_agent_id=SP),
               PlanAttempt(step_id="s2", delegation_key="b1", target_agent_id=KB)]
    statuses = step_statuses(plan, retried, outcome, run_status="running")
    # Giao lại sau lỗi vẫn là bước s1 (2 lần giao); s2 kết quả một phần; s3 (tự làm) là bước đang làm.
    assert [(s.status, s.attempts) for s in statuses] == [("done", 2), ("partial", 1), ("in_progress", 0)]
    assert step_statuses(plan, retried, outcome, run_status="succeeded")[2].status == "done"
    running = [PlanAttempt(step_id="s1", delegation_key="zz", target_agent_id=SP)]
    assert step_statuses(plan, running, outcome, run_status="failed")[0].status == "failed"


def test_self_step_before_delegated_step_is_done_once_later_step_starts():
    plan = _plan(steps=[PlanStep(step_id="read", title="FIXTURE tự đọc"),
                        PlanStep(step_id="ask", title="FIXTURE giao", agent_ref=SP)])
    assert [s.status for s in step_statuses(plan, [], lambda _: "running", run_status="running")] == [
        "in_progress", "pending"]
    attempts = [PlanAttempt(step_id="ask", delegation_key="k", target_agent_id=SP)]
    assert [s.status for s in step_statuses(plan, attempts, lambda _: "running", run_status="running")] == [
        "done", "in_progress"]


# --- Luồng trên graph ---


def test_plan_waits_for_approval_before_any_delegation_then_executes_per_plan():
    seen: list[ModelContext] = []

    def coordinator(ctx: ModelContext):
        seen.append(ctx)
        if ctx.plan is None:
            return _plan()
        if not ctx.child_results:
            return _both(ctx)
        return FinalOutcome(summary="FIXTURE xong theo kế hoạch")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert h.assignments.rows == {}  # chưa giao việc trước khi kế hoạch được duyệt
    (proposal,) = h.proposals.recorded
    assert proposal["action"] == PLAN_APPROVAL_ACTION and proposal["proposal_id"] == f"{run.run_id}:plan"
    assert proposal["payload"]["allowed_agents"] == [COORD, SP, KB]
    assert run.wait_id == proposal["proposal_id"] and run.wait_revision == 1
    assert run.output["question"].splitlines()[1:4] == [
        "Phạm vi: FIXTURE phạm vi", f"1. FIXTURE đọc số liệu — {SP}", f"2. FIXTURE tìm evidence — {KB}"]
    assert h.plans.saved[run.run_id]["status"] == "proposed"
    assert seen[0].planning.approval == "required" and seen[0].plan is None

    decided = decide(h, run.run_id, "approve")
    assert decided.status == "waiting_children"
    assert {a.target_agent_id for a in h.assignments.rows.values()} == {SP, KB}
    context = seen[-1]
    assert context.phase == "plan_decided" and context.plan.status == "approved"
    assert [s.status for s in context.plan.steps] == ["pending", "pending", "pending"]  # lượt này mới giao việc
    saved = h.plans.saved[run.run_id]
    assert [a["step_id"] for a in saved["attempts"]] == ["s1", "s2"]

    done = finish_children(h, run.run_id)
    assert done.status == "succeeded"
    final_ctx = seen[-1]
    assert [s.status for s in final_ctx.plan.steps] == ["done", "done", "in_progress"]


def test_edited_plan_is_the_approved_one():
    seen: list[ModelContext] = []

    def coordinator(ctx: ModelContext):
        seen.append(ctx)
        if ctx.plan is None:
            return _plan()
        if not ctx.child_results:
            return _delegate(("metrics", SP, "only"))
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    edited = PlanContent(title="FIXTURE bản người duyệt sửa", steps=[
        PlanStep(step_id="only", title="FIXTURE chỉ đọc số liệu", agent_ref=SP),
        PlanStep(step_id="sum", title="FIXTURE tổng hợp")], assumptions=["FIXTURE giả định mới"])
    decided = decide(h, run.run_id, "approve", plan=edited)
    assert decided.status == "waiting_children"
    ctx = seen[-1]
    assert ctx.plan.edited and ctx.plan.title == "FIXTURE bản người duyệt sửa"
    assert [s.step_id for s in ctx.plan.steps] == ["only", "sum"] and "SỬA" in ctx.feedback
    (assignment,) = h.assignments.rows.values()
    assert assignment.target_agent_id == SP
    assert finish_children(h, run.run_id).status == "succeeded"
    assert h.plans.saved[run.run_id]["approved"]["edited"] is True


def test_reject_with_reason_revises_and_rounds_are_bounded():
    def coordinator(ctx: ModelContext):
        return _plan(title=f"FIXTURE bản {len([c for c in h.model.calls if c.agent_id == COORD])}")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator}, max_revisions=2)
    run = start(h)
    assert h.proposals.recorded[-1]["payload"]["revision_of"] is None  # bản đầu
    first = decide(h, run.run_id, "revise", "FIXTURE thiếu bước kiểm chứng")
    assert (first.status, first.wait_revision) == ("waiting_human", 2)  # bản mới = revision 2 của cùng proposal
    # AB-20: bản lập lại ghi là bản sửa của bản vừa bị yêu cầu sửa (chưa có bản duyệt nên không có diff).
    payload = h.proposals.recorded[-1]["payload"]
    assert (payload["revision_of"], payload["diff"]) == (1, None)
    assert "yêu cầu sửa bản 1 (bản 2)" in first.output["question"]
    assert "FIXTURE thiếu bước kiểm chứng" in h.model.calls[-1].feedback
    assert h.model.calls[-1].planning.revisions_left == 1
    second = decide(h, run.run_id, "revise", "FIXTURE vẫn thiếu")
    assert second.wait_revision == 3
    stopped = decide(h, run.run_id, "revise", "FIXTURE lần ba")
    assert stopped.status == "succeeded" and stopped.output["plan"] == "not_approved"
    assert h.assignments.rows == {}
    assert h.plans.saved[run.run_id]["status"] == "not_approved"


def test_reject_stops_without_delegation():
    h = make({(COORD, "act"): lambda ctx: _plan()})
    run = start(h)
    done = decide(h, run.run_id, "reject", "FIXTURE không cần")
    assert done.status == "succeeded" and done.output["plan"] == "rejected"
    assert h.assignments.rows == {} and len(h.model.calls) == 1


def test_delegation_without_plan_is_not_blocked():
    """Spec 062 (sửa đổi 10/10/2026): không có cổng — agent bind `plan_update` mà giao nhiều việc không lập kế hoạch thì việc vẫn
    chạy; không có kế hoạch, không có phiếu, không có thẻ bước."""
    def coordinator(ctx: ModelContext):
        if not ctx.child_results:
            return _both(ctx)
        return FinalOutcome(summary="FIXTURE xong không kế hoạch")

    h = make({(COORD, "act"): coordinator})
    run = start(h)
    assert run.status == "waiting_children" and h.proposals.recorded == []
    assert {a.target_agent_id for a in h.assignments.rows.values()} == {SP, KB}
    assert finish_children(h, run.run_id).status == "succeeded"
    assert run.run_id not in h.plans.saved


def test_single_domain_request_needs_no_plan():
    def coordinator(ctx: ModelContext):
        if not ctx.child_results:
            return _delegate(("metrics", SP, None))
        return FinalOutcome(summary="FIXTURE trả lời thẳng")

    h = make({(COORD, "act"): coordinator})
    run = start(h)
    assert run.status == "waiting_children" and h.proposals.recorded == []
    assert finish_children(h, run.run_id).status == "succeeded"
    assert run.run_id not in h.plans.saved


def test_off_plan_delegation_after_approval_runs_without_step_and_revision_needs_reapproval():
    def coordinator(ctx: ModelContext):
        if ctx.plan is None:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP)])
        if ctx.plan.revision == 1 and not ctx.child_results:
            return _delegate(("knowledge", KB, None))  # KB không có bước trong kế hoạch: vẫn chạy
        if ctx.plan.revision == 1:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP),
                                PlanStep(step_id="s2", title="FIXTURE tìm evidence", agent_ref=KB)])
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator, (COORD, "synthesize"): coordinator})
    run = start(h)
    decided = decide(h, run.run_id, "approve")
    assert decided.status == "waiting_children"
    (assignment,) = h.assignments.rows.values()
    assert assignment.target_agent_id == KB
    assert h.plans.saved[run.run_id]["attempts"] == []  # không gắn bước nào: không có thẻ bước
    revised = finish_children(h, run.run_id)
    # Bản sửa đổi thêm bước → phải duyệt lại (chế độ Duyệt kế hoạch).
    assert (revised.status, revised.wait_reason, revised.wait_revision) == ("waiting_human", "approval", 2)
    payload = h.proposals.recorded[-1]["payload"]
    assert payload["revision_of"] == 1 and payload["diff"]["added"] == ["s2"]
    assert decide(h, run.run_id, "approve").status == "succeeded"
    # Spec 062 (D22): bản 1 đã duyệt vẫn còn (history), bản 2 người duyệt là bản hiện hành.
    saved = h.plans.saved[run.run_id]
    assert [item["revision"] for item in saved["history"]] == [1] and saved["approved"]["revision"] == 2


def test_wording_only_revision_applies_without_reapproval():
    calls = {"n": 0}

    def coordinator(ctx: ModelContext):
        calls["n"] += 1
        if ctx.plan is None:
            return _plan()
        if ctx.plan.revision == 1:
            return _plan(title="FIXTURE tiêu đề rõ hơn")
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    done = decide(h, run.run_id, "approve")
    assert done.status == "succeeded" and len(h.proposals.recorded) == 1
    approved = h.plans.saved[run.run_id]["approved"]
    assert (approved["revision"], approved["approval"], approved["title"]) == (2, "not_required", "FIXTURE tiêu đề rõ hơn")
    assert [item["revision"] for item in h.plans.saved[run.run_id]["history"]] == [1]


def test_approving_plan_counts_as_investigate_confirmation():
    def coordinator(ctx: ModelContext):
        if ctx.plan is None:
            return _plan()
        if not ctx.child_results:
            return _both(ctx)
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator}, investigate_gate=True)
    run = start(h)
    decided = decide(h, run.run_id, "approve")
    assert decided.status == "waiting_children" and decided.wait_id is None


def test_retry_of_failed_child_stays_in_its_step():
    sp_calls = {"n": 0}

    def sharepoint(ctx: ModelContext):
        sp_calls["n"] += 1
        if sp_calls["n"] == 1:
            from harness.runtime.types import FailureOutcome
            return FailureOutcome(code="FIXTURE_lỗi", message="FIXTURE")
        return topo.sharepoint_act(ctx)

    def coordinator(ctx: ModelContext):
        if ctx.plan is None:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP),
                                PlanStep(step_id="s2", title="FIXTURE tổng hợp")])
        statuses = [s.status for s in ctx.plan.steps]
        if statuses[0] == "pending":
            return _delegate(("metrics", SP, "s1"))
        if statuses[0] == "failed":
            return _delegate(("metrics", SP, "s1"))  # cùng key: platform đổi key, vẫn là bước s1
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator, (SP, "act"): sharepoint})
    run = start(h)
    decide(h, run.run_id, "approve")
    done = finish_children(h, run.run_id)
    assert done.status == "succeeded"
    attempts = h.plans.saved[run.run_id]["attempts"]
    assert [(a["step_id"], a["delegation_key"]) for a in attempts] == [("s1", "metrics"), ("s1", "metrics#2")]


def test_agent_without_planning_is_unchanged_and_plan_proposal_is_refused():
    h = make({(COORD, "act"): lambda ctx: _both(ctx) if not ctx.child_results else FinalOutcome(summary="FIXTURE")},
             planning=False)
    run = start(h)
    assert run.status == "waiting_children"
    assert h.model.calls[0].planning is None and h.model.calls[0].plan is None
    assert finish_children(h, run.run_id).status == "succeeded"

    refused = make({(COORD, "act"): lambda ctx: _plan(), (COORD, "plan_decided"): lambda ctx: _plan()},
                   planning=False)
    run = start(refused)
    assert run.status == "failed" and run.failure["code"] == "plan_not_enabled"


def test_invalid_agent_in_plan_is_returned_to_model():
    def coordinator(ctx: ModelContext):
        if ctx.phase == "plan_decided":
            return _plan()
        return _plan(steps=[PlanStep(step_id="x", title="FIXTURE", agent_ref="FIXTURE_unknown")])

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert "FIXTURE_unknown" in h.model.calls[1].feedback
    assert len(h.proposals.recorded) == 1


def test_stale_decision_revision_is_rejected():
    h = make({(COORD, "act"): lambda ctx: _plan(), (COORD, "plan_decided"): lambda ctx: _plan()})
    run = start(h)
    decide(h, run.run_id, "revise", "FIXTURE sửa")
    from harness.coordination.orchestrator import StaleProposalRevision
    with pytest.raises(StaleProposalRevision):
        h.coordinator.decide(run.run_id, DecisionInput(choice="approve", proposal_revision=1))


# --- Tool `plan` thay khối `planning` (Spec 062 sửa đổi 10/10/2026) ---


def test_template_rejects_planning_block_and_runtime_has_no_planning():
    from agents.registry import AgentConfig
    from template.model import AgentMember
    from template.runtime import agent_config

    base = dict(member_id="fixture-lead", display_name="FIXTURE", position="FIXTURE", supervisor_role="fixture-role",
                model_ref="fixture-model", instructions="FIXTURE", delegates=("fixture-a",))
    with pytest.raises(ValueError):
        AgentMember(**base, planning={"mode": "required", "min_steps": 2})
    config = agent_config(AgentMember(**base, tools=("plan_update",)), revision=1)
    assert config.planning is None and "planning" not in config.model_dump(mode="json")
    # Snapshot pin trước sửa đổi: khối `planning` cũ vẫn đọc được và giữ nguyên (config_version không đổi).
    legacy = {**config.model_dump(mode="json"), "planning": {"mode": "required", "min_steps": 2}}
    parsed = AgentConfig.model_validate(legacy)
    assert parsed.model_dump(mode="json") == legacy


def test_runner_policy_follows_plan_tool_binding():
    from agents.registry import AgentConfig
    from harness.coordination.runner import plan_policy_for
    from template.model import AgentMember
    from template.runtime import agent_config

    member = AgentMember(member_id="fixture-lead", display_name="FIXTURE", position="FIXTURE",
                         supervisor_role="fixture-role", model_ref="fixture-model", instructions="FIXTURE",
                         delegates=("fixture-a", "fixture-b"), tools=("plan_update",))
    policy = plan_policy_for(agent_config(member, revision=1))
    assert policy.allowed("fixture-lead") == ["fixture-lead", "fixture-a", "fixture-b"]
    unbound = agent_config(member.model_copy(update={"tools": ()}), revision=1)
    assert plan_policy_for(unbound) is None  # không bind tool `plan_update` → không lập kế hoạch được
    legacy = AgentConfig.model_validate({**unbound.model_dump(mode="json"), "planning": {"mode": "required"}})
    assert plan_policy_for(legacy) is not None  # run đang dở pin trước sửa đổi vẫn lập kế hoạch tới khi kết thúc
    off = AgentConfig.model_validate({**unbound.model_dump(mode="json"), "planning": {"mode": "off"}})
    assert plan_policy_for(off) is None


def test_with_removed_keeps_dropped_steps_across_revisions():
    """Spec 062 (D6): bản sửa đổi mang theo bước đã bỏ của các bản trước (thẻ gạch ngang); bước thêm lại thì ra khỏi."""
    from harness.runtime.planning import with_removed
    from harness.runtime.types import PlanVersion

    def version(steps: list[PlanStep], revision: int) -> PlanVersion:
        return PlanVersion(**_plan(steps=steps).model_dump(exclude={"outcome_kind"}), revision=revision)

    first = version(_plan().steps, 1)
    second = with_removed(version([first.steps[0], first.steps[2]], 2), first)
    assert [step.step_id for step in second.removed_steps] == ["s2"]
    third = with_removed(version([first.steps[2]], 3), second)
    assert [step.step_id for step in third.removed_steps] == ["s2", "s1"]
    back = with_removed(version([first.steps[1], first.steps[2]], 4), third)
    assert [step.step_id for step in back.removed_steps] == ["s1"]
    assert with_removed(first, None) is first


def test_plan_view_history_takes_live_status_by_step_id():
    """Spec 062 (D22): bản đã áp dụng trước giữ nội dung của chính bản đó; trạng thái/luồng theo bước cùng step_id."""
    from task_services.plans import _history

    old = PlanVersion(title="FIXTURE v1", revision=1, approval="auto", steps=[
        PlanStep(step_id="s1", title="FIXTURE bước một", agent_ref=SP),
        PlanStep(step_id="s2", title="FIXTURE bước hai", agent_ref=KB)])
    plan = PlanState(plan_id="p", status="approved", history=[old], approved=PlanVersion(
        title="FIXTURE v2", revision=2, approval="auto", steps=[PlanStep(step_id="s1", title="FIXTURE đổi tên", agent_ref=SP)]))
    live = [{"step_id": "s1", "status": "done", "attempts": 1, "thread_ids": ["a1"]},
            {"step_id": "s2", "status": "in_progress", "attempts": 1, "thread_ids": ["a2"]}]
    (view,) = _history(plan, live)
    assert view["revision"] == 1 and view["removed_steps"] == []
    assert [(s["number"], s["title"], s["status"], s["thread_ids"]) for s in view["steps"]] == [
        (1, "FIXTURE bước một", "done", ["a1"]), (2, "FIXTURE bước hai", "in_progress", ["a2"])]
