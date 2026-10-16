"""Lưu human reply cho một input wait của run (Spec 003 §1, §5; Spec 004 §2).

- Reply KHÔNG đi qua queue FIFO: nó phục vụ run đang chờ, không phải request mới
  (Spec 003 §1: "Human reply có wait/run ref ... đi thẳng vào run đang chờ").
- Reply được ghi bền TRƯỚC khi run được đánh thức (Spec 003 §5: decision/reply trước wakeup).
  Module này chỉ ghi; resume run là việc của worker, API không chạy execution.
- Một wait chỉ nhận đúng một reply: unique (org_id, run_id, wait_id, wait_revision).
- Intake idempotent theo (org, requester, operation, Idempotency-Key) như POST messages:
  cùng key + payload trả lại receipt cũ, khác payload là conflict.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, func, insert, select
from sqlalchemy.exc import IntegrityError

from persistence.outbox import append_event
from persistence.schema import conversations, idempotency_keys, messages, run_replies, runs

REPLY_OPERATION = "run.reply"


class WaitAlreadyAnswered(Exception):
    """Wait này đã có reply bền (HTTP 409)."""


class ReplyIdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


@dataclass(frozen=True)
class ReplyResult:
    reply_id: str
    message_id: str
    replayed: bool


class RunReplyStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(
        self,
        *,
        org_id: str,
        run_id: str,
        conversation_id: str,
        actor_id: str,
        wait_id: str,
        wait_revision: int,
        text_body: str,
        idempotency_key: str,
        payload_digest: str,
        correlation_id: str,
        judgment: dict | None = None,
        attachment_refs: list[str] | None = None,
        choice_answers: list[dict] | None = None,
    ) -> ReplyResult:
        """Ghi message + reply + outbox trong một transaction.

        `judgment` (Spec 019): phân xử có cấu trúc cho wait phân xử tranh luận; NULL với reply thường.
        `attachment_refs` (Spec 026): file của chính hội thoại đính kèm reply (service đã kiểm).
        `choice_answers` (Spec 086): lựa chọn trên thẻ trắc nghiệm (service đã kiểm); NULL với reply bằng chữ.
        """
        try:
            with self._engine.begin() as conn:
                # Cùng lock order với RunStore: run → conversation. Chặn reply trễ trong transaction.
                run = conn.execute(select(runs).where(runs.c.org_id == org_id, runs.c.run_id == run_id)
                                   .with_for_update()).one()
                conn.execute(select(conversations.c.conversation_id).where(
                    conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id,
                ).with_for_update()).one()
                replay = self._replay(conn, org_id, actor_id, idempotency_key, payload_digest)
                if replay is not None:
                    return replay
                if run.status != "waiting_human" or run.wait_reason not in {"input", "access"} or (
                    run.wait_id, run.wait_revision
                ) != (wait_id, wait_revision):
                    raise WaitAlreadyAnswered("run không còn chờ reply này")
                sequence = self._next_sequence(conn, conversation_id)
                message_id, reply_id = f"msg_{uuid.uuid4().hex}", f"rpl_{uuid.uuid4().hex}"
                conn.execute(
                    insert(messages).values(
                        message_id=message_id,
                        org_id=org_id,
                        conversation_id=conversation_id,
                        sequence=sequence,
                        author_ref=actor_id,
                        run_id=run_id,
                        text=text_body,
                        attachment_refs=list(attachment_refs or []),
                    )
                )
                conn.execute(
                    insert(run_replies).values(
                        reply_id=reply_id,
                        org_id=org_id,
                        run_id=run_id,
                        wait_id=wait_id,
                        wait_revision=wait_revision,
                        actor_id=actor_id,
                        message_id=message_id,
                        judgment=judgment,
                        choice_answers=choice_answers,
                    )
                )
                conn.execute(
                    insert(idempotency_keys).values(
                        org_id=org_id,
                        requester_id=actor_id,
                        operation=REPLY_OPERATION,
                        idempotency_key=idempotency_key,
                        payload_digest=payload_digest,
                        result_ref={"reply_id": reply_id, "message_id": message_id},
                    )
                )
                append_event(
                    conn,
                    org_id=org_id,
                    aggregate_type="message",
                    aggregate_id=message_id,
                    event_type="message.created",
                    payload={
                        "conversation_id": conversation_id,
                        "message_id": message_id,
                        "sequence": sequence,
                    },
                    audience={"conversation_id": conversation_id},
                    correlation_id=correlation_id,
                )
        except IntegrityError as exc:
            # Unique (org, run, wait) là chốt chặn cuối khi hai reply cùng wait chạy song song.
            raise WaitAlreadyAnswered(f"{run_id}:{wait_id}:r{wait_revision}") from exc
        return ReplyResult(reply_id, message_id, replayed=False)

    def replay(self, org_id: str, actor_id: str, key: str, payload_digest: str) -> ReplyResult | None:
        """Caller phải authorize trước; receipt accepted vẫn replay được sau resume."""
        with self._engine.connect() as conn:
            return self._replay(conn, org_id, actor_id, key, payload_digest)

    def existing_reply(self, org_id: str, run_id: str, wait_id: str, wait_revision: int) -> bool:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(run_replies.c.reply_id).where(
                    run_replies.c.org_id == org_id,
                    run_replies.c.run_id == run_id,
                    run_replies.c.wait_id == wait_id,
                    run_replies.c.wait_revision == wait_revision,
                )
            ).first()
        return row is not None

    @staticmethod
    def _next_sequence(conn: Connection, conversation_id: str) -> int:
        current = conn.execute(
            select(func.max(messages.c.sequence)).where(messages.c.conversation_id == conversation_id)
        ).scalar()
        return (current or 0) + 1

    @staticmethod
    def _replay(
        conn: Connection, org_id: str, actor_id: str, key: str, payload_digest: str
    ) -> ReplyResult | None:
        row = conn.execute(
            select(idempotency_keys).where(
                idempotency_keys.c.org_id == org_id,
                idempotency_keys.c.requester_id == actor_id,
                idempotency_keys.c.operation == REPLY_OPERATION,
                idempotency_keys.c.idempotency_key == key,
            )
        ).one_or_none()
        if row is None:
            return None
        if row.payload_digest != payload_digest:
            raise ReplyIdempotencyConflict(key)
        ref = row.result_ref
        return ReplyResult(ref["reply_id"], ref["message_id"], replayed=True)
