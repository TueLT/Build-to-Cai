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
from harness.coordination.graphs import build_agent_graph, thread_config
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
    h = _coordinator({(topo.COORDINATOR, "act"): _ask_delegate,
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
    assert h.model.phases(topo.COORDINATOR) == ["act"]
    h.coordinator.dispatch_pending(run.run_id)
    assert h.runs.get(run.run_id).status == "succeeded"


def test_approved_delegate_step_counts_as_investigate_gate_confirmation():
    """Duyệt bước giao việc (người duyệt = requester) là xác nhận cổng "có điều tra không?": không hỏi lại."""
    h = topo.make_harness({(topo.COORDINATOR, "act"): _ask_delegate,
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
    h = topo.make_harness({(topo.COORDINATOR, "act"): lambda ctx: StepApprovalOutcome(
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

    h = _coordinator({(topo.COORDINATOR, "act"): _ask_delegate, (topo.COORDINATOR, "step_decided"): after_decision})
    run = topo.start(h)
    done = _decide(h, run.run_id, "reject", "FIXTURE không giao")
    assert done.status == "succeeded" and h.assignments.rows == {}
    (context,) = seen
    assert context.phase == "step_decided"
    assert "từ chối" in context.feedback and "FIXTURE không giao" in context.feedback


def test_agent_cannot_perform_rejected_action_directly():
    h = _coordinator({(topo.COORDINATOR, "act"): _ask_delegate,
                      # Sau khi bị từ chối, model cố giao đúng việc đó mà không xin lại.
                      (topo.COORDINATOR, "step_decided"): lambda ctx: _delegate()})
    run = topo.start(h)
    done = _decide(h, run.run_id, "reject")
    assert done.status == "failed" and done.failure["code"] == "step_rejected"
    assert h.assignments.rows == {}
    # Được gọi lại đúng một lần kèm cảnh báo trước khi dừng.
    assert h.model.phases(topo.COORDINATOR) == ["act", "step_decided", "step_decided"]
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

    h = _coordinator({(topo.COORDINATOR, "act"): _ask_delegate, (topo.COORDINATOR, "step_decided"): revised},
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
    h = _coordinator({(topo.COORDINATOR, "act"): _ask_delegate})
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
    graphs = {kr.KB: build_agent_graph(model=model, knowledge=router, retrieval_approvals=router, checkpointer=cp),
              topo.COORDINATOR: build_agent_graph(model=model, effect=topo.FakeEffectPort(), checkpointer=cp)}
    coordinator = Coordinator(
        coordinator_agent_id=topo.COORDINATOR, graphs=graphs, runs=runs, assignments=assignments,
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
    return {(topo.COORDINATOR, "act"): _plan_kb,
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


def _handbook() -> ToolRequestOutcome:
    return ToolRequestOutcome(tool="retrieve_evidence", knowledge_query=KnowledgeQuery(
        query="FIXTURE máy in", corpus_refs=[kr.HANDBOOK]))


def test_approval_never_grants_missing_permission():
    def kb_act(ctx: ModelContext):
        if ctx.phase == "act":
            # Bước chỉ mô tả bằng lời (không hành động): được duyệt nhưng không mở quyền corpus.
            return StepApprovalOutcome(description="FIXTURE tra sổ tay", reason="FIXTURE dữ liệu nhạy cảm")
        return _handbook()  # scope của run không có quyền corpus này

    router, proposals = RecordingRouter({kr.GLOSSARY}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    (proposal,) = proposals.recorded
    assert proposal["payload"]["origin"] == "agent_request" and proposal["payload"]["action"] is None
    resumed = coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert (resumed.status, resumed.wait_reason) == ("waiting_human", "access")
    assert router.index.calls == []  # duyệt không mở quyền: truy xuất bị từ chối, chờ xử lý quyền
    # Corpus không được phép thì luật duyệt không hỏi (không lộ metadata): vẫn chỉ một phiếu.
    assert len(proposals.recorded) == 1


def test_step_approval_for_read_only_tool_is_returned_to_model_without_proposal():
    """AB-04: xin duyệt một bước chỉ đọc (read_metrics được bind) → không tạo phiếu; model nhận lỗi rồi gọi thẳng."""
    seen: list[ModelContext] = []

    def act(ctx: ModelContext):
        seen.append(ctx)
        if ctx.metrics_results:
            return FinalOutcome(summary="FIXTURE xong")
        read = topo.sharepoint_act(ctx)
        if ctx.feedback and "không cần con người duyệt" in ctx.feedback:
            return read
        return StepApprovalOutcome(description="FIXTURE đọc số liệu kho", reason="FIXTURE chưa rõ", action=read)

    proposals = Proposals()
    h = _coordinator({(topo.SHAREPOINT, "act"): act}, proposals)
    root = Coordinator(coordinator_agent_id=topo.SHAREPOINT, graphs=h.graphs, runs=h.runs, assignments=h.assignments,
                       proposals=proposals)
    run = root.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE đọc số liệu",
                         scope_ref="FIXTURE_scope")
    assert proposals.recorded == [] and run.status == "succeeded"
    assert "read_metrics" in seen[1].feedback and seen[1].phase == "act"
    assert [ctx.phase for ctx in seen] == ["act", "act", "act"]  # xin duyệt → sửa (gọi thẳng) → trả kết quả


def test_step_approval_on_sensitive_corpus_goes_through_template_rule_once():
    """Xin duyệt truy xuất corpus cần duyệt: bị trả lại như bước chỉ đọc; gọi thẳng → luật Template tạo đúng một
    phiếu (origin approval_rule) ghi rõ corpus; duyệt → truy xuất đúng một lần."""
    def kb_act(ctx: ModelContext):
        if any(result.status == "ok" for result in ctx.knowledge_results):
            return FinalOutcome(summary="FIXTURE xong")
        if ctx.feedback and "không cần con người duyệt" in ctx.feedback:
            return _retrieve()
        return StepApprovalOutcome(description="FIXTURE tra sổ tay", reason="FIXTURE nhạy cảm", action=_retrieve())

    router, proposals = RecordingRouter({kr.HANDBOOK}), Proposals()
    coordinator, _, runs, _, _, child = _leaf(_script(kb_act), router, proposals)
    (proposal,) = proposals.recorded
    assert (proposal["payload"]["origin"], proposal["payload"]["corpus_refs"]) == ("approval_rule", [kr.HANDBOOK])
    coordinator.decide(child.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert len(proposals.recorded) == 1 and len(router.index.calls) == 1
    assert runs.get(child.run_id).status == "succeeded"


def test_step_approval_for_unbound_tool_is_returned_with_available_tools():
    """AB-04/AB-21 (T1): xin duyệt gọi tool không bind → không tạo phiếu; model thấy danh sách tool khả dụng."""
    seen: list[ModelContext] = []

    def act(ctx: ModelContext):
        seen.append(ctx)
        if ctx.feedback and "không được bind" in ctx.feedback:
            return FinalOutcome(summary="FIXTURE trả lời với phần đã có")
        return StepApprovalOutcome(description="FIXTURE tra danh mục", reason="FIXTURE chưa rõ", action=_retrieve())

    proposals = Proposals()
    h = _coordinator({(topo.COORDINATOR, "act"): act}, proposals)
    run = topo.start(h)
    assert proposals.recorded == [] and run.status == "succeeded"
    assert "retrieve_evidence" in seen[1].feedback


def test_step_approval_still_unbound_after_correction_finishes_softly():
    """AB-14: vẫn xin duyệt tool không bind sau khi được sửa → lượt cuối không tool, không run failed."""
    def act(ctx: ModelContext):
        return StepApprovalOutcome(description="FIXTURE tra danh mục", reason="FIXTURE chưa rõ", action=_retrieve())

    proposals = Proposals()
    h = _coordinator({(topo.COORDINATOR, "act"): act}, proposals)
    run = topo.start(h)
    assert proposals.recorded == []
    assert run.status == "succeeded" and run.output["partial"]["reason"] == "model_output_invalid"
    assert h.model.phases(topo.COORDINATOR) == ["act", "act", "finalize"]


def test_approved_action_whose_tool_is_unavailable_finishes_softly():
    """AB-14 (T1): hành động đã duyệt (vd. phiếu tạo trước khi có kiểm lúc đề xuất) cần tool agent không có → lượt cuối
    không tool kèm lý do, run succeeded với kết quả một phần thay vì failed `tool_not_available`."""
    from harness.runtime.types import HumanRequestOutcome

    seen: list[ModelContext] = []

    class Model:
        def decide(self, ctx: ModelContext):
            seen.append(ctx)
            if ctx.phase == "finalize":
                return FinalOutcome(summary="FIXTURE phần đã có")
            return HumanRequestOutcome(wait_reason="input", question="FIXTURE?")

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver())
    config = thread_config("run-u")
    graph.invoke({"run_id": "run-u", "agent_id": "a", "objective": "FIXTURE", "scope_ref": "s", "is_root": True},
                 config)
    # Giả lập `apply_step` đặt hành động đã duyệt: retrieve_evidence trong khi agent không bind knowledge.
    graph.update_state(config, {"last_outcome": _retrieve().model_dump(mode="json")}, as_node="apply_step")
    graph.invoke(None, config)
    values = graph.get_state(config).values
    assert values["status"] == "succeeded" and not values.get("failure")
    assert values["partial"]["reason"] == "model_output_invalid" and values["result"]["summary"] == "FIXTURE phần đã có"
    assert seen[-1].phase == "finalize" and "retrieve_evidence" in seen[-1].feedback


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
        graphs={kr.KB: build_agent_graph(model=model, knowledge=router, retrieval_approvals=router, checkpointer=cp),
                topo.COORDINATOR: build_agent_graph(model=model, effect=topo.FakeEffectPort(), checkpointer=cp)})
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
