"""Trạng thái làm việc của agent theo run của chính viewer (apps/web/AGENT.md §9.12) trên PostgreSQL + HTTP thật.

Template `_sample` (org-sample). Run chèn thẳng vào DB với agent id riêng của test để không lẫn run của test khác trên
DB dùng chung. Dữ liệu tổng hợp.
"""

import uuid

import pytest
from sqlalchemy import delete, insert

from persistence.schema import execution_scopes, runs
from test_template_platform import MANAGER, NO_ROLE, ORG, REVIEWER, sample  # noqa: F401

URL = "/api/v1/agent-activity"


@pytest.fixture
def seed_runs(engine):
    tag = uuid.uuid4().hex[:8]
    created: list[str] = []
    scopes: list[str] = []

    def add(initiator: str, agent: str, status: str, parent: str | None = None) -> str:
        run_id = f"run-activity-{tag}-{len(created)}"
        scope = f"scope-{run_id}"
        with engine.begin() as conn:
            conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=ORG, initiator_user_id=initiator))
            conn.execute(insert(runs).values(
                run_id=run_id, org_id=ORG, initiator_id=initiator, agent_id=f"{agent}-{tag}", parent_run_id=parent,
                execution_scope_ref=scope, objective="tổng hợp", status=status,
                wait_reason="input" if status == "waiting_human" else None,
            ))
        created.append(run_id)
        scopes.append(scope)
        return run_id

    yield add, tag
    with engine.begin() as conn:
        # Run con trỏ run cha: xóa con trước.
        for run_id in reversed(created):
            conn.execute(delete(runs).where(runs.c.run_id == run_id))
        conn.execute(delete(execution_scopes).where(execution_scopes.c.scope_ref.in_(scopes)))


def items_for(client, headers, user, tag):
    response = client.get(URL, headers=headers(user))
    assert response.status_code == 200, response.text
    return {item["agent_id"].removesuffix(f"-{tag}"): item for item in response.json()["items"]
            if item["agent_id"].endswith(f"-{tag}")}


def test_states_come_from_active_runs_including_child_runs(sample, seed_runs):
    client, _, headers = sample
    add, tag = seed_runs
    root = add(MANAGER, "coord", "waiting_children")
    add(MANAGER, "analyst", "running", parent=root)
    add(MANAGER, "reader", "waiting_human", parent=root)
    add(MANAGER, "reader", "queued", parent=root)
    add(MANAGER, "asker", "waiting_human", parent=root)
    add(MANAGER, "finished", "succeeded", parent=root)
    add(MANAGER, "broken", "failed")

    items = items_for(client, headers, MANAGER, tag)
    # Agent gốc đang chờ việc đã giao là đang làm (không còn "đang chờ" như khi suy từ task).
    assert items["coord"] == {"agent_id": f"coord-{tag}", "state": "working", "working_runs": 1, "waiting_runs": 0}
    # Agent con có run (task chỉ sinh cho run gốc nên trước đây luôn "không có việc").
    assert items["analyst"]["state"] == "working"
    # Còn việc chạy thì là đang làm dù có run chờ người.
    assert items["reader"] == {"agent_id": f"reader-{tag}", "state": "working", "working_runs": 1, "waiting_runs": 1}
    assert items["asker"]["state"] == "waiting"
    # Run đã kết thúc không tính.
    assert "finished" not in items and "broken" not in items


def test_only_runs_of_the_viewer(sample, seed_runs):
    client, _, headers = sample
    add, tag = seed_runs
    add(REVIEWER, "private", "running")
    add(MANAGER, "mine", "running")

    assert set(items_for(client, headers, MANAGER, tag)) == {"mine"}
    assert set(items_for(client, headers, REVIEWER, tag)) == {"private"}
    # Member không role vẫn đọc được của chính mình (owner rule S2): không có run thì danh sách rỗng.
    assert items_for(client, headers, NO_ROLE, tag) == {}
