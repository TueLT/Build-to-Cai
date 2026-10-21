import threading
import uuid

import pytest
from sqlalchemy import func, select, update

from persistence.queue import IdempotencyConflict, TurnQueue
from persistence.schema import outbox_events, turn_requests
from persistence.tenancy import in_current_scope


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
    # Trần 1 = hành vi một việc active mỗi requester (Spec 055 §4); Spec 062 §4 kiểm trần 3 ở test riêng.
    return OrgQueue(TurnQueue(engine, max_active=1), org)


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


def test_parallel_requests_up_to_cap_then_queue_with_task_numbers(engine, org):
    """Spec 062 §4 (AC 6): một requester chạy tới 3 việc song song trong một hội thoại; việc thứ 4 xếp hàng; requester
    khác không bị ảnh hưởng. Mỗi request gốc có số việc #n tăng dần; hỏi tiếp việc của agent con không có số."""
    queue = OrgQueue(TurnQueue(engine, max_active=3), org)
    conv = new_conversation(queue)
    mine = [post(queue, conv, f"m{index}") for index in range(4)]
    other = queue.enqueue(org_id=org, conversation_id=conv, requester_id="user-khac", idempotency_key="o1",
                          payload_digest="d-o1", text_body="việc khác", target_agent_id="agent-1",
                          correlation_id="c-o1")
    follow = queue.enqueue(org_id=org, conversation_id=conv, requester_id="user-khac", idempotency_key="o2",
                           payload_digest="d-o2", text_body="hỏi tiếp", target_agent_id="agent-1",
                           correlation_id="c-o2", follow_up_assignment_id="asg-fixture")
    claimed = []
    while (item := queue.claim_next()) is not None:
        claimed.append(item.request_id)
    assert set(claimed) == {*(item.request_id for item in mine[:3]), other.request_id, follow.request_id}
    with engine.connect() as conn:
        rows = {row.request_id: row for row in conn.execute(select(turn_requests).where(turn_requests.c.org_id == org))}
    assert rows[mine[3].request_id].status == "queued"
    assert [rows[item.request_id].task_number for item in mine] == [1, 2, 3, 4]
    assert rows[other.request_id].task_number == 5 and rows[follow.request_id].task_number is None
    # Một việc kết thúc → việc thứ 4 lên active.
    first = rows[mine[0].request_id]
    assert queue.finish(org_id=org, request_id=first.request_id, expected_version=first.version)
    assert queue.claim_next().request_id == mine[3].request_id
    close_org(engine, org)


def test_parallel_claims_never_exceed_cap(engine, org):
    """Spec 062 §4: nhiều worker claim cùng lúc vẫn không vượt trần (khóa advisory theo requester)."""
    queue = OrgQueue(TurnQueue(engine, max_active=2), org)
    conv = new_conversation(queue)
    for index in range(6):
        post(queue, conv, f"p{index}")
    barrier = threading.Barrier(6)
    results: list[object] = []

    def worker():
        barrier.wait()
        results.append(queue.claim_next())

    threads = [threading.Thread(target=in_current_scope(worker)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    def active_count() -> int:
        with engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(turn_requests).where(
                turn_requests.c.org_id == org, turn_requests.c.status == "active")).scalar_one()

    # Trần không bao giờ bị vượt dưới tranh chấp. Số claim thắng trong lượt tranh chấp phụ thuộc thời điểm (worker gặp
    # request đầu hàng đang bị khóa bởi claim khác thì trả None và thử lại ở nhịp sau, SKIP LOCKED), nên lấp đầy bằng
    # các lượt claim tiếp theo như vòng worker rồi kiểm đúng bằng trần.
    claimed = [item for item in results if item is not None]
    assert active_count() == len(claimed) <= 2
    while (item := queue.claim_next()) is not None:
        claimed.append(item)
    assert active_count() == 2 and len(claimed) == 2
    close_org(engine, org)


def close_org(engine, org):
    """Không để nhiều request active của một requester trong DB test: migration test hạ xuống dưới 0058 dựng lại unique
    index một-request-active."""
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == org,
                                                 turn_requests.c.status.in_(["active", "queued"]))
                     .values(status="cancelled", lease_expires_at=None))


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

    threads = [threading.Thread(target=in_current_scope(worker)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    mine = [r for r in results if r is not None and r.conversation_id == conv]
    assert len(mine) == 1
