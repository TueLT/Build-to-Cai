"""Kế hoạch của run — plan & execute (Spec 042) trên graph hợp nhất với port giả.

- Agent bật `planning` đề xuất kế hoạch → run chờ con người duyệt (proposal `plan.approval`), chưa giao việc nào.
- Duyệt / sửa rồi duyệt (bản sửa là bản được duyệt) / yêu cầu lập lại (có giới hạn) / từ chối.
- Cổng kế hoạch: `required` chặn giao việc/effect từ ngưỡng `min_steps`; sau khi duyệt, việc giao phải gắn một bước.
- Kế hoạch đã duyệt vào context kèm trạng thái từng bước (lỗi → giao lại vẫn trong bước đó; kết quả một phần).
- Bản sửa đổi giữa chừng: đổi bước/agent → duyệt lại; chỉ đổi câu chữ → áp dụng ngay.
- Agent không bật planning giữ nguyên hành vi.

Mọi ID/nội dung là FIXTURE tổng hợp; port giả, không gọi DB/model thật.
"""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime.planning import (
    PlanPolicy, child_outcome, gate_notice, link_delegations, plan_diff, step_statuses, validate_plan,
)
from harness.runtime.types import (
    PLAN_APPROVAL_ACTION, ChildResult, DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome,
    HumanRequestOutcome, ModelContext, PartialResult, PlanAttempt, PlanContent, PlanningConfig, PlanProposalOutcome,
    PlanStep, ToolRequestOutcome,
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


def make(script: dict, *, mode: str = "required", min_steps: int = 2, max_revisions: int = 3,
         explore: bool = True, planning: bool = True, investigate_gate: bool = False):
    journal: list[str] = []
    base = {(SP, "act"): topo.sharepoint_act, (KB, "act"): topo.kb_act}
    model = topo.FakeModel(journal, base | script)
    checkpointer = InMemorySaver()
    common = dict(model=model, checkpointer=checkpointer, effect=topo.FakeEffectPort(),
                  effect_catalog=topo.FIXTURE_CATALOG)
    policy = PlanPolicy(PlanningConfig(mode=mode, min_steps=min_steps, max_revisions=max_revisions,
                                       explore_before_plan=explore), delegates=(SP, KB)) if planning else None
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
    _, unmatched = link_delegations(plan, [{"target_agent_id": KB, "plan_step_id": "s1", "delegation_key": "k"}])
    assert unmatched == [KB]  # bước s1 giao cho SP, không phải KB
    _, unmatched = link_delegations(plan, [{"target_agent_id": COORD, "plan_step_id": "s3", "delegation_key": "k"}])
    assert unmatched == [COORD]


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


def test_gate_notice_thresholds():
    policy = PlanPolicy(PlanningConfig(mode="required", min_steps=2), delegates=(SP, KB))
    one = _delegate(("m", SP, None)).model_dump(mode="json")
    two = _both(None).model_dump(mode="json")
    assert gate_notice(policy, {}, one) is None  # một việc giao: dưới ngưỡng, không cần kế hoạch
    assert gate_notice(policy, {}, two) is not None
    assert gate_notice(policy, {"child_results": {"a": {}}}, one) is not None  # việc thứ hai trong run
    effect = HumanRequestOutcome(wait_reason="approval", proposal=topo.fixture_proposal()).model_dump(mode="json")
    assert gate_notice(policy, {"child_results": {"a": {}}}, effect) is not None
    tool = ToolRequestOutcome(tool="retrieve_evidence", knowledge_query={"query": "x"}).model_dump(mode="json")
    assert gate_notice(policy, {}, tool) is None
    strict = PlanPolicy(PlanningConfig(mode="required", explore_before_plan=False))
    assert gate_notice(strict, {}, tool) is not None
    optional = PlanPolicy(PlanningConfig(mode="optional"), delegates=(SP, KB))
    assert gate_notice(optional, {}, two) is None
    assert gate_notice(None, {}, two) is None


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
    assert seen[0].planning.mode == "required" and seen[0].plan is None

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


def test_required_mode_blocks_multi_delegation_until_plan():
    def coordinator(ctx: ModelContext):
        if ctx.phase == "plan_decided" and ctx.plan is None:
            return _plan()  # sau khi bị chặn: lập kế hoạch
        if ctx.plan is None:
            return _both(ctx)
        if not ctx.child_results:
            return _delegate(("metrics", SP, None), ("knowledge", KB, None))  # platform tự gắn bước
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval") and h.assignments.rows == {}
    blocked = h.model.calls[1]
    assert blocked.phase == "plan_decided" and "kế hoạch" in blocked.feedback
    decide(h, run.run_id, "approve")
    assert [a["step_id"] for a in h.plans.saved[run.run_id]["attempts"]] == ["s1", "s2"]
    assert finish_children(h, run.run_id).status == "succeeded"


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


def test_agent_ignoring_plan_requirement_fails_after_notices():
    h = make({(COORD, "act"): _both, (COORD, "plan_decided"): _both})
    run = start(h)
    assert run.status == "failed" and run.failure["code"] == "plan_required"
    assert h.assignments.rows == {}


def test_off_plan_delegation_after_approval_is_blocked_and_revision_needs_reapproval():
    def coordinator(ctx: ModelContext):
        if ctx.plan is None:
            return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP)])
        if ctx.plan.status == "approved" and ctx.plan.revision == 1:
            if "không khớp" in (ctx.feedback or ""):
                return _plan(steps=[PlanStep(step_id="s1", title="FIXTURE đọc số liệu", agent_ref=SP),
                                    PlanStep(step_id="s2", title="FIXTURE tìm evidence", agent_ref=KB)])
            return _delegate(("knowledge", KB, None))  # KB không có bước trong kế hoạch
        if not ctx.child_results:
            return _delegate(("knowledge", KB, "s2"))
        return FinalOutcome(summary="FIXTURE xong")

    h = make({(COORD, "act"): coordinator, (COORD, "plan_decided"): coordinator})
    run = start(h)
    revised = decide(h, run.run_id, "approve")
    # Giao ngoài kế hoạch bị chặn; agent đề xuất bản sửa đổi (thêm bước) → phải duyệt lại.
    assert (revised.status, revised.wait_reason, revised.wait_revision) == ("waiting_human", "approval", 2)
    assert h.assignments.rows == {}
    payload = h.proposals.recorded[-1]["payload"]
    assert payload["revision_of"] == 1 and payload["diff"]["added"] == ["s2"]
    assert decide(h, run.run_id, "approve").status == "waiting_children"
    assert finish_children(h, run.run_id).status == "succeeded"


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


# --- Cấu hình Template (`planning`) ---


def test_template_planning_config_validation_and_runtime_mapping():
    from agents.registry import AgentConfig
    from template.model import AgentMember, Planning
    from template.runtime import agent_config

    with pytest.raises(ValueError):
        Planning(mode="always")
    with pytest.raises(ValueError):
        Planning(mode="required", min_steps=0)
    with pytest.raises(ValueError):
        Planning(mode="required", min_steps=13)
    with pytest.raises(ValueError):
        Planning(mode="required", max_revisions=0)
    base = dict(member_id="fixture-lead", display_name="FIXTURE", position="FIXTURE", supervisor_role="fixture-role",
                model_ref="fixture-model", instructions="FIXTURE", delegates=("fixture-a",))
    plain = AgentMember(**base)
    assert "planning" not in plain.model_dump(mode="json")  # không khai: nội dung/digest Template cũ không đổi
    assert agent_config(plain, revision=1).planning is None
    off = AgentMember(**base, planning=Planning(mode="off"))
    assert agent_config(off, revision=1).planning is None  # off = không có chế độ kế hoạch
    on = AgentMember(**base, planning=Planning(mode="required", min_steps=3, explore_before_plan=False))
    config = agent_config(on, revision=1)
    assert config.planning == PlanningConfig(mode="required", min_steps=3, explore_before_plan=False)
    # Pin trong snapshot: field có mặt khi khai, vắng khi không khai (config_version của agent cũ không đổi).
    dumped = config.model_dump(mode="json")
    assert dumped["planning"]["mode"] == "required" and AgentConfig.model_validate(dumped).planning == config.planning
    assert "planning" not in agent_config(plain, revision=1).model_dump(mode="json")


def test_runner_policy_uses_agent_delegates():
    from harness.coordination.runner import plan_policy_for
    from template.model import AgentMember, Planning
    from template.runtime import agent_config

    member = AgentMember(member_id="fixture-lead", display_name="FIXTURE", position="FIXTURE",
                         supervisor_role="fixture-role", model_ref="fixture-model", instructions="FIXTURE",
                         delegates=("fixture-a", "fixture-b"), planning=Planning(mode="optional"))
    policy = plan_policy_for(agent_config(member, revision=1))
    assert policy.allowed("fixture-lead") == ["fixture-lead", "fixture-a", "fixture-b"]
    assert plan_policy_for(agent_config(member.model_copy(update={"planning": None}), revision=1)) is None
