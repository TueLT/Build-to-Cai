"""Turn request queue FIFO bền theo conversation (Spec 003 §1, ADR 004 D04, ADR 005).

- Mỗi conversation tối đa một request `active`: claim chọn request đầu hàng bằng
  `FOR UPDATE SKIP LOCKED`, partial unique index là chốt chặn cuối ở DB.
- Intake idempotent theo (org, requester, operation, Idempotency-Key); cùng key khác digest là conflict.
- Hủy chỉ áp dụng request `queued` và serialize với claim qua row lock.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from persistence.outbox import append_event
from persistence.schema import conversations, idempotency_keys, messages, turn_requests

ENQUEUE_OPERATION = "conversation.message.post"


class IdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


class ConversationNotFound(LookupError):
    pass


@dataclass(frozen=True)
class EnqueueResult:
    request_id: str
    message_id: str
    conversation_id: str
    replayed: bool


@dataclass(frozen=True)
class ClaimedRequest:
    request_id: str
    org_id: str
    conversation_id: str
    requester_id: str
    message_id: str
    target_agent_id: str
    version: int


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class TurnQueue:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create_conversation(self, *, org_id: str, created_by: str, target_agent_id: str) -> str:
        conversation_id = _new_id("conv")
        with self._engine.begin() as conn:
            conn.execute(
                insert(conversations).values(
                    conversation_id=conversation_id,
                    org_id=org_id,
                    created_by=created_by,
                    target_agent_id=target_agent_id,
                )
            )
        return conversation_id

    def enqueue(
        self,
        *,
        org_id: str,
        conversation_id: str,
        requester_id: str,
        idempotency_key: str,
        payload_digest: str,
        text_body: str,
        target_agent_id: str,
        correlation_id: str,
    ) -> EnqueueResult:
        """Lưu message + request queued + idempotency key + outbox trong một transaction."""
        with self._engine.begin() as conn:
            # Khóa conversation trước khi kiểm key để hai request trùng key đồng thời không cùng lọt qua.
            locked = conn.execute(
                select(conversations.c.conversation_id)
                .where(conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)
                .with_for_update()
            ).one_or_none()
            if locked is None:
                raise ConversationNotFound(conversation_id)
            replay = self._replay(conn, org_id, requester_id, idempotency_key, payload_digest)
            if replay is not None:
                return replay
            message_seq = self._next(conn, messages.c.sequence, messages.c.conversation_id, conversation_id)
            enqueue_seq = self._next(
                conn, turn_requests.c.enqueue_sequence, turn_requests.c.conversation_id, conversation_id
            )
            message_id, request_id = _new_id("msg"), _new_id("req")
            conn.execute(
                insert(messages).values(
                    message_id=message_id,
                    org_id=org_id,
                    conversation_id=conversation_id,
                    sequence=message_seq,
                    author_ref=requester_id,
                    request_id=request_id,
                    text=text_body,
                )
            )
            conn.execute(
                insert(turn_requests).values(
                    request_id=request_id,
                    org_id=org_id,
                    conversation_id=conversation_id,
                    requester_id=requester_id,
                    enqueue_sequence=enqueue_seq,
                    message_id=message_id,
                    target_agent_id=target_agent_id,
                )
            )
            result = EnqueueResult(request_id, message_id, conversation_id, replayed=False)
            conn.execute(
                insert(idempotency_keys).values(
                    org_id=org_id,
                    requester_id=requester_id,
                    operation=ENQUEUE_OPERATION,
                    idempotency_key=idempotency_key,
                    payload_digest=payload_digest,
                    result_ref={"request_id": request_id, "message_id": message_id, "conversation_id": conversation_id},
                )
            )
            audience = {"conversation_id": conversation_id}
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="message",
                aggregate_id=message_id,
                event_type="message.created",
                payload={"conversation_id": conversation_id, "message_id": message_id, "sequence": message_seq},
                audience=audience,
                correlation_id=correlation_id,
            )
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="request",
                aggregate_id=request_id,
                aggregate_version=0,
                event_type="request.status_changed",
                payload={"request_id": request_id, "conversation_id": conversation_id, "status": "queued"},
                audience=audience,
                correlation_id=correlation_id,
            )
        return result

    def claim_next(self, *, org_id: str | None = None) -> ClaimedRequest | None:
        """Claim request đầu hàng của một conversation không có request active; lọc org nếu có."""
        claim_sql = text(
            """
            SELECT r.request_id FROM turn_requests r
            WHERE r.status = 'queued'
              AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
              AND NOT EXISTS (
                  SELECT 1 FROM turn_requests a
                  WHERE a.org_id = r.org_id AND a.conversation_id = r.conversation_id AND a.status = 'active')
              AND r.enqueue_sequence = (
                  SELECT min(q.enqueue_sequence) FROM turn_requests q
                  WHERE q.org_id = r.org_id AND q.conversation_id = r.conversation_id AND q.status = 'queued')
            ORDER BY r.created_at, r.request_id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
            """
        )
        try:
            with self._engine.begin() as conn:
                picked = conn.execute(claim_sql, {"org_id": org_id}).scalar_one_or_none()
                if picked is None:
                    return None
                row = conn.execute(
                    update(turn_requests)
                    .where(turn_requests.c.request_id == picked, turn_requests.c.status == "queued")
                    .values(
                        status="active",
                        claimed_at=func.now(),
                        updated_at=func.now(),
                        version=turn_requests.c.version + 1,
                    )
                    .returning(turn_requests)
                ).one()
                append_event(
                    conn,
                    org_id=row.org_id,
                    aggregate_type="request",
                    aggregate_id=row.request_id,
                    aggregate_version=row.version,
                    event_type="request.status_changed",
                    payload={"request_id": row.request_id, "conversation_id": row.conversation_id, "status": "active"},
                    audience={"conversation_id": row.conversation_id},
                    correlation_id=row.request_id,
                )
        except IntegrityError:
            # Partial unique index chặn request active thứ hai trong cùng conversation.
            return None
        return ClaimedRequest(
            request_id=row.request_id,
            org_id=row.org_id,
            conversation_id=row.conversation_id,
            requester_id=row.requester_id,
            message_id=row.message_id,
            target_agent_id=row.target_agent_id,
            version=row.version,
        )

    def attach_run(self, request_id: str, run_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id).values(run_id=run_id))

    def cancel(self, *, org_id: str, request_id: str, expected_version: int) -> bool:
        """Chỉ hủy request còn queued và đúng version; False nếu đã bị claim/đổi version."""
        return self._transition(org_id, request_id, expected_version, frm="queued", to="cancelled")

    def finish(self, *, org_id: str, request_id: str, expected_version: int) -> bool:
        """Run terminal giải phóng slot để claim request kế tiếp."""
        return self._transition(org_id, request_id, expected_version, frm="active", to="finished")

    def _transition(self, org_id: str, request_id: str, expected_version: int, *, frm: str, to: str) -> bool:
        with self._engine.begin() as conn:
            row = conn.execute(
                update(turn_requests)
                .where(
                    turn_requests.c.org_id == org_id,
                    turn_requests.c.request_id == request_id,
                    turn_requests.c.status == frm,
                    turn_requests.c.version == expected_version,
                )
                .values(status=to, updated_at=func.now(), version=turn_requests.c.version + 1)
                .returning(turn_requests.c.conversation_id, turn_requests.c.version)
            ).one_or_none()
            if row is None:
                return False
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="request",
                aggregate_id=request_id,
                aggregate_version=row.version,
                event_type="request.status_changed",
                payload={"request_id": request_id, "conversation_id": row.conversation_id, "status": to},
                audience={"conversation_id": row.conversation_id},
                correlation_id=request_id,
            )
        return True

    @staticmethod
    def _next(conn: Connection, column, scope_column, conversation_id: str) -> int:
        current = conn.execute(select(func.max(column)).where(scope_column == conversation_id)).scalar()
        return (current or 0) + 1

    @staticmethod
    def _replay(
        conn: Connection, org_id: str, requester_id: str, key: str, payload_digest: str
    ) -> EnqueueResult | None:
        row = conn.execute(
            select(idempotency_keys).where(
                idempotency_keys.c.org_id == org_id,
                idempotency_keys.c.requester_id == requester_id,
                idempotency_keys.c.operation == ENQUEUE_OPERATION,
                idempotency_keys.c.idempotency_key == key,
            )
        ).one_or_none()
        if row is None:
            return None
        if row.payload_digest != payload_digest:
            raise IdempotencyConflict(key)
        ref = row.result_ref
        return EnqueueResult(ref["request_id"], ref["message_id"], ref["conversation_id"], replayed=True)
