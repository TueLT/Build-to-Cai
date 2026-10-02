"""Tạm dừng và đổi hướng (Spec 045) trên graph hợp nhất + Coordinator in-memory.

Dùng harness của `test_harness_topology` (port giả, dữ liệu FIXTURE tổng hợp, model scripted). Cờ tạm dừng là port giả
(`FlagPause`); integration trên PostgreSQL + HTTP: `tests/integration/test_pause_and_redirect_flow.py`.
"""

import pytest
from langgraph.types import Command

import test_harness_topology as topo
from harness.coordination.graphs import thread_config
from harness.coordination.orchestrator import InvalidRunState
from observability.tracing import _segment_input


class FlagPause:
    """Cờ tạm dừng chung cho cả cây (như cột `turn_requests.pause_requested_at`)."""

    def __init__(self, flag: bool = False) -> None:
        self.flag = flag
        self.fired = False

    def pause_requested(self, run_id: str) -> bool:
        return self.flag

    def press_during(self, agent_id: str, phase: str, script):
        """Kịch bản model bật cờ ngay trong lượt model của (agent, phase) — người bấm dừng lúc model đang chạy."""
        def decide(ctx):
            if (ctx.agent_id, ctx.phase) == (agent_id, phase) and not self.fired:
                self.flag, self.fired = True, True
            return script(ctx)
        return decide


def children(h, parent_run_id):
    """Run con đã được tạo của run cha, theo agent nhận."""
    return {item.target_agent_id: h.runs.get(item.child_run_id)
            for item in h.assignments.list_for_parent(parent_run_id) if item.child_run_id in h.runs.rows}


def paused_tree():
    """Run gốc giao cho SHAREPOINT + KB; người bấm dừng trong lượt model đầu của SHAREPOINT."""
    pause = FlagPause()
    h = topo.make_harness({(topo.SHAREPOINT, "act"): pause.press_during(topo.SHAREPOINT, "act", topo.sharepoint_act)},
                          pause=pause)
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)
    return h, pause, h.runs.get(root.run_id), children(h, root.run_id)


def test_pause_stops_child_before_tool_and_next_child_before_first_model_step():
    h, _, root, kids = paused_tree()

    # Lượt model đang chạy làm xong; tool model đã chọn chưa được gọi. Run con kế tiếp dừng trước lượt model đầu.
    assert root.status == "waiting_children"
    for run in kids.values():
        assert (run.status, run.wait_reason, run.wait_revision) == ("waiting_human", "paused", 1)
        assert run.wait_id == f"{run.run_id}:paused:1"
    assert h.model.phases(topo.SHAREPOINT) == ["act"]
    assert h.model.phases(topo.KB) == []
    state = h.graphs[topo.SHAREPOINT].get_state(thread_config(kids[topo.SHAREPOINT].run_id)).values
    assert state["last_outcome"]["outcome_kind"] == "tool_request" and not state.get("metrics_results")


def test_resume_with_guidance_drops_pending_tool_and_model_sees_guidance_then_tree_finishes():
    h, pause, root, kids = paused_tree()

    pause.flag = False  # route resume xóa cờ
    for run in kids.values():
        resumed = h.coordinator.resume_paused(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                                              actor_id=topo.FIXTURE_INITIATOR, guidance="Chỉ xét kho FIXTURE_B")
        assert resumed.run_id == run.run_id
        h.coordinator.dispatch_pending(resumed.run_id)

    sharepoint = h.runs.get(kids[topo.SHAREPOINT].run_id)
    assert sharepoint.status == "succeeded"
    # Có chỉ dẫn: lời gọi tool đã chọn trước khi dừng bị bỏ, lượt model mới thấy chỉ dẫn rồi chọn lại.
    calls = [c for c in h.model.calls if c.agent_id == topo.SHAREPOINT]
    assert [c.phase for c in calls] == ["act", "act", "act"]
    assert calls[0].history == []
    guidance = calls[1].history[-1]
    assert guidance.author_ref == topo.FIXTURE_INITIATOR
    assert "Chỉ xét kho FIXTURE_B" in guidance.text and "tạm dừng" in guidance.text
    assert not calls[1].metrics_results and calls[2].metrics_results
    state = h.graphs[topo.SHAREPOINT].get_state(thread_config(sharepoint.run_id)).values
    assert len(state["metrics_results"]) == 1 and state["pause_revision"] == 1
    # Run con nhận chỉ dẫn như run gốc; cây chạy tiếp tới phiếu duyệt của run gốc như bình thường.
    kb_first = next(c for c in h.model.calls if c.agent_id == topo.KB)
    assert "Chỉ xét kho FIXTURE_B" in kb_first.history[-1].text
    root = h.runs.get(root.run_id)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")


def test_continue_without_guidance_runs_the_pending_tool_without_new_model_step():
    h, pause, _, kids = paused_tree()
    sharepoint = kids[topo.SHAREPOINT]

    pause.flag = False
    h.coordinator.resume_paused(sharepoint.run_id, wait_id=sharepoint.wait_id, wait_revision=1,
                                actor_id=topo.FIXTURE_INITIATOR)

    calls = [c for c in h.model.calls if c.agent_id == topo.SHAREPOINT]
    # act (trước khi dừng) → tool chạy ngay khi tiếp tục → act thấy kết quả tool và kết thúc.
    assert [c.phase for c in calls] == ["act", "act"]
    assert calls[1].metrics_results and calls[1].history == []
    assert h.runs.get(sharepoint.run_id).status == "succeeded"


def test_root_paused_before_first_model_step_and_other_waits_do_not_open_it():
    pause = FlagPause(flag=True)
    h = topo.make_harness(pause=pause)
    root = topo.start(h)

    assert (root.status, root.wait_reason, root.wait_id) == ("waiting_human", "paused", f"{root.run_id}:paused:1")
    assert h.model.calls == []
    with pytest.raises(InvalidRunState):  # sai lần dừng
        h.coordinator.resume_paused(root.run_id, wait_id=root.wait_id, wait_revision=2, actor_id=topo.FIXTURE_INITIATOR)
    with pytest.raises(InvalidRunState):  # reply thường không mở được wait tạm dừng
        h.coordinator.reply(root.run_id, wait_id=root.wait_id, wait_revision=1, actor_id=topo.FIXTURE_INITIATOR,
                            text="Kho A")

    pause.flag = False
    resumed = h.coordinator.resume_paused(root.run_id, wait_id=root.wait_id, wait_revision=1,
                                          actor_id=topo.FIXTURE_INITIATOR, guidance="Ưu tiên số liệu")
    assert resumed.status == "waiting_children"
    assert "Ưu tiên số liệu" in h.model.calls[0].history[-1].text
    with pytest.raises(InvalidRunState):  # đã tiếp tục: lần thứ hai bị từ chối
        h.coordinator.resume_paused(root.run_id, wait_id=root.wait_id, wait_revision=1, actor_id=topo.FIXTURE_INITIATOR)


def test_each_run_counts_its_own_pauses_and_cleared_flag_does_not_pause_again():
    pause = FlagPause(flag=True)
    h = topo.make_harness(pause=pause)
    root = topo.start(h)
    pause.flag = False
    h.coordinator.resume_paused(root.run_id, wait_id=root.wait_id, wait_revision=1, actor_id=topo.FIXTURE_INITIATOR)

    pause.flag = True  # dừng lần hai, lúc các run con bắt đầu
    h.coordinator.dispatch_pending(root.run_id)
    kids = children(h, root.run_id)
    assert {(run.wait_reason, run.wait_revision) for run in kids.values()} == {("paused", 1)}
    pause.flag = False
    for run in kids.values():
        h.coordinator.resume_paused(run.run_id, wait_id=run.wait_id, wait_revision=1, actor_id=topo.FIXTURE_INITIATOR)
    root = h.runs.get(root.run_id)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")
    assert h.graphs[topo.COORDINATOR].get_state(thread_config(root.run_id)).values["pause_revision"] == 1


def test_interrupted_resume_retries_from_checkpoint_on_the_same_pause():
    """Lượt tiếp tục bị cắt: chạy lại từ checkpoint đi đúng nhánh interrupt của lần dừng đó."""
    pause = FlagPause(flag=True)
    h = topo.make_harness(pause=pause)
    root = topo.start(h)
    pause.flag = False
    # Worker chết ngay sau CAS waiting_human/paused → running, trước khi graph nhận giá trị resume: dừng lại đúng chỗ.
    h.runs.update(root.run_id, status="running", wait_reason=None, wait_id=None, wait_revision=None)
    again = h.coordinator.retry_from_checkpoint(root.run_id)
    assert (again.status, again.wait_reason, again.wait_revision) == ("waiting_human", "paused", 1)
    assert h.model.calls == []

    resumed = h.coordinator.resume_paused(root.run_id, wait_id=again.wait_id, wait_revision=1,
                                          actor_id=topo.FIXTURE_INITIATOR, guidance="Làm tiếp")
    assert resumed.status == "waiting_children" and "Làm tiếp" in h.model.calls[0].history[-1].text


def test_graph_without_pause_port_never_pauses_and_port_errors_do_not_stop_the_run():
    h = topo.make_harness()
    assert topo.run_to_approval(h).wait_reason == "approval"

    class Broken:
        def pause_requested(self, run_id):
            raise RuntimeError("db down")

    h = topo.make_harness(pause=Broken())
    assert topo.run_to_approval(h).wait_reason == "approval"


def test_trace_segment_for_resume_after_pause():
    name, inputs = _segment_input(Command(resume={"pause_resume": 2, "actor_id": "u", "guidance": None}))
    assert name == "resume:paused" and inputs == {"pause_revision": 2, "actor_id": "u", "guidance": None}
