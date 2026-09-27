"""Áp dụng effect đã duyệt trên PostgreSQL (Spec 003 §4, P03.8, Spec 009 §5): EffectPort của harness.

Một transaction: effect → gate → task cho người nhận + notification + receipt + effect succeeded
+ outbox. Idempotent theo effect_key: gọi lại (resume, retry, crash sau commit) trả receipt đã
commit, không tạo task/notification thứ hai. Gate (binding/caller/recipient, Spec 005 §5) được
inject; thiếu gate thì không dựng được port.

DB giữ bảng/cột `effects.handoff_id` và giá trị status (S6); code/API gọi là effect_id.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import Connection, Engine, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import content_digest
from harness.runtime.types import EffectReceipt, EffectRequest
from persistence.audit import append_audit
from persistence.outbox import append_event
from persistence.notifications import next_notification_sequence
from persistence.schema import effects, notifications, receipts, runs, tasks


@dataclass(frozen=True)
class GateVerdict:
    passed: bool
    status: Literal["waiting_access", "failed"] = "waiting_access"
    reason: str = ""


@dataclass(frozen=True)
class EffectContext:
    org_id: str
    requester_id: str
    request: EffectRequest


EffectGates = Callable[[Connection, EffectContext], GateVerdict]

# Khóa nội dung effect trong `tasks.result_payload` (Spec 009 §5).
EFFECT_PAYLOAD_KEY = "effect_payload"


def effect_payload_of(result_payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Nội dung effect gắn với task; None với task không do effect tạo."""
    return (result_payload or {}).get(EFFECT_PAYLOAD_KEY)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class PgEffectPort:
    def __init__(self, engine: Engine, *, gates: EffectGates) -> None:
        self._engine = engine
        self._gates = gates

    def apply(self, request: EffectRequest) -> EffectReceipt:
        with self._engine.begin() as conn:
            run = conn.execute(
                select(runs.c.org_id, runs.c.initiator_id, runs.c.task_id).where(runs.c.run_id == request.run_id)
            ).one()
            org_id = run.org_id
            conn.execute(
                pg_insert(effects)
                .values(
                    effect_key=request.effect_key,
                    org_id=org_id,
                    handoff_id=_new_id("effect"),
                    effect_type=request.effect_type,
                    proposal_id=request.proposal_id,
                    proposal_revision=request.proposal_revision,
                    requester_id=run.initiator_id,
                    run_id=request.run_id,
                    payload_digest=content_digest(request.payload.model_dump(mode="json")),
                )
                # `effect_key` vừa là PK vừa nằm trong unique `(org_id, effect_key)`. Insert đồng thời có
                # thể va chạm qua bất kỳ arbiter nào; chỉ target PK thì conflict composite lọt ra thành
                # IntegrityError và một caller không nhận receipt. Không chỉ định target: mọi unique
                # conflict đi vào nhánh đọc effect đã commit bên dưới (Spec 017 mục 5).
                .on_conflict_do_nothing()
            )
            # Khóa effect: lần gọi đồng thời cùng effect_key chờ ở đây rồi đọc kết quả đã commit.
            effect = conn.execute(
                select(effects).where(effects.c.effect_key == request.effect_key).with_for_update()
            ).one()
            if effect.status == "succeeded":
                return self._receipt(conn, effect)

            verdict = self._gates(conn, EffectContext(org_id, run.initiator_id, request))
            append_audit(conn, org_id=org_id, actor_id=run.initiator_id,
                event="effect.intent", resource_type="effect", resource_id=effect.effect_key,
                decision="allow" if verdict.passed else "deny", run_id=request.run_id,
                reason_code=verdict.reason or ("allowed" if verdict.passed else verdict.status),
                payload_digest=effect.payload_digest)
            if not verdict.passed:
                self._set_status(conn, effect, verdict.status, failure_code=verdict.reason or verdict.status)
                return EffectReceipt(effect_key=effect.effect_key, effect_id=effect.handoff_id, status=verdict.status)

            task_id, notification_id = _new_id("task"), _new_id("ntf")
            payload = request.payload
            notification_seq = next_notification_sequence(conn, org_id, request.recipient_ref)
            conn.execute(
                insert(tasks).values(
                    task_id=task_id,
                    org_id=org_id,
                    requester_id=run.initiator_id,
                    assignee_ref=request.recipient_ref,
                    objective=payload.title,
                    # Liên kết task điều tra (P01.4); state của graph có thể thiếu vì task
                    # điều tra sinh sau khi run đã start.
                    source_task_id=request.source_task_id or run.task_id,
                    # Run đã tạo task (Spec 009 §10); task effect không có run nào trỏ tới.
                    source_run_id=request.run_id,
                    status="open",
                    result_payload={EFFECT_PAYLOAD_KEY: payload.model_dump(mode="json")},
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
                aggregate_type="effect",
                aggregate_id=effect.handoff_id,
                aggregate_version=version,
                event_type="effect.status_changed",
                payload={
                    "effect_id": effect.handoff_id,
                    "proposal_id": request.proposal_id,
                    "proposal_revision": request.proposal_revision,
                    "status": "succeeded",
                },
                audience={"user_ids": [run.initiator_id]},
                correlation_id=correlation,
            )
        return EffectReceipt(
            effect_key=request.effect_key, effect_id=effect.handoff_id, status="succeeded", task_ref=task_id
        )

    @staticmethod
    def _receipt(conn: Connection, effect) -> EffectReceipt:
        task_id = conn.execute(
            select(receipts.c.task_id).where(receipts.c.effect_key == effect.effect_key)
        ).scalar_one()
        return EffectReceipt(
            effect_key=effect.effect_key, effect_id=effect.handoff_id, status="succeeded", task_ref=task_id
        )

    @staticmethod
    def _set_status(conn: Connection, effect, status: str, failure_code: str | None = None) -> int:
        return conn.execute(
            update(effects)
            .where(effects.c.effect_key == effect.effect_key)
            .values(status=status, failure_code=failure_code, updated_at=func.now(), version=effects.c.version + 1)
            .returning(effects.c.version)
        ).scalar_one()
