"""Fencing theo lượt (Spec 044) ở mức unit: fence mất chặn mọi điểm kiểm không cần DB, checkpointer bọc fence dừng graph
trước bước kế (kể cả khi LangGraph ghi checkpoint ở thread nền), dispatch song song mang fence; lỗi resume sau reply trong
lượt worker vẫn thành `execution_failed` ngay (Q5, 02/10/2026), riêng mất lease thì lan ra. Không cần PostgreSQL."""

import threading
from contextlib import contextmanager
from typing import TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

import test_harness_topology as topo
from harness.coordination.orchestrator import Coordinator
from persistence import lease_fence
from persistence.checkpoint import FencedCheckpointWrites
from persistence.lease_fence import LeaseLost, PassFence, holding
from test_access_wait import leaf_harness, reply


class MemoryFence(PassFence):
    """Fence không DB: "còn giữ lượt" là cờ `held`; ghi lại thread của mỗi lần kiểm."""

    def __init__(self):
        super().__init__(engine=None, request_id="req_fence", token=7)
        self.held = True
        self.threads: list[str] = []

    def check_in(self, conn):
        self.threads.append(threading.current_thread().name)
        if self.lost or not self.held:
            self.lost = True
            raise LeaseLost(self.request_id, self.token)

    @contextmanager
    def guard(self):
        self.check_in(None)
        yield


class FencedMemorySaver(FencedCheckpointWrites, InMemorySaver):
    pass


class State(TypedDict, total=False):
    steps: list[str]


def two_step_graph(fence, saver, lose_after_first=True):
    calls = []

    def first(state):
        calls.append("first")
        if lose_after_first:
            fence.mark_lost()  # heartbeat thấy lượt đã bị reclaim trong lúc bước đang chạy
        return {"steps": [*state.get("steps", []), "first"]}

    def second(state):
        calls.append("second")
        return {"steps": [*state.get("steps", []), "second"]}

    builder = StateGraph(State)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    return builder.compile(checkpointer=saver), calls


def test_lost_fence_rejects_every_check_without_touching_the_database():
    fence = MemoryFence()
    fence.mark_lost()
    with holding(fence):
        with pytest.raises(LeaseLost):
            PassFence.check_in(fence, conn=None)  # bản gốc: cờ lost raise trước khi dùng conn
        with pytest.raises(LeaseLost):
            with PassFence.guard(fence):
                pass  # engine=None: chưa mở transaction nào


def test_outside_a_pass_checks_are_no_ops():
    assert lease_fence.current() is None
    lease_fence.check_in(conn=None)
    with lease_fence.guard():
        pass


def test_fenced_checkpointer_stops_the_graph_before_the_next_step():
    fence = MemoryFence()
    saver = FencedMemorySaver()
    graph, calls = two_step_graph(fence, saver)
    config = {"configurable": {"thread_id": "run_fence"}}
    with holding(fence), pytest.raises(LeaseLost):
        graph.invoke({"steps": []}, config, durability="sync")
    # Bước sau không chạy; checkpoint của bước vừa xong không được ghi (worker mới resume từ checkpoint trước đó).
    assert calls == ["first"]
    assert "first" not in (graph.get_state(config).values.get("steps") or [])
    assert fence.threads  # contextvar tới được nơi LangGraph ghi checkpoint (kể cả thread nền)


def test_fenced_checkpointer_while_lease_is_held_runs_like_a_plain_saver():
    fence = MemoryFence()
    graph, calls = two_step_graph(fence, FencedMemorySaver(), lose_after_first=False)
    config = {"configurable": {"thread_id": "run_held"}}
    with holding(fence):
        graph.invoke({"steps": []}, config, durability="sync")
    assert calls == ["first", "second"]
    assert graph.get_state(config).values["steps"] == ["first", "second"]


def test_parallel_dispatch_branches_carry_the_pass_fence():
    seen = []

    class Runs:
        def get(self, run_id):
            return type("Run", (), {"status": "waiting_children"})()

    class Assignments:
        def list_for_parent(self, run_id):
            return [type("A", (), {"assignment_id": f"asg_{i}", "status": "pending_dispatch"})() for i in range(3)]

    coordinator = Coordinator(coordinator_agent_id="a", graphs={}, runs=Runs(), assignments=Assignments(),
                              dispatch_concurrency=3)
    coordinator.dispatch = lambda assignment_id: seen.append((assignment_id, lease_fence.current()))
    fence = MemoryFence()
    with holding(fence):
        coordinator.dispatch_pending("run_parent")
    assert sorted(item[0] for item in seen) == ["asg_0", "asg_1", "asg_2"]
    assert all(item[1] is fence for item in seen)


def test_resume_error_inside_a_worker_pass_fails_run_immediately():
    """Q5 (Project Lead 02/10/2026, bỏ Spec 044 §3 mục 8): trong lượt worker, lỗi model/tool khi resume sau reply làm run
    `execution_failed` ngay và kết quả `failed` về run cha — không retry/dead letter. (Exception của tool không còn tới
    đây: graph đổi thành kết quả lỗi, R-02; lỗi ngoài tool — ở đây lượt model — vẫn đi đường này.)"""
    coordinator, parent, runs, assignments, _, metrics, model = leaf_harness()
    assignment = next(a for a in assignments.list_for_parent(parent.run_id) if a.target_agent_id == topo.SHAREPOINT)
    waiting = runs.get(assignment.child_run_id)

    def broken_model(ctx):
        raise RuntimeError("model port lỗi (tổng hợp)")

    metrics.allowed = True
    model.script[(topo.SHAREPOINT, "act")] = broken_model
    with holding(MemoryFence()):
        failed = reply(coordinator, waiting)
    assert (failed.status, failed.failure["code"]) == ("failed", "execution_failed")
    assert assignments.get(assignment.assignment_id).result["status"] == "failed"


@pytest.mark.parametrize("cause", ["lease_lost", "fence_lost"])
def test_lease_lost_during_resume_propagates_instead_of_execution_failed(cause):
    """Mất lease khi resume sau reply không phải lỗi của run: lan ra worker (bỏ lượt), run không bị đánh dấu `failed`."""
    coordinator, parent, runs, assignments, _, metrics, _ = leaf_harness()
    assignment = next(a for a in assignments.list_for_parent(parent.run_id) if a.target_agent_id == topo.SHAREPOINT)
    waiting = runs.get(assignment.child_run_id)
    fence = MemoryFence()

    def broken_tool(*args, **kwargs):
        if cause == "lease_lost":
            raise LeaseLost(fence.request_id, fence.token)
        fence.mark_lost()  # heartbeat gia hạn thất bại trong lúc tool lỗi
        raise RuntimeError("connector lỗi (tổng hợp)")

    metrics.read_metrics = broken_tool
    with holding(fence), pytest.raises(LeaseLost if cause == "lease_lost" else RuntimeError):
        reply(coordinator, waiting)
    assert runs.get(waiting.run_id).status == "running"
    assert assignments.get(assignment.assignment_id).result is None
