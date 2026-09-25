"""Duyệt một bước của run (Phase H, ADR 009 bổ sung 25/09/2026) trên harness với port giả.

- Agent xin duyệt (outcome `step_approval`): duyệt → chạy đúng hành động trong proposal; từ chối →
  không làm bước đó, agent nhận quyết định; yêu cầu sửa → ghi chú tới agent, xin lại thành revision
  mới của cùng proposal.
- Luật Template (corpus `requires_approval`) là sàn: truy xuất dừng chờ duyệt dù model không xin.
- Duyệt không cấp quyền: bước được duyệt vẫn qua kiểm quyền.

Mọi ID/nội dung là FIXTURE tổng hợp; port giả, không gọi DB/model thật.
"""

from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
import test_knowledge_router as kr
from harness.coordination.graphs import build_coordinator_graph, build_specialist_graph, thread_config
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.runtime.step_approval import action_key
from harness.runtime.types import (
    STEP_APPROVAL_ACTION, DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome, KnowledgeQuery,
    KnowledgeResult, ModelContext, StepApprovalOutcome, ToolRequestOutcome,
)


class Proposals:
    def __init__(self) -> None:
        self.recorded: list[dict[str, Any]] = []

    def record_proposal(self, run, proposal) -> None:
        self.recorded.append(proposal)


def _delegate() -> DelegateOutcome:
    return DelegateOutcome(assignments=[DelegationRequest(
        delegation_key="metrics", target_agent_id=topo.SHAREPOINT, objective="FIXTURE đọc số liệu",
        allowed_scope_ref="ignored")])


def _ask_delegate(_: ModelContext) -> StepApprovalOutcome:
    return StepApprovalOutcome(description="FIXTURE giao specialist đọc số liệu kho", reason="FIXTURE chưa rõ phạm vi",
                               action=_delegate())


def _decide(h, run_id: str, choice: str, comment: str | None = None):
    run = h.runs.get(run_id)
    return h.coordinator.decide(run_id, DecisionInput(choice=choice, proposal_revision=run.proposal["revision"],
                                                      comment=comment))


def _coordinator(overrides, proposals: Proposals | None = None):
    return topo.make_harness(overrides, proposals=proposals or Proposals())


# --- Agent xin duyệt (coordinator) ---


def test_agent_requested_step_approved_runs_exact_action_without_new_model_call():
    proposals = Proposals()
    h = _coordinator({(topo.COORDINATOR, "plan"): _ask_delegate,
                      (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE xong")}, proposals)
    run = topo.start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert h.assignments.rows == {}  # chưa giao việc trước khi được duyệt
    (proposal,) = proposals.recorded
    assert proposal["action"] == STEP_APPROVAL_ACTION and proposal["proposal_id"] == f"{run.run_id}:step:1"
    payload = proposal["payload"]
    assert (payload["origin"], payload["agent_id"], payload["summary"]) == (
        "agent_request", topo.COORDINATOR, "FIXTURE giao specialist đọc số liệu kho")
    assert payload["action"]["outcome_kind"] == "delegate" and run.output["question"].startswith("Agent ")

    decided = _decide(h, run.run_id, "approve")
    assert decided.status == "waiting_children"
    (assignment,) = h.assignments.rows.values()
    assert (assignment.target_agent_id, assignment.objective) == (topo.SHAREPOINT, "FIXTURE đọc số liệu")
    # Được duyệt thì chạy đúng hành động trong proposal: không có lượt model mới trước khi giao việc.
    assert h.model.phases(topo.COORDINATOR) == ["plan"]
    h.coordinator.dispatch_pending(run.run_id)
    assert h.runs.get(run.run_id).status == "succeeded"


def test_approved_delegate_step_counts_as_investigate_gate_confirmation():
    """Duyệt bước giao việc (người duyệt = requester) là xác nhận cổng "có điều tra không?": không hỏi lại."""
    h = topo.make_harness({(topo.COORDINATOR, "plan"): _ask_delegate,
                           (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE xong")},
                          proposals=Proposals(), investigate_gate=True)
    run = topo.start(h)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    decided = _decide(h, run.run_id, "approve")
    # Không có wait input của cổng điều tra: việc được giao ngay theo đúng hành động đã duyệt.
    assert decided.status == "waiting_children" and decided.wait_id is None
    assert len(h.assignments.rows) == 1
    h.coordinator.dispatch_pending(run.run_id)
    assert h.runs.get(run.run_id).status == "succeeded"


def test_investigate_gate_still_asks_when_delegation_was_not_an_approved_step():
    """Delegate trực tiếp (không qua bước được duyệt) vẫn qua cổng; bước duyệt không có hành động cũng vậy."""
    h = topo.make_harness({(topo.COORDINATOR, "plan"): lambda ctx: StepApprovalOutcome(
                               description="FIXTURE xem lại phạm vi", reason="FIXTURE chưa rõ"),
                           (topo.COORDINATOR, "step_decided"): lambda ctx: _delegate()},
                          proposals=Proposals(), investigate_gate=True)
    run = topo.start(h)
    asked = _decide(h, run.run_id, "approve")
    assert (asked.status, asked.wait_reason, asked.wait_id) == ("waiting_human", "input", f"{run.run_id}:investigate")
    assert h.assignments.rows == {}


def test_rejected_step_is_not_performed_and_agent_gets_decision():
    seen: list[ModelContext] = []

    def after_decision(ctx: ModelContext):
        seen.append(ctx)
        return FinalOutcome(summary="FIXTURE dừng theo quyết định")

    h = _coordinator({(topo.COORDINATOR, "plan"): _ask_delegate, (topo.COORDINATOR, "step_decided"): after_decision})
    run = topo.start(h)
    done = _decide(h, run.run_id, "reject", "FIXTURE không giao")
    assert done.status == "succeeded" and h.assignments.rows == {}
    (context,) = seen
    assert context.phase == "step_decided"
    assert "từ chối" in context.feedback and "FIXTURE không giao" in context.feedback


def test_agent_cannot_perform_rejected_action_directly():
    h = _coordinator({(topo.COORDINATOR, "plan"): _ask_delegate,
                      # Sau khi bị từ chối, model cố giao đúng việc đó mà không xin lại.
                      (topo.COORDINATOR, "step_decided"): lambda ctx: _delegate()})
    run = topo.start(h)
    done = _decide(h, run.run_id, "reject")
    assert done.status == "failed" and done.failure["code"] == "step_rejected"
    assert h.assignments.rows == {}
    # Được gọi lại đúng một lần kèm cảnh báo trước khi dừng.
    assert h.model.phases(topo.COORDINATOR) == ["plan", "step_decided", "step_decided"]
    assert "không được thực hiện lại" in h.model.calls[-1].feedback


def test_revise_comment_reaches_agent_and_new_request_is_next_revision():
    proposals = Proposals()
    feedback: list[str] = []

    def revised(ctx: ModelContext):
        feedback.append(ctx.feedback)
        return StepApprovalOutcome(description="FIXTURE chỉ đọc số liệu kho A", reason="FIXTURE đã thu hẹp",
                                   action=_delegate().model_copy(update={"assignments": [
                                       DelegationRequest(delegation_key="a", target_agent_id=topo.SHAREPOINT,
                                                         objective="FIXTURE chỉ kho A", allowed_scope_ref="x")]}))

    h = _coordinator({(topo.COORDINATOR, "plan"): _ask_delegate, (topo.COORDINATOR, "step_decided"): revised},
                     proposals)
    run = topo.start(h)
    again = _decide(h, run.run_id, "revise", "FIXTURE chỉ kho A thôi")
    assert again.status == "waiting_human" and h.assignments.rows == {}
    assert "FIXTURE chỉ kho A thôi" in feedback[0] and "yêu cầu sửa" in feedback[0]
    first, second = proposals.recorded
    assert (second["proposal_id"], second["revision"]) == (first["proposal_id"], 2)
    _decide(h, run.run_id, "approve")
    (assignment,) = h.assignments.rows.values()
    assert assignment.objective == "FIXTURE chỉ kho A"


def test_stale_revision_decision_is_rejected():
    h = _coordinator({(topo.COORDINATOR, "plan"): _ask_delegate})
    run = topo.start(h)
    from harness.coordination.orchestrator import StaleProposalRevision
    with pytest.raises(StaleProposalRevision):
        h.coordinator.decide(run.run_id, DecisionInput(choice="approve", proposal_revision=2))
    assert h.runs.get(run.run_id).status == "waiting_human" and h.assignments.rows == {}


# --- Luật Template: corpus cần duyệt (specialist) ---


class RecordingRouter:
    """Router thật của Template `_sample_b` (sổ tay `requires_approval`) + index giả, ghi lại lượt truy xuất."""

    def __init__(self, allowed: set[str]) -> None:
        self.index = kr.FakeIndex()
        self.router = kr.router(allowed, self.index)
        self.approved: list[frozenset[str]] = []

    def approval_targets(self, query, *, scope_ref):
        return self.router.approval_targets(query, scope_ref=scope_ref)

    def retrieve_evidence(self, query, *, scope_ref, approved_corpora=frozenset()):
        self.approved.append(approved_corpora)
        return self.router.retrieve_evidence(query, scope_ref=scope_ref, approved_corpora=approved_corpora)


def _retrieve() -> ToolRequestOutcome:
    return ToolRequestOutcome(tool="retrieve_evidence", knowledge_query=KnowledgeQuery(query="FIXTURE máy in"))


def _leaf(script, router: RecordingRouter, proposals: Proposals | None = None):
    journal, cp = [], InMemorySaver()
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    model = topo.FakeModel(journal, script)
    specialists = {kr.KB: build_specialist_graph(model=model, knowledge=router, retrieval_approvals=router,
                                                 checkpointer=cp)}
    coordinator = Coordinator(
        coordinator_agent_id=topo.COORDINATOR, specialist_graphs=specialists, runs=runs, assignments=assignments,
        coordinator_graph=build_coordinator_graph(model=model, effect=topo.FakeEffectPort(), checkpointer=cp),
        proposals=proposals if proposals is not None else Proposals())
    parent = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
                                   objective="FIXTURE điều tra", scope_ref="ROOT_SCOPE")
    coordinator.dispatch_pending(parent.run_id)
    (assignment,) = assignments.rows.values()
    return coordinator, parent, runs, assignments, model, runs.get(assignment.child_run_id)


def _plan_kb(_: ModelContext):
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key="kb", target_agent_id=kr.KB,
                                                          objective="FIXTURE tra sổ tay", allowed_scope_ref="x")])


def _script(kb_act):
    return {(topo.COORDINATOR, "plan"): _plan_kb,
            (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="FIXTURE tổng hợp"),
            (kr.KB, "act"): kb_act, (kr.KB, "step_decided"): kb_act}


def test_sensitive_corpus_retrieval_pauses_even_if_model_never_asks():
    def kb_act(ctx: ModelContext):
        if any(result.status == "ok" for result in ctx.knowledge_results):
            return FinalOutcome(summary="FIXTURE đã có đoạn sổ tay")
        return _retrieve()  # model không xin duyệt

    router, proposals = RecordingRouter({kr.HANDBOOK, kr.GLOSSARY}), Proposals()
    coordinator, parent, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    assert (child.status, child.wait_reason) == ("waiting_human", "approval")
    assert router.index.calls == [] and router.approved == []  # chưa truy xuất trước khi duyệt
    (proposal,) = proposals.recorded
    payload = proposal["payload"]
    assert (payload["origin"], payload["corpus_refs"]) == ("approval_rule", [kr.HANDBOOK])
    assert payload["action"]["tool"] == "retrieve_evidence" and child.proposal == proposal
    assert runs.get(parent.run_id).status == "waiting_children"

    coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert router.approved == [frozenset({kr.HANDBOOK})] and len(router.index.calls) == 1
    assert runs.get(child.run_id).status == "succeeded" and runs.get(parent.run_id).status == "succeeded"


def test_approved_corpus_stays_approved_for_the_run():
    calls = {"n": 0}

    def kb_act(ctx: ModelContext):
        calls["n"] += 1
        return _retrieve() if calls["n"] <= 2 else FinalOutcome(summary="FIXTURE xong")

    router, proposals = RecordingRouter({kr.HANDBOOK}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    # Lượt truy xuất thứ hai cùng corpus không hỏi lại.
    assert len(proposals.recorded) == 1 and len(router.index.calls) == 2
    assert runs.get(child.run_id).status == "succeeded"


def test_rejected_corpus_is_never_retrieved_in_the_run():
    feedback: list[str | None] = []

    def kb_act(ctx: ModelContext):
        feedback.append(ctx.feedback)
        if len(feedback) <= 2:
            return _retrieve()  # thử lại truy xuất sau khi bị từ chối
        return FinalOutcome(summary="FIXTURE không có bằng chứng")

    router, proposals = RecordingRouter({kr.HANDBOOK}), Proposals()
    coordinator, _, runs, _, model, child = _leaf(_script(kb_act), router, proposals)
    coordinator.decide(child.run_id, DecisionInput(choice="reject", proposal_revision=1))
    assert router.index.calls == [] and router.approved == [] and len(proposals.recorded) == 1
    assert "từ chối" in feedback[1]
    # Lần thử lại đúng hành động đã bị từ chối: gọi model lại với cảnh báo, vẫn không truy xuất.
    assert any("không được thực hiện lại" in (item or "") for item in feedback[2:])
    assert runs.get(child.run_id).status == "succeeded"


def test_other_query_on_rejected_corpus_is_blocked_without_asking_again():
    feedback: list[str | None] = []

    def kb_act(ctx: ModelContext):
        feedback.append(ctx.feedback)
        if len(feedback) == 1:
            return _retrieve()
        if len(feedback) == 2:
            # Câu hỏi khác (hành động khác) nhưng vẫn chạm corpus đã bị từ chối.
            return ToolRequestOutcome(tool="retrieve_evidence", knowledge_query=KnowledgeQuery(query="FIXTURE câu khác"))
        return FinalOutcome(summary="FIXTURE dừng")

    router, proposals = RecordingRouter({kr.HANDBOOK}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    coordinator.decide(child.run_id, DecisionInput(choice="reject", proposal_revision=1))
    assert router.index.calls == [] and len(proposals.recorded) == 1
    assert "không đồng ý truy xuất corpus" in feedback[2]
    assert runs.get(child.run_id).status == "succeeded"


def test_approval_never_grants_missing_permission():
    def kb_act(ctx: ModelContext):
        if ctx.phase == "act":
            # Agent tự xin duyệt truy xuất sổ tay, nhưng scope của run không có quyền corpus này.
            return StepApprovalOutcome(description="FIXTURE tra sổ tay", reason="FIXTURE dữ liệu nhạy cảm",
                                       action=ToolRequestOutcome(tool="retrieve_evidence", knowledge_query=KnowledgeQuery(
                                           query="FIXTURE máy in", corpus_refs=[kr.HANDBOOK])))
        return FinalOutcome(summary="không dùng")

    router, proposals = RecordingRouter({kr.GLOSSARY}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    (proposal,) = proposals.recorded
    # Corpus không được phép thì không nằm trong danh sách cần duyệt của luật (không lộ metadata).
    assert proposal["payload"]["origin"] == "agent_request" and proposal["payload"]["corpus_refs"] == []
    resumed = coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert (resumed.status, resumed.wait_reason) == ("waiting_human", "access")
    assert router.index.calls == []  # duyệt không mở quyền: truy xuất bị từ chối, chờ xử lý quyền


def test_agent_request_covering_sensitive_corpus_counts_as_corpus_approval():
    def kb_act(ctx: ModelContext):
        if any(result.status == "ok" for result in ctx.knowledge_results):
            return FinalOutcome(summary="FIXTURE xong")
        return StepApprovalOutcome(description="FIXTURE tra sổ tay", reason="FIXTURE nhạy cảm", action=_retrieve())

    router, proposals = RecordingRouter({kr.HANDBOOK}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    (proposal,) = proposals.recorded
    assert (proposal["payload"]["origin"], proposal["payload"]["corpus_refs"]) == ("agent_request", [kr.HANDBOOK])
    coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    # Một lần duyệt: proposal đã ghi rõ corpus nên không hỏi lại theo luật.
    assert len(proposals.recorded) == 1 and len(router.index.calls) == 1
    assert runs.get(child.run_id).status == "succeeded"


def test_router_refuses_unapproved_sensitive_corpus_even_if_called_directly():
    result = kr.router({kr.HANDBOOK}).retrieve_evidence(KnowledgeQuery(query="q"), scope_ref="scope")
    assert result.status == "error" and result.evidence == [] and result.corpus_refs == [kr.HANDBOOK]
    assert kr.router({kr.HANDBOOK}).approval_targets(KnowledgeQuery(query="q"), scope_ref="scope") == [kr.HANDBOOK]
    # Không có quyền thì không có gì để duyệt (truy vấn sẽ bị từ chối vì quyền).
    assert kr.router(set()).approval_targets(KnowledgeQuery(query="q"), scope_ref="scope") == []


def test_specialist_approval_without_recorder_fails_closed():
    def kb_act(ctx: ModelContext):
        return _retrieve()

    journal, cp = [], InMemorySaver()
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    router = RecordingRouter({kr.HANDBOOK})
    model = topo.FakeModel(journal, _script(kb_act))
    coordinator = Coordinator(
        coordinator_agent_id=topo.COORDINATOR, runs=runs, assignments=assignments,
        specialist_graphs={kr.KB: build_specialist_graph(model=model, knowledge=router, retrieval_approvals=router,
                                                         checkpointer=cp)},
        coordinator_graph=build_coordinator_graph(model=model, effect=topo.FakeEffectPort(), checkpointer=cp))
    parent = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="o",
                                   scope_ref="ROOT_SCOPE")
    with pytest.raises(InvalidRunState):
        coordinator.dispatch_pending(parent.run_id)
    assert router.index.calls == []


def test_action_key_ignores_model_chosen_labels_only():
    first = _delegate().model_dump(mode="json")
    relabeled = DelegateOutcome(assignments=[DelegationRequest(
        delegation_key="khac", target_agent_id=topo.SHAREPOINT, objective="FIXTURE đọc số liệu",
        allowed_scope_ref="scope-khac")]).model_dump(mode="json")
    other = DelegateOutcome(assignments=[DelegationRequest(
        delegation_key="metrics", target_agent_id=topo.KB, objective="FIXTURE đọc số liệu",
        allowed_scope_ref="ignored")]).model_dump(mode="json")
    assert action_key(first) == action_key(relabeled) != action_key(other)
    assert action_key(FinalOutcome(summary="x").model_dump(mode="json")) is None
