import threading
import uuid

import pytest
from sqlalchemy import func, select

from persistence.queue import IdempotencyConflict, TurnQueue
from persistence.schema import outbox_events, turn_requests


@pytest.fixture
def org():
    return f"org-queue-{uuid.uuid4().hex[:8]}"


class OrgQueue:
    """TurnQueue giới hạn trong một org riêng cho mỗi test (DB dùng chung trong phiên)."""

    def __init__(self, queue, org):
        self.queue, self.org = queue, org

    def __getattr__(self, name):
        return getattr(self.queue, name)

    def claim_next(self):
        return self.queue.claim_next(org_id=self.org)


@pytest.fixture
def queue(engine, org):
    return OrgQueue(TurnQueue(engine), org)


def post(queue, conversation_id, key, body="xin chào", digest=None):
    return queue.enqueue(
        org_id=queue.org,
        conversation_id=conversation_id,
        requester_id="user-ops",
        idempotency_key=key,
        payload_digest=digest or f"digest-{key}",
        text_body=body,
        target_agent_id="agent-1",
        correlation_id=f"corr-{key}",
    )


def new_conversation(queue):
    return queue.create_conversation(org_id=queue.org, created_by="user-ops", target_agent_id="agent-1")


def test_fifo_and_one_active_request_per_conversation(queue):
    conv = new_conversation(queue)
    first, second = post(queue, conv, "k1"), post(queue, conv, "k2")

    claimed = queue.claim_next()
    assert claimed.request_id == first.request_id
    assert queue.claim_next() is None  # request 2 chờ tới khi request 1 kết thúc

    assert queue.finish(org_id=queue.org, request_id=first.request_id, expected_version=claimed.version)
    assert queue.claim_next().request_id == second.request_id


def test_other_conversations_are_not_blocked(queue):
    busy, idle = new_conversation(queue), new_conversation(queue)
    post(queue, busy, "b1")
    post(queue, busy, "b2")
    target = post(queue, idle, "i1")
    claimed = {queue.claim_next().conversation_id for _ in range(2)}
    assert claimed == {busy, idle}
    assert target.conversation_id in claimed


def test_idempotent_replay_and_conflict(queue, engine):
    conv = new_conversation(queue)
    original = post(queue, conv, "same-key", digest="d1")
    replay = post(queue, conv, "same-key", digest="d1")
    assert replay.replayed and replay.request_id == original.request_id
    with pytest.raises(IdempotencyConflict):
        post(queue, conv, "same-key", digest="d2")
    with engine.connect() as conn:
        count = conn.execute(select(func.count()).where(turn_requests.c.conversation_id == conv)).scalar()
    assert count == 1


def test_cancel_only_queued_and_not_after_claim(queue):
    conv = new_conversation(queue)
    first, second = post(queue, conv, "c1"), post(queue, conv, "c2")
    claimed = queue.claim_next()
    assert claimed.request_id == first.request_id
    assert not queue.cancel(org_id=queue.org, request_id=first.request_id, expected_version=claimed.version)
    assert queue.cancel(org_id=queue.org, request_id=second.request_id, expected_version=0)
    assert not queue.cancel(org_id=queue.org, request_id=second.request_id, expected_version=0)


def test_enqueue_writes_outbox_in_same_transaction(queue, engine):
    conv = new_conversation(queue)
    result = post(queue, conv, "o1")
    with engine.connect() as conn:
        types = set(
            conn.execute(
                select(outbox_events.c.event_type).where(
                    outbox_events.c.aggregate_id.in_([result.request_id, result.message_id])
                )
            ).scalars()
        )
    assert types == {"message.created", "request.status_changed"}


def test_concurrent_workers_claim_a_conversation_only_once(queue):
    conv = new_conversation(queue)
    for i in range(5):
        post(queue, conv, f"race-{i}")
    results, barrier = [], threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(queue.claim_next())

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    mine = [r for r in results if r is not None and r.conversation_id == conv]
    assert len(mine) == 1
