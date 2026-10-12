"""Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng (Spec 066, acceptance 1–6) trên PostgreSQL + HTTP + runner
thật, Template `_sample` (`sample-orchestrator` giao việc cho `stock-analyst` / `policy-reader`) và phòng `org-rooms`.

Model scripted (port thay `OpenAIModelPort`, như `test_run_steering_flow`), dữ liệu tổng hợp: chứng minh luồng platform
(ngữ cảnh của run con, liên kết chuỗi, lượt chỉ dẫn, tin trong luồng, dòng vết), không chứng minh model thật chọn
`continue_task`/`task_message` đúng lúc (kiểm tay — checklist trong Spec 066).
"""

import re
import uuid
from dataclasses import replace

from sqlalchemy import insert, select, update

from agents.snapshot import RuntimeSnapshot
from harness.coordination import runner
from harness.coordination.orchestrator import AssignmentRecord
from harness.runtime.messages import PLATFORM_MESSAGES, platform_message
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome, KeepWaitingOutcome, MetricQuery, Observation,
    Report, TaskMessageOutcome, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore
from persistence.run_steering import RunNotActive, record_parent_guidance
from persistence.schema import assignments, messages, run_steps, runs, turn_requests
from task_services.task_context import PgTaskContext
from test_rooms import ADMIN as ROOM_ADMIN, CONVERSATION, LEAD, MANAGER as ROOM_MANAGER, ORG as ROOM_ORG
from test_rooms import ANALYST as ROOM_ANALYST
from test_rooms import open_room, post as room_post, room, root_run  # noqa: F401
from test_run_steering_flow import close_conversation, post_more, request_version, settings_for, start
from test_template_platform import ANALYST, MANAGER, ORCH, ORG, READER, sample, seed  # noqa: F401

PARENT_PREFIX = PLATFORM_MESSAGES["run.parent_guidance"].split("{agent}", 1)[0]
STEER = "@sample-orchestrator bảo stock-analyst chỉ xem kho-a (tổng hợp)"


class Flow:
    """Port model scripted: `script(context)` → outcome; mọi context đã qua lớp dựng context thật (history, delegates,
    handed_tasks…)."""

    contexts: list = []
    script = None

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        type(self).contexts.append(c)
        return type(self).script(c)


def prepare(engine, monkeypatch, script):
    seed(engine)
    Flow.contexts = []
    Flow.script = staticmethod(script)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", Flow)


def analyst_answer(c):
    """`stock-analyst`: đọc số liệu rồi trả "FIXTURE kết quả <việc>" (việc lấy từ chữ X/Y/Z trong objective)."""
    if not c.metrics_results:
        return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
            metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10", dimensions={"kho": ["kho-a"]}))
    sources = sorted({ref.source_id for result in c.metrics_results if result.status == "ok"
                      for ref in result.source_refs})
    work = re.search(r"việc (\w)", c.objective)
    return FinalOutcome(summary=f"FIXTURE kết quả {work.group(1) if work else '?'}", report=Report(observations=[
        Observation(statement="FIXTURE số liệu kho", claim_type="metric", metric_id="don-xuat-tre",
                    source_refs=sources)], source_refs=sources))


def summary(c):
    return FinalOutcome(summary="FIXTURE tổng hợp")


def delegate(objective, *, key="metrics", target=ANALYST, continue_task=None):
    return DelegationRequest(delegation_key=key, target_agent_id=target, objective=objective,
                             allowed_scope_ref="ignored", continue_task=continue_task)


def calls(agent, after=0):
    return [c for c in Flow.contexts[after:] if c.agent_id == agent]


def assignment_of(engine, root_run_id, agent=ANALYST):
    with engine.connect() as conn:
        return conn.execute(select(assignments).where(assignments.c.parent_run_id == root_run_id,
                                                      assignments.c.target_agent_id == agent)).one()


def test_new_tasks_start_fresh_and_continue_task_links_the_chain(sample, engine, database_url, monkeypatch):
    """AC 1: việc giao mới không `continue_task` → run con không có history, không liên kết, luồng mới. AC 2: việc tiếp
    nối X → run con mang trao đổi của X (brief, kết quả), không mang việc Y; cùng chuỗi (`thread_root_id`). AC 3:
    `continue_task` không có trong hội thoại → lỗi về model, không tạo việc."""
    client, services, headers = sample
    attempts: list[str] = []

    def script(c):
        if c.agent_id == ANALYST:
            return analyst_answer(c)
        if c.child_results:
            return summary(c)
        if "việc X" in c.objective:
            return DelegateOutcome(assignments=[delegate("FIXTURE việc X kho-a")])
        if "việc Y" in c.objective:
            return DelegateOutcome(assignments=[delegate("FIXTURE việc Y kho-b")])
        attempts.append(c.feedback or "")
        if len(attempts) == 1:
            return DelegateOutcome(assignments=[delegate("FIXTURE việc Z tiếp X", continue_task="asg_khong_co")])
        line = next(item for item in c.handed_tasks if "việc X" in item)
        return DelegateOutcome(assignments=[delegate("FIXTURE việc Z tiếp X", continue_task=line.split(" · ")[0])])

    prepare(engine, monkeypatch, script)
    conversation_id, _ = start(client, headers, "FIXTURE việc X")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        first = worker.poll_once()
        assert first.status == "succeeded", first
        x = assignment_of(engine, first.run_id)
        assert (x.reference_assignment_ids, x.thread_root_id) == ([], None)

        before = len(Flow.contexts)
        post_more(client, headers, conversation_id, "FIXTURE việc Y")
        second = worker.poll_once()
        assert second.status == "succeeded", second
        y = assignment_of(engine, second.run_id)
        assert (y.reference_assignment_ids, y.thread_root_id) == ([], None)  # AC 1: không tự liên kết
        assert calls(ANALYST, before)[0].history == []  # AC 1: ngữ cảnh sạch (trước đây: trao đổi của X)
        (root_act, *_) = calls(ORCH, before)
        assert len(root_act.handed_tasks) == 1 and root_act.handed_tasks[0].startswith(f"{x.assignment_id} · ")

        before = len(Flow.contexts)
        post_more(client, headers, conversation_id, "FIXTURE việc Z")
        third = worker.poll_once()
        assert third.status == "succeeded", third
    acts = [c for c in calls(ORCH, before) if not c.child_results]
    assert len(acts[0].handed_tasks) == 2 and acts[0].handed_tasks[0].startswith(f"{y.assignment_id} · ")
    assert platform_message("continue.invalid", assignment="asg_khong_co",
                            reason=platform_message("continue.reason.unknown")) in attempts[1]  # AC 3
    z = assignment_of(engine, third.run_id)  # một việc duy nhất: lần sai không tạo việc
    assert (z.reference_assignment_ids, z.thread_root_id) == ([x.assignment_id], x.assignment_id)
    texts = [item.text for item in calls(ANALYST, before)[0].history]
    assert any("FIXTURE việc X kho-a" in text for text in texts) and any("FIXTURE kết quả X" in text for text in texts)
    assert not any("việc Y" in text or "kết quả Y" in text for text in texts)  # AC 2: không có việc khác của agent
    threads = client.get(f"/api/v1/conversations/{conversation_id}/threads", headers=headers()).json()["items"]
    by_id = {item["thread_id"]: item for item in threads}
    assert by_id[z.assignment_id]["thread_root_id"] == x.assignment_id
    assert by_id[y.assignment_id]["thread_root_id"] is None and by_id[x.assignment_id]["thread_root_id"] is None
    close_conversation(engine, conversation_id)


def test_guidance_while_waiting_wakes_the_root_and_reaches_the_running_child(sample, engine, database_url,
                                                                            monkeypatch):
    """AC 4: người gửi chỉ dẫn cho run gốc đang chờ `stock-analyst` (như `task_join` → `guide_run`) → run gốc được đánh
    thức một lượt `guidance_waiting`, gọi `task_message`; `stock-analyst` nhận ở bước kế tiếp; luồng hiện "A01 → @A02";
    dòng vết "Nhắn @…" dưới run gốc; run gốc chờ lại rồi tổng hợp."""
    client, services, headers = sample
    holder: dict = {}

    def script(c):
        if c.agent_id == ANALYST:
            if not c.metrics_results and "guided" not in holder:
                holder["guided"] = True
                with engine.connect() as conn:
                    root = conn.execute(select(runs.c.run_id).where(
                        runs.c.org_id == ORG, runs.c.agent_id == ORCH, runs.c.status == "waiting_children")
                        .order_by(runs.c.created_seq.desc())).scalars().first()
                services.guide_run(MANAGER, run_id=root, text=STEER,
                                   expected_version=request_version(engine, holder["request"]),
                                   idempotency_key=uuid.uuid4().hex)
            return analyst_answer(c)
        if c.phase == "guidance_waiting":
            assignment = re.search(r"- (asg_\w+) ·", c.feedback).group(1)
            return TaskMessageOutcome(messages=[{"assignment_id": assignment, "text": "Chỉ xem kho-a (tổng hợp)"}])
        if c.child_results:
            return summary(c)
        return DelegateOutcome(assignments=[delegate("FIXTURE việc X đơn xuất trễ")])

    prepare(engine, monkeypatch, script)
    conversation_id, holder["request"] = start(client, headers, "FIXTURE việc X")
    with postgres_checkpointer(database_url) as cp:
        processed = runner.build_worker(engine, cp, settings_for()).poll_once()
    assert processed.status == "succeeded", processed
    assert [c.phase for c in calls(ORCH)] == ["act", "guidance_waiting", "synthesize"]
    turn = calls(ORCH)[1]
    assert STEER in turn.history[-1].text  # chỉ dẫn của requester trong history của lượt chỉ dẫn
    analyst = calls(ANALYST)
    assert len(analyst) == 2 and not any(PARENT_PREFIX in item.text for item in analyst[0].history)
    assert analyst[1].history[-1].author_ref == ORCH and analyst[1].history[-1].text.startswith(PARENT_PREFIX)
    asg = assignment_of(engine, processed.run_id)
    with engine.connect() as conn:
        guidance = conn.execute(select(messages).where(
            messages.c.message_id == f"msg:{asg.child_run_id}:guidance:1")).one()
        root = conn.execute(select(runs).where(runs.c.run_id == processed.run_id)).one()
        trace = conn.execute(select(run_steps.c.detail, run_steps.c.status).where(
            run_steps.c.run_id == processed.run_id, run_steps.c.kind == "tool_call")).all()
    assert (guidance.author_ref, guidance.run_id, guidance.thread_id, guidance.addressed_to, guidance.text) == (
        ORCH, asg.child_run_id, asg.assignment_id, [f"agent:{ANALYST}"], "Chỉ xem kho-a (tổng hợp)")
    assert root.guidance_revision == 1 and root.guidance_seen_revision == 1
    ((detail, status),) = [(d, s) for d, s in trace if d["tool_id"] == "task_message"]
    assert status == "ok" and detail["activity_label"].startswith("Nhắn @")
    assert asg.assignment_id in detail["args_preview"]
    view = client.get(f"/api/v1/conversations/{conversation_id}/threads/{asg.assignment_id}",
                      headers=headers()).json()
    (item,) = [item for item in view["items"] if item["kind"] == "guidance"]
    assert (item["author_ref"], item["to_agent_ref"]) == (ORCH, ANALYST)
    # Không có câu trả lời/tiến độ thêm ở luồng chính cho lần nhắn (chỉ dòng vết).
    main = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers()).json()["items"]
    assert not any(entry["kind"] == "progress" and entry["run_id"] == processed.run_id for entry in main)
    close_conversation(engine, conversation_id)


def test_task_message_to_a_finished_task_goes_back_to_the_model_and_the_root_keeps_waiting(
        sample, engine, database_url, monkeypatch):
    """AC 5: lượt chỉ dẫn nhắn việc đã xong (`policy-reader`) → lỗi về model (gợi ý `continue_task`), không ghi tin; lượt
    sửa gọi keep_waiting; run gốc chờ tiếp rồi tổng hợp."""
    client, services, headers = sample
    holder: dict = {}

    def script(c):
        if c.agent_id == READER:
            return FinalOutcome(summary="FIXTURE quy định đã đọc")
        if c.agent_id == ANALYST:
            if not c.metrics_results and "guided" not in holder:
                holder["guided"] = True
                services.guide_run(MANAGER, run_id=holder["root"](), text=STEER,
                                   expected_version=request_version(engine, holder["request"]),
                                   idempotency_key=uuid.uuid4().hex)
            return analyst_answer(c)
        if c.phase == "guidance_waiting":
            if c.feedback and "đã xong" in c.feedback:
                return KeepWaitingOutcome()
            return TaskMessageOutcome(messages=[{"assignment_id": holder["reader"](), "text": "FIXTURE xem lại"}])
        if c.child_results:
            return summary(c)
        return DelegateOutcome(assignments=[delegate("FIXTURE đọc quy định", key="policy", target=READER),
                                            delegate("FIXTURE việc X đơn xuất trễ")])

    def latest(agent):
        with engine.connect() as conn:
            return conn.execute(select(runs.c.run_id).where(runs.c.org_id == ORG, runs.c.agent_id == agent)
                                .order_by(runs.c.created_seq.desc())).scalars().first()

    holder["root"] = lambda: latest(ORCH)
    holder["reader"] = lambda: assignment_of(engine, latest(ORCH), READER).assignment_id
    prepare(engine, monkeypatch, script)
    conversation_id, holder["request"] = start(client, headers, "FIXTURE việc X")
    with postgres_checkpointer(database_url) as cp:
        # Dispatch tuần tự: `policy-reader` xong trước khi `stock-analyst` chạy (việc đã xong lúc có chỉ dẫn).
        processed = runner.build_worker(engine, cp, replace(settings_for(), dispatch_max_concurrency=1)).poll_once()
    assert processed.status == "succeeded", processed
    turns = [c for c in calls(ORCH) if c.phase == "guidance_waiting"]
    reader = assignment_of(engine, processed.run_id, READER)
    assert len(turns) == 2
    assert platform_message("task_message.finished", assignment=reader.assignment_id) in turns[1].feedback
    with engine.connect() as conn:
        assert conn.execute(select(messages.c.message_id).where(
            messages.c.message_id.like(f"msg:{reader.child_run_id}:guidance:%"))).first() is None
    # Ghi trực tiếp cũng bị chặn (việc đã có kết quả).
    try:
        record_parent_guidance(engine, parent_run_id=processed.run_id, assignment_id=reader.assignment_id,
                               text="FIXTURE", key="k-finished")
        raise AssertionError("phải bị chặn")
    except RunNotActive:
        pass
    close_conversation(engine, conversation_id)


def test_room_continue_task_only_for_the_same_requester(room, engine):
    """AC 3 (phòng, Quyết định 1): việc của requester khác không vào `handed_tasks`, không tiếp nối được (lỗi chung,
    không nêu nội dung), và kể cả khi bị liên kết thẳng ở DB, trí nhớ của chuỗi vẫn bỏ việc của người khác."""
    client, services = room
    open_room(client)
    request_a = room_post(client, ROOM_MANAGER, "FIXTURE việc của quản lý").json()["request_id"]
    request_b = room_post(client, ROOM_ADMIN, "FIXTURE việc của quản trị").json()["request_id"]
    run_a = root_run(engine, services, request_a, ROOM_MANAGER)
    run_b = root_run(engine, services, request_b, ROOM_ADMIN)
    try:
        _room_checks(engine, services, run_a, run_b)
    finally:
        with engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.conversation_id == CONVERSATION,
                                                     turn_requests.c.status.in_(["active", "queued"]))
                         .values(status="cancelled"))
            conn.execute(update(runs).where(runs.c.run_id.in_([run_a, run_b])).values(status="cancelled"))


def _room_checks(engine, services, run_a, run_b):
    store = PgAssignmentStore(engine)

    def task(parent, key, objective, *, thread_root=None, child=None):
        record = store.create(AssignmentRecord(
            assignment_id=f"asg_{uuid.uuid4().hex}", org_id=ROOM_ORG, parent_run_id=parent,
            child_run_id=child or f"run_{uuid.uuid4().hex}", delegation_key=key, target_agent_id=ROOM_ANALYST,
            objective=objective, input_refs=[], allowed_scope_ref="x",
            reference_assignment_ids=[thread_root] if thread_root else [], thread_root_id=thread_root))
        return record

    x = task(run_a, "x", "FIXTURE việc X của quản lý")
    store.record_result(x.assignment_id, {"status": "succeeded", "summary": "FIXTURE kết quả X"})
    with engine.begin() as conn:
        conn.execute(insert(messages).values(
            message_id=f"msg:{run_a}:delegation:{x.assignment_id}", org_id=ROOM_ORG, conversation_id=CONVERSATION,
            sequence=9000, author_ref=LEAD, run_id=run_a, text="FIXTURE việc X của quản lý", thread_id=x.assignment_id,
            addressed_to=[f"agent:{ROOM_ANALYST}"]))
    port = PgTaskContext(services)
    assert port.handed_tasks(run_b) == []
    assert [line.split(" · ")[0] for line in port.handed_tasks(run_a)] == [x.assignment_id]
    assert port.continue_problem(run_b, ROOM_ANALYST, x.assignment_id) == platform_message(
        "continue.invalid", assignment=x.assignment_id, reason=platform_message("continue.reason.other_owner"))
    assert port.continue_problem(run_a, ROOM_ANALYST, x.assignment_id) is None
    assert "agent khác" in port.continue_problem(run_a, LEAD, x.assignment_id)

    # Liên kết thẳng ở DB (bỏ qua graph + orchestrator): trí nhớ vẫn lọc theo requester gốc.
    foreign = task(run_b, "y", "FIXTURE việc Y", thread_root=x.assignment_id)
    own = task(run_a, "z", "FIXTURE việc Z", thread_root=x.assignment_id)
    assert services.history_for_child(ROOM_ADMIN, conversation_id=CONVERSATION, agent_id=ROOM_ANALYST,
                                      assignment_id=foreign.assignment_id) == []
    remembered = services.history_for_child(ROOM_MANAGER, conversation_id=CONVERSATION, agent_id=ROOM_ANALYST,
                                            assignment_id=own.assignment_id)
    assert [item["text"] for item in remembered] == ["FIXTURE việc X của quản lý"]
    assert services.history_for_child(ROOM_MANAGER, conversation_id=CONVERSATION, agent_id=ROOM_ANALYST,
                                      assignment_id=x.assignment_id) == []  # việc đầu chuỗi: không tiếp nối gì


def test_runs_pinned_before_the_spec_keep_the_old_memory(sample, engine, database_url, monkeypatch):
    """AC 6: run pin snapshot không có `task_context` (trước Spec 066) giữ hành vi cũ: việc giao lại cùng agent tự liên
    kết việc trước và run con nhớ mọi việc đã xong của agent trong hội thoại; luồng hiển thị như cũ (không chuỗi)."""
    client, services, headers = sample
    original = RuntimeSnapshot.capture.__func__

    def legacy_capture(cls, *args, **kwargs):
        data = original(cls, *args, **kwargs).model_dump(mode="json")
        data.pop("task_context", None)
        return RuntimeSnapshot.model_validate(data)

    monkeypatch.setattr(RuntimeSnapshot, "capture", classmethod(legacy_capture))

    def script(c):
        if c.agent_id == ANALYST:
            return analyst_answer(c)
        return summary(c) if c.child_results else DelegateOutcome(assignments=[delegate(f"FIXTURE {c.objective}")])

    prepare(engine, monkeypatch, script)
    conversation_id, _ = start(client, headers, "FIXTURE việc X")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        first = worker.poll_once()
        before = len(Flow.contexts)
        post_more(client, headers, conversation_id, "FIXTURE việc Y")
        second = worker.poll_once()
    assert (first.status, second.status) == ("succeeded", "succeeded")
    x, y = assignment_of(engine, first.run_id), assignment_of(engine, second.run_id)
    assert (y.reference_assignment_ids, y.thread_root_id) == ([x.assignment_id], None)
    texts = [item.text for item in calls(ANALYST, before)[0].history]
    assert any("FIXTURE kết quả X" in text for text in texts)
    close_conversation(engine, conversation_id)


def test_guidance_on_a_settled_tree_is_picked_up_by_the_worker_sweep(sample, engine, database_url, monkeypatch):
    """AC 4 (cây ổn định): `stock-analyst` đang hỏi requester nên không lượt nào chạy; chỉ dẫn cho run gốc → bước
    `guidance` của vòng quét worker (`resume_interrupted_runs`) chạy lượt chỉ dẫn, `task_message` tới run con đang chờ
    người; run con đọc ở bước kế tiếp sau khi requester trả lời."""
    client, services, headers = sample

    def script(c):
        if c.agent_id == ANALYST:
            if not c.history:
                return HumanRequestOutcome(wait_reason="input", question="Kho nào? (tổng hợp)")
            return analyst_answer(c)
        if c.phase == "guidance_waiting":
            assignment = re.search(r"- (asg_\w+) ·", c.feedback).group(1)
            return TaskMessageOutcome(messages=[{"assignment_id": assignment, "text": "Chỉ xem kho-a (tổng hợp)"}])
        return summary(c) if c.child_results else DelegateOutcome(assignments=[delegate("FIXTURE việc X")])

    prepare(engine, monkeypatch, script)
    conversation_id, request_id = start(client, headers, "FIXTURE việc X")
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings_for())
        root = worker.poll_once()
        assert root.status == "waiting_children", root
        assert worker.resume_interrupted_runs() == []  # chưa có chỉ dẫn: cây ổn định, không gì để chạy
        services.guide_run(MANAGER, run_id=root.run_id, text=STEER, expected_version=request_version(engine, request_id),
                           idempotency_key=uuid.uuid4().hex)
        swept = worker.resume_interrupted_runs()
        assert [item.run_id for item in swept] == [root.run_id]
        assert [c.phase for c in calls(ORCH)] == ["act", "guidance_waiting"]
        asg = assignment_of(engine, root.run_id)
        with engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.run_id == root.run_id)).one()
            guidance = conn.execute(select(messages.c.author_ref).where(
                messages.c.message_id == f"msg:{asg.child_run_id}:guidance:1")).scalar_one()
        assert (row.status, row.guidance_seen_revision, guidance) == ("waiting_children", 1, ORCH)
        assert worker.resume_interrupted_runs() == []  # đã xử lý: không đánh thức lại
        child = client.get(f"/api/v1/runs/{asg.child_run_id}", headers=headers()).json()
        replied = client.post(f"/api/v1/runs/{asg.child_run_id}/replies", headers=headers(), json={
            "wait_id": child["wait_id"], "wait_revision": child["wait_revision"], "text": "kho-a"})
        assert replied.status_code == 202, replied.text
        worker.resume_replied_runs()
    analyst = calls(ANALYST)
    assert any(item.text.startswith(PARENT_PREFIX) for item in analyst[-1].history)
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.status).where(runs.c.run_id == root.run_id)).scalar_one() == "succeeded"
    close_conversation(engine, conversation_id)
