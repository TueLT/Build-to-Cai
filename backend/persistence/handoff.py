"""CreateHRHandoff trên PostgreSQL (Spec 003 §4, P03.8): HandoffPort của harness.

Một transaction: effect → gate → task HR + notification + receipt + effect succeeded + outbox.
Idempotent theo effect_key: gọi lại (resume, retry, crash sau commit) trả receipt đã commit,
không tạo task/notification thứ hai. Gate (binding/caller/recipient, Spec 005 §5) được inject;
thiếu gate thì không dựng được port.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import Connection, Engine, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import content_digest
from harness.runtime.types import HandoffReceipt, HandoffRequest
from persistence.outbox import append_event
from persistence.schema import effects, notifications, receipts, runs, tasks


@dataclass(frozen=True)
class GateVerdict:
    passed: bool
    status: Literal["waiting_access", "failed"] = "waiting_access"
    reason: str = ""


@dataclass(frozen=True)
class HandoffContext:
    org_id: str
    requester_id: str
    request: HandoffRequest


HandoffGates = Callable[[Connection, HandoffContext], GateVerdict]


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class PgHandoffPort:
    def __init__(self, engine: Engine, *, gates: HandoffGates) -> None:
        self._engine = engine
        self._gates = gates

    def create_hr_handoff(self, request: HandoffRequest) -> HandoffReceipt:
        with self._engine.begin() as conn:
            run = conn.execute(
                select(runs.c.org_id, runs.c.initiator_id).where(runs.c.run_id == request.run_id)
            ).one()
            org_id = run.org_id
            conn.execute(
                pg_insert(effects)
                .values(
                    effect_key=request.effect_key,
                    org_id=org_id,
                    handoff_id=_new_id("handoff"),
                    proposal_id=request.proposal_id,
                    proposal_revision=request.proposal_revision,
                    requester_id=run.initiator_id,
                    run_id=request.run_id,
                    payload_digest=content_digest(request.payload.model_dump(mode="json")),
                )
                .on_conflict_do_nothing(index_elements=["effect_key"])
            )
            # Khóa effect: lần gọi đồng thời cùng effect_key chờ ở đây rồi đọc kết quả đã commit.
            effect = conn.execute(
                select(effects).where(effects.c.effect_key == request.effect_key).with_for_update()
            ).one()
            if effect.status == "succeeded":
                return self._receipt(conn, effect)

            verdict = self._gates(conn, HandoffContext(org_id, run.initiator_id, request))
            if not verdict.passed:
                self._set_status(conn, effect, verdict.status, failure_code=verdict.reason or verdict.status)
                return HandoffReceipt(effect_key=effect.effect_key, handoff_id=effect.handoff_id, status=verdict.status)

            task_id, notification_id = _new_id("task"), _new_id("ntf")
            payload = request.payload
            notification_seq = self._next_notification_seq(conn, org_id, request.recipient_ref)
            conn.execute(
                insert(tasks).values(
                    task_id=task_id,
                    org_id=org_id,
                    requester_id=run.initiator_id,
                    assignee_ref=request.recipient_ref,
                    objective=payload.title,
                    source_task_id=request.source_task_id,
                    status="open",
                    result_payload={"handoff_payload": payload.model_dump(mode="json")},
                )
            )
            conn.execute(
                insert(notifications).values(
                    notification_id=notification_id,
                    org_id=org_id,
                    recipient_id=request.recipient_ref,
                    sequence=notification_seq,
                    kind="task.assigned",
                    target_ref=task_id,
                    summary=payload.title,
                    source_effect_key=request.effect_key,
                )
            )
            conn.execute(
                insert(receipts).values(
                    effect_key=request.effect_key,
                    org_id=org_id,
                    proposal_id=request.proposal_id,
                    proposal_revision=request.proposal_revision,
                    task_id=task_id,
                    notification_id=notification_id,
                )
            )
            version = self._set_status(conn, effect, "succeeded")
            correlation = request.run_id
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="task",
                aggregate_id=task_id,
                aggregate_version=0,
                event_type="task.created",
                payload={"task_id": task_id},
                audience={"user_ids": [request.recipient_ref]},
                correlation_id=correlation,
            )
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="notification",
                aggregate_id=notification_id,
                event_type="notification.created",
                # notification dùng sequence thay aggregate_version trên wire (Spec 004 §5).
                payload={"notification_id": notification_id, "sequence": notification_seq},
                audience={"user_ids": [request.recipient_ref]},
                correlation_id=correlation,
            )
            append_event(
                conn,
                org_id=org_id,
                aggregate_type="handoff",
                aggregate_id=effect.handoff_id,
                aggregate_version=version,
                event_type="handoff.status_changed",
                payload={
                    "handoff_id": effect.handoff_id,
                    "proposal_id": request.proposal_id,
                    "proposal_revision": request.proposal_revision,
                    "status": "succeeded",
                },
                audience={"user_ids": [run.initiator_id]},
                correlation_id=correlation,
            )
        return HandoffReceipt(
            effect_key=request.effect_key, handoff_id=effect.handoff_id, status="succeeded", task_ref=task_id
        )

    @staticmethod
    def _receipt(conn: Connection, effect) -> HandoffReceipt:
        task_id = conn.execute(
            select(receipts.c.task_id).where(receipts.c.effect_key == effect.effect_key)
        ).scalar_one()
        return HandoffReceipt(
            effect_key=effect.effect_key, handoff_id=effect.handoff_id, status="succeeded", task_ref=task_id
        )

    @staticmethod
    def _set_status(conn: Connection, effect, status: str, failure_code: str | None = None) -> int:
        return conn.execute(
            update(effects)
            .where(effects.c.effect_key == effect.effect_key)
            .values(status=status, failure_code=failure_code, updated_at=func.now(), version=effects.c.version + 1)
            .returning(effects.c.version)
        ).scalar_one()

    @staticmethod
    def _next_notification_seq(conn: Connection, org_id: str, recipient_id: str) -> int:
        # Serialize theo recipient để sequence không trùng khi nhiều handoff cùng người nhận.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"ntf:{org_id}:{recipient_id}"})
        current = conn.execute(
            select(func.max(notifications.c.sequence)).where(
                notifications.c.org_id == org_id, notifications.c.recipient_id == recipient_id
            )
        ).scalar()
        return (current or 0) + 1
