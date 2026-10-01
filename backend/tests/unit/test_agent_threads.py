"""Trao đổi giữa agent (Spec 037): trạng thái suy ra từ assignment/run con và loại message theo ID ổn định."""

import pytest

from persistence.message_kinds import published_message_kind
from task_services.agent_threads import current_holder, thread_status


@pytest.mark.parametrize(("assignment_status", "result", "child_status", "expected"), [
    ("pending_dispatch", None, None, "working"),
    ("dispatched", None, "queued", "working"),
    ("dispatched", None, "running", "working"),
    ("dispatched", None, "waiting_children", "working"),
    ("dispatched", None, "waiting_human", "waiting_human"),
    ("dispatched", None, "succeeded", "done"),
    ("completed", {"status": "succeeded"}, "succeeded", "done"),
    # Spec 036: run con `succeeded` nhưng kết quả một phần (dừng sớm vì budget).
    ("completed", {"status": "succeeded", "partial": {"reason": "budget"}}, "succeeded", "partial"),
    ("completed", {"status": "failed"}, "failed", "failed"),
    ("completed", {"status": "cancelled"}, "cancelled", "failed"),
    ("dispatched", None, "failed", "failed"),
    ("completed", {"status": "failed"}, None, "failed"),
])
def test_thread_status(assignment_status, result, child_status, expected):
    assert thread_status(assignment_status, result, child_status) == expected


def test_published_message_kind_follows_stable_ids():
    run = "run_1"
    assert published_message_kind(f"msg:{run}:final", run) == "result"
    assert published_message_kind(f"msg:{run}:wait:{run}:input:1:1", run) == "question"
    assert published_message_kind(f"msg:{run}:proposal:p1:2", run) == "approval"
    assert published_message_kind("msg_abc", run) == "message"  # reply của người cho run
    assert published_message_kind("msg_abc", None) == "message"
    assert published_message_kind("msg:run_2:final", run) == "message"  # ID của run khác


@pytest.mark.parametrize(("status", "wait", "child", "parent", "approver", "expected"), [
    ("working", None, "running", "waiting_children", None, ("working", "A02")),
    ("working", None, None, "waiting_children", None, ("working", "A02")),  # chưa dispatch
    ("working", None, "waiting_children", "waiting_children", None, ("delegating", "A02")),
    ("waiting_human", "input", "waiting_human", "waiting_children", None, ("answer", "user-1")),
    ("waiting_human", "access", "waiting_human", "waiting_children", None, ("answer", "user-1")),
    ("waiting_human", "approval", "waiting_human", "waiting_children", "user-2", ("approval", "user-2")),
    ("waiting_human", "approval", "waiting_human", "waiting_children", None, ("approval", None)),
    ("done", None, "succeeded", "waiting_children", None, ("synthesizing", "A01")),
    ("partial", None, "succeeded", "running", None, ("synthesizing", "A01")),
    ("done", None, "succeeded", "succeeded", None, ("done", None)),
    ("failed", None, "failed", "running", None, ("synthesizing", "A01")),
    ("failed", None, "failed", "failed", None, ("stopped", None)),
])
def test_current_holder(status, wait, child, parent, approver, expected):
    assert current_holder(status, wait, child, parent, from_agent="A01", to_agent="A02", requester="user-1",
                          approver=approver) == expected
