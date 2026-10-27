"""Áp dụng effect đã duyệt trên PostgreSQL (Spec 003 §4, P03.8, Spec 009 §5): EffectPort của harness.

Effect task — một transaction: effect → gate → task cho người nhận + notification + receipt + effect succeeded
+ outbox. Idempotent theo effect_key: gọi lại (resume, retry, crash sau commit) trả receipt đã
commit, không tạo task/notification thứ hai. Gate (binding/caller/recipient, Spec 005 §5) được
inject; thiếu gate thì không dựng được port.

Effect `kind: tool` (Spec 022 §2) gọi tool MCP ghi ra ngoài nên không nằm trong một transaction:

1. Transaction 1: effect → gate (binding: proposal đã duyệt, đúng revision/digest, chưa hết hạn; quyền nguồn được
   trích) → `executing` + audit `effect.intent` + event, commit **trước** khi gọi.
2. Gọi tool qua gate `tool.execute` (`tool_calls`, `McpToolGateway.call_write_tool`: quyền requester ∩ agent ∩ scope,
   trần `allow_write`, drift, egress, audit `tool_call`, `effect_key` làm idempotency key trong `_meta`).
3. Transaction 2: kết quả → `succeeded` + receipt (`tool_id`, `call_id`, status, digest kết quả) | `failed` (lỗi có
   cấu trúc trước khi gửi hoặc server báo lỗi; drift → `tool_drift`) | `waiting_access` (quyền bị từ chối, chưa gửi)
   | `unconfirmed` (đã gửi mà không có kết quả: timeout, mất kết nối…). Audit `effect.result`.

Gọi lại `apply` cho cùng `effect_key` **không bao giờ gọi tool lần hai**: `succeeded` → receipt đã commit;
`failed` → thất bại cũ; `executing` (crash giữa bước 1 và 3) hoặc `unconfirmed` → `unconfirmed`
(`effect_outcome_unconfirmed`, Spec 017), cần con người đối soát. Chỉ `pending`/`waiting_access` (chưa gửi) mới chạy.
Worker resume run bị gián đoạn từ checkpoint (C-1) nên crash giữa bước 1 và 3 đi đúng đường này; run bị đóng mà không
resume thì `mark_interrupted_effects` đổi `executing` thành `unconfirmed`.

DB giữ bảng/cột `effects.handoff_id` và giá trị status (S6); code/API gọi là effect_id.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sqlalchemy import Connection, Engine, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import content_digest
from harness.runtime.types import EffectReceipt, EffectRequest, ToolCallResult
from persistence.audit import append_audit
from persistence.lease_fence import check_in
from persistence.outbox import append_event
from persistence.notifications import next_notification_sequence
from persistence.schema import effects, notifications, proposals, receipts, runs, tasks
from template.effects import pinned_effect
from template.model import Template

logger = logging.getLogger("cai.effects")

# Mã lỗi khi lời gọi tool ghi đã gửi mà không rõ kết quả (Spec 017 mục 2, Spec 022 §2).
EFFECT_OUTCOME_UNCONFIRMED = "effect_outcome_unconfirmed"
REPLAY_NOTE = ("Tool đã chạy trước đó cho effect này (receipt đã ghi); không gọi lại nên nội dung kết quả không có "
               "trong lần đọc lại này.")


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


@dataclass(frozen=True)
class ToolEffectCall:
    """Một lời gọi tool ghi của effect `kind: tool` đã qua gate binding (Spec 022)."""

    template: Template
    run_id: str
    agent_id: str
    scope_ref: str
    tool_id: str
    args: dict[str, Any]
    effect_key: str
    # Spec 175 §3.5: chế độ tài khoản lúc đề xuất (`proposals.account_mode`); None = không kiểm.
    account_mode: str | None = None


class ToolCallOutcome(Protocol):
    """Kết quả gate tool (`integrations.mcp_gateway.GateOutcome`)."""

    result: ToolCallResult
    dispatched: bool
    drift: str | None

    @property
    def unconfirmed(self) -> bool: ...


ToolEffectCaller = Callable[[ToolEffectCall], ToolCallOutcome]

# Khóa nội dung effect trong `tasks.result_payload` (Spec 009 §5).
EFFECT_PAYLOAD_KEY = "effect_payload"


def effect_payload_of(result_payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Nội dung effect gắn với task; None với task không do effect tạo."""
    return (result_payload or {}).get(EFFECT_PAYLOAD_KEY)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class PgEffectPort:
    """`tool_calls`: gọi tool ghi cho effect `kind: tool`; None → effect tool thất bại `tool_effect_not_available`."""

    def __init__(self, engine: Engine, *, gates: EffectGates, tool_calls: ToolEffectCaller | None = None) -> None:
        self._engine = engine
        self._gates = gates
        self._tool_calls = tool_calls

    def apply(self, request: EffectRequest) -> EffectReceipt:
        with self._engine.begin() as conn:
            # Spec 044: worker đã mất lease không ghi `executing`/tạo task (không gọi ra ngoài). Transaction 2 của effect
            # tool không fence: lời gọi đã gửi là sự thật cần ghi để đối soát.
            check_in(conn)
            run = conn.execute(
                select(runs.c.org_id, runs.c.initiator_id, runs.c.task_id, runs.c.agent_id,
                       runs.c.execution_scope_ref).where(runs.c.run_id == request.run_id)
            ).one()
            conn.execute(
                pg_insert(effects)
                .values(
                    effect_key=request.effect_key,
                    org_id=run.org_id,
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
            pinned = pinned_effect(conn, request.run_id, request.effect_type)
            if pinned is None or pinned[1].kind != "tool":
                # Spec 085: cờ đánh thức đọc từ effect đã pin của run đề xuất.
                wake = pinned is not None and pinned[1].wake_agent_on_result
                return self._apply_task(conn, run, effect, request, wake=wake)
            template, definition = pinned
            prepared = self._prepare_tool(conn, run, effect, request)
            if prepared is not None:
                return prepared
        # Transaction 1 đã commit `executing`: gọi tool rồi ghi kết quả ở transaction 2.
        return self._call_tool(run, request, template, definition.tool or "")

    # --- Effect task (Spec 009 §5) ---

    def _apply_task(self, conn: Connection, run, effect, request: EffectRequest, *,
                    wake: bool = False) -> EffectReceipt:
        org_id = run.org_id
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
                # Spec 085: kết quả của người nhận mở lượt mới cho agent (bước worker `task_result_turns`).
                wake_state="pending" if wake else None,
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
        self._status_event(conn, run, effect, request, "succeeded", version)
        return EffectReceipt(
            effect_key=request.effect_key, effect_id=effect.handoff_id, status="succeeded", task_ref=task_id
        )

    # --- Effect tool (Spec 022) ---

    def _prepare_tool(self, conn: Connection, run, effect, request: EffectRequest) -> EffectReceipt | None:
        """Transaction 1: None = đã ghi `executing`, được gọi tool; ngược lại là receipt cuối (không gọi)."""
        if effect.status in {"executing", "unconfirmed"}:
            # Đã gửi (hoặc có thể đã gửi) lời gọi: không bao giờ gọi lại; con người đối soát.
            if effect.status == "executing":
                self._finish(conn, run, effect, request, "unconfirmed", EFFECT_OUTCOME_UNCONFIRMED)
            return self._unconfirmed(effect)
        if effect.status == "failed":
            return self._failed(effect, effect.failure_code)
        if self._tool_calls is None:
            self._finish(conn, run, effect, request, "failed", "tool_effect_not_available")
            return self._failed(effect, "tool_effect_not_available")
        verdict = self._gates(conn, EffectContext(run.org_id, run.initiator_id, request))
        append_audit(conn, org_id=run.org_id, actor_id=run.initiator_id, event="effect.intent",
                     resource_type="effect", resource_id=effect.effect_key,
                     decision="allow" if verdict.passed else "deny", run_id=request.run_id,
                     reason_code=verdict.reason or ("allowed" if verdict.passed else verdict.status),
                     payload_digest=effect.payload_digest)
        if not verdict.passed:
            code = verdict.reason or verdict.status
            self._set_status(conn, effect, verdict.status, failure_code=code)
            return EffectReceipt(effect_key=effect.effect_key, effect_id=effect.handoff_id, status=verdict.status,
                                 failure_code=code)
        version = self._set_status(conn, effect, "executing")
        self._status_event(conn, run, effect, request, "executing", version)
        return None

    def _call_tool(self, run, request: EffectRequest, template: Template, tool_id: str) -> EffectReceipt:
        """Gọi tool đúng một lần (ngoài transaction), rồi transaction 2 ghi kết quả."""
        with self._engine.connect() as conn:
            mode = conn.execute(select(proposals.c.account_mode).where(
                proposals.c.org_id == run.org_id, proposals.c.proposal_id == request.proposal_id,
                proposals.c.revision == request.proposal_revision)).scalar_one_or_none()
        call = ToolEffectCall(template=template, run_id=request.run_id, agent_id=run.agent_id,
                              scope_ref=run.execution_scope_ref, tool_id=tool_id,
                              args=dict(request.payload.fields), effect_key=request.effect_key, account_mode=mode)
        outcome: ToolCallOutcome | None
        try:
            outcome = self._tool_calls(call)
        except Exception:  # noqa: BLE001 — không biết lời gọi đã gửi hay chưa: kết quả không rõ
            logger.exception("effect %s: lỗi khi gọi tool ghi; kết quả không rõ", request.effect_key)
            outcome = None
        with self._engine.begin() as conn:
            current = conn.execute(
                select(effects).where(effects.c.effect_key == request.effect_key).with_for_update()
            ).one()
            if current.status == "succeeded":
                return self._receipt(conn, current)
            if current.status not in {"executing", "unconfirmed"}:
                return EffectReceipt(effect_key=current.effect_key, effect_id=current.handoff_id,
                                     status=current.status, failure_code=current.failure_code)
            if outcome is None or outcome.unconfirmed:
                self._finish(conn, run, current, request, "unconfirmed", EFFECT_OUTCOME_UNCONFIRMED,
                             result=outcome.result if outcome is not None else None)
                return self._unconfirmed(current)
            result = outcome.result
            if outcome.drift is not None:
                self._finish(conn, run, current, request, "failed", "tool_drift", result=result)
                return self._failed(current, "tool_drift")
            if result.status == "denied":
                # Quyền bị thu hồi sau khi duyệt: chưa gửi gì; run chờ quyền rồi thử lại (duyệt không cấp quyền).
                self._finish(conn, run, current, request, "waiting_access", "tool_access_missing", result=result)
                return EffectReceipt(effect_key=current.effect_key, effect_id=current.handoff_id,
                                     status="waiting_access", failure_code="tool_access_missing")
            if result.status == "ok":
                conn.execute(insert(receipts).values(
                    effect_key=current.effect_key, org_id=run.org_id, proposal_id=request.proposal_id,
                    proposal_revision=request.proposal_revision, tool_id=result.tool_id, call_id=result.call_id,
                    result_status=result.status, result_digest=content_digest(result.model_dump(mode="json")),
                ))
                self._finish(conn, run, current, request, "succeeded", None, result=result)
                return EffectReceipt(effect_key=current.effect_key, effect_id=current.handoff_id,
                                     status="succeeded", tool_result=result)
            # Lỗi có cấu trúc: trước khi gửi (args, trần ghi, egress, credential…) hoặc server trả lỗi (`tool_error`).
            code = result.error.code if result.error is not None else "tool_error"
            self._finish(conn, run, current, request, "failed", code, result=result)
            return EffectReceipt(effect_key=current.effect_key, effect_id=current.handoff_id, status="failed",
                                 failure_code=code, tool_result=result)

    def _finish(self, conn: Connection, run, effect, request: EffectRequest, status: str, failure_code: str | None,
                *, result: ToolCallResult | None = None) -> None:
        version = self._set_status(conn, effect, status, failure_code=failure_code)
        append_audit(conn, org_id=run.org_id, actor_id=run.initiator_id, event="effect.result",
                     resource_type="effect", resource_id=effect.effect_key,
                     decision="allow" if status == "succeeded" else "deny", run_id=request.run_id,
                     agent_id=run.agent_id, reason_code=failure_code or status, payload_digest=effect.payload_digest,
                     call_id=result.call_id if result is not None else None, connector="mcp")
        self._status_event(conn, run, effect, request, status, version)

    @staticmethod
    def _status_event(conn: Connection, run, effect, request: EffectRequest, status: str, version: int) -> None:
        append_event(
            conn,
            org_id=run.org_id,
            aggregate_type="effect",
            aggregate_id=effect.handoff_id,
            aggregate_version=version,
            event_type="effect.status_changed",
            payload={
                "effect_id": effect.handoff_id,
                "proposal_id": request.proposal_id,
                "proposal_revision": request.proposal_revision,
                "status": status,
            },
            audience={"user_ids": [run.initiator_id]},
            correlation_id=request.run_id,
        )

    @staticmethod
    def _unconfirmed(effect) -> EffectReceipt:
        return EffectReceipt(effect_key=effect.effect_key, effect_id=effect.handoff_id, status="unconfirmed",
                             failure_code=EFFECT_OUTCOME_UNCONFIRMED)

    @staticmethod
    def _failed(effect, code: str | None) -> EffectReceipt:
        return EffectReceipt(effect_key=effect.effect_key, effect_id=effect.handoff_id, status="failed",
                             failure_code=code)

    @staticmethod
    def _receipt(conn: Connection, effect) -> EffectReceipt:
        row = conn.execute(select(receipts).where(receipts.c.effect_key == effect.effect_key)).one()
        if row.task_id is None:
            # Effect tool: receipt chỉ giữ digest; không gọi lại tool để lấy nội dung.
            return EffectReceipt(
                effect_key=effect.effect_key, effect_id=effect.handoff_id, status="succeeded",
                tool_result=ToolCallResult(tool_id=row.tool_id, call_id=row.call_id, status="ok",
                                           limitations=[REPLAY_NOTE]))
        return EffectReceipt(
            effect_key=effect.effect_key, effect_id=effect.handoff_id, status="succeeded", task_ref=row.task_id
        )

    @staticmethod
    def _set_status(conn: Connection, effect, status: str, failure_code: str | None = None) -> int:
        return conn.execute(
            update(effects)
            .where(effects.c.effect_key == effect.effect_key)
            .values(status=status, failure_code=failure_code, updated_at=func.now(), version=effects.c.version + 1)
            .returning(effects.c.version)
        ).scalar_one()


def mark_interrupted_effects(conn: Connection, run_ids: list[str]) -> list[str]:
    """Effect tool còn `executing` của run bị đóng mà không resume (dead letter, proposal hết hạn, graph ngừng dùng, hủy
    request) → `unconfirmed` (`effect_outcome_unconfirmed`, Spec 017) + audit `effect.result` + event, trong
    transaction của caller. Lời gọi có thể đã gửi nên không bao giờ gọi lại; con người đối soát như mọi effect
    `unconfirmed` (C-1, audit 01/10/2026). Run được resume thì không cần hàm này: chạy lại `apply_effect` cùng
    `effect_key` tự đổi `executing` thành `unconfirmed` (`PgEffectPort._prepare_tool`). Trả effect_key đã đổi.
    """
    if not run_ids:
        return []
    rows = conn.execute(
        select(effects, runs.c.initiator_id, runs.c.agent_id)
        .join(runs, runs.c.run_id == effects.c.run_id)
        .where(effects.c.run_id.in_(run_ids), effects.c.status == "executing")
        .with_for_update(of=effects)
    ).all()
    for effect in rows:
        version = PgEffectPort._set_status(conn, effect, "unconfirmed", failure_code=EFFECT_OUTCOME_UNCONFIRMED)
        append_audit(conn, org_id=effect.org_id, actor_id=effect.initiator_id, event="effect.result",
                     resource_type="effect", resource_id=effect.effect_key, decision="deny", run_id=effect.run_id,
                     agent_id=effect.agent_id, reason_code=EFFECT_OUTCOME_UNCONFIRMED,
                     payload_digest=effect.payload_digest, connector="mcp")
        request = EffectRequest.model_construct(run_id=effect.run_id, proposal_id=effect.proposal_id,
                                                proposal_revision=effect.proposal_revision)
        PgEffectPort._status_event(conn, effect, effect, request, "unconfirmed", version)
        logger.warning("effect %s của run %s đóng khi đang executing: unconfirmed, cần đối soát",
                       effect.effect_key, effect.run_id)
    return [effect.effect_key for effect in rows]


def effect_statuses(conn: Connection, org_id: str, keys: set[tuple[str, int]]) -> dict[tuple[str, int], str]:
    """Trạng thái effect của từng phiếu `(proposal_id, revision)` (mỗi revision một effect, `effect_key_for`) cho dòng kết
    quả trên tin chờ duyệt / mục tự duyệt (Spec 081): phiếu đã duyệt mà effect áp lỗi thì web không báo "Đã thực hiện".
    Phiếu chưa tới bước áp không có trong kết quả."""
    if not keys:
        return {}
    rows = conn.execute(select(effects.c.proposal_id, effects.c.proposal_revision, effects.c.status).where(
        effects.c.org_id == org_id, effects.c.proposal_id.in_({proposal_id for proposal_id, _ in keys})))
    return {(row.proposal_id, row.proposal_revision): row.status for row in rows
            if (row.proposal_id, row.proposal_revision) in keys}
