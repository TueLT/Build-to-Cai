"""Access wait không cho model tiếp tục trên denied data và không tự cấp quyền."""
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from governance.auth.actions import Action
from harness.coordination.graphs import ACCESS_QUESTION, build_agent_graph, thread_config
from harness.runtime.access_needs import access_question, readable_title
from harness.coordination.orchestrator import Coordinator, InvalidRunState
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, DecisionInput, EffectReceipt
from task_services.platform import Denied


class ToggleMetrics:
    def __init__(self):
        self.allowed = False
        self.calls = []

    def read_metrics(self, query, *, scope_ref):
        self.calls.append((query, scope_ref))
        return topo.FIXTURE_METRICS_RESULT if self.allowed else topo.FIXTURE_METRICS_RESULT.model_copy(
            update={"status": "denied", "value": 999999, "limitations": ["SECRET_DENIED_METADATA"]})


def leaf_harness():
    journal, cp = [], InMemorySaver()
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    metrics = ToggleMetrics()
    model = topo.FakeModel(journal, {
        (topo.COORDINATOR, "act"): topo.plan_delegate,
        (topo.COORDINATOR, "synthesize"): lambda ctx: FinalOutcome(summary="Đã đủ hai kết quả"),
        (topo.SHAREPOINT, "act"): topo.sharepoint_act,
        (topo.KB, "act"): topo.kb_act,
    })
    specialists = {
        topo.SHAREPOINT: build_agent_graph(model=model, metrics=metrics, checkpointer=cp),
        topo.KB: build_agent_graph(model=model, knowledge=topo.FakeKnowledgePort(), checkpointer=cp),
    }
    graphs = {topo.COORDINATOR: build_agent_graph(model=model, effect=topo.FakeEffectPort(), checkpointer=cp),
              **specialists}
    coordinator = Coordinator(coordinator_agent_id=topo.COORDINATOR, graphs=graphs, runs=runs, assignments=assignments)
    parent = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
        objective="FIXTURE investigate", scope_ref="ROOT_SCOPE")
    coordinator.dispatch_pending(parent.run_id)
    return coordinator, parent, runs, assignments, specialists, metrics, model


def reply(coordinator, run):
    return coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
        actor_id=run.initiator_id, text="Đã xử lý, thử lại")


def test_denied_leaf_waits_retries_same_tool_scope_without_model_or_grants():
    coordinator, parent, runs, assignments, specialists, metrics, model = leaf_harness()
    assignment = next(a for a in assignments.list_for_parent(parent.run_id) if a.target_agent_id == topo.SHAREPOINT)
    child = runs.get(assignment.child_run_id)
    assert child.status == "waiting_human" and child.wait_reason == "access" and child.wait_revision == 1
    assert child.output["question"] == ACCESS_QUESTION
    assert runs.get(parent.run_id).status == "waiting_children"
    assert assignments.get(assignment.assignment_id).result is None
    checkpoint = specialists[topo.SHAREPOINT].get_state(thread_config(child.run_id)).values
    assert not checkpoint.get("metrics_results") and "SECRET_DENIED_METADATA" not in str(checkpoint)
    assert len(model.phases(topo.SHAREPOINT)) == 1
    again = reply(coordinator, child)
    assert again.wait_revision == 2 and len(metrics.calls) == 2
    assert len(model.phases(topo.SHAREPOINT)) == 1  # denied không quay lại LLM
    with pytest.raises(InvalidRunState):
        reply(coordinator, child)  # stale wait receipt không resume lần thứ hai
    metrics.allowed = True
    done = reply(coordinator, again)
    assert done.run_id == child.run_id and done.status == "succeeded"
    assert runs.get(parent.run_id).status == "succeeded"
    assert len(set(scope for _, scope in metrics.calls)) == 1
    assert len(model.phases(topo.SHAREPOINT)) == 2


def test_coordinator_model_access_request_is_generic_and_resumable():
    outcomes = iter([HumanRequestOutcome(wait_reason="access", question="SECRET source description"), FinalOutcome(summary="Done")])
    h = topo.make_harness(overrides={(topo.COORDINATOR, "act"): lambda _: next(outcomes)})
    run = topo.start(h)
    assert run.wait_reason == "access" and run.output["question"] == ACCESS_QUESTION
    assert reply(h.coordinator, run).status == "succeeded"


def test_delegation_denied_preserves_assignments_and_rechecks_before_dispatch():
    class Scopes:
        allowed = False
        def narrow(self, parent, *, target_agent_id):
            if target_agent_id == topo.KB and not self.allowed:
                raise Denied("scope_denied")
            return parent.scope_ref
    scopes = Scopes()
    h = topo.make_harness(child_scopes=scopes)
    run = topo.start(h)
    assert run.wait_reason == "access"
    assert len(h.assignments.list_for_parent(run.run_id)) == 1
    h.coordinator.dispatch_pending(run.run_id)
    assert len(h.runs.rows) == 1
    waiting = reply(h.coordinator, run)
    assert waiting.wait_reason == "access" and waiting.wait_revision == 2
    scopes.allowed = True
    resumed = reply(h.coordinator, waiting)
    assert resumed.status == "waiting_children"
    h.coordinator.dispatch_pending(run.run_id)
    assert h.runs.get(run.run_id).wait_reason == "approval"
    assert len(h.assignments.list_for_parent(run.run_id)) == 2


def test_effect_access_retry_uses_original_approved_effect_without_model_call():
    class Effect(topo.FakeEffectPort):
        allowed = False
        def apply(self, request):
            if self.allowed:
                return super().apply(request)
            self.calls.append(request)
            return EffectReceipt(effect_key=request.effect_key, effect_id="h1", status="waiting_access")
    effect = Effect()
    h = topo.make_harness(effect=effect)
    run = topo.run_to_approval(h)
    waiting = h.coordinator.decide(run.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert waiting.wait_reason == "access"
    calls_before = len(h.model.calls)
    again = reply(h.coordinator, waiting)
    assert again.wait_reason == "access" and again.wait_revision == 2
    effect.allowed = True
    done = reply(h.coordinator, again)
    assert done.status == "succeeded" and len(h.model.calls) == calls_before
    assert len({call.effect_key for call in effect.calls}) == 1
    assert len(effect.committed) == 1


def test_access_reply_tool_exception_becomes_tool_error_and_child_finishes_once():
    """R-02: exception của tool khi resume sau reply là kết quả lỗi model thấy (không còn `execution_failed`); con kết
    thúc với phần đã có và kết quả giao cha đúng một lần."""
    coordinator, parent, runs, assignments, _, metrics, model = leaf_harness()
    assignment = next(a for a in assignments.list_for_parent(parent.run_id) if a.target_agent_id == topo.SHAREPOINT)
    waiting = runs.get(assignment.child_run_id)
    calls = []
    def broken_tool(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("SECRET connector exception")
    metrics.read_metrics = broken_tool
    done = reply(coordinator, waiting)
    assert done.status == "succeeded" and done.wait_id is None and done.wait_reason is None
    recorded = assignments.get(assignment.assignment_id).result
    assert recorded["status"] == "succeeded"
    (error,) = recorded["metrics_results"]
    assert error["status"] == "error" and "SECRET" not in str(recorded)
    assert runs.get(parent.run_id).status != "waiting_children"
    with pytest.raises(InvalidRunState):
        reply(coordinator, waiting)
    assert len(calls) == 1


def test_access_reply_model_exception_finishes_root_instead_of_stranding_running():
    calls = []
    def act(_):
        calls.append(1)
        if len(calls) == 1:
            return HumanRequestOutcome(wait_reason="access", question="Access needed")
        raise RuntimeError("SECRET provider details")
    h = topo.make_harness(overrides={(topo.COORDINATOR, "act"): act})
    waiting = topo.start(h)
    failed = reply(h.coordinator, waiting)
    assert failed.status == "failed" and failed.wait_id is None
    assert failed.failure["code"] == "execution_failed" and "SECRET" not in str(failed.failure)
    with pytest.raises(InvalidRunState):
        reply(h.coordinator, waiting)
    assert len(calls) == 2


@pytest.mark.parametrize("phase", ["synthesize", "revise", "repair"])
def test_access_retry_retains_phase_children_and_feedback(phase):
    contexts = []
    original = topo.revise_with_feedback if phase == "revise" else topo.synthesize_ok
    def blocked(context):
        contexts.append(context)
        if len(contexts) < 3:
            return HumanRequestOutcome(wait_reason="access", question="Do not disclose source")
        return original(context)
    overrides = {(topo.COORDINATOR, phase): blocked}
    if phase == "repair":
        overrides[(topo.COORDINATOR, "synthesize")] = lambda _: FinalOutcome(summary="Needs repair",
            report=topo.fixture_report(observations=[topo.Observation(statement="Unsupported",
                source_refs=["UNKNOWN_SOURCE"])]))
    h = topo.make_harness(overrides=overrides)
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    waiting = h.runs.get(root.run_id)
    if phase == "revise":
        waiting = h.coordinator.decide(root.run_id, DecisionInput(choice="revise",
            proposal_revision=1, comment="Keep this review feedback"))
    assert waiting.wait_reason == "access"
    assignments_before = list(h.assignments.rows)
    child_calls_before = sum(c.agent_id != topo.COORDINATOR for c in h.model.calls)
    again = reply(h.coordinator, waiting)
    assert again.wait_reason == "access" and again.wait_revision == 2
    restored = reply(h.coordinator, again)
    assert restored.wait_reason == "approval"
    assert [c.phase for c in contexts] == [phase, phase, phase]
    assert all(c.child_results == contexts[0].child_results for c in contexts)
    assert all(c.feedback == contexts[0].feedback for c in contexts)
    if phase == "repair":
        assert "UNKNOWN_SOURCE" in contexts[-1].feedback
    if phase == "revise":
        assert contexts[-1].feedback == "Keep this review feedback"
        assert restored.proposal["revision"] == 2
    assert h.model.phases(topo.COORDINATOR).count("act") == 1
    assert list(h.assignments.rows) == assignments_before
    assert sum(c.agent_id != topo.COORDINATOR for c in h.model.calls) == child_calls_before


# --- Review UX 04/10 (#4, U-03): câu chờ quyền nêu nguồn thiếu và ai cấp được ---


def _fixture_template():
    manage = SimpleNamespace(action=Action.CONNECTOR_MANAGE)
    execute = SimpleNamespace(action=Action.AGENT_EXECUTE)
    return SimpleNamespace(
        corpora=[SimpleNamespace(corpus_id="fixture-quy-dinh",
                                 description="Quy định kho (thư mục 01) — định nghĩa và ngưỡng FIXTURE")],
        tools=[SimpleNamespace(tool_id="fixture_export", description="A9 — xuất bảng tồn kho FIXTURE (CSV)")],
        agents=[SimpleNamespace(member_id="fixture-agent", display_name="Chuyên viên FIXTURE")],
        roles=[SimpleNamespace(role_id="fixture-admin", title="Quản trị FIXTURE", permissions=[manage]),
               SimpleNamespace(role_id="fixture-user", title="Người dùng FIXTURE", permissions=[execute])])


def test_access_question_names_sources_and_granting_roles_without_ids():
    text = access_question(_fixture_template(), ["knowledge:fixture-quy-dinh", "tool:fixture_export",
                                                 "agent:fixture-agent", "knowledge:fixture-quy-dinh"])
    assert text is not None
    assert "tài liệu “Quy định kho”" in text and "công cụ “xuất bảng tồn kho FIXTURE”" in text
    assert "agent “Chuyên viên FIXTURE”" in text and text.count("Quy định kho") == 1
    assert "Người giữ vai trò Quản trị FIXTURE cấp được" in text and "Người dùng FIXTURE" not in text
    assert "không tự cấp quyền" in text
    assert not any(raw in text for raw in ("fixture-quy-dinh", "fixture_export", "fixture-agent", "fixture-admin"))


def test_access_question_falls_back_when_nothing_is_nameable():
    template = _fixture_template()
    assert access_question(template, []) is None
    # Ref không đổi được thành tên: nêu chung nguồn nhưng vẫn nói ai cấp được, không in ID (plan UI/UX 14/10, D1).
    unnamed = access_question(template, ["knowledge:unknown", "file:rf_x", "source:mcp:zzz"])
    assert unnamed is not None and "một nguồn dữ liệu của việc này" in unnamed
    assert "Người giữ vai trò Quản trị FIXTURE cấp được" in unnamed
    assert not any(raw in unnamed for raw in ("unknown", "rf_x", "mcp:zzz"))
    template.roles = []
    assert "quản trị viên của tổ chức" in access_question(template, ["knowledge:fixture-quy-dinh"])
    assert readable_title("A9") is None and readable_title("Sổ tay; dùng khi cần") == "Sổ tay"
    assert readable_title("Sổ tay xử lý sự cố; dùng khi cần quy trình") == "Sổ tay xử lý sự cố"


class DeniedKnowledge:
    def __init__(self):
        self.allowed = False

    def retrieve_evidence(self, query, *, scope_ref, approved_corpora=frozenset()):
        if self.allowed:
            return topo.FIXTURE_KNOWLEDGE_RESULT
        return topo.FIXTURE_KNOWLEDGE_RESULT.model_copy(update={"status": "denied", "evidence": []})


def test_denied_corpus_wait_names_the_corpus_and_clears_after_reply():
    asked = []

    def explain(refs):
        asked.append(list(refs))
        return f"FIXTURE cần {', '.join(refs)}"

    journal, cp = [], InMemorySaver()
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    model = topo.FakeModel(journal, {(topo.COORDINATOR, "act"): topo.kb_act})
    knowledge = DeniedKnowledge()
    graphs = {topo.COORDINATOR: build_agent_graph(model=model, knowledge=knowledge, checkpointer=cp,
                                                  access_question=explain)}
    coordinator = Coordinator(coordinator_agent_id=topo.COORDINATOR, graphs=graphs, runs=runs, assignments=assignments)
    run = topo.start(SimpleNamespace(coordinator=coordinator))
    assert run.wait_reason == "access" and run.output["question"] == "FIXTURE cần knowledge:FIXTURE_corpus"
    again = reply(coordinator, run)  # chưa đổi quyền: chờ lại cùng câu (tin thứ hai do store bỏ — xem integration)
    assert again.wait_revision == 2 and again.output["question"] == run.output["question"]
    knowledge.allowed = True
    assert reply(coordinator, again).status == "succeeded"
    assert asked == [["knowledge:FIXTURE_corpus"], ["knowledge:FIXTURE_corpus"]]


def test_platform_context_denial_carries_the_denied_resource():
    outcomes = iter([HumanRequestOutcome(wait_reason="access", question=ACCESS_QUESTION,
                                         access_refs=["knowledge:FIXTURE_corpus"]), FinalOutcome(summary="Done")])
    h = topo.make_harness(overrides={(topo.COORDINATOR, "act"): lambda _: next(outcomes)})
    run = topo.start(h)
    # Harness topo không gắn port câu chờ quyền: vẫn câu chung (không lộ ref).
    assert run.output["question"] == ACCESS_QUESTION
    assert "access_refs" not in HumanRequestOutcome(wait_reason="access").model_dump()


def test_delegation_denied_names_the_agent_through_the_coordinator_port():
    class Scopes:
        def narrow(self, parent, *, target_agent_id):
            if target_agent_id == topo.KB:
                raise Denied("scope_denied", resource=f"agent:{target_agent_id}")
            return parent.scope_ref
    h = topo.make_harness(child_scopes=Scopes())
    h.coordinator._access_question = lambda refs: f"FIXTURE thiếu {refs[0]}"
    run = topo.start(h)
    assert run.wait_reason == "access" and run.output["question"] == f"FIXTURE thiếu agent:{topo.KB}"
