"""Assignment tới người, dispatch song song, cổng điều tra và loop budget (Spec 009 phase E).

Graph thật của harness chạy với model/store giả trong bộ nhớ; dữ liệu tổng hợp, không gọi
model/network thật. Test PostgreSQL end-to-end nằm ở `tests/integration/test_human_task.py`.
"""

import threading
import time
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from harness.coordination.graphs import (
    build_agent_graph, confirms_investigation, recursion_limit_for, thread_config,
)
from harness.coordination.orchestrator import (
    HUMAN_TASK_ACTION, AssignmentRecord, Coordinator, HumanAdmission, RunRecord,
)
from harness.runtime.types import (
    ChildResult, DecisionInput, DelegateOutcome, DelegationRequest, FinalOutcome, HumanTaskResult, MetricQuery,
    ToolRequestOutcome,
)
from template.interactions import decide_human_assignment, in_requester_chain
from tests.template_fixtures import load_template_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

TEMPLATES = FIXTURE_TEMPLATES
SAMPLE_B = load_template_dir(TEMPLATES / "_sample_b")
ORG, REQUESTER, COORD = "org-test", "user-requester", "coord"

# Tuyến báo cáo của _sample_b trong people.yaml (tổng hợp).
REPORTS_TO = {"user-b-desk-head": None, "user-b-desk-deputy": "user-b-desk-head", "user-b-ops-lead": "user-b-desk-head",
              "user-b-tech-1": "user-b-ops-lead", "user-b-tech-2": "user-b-ops-lead"}


# --- Luật giao việc cho người (S5, interaction rule) ---


def decide(requester: str, *, rules=SAMPLE_B.rules.interactions, agent="triage-lead", roles=("field-tech",),
           available=True, target="user-b-tech-1"):
    return decide_human_assignment(rules, agent_id=agent, requester_id=requester, target_id=target,
                                   target_role_ids=roles, target_available=available, reports_to=REPORTS_TO)


def test_in_chain_assignment_needs_no_approval_outside_chain_does():
    direct = decide("user-b-desk-head")
    assert direct.allowed and not direct.requires_approval and direct.rule_id == "lead-assigns-field-tech"
    # Phó quản lý không nằm trên tuyến báo cáo của kỹ thuật viên (S5).
    outside = decide("user-b-desk-deputy")
    assert outside.allowed and outside.requires_approval and outside.reason == "outside_requester_chain"
    # Giao cho chính requester là trong chuỗi.
    assert in_requester_chain("user-b-tech-1", "user-b-tech-1", REPORTS_TO)
    assert not in_requester_chain("user-b-tech-1", "user-b-ops-lead", REPORTS_TO)


def test_interaction_rule_can_require_approval_even_in_chain():
    rules = tuple(rule.model_copy(update={"requires_approval": True}) for rule in SAMPLE_B.rules.interactions)
    decision = decide("user-b-desk-head", rules=rules)
    assert decision.allowed and decision.requires_approval and decision.reason == "interaction_rule"


def test_assignment_without_rule_or_to_unavailable_member_is_refused():
    assert decide("user-b-desk-head", agent="desk-orchestrator").reason == "no_interaction_rule"
    assert decide("user-b-desk-head", roles=("ops-lead",)).reason == "no_interaction_rule"
    assert decide("user-b-desk-head", available=False).reason == "assignee_unavailable"
    assert not decide("user-b-desk-head", available=False).allowed


# --- Store giả an toàn luồng ---


class Runs:
    def __init__(self):
        self.rows: dict[str, RunRecord] = {}
        self.lock = threading.Lock()

    def create(self, run):
        with self.lock:
            return self.rows.setdefault(run.run_id, run)

    def get(self, run_id):
        return self.rows[run_id]

    def update(self, run_id, *, expected_status=None, expected_wait=None, **changes):
        with self.lock:
            current = self.rows[run_id]
            if expected_status is not None and current.status not in expected_status:
                return None
            if expected_wait is not None and (current.wait_id, current.wait_revision) != expected_wait:
                return None
            self.rows[run_id] = current.model_copy(update=changes)
            return self.rows[run_id]


class Assignments:
    def __init__(self):
        self.rows: dict[str, AssignmentRecord] = {}
        self.lock = threading.Lock()

    def create(self, assignment):
        with self.lock:
            for row in self.rows.values():
                if (row.parent_run_id, row.delegation_key) == (assignment.parent_run_id, assignment.delegation_key):
                    return row
            self.rows[assignment.assignment_id] = assignment
            return assignment

    def get(self, assignment_id):
        return self.rows[assignment_id]

    def list_for_parent(self, parent_run_id):
        return [row for row in self.rows.values() if row.parent_run_id == parent_run_id]

    def _cas(self, assignment_id, expected, **changes):
        with self.lock:
            row = self.rows[assignment_id]
            if row.status != expected:
                return False
            self.rows[assignment_id] = row.model_copy(update=changes)
            return True

    def mark_dispatched(self, assignment_id):
        return self._cas(assignment_id, "pending_dispatch", status="dispatched")

    def approve(self, assignment_id):
        return self._cas(assignment_id, "pending_approval", status="pending_dispatch")

    def record_result(self, assignment_id, result):
        with self.lock:
            row = self.rows[assignment_id]
            if row.result is not None:
                return False
            self.rows[assignment_id] = row.model_copy(update={"status": "completed", "result": result})
            return True


class Proposals:
    def __init__(self):
        self.recorded: list[dict[str, Any]] = []

    def record_proposal(self, run, proposal):
        self.recorded.append(proposal)


class HumanPort:
    """Principal bắt đầu bằng `user-` là con người; `user-far` nằm ngoài chuỗi requester."""

    def __init__(self, assignments: Assignments):
        self.assignments = assignments
        self.dispatched: list[str] = []

    def admit(self, parent, request):
        if not request.target_agent_id.startswith("user-"):
            return None
        return HumanAdmission(requires_approval=request.target_agent_id == "user-far")

    def dispatch(self, assignment):
        if self.assignments._cas(assignment.assignment_id, "pending_dispatch", status="dispatched",
                                 task_id=f"task-{assignment.delegation_key}"):
            self.dispatched.append(assignment.assignment_id)
            return f"task-{assignment.delegation_key}"
        return None


class Model:
    """Coordinator giao `targets` ở bước plan rồi tổng hợp; specialist chạy `act`."""

    def __init__(self, targets, act=None):
        self.targets = targets
        self.act = act
        self.contexts = []
        self.lock = threading.Lock()

    def decide(self, context):
        with self.lock:
            self.contexts.append(context)
        if context.agent_id == COORD and context.phase == "act":
            return DelegateOutcome(assignments=[DelegationRequest(
                delegation_key=f"k-{target}", target_agent_id=target, objective=f"Việc cho {target}",
                allowed_scope_ref="ignored") for target in self.targets])
        if context.agent_id == COORD:
            return FinalOutcome(summary="Đã tổng hợp")
        return self.act(context) if self.act else FinalOutcome(summary=f"{context.agent_id} xong")


def coordinator(model, specialists=(), *, concurrency=1, investigate_gate=False, max_steps=None):
    saver = InMemorySaver()
    runs, assignments = Runs(), Assignments()
    graphs = {agent: build_agent_graph(model=model, checkpointer=saver, max_model_steps=max_steps)
              for agent in (COORD, *specialists)}
    counter = iter(range(1, 10_000))
    lock = threading.Lock()

    def new_id(prefix):
        with lock:
            return f"{prefix}_{next(counter)}"

    human = HumanPort(assignments)
    proposals = Proposals()
    coord = Coordinator(coordinator_agent_id=COORD, graphs=graphs, runs=runs,
                        assignments=assignments, proposals=proposals, new_id=new_id, human_tasks=human,
                        dispatch_concurrency=concurrency, investigate_gate=investigate_gate,
                        recursion_limit=recursion_limit_for(max_steps) if max_steps else None)
    return coord, runs, assignments, human, proposals


def start(coord):
    run = coord.start_run(org_id=ORG, initiator_id=REQUESTER, objective="Điều tra", scope_ref="scope")
    coord.dispatch_pending(run.run_id)
    return run.run_id


# --- Dispatch song song (Spec 009 §6) ---


def test_parallel_dispatch_runs_siblings_concurrently():
    barrier = threading.Barrier(3, timeout=5)

    def act(context):
        barrier.wait()  # dispatch tuần tự sẽ làm barrier hết hạn (BrokenBarrierError)
        return FinalOutcome(summary=f"{context.agent_id} xong")

    agents = ["spec-a", "spec-b", "spec-c"]
    model = Model(agents, act)
    coord, runs, assignments, _, _ = coordinator(model, agents, concurrency=3)
    run_id = start(coord)
    assert runs.get(run_id).status == "succeeded"
    assert {row.status for row in assignments.list_for_parent(run_id)} == {"completed"}
    # Parent resume đúng một lần dù ba nhánh xong gần như cùng lúc.
    assert [c.phase for c in model.contexts if c.agent_id == COORD] == ["act", "synthesize"]


def test_parallel_dispatch_is_bounded_by_concurrency_setting():
    active, peak, lock = 0, 0, threading.Lock()

    def act(context):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.15)
        with lock:
            active -= 1
        return FinalOutcome(summary="xong")

    agents = ["spec-a", "spec-b", "spec-c", "spec-d"]
    coord, runs, _, _, _ = coordinator(Model(agents, act), agents, concurrency=2)
    run_id = start(coord)
    assert runs.get(run_id).status == "succeeded"
    assert peak == 2


def test_sequential_dispatch_when_concurrency_is_one():
    active, peak, lock = 0, 0, threading.Lock()

    def act(context):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return FinalOutcome(summary="xong")

    agents = ["spec-a", "spec-b"]
    coord, runs, _, _, _ = coordinator(Model(agents, act), agents, concurrency=1)
    assert runs.get(start(coord)).status == "succeeded" and peak == 1


# --- Human task trong orchestrator ---


def human_result(assignment: AssignmentRecord, outcome="done", summary="Đã kiểm tra, thiết bị bình thường"):
    return ChildResult(assignment_id=assignment.assignment_id, delegation_key=assignment.delegation_key,
                       child_run_id=None, agent_id=assignment.target_agent_id, status="succeeded",
                       assignee_kind="user", human_result=HumanTaskResult(
                           task_id=assignment.task_id, assignee_ref=assignment.target_agent_id,
                           outcome=outcome, summary=summary))


def test_human_assignment_waits_like_a_child_and_resumes_on_result():
    model = Model(["spec-a", "user-tech"])
    coord, runs, assignments, human, _ = coordinator(model, ["spec-a"], concurrency=2)
    run_id = start(coord)
    rows = {row.target_agent_id: row for row in assignments.list_for_parent(run_id)}
    assert rows["user-tech"].assignee_kind == "user" and rows["user-tech"].child_run_id is None
    assert rows["user-tech"].status == "dispatched" and human.dispatched == [rows["user-tech"].assignment_id]
    # Agent sibling xong nhưng người chưa gửi kết quả: run cha vẫn chờ.
    assert rows["spec-a"].status == "completed" and runs.get(run_id).status == "waiting_children"

    assert coord.deliver_child_result(human_result(assignments.get(rows["user-tech"].assignment_id)))
    assert runs.get(run_id).status == "succeeded"
    synth = [c for c in model.contexts if c.agent_id == COORD and c.phase == "synthesize"][0]
    delivered = synth.child_results[rows["user-tech"].assignment_id]
    assert delivered.human_result.outcome == "done" and delivered.assignee_kind == "user"
    # Kết quả trùng (ví dụ worker chạy lại) không resume lần nữa.
    assert not coord.deliver_child_result(human_result(assignments.get(rows["user-tech"].assignment_id)))


def test_outside_chain_assignment_opens_approval_before_task():
    model = Model(["user-far"])
    coord, runs, assignments, human, proposals = coordinator(model)
    run_id = start(coord)
    run = runs.get(run_id)
    (row,) = assignments.list_for_parent(run_id)
    assert (run.status, run.wait_reason) == ("waiting_human", "approval")
    assert row.status == "pending_approval" and human.dispatched == []
    assert run.proposal["action"] == HUMAN_TASK_ACTION and run.proposal["recipient_ref"] == "user-far"
    assert proposals.recorded == [run.proposal] and run.wait_id == run.proposal["proposal_id"]

    coord.decide(run_id, DecisionInput(choice="approve", proposal_revision=1))
    assert runs.get(run_id).status == "waiting_children" and runs.get(run_id).proposal is None
    coord.dispatch_pending(run_id)  # worker gọi sau decide
    assert human.dispatched == [row.assignment_id]
    coord.deliver_child_result(human_result(assignments.get(row.assignment_id)))
    assert runs.get(run_id).status == "succeeded"


def test_rejected_assignment_returns_cannot_do_without_task():
    model = Model(["user-far"])
    coord, runs, assignments, human, _ = coordinator(model)
    run_id = start(coord)
    coord.decide(run_id, DecisionInput(choice="reject", proposal_revision=1, comment="Không cần"))
    assert human.dispatched == [] and runs.get(run_id).status == "succeeded"
    (row,) = assignments.list_for_parent(run_id)
    result = ChildResult.model_validate(row.result).human_result
    assert (result.outcome, result.reason) == ("cannot_do", "not_approved") and "Không cần" in result.summary


def test_requester_cancel_is_delivered_as_cannot_do():
    model = Model(["user-tech"])
    coord, runs, assignments, _, _ = coordinator(model)
    run_id = start(coord)
    (row,) = assignments.list_for_parent(run_id)
    cancelled = human_result(row, outcome="cannot_do", summary="Requester đã hủy việc này")
    cancelled = cancelled.model_copy(update={"human_result": cancelled.human_result.model_copy(
        update={"reason": "cancelled_by_requester"})})
    coord.deliver_child_result(cancelled)
    synth = [c for c in model.contexts if c.agent_id == COORD and c.phase == "synthesize"][0]
    assert synth.child_results[row.assignment_id].human_result.reason == "cancelled_by_requester"
    assert runs.get(run_id).status == "succeeded"


# --- Cổng "có điều tra không?" ---


@pytest.mark.parametrize(("text", "expected"), [
    ("Có", True), ("có, điều tra đi", True), ("Đồng ý.", True), ("ok", True), ("yes please", True),
    ("Không", False), ("không cần", False), ("ko", False), ("để mai", False), ("", False),
    ("Có thể để sau", False), ("có lẽ", False),
])
def test_confirms_investigation_is_explicit(text, expected):
    assert confirms_investigation(text) is expected


def reply(coord, runs, run_id, text):
    run = runs.get(run_id)
    return coord.reply(run_id, wait_id=run.wait_id, wait_revision=run.wait_revision, actor_id=REQUESTER, text=text)


def test_investigate_gate_asks_before_first_delegation():
    model = Model(["spec-a"])
    coord, runs, assignments, _, _ = coordinator(model, ["spec-a"], investigate_gate=True)
    run_id = start(coord)
    run = runs.get(run_id)
    assert (run.status, run.wait_reason) == ("waiting_human", "input")
    assert run.wait_id == f"{run_id}:investigate" and "điều tra" in run.output["question"]
    assert assignments.list_for_parent(run_id) == []  # chưa ghi assignment trước khi xác nhận

    reply(coord, runs, run_id, "Có")
    coord.dispatch_pending(run_id)
    assert runs.get(run_id).status == "succeeded" and len(assignments.list_for_parent(run_id)) == 1


def test_investigate_gate_no_ends_run_with_clear_final():
    coord, runs, assignments, _, _ = coordinator(Model(["spec-a"]), ["spec-a"], investigate_gate=True)
    run_id = start(coord)
    done = reply(coord, runs, run_id, "Không, chưa cần")
    assert done.status == "succeeded" and done.output["investigation"] == "declined"
    assert "không tiến hành điều tra" in done.output["summary"]
    assert assignments.list_for_parent(run_id) == []


def test_investigate_gate_only_applies_to_root_runs():
    coord, runs, assignments, _, _ = coordinator(Model(["spec-a"]), ["spec-a"], investigate_gate=False)
    assert runs.get(start(coord)).status == "succeeded"


# --- Loop budget (B4) ---


def looping_tool(context):
    return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
        metric_id="m", window_start="2026-09-01", window_end="2026-09-07"))


class Metrics:
    def read_metrics(self, query, *, scope_ref):
        from harness.runtime.types import MetricsResult, MetricWindow
        return MetricsResult(status="no_data", metric_id=query.metric_id, unit="u", formula_ref="f",
                             window=MetricWindow(start=query.window_start, end=query.window_end))


def test_specialist_exhausting_loop_budget_ends_with_partial_result():
    # Spec 036: lượt cuối là lượt `finalize` không tool; model vẫn đòi tool thì platform tự lập kết quả một phần.
    calls = []

    class Looping:
        def decide(self, context):
            calls.append(context.phase)
            return looping_tool(context)

    graph = build_agent_graph(model=Looping(), checkpointer=InMemorySaver(), metrics=Metrics(), max_model_steps=3)
    config = thread_config("run-loop", recursion_limit_for(3))
    graph.invoke({"run_id": "run-loop", "agent_id": "spec", "objective": "o", "scope_ref": "s"}, config)
    values = graph.get_state(config).values
    assert calls == ["act", "act", "finalize"]
    assert values["status"] == "succeeded" and values.get("failure") is None
    assert values["result"]["partial"] == {"reason": "budget_exhausted", "budget": "run_steps",
                                           "finished_by": "platform"}
    assert "kết quả một phần" in values["result"]["summary"]


def test_coordinator_loop_budget_last_step_answers_instead_of_asking_again():
    class Stubborn:
        """Coordinator luôn hỏi lại requester; lượt cuối (finalize) mới trả kết quả."""

        def decide(self, context):
            from harness.runtime.types import FinalOutcome, HumanRequestOutcome
            if context.phase == "finalize":
                return FinalOutcome(summary="Kết quả với phần đã có")
            return HumanRequestOutcome(wait_reason="input", question="Bạn cần gì thêm?")

    coord, runs, _, _, _ = coordinator(Stubborn(), max_steps=2)
    run_id = start(coord)
    done = reply(coord, runs, run_id, "thêm 1")
    assert done.status == "succeeded" and done.failure is None
    assert done.output["summary"] == "Kết quả với phần đã có"
    assert done.output["partial"] == {"reason": "budget_exhausted", "budget": "run_steps", "finished_by": "model"}


def test_recursion_limit_leaves_room_for_budget():
    # Không có budget: recursion limit mặc định của LangGraph (25) chặn trước bằng exception.
    graph = build_agent_graph(model=type("M", (), {"decide": lambda self, c: looping_tool(c)})(),
                                   checkpointer=InMemorySaver(), metrics=Metrics(), max_model_steps=20)
    config = thread_config("run-deep", recursion_limit_for(20))
    graph.invoke({"run_id": "run-deep", "agent_id": "spec", "objective": "o", "scope_ref": "s"}, config)
    values = graph.get_state(config).values
    assert values["model_steps"] == 20 and values["result"]["partial"]["budget"] == "run_steps"


# --- Thông số env (T08) ---


def test_dispatch_concurrency_setting_is_validated(monkeypatch):
    from harness.coordination.runner import MAX_DISPATCH_CONCURRENCY, dispatch_concurrency_from_env
    from runtime_config import ConfigurationError

    monkeypatch.delenv("CAI_DISPATCH_MAX_CONCURRENCY", raising=False)
    assert dispatch_concurrency_from_env() == 4
    monkeypatch.setenv("CAI_DISPATCH_MAX_CONCURRENCY", "8")
    assert dispatch_concurrency_from_env() == 8
    for bad in ("0", "-1", "abc", str(MAX_DISPATCH_CONCURRENCY + 1)):
        monkeypatch.setenv("CAI_DISPATCH_MAX_CONCURRENCY", bad)
        with pytest.raises(ConfigurationError):
            dispatch_concurrency_from_env()


def test_runner_settings_read_loop_budget(monkeypatch):
    from harness.coordination.runner import RunnerSettings
    from runtime_config import ConfigurationError

    for name, value in {"CAI_WORKER_POLL_SECONDS": "1", "CAI_MODEL_TIMEOUT_SECONDS": "10",
                        "CAI_MODEL_MAX_OUTPUT_TOKENS": "100", "CAI_APPROVAL_TTL_HOURS": "1",
                        "CAI_OUTBOX_DISPATCH_BATCH": "10", "CAI_RUN_MAX_MODEL_STEPS": "5",
                        "CAI_DISPATCH_MAX_CONCURRENCY": "2"}.items():
        monkeypatch.setenv(name, value)
    settings = RunnerSettings.from_env()
    assert (settings.max_model_steps, settings.dispatch_max_concurrency) == (5, 2)
    monkeypatch.setenv("CAI_RUN_MAX_MODEL_STEPS", "0")
    with pytest.raises(ConfigurationError):
        RunnerSettings.from_env()


def test_assignment_completed_wire_event_supports_human_tasks():
    """Event `assignment.completed` (Spec 009 §10): human task không có child run mà có task_id."""
    from datetime import UTC, datetime

    from api.stream import wire_event

    row = {"event_id": "evt-1", "schema_version": "1", "aggregate_type": "assignment", "aggregate_id": "asg-1",
           "aggregate_version": 1, "event_type": "assignment.completed", "created_at": datetime.now(UTC),
           "correlation_id": "run-1", "causation_id": None,
           "payload": {"assignment_id": "asg-1", "parent_run_id": "run-1", "child_run_id": None,
                       "task_id": "task-1", "assignee_kind": "user"}}
    event = wire_event(row)
    assert event is not None and event["payload"]["task_id"] == "task-1" and event["payload"]["child_run_id"] is None
