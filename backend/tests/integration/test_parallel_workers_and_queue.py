"""Spec 029 (nhiều worker song song, trạng thái "đang xếp hàng") và Spec 030 B1 (hủy request đang chờ người)
trên PostgreSQL thật.

Coordinator giả chỉ ghi run qua `PgRunStore` (không gọi model). Dữ liệu tổng hợp, org/ID riêng mỗi test.
"""

import json
import threading
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from harness.coordination.orchestrator import InvalidRunState, RunRecord
from harness.coordination.worker import Worker
from persistence.harness_stores import PgRunStore
from persistence.leader import WorkerLeader
from persistence.outbox import OutboxDispatcher, append_event
from persistence.schema import audit_events, outbox_events, proposals, runs, turn_requests
from task_services.platform import PlatformServices
from persistence.tenancy import in_current_scope

OWNER_ACTIONS = [
    ("conversation.read", "conversation"), ("conversation.write", "conversation"),
    ("request.read", "request"), ("request.reply", "request"), ("request.cancel", "request"),
    ("notification.read", "notification"), ("notification.mark_read", "notification"),
    ("approval.read", "approval"), ("approval.decide", "approval"), ("effect.read", "effect"),
]


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org = f"org-queue-{uuid4().hex[:10]}"
    owner, other, outsider, manager = (f"user-{uuid4().hex[:10]}" for _ in range(4))
    agent = f"agent-{uuid4().hex[:10]}"
    users = (owner, other, outsider, manager)
    grants = [dict(grant_id=f"owner:{user}:{action}", principal_type="user", principal_id=user,
                   action=action, resource_type=resource_type, resource_id=user)
              for user in users for action, resource_type in OWNER_ACTIONS]
    grants += [dict(grant_id=f"execute:{user}", principal_type="user", principal_id=user,
                    action="agent.execute", resource_type="agent", resource_id=agent) for user in (owner, other)]
    # "Người có quyền hủy" (Spec 030 B1): Template cấp `request.cancel` trên request của owner cho manager.
    grants.append(dict(grant_id="manager:cancel-owner", principal_type="user", principal_id=manager,
                       action="request.cancel", resource_type="request", resource_id=owner))
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind in [*((user, "user") for user in users), (agent, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    app = create_app()
    app.state.services = platform
    with TestClient(app) as client:
        yield dict(org=org, owner=owner, other=other, outsider=outsider, manager=manager, agent=agent,
                   platform=platform, policies=policies, engine=engine, client=client)


class FakeCoordinator:
    def __init__(self, engine, agent_id, on_start):
        self.store, self.agent_id, self.on_start = PgRunStore(engine), agent_id, on_start

    def start_run(self, *, org_id, initiator_id, objective, scope_ref, conversation_id=None, request_id=None, **_):
        run = self.store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=org_id, initiator_id=initiator_id,
            agent_id=self.agent_id, objective=objective, scope_ref=scope_ref, conversation_id=conversation_id,
            request_id=request_id))
        return self.on_start(self.store, run)

    def dispatch_pending(self, run_id):
        return None

    def decide(self, run_id, decision):
        if self.store.get(run_id).status != "waiting_human":
            raise InvalidRunState(run_id)
        return self.store.update(run_id, expected_status={"waiting_human"}, status="succeeded", wait_reason=None,
                                 wait_id=None, wait_revision=None, output={"summary": "Đã xử lý (tổng hợp)."})


def succeed(store, run):
    return store.update(run.run_id, status="succeeded", output={"summary": "Kết quả tổng hợp."})


def worker_for(e, on_start=succeed):
    return Worker(e["engine"], services=e["platform"], policies=e["policies"], org_id=e["org"],
                  coordinator_for_agent=lambda _org, agent: FakeCoordinator(e["engine"], agent, on_start))


def conversation(e, user=None):
    return e["platform"].create_conversation(user or e["owner"], target_agent_id=e["agent"])["conversation_id"]


def post(e, conversation_id, body="Tổng hợp tình hình (dữ liệu tổng hợp)", user=None):
    return e["platform"].post_message(user or e["owner"], conversation_id=conversation_id, text=body,
                                      target_agent_id=e["agent"], idempotency_key=uuid4().hex)


def request_row(e, request_id):
    with e["engine"].connect() as conn:
        return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()


def queue_of(e, conversation_id, request_id, user=None):
    response = e["client"].get(f"/api/v1/conversations/{conversation_id}/requests",
                               headers={"X-Dev-User": user or e["owner"]})
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["request_id"] == request_id)["queue"]


def wait_for_approval(store, run, *, approver=None, engine=None):
    """Run chờ duyệt như orchestrator ghi (`wait_id` = proposal_id) + dòng proposal còn hạn."""
    proposal_id = f"prop_{uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
            " payload_ref, payload, content_digest, expires_at) VALUES (:p, 1, :org, :run, 'step.approval', :agent,"
            " :approver, :ref, '{}', 'digest', now() + interval '1 hour')"),
            {"p": proposal_id, "org": run.org_id, "run": run.run_id, "agent": run.agent_id,
             "approver": approver or run.initiator_id, "ref": f"{proposal_id}/r1"})
    return store.update(run.run_id, status="waiting_human", wait_reason="approval", wait_id=proposal_id,
                        wait_revision=1, proposal={"proposal_id": proposal_id, "revision": 1})


def request_events(e, request_id):
    with e["engine"].connect() as conn:
        return [(row.aggregate_version, row.payload["status"]) for row in conn.execute(
            select(outbox_events).where(outbox_events.c.aggregate_id == request_id,
                                        outbox_events.c.event_type == "request.status_changed")
            .order_by(outbox_events.c.aggregate_version)).all()]


# --- Spec 029 A: nhiều worker ---


def test_two_workers_run_two_requests_in_parallel_without_duplicate_claims_or_events(env):
    """AC1: hai người gửi cùng lúc, hai worker: hai run chạy chồng thời gian (barrier chỉ qua được khi cả hai run
    cùng đang chạy), mỗi request đúng một run, event request đủ và không trùng."""
    e = env
    first = post(e, conversation(e), "Yêu cầu của người 1")
    second = post(e, conversation(e, e["other"]), "Yêu cầu của người 2", user=e["other"])
    barrier = threading.Barrier(2, timeout=20)
    spans = {}

    def slow(store, run):
        started = time.monotonic()
        barrier.wait()  # BrokenBarrierError nếu run kia không chạy cùng lúc
        time.sleep(0.3)
        spans[run.request_id] = (started, time.monotonic())
        return succeed(store, run)

    results, errors = [], []

    def work():
        try:
            results.append(worker_for(e, slow).poll_once())
        except Exception as exc:  # pragma: no cover - báo lỗi thread về test
            errors.append(exc)

    threads = [threading.Thread(target=in_current_scope(work)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors
    assert sorted(item.request_id for item in results) == sorted([first.request_id, second.request_id])
    assert {item.status for item in results} == {"succeeded"}
    (start_a, end_a), (start_b, end_b) = spans.values()
    assert start_a < end_b and start_b < end_a  # hai run chồng thời gian
    for accepted in (first, second):
        assert request_row(e, accepted.request_id).status == "finished"
        with e["engine"].connect() as conn:
            assert conn.execute(select(runs.c.run_id).where(runs.c.request_id == accepted.request_id)).all().__len__() == 1
        assert request_events(e, accepted.request_id) == [(0, "queued"), (1, "active"), (2, "finished")]


def test_parallel_workers_drain_queue_fifo_per_conversation(env):
    """Nhiều worker cùng rút hàng: mỗi request chạy đúng một lần, trong một hội thoại vẫn tuần tự theo FIFO."""
    e = env
    conversations = [conversation(e) for _ in range(3)]
    posted = {conv: [post(e, conv, f"Yêu cầu {index}").request_id for index in range(3)] for conv in conversations}
    order, lock = [], threading.Lock()

    def record(store, run):
        with lock:
            order.append(run.request_id)
        time.sleep(0.05)
        return succeed(store, run)

    def work():
        worker = worker_for(e, record)
        idle = 0
        while idle < 5:
            idle = 0 if worker.poll_once() is not None else idle + 1

    threads = [threading.Thread(target=in_current_scope(work)) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert sorted(order) == sorted(request_id for ids in posted.values() for request_id in ids)
    for ids in posted.values():
        assert [request_id for request_id in order if request_id in ids] == ids


def test_worker_leader_is_held_by_one_process_until_released(engine):
    """AC2: việc định kỳ chỉ chạy ở leader; leader nhả (hoặc chết) thì worker khác nhận lại."""
    key = 4_811_926_305_149_000 + int(uuid4().int % 1000)  # khóa riêng của test, không đụng leader thật
    first, second = WorkerLeader(engine, key=key), WorkerLeader(engine, key=key)
    try:
        assert first.is_leader() is True
        assert first.is_leader() is True  # giữ tiếp, không nhận lại
        assert second.is_leader() is False
        first.release()
        assert second.is_leader() is True
        assert first.is_leader() is False
        second._conn.invalidate()  # connection giữ khóa đứt: session kết thúc, PostgreSQL tự nhả
        assert second.is_leader() is False
        assert first.is_leader() is True
    finally:
        first.release()
        second.release()


def test_concurrent_outbox_dispatch_assigns_unique_contiguous_seq(env):
    """AC2: nhiều worker cùng gán delivery_seq không trùng, không hụt."""
    e = env
    with e["engine"].begin() as conn:
        for index in range(60):
            append_event(conn, org_id=e["org"], aggregate_type="probe", aggregate_id=f"probe-{index}",
                         event_type="notification.created", payload={"index": index},
                         audience={"user_ids": [e["owner"]]}, correlation_id="probe")
    dispatcher = OutboxDispatcher(e["engine"])
    threads = [threading.Thread(target=in_current_scope(lambda: dispatcher.drain(batch_size=7))) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    with e["engine"].connect() as conn:
        seqs = sorted(conn.execute(select(outbox_events.c.delivery_seq)).scalars())
    assert None not in seqs and len(seqs) == len(set(seqs)) and seqs == list(range(seqs[0], seqs[0] + len(seqs)))


# --- Spec 029 C: trạng thái "đang xếp hàng" ---


def test_queued_message_behind_approval_shows_reason_and_link_then_runs_after_decision(env):
    """AC3: tin gửi khi request trước đang chờ duyệt hiện lý do + đúng phiếu; duyệt xong thì tin chạy."""
    e = env
    conv = conversation(e)
    first = post(e, conv, "Việc cần duyệt")
    worker = worker_for(e, lambda store, run: wait_for_approval(store, run, engine=e["engine"]))
    processed = worker.poll_once()
    assert processed.status == "waiting_human"
    proposal_id = PgRunStore(e["engine"]).get(processed.run_id).wait_id
    second = post(e, conv, "Câu hỏi tiếp theo")
    third = post(e, conv, "Câu hỏi nữa")

    queue = queue_of(e, conv, second.request_id)
    assert queue == {"position": 1, "ahead_active": True, "ahead_request_id": first.request_id,
                     "ahead_status": "waiting_human",
                     "wait_reason": "approval", "waiting_on_viewer": True, "proposal_id": proposal_id,
                     "question_message_id": None}
    assert queue_of(e, conv, third.request_id)["position"] == 2
    assert queue_of(e, conv, first.request_id) is None  # request active không có `queue`
    assert worker.poll_once() is None  # slot hội thoại vẫn bị giữ

    response = e["client"].post(f"/api/v1/approvals/{proposal_id}/decisions", headers={
        "X-Dev-User": e["owner"], "Idempotency-Key": uuid4().hex},
        json={"proposal_revision": 1, "expected_version": 0, "choice": "approve"})
    assert response.status_code == 202, response.text
    (resumed,) = worker.resume_decided_runs()
    assert resumed.status == "succeeded"
    assert request_row(e, first.request_id).status == "finished"
    claimed = worker_for(e).poll_once()
    assert (claimed.request_id, claimed.status) == (second.request_id, "succeeded")


def test_queue_status_for_running_input_wait_and_no_active_request(env):
    e = env
    conv = conversation(e)
    first = post(e, conv, "Việc đang chạy")
    claimed = e["platform"].queue.claim_next(org_id=e["org"])  # lượt đang giữ lease: đang chạy
    second = post(e, conv, "Tin sau")
    assert queue_of(e, conv, second.request_id)["ahead_status"] == "running"

    # Lượt kết thúc ở chờ input: câu hỏi là message của hội thoại, link cuộn tới đúng message.
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent"], objective="Việc đang chạy", scope_ref=scope, conversation_id=conv,
        request_id=first.request_id))
    store.update(run.run_id, status="waiting_human", wait_reason="input", wait_id=f"{run.run_id}:input:1",
                 wait_revision=1, output={"question": "Kho nào? (tổng hợp)"})
    e["platform"].queue.attach_run(first.request_id, run.run_id)
    assert e["platform"].queue.end_pass(first.request_id, claimed.fencing_token)
    queue = queue_of(e, conv, second.request_id)
    assert (queue["ahead_status"], queue["wait_reason"], queue["waiting_on_viewer"], queue["question_message_id"]) == (
        "waiting_human", "input", True, f"msg:{run.run_id}:wait:{run.run_id}:input:1:1")

    # Không có request active (chờ worker nhận): chỉ vị trí.
    other = conversation(e)
    only = post(e, other, "Tin đầu")
    assert queue_of(e, other, only.request_id) == {
        "position": 1, "ahead_active": False, "ahead_request_id": None, "ahead_status": None, "wait_reason": None,
        "waiting_on_viewer": False, "proposal_id": None, "question_message_id": None}


def test_viewer_without_permission_sees_only_position(env):
    """AC4: request phía trước của người khác → chỉ "đang xếp hàng"; phiếu duyệt của người khác → không có ID.

    Spec 055 §4 (Q9/Q25): hàng chờ theo requester — request của người khác không chặn tin của viewer; viewer vẫn thấy
    hàng của người khác trong danh sách nhưng chỉ có vị trí."""
    e = env
    conv = conversation(e)
    # Request của người khác trong cùng hội thoại (ví dụ nguồn ngoài API chat) đang chờ duyệt, thêm một tin xếp sau.
    def foreign_message():
        return e["platform"].queue.enqueue(org_id=e["org"], conversation_id=conv, requester_id=e["other"],
            idempotency_key=uuid4().hex, payload_digest="digest", text_body="Việc của người khác (tổng hợp)",
            target_agent_id=e["agent"], correlation_id="c")
    foreign = foreign_message()
    claimed = e["platform"].queue.claim_next(org_id=e["org"])
    assert claimed.request_id == foreign.request_id
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["other"], agent_id=e["agent"])
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["other"],
        agent_id=e["agent"], objective="Việc của người khác", scope_ref=scope, conversation_id=conv,
        request_id=foreign.request_id))
    wait_for_approval(store, run, engine=e["engine"])
    e["platform"].queue.attach_run(foreign.request_id, run.run_id)
    assert e["platform"].queue.end_pass(foreign.request_id, claimed.fencing_token)
    foreign_queued = foreign_message()
    mine = post(e, conv, "Tin của tôi")
    assert queue_of(e, conv, foreign_queued.request_id) == {
        "position": 1, "ahead_active": True, "ahead_request_id": None, "ahead_status": None, "wait_reason": None,
        "waiting_on_viewer": False, "proposal_id": None, "question_message_id": None}
    # Tin của viewer không đứng sau request của người khác (worker nhận được ngay); hủy để không lẫn vào phần dưới.
    assert queue_of(e, conv, mine.request_id)["ahead_active"] is False
    assert e["platform"].queue.cancel(org_id=e["org"], request_id=mine.request_id,
                                      expected_version=request_row(e, mine.request_id).version)
    with e["engine"].connect() as conn:
        denied = conn.execute(select(audit_events).where(
            audit_events.c.org_id == e["org"], audit_events.c.actor_id == e["owner"],
            audit_events.c.event == "authorization:request.read", audit_events.c.decision == "deny")).all()
    assert denied  # kiểm quyền có audit

    # Request của chính mình chờ phiếu mà người khác duyệt (không có grant approval.read của người duyệt):
    # thấy "đang chờ duyệt" nhưng không có ID phiếu.
    conv2 = conversation(e)
    post(e, conv2, "Việc cần người khác duyệt")
    worker_for(e, lambda store, run: wait_for_approval(store, run, approver=e["manager"], engine=e["engine"])).poll_once()
    later = post(e, conv2, "Tin sau")
    queue = queue_of(e, conv2, later.request_id)
    assert (queue["ahead_status"], queue["wait_reason"], queue["waiting_on_viewer"], queue["proposal_id"]) == (
        "waiting_human", "approval", False, None)


# --- Spec 030 B1: hủy request đang chờ người ---


def cancel(e, request_id, version, user=None):
    return e["client"].post(f"/api/v1/requests/{request_id}/cancel-waiting",
                            headers={"X-Dev-User": user or e["owner"], "Idempotency-Key": uuid4().hex},
                            json={"expected_version": version})


def test_cancel_waiting_request_closes_tree_expires_proposal_and_frees_slot(env):
    e = env
    conv = conversation(e)
    first = post(e, conv, "Việc cần duyệt")
    store = PgRunStore(e["engine"])
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    children = {}

    def parent_waits_on_child_approval(store, run):
        # Run gốc chờ con; run con chờ duyệt (approval thuộc coordinator con).
        child = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=run.org_id, initiator_id=run.initiator_id,
            agent_id=run.agent_id, objective="con", scope_ref=scope, parent_run_id=run.run_id))
        children["child"] = wait_for_approval(store, child, engine=e["engine"])
        return store.update(run.run_id, status="waiting_children")

    worker = worker_for(e, parent_waits_on_child_approval)
    processed = worker.poll_once()
    assert processed.status == "waiting_children"
    child = children["child"]
    proposal_id = child.wait_id
    second = post(e, conv, "Tin đang xếp hàng")
    version = request_row(e, first.request_id).version

    assert cancel(e, first.request_id, version, user=e["outsider"]).status_code == 403
    assert cancel(e, first.request_id, version + 1).status_code == 409  # version khác
    response = cancel(e, first.request_id, version)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["failure_code"]) == ("cancelled", "request_cancelled")
    for run_id in (processed.run_id, child.run_id):
        closed = store.get(run_id)
        assert (closed.status, closed.failure["code"], closed.wait_reason) == ("cancelled", "request_cancelled", None)
    with e["engine"].connect() as conn:
        expired = conn.execute(select(proposals.c.expires_at <= text("now()")).where(
            proposals.c.proposal_id == proposal_id)).scalar_one()
        (audit,) = conn.execute(select(audit_events).where(
            audit_events.c.org_id == e["org"], audit_events.c.event == "request.cancelled_waiting")).mappings().all()
        run_events = conn.execute(select(outbox_events.c.payload).where(
            outbox_events.c.aggregate_id == processed.run_id, outbox_events.c.event_type == "run.status_changed")
            .order_by(outbox_events.c.aggregate_version)).scalars().all()
    assert expired
    assert (audit["actor_id"], audit["resource_id"], audit["reason_code"]) == (
        e["owner"], first.request_id, "request_cancelled")
    assert run_events[-1]["status"] == "cancelled"
    assert request_events(e, first.request_id)[-1] == (version + 1, "cancelled")

    # Duyệt muộn trên phiếu đã hết hạn: 409; worker không resume run đã hủy.
    late = e["client"].post(f"/api/v1/approvals/{proposal_id}/decisions", headers={
        "X-Dev-User": e["owner"], "Idempotency-Key": uuid4().hex},
        json={"proposal_revision": 1, "expected_version": 0, "choice": "approve"})
    assert late.status_code == 409
    assert worker.resume_decided_runs() == []
    # Slot được giải phóng: tin đang xếp hàng chạy.
    claimed = worker_for(e).poll_once()
    assert (claimed.request_id, claimed.status) == (second.request_id, "succeeded")
    # Hủy lại request đã hủy: 409.
    assert cancel(e, first.request_id, version + 1).status_code == 409


def test_cancel_waiting_rejected_while_request_is_processing_and_allowed_for_grant_holder(env):
    e = env
    conv = conversation(e)
    first = post(e, conv, "Việc đang chạy")
    claimed = e["platform"].queue.claim_next(org_id=e["org"])
    # Lượt đang giữ lease (đang chạy): không hủy được.
    assert cancel(e, first.request_id, claimed.version).status_code == 409
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent"], objective="Việc đang chạy", scope_ref=scope, conversation_id=conv,
        request_id=first.request_id))
    e["platform"].queue.attach_run(first.request_id, run.run_id)
    assert e["platform"].queue.end_pass(first.request_id, claimed.fencing_token)
    # Lease đã nhả nhưng run vẫn đang chạy dở (không ở điểm chờ người): vẫn 409.
    assert cancel(e, first.request_id, claimed.version).status_code == 409

    store.update(run.run_id, status="waiting_human", wait_reason="input", wait_id=f"{run.run_id}:input:1",
                 wait_revision=1, output={"question": "Kho nào? (tổng hợp)"})
    # Người được Template cấp `request.cancel` trên request của owner hủy được (người khác thì 403 ở trên).
    response = cancel(e, first.request_id, claimed.version, user=e["manager"])
    assert response.status_code == 200, response.text
    assert store.get(run.run_id).status == "cancelled"
    # Reply muộn vào wait đã hủy: 409.
    reply = e["client"].post(f"/api/v1/runs/{run.run_id}/replies", headers={
        "X-Dev-User": e["owner"], "Idempotency-Key": uuid4().hex},
        json={"wait_id": f"{run.run_id}:input:1", "wait_revision": 1, "text": "Kho A"})
    assert reply.status_code == 409
