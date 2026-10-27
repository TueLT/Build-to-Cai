"""Hardening bước 5 trên PostgreSQL thật: lease/reclaim (B3), attempts + dead letter (B5),
lượt bị gián đoạn resume cùng run từ checkpoint (C-1, audit 01/10/2026),
idempotency tạo conversation (B2), effect theo revision (B8), event rơi (B7), thứ tự theo
`created_seq` khi đồng hồ DB lùi, audit deny membership/danh tính.

Coordinator giả chỉ ghi run qua `PgRunStore` (không gọi model); crash worker được mô phỏng bằng
cách claim trực tiếp trên queue rồi cho lease hết hạn. `retry_from_checkpoint` của coordinator giả chạy lại
`on_start` trên đúng run đó (graph thật: `test_worker_crash_resume.py`). Dữ liệu tổng hợp, org/ID riêng mỗi test.
"""

import json
import threading
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, text, update

from api.main import create_app
from api.schemas.configuration import CreateRoutineCommand
from api.stream import wire_event
from governance.auth.repository import FilePolicyRepository
from harness.coordination.orchestrator import AssignmentRecord, ChildResultConflict, InvalidRunState, RunRecord
from harness.coordination.worker import Worker
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.notifications import next_notification_sequence
from persistence.outbox import OutboxDispatcher, append_event, stream_head
from persistence.schema import (
    assignments, audit_events, conversations, effects, idempotency_keys, notifications, outbox_events, routine_occurrences,
    runs, turn_requests,
)
from task_services.platform import PlatformServices
from task_services.routines import RoutineServices
from task_services.stream import StreamService
from persistence.tenancy import in_current_scope

OWNER_ACTIONS = [
    ("conversation.read", "conversation"), ("conversation.write", "conversation"),
    ("request.read", "request"), ("request.reply", "request"), ("request.cancel", "request"),
    ("notification.read", "notification"), ("notification.mark_read", "notification"),
    ("routine.read", "routine"), ("routine.configure", "routine"), ("routine.trigger", "routine"),
    ("approval.read", "approval"), ("approval.decide", "approval"), ("effect.read", "effect"),
]


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org = f"org-hard-{uuid4().hex[:10]}"
    owner, outsider = f"user-{uuid4().hex[:10]}", f"user-{uuid4().hex[:10]}"
    agent, agent_b = f"agent-{uuid4().hex[:10]}", f"agent-{uuid4().hex[:10]}"
    grants = [dict(grant_id=f"owner:{user}:{action}", principal_type="user", principal_id=user,
                   action=action, resource_type=resource_type, resource_id=user)
              for user in (owner, outsider) for action, resource_type in OWNER_ACTIONS]
    grants += [dict(grant_id=f"execute:{target}", principal_type="user", principal_id=owner,
                    action="agent.execute", resource_type="agent", resource_id=target) for target in (agent, agent_b)]
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind in [(owner, "user"), (outsider, "user"), (agent, "agent"), (agent_b, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    app = create_app()
    app.state.services = platform
    with TestClient(app) as client:
        yield dict(org=org, owner=owner, outsider=outsider, agent=agent, agent_b=agent_b, platform=platform,
                   policies=policies, engine=engine, client=client)


class FakeCoordinator:
    """Coordinator giả: `on_start(store, run)` quyết định run đi tới đâu (hoặc raise/ngủ)."""

    def __init__(self, engine, agent_id, on_start):
        self.store, self.agent_id, self.on_start = PgRunStore(engine), agent_id, on_start
        self.resumed = []

    def start_run(self, *, org_id, initiator_id, objective, scope_ref, conversation_id=None, request_id=None,
                  history=None, **_):
        run = self.store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=org_id, initiator_id=initiator_id,
            agent_id=self.agent_id, objective=objective, scope_ref=scope_ref, conversation_id=conversation_id,
            request_id=request_id))
        return self.on_start(self.store, run)

    def retry_from_checkpoint(self, run_id, *, history=None):
        self.resumed.append(run_id)
        return self.on_start(self.store, self.store.get(run_id))

    def dispatch_pending(self, run_id):
        return None

    def decide(self, run_id, decision):
        if self.store.get(run_id).status != "waiting_human":
            raise InvalidRunState(run_id)
        return self.store.update(run_id, expected_status={"waiting_human"}, status="succeeded", wait_reason=None,
                                 wait_id=None, wait_revision=None, output={"summary": "Đã xử lý (tổng hợp)."})


def succeed(store, run):
    return store.update(run.run_id, status="succeeded", output={"summary": "Kết quả tổng hợp."})


def worker_for(e, on_start=succeed, **kwargs):
    return Worker(e["engine"], services=e["platform"], policies=e["policies"], org_id=e["org"],
                  coordinator_for_agent=lambda _org, agent: FakeCoordinator(e["engine"], agent, on_start), **kwargs)


def conversation(e, agent=None):
    return e["platform"].create_conversation(e["owner"], target_agent_id=agent or e["agent"])["conversation_id"]


def post(e, conversation_id, body="Tổng hợp tình hình (dữ liệu tổng hợp)"):
    return e["platform"].post_message(e["owner"], conversation_id=conversation_id, text=body,
                                      target_agent_id=e["agent"], idempotency_key=uuid4().hex)


def request_row(e, request_id):
    with e["engine"].connect() as conn:
        return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()


def runs_of(e, request_id):
    with e["engine"].connect() as conn:
        return conn.execute(select(runs).where(runs.c.request_id == request_id)).all()


def due_now(e, request_id):
    """Bỏ qua thời gian chờ backoff (Phase H) để lượt thử kế tiếp nhận được ngay trong test."""
    with e["engine"].begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))


def expire_lease(e, request_id):
    with e["engine"].begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(lease_expires_at=func.now() - timedelta(seconds=5)))


def crashed_claim(e, *, status="running", **run_fields):
    """Một worker claim request, tạo run rồi chết (lease không còn được gia hạn)."""
    claimed = e["platform"].queue.claim_next(org_id=e["org"])
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    run = PgRunStore(e["engine"]).create(RunRecord(
        run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"], agent_id=e["agent"],
        objective="Tổng hợp", scope_ref=scope, conversation_id=claimed.conversation_id,
        request_id=claimed.request_id, status=status, **run_fields))
    e["platform"].queue.attach_run(claimed.request_id, run.run_id)
    return claimed, run


def standalone_run(e, **fields):
    """Run gốc không gắn request (chỉ cần record run cho proposal/assignment)."""
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    return PgRunStore(e["engine"]).create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"],
        initiator_id=e["owner"], agent_id=e["agent"], objective="Tổng hợp", scope_ref=scope, **fields))


def audit_rows(e, event, *, org=None):
    with e["engine"].connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == (org or e["org"]),
                                                       audit_events.c.event == event)).mappings().all()


# --- B3: lease / reclaim ---


def test_expired_lease_is_reclaimed_at_original_fifo_position(env):
    e = env
    conv = conversation(e)
    first, second = post(e, conv, "Yêu cầu 1"), post(e, conv, "Yêu cầu 2")
    claimed, crashed_run = crashed_claim(e)
    assert claimed.request_id == first.request_id and claimed.attempt == 1
    worker = worker_for(e)
    assert worker.reclaim_expired() == []  # lease còn hạn: không reclaim

    expire_lease(e, first.request_id)
    (reclaimed,) = worker.reclaim_expired()
    # C-1: không đóng cây, không xếp lại thành run mới; request giữ slot, chờ backoff rồi resume cùng run.
    assert (reclaimed.request_id, reclaimed.run_id, reclaimed.status, reclaimed.reason) == (
        first.request_id, crashed_run.run_id, "retrying", "resume_from_checkpoint")
    row = request_row(e, first.request_id)
    assert (row.status, row.run_id, row.lease_expires_at, row.attempts) == ("active", crashed_run.run_id, None, 1)
    assert row.next_attempt_at is not None  # worker chết cũng tính là lượt lỗi: có backoff
    assert PgRunStore(e["engine"]).get(crashed_run.run_id).status == "running"

    # Trong thời gian backoff: chưa resume, và request 2 cùng conversation cũng không vượt lên.
    assert worker.resume_interrupted_runs() == []
    assert worker.poll_once() is None
    due_now(e, first.request_id)
    (processed,) = worker.resume_interrupted_runs()
    assert (processed.request_id, processed.run_id, processed.status) == (
        first.request_id, crashed_run.run_id, "succeeded")
    assert [run.run_id for run in runs_of(e, first.request_id)] == [crashed_run.run_id]  # không có run mới
    finished = request_row(e, first.request_id)
    assert (finished.status, finished.lease_expires_at) == ("finished", None)
    assert worker.poll_once().request_id == second.request_id


def test_waiting_run_is_never_reclaimed(env):
    e = env
    conv = conversation(e)
    first, _ = post(e, conv), post(e, conv, "Yêu cầu sau")
    claimed, run = crashed_claim(e, status="waiting_human", wait_reason="input", wait_id="w1", wait_revision=1)
    worker = worker_for(e)
    # Lượt chết sau khi run đã tới wait hợp lệ: chỉ nhả lease, slot và run giữ nguyên.
    expire_lease(e, first.request_id)
    (released,) = worker.reclaim_expired()
    assert (released.status, released.reason) == ("waiting_human", "lease_released")
    row = request_row(e, first.request_id)
    assert (row.status, row.lease_expires_at, row.attempts, row.run_id) == ("active", None, 0, run.run_id)
    assert PgRunStore(e["engine"]).get(run.run_id).status == "waiting_human"
    # Run chờ không có lease nên không bao giờ nằm trong danh sách reclaim; request sau vẫn chờ slot.
    assert worker.reclaim_expired() == []
    assert worker.poll_once() is None


def test_waiting_children_with_crashed_child_is_not_a_settled_wait(env):
    e = env
    conv = conversation(e)
    first = post(e, conv)
    _, root = crashed_claim(e, status="waiting_children")
    child = PgRunStore(e["engine"]).create(RunRecord(
        run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"], agent_id=e["agent_b"],
        objective="Việc con", scope_ref=root.scope_ref, parent_run_id=root.run_id, conversation_id=conv))
    expire_lease(e, first.request_id)
    worker = worker_for(e)
    (reclaimed,) = worker.reclaim_expired()
    assert (reclaimed.status, reclaimed.run_id) == ("retrying", root.run_id)
    store = PgRunStore(e["engine"])
    # Cây không bị đóng: con dở được resume từ checkpoint, cha vẫn chờ con.
    assert [store.get(run_id).status for run_id in (root.run_id, child.run_id)] == ["waiting_children", "running"]
    due_now(e, first.request_id)
    (resumed,) = worker.resume_interrupted_runs()
    assert (resumed.run_id, resumed.status) == (root.run_id, "waiting_children")
    assert [store.get(run_id).status for run_id in (root.run_id, child.run_id)] == ["waiting_children", "succeeded"]
    assert request_row(e, first.request_id).status == "active"


def test_heartbeat_keeps_long_active_run_alive(env):
    e = env
    first = post(e, conversation(e))

    def slow(store, run):
        time.sleep(5)
        return succeed(store, run)

    worker = worker_for(e, slow, lease_seconds=3)
    rival = worker_for(e, lease_seconds=3)
    outcome = {}
    thread = threading.Thread(target=in_current_scope(lambda: outcome.setdefault("processed", worker.poll_once())))
    thread.start()
    reclaimed = []
    while thread.is_alive():
        reclaimed += rival.reclaim_expired()
        time.sleep(0.2)
    thread.join()
    assert reclaimed == []
    assert (outcome["processed"].request_id, outcome["processed"].status) == (first.request_id, "succeeded")
    assert request_row(e, first.request_id).status == "finished"


# --- B5: attempts + dead letter ---


def test_exhausted_attempts_dead_letter_and_other_conversations_keep_flowing(env):
    e = env
    poisoned_conv, healthy_conv = conversation(e), conversation(e)
    poisoned = post(e, poisoned_conv, "độc: luôn lỗi")
    healthy = post(e, healthy_conv, "bình thường")

    def maybe_fail(store, run):
        if run.objective.startswith("độc"):
            raise RuntimeError("lỗi tổng hợp")
        return succeed(store, run)

    worker = worker_for(e, maybe_fail, max_attempts=3)
    outcomes = [worker.poll_once()]
    # Request lỗi đang chờ backoff: conversation khác vẫn chạy.
    outcomes.append(worker.poll_once())
    for _ in range(2):
        due_now(e, poisoned.request_id)
        outcomes.extend(worker.resume_interrupted_runs())
    assert [(item.request_id, item.status) for item in outcomes] == [
        (poisoned.request_id, "retrying"), (healthy.request_id, "succeeded"),
        (poisoned.request_id, "retrying"), (poisoned.request_id, "failed")]
    assert outcomes[3].reason == "attempts_exhausted"

    row = request_row(e, poisoned.request_id)
    assert (row.status, row.failure_code, row.attempts) == ("failed", "attempts_exhausted", 3)
    # Cả ba lượt chạy trên cùng một run (resume từ checkpoint), không tạo run mới mỗi lượt.
    (attempt,) = runs_of(e, poisoned.request_id)
    assert (attempt.status, attempt.failure["code"]) == ("failed", "attempts_exhausted")
    with e["engine"].connect() as conn:
        notice = conn.execute(select(notifications).where(notifications.c.org_id == e["org"],
            notifications.c.kind == "request.failed")).one()
    assert (notice.recipient_id, notice.target_ref) == (e["owner"], poisoned_conv)
    (audit,) = audit_rows(e, "worker.request_failed")
    assert (audit["resource_id"], audit["reason_code"], audit["actor_id"]) == (
        poisoned.request_id, "attempts_exhausted", e["owner"])
    view = e["client"].get(f"/api/v1/conversations/{poisoned_conv}/requests",
                           headers={"X-Dev-User": e["owner"]}).json()["items"][0]
    assert (view["status"], view["failure_code"]) == ("failed", "attempts_exhausted")

    # Slot của conversation lỗi được giải phóng: tin nhắn mới chạy bình thường.
    retry = post(e, poisoned_conv, "gửi lại")
    assert (worker.poll_once().request_id, request_row(e, retry.request_id).status) == (retry.request_id, "finished")


def _waiting_on_decision(e, conversation_id, body, *, decided=True, expires="now() + interval '1 hour'",
                         wait_id=None, wait_revision=1, decision_actor=None):
    """Request active có run chờ approval và decision đã ghi (lượt trước đã nhả lease).

    `decided=False`: proposal còn chờ, chưa có decision; `expires` là biểu thức SQL cho `expires_at`.
    Wait approval mặc định như orchestrator ghi (`wait_id` = proposal_id, `wait_revision` = revision);
    `wait_id`/`wait_revision`/`decision_actor` cho phép dựng wait hoặc decision lệch danh tính.
    """
    queue = e["platform"].queue
    accepted = post(e, conversation_id, body)
    claimed = queue.claim_next(org_id=e["org"])
    assert claimed.request_id == accepted.request_id
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    proposal_id = f"prop_{uuid4().hex}"
    run = PgRunStore(e["engine"]).create(RunRecord(
        run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"], agent_id=e["agent"],
        objective=body, scope_ref=scope, conversation_id=conversation_id, request_id=claimed.request_id,
        status="waiting_human", wait_reason="approval", wait_id=wait_id or proposal_id, wait_revision=wait_revision,
        proposal={"proposal_id": proposal_id, "revision": 1}))
    queue.attach_run(claimed.request_id, run.run_id)
    assert queue.end_pass(claimed.request_id, claimed.fencing_token)
    with e["engine"].begin() as conn:
        conn.execute(text(
            "INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
            " payload_ref, payload, content_digest, expires_at) VALUES (:p, 1, :org, :run, 'assign_task', :owner,"
            f" :owner, :ref, '{{}}', 'digest', {expires})"),
            {"p": proposal_id, "org": e["org"], "run": run.run_id, "owner": e["owner"], "ref": f"{proposal_id}/r1"})
        if decided:
            conn.execute(text("INSERT INTO decisions (decision_id, org_id, proposal_id, revision, actor_id, choice)"
                              " VALUES (:d, :org, :p, 1, :owner, 'approve')"),
                         {"d": f"dec_{uuid4().hex}", "org": e["org"], "p": proposal_id,
                          "owner": decision_actor or e["owner"]})
    return claimed.request_id, run.run_id


def test_conflicting_child_result_in_a_pass_is_audited(env):
    """Spec 017 mục 4: kết quả con xung đột bị từ chối trong lượt xử lý → audit, không nội dung kết quả."""
    e = env
    accepted = post(e, conversation(e), "con trả kết quả xung đột")

    def conflict(store, run):
        raise ChildResultConflict(AssignmentRecord(
            assignment_id=f"asg_{uuid4().hex}", org_id=run.org_id, parent_run_id=run.run_id,
            child_run_id=f"run_{uuid4().hex}", delegation_key="k", target_agent_id=e["agent_b"],
            objective="o", input_refs=[], allowed_scope_ref=run.scope_ref, status="completed"))

    processed = worker_for(e, conflict).poll_once()

    assert (processed.request_id, processed.status) == (accepted.request_id, "retrying")
    (audit,) = audit_rows(e, "worker.child_result_conflict")
    assert (audit["resource_type"], audit["decision"], audit["reason_code"], audit["actor_id"]) == (
        "assignment", "deny", "child_result_conflict", e["owner"])
    assert audit["payload_digest"] is None


def test_worker_resumes_approval_only_when_wait_identity_and_approver_match(env):
    """Spec 017 mục 3: phòng thủ ở tầng worker, độc lập với kiểm tra của API."""
    e = env
    wrong_wait = _waiting_on_decision(e, conversation(e), "wait_id lệch", wait_id=f"prop_{uuid4().hex}")
    wrong_revision = _waiting_on_decision(e, conversation(e), "revision lệch", wait_revision=2)
    wrong_actor = _waiting_on_decision(e, conversation(e), "người quyết định không phải approver",
                                       decision_actor=e["outsider"])
    matching_request, matching_run = _waiting_on_decision(e, conversation(e), "đúng danh tính")
    worker = worker_for(e)

    assert [(item.run_id, item.status) for item in worker.resume_decided_runs()] == [(matching_run, "succeeded")]
    assert request_row(e, matching_request).status == "finished"
    for request_id, run_id in (wrong_wait, wrong_revision, wrong_actor):
        assert PgRunStore(e["engine"]).get(run_id).status == "waiting_human"
        assert request_row(e, request_id).status == "active"
    assert worker.resume_decided_runs() == []


def test_poisoned_resume_item_does_not_block_other_items(env):
    e = env
    poisoned_request, poisoned_run = _waiting_on_decision(e, conversation(e), "resume độc")
    healthy_request, healthy_run = _waiting_on_decision(e, conversation(e), "resume bình thường")

    def coordinator_for_run(run_id):
        if run_id == poisoned_run:
            raise RuntimeError("không dựng được coordinator (tổng hợp)")
        return FakeCoordinator(e["engine"], e["agent"], succeed)

    worker = Worker(e["engine"], services=e["platform"], policies=e["policies"], org_id=e["org"], max_attempts=3,
                    coordinator_for_agent=lambda _org, agent: FakeCoordinator(e["engine"], agent, succeed),
                    coordinator_for_run=coordinator_for_run)
    first = {item.run_id: item.status for item in worker.resume_decided_runs()}
    assert first == {poisoned_run: "retrying", healthy_run: "succeeded"}
    assert request_row(e, healthy_request).status == "finished"
    # Lượt resume lỗi cũng chờ backoff trước khi thử lại.
    assert request_row(e, poisoned_request).next_attempt_at is not None
    assert worker.resume_decided_runs() == []
    due_now(e, poisoned_request)
    assert [item.status for item in worker.resume_decided_runs()] == ["retrying"]
    due_now(e, poisoned_request)
    (dead,) = worker.resume_decided_runs()
    assert (dead.status, dead.reason) == ("failed", "attempts_exhausted")
    assert worker.resume_decided_runs() == []
    row = request_row(e, poisoned_request)
    assert (row.status, row.failure_code) == ("failed", "attempts_exhausted")
    assert PgRunStore(e["engine"]).get(poisoned_run).failure["code"] == "attempts_exhausted"


# --- Proposal hết hạn (hạn duyệt của tổ chức, Spec 177) ---


def test_expired_approval_closes_run_releases_slot_and_notifies_requester(env):
    e = env
    conv, other_conv, decided_conv = conversation(e), conversation(e), conversation(e)
    expired_request, expired_run = _waiting_on_decision(
        e, conv, "chờ duyệt quá hạn", decided=False, expires="now() - interval '1 minute'")
    pending_request, pending_run = _waiting_on_decision(e, other_conv, "chờ duyệt còn hạn", decided=False)
    # Decision đã ghi trước khi hết hạn: resume như thường, không bị coi là hết hạn.
    decided_request, decided_run = _waiting_on_decision(
        e, decided_conv, "đã duyệt rồi hết hạn", expires="now() - interval '1 minute'")
    worker = worker_for(e)

    (closed,) = worker.expire_approvals()
    assert (closed.run_id, closed.status, closed.reason) == (expired_run, "failed", "approval_expired")
    run = PgRunStore(e["engine"]).get(expired_run)
    assert (run.status, run.failure["code"], run.wait_reason) == ("failed", "approval_expired", None)
    row = request_row(e, expired_request)
    assert (row.status, row.failure_code) == ("failed", "approval_expired")
    with e["engine"].connect() as conn:
        notice = conn.execute(select(notifications).where(notifications.c.org_id == e["org"],
            notifications.c.kind == "request.failed")).one()
    assert (notice.recipient_id, notice.target_ref) == (e["owner"], conv) and "hết hạn" in notice.summary
    (audit,) = audit_rows(e, "worker.approval_expired")
    assert (audit["resource_id"], audit["reason_code"], audit["actor_id"]) == (
        expired_run, "approval_expired", e["owner"])

    # Proposal còn hạn và proposal đã có decision không bị đóng; chạy lại không đóng thêm lần nữa.
    assert worker.expire_approvals() == []
    assert PgRunStore(e["engine"]).get(pending_run).status == "waiting_human"
    assert request_row(e, pending_request).status == "active"
    assert [item.run_id for item in worker.resume_decided_runs()] == [decided_run]
    assert request_row(e, decided_request).status == "finished"

    # Decision trên proposal hết hạn vẫn 409.
    proposal_id = run.proposal["proposal_id"]
    response = e["client"].post(f"/api/v1/approvals/{proposal_id}/decisions",
        json={"proposal_revision": 1, "expected_version": 1, "choice": "approve"},
        headers={"X-Dev-User": e["owner"], "Idempotency-Key": uuid4().hex})
    assert response.status_code == 409
    view = e["client"].get(f"/api/v1/conversations/{conv}/requests", headers={"X-Dev-User": e["owner"]}).json()
    assert (view["items"][0]["status"], view["items"][0]["failure_code"]) == ("failed", "approval_expired")

    # Slot của conversation được giải phóng: tin nhắn mới chạy bình thường.
    retry = post(e, conv, "gửi lại")
    assert (worker.poll_once().request_id, request_row(e, retry.request_id).status) == (retry.request_id, "finished")


def test_expired_approval_of_child_run_closes_whole_tree(env):
    e = env
    conv = conversation(e)
    accepted = post(e, conv, "cha chờ con")
    queue = e["platform"].queue
    claimed = queue.claim_next(org_id=e["org"])
    store = PgRunStore(e["engine"])
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    root = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent"], objective="cha", scope_ref=scope, conversation_id=conv,
        request_id=claimed.request_id, status="waiting_children"))
    proposal_id = f"{uuid4().hex}:step:1"
    child = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent_b"], objective="con", scope_ref=scope, parent_run_id=root.run_id,
        status="waiting_human", wait_reason="approval", wait_id=proposal_id, wait_revision=1,
        proposal={"proposal_id": proposal_id, "revision": 1}))
    queue.attach_run(claimed.request_id, root.run_id)
    assert queue.end_pass(claimed.request_id, claimed.fencing_token)
    with e["engine"].begin() as conn:
        conn.execute(text(
            "INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
            " payload_ref, payload, content_digest, expires_at) VALUES (:p, 1, :org, :run, 'step.approval', :agent,"
            " :owner, :ref, '{}', 'digest', now() - interval '1 minute')"),
            {"p": proposal_id, "org": e["org"], "run": child.run_id, "agent": e["agent_b"], "owner": e["owner"],
             "ref": f"{proposal_id}/r1"})

    # Một lượt khác đang giữ request: chưa đóng, xét lại ở vòng sau.
    attempt = queue.begin_pass(claimed.request_id, lease_seconds=60)
    assert worker_for(e).expire_approvals() == []
    assert queue.end_pass(claimed.request_id, attempt)

    (closed,) = worker_for(e).expire_approvals()
    assert (closed.run_id, closed.reason) == (root.run_id, "approval_expired")
    assert {store.get(run_id).status for run_id in (root.run_id, child.run_id)} == {"failed"}
    assert store.get(child.run_id).failure["code"] == "approval_expired"
    assert request_row(e, accepted.request_id).failure_code == "approval_expired"


# --- Backoff giữa các lượt thử (Phase H) ---


def test_retry_backoff_schedule_fifo_and_dead_letter(env):
    e = env
    conv, other = conversation(e), conversation(e)
    failing = post(e, conv, "độc: luôn lỗi")
    queued_after = post(e, conv, "yêu cầu sau cùng conversation")
    healthy = post(e, other, "bình thường")

    def maybe_fail(store, run):
        if run.objective.startswith("độc"):
            raise RuntimeError("lỗi tổng hợp")
        return succeed(store, run)

    worker = worker_for(e, maybe_fail, max_attempts=3, retry_backoff_seconds=(30, 120, 480))
    assert [worker.retry_delay(n) for n in (1, 2, 3, 4)] == [30, 120, 480, 480]

    def delay_of(request_id):
        with e["engine"].connect() as conn:
            return conn.execute(select(func.extract("epoch", turn_requests.c.next_attempt_at - func.now()))
                                .where(turn_requests.c.request_id == request_id)).scalar_one()

    assert worker.poll_once().status == "retrying"
    assert 25 < delay_of(failing.request_id) <= 30  # lượt 1 lỗi → chờ 30 s
    # Chưa tới giờ: request lỗi và request sau nó (cùng conversation, FIFO) đều chưa được nhận;
    # conversation khác chạy bình thường.
    assert worker.poll_once().request_id == healthy.request_id
    assert worker.poll_once() is None
    assert request_row(e, queued_after.request_id).status == "queued"

    assert worker.resume_interrupted_runs() == []  # chưa tới giờ backoff

    due_now(e, failing.request_id)
    assert [item.status for item in worker.resume_interrupted_runs()] == ["retrying"]
    assert 115 < delay_of(failing.request_id) <= 120  # lượt 2 lỗi → chờ 2 phút
    assert worker.poll_once() is None
    assert worker.resume_interrupted_runs() == []

    due_now(e, failing.request_id)
    (dead,) = worker.resume_interrupted_runs()
    assert (dead.request_id, dead.status, dead.reason) == (failing.request_id, "failed", "attempts_exhausted")
    assert request_row(e, failing.request_id).attempts == 3
    # Dead letter giải phóng slot: request kế tiếp của conversation chạy theo đúng thứ tự.
    assert worker.poll_once().request_id == queued_after.request_id
    view = e["client"].get(f"/api/v1/conversations/{conv}/requests", headers={"X-Dev-User": e["owner"]}).json()
    assert [item["request_id"] for item in view["items"]] == [failing.request_id, queued_after.request_id]


def test_worker_rejects_invalid_backoff(env):
    with pytest.raises(ValueError):
        worker_for(env, retry_backoff_seconds=())
    with pytest.raises(ValueError):
        worker_for(env, retry_backoff_seconds=(30, -1))


# --- B2: idempotency tạo conversation ---


def test_create_conversation_replays_same_key_and_conflicts_on_other_payload(env):
    e = env
    client, key = e["client"], uuid4().hex
    headers = {"X-Dev-User": e["owner"], "Idempotency-Key": key}
    first = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]}, headers=headers)
    replay = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]}, headers=headers)
    assert first.status_code == replay.status_code == 201
    assert replay.json() == first.json()
    conflict = client.post("/api/v1/conversations", json={"target_agent_id": e["agent_b"]}, headers=headers)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "conflict")
    other = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]},
                        headers={**headers, "Idempotency-Key": uuid4().hex})
    assert other.json()["conversation_id"] != first.json()["conversation_id"]
    with e["engine"].connect() as conn:
        assert conn.execute(select(func.count()).select_from(conversations).where(
            conversations.c.org_id == e["org"])).scalar() == 2
        assert conn.execute(select(func.count()).select_from(idempotency_keys).where(
            idempotency_keys.c.org_id == e["org"], idempotency_keys.c.idempotency_key == key)).scalar() == 1


# --- B8: effect theo revision ---


def test_approval_effect_ref_matches_revision(env):
    e = env
    run = standalone_run(e, status="waiting_human", wait_reason="approval", wait_id="w", wait_revision=2)
    proposal_id = f"prop_{uuid4().hex}"
    with e["engine"].begin() as conn:
        for revision in (1, 2):
            conn.execute(text(
                "INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
                " payload_ref, payload, content_digest, expires_at) VALUES (:p, :rev, :org, :run, 'assign_task',"
                " :owner, :owner, :ref, '{}', 'digest', now() + interval '1 hour')"),
                {"p": proposal_id, "rev": revision, "org": e["org"], "run": run.run_id, "owner": e["owner"],
                 "ref": f"{proposal_id}/r{revision}"})
        conn.execute(insert(effects).values(effect_key=f"eff_{proposal_id}_1", org_id=e["org"],
            handoff_id=f"eff_{uuid4().hex}", effect_type="assign_task", proposal_id=proposal_id, proposal_revision=1,
            requester_id=e["owner"], run_id=run.run_id, payload_digest="digest", status="failed"))
    # Revision 1 có effect (ví dụ thất bại trước khi revise); revision 2 hiện hành chưa có effect.
    assert e["platform"].get_approval(e["owner"], proposal_id=proposal_id)["effect_ref"] is None
    assert e["platform"].get_approval(e["owner"], proposal_id=proposal_id, revision=1)["effect_ref"] == \
        f"eff_{proposal_id}_1"


# --- Thứ tự theo created_seq khi đồng hồ DB lùi ---


def _clock_goes_back(e, table, key_column, key):
    """Dòng insert trước nhận created_at SAU dòng insert sau (đồng hồ server lùi giữa hai connection)."""
    with e["engine"].begin() as conn:
        conn.execute(update(table).where(key_column == key).values(created_at=func.now() + timedelta(hours=1)))


def test_claim_order_follows_created_seq_not_clock(env):
    e = env
    earlier, later = post(e, conversation(e), "trước"), post(e, conversation(e), "sau")
    _clock_goes_back(e, turn_requests, turn_requests.c.request_id, earlier.request_id)
    queue = e["platform"].queue
    assert queue.claim_next(org_id=e["org"]).request_id == earlier.request_id
    assert queue.claim_next(org_id=e["org"]).request_id == later.request_id


def test_routine_last_occurrence_and_assignments_follow_created_seq(env):
    e = env
    service = RoutineServices(e["platform"])
    routine = service.create(e["owner"], CreateRoutineCommand(agent_id=e["agent"], task_content="Kiểm tra (tổng hợp)",
        schedule="09:00", timezone="Asia/Ho_Chi_Minh", enabled=True), uuid4().hex)
    service.trigger(e["owner"], routine.routine_id, uuid4().hex)
    service.trigger(e["owner"], routine.routine_id, uuid4().hex)
    with e["engine"].connect() as conn:
        first, second = conn.execute(select(routine_occurrences).where(
            routine_occurrences.c.routine_id == routine.routine_id).order_by(routine_occurrences.c.created_seq)).all()
    _clock_goes_back(e, routine_occurrences, routine_occurrences.c.occurrence_id, first.occurrence_id)
    assert service.get(e["owner"], routine.routine_id).last_occurrence_at == second.created_at

    parent = standalone_run(e, status="waiting_children")
    store = PgAssignmentStore(e["engine"])
    created = [store.create(AssignmentRecord(assignment_id=f"asg_{uuid4().hex}", org_id=e["org"],
        parent_run_id=parent.run_id, child_run_id=f"run_{uuid4().hex}", delegation_key=f"k{index}",
        target_agent_id=e["agent_b"], objective="Việc con", input_refs=[], allowed_scope_ref=parent.scope_ref))
        for index in range(2)]
    _clock_goes_back(e, assignments, assignments.c.assignment_id, created[0].assignment_id)
    assert [item.assignment_id for item in store.list_for_parent(parent.run_id)] == \
        [item.assignment_id for item in created]


def test_outbox_delivery_order_follows_created_seq(env):
    e = env
    ids = []
    for index in range(2):
        with e["engine"].begin() as conn:
            ids.append(append_event(conn, org_id=e["org"], aggregate_type="request", aggregate_id=f"req-{index}",
                event_type="request.status_changed", payload={"request_id": f"req-{index}"},
                audience={"conversation_id": "conv-none"}, correlation_id="corr"))
    _clock_goes_back(e, outbox_events, outbox_events.c.event_id, ids[0])
    OutboxDispatcher(e["engine"]).drain(batch_size=100)
    with e["engine"].connect() as conn:
        seqs = dict(conn.execute(select(outbox_events.c.event_id, outbox_events.c.delivery_seq)
                                 .where(outbox_events.c.event_id.in_(ids))).all())
    assert seqs[ids[0]] < seqs[ids[1]]


# --- Audit deny membership / danh tính ---


def test_membership_and_unknown_principal_denials_are_audited(env):
    e = env
    client, conv = e["client"], conversation(e)
    denied = client.post(f"/api/v1/conversations/{conv}/messages", json={"text": "chen ngang", "target_agent_id": e["agent"]},
                         headers={"X-Dev-User": e["outsider"], "Idempotency-Key": uuid4().hex})
    assert denied.status_code == 403
    (row,) = [r for r in audit_rows(e, "authorization:membership") if r["actor_id"] == e["outsider"]]
    assert (row["decision"], row["reason_code"], row["resource_type"], row["resource_id"]) == (
        "deny", "conversation_not_member", "conversation", conv)
    assert row["payload_digest"] is None  # không ghi nội dung record/payload

    notification_id = f"ntf_{uuid4().hex}"
    with e["engine"].begin() as conn:
        conn.execute(insert(notifications).values(notification_id=notification_id, org_id=e["org"],
            recipient_id=e["owner"], sequence=next_notification_sequence(conn, e["org"], e["owner"]),
            kind="routine.alert", target_ref=conv, summary="Thông báo tổng hợp"))
    hidden = client.post(f"/api/v1/notifications/{notification_id}/read",
                         headers={"X-Dev-User": e["outsider"], "Idempotency-Key": uuid4().hex})
    assert hidden.status_code == 404
    assert any(r["reason_code"] == "notification_not_recipient" and r["resource_id"] == notification_id
               for r in audit_rows(e, "authorization:membership"))

    ghost = f"ghost-{uuid4().hex}"
    unknown = client.get("/api/v1/conversations", headers={"X-Dev-User": ghost})
    assert unknown.status_code == 403
    rows = [r for r in audit_rows(e, "authorization:identity", org="_unknown") if r["actor_id"] == ghost]
    assert [(r["decision"], r["reason_code"], r["resource_type"]) for r in rows] == [
        ("deny", "principal_unknown", "principal")]


# --- B7: event không có wire model / luật quyền ---


def test_stream_logs_and_audits_events_without_access_rule(env, caplog):
    e = env
    head = stream_head(e["engine"], org_id=e["org"])
    with e["engine"].begin() as conn:
        dropped_id = append_event(conn, org_id=e["org"], aggregate_type="legacy", aggregate_id="x",
            event_type="legacy.unknown", payload={}, audience={"user_ids": [e["owner"]]}, correlation_id="corr")
    routine = RoutineServices(e["platform"]).create(e["owner"], CreateRoutineCommand(agent_id=e["agent"],
        task_content="Kiểm tra (tổng hợp)", schedule="09:00", timezone="Asia/Ho_Chi_Minh", enabled=True), uuid4().hex)
    OutboxDispatcher(e["engine"]).drain(batch_size=100)

    batch = StreamService(e["platform"], retention=timedelta(hours=1)).next_batch(e["owner"], after_seq=head, limit=100)
    types = [item.row["event_type"] for item in batch.events]
    assert "legacy.unknown" not in types
    (changed,) = [item.row for item in batch.events if item.row["event_type"] == "routine.changed"]
    assert wire_event(changed)["payload"]["routine_id"] == routine.routine_id
    (row,) = [r for r in audit_rows(e, "stream.event_dropped") if r["resource_id"] == dropped_id]
    assert (row["actor_id"], row["reason_code"]) == (e["owner"], "no_access_rule:legacy.unknown")
    assert "legacy.unknown" in caplog.text
    # Người khác không thấy routine.changed của creator.
    other = StreamService(e["platform"], retention=timedelta(hours=1)).next_batch(e["outsider"], after_seq=head, limit=100)
    assert all(item.row["event_type"] != "routine.changed" for item in other.events)
