"""Quét lost wake-up trên PostgreSQL (Spec 017 mục 1): kết quả con đã commit nhưng run cha chưa được đánh thức.

Model/metrics/knowledge là fake (FIXTURE) của test unit; store, checkpointer và effect là PostgreSQL thật.
Hành vi quét chuyển thể từ Hermes Agent `tools/async_delegation.py` (MIT), xem
docs/implementation/hermes-harness-provenance.md.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from harness.coordination.worker import Worker
from test_harness_on_postgres import checkpointer, fixture_task, pg_harness  # noqa: F401
import test_harness_topology as topo


def recovery_worker(engine, coordinator):
    # Run của harness topo không thuộc request nào (không lease): chỉ CAS chặn resume trùng.
    services = SimpleNamespace(queue=None, resolver=None)
    return Worker(engine, services=services, policies=None, org_id=topo.ORG,
                  coordinator_for_agent=lambda _agent_id: coordinator,
                  coordinator_for_run=lambda _run_id: coordinator)


def test_concurrent_sweeps_resume_lost_parent_wakeup_exactly_once(engine, checkpointer, monkeypatch):
    original = pg_harness(engine, checkpointer)
    parent = topo.start(original)
    first, second = original.assignments.list_for_parent(parent.run_id)
    original.coordinator.dispatch(first.assignment_id)
    # Crash giả lập: kết quả con cuối đã commit, lượt chết trước CAS/resume run cha.
    with monkeypatch.context() as patch:
        patch.setattr(original.coordinator, "_resume_if_complete", lambda _parent_run_id: None)
        original.coordinator.dispatch(second.assignment_id)
    assert original.runs.get(parent.run_id).status == "waiting_children"
    assert all(item.result is not None for item in original.assignments.list_for_parent(parent.run_id))
    assert original.model.phases(topo.COORDINATOR) == ["act"]

    # "Process mới": hai worker quét cùng lúc trên coordinator dựng lại từ PostgreSQL.
    fresh = pg_harness(engine, checkpointer)
    resume = fresh.coordinator.resume_completed_assignments
    race = threading.Barrier(2)

    def competing_resume(parent_run_id):
        if parent_run_id == parent.run_id:
            race.wait(timeout=10)
        return resume(parent_run_id)

    monkeypatch.setattr(fresh.coordinator, "resume_completed_assignments", competing_resume)
    workers = [recovery_worker(engine, fresh.coordinator) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        batches = list(pool.map(lambda worker: worker.resume_completed_assignments(), workers))

    recovered = [item for batch in batches for item in batch if item.run_id == parent.run_id]
    assert [item.status for item in recovered] == ["waiting_human"]
    assert fresh.runs.get(parent.run_id).status == "waiting_human"
    assert fresh.model.phases(topo.COORDINATOR) == ["synthesize"]
    monkeypatch.setattr(fresh.coordinator, "resume_completed_assignments", resume)
    assert [item for item in workers[0].resume_completed_assignments() if item.run_id == parent.run_id] == []


def test_sweep_skips_parent_still_waiting_for_a_child(engine, checkpointer):
    h = pg_harness(engine, checkpointer)
    parent = topo.start(h)
    first, _ = h.assignments.list_for_parent(parent.run_id)
    h.coordinator.dispatch(first.assignment_id)

    swept = recovery_worker(engine, h.coordinator).resume_completed_assignments()

    assert [item for item in swept if item.run_id == parent.run_id] == []
    assert h.runs.get(parent.run_id).status == "waiting_children"
    assert h.model.phases(topo.COORDINATOR) == ["act"]
