"""Delegate lồng nhiều cấp trên graph hợp nhất (Spec 015) với scripted model; không xác nhận
dataset/connector thật. Agent cấp giữa đề xuất effect: luồng duyệt như ở run gốc (acceptance 6)."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph, thread_config
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome

INTAKE = "FIXTURE_intake_agent"


class NarrowScopes:
    def __init__(self):
        self.parents = []

    def narrow(self, parent, *, target_agent_id):
        self.parents.append((parent, target_agent_id))
        return f"{parent.scope_ref}/{target_agent_id}"


class RecordedProposals:
    def __init__(self):
        self.recorded = []

    def record_proposal(self, run, proposal):
        self.recorded.append((run.run_id, proposal["proposal_id"], proposal["revision"]))


def setup_nested(*, final=False, intake_target=topo.COORDINATOR, coordinator_plan=None):
    journal = []
    runs = topo.FakeRunStore(journal)
    assignments = topo.FakeAssignmentStore(journal)
    checkpointer = InMemorySaver()
    scopes = NarrowScopes()
    model = topo.FakeModel(journal, {
        (INTAKE, "act"): lambda c: DelegateOutcome(assignments=[DelegationRequest(
            delegation_key="investigation", target_agent_id=intake_target,
            objective="FIXTURE question with selected synthetic intake item only",
            input_refs=["FIXTURE_alert"], allowed_scope_ref="MODEL_MUST_NOT_CONTROL")]),
        (topo.COORDINATOR, "act"): coordinator_plan or topo.plan_delegate,
        (topo.COORDINATOR, "synthesize"): (lambda c: FinalOutcome(summary="FIXTURE report", report=topo.fixture_report())) if final else topo.synthesize_ok,
        (topo.COORDINATOR, "revise"): topo.revise_with_feedback,
        (INTAKE, "synthesize"): lambda c: FinalOutcome(summary="FIXTURE intake tổng hợp"),
        (topo.SHAREPOINT, "act"): topo.sharepoint_act,
        (topo.KB, "act"): topo.kb_act,
    })
    effect = topo.FakeEffectPort()
    graphs = {
        INTAKE: build_agent_graph(model=model, effect=effect, checkpointer=checkpointer, effect_catalog=topo.FIXTURE_CATALOG),
        topo.COORDINATOR: build_agent_graph(model=model, effect=effect, checkpointer=checkpointer,
                                            effect_catalog=topo.FIXTURE_CATALOG),
        topo.SHAREPOINT: build_agent_graph(model=model, checkpointer=checkpointer, metrics=topo.FakeMetricsPort()),
        topo.KB: build_agent_graph(model=model, checkpointer=checkpointer, knowledge=topo.FakeKnowledgePort()),
    }
    delegates = {INTAKE: (topo.COORDINATOR,), topo.COORDINATOR: (topo.SHAREPOINT, topo.KB),
                 topo.SHAREPOINT: (), topo.KB: ()}
    proposals = RecordedProposals()
    coordinators = {agent: Coordinator(coordinator_agent_id=agent, graphs=graphs, delegates=delegates, runs=runs,
                                       assignments=assignments, child_scopes=scopes, proposals=proposals)
                    for agent in graphs}
    root = coordinators[INTAKE].start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
        objective="FIXTURE follow-up", scope_ref="FIXTURE_ROOT", conversation_id="FIXTURE_conversation",
        request_id="FIXTURE_request", history=[{"author_ref":INTAKE, "text":"FIXTURE private previous unrelated turn"}])
    coordinators[INTAKE].dispatch_pending(root.run_id)
    return runs, assignments, coordinators, root, model, effect, scopes, checkpointer


def nested_child(runs, assignments, root):
    return runs.get(assignments.list_for_parent(root.run_id)[0].child_run_id)


def test_followup_waits_on_child_approval_and_keeps_context_authority_isolated():
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested()
    child = nested_child(runs, assignments, root)
    assert runs.get(root.run_id).status == "waiting_children"
    assert child.status == "waiting_human"
    assert child.initiator_id == root.initiator_id
    assert child.conversation_id == root.conversation_id
    assert child.request_id is None
    assert child.proposal["run_id"] == child.run_id
    assert child.output["publish_to_conversation"] is True
    assert child.output["report"]["source_refs"]
    assert not effect.calls
    assert len(assignments.list_for_parent(child.run_id)) == 2
    nested_context = next(c for c in model.calls if c.agent_id == topo.COORDINATOR and c.phase == "act")
    assert nested_context.history == []
    assert nested_context.input_refs == ["FIXTURE_alert"]
    assert "private" not in nested_context.objective
    assert nested_context.scope_ref == "FIXTURE_ROOT/" + topo.COORDINATOR
    assert all(parent.initiator_id == root.initiator_id for parent, _ in scopes.parents)
    assert len({r.run_id for r in runs.rows.values()}) == 4


@pytest.mark.parametrize("choice", ["approve", "reject"])
def test_child_decision_completes_root_without_duplicate_summary(choice):
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested()
    child = nested_child(runs, assignments, root)
    decision = DecisionInput(choice=choice, proposal_revision=1)
    coordinators[topo.COORDINATOR].decide(child.run_id, decision)
    assert runs.get(root.run_id).status == "succeeded"
    # Không còn nhánh relay (Q15.15): agent gốc tiếp vòng lặp của chính nó sau khi đủ kết quả.
    assert runs.get(root.run_id).output["summary"] == "FIXTURE intake tổng hợp"
    assert model.phases(INTAKE) == ["act", "synthesize"]
    assert len(effect.committed) == (1 if choice == "approve" else 0)
    assert len(effect.calls) == (1 if choice == "approve" else 0)
    coordinators[topo.COORDINATOR].decide(child.run_id, decision)
    coordinators[INTAKE].dispatch_pending(root.run_id)
    assert len(effect.calls) == (1 if choice == "approve" else 0)
    result = assignments.list_for_parent(root.run_id)[0].result
    assert result["metrics_results"] and result["knowledge_results"]
    assert assignments.list_for_parent(root.run_id)[0].status == "completed"


def test_child_revise_keeps_root_waiting_until_new_approval():
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested()
    child = nested_child(runs, assignments, root)
    coordinators[topo.COORDINATOR].decide(child.run_id, DecisionInput(choice="revise", proposal_revision=1, comment="FIXTURE clarify"))
    assert runs.get(root.run_id).status == "waiting_children"
    assert runs.get(child.run_id).proposal["revision"] == 2
    assert not effect.calls
    coordinators[topo.COORDINATOR].decide(child.run_id, DecisionInput(choice="approve", proposal_revision=2))
    assert runs.get(root.run_id).status == "succeeded"
    assert len(effect.calls) == 1


def test_nested_final_propagates_without_forcing_hr():
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested(final=True)
    assert runs.get(root.run_id).status == "succeeded"
    child = nested_child(runs, assignments, root)
    assert child.status == "succeeded" and child.output["summary"] == "FIXTURE report"
    assert not effect.calls


def test_intake_agent_cannot_dispatch_specialist_directly():
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested(intake_target=topo.KB)
    assert runs.get(root.run_id).status == "failed"
    assert runs.get(root.run_id).failure["code"] == "delegation_not_allowed"
    assert not assignments.rows
    assert not scopes.parents
    assert len(model.calls) == 1


def test_unauthorized_child_delegation_fails_child_without_running_targets():
    plan = lambda c: DelegateOutcome(assignments=[DelegationRequest(delegation_key="bad", target_agent_id=INTAKE,
        objective="FIXTURE cycle", allowed_scope_ref="FAKE")])
    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested(coordinator_plan=plan)
    child = nested_child(runs, assignments, root)
    assert child.status == "failed" and child.failure["code"] == "delegation_not_allowed"
    assert not assignments.list_for_parent(child.run_id)
    # Graph hợp nhất: kết quả lỗi của con là dữ liệu cho cha, cha tiếp vòng lặp của chính nó (không relay).
    result = assignments.list_for_parent(root.run_id)[0].result
    assert result["status"] == "failed" and result["failure"]["code"] == "delegation_not_allowed"
    assert model.phases(INTAKE) == ["act", "synthesize"]
    assert runs.get(root.run_id).status == "succeeded"
    assert not effect.calls

def test_nested_human_input_stays_on_child_then_resumes_investigation():
    def plan(context):
        if not context.history:
            return HumanRequestOutcome(wait_reason="input", question="FIXTURE cần chọn phạm vi?")
        return topo.plan_delegate(context)

    runs, assignments, coordinators, root, model, effect, scopes, cp = setup_nested(coordinator_plan=plan)
    child = nested_child(runs, assignments, root)
    assert child.wait_reason == "input"
    assert child.output["question"] == "FIXTURE cần chọn phạm vi?"
    assert child.output["publish_to_conversation"] is True
    assert runs.get(root.run_id).status == "waiting_children"
    coordinators[topo.COORDINATOR].reply(child.run_id, wait_id=child.wait_id,
        wait_revision=child.wait_revision, actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE region")
    coordinators[topo.COORDINATOR].dispatch_pending(child.run_id)
    assert runs.get(child.run_id).wait_reason == "approval"
    assert runs.get(root.run_id).status == "waiting_children"
    calls = [call for call in model.calls if call.agent_id == topo.COORDINATOR and call.phase == "act"]
    assert len(calls) == 2
    assert [message.text for message in calls[-1].history] == ["FIXTURE cần chọn phạm vi?", "FIXTURE region"]
    assert model.phases(INTAKE) == ["act"]
