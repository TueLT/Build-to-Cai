"""Fencing theo lượt (Spec 044, finding A-2 của audit harness 01/10/2026) trên PostgreSQL thật.

- Queue: fencing token tăng đơn điệu, không đặt lại như `attempts` (ABA); lượt cũ sau reclaim không gia hạn, không kết
  thúc lượt, không khóa để xử lý lượt lỗi, không giải phóng slot.
- Ghi có điều kiện: run/assignment/effect/proposal của lượt cũ bị từ chối, không ghi gì.
- Worker: worker 1 mất lease giữa lượt, worker 2 reclaim và chạy tiếp cùng run → worker 1 không ghi đè, không nhả slot,
  bỏ lượt (`abandoned`/`lease_lost`, audit `worker.lease_lost`); heartbeat gia hạn thất bại dừng lượt ở điểm kiểm kế tiếp.
- Graph thật + `FencedPostgresSaver`, hai worker trên hai thread cùng một run: kết quả như một worker.

Dữ liệu tổng hợp; org/ID riêng mỗi test (fixture của `test_worker_hardening`, `test_worker_crash_resume`).
"""

import threading
import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from harness.coordination.orchestrator import AssignmentRecord, RunRecord
from harness.runtime.types import EffectRequest
from persistence.approvals import PgApprovalStore
from persistence.checkpoint import postgres_checkpointer
from persistence.effect import GateVerdict, PgEffectPort
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.lease_fence import LeaseLost, PassFence, current, holding
from persistence.queue import TurnQueue
from persistence.schema import assignments, audit_events, effects, messages, proposals, runs, turn_requests
from test_effect_routing import DESK_HEAD, KB_RESEARCHER, ORG_B, api, approve, start_chat, worker_for as graph_worker  # noqa: F401
from test_worker_crash_resume import FlakyModel, due_now, expire_lease, flow, request_of, run_row  # noqa: F401
from test_worker_hardening import conversation, env, post, request_row, worker_for  # noqa: F401
from persistence.tenancy import in_current_scope


def expire(engine, request_id):
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(lease_expires_at=func.now() - timedelta(seconds=5)))


def make_due(engine, request_id):
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))


def lease_lost_audits(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(
            audit_events.c.event == "worker.lease_lost", audit_events.c.resource_id == request_id)).all()


def new_run(e, request_id, conv, status="running"):
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    return PgRunStore(e["engine"]).create(RunRecord(
        run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"], agent_id=e["agent"], objective="o",
        scope_ref=scope, conversation_id=conv, request_id=request_id, status=status))


# --- Queue: token đơn điệu, thao tác lease theo token ---


def test_fencing_token_is_monotonic_while_attempts_reset(env):
    e = env
    queue = e["platform"].queue
    accepted = post(e, conversation(e))
    claimed = queue.claim_next(org_id=e["org"])
    assert (claimed.request_id, claimed.attempt) == (accepted.request_id, 1)
    first = claimed.fencing_token
    assert queue.end_pass(claimed.request_id, first)  # điểm ổn định: attempts về 0

    second = queue.begin_pass(claimed.request_id, lease_seconds=60)
    row = request_row(e, claimed.request_id)
    # `attempts` lặp lại số 1 (ABA) nhưng token thì không: lượt cũ không khớp lượt mới.
    assert row.attempts == 1 and second == row.fencing_token and second > first
    assert not queue.renew_lease(claimed.request_id, first, lease_seconds=60)
    assert not queue.end_pass(claimed.request_id, first)
    assert not queue.finish(org_id=e["org"], request_id=claimed.request_id, expected_version=row.version,
                            fencing_token=first)
    with e["engine"].begin() as conn:
        assert TurnQueue.lock_for_recovery(conn, claimed.request_id, token=first) is None
    assert queue.renew_lease(claimed.request_id, second, lease_seconds=60)
    assert queue.finish(org_id=e["org"], request_id=claimed.request_id, expected_version=row.version,
                        fencing_token=second)


def test_stale_pass_after_reclaim_cannot_renew_end_fail_or_release_the_slot(env):
    e = env
    queue = e["platform"].queue
    conv = conversation(e)
    accepted = post(e, conv)
    claimed = queue.claim_next(org_id=e["org"])
    run = new_run(e, claimed.request_id, conv)
    queue.attach_run(claimed.request_id, run.run_id)
    stale = claimed.fencing_token

    expire(e["engine"], claimed.request_id)
    (reclaimed,) = worker_for(e).reclaim_expired()
    assert (reclaimed.status, reclaimed.reason) == ("retrying", "resume_from_checkpoint")
    # Lease đã nhả (chưa ai nhận lượt mới): lượt cũ vẫn không còn giữ.
    assert not queue.renew_lease(claimed.request_id, stale, lease_seconds=60)
    assert not queue.end_pass(claimed.request_id, stale)
    assert worker_for(e)._pass_failed(claimed.request_id, stale).status == "abandoned"

    make_due(e["engine"], claimed.request_id)
    fresh = queue.begin_pass(claimed.request_id, lease_seconds=60)
    version = request_row(e, accepted.request_id).version
    assert not queue.finish(org_id=e["org"], request_id=claimed.request_id, expected_version=version,
                            fencing_token=stale)
    assert worker_for(e)._pass_failed(claimed.request_id, stale).status == "abandoned"
    row = request_row(e, accepted.request_id)
    assert (row.status, row.fencing_token) == ("active", fresh) and row.lease_expires_at is not None
    assert queue.end_pass(claimed.request_id, fresh)


def test_writes_of_a_stale_pass_are_rejected_and_write_nothing(env):
    e = env
    engine, queue = e["engine"], e["platform"].queue
    conv = conversation(e)
    post(e, conv)
    claimed = queue.claim_next(org_id=e["org"])
    run = new_run(e, claimed.request_id, conv)
    store, assignment_store = PgRunStore(engine), PgAssignmentStore(engine)
    stale = PassFence(engine, claimed.request_id, claimed.fencing_token)
    assert queue.end_pass(claimed.request_id, claimed.fencing_token)
    fresh_token = queue.begin_pass(claimed.request_id, lease_seconds=60)

    child_id, effect_key = f"run_{uuid4().hex}", f"eff_{uuid4().hex}"
    assignment = AssignmentRecord(assignment_id=f"asg_{uuid4().hex}", org_id=e["org"], parent_run_id=run.run_id,
        child_run_id=child_id, delegation_key="k", target_agent_id=e["agent_b"], objective="o", input_refs=[],
        allowed_scope_ref=run.scope_ref)
    with holding(stale):
        with pytest.raises(LeaseLost):
            store.update(run.run_id, status="succeeded", output={"summary": "kết quả lượt cũ"})
        with pytest.raises(LeaseLost):  # đã đánh dấu mất: không cần DB nữa
            store.create(run.model_copy(update={"run_id": child_id, "parent_run_id": run.run_id}))
        with pytest.raises(LeaseLost):
            assignment_store.create(assignment)
        with pytest.raises(LeaseLost):
            PgEffectPort(engine, gates=lambda conn, ctx: GateVerdict(True)).apply(EffectRequest.model_construct(
                effect_key=effect_key, run_id=run.run_id))
        with pytest.raises(LeaseLost):
            PgApprovalStore(engine).create_proposal(
                org_id=e["org"], proposal_id=f"p_{uuid4().hex}", revision=1, run_id=run.run_id, action="x",
                recipient_ref="r", approver_ref=e["owner"], payload={}, content_digest="d",
                expires_at=datetime.now(UTC) + timedelta(hours=1))
    assert stale.lost
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.status, runs.c.output).where(runs.c.run_id == run.run_id)).one() == (
            "running", None)
        assert conn.execute(select(func.count()).select_from(runs).where(runs.c.run_id == child_id)).scalar() == 0
        assert conn.execute(select(func.count()).select_from(assignments).where(
            assignments.c.parent_run_id == run.run_id)).scalar() == 0
        assert conn.execute(select(func.count()).select_from(effects).where(
            effects.c.effect_key == effect_key)).scalar() == 0
        assert conn.execute(select(func.count()).select_from(proposals).where(
            proposals.c.run_id == run.run_id)).scalar() == 0
        assert conn.execute(select(func.count()).select_from(messages).where(
            messages.c.run_id == run.run_id)).scalar() == 0

    # Lượt hiện hành ghi bình thường.
    with holding(PassFence(engine, claimed.request_id, fresh_token)):
        assert store.update(run.run_id, status="succeeded", output={"summary": "kết quả lượt mới"}).status == "succeeded"
        assert assignment_store.create(assignment).assignment_id == assignment.assignment_id


# --- Worker: hai worker, một reclaim ---


def _in_thread(fn):
    """Chạy `fn` ở thread mới (context rỗng như một worker khác) và trả kết quả."""
    box = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=in_current_scope(target))
    thread.start()
    thread.join(30)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def test_worker_that_lost_its_lease_mid_pass_does_not_overwrite_or_release(env):
    e = env
    engine = e["engine"]
    conv = conversation(e)
    accepted = post(e, conv)
    calls = []
    worker2 = None

    def on_start(store, run):
        calls.append(current().token)
        if len(calls) == 1:
            # Worker 1 treo quá lease giữa lượt; worker 2 reclaim, resume cùng run và dừng ở câu hỏi cho người dùng.
            expire(engine, accepted.request_id)
            (reclaimed,) = _in_thread(worker2.reclaim_expired)
            assert reclaimed.reason == "resume_from_checkpoint"
            make_due(engine, accepted.request_id)
            (resumed,) = _in_thread(worker2.resume_interrupted_runs)
            assert resumed.status == "waiting_human"
            # Worker 1 chạy tiếp: ghi trạng thái cuối của lượt cũ bị từ chối.
            return store.update(run.run_id, status="succeeded", output={"summary": "Kết quả lượt cũ (tổng hợp)."})
        return store.update(run.run_id, status="waiting_human", wait_reason="input", wait_id=f"wait_{uuid4().hex}",
                            wait_revision=1, output={"question": "Cần thêm thông tin (tổng hợp)?"})

    worker1, worker2 = worker_for(e, on_start), worker_for(e, on_start)
    outcome = worker1.poll_once()

    assert (outcome.status, outcome.reason) == ("abandoned", "lease_lost")
    assert len(calls) == 2 and calls[1] > calls[0]
    row = request_row(e, accepted.request_id)
    # Slot vẫn thuộc request (không bị lượt cũ nhả); lượt 2 đã kết thúc ở điểm ổn định.
    assert (row.status, row.lease_expires_at, row.attempts, row.fencing_token) == ("active", None, 0, calls[1])
    with engine.connect() as conn:
        run = conn.execute(select(runs).where(runs.c.request_id == accepted.request_id)).one()
        texts = conn.execute(select(messages.c.text).where(messages.c.run_id == run.run_id)).scalars().all()
    assert (run.status, run.wait_reason) == ("waiting_human", "input")
    assert texts == ["Cần thêm thông tin (tổng hợp)?"]
    (audit,) = lease_lost_audits(engine, accepted.request_id)
    assert (audit.decision, audit.reason_code, audit.actor_id) == ("abandoned", "lease_lost", e["owner"])


def test_failed_heartbeat_stops_the_pass_at_the_next_safe_point(env):
    e = env
    engine = e["engine"]
    conv = conversation(e)
    accepted = post(e, conv)
    seen = {}

    def on_start(store, run):
        fence = current()
        # Lượt khác đã nhận request (token đổi): heartbeat lần gia hạn kế tiếp thất bại và đánh dấu fence.
        with engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == accepted.request_id)
                         .values(fencing_token=turn_requests.c.fencing_token + 1))
        deadline = time.monotonic() + 5
        while not fence.lost and time.monotonic() < deadline:
            time.sleep(0.02)
        seen["lost_before_write"] = fence.lost
        return store.update(run.run_id, status="succeeded", output={"summary": "không được ghi"})

    outcome = worker_for(e, on_start, lease_seconds=0.3).poll_once()

    assert seen["lost_before_write"] is True
    assert (outcome.status, outcome.reason) == ("abandoned", "lease_lost")
    with engine.connect() as conn:
        status = conn.execute(select(runs.c.status).where(runs.c.request_id == accepted.request_id)).scalar_one()
    assert status == "running"
    assert request_row(e, accepted.request_id).status == "active"
    assert len(lease_lost_audits(engine, accepted.request_id)) == 1


# --- Graph thật: hai worker trên hai thread cùng một run ---


@pytest.fixture
def two_workers(flow, engine, database_url):  # noqa: F811
    """Hai worker như hai process: mỗi worker một checkpointer (`FencedPostgresSaver`) riêng; dọn dữ liệu theo `flow`."""
    client, headers, worker1 = flow
    with postgres_checkpointer(database_url) as cp:
        yield client, headers, worker1, graph_worker(engine, cp, ORG_B)


def test_two_workers_on_one_run_end_like_a_single_worker(two_workers, engine, mcp_fixture_server, monkeypatch):
    client, headers, worker1, worker2 = two_workers
    entered, release = threading.Event(), threading.Event()
    original = FlakyModel.decide
    state = {"blocked": False}

    def decide(self, c):
        if not state["blocked"]:
            state["blocked"] = True
            entered.set()  # worker 1 đang đợi model (lời gọi dài)
            assert release.wait(30)
        return original(self, c)

    monkeypatch.setattr(FlakyModel, "decide", decide)
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "Đóng giúp ticket TCK-1002.")
    box = {}
    thread = threading.Thread(target=in_current_scope(lambda: box.setdefault("outcome", worker1.poll_once())))
    thread.start()
    assert entered.wait(30)

    with engine.connect() as conn:
        request_id = conn.execute(select(turn_requests.c.request_id).where(
            turn_requests.c.org_id == ORG_B, turn_requests.c.status == "active")
            .order_by(turn_requests.c.created_seq.desc())).scalars().first()
    expire_lease(engine, request_id)
    (reclaimed,) = worker2.reclaim_expired()
    assert reclaimed.reason == "resume_from_checkpoint"
    due_now(engine, request_id)
    (resumed,) = worker2.resume_interrupted_runs()
    assert resumed.status == "waiting_human"
    release.set()
    thread.join(60)

    outcome = box["outcome"]
    assert (outcome.status, outcome.reason) == ("abandoned", "lease_lost")
    run_id = resumed.run_id
    assert run_row(engine, run_id).status == "waiting_human"
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(proposals).where(
            proposals.c.run_id == run_id)).scalar() == 1
        assert conn.execute(select(func.count()).select_from(messages).where(
            messages.c.run_id == run_id)).scalar() == 1
        assert conn.execute(select(func.count()).select_from(runs).where(
            runs.c.request_id == request_id)).scalar() == 1
    assert len(FlakyModel.contexts) == 2 and mcp_fixture_server.state.write_count() == 0
    request = request_of(engine, run_id)
    assert (request.status, request.lease_expires_at, request.fencing_token) == ("active", None, 2)
    assert len(lease_lost_audits(engine, request_id)) == 1

    # Checkpoint cuối là của worker 2: duyệt rồi resume chạy đúng một lần ghi ra ngoài.
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers(DESK_HEAD)).json()
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker2.resume_decided_runs()
    assert (done.run_id, done.status) == (run_id, "succeeded")
    assert mcp_fixture_server.state.write_count() == 1

