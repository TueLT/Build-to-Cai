"""Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng (Spec 066) trên graph hợp nhất + Coordinator in-memory.

Harness của `test_harness_topology` (port giả, dữ liệu FIXTURE tổng hợp, model scripted). `FakeTaskContext` thay
`PgTaskContext` (việc đã giao, kiểm `continue_task`, nhắn vào việc đang chạy) và `FakeSteering` thay chỉ dẫn trong
PostgreSQL. PostgreSQL + HTTP + protocol native: `tests/integration/test_task_context_flow.py`.
"""

import contextvars
import re
from datetime import UTC, datetime

import pytest

import test_harness_topology as topo
from harness.coordination.graphs import thread_config
from harness.runtime import native_protocol as native
from harness.runtime.messages import PLATFORM_MESSAGES, platform_message
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome, KeepWaitingOutcome, ModelContext,
    TaskMessageOutcome,
)
from test_native_protocol import call, catalog, full_context
from task_services.task_context import _local_time
from test_run_steering import FakeSteering

PARENT_PREFIX = PLATFORM_MESSAGES["run.parent_guidance"].split("{agent}", 1)[0]


class ParentAwareSteering(FakeSteering):
    """Như `PgRunSteering`: tin của agent run cha là chỉ dẫn của agent giao việc (`from_parent`)."""

    def guidance_since(self, run_id: str, seen: int) -> list[dict]:
        parent = self.runs.get(run_id).parent_run_id if self.runs is not None else None
        parent_agent = self.runs.get(parent).agent_id if parent else None
        return [{**item, **({"from_parent": True} if parent_agent and item["author_ref"] == parent_agent else {})}
                for item in super().guidance_since(run_id, seen)]

    def guide_as(self, run_id: str, author: str, text: str) -> None:
        self.guidance.setdefault(run_id, []).append((author, text))
        record = self.runs.get(run_id)
        self.runs.rows[run_id] = record.model_copy(update={"guidance_revision": len(self.guidance[run_id])})

    def guide(self, run_id: str, text: str) -> None:
        self.guide_as(run_id, topo.FIXTURE_INITIATOR, text)


class FakeTaskContext:
    """`TaskContextPort` trên store in-memory của harness (luật như `PgTaskContext`)."""

    def __init__(self, steering: ParentAwareSteering) -> None:
        self.steering = steering
        self.h = None
        self.handed: list[str] = []
        self.sent: list[tuple[str, str, str]] = []

    def handed_tasks(self, run_id: str) -> list[str]:
        return list(self.handed)

    def continue_problem(self, run_id: str, target_agent_id: str, assignment_id: str) -> str | None:
        run = self.h.runs.get(run_id)
        old = self.h.assignments.rows.get(assignment_id)
        owner = self.h.runs.get(old.parent_run_id) if old is not None else None
        if old is None or owner.conversation_id != run.conversation_id:
            reason = "unknown"
        elif owner.agent_id != run.agent_id or owner.initiator_id != run.initiator_id:
            reason = "other_owner"
        elif old.target_agent_id != target_agent_id:
            reason = "other_agent"
        elif old.status != "completed":
            reason = "not_finished"
        else:
            return None
        return platform_message("continue.invalid", assignment=assignment_id,
                                reason=platform_message(f"continue.reason.{reason}"))

    def _children(self, run_id: str):
        return self.h.assignments.list_for_parent(run_id)

    def running_children(self, run_id: str) -> list[str]:
        return [f"{item.assignment_id} · @{item.target_agent_id} · {item.objective}"
                for item in self._children(run_id) if item.result is None]

    def message_problem(self, run_id: str, assignment_id: str) -> str | None:
        item = next((row for row in self._children(run_id) if row.assignment_id == assignment_id), None)
        if item is None:
            return platform_message("task_message.not_child", assignment=assignment_id)
        if item.result is not None or self.h.runs.get(item.child_run_id).status in {"succeeded", "failed", "cancelled"}:
            return platform_message("task_message.finished", assignment=assignment_id)
        return None

    def send(self, run_id: str, assignment_id: str, text: str, *, key: str) -> dict:
        item = self.h.assignments.get(assignment_id)
        if any(sent_key == key for sent_key, _, _ in self.sent):
            return {"target_agent_id": item.target_agent_id}
        self.sent.append((key, assignment_id, text))
        self.steering.guide_as(item.child_run_id, self.h.runs.get(run_id).agent_id, text)
        return {"target_agent_id": item.target_agent_id, "run_id": item.child_run_id}


def make(overrides, **kwargs):
    steering = ParentAwareSteering()
    port = FakeTaskContext(steering)
    holder: dict = {}

    def wake(run_id: str) -> None:
        """Như `GuidanceWakeHook`: run tổ tiên đang chờ con có chỉ dẫn chưa thấy (cấp cao nhất trước), context riêng."""
        h = holder["h"]
        for _ in range(4):
            chain, current = [], h.runs.get(run_id)
            while current.parent_run_id:
                current = h.runs.get(current.parent_run_id)
                chain.append(current)
            target = next((run.run_id for run in reversed(chain) if run.status == "waiting_children"
                           and run.guidance_revision > run.guidance_seen_revision), None)
            if target is None or not contextvars.Context().run(h.coordinator.wake_for_guidance, target):
                return

    h = topo.make_harness(overrides, steering=steering, task_context=port, guidance_wake=wake, **kwargs)
    steering.runs = h.runs
    port.h = holder["h"] = h
    return h, steering, port


def delegate_kb(_: ModelContext):
    return DelegateOutcome(assignments=[DelegationRequest(delegation_key="knowledge", target_agent_id=topo.KB,
                                                          objective="FIXTURE tìm evidence", allowed_scope_ref="x")])


def first_task(ctx: ModelContext) -> str:
    return re.search(r"- (asg_\d+) ·", ctx.feedback or "").group(1)


def run_of(h, agent_id: str):
    return next(run for run in h.runs.rows.values() if run.agent_id == agent_id)


def history(h, run_id: str) -> list[dict]:
    return h.graphs[h.runs.get(run_id).agent_id].get_state(thread_config(run_id)).values.get("history", [])


def done(_: ModelContext):
    return FinalOutcome(summary="FIXTURE tổng hợp")


# --- Protocol native: continue_task, task_message, keep_waiting ---


def test_continue_task_is_an_optional_assignment_field():
    context = full_context()
    args = {"assignments": [{"delegation_key": "k", "target_agent_id": "child-agent", "objective": "FIXTURE",
                             "input_refs": [], "plan_step_id": None, "continue_task": "asg_old"}]}
    outcome = catalog(context).parse([call("delegate", args)], context)
    assert outcome["assignments"][0]["continue_task"] == "asg_old"
    legacy = {"assignments": [{"delegation_key": "k", "target_agent_id": "child-agent", "objective": "FIXTURE",
                               "input_refs": [], "plan_step_id": None}]}
    assert catalog(context).parse([call("delegate", legacy)], context)["assignments"][0]["continue_task"] is None
    assert "continue_task" in native.native_rules(context) and "handed_tasks" in native.native_rules(context)


def test_guidance_phase_allows_only_task_message_ask_requester_and_keep_waiting():
    context = full_context("guidance_waiting")
    cat = catalog(context)
    assert sorted(cat.allowed(context)) == ["ask_requester", "keep_waiting", "task_message"]
    settings = cat.tool_choice(context, [{"type": "code_interpreter"}])
    # Danh sách tool không đổi (prompt cache); lượt chỉ dẫn không mở tool đọc hay code interpreter.
    assert settings["tools"] == cat.tool_choice(full_context(), [{"type": "code_interpreter"}])["tools"]
    assert [item.get("name", item["type"]) for item in settings["tool_choice"]["tools"]] == [
        "task_message", "ask_requester", "keep_waiting"]
    assert "task_message" not in cat.allowed(full_context())  # lượt thường không nhắn được


def test_several_task_message_calls_are_one_outcome_and_round_trip():
    context = full_context("guidance_waiting")
    cat = catalog(context)
    outcome = cat.parse([call("task_message", {"assignment_id": "asg_1", "text": "FIXTURE chỉ xem KV01"}, "c1"),
                         call("task_message", {"assignment_id": "asg_2", "text": "FIXTURE dừng lại"}, "c2")], context)
    assert TaskMessageOutcome.model_validate(outcome).messages[1].assignment_id == "asg_2"
    again = cat.parse([call(name, args, f"r{index}") for index, (name, args) in enumerate(cat.calls_for(outcome))],
                      context)
    assert again == outcome
    with pytest.raises(native.NativeOutputError, match="DUY NHẤT"):
        cat.parse([call("task_message", {"assignment_id": "asg_1", "text": "x"}, "c1"),
                   call("keep_waiting", {}, "c2")], context)
    assert cat.parse([call("keep_waiting", {})], context) == {"outcome_kind": "keep_waiting"}


# --- Graph + Coordinator ---


def test_guidance_while_waiting_wakes_parent_once_and_child_reads_it_at_its_next_step():
    """AC 4: chỉ dẫn cho run gốc đang chờ con → một lượt `guidance_waiting` → `task_message` → run con nhận ở bước kế
    tiếp (chỉ dẫn của agent giao việc) → run gốc chờ lại rồi tổng hợp."""
    steering_holder = {}

    def kb(ctx: ModelContext):
        if not ctx.knowledge_results:
            root = next(run for run in steering_holder["h"].runs.rows.values() if run.parent_run_id is None)
            steering_holder["s"].guide(root.run_id, "@A01 bảo KB chỉ xem KV01")
        return topo.kb_act(ctx)

    message = lambda ctx: TaskMessageOutcome(messages=[{"assignment_id": first_task(ctx),
                                                         "text": "FIXTURE chỉ xem KV01"}])
    h, steering, port = make({(topo.COORDINATOR, "act"): delegate_kb, (topo.KB, "act"): kb,
                              (topo.COORDINATOR, "guidance_waiting"): message,
                              (topo.COORDINATOR, "synthesize"): done})
    steering_holder.update(h=h, s=steering)
    root = topo.run_to_approval(h)

    assert root.status == "succeeded"
    assert h.model.phases(topo.COORDINATOR) == ["act", "guidance_waiting", "synthesize"]
    turn = next(ctx for ctx in h.model.calls if ctx.phase == "guidance_waiting")
    assert "@A01 bảo KB chỉ xem KV01" in turn.history[-1].text  # chỉ dẫn của requester vào history của lượt chỉ dẫn
    assert first_task(turn) in turn.feedback
    kb_calls = [ctx for ctx in h.model.calls if ctx.agent_id == topo.KB]
    assert len(kb_calls) == 2 and not any(PARENT_PREFIX in item.text for item in kb_calls[0].history)
    assert kb_calls[1].history[-1].author_ref == topo.COORDINATOR
    assert kb_calls[1].history[-1].text.startswith(PARENT_PREFIX) and "FIXTURE chỉ xem KV01" in kb_calls[1].history[-1].text
    state = h.coordinator_graph.get_state(thread_config(root.run_id)).values
    assert state["task_messages_sent"] == 1 and state["guidance_wake"] is None
    assert h.runs.get(root.run_id).guidance_seen_revision == 1
    # Chỉ dẫn của agent giao việc không bị coi là chỉ dẫn của requester trong kết quả con.
    (child_result,) = state["child_results"].values()
    assert child_result["requester_guidance"] == []


def test_guidance_on_a_settled_tree_is_handled_by_the_worker_path():
    """Cây ổn định (con chờ người): `resume_guidance` (bước `guidance` của worker) chạy lượt chỉ dẫn; con nhận khi chạy
    tiếp. Chỉ dẫn không cần chuyển → keep_waiting."""
    ask = lambda ctx: (HumanRequestOutcome(wait_reason="input", question="FIXTURE kho nào?") if not ctx.history
                       else FinalOutcome(summary="FIXTURE kb xong"))
    h, steering, port = make({(topo.COORDINATOR, "act"): delegate_kb, (topo.KB, "act"): ask,
                              (topo.COORDINATOR, "guidance_waiting"): lambda ctx: KeepWaitingOutcome(),
                              (topo.COORDINATOR, "synthesize"): done})
    root = topo.run_to_approval(h)
    kb = run_of(h, topo.KB)
    assert root.status == "waiting_children" and kb.status == "waiting_human"

    steering.guide(root.run_id, "FIXTURE nhớ nêu giờ cập nhật trong câu trả lời")
    assert h.coordinator.resume_guidance(root.run_id).status == "waiting_children"
    assert h.model.phases(topo.COORDINATOR) == ["act", "guidance_waiting"]
    assert h.coordinator.resume_guidance(root.run_id).status == "waiting_children"  # đã thấy: không đánh thức lại
    assert h.model.phases(topo.COORDINATOR) == ["act", "guidance_waiting"]

    kb = run_of(h, topo.KB)
    root = h.coordinator.reply(kb.run_id, wait_id=kb.wait_id, wait_revision=kb.wait_revision,
                               actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE kho-a")
    root = h.runs.get(run_of(h, topo.COORDINATOR).run_id)
    assert root.status == "succeeded"
    synth = next(ctx for ctx in h.model.calls if ctx.phase == "synthesize")
    assert any("giờ cập nhật" in item.text for item in synth.history)  # chỉ dẫn cho chính A01 dùng khi tổng hợp


def test_task_message_to_a_finished_or_foreign_task_is_an_error_and_the_run_keeps_waiting():
    """AC 5: nhắn việc không phải con trực tiếp → lỗi về model (sửa một lần), vẫn sai → chờ tiếp, không ghi tin."""
    steering_holder = {}

    def kb(ctx: ModelContext):
        if not ctx.knowledge_results:
            root = next(run for run in steering_holder["h"].runs.rows.values() if run.parent_run_id is None)
            steering_holder["s"].guide(root.run_id, "FIXTURE bảo KB dừng")
        return topo.kb_act(ctx)

    wrong = lambda ctx: TaskMessageOutcome(messages=[{"assignment_id": "asg_khac", "text": "FIXTURE dừng"}])
    h, steering, port = make({(topo.COORDINATOR, "act"): delegate_kb, (topo.KB, "act"): kb,
                              (topo.COORDINATOR, "guidance_waiting"): wrong, (topo.COORDINATOR, "synthesize"): done})
    steering_holder.update(h=h, s=steering)
    root = topo.run_to_approval(h)

    turns = [ctx for ctx in h.model.calls if ctx.phase == "guidance_waiting"]
    assert len(turns) == 2 and platform_message("task_message.not_child", assignment="asg_khac") in turns[1].feedback
    assert port.sent == [] and root.status == "succeeded"
    assert h.model.phases(topo.COORDINATOR) == ["act", "guidance_waiting", "guidance_waiting", "synthesize"]


def test_task_messages_per_run_are_capped():
    steering_holder = {}

    def kb(ctx: ModelContext):
        if not ctx.knowledge_results:
            root = next(run for run in steering_holder["h"].runs.rows.values() if run.parent_run_id is None)
            steering_holder["s"].guide(root.run_id, "FIXTURE hai chỉ dẫn")
        return topo.kb_act(ctx)

    twice = lambda ctx: TaskMessageOutcome(messages=[{"assignment_id": first_task(ctx), "text": "FIXTURE một"},
                                                     {"assignment_id": first_task(ctx), "text": "FIXTURE hai"}])
    h, steering, port = make({(topo.COORDINATOR, "act"): delegate_kb, (topo.KB, "act"): kb,
                              (topo.COORDINATOR, "guidance_waiting"): twice, (topo.COORDINATOR, "synthesize"): done},
                             max_task_messages=1)
    steering_holder.update(h=h, s=steering)
    topo.run_to_approval(h)
    turns = [ctx for ctx in h.model.calls if ctx.phase == "guidance_waiting"]
    assert len(turns) == 2 and platform_message("task_message.limit", count="1") in turns[1].feedback
    assert port.sent == []


def test_task_message_outside_the_guidance_turn_is_not_available():
    message = lambda ctx: TaskMessageOutcome(messages=[{"assignment_id": "asg_1", "text": "FIXTURE"}])
    h, _, _ = make({(topo.COORDINATOR, "act"): message})
    root = topo.start(h)
    assert root.status == "succeeded" and root.output["partial"]["reason"] == "model_output_invalid"
    assert platform_message("task_message.not_waiting") in h.model.calls[1].feedback


def test_continue_task_links_the_new_task_to_the_chain_and_wrong_ones_go_back_to_the_model():
    """AC 2/3 (phần graph + orchestrator): `continue_task` hợp lệ → reference + thread_root; sai (việc của agent khác)
    → lỗi về model trước khi giao, không tạo việc."""
    state = {"turn": 0}

    def first_act(ctx: ModelContext):
        return DelegateOutcome(assignments=[
            DelegationRequest(delegation_key="kb", target_agent_id=topo.KB, objective="FIXTURE việc X",
                              allowed_scope_ref="x"),
            DelegationRequest(delegation_key="sp", target_agent_id=topo.SHAREPOINT, objective="FIXTURE việc Z",
                              allowed_scope_ref="x")])

    h, _, port = make({(topo.COORDINATOR, "act"): first_act, (topo.COORDINATOR, "synthesize"): done})
    first = h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE lượt 1",
                                    scope_ref="FIXTURE_scope", conversation_id="conv-fixture")
    h.coordinator.dispatch_pending(first.run_id)
    x, z = (next(item for item in h.assignments.list_for_parent(first.run_id) if item.target_agent_id == agent)
            for agent in (topo.KB, topo.SHAREPOINT))
    assert x.reference_assignment_ids == [] and x.thread_root_id is None
    port.handed = [f"{x.assignment_id} · @{topo.KB} · FIXTURE việc X · xong"]

    def second_act(ctx: ModelContext):
        state["turn"] += 1
        target = z.assignment_id if state["turn"] == 1 else x.assignment_id
        return DelegateOutcome(assignments=[DelegationRequest(
            delegation_key="kb2", target_agent_id=topo.KB, objective="FIXTURE việc Y tiếp X", allowed_scope_ref="x",
            continue_task=target)])

    h.model.script[(topo.COORDINATOR, "act")] = second_act
    second = h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE lượt 2",
                                     scope_ref="FIXTURE_scope", conversation_id="conv-fixture")
    h.coordinator.dispatch_pending(second.run_id)
    acts = [ctx for ctx in h.model.calls if ctx.agent_id == topo.COORDINATOR and ctx.run_id == second.run_id]
    assert acts[0].handed_tasks == port.handed  # lượt đầu thấy việc đã giao
    assert platform_message("continue.reason.other_agent") in acts[1].feedback
    (y,) = h.assignments.list_for_parent(second.run_id)
    assert y.reference_assignment_ids == [x.assignment_id] and y.thread_root_id == x.assignment_id
    assert h.runs.get(second.run_id).status == "succeeded"


def test_continue_task_from_another_requester_is_ignored_when_recording_assignments():
    """Phòng (AC 3, chốt chặn của orchestrator): việc của requester khác không được tiếp nối dù graph không kiểm."""
    h, _, _ = make({(topo.COORDINATOR, "act"): delegate_kb, (topo.COORDINATOR, "synthesize"): done})
    first = h.coordinator.start_run(org_id=topo.ORG, initiator_id="FIXTURE_user_a", objective="FIXTURE lượt A",
                                    scope_ref="FIXTURE_scope", conversation_id="conv-room")
    h.coordinator.dispatch_pending(first.run_id)
    (x,) = h.assignments.list_for_parent(first.run_id)
    parent = h.runs.get(first.run_id).model_copy(update={"initiator_id": "FIXTURE_user_b", "run_id": "run_b"})
    reference, root = h.coordinator._continuation(parent, DelegationRequest(
        delegation_key="k", target_agent_id=topo.KB, objective="FIXTURE", allowed_scope_ref="x",
        continue_task=x.assignment_id))
    assert (reference, root) == ([], None)
    same = h.runs.get(first.run_id)
    assert h.coordinator._continuation(same, DelegationRequest(
        delegation_key="k", target_agent_id=topo.KB, objective="FIXTURE", allowed_scope_ref="x",
        continue_task=x.assignment_id)) == ([x.assignment_id], x.assignment_id)


def test_handed_task_time_uses_org_timezone(monkeypatch):
    # Issue #186: giờ của việc đã giao (handed_tasks) theo múi giờ của org, mặc định giờ Việt Nam.
    created = datetime(2026, 10, 6, 7, 20, tzinfo=UTC)
    monkeypatch.delenv("CAI_MEETING_TIMEZONE", raising=False)
    assert _local_time(created) == "14:20 06/10"
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Asia/Tokyo")
    assert _local_time(created) == "16:20 06/10"
