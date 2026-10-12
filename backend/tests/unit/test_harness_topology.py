"""Topology harness (agent giao việc + 2 agent có tool) trên graph hợp nhất (Spec 015) với port giả.

Mọi Fake*/FIXTURE_* dưới đây là MOCK cho unit test: số trung tính, không phải
metric/dataset/prompt đã duyệt, không chứng minh nguồn/KB/OpenAI thật. Catalog effect giả
`FIXTURE_CATALOG` đóng vai Template version run đã pin (effect `assign_task`, một ứng viên).
Luật evidence theo Template được test ở `test_evidence_rules`.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Callable

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.effects import Candidate, EffectCatalogView, EffectSpec
from harness.coordination.orchestrator import (
    AssignmentRecord,
    ChildResultConflict,
    Coordinator,
    InvalidRunState,
    RunRecord,
    StaleProposalRevision,
)
from harness.runtime.types import (
    ChildResult,
    DecisionInput,
    DelegateOutcome,
    DelegationRequest,
    Evidence,
    FinalOutcome,
    EffectPayload,
    EffectReceipt,
    EffectRequest,
    HumanRequestOutcome,
    Hypothesis,
    KnowledgeQuery,
    KnowledgeResult,
    MetricQuery,
    MetricsResult,
    MetricWindow,
    ModelContext,
    Observation,
    ProposalDraft,
    Report,
    SourceRef,
    ToolRequestOutcome,
)

COORDINATOR = "FIXTURE_coordinator"
SHAREPOINT = "FIXTURE_sharepoint_specialist"
KB = "FIXTURE_kb_specialist"
FIXTURE_INITIATOR = "FIXTURE_user_ops"
ORG = "FIXTURE_org"

# --- FIXTURE (mock) ---


def _fixture_source(source_id: str) -> SourceRef:
    return SourceRef(
        source_id=source_id,
        connection_ref="FIXTURE_connection",
        provider="fixture",
        locator=f"fixture://{source_id}",
        source_version="FIXTURE_v1",
        content_hash="FIXTURE_hash",
        citation_ref=f"FIXTURE_citation/{source_id}",
        synthetic=True,
        access_ref="FIXTURE_access",
    )


FIXTURE_METRIC_SOURCE = _fixture_source("FIXTURE_metric_table")
FIXTURE_KB_SOURCE = _fixture_source("FIXTURE_kb_definition_doc")
FIXTURE_METRICS_RESULT = MetricsResult(
    status="ok",
    metric_id="FIXTURE_metric_a",
    window=MetricWindow(start=date(2000, 1, 1), end=date(2000, 1, 7)),
    dimensions={"FIXTURE_dimension": ["FIXTURE_value"]},
    value=100.0,
    baseline_value=120.0,
    delta=-20.0,
    unit="FIXTURE_unit",
    formula_ref="FIXTURE_formula",
    source_refs=[FIXTURE_METRIC_SOURCE],
    row_refs=["FIXTURE_row_1"],
)
FIXTURE_KNOWLEDGE_RESULT = KnowledgeResult(
    status="ok",
    query_id="FIXTURE_query",
    index_generation="FIXTURE_gen",
    evidence=[
        Evidence(
            evidence_id="FIXTURE_evidence",
            source_ref=FIXTURE_KB_SOURCE,
            passage_locator="FIXTURE_passage",
            excerpt="FIXTURE định nghĩa metric (mock)",
            retrieved_at=datetime(2000, 1, 8, tzinfo=timezone.utc),
        )
    ],
)
# Giả thuyết mưa lụt không có evidence nhân quả trong fixture → chỉ được là hypothesis.
FIXTURE_FLOOD_HYPOTHESIS = Hypothesis(
    statement="FIXTURE: mưa lụt có thể liên quan (mock)",
    basis="FIXTURE: chỉ có tương quan thời gian (mock)",
    needs_verification="Cần evidence nhân quả",
)
FIXTURE_OBSERVATION = Observation(
    statement="FIXTURE_metric_a giảm 20 so với baseline (mock)",
    source_refs=[FIXTURE_METRIC_SOURCE.source_id],
    metric_id="FIXTURE_metric_a",
    formula_ref="FIXTURE_formula",
)


FIXTURE_EFFECT = "assign_task"
FIXTURE_RECIPIENT = "FIXTURE_recipient"


class StaticEffectCatalog:
    """EffectCatalogPort giả: coordinator được bind `assign_task` tới một ứng viên duy nhất."""

    def view(self, run_id: str, agent_id: str) -> EffectCatalogView:
        spec = EffectSpec(effect_type=FIXTURE_EFFECT, recipient_role="FIXTURE_role", payload_schema={})
        return EffectCatalogView(
            requester_id=FIXTURE_INITIATOR, known_effect_types=frozenset({FIXTURE_EFFECT}),
            effects={FIXTURE_EFFECT: spec},
            candidates={FIXTURE_EFFECT: (Candidate(FIXTURE_RECIPIENT, "FIXTURE người nhận"),)},
        )


FIXTURE_CATALOG = StaticEffectCatalog()


def fixture_proposal(title: str = "FIXTURE effect", observations: list[Observation] | None = None) -> ProposalDraft:
    return ProposalDraft(
        action=FIXTURE_EFFECT,
        recipient_ref=FIXTURE_RECIPIENT,
        payload=EffectPayload(
            title=title,
            summary="FIXTURE summary (mock)",
            observations=[FIXTURE_OBSERVATION] if observations is None else observations,
            hypotheses=[FIXTURE_FLOOD_HYPOTHESIS],
            limitations=["FIXTURE: chưa có evidence nhân quả"],
            requested_followup="FIXTURE follow-up",
            source_refs=[FIXTURE_METRIC_SOURCE.source_id],
        ),
    )


def fixture_report(observations: list[Observation] | None = None) -> Report:
    return Report(
        observations=[FIXTURE_OBSERVATION] if observations is None else observations,
        hypotheses=[FIXTURE_FLOOD_HYPOTHESIS],
        limitations=["FIXTURE: chưa có evidence nhân quả"],
        recommended_action="FIXTURE: giao việc rà soát",
        source_refs=[FIXTURE_METRIC_SOURCE.source_id, FIXTURE_KB_SOURCE.source_id],
    )


# --- Fake ports / stores (mock) ---


class FakeModel:
    """Model giả theo kịch bản (agent_id, phase) → outcome; ghi lại mọi lượt gọi."""

    def __init__(self, journal: list[str], script: dict[tuple[str, str], Callable[[ModelContext], Any]]):
        self.journal = journal
        self.script = script
        self.calls: list[ModelContext] = []

    def decide(self, context: ModelContext):
        self.calls.append(context)
        self.journal.append(f"model:{context.agent_id}:{context.phase}")
        key = (context.agent_id, context.phase)
        if key not in self.script and context.phase == "synthesize":
            # Graph hợp nhất: lượt sau kết quả delegate là `synthesize`; kịch bản không khai thì dùng `act`.
            key = (context.agent_id, "act")
        if key not in self.script and context.phase == "finalize":
            # Spec 036: lượt cuối không tool; kịch bản không khai thì trả kết quả một phần tổng hợp.
            return FinalOutcome(summary=f"FIXTURE kết quả một phần của {context.agent_id}")
        return self.script[key](context)

    def phases(self, agent_id: str) -> list[str]:
        return [c.phase for c in self.calls if c.agent_id == agent_id]


class FakeMetricsPort:
    def __init__(self):
        self.queries: list[MetricQuery] = []

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult:
        self.queries.append(query)
        return FIXTURE_METRICS_RESULT


class FakeKnowledgePort:
    def __init__(self):
        self.queries: list[KnowledgeQuery] = []

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str,
                          approved_corpora: frozenset[str] = frozenset()) -> KnowledgeResult:
        self.queries.append(query)
        return FIXTURE_KNOWLEDGE_RESULT


class FakeEffectPort:
    """Idempotent theo effect_key; có thể giả crash sau commit, trước khi graph checkpoint."""

    def __init__(self, crash_after_commit: bool = False):
        self.crash_after_commit = crash_after_commit
        self.calls: list[EffectRequest] = []
        self.committed: dict[str, EffectReceipt] = {}

    def apply(self, request: EffectRequest) -> EffectReceipt:
        self.calls.append(request)
        if request.effect_key not in self.committed:
            self.committed[request.effect_key] = EffectReceipt(
                effect_key=request.effect_key,
                effect_id=f"FIXTURE_effect_{len(self.committed) + 1}",
                status="succeeded",
                task_ref=f"FIXTURE_task_{len(self.committed) + 1}",
            )
            if self.crash_after_commit:
                self.crash_after_commit = False
                raise RuntimeError("FIXTURE crash sau commit")
        return self.committed[request.effect_key]


class FakeRunStore:
    def __init__(self, journal: list[str]):
        self.journal = journal
        self.rows: dict[str, RunRecord] = {}

    def create(self, run: RunRecord) -> RunRecord:
        self.rows.setdefault(run.run_id, run)
        self.journal.append(f"run.created:{run.agent_id}")
        return self.rows[run.run_id]

    def get(self, run_id: str) -> RunRecord:
        return self.rows[run_id]

    def update(self, run_id: str, *, expected_status: set[str] | None = None,
               expected_wait: tuple[str, int] | None = None, **changes: Any) -> RunRecord | None:
        current = self.rows[run_id]
        if expected_status is not None and current.status not in expected_status:
            return None
        if expected_wait is not None and (current.wait_id, current.wait_revision) != expected_wait:
            return None
        self.rows[run_id] = current.model_copy(update=changes)
        return self.rows[run_id]


class FakeAssignmentStore:
    def __init__(self, journal: list[str]):
        self.journal = journal
        self.rows: dict[str, AssignmentRecord] = {}

    def create(self, assignment: AssignmentRecord) -> AssignmentRecord:
        for row in self.rows.values():
            if (row.org_id, row.parent_run_id, row.delegation_key) == (
                assignment.org_id,
                assignment.parent_run_id,
                assignment.delegation_key,
            ):
                return row
        self.rows[assignment.assignment_id] = assignment
        self.journal.append(f"assignment.created:{assignment.delegation_key}")
        return assignment

    def get(self, assignment_id: str) -> AssignmentRecord:
        return self.rows[assignment_id]

    def list_for_parent(self, parent_run_id: str) -> list[AssignmentRecord]:
        return [row for row in self.rows.values() if row.parent_run_id == parent_run_id]

    def mark_dispatched(self, assignment_id: str) -> bool:
        row = self.rows[assignment_id]
        if row.status != "pending_dispatch":
            return False
        self.rows[assignment_id] = row.model_copy(update={"status": "dispatched"})
        self.journal.append(f"assignment.dispatched:{row.delegation_key}")
        return True

    def record_result(self, assignment_id: str, result: dict[str, Any]) -> bool:
        row = self.rows[assignment_id]
        if row.result is not None:
            return False
        self.rows[assignment_id] = row.model_copy(update={"status": "completed", "result": result})
        return True


# --- Kịch bản model giả ---


def plan_delegate(_: ModelContext):
    return DelegateOutcome(
        assignments=[
            DelegationRequest(
                delegation_key="metrics",
                target_agent_id=SHAREPOINT,
                objective="FIXTURE đọc số liệu",
                input_refs=["FIXTURE_alert"],
                allowed_scope_ref="FIXTURE_scope_metrics",
            ),
            DelegationRequest(
                delegation_key="knowledge",
                target_agent_id=KB,
                objective="FIXTURE tìm evidence",
                input_refs=["FIXTURE_alert"],
                allowed_scope_ref="FIXTURE_scope_kb",
            ),
        ]
    )


def synthesize_ok(_: ModelContext):
    return HumanRequestOutcome(wait_reason="approval", report=fixture_report(), proposal=fixture_proposal())


def revise_with_feedback(ctx: ModelContext):
    return HumanRequestOutcome(
        wait_reason="approval",
        report=fixture_report(),
        proposal=fixture_proposal(title=f"FIXTURE effect revised: {ctx.feedback}"),
    )


def sharepoint_act(ctx: ModelContext):
    if not ctx.metrics_results:
        return ToolRequestOutcome(
            tool="metrics_query",
            metric_query=MetricQuery(
                metric_id="FIXTURE_metric_a",
                window_start=date(2000, 1, 1),
                window_end=date(2000, 1, 7),
                dimensions={"FIXTURE_dimension": ["FIXTURE_value"]},
            ),
        )
    return FinalOutcome(summary="FIXTURE metrics done")


def kb_act(ctx: ModelContext):
    if not ctx.knowledge_results:
        return ToolRequestOutcome(
            tool="knowledge_search",
            knowledge_query=KnowledgeQuery(query="FIXTURE query", corpus_refs=["FIXTURE_corpus"]),
        )
    return FinalOutcome(summary="FIXTURE kb done")


@dataclass
class Harness:
    coordinator: Coordinator
    checkpointer: InMemorySaver
    model: FakeModel
    effect: FakeEffectPort
    runs: FakeRunStore
    assignments: FakeAssignmentStore
    coordinator_graph: Any
    specialist_graphs: dict[str, Any]
    journal: list[str] = field(default_factory=list)
    graphs: dict[str, Any] = field(default_factory=dict)


def make_harness(
    overrides: dict[tuple[str, str], Callable] | None = None,
    effect: FakeEffectPort | None = None,
    *,
    runs: Any = None,
    assignments: Any = None,
    checkpointer: Any = None,
    proposals: Any = None,
    child_scopes: Any = None,
    new_id: Callable[[str], str] | None = None,
    effect_catalog: Any = FIXTURE_CATALOG,
    investigate_gate: bool = False,
    tree_budget: Any = None,
    evidence_rules: Any = (),
    max_model_steps: int | None = None,
    answer_stream: Any = None,
    activity: Any = None,
    pause: Any = None,
    steering: Any = None,
    skills: Any = None,
    task_context: Any = None,
    guidance_wake: Any = None,
    max_task_messages: int = 10,
):
    """Store/checkpointer mặc định là bản in-memory; test integration truyền bản PostgreSQL. `skills`: port `skill_load`
    của agent điều phối (Spec 062 D24)."""
    journal: list[str] = []
    script = {
        (COORDINATOR, "act"): plan_delegate,
        (COORDINATOR, "synthesize"): synthesize_ok,
        (COORDINATOR, "revise"): revise_with_feedback,
        (COORDINATOR, "repair"): synthesize_ok,
        (SHAREPOINT, "act"): sharepoint_act,
        (KB, "act"): kb_act,
    } | (overrides or {})
    model = FakeModel(journal, script)
    checkpointer = checkpointer if checkpointer is not None else InMemorySaver()
    effect = effect or FakeEffectPort()
    common = dict(model=model, effect=effect, checkpointer=checkpointer, effect_catalog=effect_catalog,
                  tree_budget=tree_budget, evidence_rules=evidence_rules, max_model_steps=max_model_steps,
                  answer_stream=answer_stream, activity=activity, pause=pause, steering=steering,
                  task_context=task_context, guidance_wake=guidance_wake, max_task_messages=max_task_messages)
    # Một builder cho mọi agent (Spec 015); port theo binding của từng agent.
    coordinator_graph = build_agent_graph(**common, skills=skills)
    specialists = {
        SHAREPOINT: build_agent_graph(**common, metrics=FakeMetricsPort()),
        KB: build_agent_graph(**common, knowledge=FakeKnowledgePort()),
    }
    graphs = {COORDINATOR: coordinator_graph, **specialists}
    runs = runs if runs is not None else FakeRunStore(journal)
    assignments = assignments if assignments is not None else FakeAssignmentStore(journal)
    counter = iter(range(1, 1000))
    coordinator = Coordinator(
        coordinator_agent_id=COORDINATOR,
        graphs=graphs,
        runs=runs,
        assignments=assignments,
        proposals=proposals,
        child_scopes=child_scopes,
        new_id=new_id or (lambda prefix: f"{prefix}_{next(counter)}"),
        investigate_gate=investigate_gate,
        activity=activity,
    )
    return Harness(coordinator, checkpointer, model, effect, runs, assignments, coordinator_graph, specialists, journal,
                   graphs)


def start(h: Harness) -> RunRecord:
    return h.coordinator.start_run(
        org_id=ORG,
        initiator_id=FIXTURE_INITIATOR,
        objective="FIXTURE điều tra",
        scope_ref="FIXTURE_scope",
        input_refs=["FIXTURE_alert"],
        task_id="FIXTURE_task",
    )


def run_to_approval(h: Harness) -> RunRecord:
    parent = start(h)
    h.coordinator.dispatch_pending(parent.run_id)
    return h.runs.get(parent.run_id)


# --- Tests ---


def test_each_run_has_its_own_thread_equal_to_run_id():
    h = make_harness()
    parent = run_to_approval(h)
    children = [row for row in h.runs.rows.values() if row.parent_run_id == parent.run_id]
    threads = {item.config["configurable"]["thread_id"] for item in h.checkpointer.list(None)}

    assert len(children) == 2
    assert threads == {parent.run_id, *(c.run_id for c in children)}
    assert {a.child_run_id for a in h.assignments.list_for_parent(parent.run_id)} == {c.run_id for c in children}
    for child in children:
        graph = h.specialist_graphs[child.agent_id]
        assert graph.get_state(thread_config(child.run_id)).values["run_id"] == child.run_id
    assert h.coordinator_graph.get_state(thread_config(parent.run_id)).values["run_id"] == parent.run_id


def test_assignments_recorded_before_any_child_dispatch():
    h = make_harness()
    parent = start(h)

    assert parent.status == "waiting_children"
    rows = h.assignments.list_for_parent(parent.run_id)
    assert {r.delegation_key for r in rows} == {"metrics", "knowledge"}
    assert all(r.status == "pending_dispatch" for r in rows)
    # Spec 005 §2: fallback khi không có ChildScopeFactory dùng parent.scope_ref, không lấy từ model
    assert all(r.allowed_scope_ref == parent.scope_ref for r in rows)
    assert h.model.phases(SHAREPOINT) == [] and h.model.phases(KB) == []

    h.coordinator.dispatch_pending(parent.run_id)
    first_child_call = min(i for i, e in enumerate(h.journal) if e.startswith(f"model:{SHAREPOINT}") or e.startswith(f"model:{KB}"))
    created = [i for i, e in enumerate(h.journal) if e.startswith("assignment.created")]
    assert len(created) == 2 and max(created) < first_child_call


def test_parent_waits_until_every_child_result_arrives():
    h = make_harness()
    parent = start(h)
    first, second = h.assignments.list_for_parent(parent.run_id)

    h.coordinator.dispatch(first.assignment_id)
    assert h.runs.get(parent.run_id).status == "waiting_children"
    assert h.coordinator_graph.get_state(thread_config(parent.run_id)).next == ("await_children",)
    assert "synthesize" not in h.model.phases(COORDINATOR)

    h.coordinator.dispatch(second.assignment_id)
    assert h.runs.get(parent.run_id).status == "waiting_human"
    assert h.model.phases(COORDINATOR) == ["act", "synthesize"]


def test_child_results_keyed_by_assignment_id_without_overwrite():
    h = make_harness()
    parent = run_to_approval(h)
    rows = {r.assignment_id: r for r in h.assignments.list_for_parent(parent.run_id)}
    stored = h.coordinator_graph.get_state(thread_config(parent.run_id)).values["child_results"]

    assert set(stored) == set(rows)
    for assignment_id, value in stored.items():
        assert value["assignment_id"] == assignment_id
        assert value["delegation_key"] == rows[assignment_id].delegation_key
    by_key = {v["delegation_key"]: v for v in stored.values()}
    assert by_key["metrics"]["metrics_results"][0]["value"] == FIXTURE_METRICS_RESULT.value
    assert by_key["knowledge"]["knowledge_results"][0]["evidence"][0]["evidence_id"] == "FIXTURE_evidence"
    synth_ctx = next(c for c in h.model.calls if c.phase == "synthesize")
    assert set(synth_ctx.child_results) == set(rows)


def test_duplicate_child_result_does_not_trigger_second_synthesis():
    h = make_harness()
    parent = run_to_approval(h)
    row = h.assignments.list_for_parent(parent.run_id)[0]
    original = row.result
    duplicate = ChildResult.model_validate(original)

    assert h.coordinator.deliver_child_result(duplicate) is False
    assert h.model.phases(COORDINATOR).count("synthesize") == 1
    assert h.assignments.get(row.assignment_id).result == original
    assert h.runs.get(parent.run_id).status == "waiting_human"


def test_conflicting_child_result_is_rejected_and_first_result_kept():
    """Spec 017 mục 4: cùng assignment, khác nội dung → từ chối, không ghi đè, không resume lại."""
    h = make_harness()
    parent = run_to_approval(h)
    row = h.assignments.list_for_parent(parent.run_id)[0]
    original = row.result
    conflicting = ChildResult.model_validate(original).model_copy(update={"summary": "FIXTURE khác nội dung"})

    with pytest.raises(ChildResultConflict) as raised:
        h.coordinator.deliver_child_result(conflicting)
    assert (raised.value.assignment_id, raised.value.parent_run_id) == (row.assignment_id, parent.run_id)
    assert h.assignments.get(row.assignment_id).result == original
    assert h.model.phases(COORDINATOR).count("synthesize") == 1
    assert h.runs.get(parent.run_id).status == "waiting_human"


def test_lost_parent_wakeup_is_resumed_once_by_sweep(monkeypatch):
    """Spec 017 mục 1: kết quả con đã ghi nhưng cha chưa được đánh thức (crash giữa hai bước)."""
    h = make_harness()
    parent = start(h)
    first, second = h.assignments.list_for_parent(parent.run_id)
    h.coordinator.dispatch(first.assignment_id)
    with monkeypatch.context() as patch:
        patch.setattr(h.coordinator, "_resume_if_complete", lambda _parent_run_id: None)
        h.coordinator.dispatch(second.assignment_id)
    assert h.runs.get(parent.run_id).status == "waiting_children"
    assert all(item.result is not None for item in h.assignments.list_for_parent(parent.run_id))
    assert h.model.phases(COORDINATOR) == ["act"]

    resumed = h.coordinator.resume_completed_assignments(parent.run_id)

    assert resumed is not None and resumed.status == "waiting_human"
    assert h.coordinator.resume_completed_assignments(parent.run_id) is None
    assert h.model.phases(COORDINATOR) == ["act", "synthesize"]


def test_sweep_does_not_resume_parent_with_missing_child_result():
    h = make_harness()
    parent = start(h)
    first, _ = h.assignments.list_for_parent(parent.run_id)
    h.coordinator.dispatch(first.assignment_id)

    assert h.coordinator.resume_completed_assignments(parent.run_id) is None
    assert h.runs.get(parent.run_id).status == "waiting_children"
    assert h.model.phases(COORDINATOR) == ["act"]


class ReceiptEffectPort(FakeEffectPort):
    """Effect port giả trả receipt tùy ý (pending, trạng thái lạ, không khớp key) để kiểm graph."""

    def __init__(self, make_receipt: Callable[[EffectRequest], Any]):
        super().__init__()
        self.make_receipt = make_receipt

    def apply(self, request: EffectRequest):
        self.calls.append(request)
        return self.make_receipt(request)


@pytest.mark.parametrize("make_receipt", [
    pytest.param(lambda request: EffectReceipt(effect_key=request.effect_key, effect_id="FIXTURE_effect",
                                               status="pending"), id="pending"),
    pytest.param(lambda request: {"effect_key": request.effect_key, "effect_id": "FIXTURE_effect",
                                  "status": "unknown"}, id="unknown-status"),
    pytest.param(lambda request: EffectReceipt.model_construct(effect_key=request.effect_key,
                                                               effect_id="FIXTURE_effect", status="unknown"),
                 id="unknown-constructed"),
    pytest.param(lambda request: EffectReceipt(effect_key="FIXTURE_other_key", effect_id="FIXTURE_effect",
                                               status="succeeded", task_ref="FIXTURE_task_x"), id="key-mismatch"),
    pytest.param(lambda request: None, id="no-receipt"),
])
def test_unconfirmed_effect_receipt_fails_without_reapplying(make_receipt):
    """Spec 017 mục 2: receipt pending/không rõ → `effect_outcome_unconfirmed`, không coi là thành công."""
    effect = ReceiptEffectPort(make_receipt)
    h = make_harness(effect=effect)
    parent = run_to_approval(h)
    approve = DecisionInput(choice="approve", proposal_revision=1)

    done = h.coordinator.decide(parent.run_id, approve)

    assert done.status == "failed" and done.failure["code"] == "effect_outcome_unconfirmed"
    assert (done.output or {}).get("effect") != "applied"
    assert h.coordinator_graph.get_state(thread_config(parent.run_id)).next == ()
    assert h.coordinator.decide(parent.run_id, approve) == done
    assert len(effect.calls) == 1


def test_approve_creates_effect_once_even_when_decision_repeats():
    h = make_harness()
    parent = run_to_approval(h)
    assert parent.proposal["revision"] == 1
    approve = DecisionInput(choice="approve", proposal_revision=1)

    done = h.coordinator.decide(parent.run_id, approve)
    again = h.coordinator.decide(parent.run_id, approve)

    assert done.status == "succeeded" and done.output["effect"] == "applied"
    assert again == done
    assert len(h.effect.calls) == 1 and len(h.effect.committed) == 1
    request = h.effect.calls[0]
    assert request.proposal_revision == 1 and request.source_task_id == "FIXTURE_task"
    assert done.output["effect_key"] == request.effect_key


def test_replay_after_crash_reuses_effect_key_and_commits_once():
    h = make_harness(effect=FakeEffectPort(crash_after_commit=True))
    parent = run_to_approval(h)

    with pytest.raises(RuntimeError):
        h.coordinator.decide(parent.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert h.runs.get(parent.run_id).status == "running"
    assert h.coordinator_graph.get_state(thread_config(parent.run_id)).next == ("apply_effect",)

    done = h.coordinator.retry_from_checkpoint(parent.run_id)

    assert done.status == "succeeded"
    assert len(h.effect.calls) == 2
    assert h.effect.calls[0].effect_key == h.effect.calls[1].effect_key
    assert len(h.effect.committed) == 1
    assert h.model.phases(COORDINATOR) == ["act", "synthesize"]


def test_reject_ends_without_effect():
    h = make_harness()
    parent = run_to_approval(h)

    done = h.coordinator.decide(parent.run_id, DecisionInput(choice="reject", proposal_revision=1))

    assert done.status == "succeeded"
    assert done.output == {"effect": "not_applied", "reason": "rejected", "proposal_revision": 1}
    assert h.effect.calls == []
    with pytest.raises(InvalidRunState):
        h.coordinator.decide(parent.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert h.effect.calls == []


def test_revise_creates_new_revision_and_old_approval_is_not_applied():
    h = make_harness()
    parent = run_to_approval(h)

    revised = h.coordinator.decide(
        parent.run_id, DecisionInput(choice="revise", proposal_revision=1, comment="FIXTURE sửa tiêu đề")
    )
    assert revised.status == "waiting_human"
    assert revised.proposal["revision"] == 2
    assert revised.proposal["payload"]["title"] == "FIXTURE effect revised: FIXTURE sửa tiêu đề"
    assert revised.proposal["proposal_id"] == parent.proposal["proposal_id"]

    with pytest.raises(StaleProposalRevision):
        h.coordinator.decide(parent.run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert h.effect.calls == []

    done = h.coordinator.decide(parent.run_id, DecisionInput(choice="approve", proposal_revision=2))
    assert done.status == "succeeded"
    assert [c.proposal_revision for c in h.effect.calls] == [2]
    assert h.effect.calls[0].payload.title.startswith("FIXTURE effect revised")
    assert ":r2:" in h.effect.calls[0].effect_key


def test_graph_itself_ignores_decision_for_stale_revision():
    h = make_harness()
    parent = run_to_approval(h)
    h.coordinator.decide(parent.run_id, DecisionInput(choice="revise", proposal_revision=1, comment="FIXTURE sửa"))
    config = thread_config(parent.run_id)

    h.coordinator_graph.invoke(
        Command(resume={"choice": "approve", "proposal_revision": 1}), config, durability="sync"
    )

    snapshot = h.coordinator_graph.get_state(config)
    assert snapshot.next == ("await_decision",)
    assert snapshot.interrupts[0].value["proposal"]["revision"] == 2
    assert h.effect.calls == []


def test_every_agent_runs_the_same_graph():
    """Spec 015: một graph cho mọi agent; không còn nhánh relay/support_request riêng."""
    h = make_harness()
    node_sets = {frozenset(graph.get_graph().nodes) for graph in h.graphs.values()}
    assert len(node_sets) == 1
    nodes = next(iter(node_sets))
    assert {"act", "run_tool", "await_children", "record_proposal", "complete"} <= nodes
    assert not {"return_to_parent", "relay_complete", "finish"} & nodes


def test_agent_with_tool_can_delegate_again_in_the_same_run():
    """Agent vừa gọi tool vừa giao việc trong cùng run; cha nhận kết quả của cả nhánh (Q15.1–15.2)."""

    def sharepoint_reads_then_delegates(ctx: ModelContext):
        if not ctx.metrics_results:
            return sharepoint_act(ctx)
        if not ctx.child_results:
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key="help", target_agent_id=KB, objective="FIXTURE nhờ KB",
                allowed_scope_ref="FIXTURE_scope_metrics")])
        return FinalOutcome(summary="FIXTURE metrics + kb done")

    h = make_harness({(SHAREPOINT, "act"): sharepoint_reads_then_delegates})
    parent = run_to_approval(h)

    assert parent.status == "waiting_human"
    assert h.model.phases(SHAREPOINT) == ["act", "act", "synthesize"]
    sharepoint_run = next(r for r in h.runs.rows.values() if r.agent_id == SHAREPOINT)
    nested = [r for r in h.runs.rows.values() if r.parent_run_id == sharepoint_run.run_id]
    assert [r.agent_id for r in nested] == [KB]
    stored = h.coordinator_graph.get_state(thread_config(parent.run_id)).values["child_results"]
    metrics_branch = next(v for v in stored.values() if v["delegation_key"] == "metrics")
    assert metrics_branch["status"] == "succeeded"
    # Evidence thô của cả nhánh (tool của chính agent + nhánh con của nó) đi lên cha.
    assert metrics_branch["metrics_results"][0]["value"] == FIXTURE_METRICS_RESULT.value
    assert metrics_branch["knowledge_results"][0]["evidence"][0]["evidence_id"] == "FIXTURE_evidence"


def _kb_round(objective: str, key: str = "ask") -> DelegateOutcome:
    return DelegateOutcome(assignments=[DelegationRequest(
        delegation_key=key, target_agent_id=KB, objective=objective, allowed_scope_ref="FIXTURE_scope")])


def test_second_delegate_round_with_reused_key_creates_new_child_and_parent_gets_new_result():
    """D-1 (audit 01/10): model dùng lại `delegation_key` ở lượt delegate sau trong cùng run → platform dựng key mới
    (`ask#2`), con mới chạy với objective mới, cha chỉ nhận kết quả vòng 2 cho câu hỏi vòng 2."""
    seen: list[list[str]] = []

    def coordinator_act(ctx: ModelContext):
        rounds = len(ctx.child_results)
        seen.append(sorted(result.delegation_key for result in ctx.child_results.values()))
        if rounds == 0:
            return _kb_round("FIXTURE câu hỏi vòng 1")
        if rounds == 1:
            return _kb_round("FIXTURE câu hỏi vòng 2")
        return FinalOutcome(summary="FIXTURE xong hai vòng")

    def kb_answers(ctx: ModelContext):
        return FinalOutcome(summary=f"FIXTURE trả lời: {ctx.objective}")

    h = make_harness({(COORDINATOR, "act"): coordinator_act, (COORDINATOR, "synthesize"): coordinator_act,
                      (KB, "act"): kb_answers})
    done = run_to_approval(h)

    assert done.status == "succeeded"
    rows = sorted(h.assignments.list_for_parent(done.run_id), key=lambda row: row.delegation_key)
    assert [(row.delegation_key, row.objective) for row in rows] == [
        ("ask", "FIXTURE câu hỏi vòng 1"), ("ask#2", "FIXTURE câu hỏi vòng 2")]
    assert len({row.child_run_id for row in rows}) == 2
    kb_objectives = [ctx.objective for ctx in h.model.calls if ctx.agent_id == KB]
    assert kb_objectives == ["FIXTURE câu hỏi vòng 1", "FIXTURE câu hỏi vòng 2"]
    assert seen == [[], ["ask"], ["ask", "ask#2"]]
    stored = h.coordinator_graph.get_state(thread_config(done.run_id)).values["child_results"]
    round_two = next(value for value in stored.values() if value["delegation_key"] == "ask#2")
    assert round_two["summary"] == "FIXTURE trả lời: FIXTURE câu hỏi vòng 2"


def test_rerecording_the_same_delegate_round_stays_idempotent():
    """Ghi lại đúng một lượt delegate (graph dừng lại ở cùng interrupt: resume sau crash, retry sau wait access) trả
    assignment cũ, không tạo con thứ hai."""
    h = make_harness()
    parent = start(h)
    before = {row.delegation_key: row.assignment_id for row in h.assignments.list_for_parent(parent.run_id)}
    # Giả lập lượt bị cắt sau khi graph đã tới interrupt await_children nhưng trước khi run đổi trạng thái.
    h.runs.update(parent.run_id, status="running")

    again = h.coordinator.retry_from_checkpoint(parent.run_id)

    assert again.status == "waiting_children"
    after = {row.delegation_key: row.assignment_id for row in h.assignments.list_for_parent(parent.run_id)}
    assert after == before
    h.coordinator.dispatch_pending(parent.run_id)
    assert h.runs.get(parent.run_id).status == "waiting_human"
    assert h.model.phases(SHAREPOINT) == ["act", "act"] and h.model.phases(KB) == ["act", "act"]


def test_delegate_round_keeps_new_keys_and_renames_only_reused_ones():
    from harness.coordination.graphs import delegate_round

    def outcome(*keys):
        return DelegateOutcome(assignments=[DelegationRequest(
            delegation_key=key, target_agent_id=KB, objective="FIXTURE", allowed_scope_ref="FIXTURE_scope")
            for key in keys])

    assert [item["delegation_key"] for item in delegate_round(outcome("ask", "new"), {})] == ["ask", "new"]
    previous = {"a1": {"delegation_key": "ask"}, "a2": {"delegation_key": "ask#2"},
                "a3": {"delegation_key": "debate:r1:FIXTURE_kb"}}
    # Key đã dùng → `#n` nhỏ nhất chưa dùng (kể cả key khác trong cùng outcome); key vòng tranh luận không ảnh hưởng.
    assert [item["delegation_key"] for item in delegate_round(outcome("ask", "new", "ask#3"), previous)] == [
        "ask#4", "new", "ask#3"]
    # Tất định: chạy lại cùng state cho cùng key.
    assert delegate_round(outcome("ask"), previous) == delegate_round(outcome("ask"), previous)


def test_same_key_different_payload_is_a_conflict_not_a_silent_reuse():
    """Spec 003 §2: assignment cùng key khác nội dung (chỉ còn là chốt chặn sau khi graph dựng key theo lượt)."""
    h = make_harness()
    parent = start(h)
    with pytest.raises(InvalidRunState) as raised:
        h.coordinator._record_assignments(parent.run_id, [DelegationRequest(
            delegation_key="metrics", target_agent_id=KB, objective="FIXTURE việc khác",
            allowed_scope_ref="FIXTURE_scope").model_dump(mode="json")])
    assert type(raised.value).__name__ == "DelegationKeyConflict"
    assert len(h.assignments.list_for_parent(parent.run_id)) == 2


def test_flood_stays_hypothesis_and_unsupported_observation_is_blocked():
    h = make_harness()
    parent = run_to_approval(h)
    report = h.coordinator_graph.get_state(thread_config(parent.run_id)).values["report"]
    assert [o["statement"] for o in report["observations"]] == [FIXTURE_OBSERVATION.statement]
    assert [x["statement"] for x in report["hypotheses"]] == [FIXTURE_FLOOD_HYPOTHESIS.statement]

    flood_as_observation = Observation(
        statement=FIXTURE_FLOOD_HYPOTHESIS.statement, source_refs=["FIXTURE_unverified_weather_news"]
    )

    def synthesize_overclaims(_: ModelContext):
        return HumanRequestOutcome(
            wait_reason="approval",
            report=fixture_report(observations=[FIXTURE_OBSERVATION, flood_as_observation]),
            proposal=fixture_proposal(observations=[FIXTURE_OBSERVATION, flood_as_observation]),
        )

    bad = make_harness(
        {(COORDINATOR, "synthesize"): synthesize_overclaims, (COORDINATOR, "repair"): synthesize_overclaims}
    )
    done = run_to_approval(bad)

    # Sửa đúng 1 lần; vẫn vi phạm → lượt cuối không tool (AB-14): không phiếu duyệt, không effect, kết quả một phần.
    assert done.status == "succeeded" and done.output["partial"]["reason"] == "model_output_invalid"
    assert done.proposal is None
    assert bad.effect.calls == []
    assert bad.model.phases(COORDINATOR) == ["act", "synthesize", "repair", "finalize"]
    repair_context = next(ctx for ctx in bad.model.calls if ctx.phase == "repair")
    assert "FIXTURE_unverified_weather_news" in repair_context.feedback


def test_unsupported_claim_repaired_once_then_recorded():
    flood_as_observation = Observation(
        statement=FIXTURE_FLOOD_HYPOTHESIS.statement, source_refs=["FIXTURE_unverified_weather_news"]
    )

    def synthesize_overclaims(_: ModelContext):
        return HumanRequestOutcome(
            wait_reason="approval",
            report=fixture_report(observations=[FIXTURE_OBSERVATION, flood_as_observation]),
            proposal=fixture_proposal(observations=[FIXTURE_OBSERVATION, flood_as_observation]),
        )

    h = make_harness(
        {(COORDINATOR, "synthesize"): synthesize_overclaims, (COORDINATOR, "repair"): synthesize_ok}
    )
    parent = run_to_approval(h)

    assert parent.status == "waiting_human"
    state = h.coordinator_graph.get_state(thread_config(parent.run_id)).values
    assert state["proposal"]["revision"] == 1
    assert [o["statement"] for o in state["proposal"]["payload"]["observations"]] == [FIXTURE_OBSERVATION.statement]
    assert h.model.phases(COORDINATOR) == ["act", "synthesize", "repair"]
