"""Điều hướng và Dừng riêng một run (Spec 055 §4, slice 2) trên graph hợp nhất + Coordinator in-memory.

Dùng harness của `test_harness_topology` (port giả, dữ liệu FIXTURE tổng hợp, model scripted). Chỉ dẫn và cờ Dừng là
port giả (`FakeSteering`, như `runs.guidance_revision`/`stop_requested_at`); PostgreSQL + HTTP:
`tests/integration/test_run_steering_flow.py`.
"""

import pytest

import test_harness_topology as topo
from harness.coordination.graphs import thread_config
from harness.coordination.orchestrator import InvalidRunState
from test_pause_and_redirect import FlagPause, children


class FakeSteering:
    """Chỉ dẫn theo run (thứ tự = số thứ tự `msg:<run>:guidance:<n>`) và cờ Dừng của run hoặc tổ tiên."""

    def __init__(self) -> None:
        self.guidance: dict[str, list[tuple[str, str]]] = {}
        self.stopped: set[str] = set()
        self.runs = None

    def guidance_since(self, run_id: str, seen: int) -> list[dict]:
        return [{"revision": number, "author_ref": author, "text": text}
                for number, (author, text) in enumerate(self.guidance.get(run_id, []), start=1) if number > seen]

    def stop_requested(self, run_id: str) -> bool:
        current = run_id
        while current is not None:
            if current in self.stopped:
                return True
            current = self.runs.get(current).parent_run_id if self.runs is not None else None
        return False

    def guide(self, run_id: str, text: str) -> None:
        self.guidance.setdefault(run_id, []).append((topo.FIXTURE_INITIATOR, text))

    def during(self, agent_id: str, phase: str, script, action):
        """Kịch bản model chạy `action(ctx)` một lần trong lượt model của (agent, phase) — người bấm lúc model đang chạy."""
        fired = []

        def decide(ctx):
            if (ctx.agent_id, ctx.phase) == (agent_id, phase) and not fired:
                fired.append(True)
                action(ctx)
            return script(ctx)
        return decide


def harness(steering: FakeSteering, overrides=None, **kwargs):
    h = topo.make_harness(overrides, steering=steering, **kwargs)
    steering.runs = h.runs
    return h


def calls_of(h, agent_id):
    return [c for c in h.model.calls if c.agent_id == agent_id]


def guidance_texts(call) -> list[str]:
    return [item.text for item in call.history if "chỉ dẫn" in item.text]


def test_guidance_reaches_only_the_steered_child_at_its_next_model_step():
    steering = FakeSteering()
    script = steering.during(topo.SHAREPOINT, "act", topo.sharepoint_act,
                             lambda ctx: steering.guide(ctx.run_id, "Đừng dùng sheet FIXTURE, xem bảng FIXTURE_B"))
    h = harness(steering, {(topo.SHAREPOINT, "act"): script})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)

    # Lượt model đang chạy không bị ngắt: tool vẫn chạy, lượt model kế tiếp của A02 thấy chỉ dẫn (đúng một lần).
    sharepoint = calls_of(h, topo.SHAREPOINT)
    assert [c.phase for c in sharepoint] == ["act", "act"]
    assert guidance_texts(sharepoint[0]) == []
    assert len(guidance_texts(sharepoint[1])) == 1 and "bảng FIXTURE_B" in guidance_texts(sharepoint[1])[0]
    assert sharepoint[1].history[-1].author_ref == topo.FIXTURE_INITIATOR
    assert sharepoint[1].metrics_results  # phần đã làm vẫn giữ
    # Run gốc và run con khác không nhận.
    assert all(guidance_texts(c) == [] for c in calls_of(h, topo.KB) + calls_of(h, topo.COORDINATOR))
    run = children(h, root.run_id)[topo.SHAREPOINT]
    assert h.graphs[topo.SHAREPOINT].get_state(thread_config(run.run_id)).values["guidance_revision"] == 1
    assert (h.runs.get(root.run_id).status, h.runs.get(root.run_id).wait_reason) == ("waiting_human", "approval")


def test_guidance_for_parent_waiting_on_children_is_kept_until_it_resumes():
    steering = FakeSteering()
    root_id: list[str] = []
    script = steering.during(topo.SHAREPOINT, "act", topo.sharepoint_act,
                             lambda ctx: steering.guide(root_id[0], "Tổng hợp ngắn gọn"))
    h = harness(steering, {(topo.SHAREPOINT, "act"): script})
    root = topo.start(h)
    root_id.append(root.run_id)
    assert h.runs.get(root.run_id).status == "waiting_children"
    h.coordinator.dispatch_pending(root.run_id)

    coordinator = calls_of(h, topo.COORDINATOR)
    assert [c.phase for c in coordinator] == ["act", "synthesize"]
    assert guidance_texts(coordinator[0]) == [] and "Tổng hợp ngắn gọn" in guidance_texts(coordinator[1])[0]
    assert all(guidance_texts(c) == [] for c in calls_of(h, topo.SHAREPOINT) + calls_of(h, topo.KB))


def test_stop_child_ends_partial_and_parent_synthesizes_with_the_other_child():
    steering = FakeSteering()
    script = steering.during(topo.SHAREPOINT, "act", topo.sharepoint_act,
                             lambda ctx: steering.stopped.add(ctx.run_id))
    h = harness(steering, {(topo.SHAREPOINT, "act"): script})
    root = topo.start(h)
    h.coordinator.dispatch_pending(root.run_id)

    kids = children(h, root.run_id)
    sharepoint = h.runs.get(kids[topo.SHAREPOINT].run_id)
    # Tool A02 đã chọn không chạy; không gọi thêm lượt model; kết thúc `succeeded` với kết quả một phần stopped_by_user.
    assert [c.phase for c in calls_of(h, topo.SHAREPOINT)] == ["act"]
    state = h.graphs[topo.SHAREPOINT].get_state(thread_config(sharepoint.run_id)).values
    assert not state.get("metrics_results")
    assert sharepoint.status == "succeeded"
    assert sharepoint.output["partial"] == {"reason": "stopped_by_user", "budget": None, "finished_by": "platform"}
    assert h.runs.get(kids[topo.KB].run_id).status == "succeeded"
    # A01 nhận như kết quả con và làm tiếp với con còn lại.
    synthesize = next(c for c in calls_of(h, topo.COORDINATOR) if c.phase == "synthesize")
    by_agent = {result.agent_id: result for result in synthesize.child_results.values()}
    assert by_agent[topo.SHAREPOINT].partial.reason == "stopped_by_user"
    assert by_agent[topo.KB].partial is None and by_agent[topo.KB].summary == "FIXTURE kb done"
    # Kịch bản tổng hợp cố định cite số liệu A02 chưa kịp đọc → lượt sửa/lượt cuối như thường; run gốc không lỗi.
    assert h.runs.get(root.run_id).status != "failed"


def test_stop_flag_of_an_ancestor_stops_runs_dispatched_under_it():
    steering = FakeSteering()
    h = harness(steering)
    root = topo.start(h)
    steering.stopped.add(root.run_id)  # Dừng run gốc khi đang chờ con: cả cây dừng ở điểm an toàn kế tiếp
    h.coordinator.dispatch_pending(root.run_id)

    assert calls_of(h, topo.SHAREPOINT) == [] and calls_of(h, topo.KB) == []
    for run in children(h, root.run_id).values():
        assert (run.status, run.output["partial"]["reason"]) == ("succeeded", "stopped_by_user")
    root = h.runs.get(root.run_id)
    assert root.status == "succeeded" and root.output["partial"]["reason"] == "stopped_by_user"
    assert [c.phase for c in calls_of(h, topo.COORDINATOR)] == ["act"]


def test_stop_waiting_closes_a_paused_child_and_parent_continues_after_the_rest():
    steering, pause = FakeSteering(), FlagPause(flag=True)
    h = harness(steering, pause=pause)
    root = topo.start(h)
    pause.flag = False
    h.coordinator.resume_paused(root.run_id, wait_id=root.wait_id, wait_revision=1, actor_id=topo.FIXTURE_INITIATOR)
    pause.flag = True
    h.coordinator.dispatch_pending(root.run_id)
    kids = children(h, root.run_id)
    sharepoint, kb = kids[topo.SHAREPOINT], kids[topo.KB]
    assert sharepoint.wait_reason == kb.wait_reason == "paused"

    steering.stopped.add(sharepoint.run_id)
    with pytest.raises(InvalidRunState):  # sai lần chờ
        h.coordinator.stop_waiting(sharepoint.run_id, wait_id=sharepoint.wait_id, wait_revision=9)
    ended = h.coordinator.stop_waiting(sharepoint.run_id, wait_id=sharepoint.wait_id,
                                       wait_revision=sharepoint.wait_revision)
    assert ended.status == "succeeded" and ended.output["partial"]["reason"] == "stopped_by_user"
    assert h.runs.get(root.run_id).status == "waiting_children"  # còn KB

    pause.flag = False
    h.coordinator.resume_paused(kb.run_id, wait_id=kb.wait_id, wait_revision=kb.wait_revision,
                                actor_id=topo.FIXTURE_INITIATOR)
    synthesize = next(c for c in calls_of(h, topo.COORDINATOR) if c.phase == "synthesize")
    by_agent = {result.agent_id: result for result in synthesize.child_results.values()}
    assert by_agent[topo.SHAREPOINT].partial.reason == "stopped_by_user"
    assert calls_of(h, topo.SHAREPOINT) == []


def test_requester_guidance_recovers_guidance_text_from_run_history():
    """Retest 04/10: chỉ dẫn requester gửi cho run con đi kèm kết quả con lên run cha (`ChildResult.requester_guidance`)."""
    from harness.runtime.messages import platform_message, requester_guidance

    history = [
        {"author_ref": "agent:a01", "text": "Việc được giao"},
        {"author_ref": "user-1", "text": platform_message("run.guidance", text="Tách theo từng điểm.")},
        {"author_ref": "user-1", "text": platform_message("run.guidance", text="  ")},
    ]
    assert requester_guidance(history) == ["Tách theo từng điểm."]
    assert requester_guidance([]) == []
