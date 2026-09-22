"""Root run điều phối task status qua PgRunStore + outbox `task.status_changed`.

P03.9: root workflow owner tổng hợp; child run không tự complete task chung. Task HR
không có run nào trỏ tới nên giữ `open` (demo tuần 1 dừng ở đó). Database test dùng chung
nên module tự tạo org/principal riêng.
"""

import json
import uuid

import pytest
from sqlalchemy import insert, select

from governance.auth.repository import FilePolicyRepository
from persistence.harness_stores import PgRunStore
from persistence.schema import outbox_events, runs, tasks
from task_services.platform import PlatformServices


@pytest.fixture
def case(engine, tmp_path):
    suffix = uuid.uuid4().hex[:8]
    org, ops, hr, agent = (f"org-{suffix}", f"ops-{suffix}", f"hr-{suffix}", f"agent-{suffix}")
    policy_dir = tmp_path / "policies"
    policy_dir.mkdir(exist_ok=True)
    (policy_dir / f"{org}.json").write_text(
        json.dumps({"org_id": org, "grants": [], "approval_rules": []}), encoding="utf-8"
    )
    services = PlatformServices(engine, policies=FilePolicyRepository(policy_dir))
    for principal, kind in ((ops, "user"), (hr, "user"), (agent, "agent")):
        services.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    scope = services.identities.create_scope(org_id=org, initiator_user_id=ops, agent_id=agent, entries=[])

    task_a, task_hr = f"task-a-{suffix}", f"task-hr-{suffix}"
    root, child, late = (f"run-root-{suffix}", f"run-child-{suffix}", f"run-late-{suffix}")

    def run_row(run_id, *, parent=None, task_id=None):
        return dict(
            run_id=run_id,
            org_id=org,
            initiator_id=ops,
            agent_id=agent,
            objective="Fixture run",
            execution_scope_ref=scope,
            status="running",
            parent_run_id=parent,
            task_id=task_id,
        )

    with engine.begin() as conn:
        conn.execute(insert(tasks).values(
            task_id=task_a, org_id=org, requester_id=ops, assignee_ref=hr, objective="Task của root run",
        ))
        # Task HR: không run nào trỏ tới (P01.4).
        conn.execute(insert(tasks).values(
            task_id=task_hr, org_id=org, requester_id=ops, assignee_ref=hr, objective="Task HR",
        ))
        conn.execute(insert(runs).values(**run_row(root, task_id=task_a)))
        conn.execute(insert(runs).values(**run_row(child, parent=root, task_id=task_a)))
        conn.execute(insert(runs).values(**run_row(late, task_id=task_a)))

    return {
        "engine": engine, "org": org, "ops": ops, "hr": hr,
        "task": task_a, "task_hr": task_hr, "root": root, "child": child, "late": late,
    }


def task_row(engine, task_id):
    with engine.connect() as conn:
        return conn.execute(
            select(tasks.c.status, tasks.c.version).where(tasks.c.task_id == task_id)
        ).one()


def status_events(engine, org, task_id):
    with engine.connect() as conn:
        return conn.execute(
            select(outbox_events.c.correlation_id, outbox_events.c.aggregate_version, outbox_events.c.payload, outbox_events.c.audience)
            .where(outbox_events.c.org_id == org, outbox_events.c.aggregate_id == task_id,
                   outbox_events.c.event_type == "task.status_changed")
            .order_by(outbox_events.c.aggregate_version)
        ).all()


def test_root_run_dieu_phoi_task_qua_cac_trang_thai(case):
    store = PgRunStore(case["engine"])

    # Run "bắt đầu": open → in_progress.
    store.update(case["root"], expected_status={"running"}, status="running", output={"started": True})
    assert task_row(case["engine"], case["task"]).status == "in_progress"
    assert task_row(case["engine"], case["task"]).version == 1

    # Run chờ duyệt: in_progress → waiting.
    store.update(case["root"], expected_status={"running"}, status="waiting_human",
                 wait_reason="approval", wait_id="w-1", wait_revision=1)
    assert task_row(case["engine"], case["task"]).status == "waiting"

    # Run thành công: waiting → completed.
    store.update(case["root"], expected_status={"waiting_human"}, status="succeeded", output={"summary": "xong"})
    row = task_row(case["engine"], case["task"])
    assert row.status == "completed" and row.version == 3

    events = status_events(case["engine"], case["org"], case["task"])
    assert len(events) == 3
    assert all(event.correlation_id == case["root"] for event in events)
    assert [event.aggregate_version for event in events] == [1, 2, 3]
    assert all(event.payload == {"task_id": case["task"]} for event in events)
    assert all(set(event.audience.get("user_ids", [])) == {case["ops"], case["hr"]} for event in events)


def test_child_run_khong_tu_complete_task(case):
    store = PgRunStore(case["engine"])
    # Root chạy bình thường: open → in_progress → completed (open không nhảy terminal trực tiếp).
    store.update(case["root"], expected_status={"running"}, status="running", output={"started": True})
    store.update(case["root"], expected_status={"running"}, status="succeeded")
    completed = task_row(case["engine"], case["task"])
    assert completed.status == "completed"

    # Child cùng task kết thúc: task do root tổng hợp, child không đụng.
    store.update(case["child"], expected_status={"running"}, status="succeeded")
    assert task_row(case["engine"], case["task"]) == completed
    assert len(status_events(case["engine"], case["org"], case["task"])) == 2


def test_task_da_terminal_khong_chuyen_tiep(case):
    store = PgRunStore(case["engine"])
    store.update(case["root"], expected_status={"running"}, status="running", output={"started": True})
    store.update(case["root"], expected_status={"running"}, status="succeeded")
    terminal = task_row(case["engine"], case["task"])
    assert terminal.status == "completed"

    # Root run khác cùng task: completed là terminal, transition bị bỏ qua, không fail run.
    result = store.update(case["late"], expected_status={"running"}, status="failed")
    assert result is not None and result.status == "failed"
    assert task_row(case["engine"], case["task"]) == terminal
    assert len(status_events(case["engine"], case["org"], case["task"])) == 2


def test_task_hr_khong_run_giu_open(case, engine):
    store = PgRunStore(case["engine"])
    store.update(case["root"], expected_status={"running"}, status="succeeded")
    row = task_row(engine, case["task_hr"])
    assert row.status == "open" and row.version == 0
    assert status_events(case["engine"], case["org"], case["task_hr"]) == []
