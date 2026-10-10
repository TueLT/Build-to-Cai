"""Spec 062 §5: `join_task` trên graph hợp nhất với port giả.

- Run gốc lượt đầu thấy `running_tasks`; gọi `join_task(#n)` → port chuyển tin vào việc #n, run `succeeded` với dòng
  "→ Đã gửi vào #n …" (`joined_task`), không câu trả lời riêng.
- Số việc không hợp lệ → trả model sửa (làm như việc mới). Lượt sau không còn `running_tasks`.
- Run con không có `join_task`.

Mọi ID/nội dung là FIXTURE tổng hợp; port giả, không gọi DB/model thật.
"""

from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime.types import FinalOutcome, JoinTaskOutcome, ModelContext
from task_services.task_join import strip_mentions

COORD = topo.COORDINATOR


class FakeJoin:
    def __init__(self) -> None:
        self.joined: list[tuple[str, int]] = []

    def running_tasks(self, run_id: str) -> list[str]:
        return ["#2 · FIXTURE lập lịch ca sáng · đang làm"]

    def problem(self, run_id: str, task_number: int) -> str | None:
        return None if task_number == 2 else f"#{task_number} không phải việc đang chạy"

    def join(self, run_id: str, task_number: int) -> dict[str, Any]:
        self.joined.append((run_id, task_number))
        return {"number": task_number, "title": "FIXTURE lập lịch ca sáng", "mode": "guidance", "request_id": "req-2"}


def _harness(act, join: FakeJoin | None):
    journal: list[str] = []
    model = topo.FakeModel(journal, {(COORD, "act"): act})
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), effect=topo.FakeEffectPort(),
                              effect_catalog=topo.FIXTURE_CATALOG, task_join=join)
    runs, assignments = topo.FakeRunStore(journal), topo.FakeAssignmentStore(journal)
    counter = iter(range(1, 1000))
    coordinator = Coordinator(coordinator_agent_id=COORD, graphs={COORD: graph}, runs=runs, assignments=assignments,
                              new_id=lambda prefix: f"{prefix}_{next(counter)}")
    run = coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="@A01 ưu tiên ca sáng",
                                scope_ref="FIXTURE_scope")
    return model, runs.get(run.run_id)


def test_join_task_routes_message_and_ends_without_own_answer():
    join = FakeJoin()

    def act(context: ModelContext):
        assert context.can_join_task and context.running_tasks == ["#2 · FIXTURE lập lịch ca sáng · đang làm"]
        return JoinTaskOutcome(task_number=2)

    model, run = _harness(act, join)
    assert run.status == "succeeded"
    assert join.joined == [(run.run_id, 2)]
    assert run.output["joined_task"]["number"] == 2
    assert run.output["summary"] == "→ Đã gửi vào #2 FIXTURE lập lịch ca sáng"
    assert len(model.calls) == 1


def test_unknown_task_number_goes_back_to_model_and_later_turns_have_no_running_tasks():
    join = FakeJoin()

    def act(context: ModelContext):
        if context.running_tasks and context.feedback is None:
            return JoinTaskOutcome(task_number=9)
        return FinalOutcome(summary="FIXTURE làm như việc mới")

    model, run = _harness(act, join)
    assert run.status == "succeeded" and join.joined == []
    assert run.output["summary"] == "FIXTURE làm như việc mới"
    assert len(model.calls) >= 2


def test_without_port_no_join_task():
    def act(context: ModelContext):
        assert not context.can_join_task and context.running_tasks == []
        return FinalOutcome(summary="FIXTURE")

    _, run = _harness(act, None)
    assert run.status == "succeeded"


def test_strip_mentions_keeps_text_when_only_mentions():
    assert strip_mentions("@A01 @A02 ưu tiên ca sáng") == "ưu tiên ca sáng"
    assert strip_mentions("@A01") == "@A01"
    assert strip_mentions("ưu tiên @A01") == "ưu tiên @A01"
