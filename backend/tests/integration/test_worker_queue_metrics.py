"""Metric hàng đợi cho autoscaling worker (Spec 104 §6): `ClaimableRequests` khớp điều kiện claim của `TurnQueue`."""

import uuid
from datetime import timedelta

from sqlalchemy import func, update

from observability.worker_vitals import queue_metrics
from persistence.queue import TurnQueue
from persistence.schema import turn_requests


def _post(queue, org, conversation, requester, key):
    return queue.enqueue(org_id=org, conversation_id=conversation, requester_id=requester, idempotency_key=key,
                         payload_digest=f"digest-{key}", text_body="việc", target_agent_id="agent-1",
                         correlation_id=f"corr-{key}")


def test_claimable_counts_only_requests_a_free_worker_could_claim_now(engine):
    org = f"org-qm-{uuid.uuid4().hex[:8]}"
    queue = TurnQueue(engine, max_active=1)
    conv = queue.create_conversation(org_id=org, created_by="user-a", target_agent_id="agent-1")
    # user-a: a1 chạy (claim theo created_seq), a2 chờ trần active của user-a -> không claim được.
    _post(queue, org, conv, "user-a", "a1")
    _post(queue, org, conv, "user-a", "a2")
    assert queue.claim_next(org_id=org) is not None
    # user-b: hai request chờ, chỉ request đầu hàng claim được.
    _post(queue, org, conv, "user-b", "b1")
    _post(queue, org, conv, "user-b", "b2")
    # user-c: request hẹn thử lại sau -> chưa tính là chờ.
    retry = _post(queue, org, conv, "user-c", "c1")
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == retry.request_id)
                     .values(next_attempt_at=func.now() + timedelta(minutes=5)))
        values = queue_metrics(conn, org_id=org, max_active=1)
    assert values["ActiveRequests"] == 1.0
    assert values["QueuedRequests"] == 3.0
    assert values["ClaimableRequests"] == 1.0
    assert values["OldestQueuedRequestAgeSeconds"] >= 0.0
    with engine.connect() as conn:
        wider = queue_metrics(conn, org_id=org, max_active=2)
    assert wider["ClaimableRequests"] == 2.0
