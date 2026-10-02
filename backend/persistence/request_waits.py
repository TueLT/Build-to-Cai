"""Request active đang chờ người: trạng thái cho hàng chờ (Spec 029 §2), hủy (Spec 030 B1), tạm dừng và tiếp tục
(Spec 045).

Request active đứng ở điểm ổn định (không worker nào giữ lượt, cây run không còn run chạy dở) khi run
trong cây chờ human (approval/input/access/paused) hoặc chờ việc giao cho người. Trạng thái này giữ slot của
hội thoại nên request `queued` phía sau chưa chạy.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, insert, select, text, update

from harness.runtime.messages import platform_message
from persistence.audit import append_audit
from persistence.outbox import append_event
from persistence.queue import TurnQueue
from persistence.run_tree import TERMINAL_RUN_STATUSES, close_run_tree, run_tree, tree_settled
from persistence.schema import conversations, idempotency_keys, messages, proposals, runs, turn_requests

REQUEST_CANCELLED = "request_cancelled"
RESUME_OPERATION = "request.resume"


class RequestNotWaiting(Exception):
    """Request không (còn) ở trạng thái chờ người nên không hủy được (HTTP 409)."""


class RequestNotRunning(Exception):
    """Request không có gì đang chạy để tạm dừng, hoặc không đang tạm dừng để tiếp tục (HTTP 409)."""


class ResumeIdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


class RequestMissing(LookupError):
    pass


@dataclass(frozen=True)
class BlockingState:
    """Request active chặn hàng chờ: `running` (đang có lượt xử lý/run chạy) hoặc `waiting_human`.

    `waiting_run`: run đang `waiting_human` nông nhất trong cây (None khi cây chờ việc giao cho người).
    """

    status: str
    waiting_run: Any = None


def blocking_state(conn, request: Any) -> BlockingState:
    """Trạng thái request active theo cây run gốc của nó; lượt đang giữ lease tính là `running`."""
    if request.run_id is None or request.lease_expires_at is not None:
        return BlockingState("running")
    tree = run_tree(conn, request.run_id)
    if not tree or tree[0]["status"] in TERMINAL_RUN_STATUSES or not tree_settled(conn, tree):
        return BlockingState("running")
    waiting = next((run for run in tree if run["status"] == "waiting_human"), None)
    row = None
    if waiting is not None:
        row = conn.execute(select(runs).where(runs.c.run_id == waiting["run_id"])).one()
    return BlockingState("waiting_human", row)


def cancel_waiting_request(engine: Engine, *, org_id: str, request_id: str, expected_version: int,
                           actor_id: str) -> None:
    """Hủy request active đang chờ người: cả cây run `cancelled`, proposal đang chờ hết hạn, slot được giải phóng.

    Khóa request (FOR UPDATE) nên không worker nào mở được lượt resume trong lúc hủy (`begin_pass` cần lease
    NULL và status `active`); decision/reply đã ghi mà chưa resume sẽ không được áp dụng vì run không còn chờ.
    Proposal đang chờ của cây hết hạn ngay (`expires_at = now()`): decision sau đó bị 409 như proposal quá hạn.
    Request `cancelled` (`failure_code = request_cancelled`), audit `request.cancelled_waiting`, event
    `request.status_changed` và `run.status_changed` qua outbox.
    """
    message = platform_message("request.cancelled_waiting")
    with engine.begin() as conn:
        request = conn.execute(select(turn_requests).where(
            turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id).with_for_update()).one_or_none()
        if request is None:
            raise RequestMissing(request_id)
        if request.status != "active" or request.version != expected_version:
            raise RequestNotWaiting("request không còn active hoặc version khác")
        if blocking_state(conn, request).status != "waiting_human":
            raise RequestNotWaiting("request đang được xử lý, không ở trạng thái chờ người")
        tree_ids = [run["run_id"] for run in run_tree(conn, request.run_id)]
        close_run_tree(conn, request.run_id, status="cancelled", code=REQUEST_CANCELLED, message=message)
        conn.execute(update(proposals).where(
            proposals.c.org_id == org_id, proposals.c.run_id.in_(tree_ids), proposals.c.status == "pending",
            proposals.c.expires_at > func.now()).values(expires_at=func.now(), version=proposals.c.version + 1))
        TurnQueue._set_locked(conn, request_id, status="cancelled", failure_code=REQUEST_CANCELLED)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="request.cancelled_waiting",
                     resource_type="request", resource_id=request_id, decision="cancelled", run_id=request.run_id,
                     agent_id=request.target_agent_id, reason_code=REQUEST_CANCELLED)


# --- Tạm dừng và tiếp tục (Spec 045) ---


def pause_state(conn, request: Any) -> str | None:
    """`pausing` (cờ đặt, cây còn chạy dở) / `paused` (cờ đặt, cây ở điểm ổn định) / None; chỉ cho request `active`.

    Không xét lease (khác `blocking_state`): event cuối web nhận là `run.status_changed` của run vừa dừng, còn lượt nhả
    lease ngay sau đó không phát event; xét lease thì web có thể đứng ở `pausing` dù cây đã dừng."""
    return pause_info(conn, request)[0]


def pause_info(conn, request: Any) -> tuple[str | None, Any]:
    """(`pause_state`, `paused_at`). `paused_at` chỉ có khi `paused`: lúc cây vào trạng thái dừng = lần cuối một run của
    cây chuyển sang `waiting_human/paused` (`runs.updated_at`); không run nào dừng (cây tới điểm chờ người khác trước
    điểm an toàn) thì lấy lúc yêu cầu tạm dừng. Request tạm dừng không hết hạn (Spec 045, quyết định 02/10/2026)."""
    if request.status != "active" or request.pause_requested_at is None:
        return None, None
    if request.run_id is None:
        return "pausing", None
    tree = run_tree(conn, request.run_id)
    if not tree or tree[0]["status"] in TERMINAL_RUN_STATUSES or not tree_settled(conn, tree):
        return "pausing", None
    paused_at = conn.execute(select(func.max(runs.c.updated_at)).where(
        runs.c.run_id.in_([run["run_id"] for run in tree]), runs.c.status == "waiting_human",
        runs.c.wait_reason == "paused")).scalar_one_or_none()
    return "paused", paused_at or request.pause_requested_at


def _request_changed(conn, row: Any, *, correlation_id: str) -> None:
    """Event `request.status_changed` (status giữ `active`) để web đọc lại request; version không đổi vì worker đối
    chiếu version lúc claim khi kết thúc request."""
    append_event(conn, org_id=row.org_id, aggregate_type="request", aggregate_id=row.request_id,
                 aggregate_version=row.version, event_type="request.status_changed",
                 payload={"request_id": row.request_id, "conversation_id": row.conversation_id, "status": row.status},
                 audience={"conversation_id": row.conversation_id}, correlation_id=correlation_id)


def _locked_request(conn, org_id: str, request_id: str) -> Any:
    request = conn.execute(select(turn_requests).where(
        turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id).with_for_update()).one_or_none()
    if request is None:
        raise RequestMissing(request_id)
    return request


def request_pause(engine: Engine, *, org_id: str, request_id: str, expected_version: int, actor_id: str) -> None:
    """Đặt cờ tạm dừng cho cả cây run của request đang chạy; mỗi run dừng ở điểm an toàn kế tiếp (graph đọc cờ).

    Đã có cờ → không làm gì (idempotent). Request không `active`, version khác, hoặc cây không có gì đang chạy (đang chờ
    người: approval/input/access/việc giao cho người) → `RequestNotRunning`. Audit `request.pause_requested`.
    """
    with engine.begin() as conn:
        request = _locked_request(conn, org_id, request_id)
        if request.status == "active" and request.pause_requested_at is not None:
            return
        if request.status != "active" or request.version != expected_version:
            raise RequestNotRunning("request không còn active hoặc version khác")
        if blocking_state(conn, request).status != "running":
            raise RequestNotRunning("request không có việc đang chạy để tạm dừng (đang chờ người)")
        row = conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                           .values(pause_requested_at=func.now(), updated_at=func.now())
                           .returning(turn_requests)).one()
        _request_changed(conn, row, correlation_id=request_id)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="request.pause_requested",
                     resource_type="request", resource_id=request_id, decision="paused", run_id=request.run_id,
                     agent_id=request.target_agent_id)


def request_resume(engine: Engine, *, org_id: str, request_id: str, expected_version: int, actor_id: str,
                   guidance: str | None, idempotency_key: str, payload_digest: str) -> None:
    """Xóa cờ tạm dừng; chỉ dẫn (nếu có) thành tin nhắn của requester trong hội thoại (`run_id` = run gốc, vào history
    lượt sau như reply) và `resume_message_id`. Worker tiếp tục mọi run `paused` của cây (`Worker.resume_paused_runs`).

    Idempotent theo (org, actor, `request.resume`, Idempotency-Key): cùng key + payload → không làm gì; khác payload →
    `ResumeIdempotencyConflict`. Không có cờ tạm dừng / version khác → `RequestNotRunning`. Audit `request.resumed`.
    """
    with engine.begin() as conn:
        request = _locked_request(conn, org_id, request_id)
        previous = conn.execute(select(idempotency_keys.c.payload_digest).where(
            idempotency_keys.c.org_id == org_id, idempotency_keys.c.requester_id == actor_id,
            idempotency_keys.c.operation == RESUME_OPERATION,
            idempotency_keys.c.idempotency_key == idempotency_key)).scalar_one_or_none()
        if previous is not None:
            if previous != payload_digest:
                raise ResumeIdempotencyConflict(idempotency_key)
            return
        if request.status != "active" or request.version != expected_version or request.pause_requested_at is None:
            raise RequestNotRunning("request không đang tạm dừng hoặc version khác")
        message_id = None
        if guidance:
            # Cùng lock order với reply: conversation sau run/request; sequence tuần tự trong hội thoại.
            conn.execute(select(conversations.c.conversation_id).where(
                conversations.c.org_id == org_id, conversations.c.conversation_id == request.conversation_id,
            ).with_for_update()).one()
            sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
                messages.c.org_id == org_id, messages.c.conversation_id == request.conversation_id)).scalar() or 0) + 1
            message_id = f"msg_{uuid.uuid4().hex}"
            conn.execute(insert(messages).values(
                message_id=message_id, org_id=org_id, conversation_id=request.conversation_id, sequence=sequence,
                author_ref=actor_id, run_id=request.run_id, text=guidance))
            append_event(conn, org_id=org_id, aggregate_type="message", aggregate_id=message_id,
                         event_type="message.created",
                         payload={"conversation_id": request.conversation_id, "message_id": message_id,
                                  "sequence": sequence},
                         audience={"conversation_id": request.conversation_id}, correlation_id=request_id)
        row = conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                           .values(pause_requested_at=None, resume_message_id=message_id, updated_at=func.now())
                           .returning(turn_requests)).one()
        conn.execute(insert(idempotency_keys).values(
            org_id=org_id, requester_id=actor_id, operation=RESUME_OPERATION, idempotency_key=idempotency_key,
            payload_digest=payload_digest, result_ref={"request_id": request_id, "message_id": message_id}))
        _request_changed(conn, row, correlation_id=request_id)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="request.resumed", resource_type="request",
                     resource_id=request_id, decision="resumed", run_id=request.run_id,
                     agent_id=request.target_agent_id, payload_digest=payload_digest,
                     reason_code="guidance" if guidance else None)


_PAUSE_FLAG_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, request_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.request_id, u.depth + 1 FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT t.pause_requested_at IS NOT NULL FROM up JOIN turn_requests t ON t.request_id = up.request_id
    WHERE up.parent_run_id IS NULL AND t.status = 'active'
    """
)


class PgPauseGate:
    """`PausePort` trên PostgreSQL: cờ tạm dừng của request gốc của cây chứa run (một câu SQL mỗi điểm an toàn)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def pause_requested(self, run_id: str) -> bool:
        with self._engine.connect() as conn:
            return bool(conn.execute(_PAUSE_FLAG_SQL, {"run_id": run_id}).scalar())


@dataclass(frozen=True)
class PausedRun:
    """Run đang dừng mà request gốc đã được tiếp tục (cờ đã xóa): worker tiếp tục nó với chỉ dẫn gần nhất."""

    run_id: str
    agent_id: str
    wait_id: str
    wait_revision: int
    request_id: str
    requester_id: str
    guidance: str | None


_RESUMABLE_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT r.run_id AS paused_run_id, r.run_id, r.parent_run_id, r.request_id, 0 AS depth
        FROM runs r
        WHERE r.status = 'waiting_human' AND r.wait_reason = 'paused'
          AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
        UNION ALL
        SELECT u.paused_run_id, p.run_id, p.parent_run_id, p.request_id, u.depth + 1
        FROM runs p JOIN up u ON p.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT r.run_id, r.agent_id, r.wait_id, r.wait_revision, t.request_id, t.requester_id, m.text AS guidance
    FROM up
    JOIN runs r ON r.run_id = up.paused_run_id
    JOIN turn_requests t ON t.request_id = up.request_id
    LEFT JOIN messages m ON m.message_id = t.resume_message_id
    WHERE up.parent_run_id IS NULL AND t.status = 'active' AND t.pause_requested_at IS NULL
    ORDER BY r.created_at, r.run_id
    """
)


def resumable_paused_runs(engine: Engine, org_id: str | None) -> list[PausedRun]:
    """Run `waiting_human/paused` mà request gốc `active` và không còn cờ tạm dừng (đã tiếp tục, hoặc run dừng ngay sau
    khi cờ được xóa); kèm chỉ dẫn của lần tiếp tục gần nhất."""
    with engine.connect() as conn:
        rows = conn.execute(_RESUMABLE_SQL, {"org_id": org_id}).all()
    return [PausedRun(run_id=row.run_id, agent_id=row.agent_id, wait_id=row.wait_id, wait_revision=row.wait_revision,
                      request_id=row.request_id, requester_id=row.requester_id, guidance=row.guidance)
            for row in rows]
