"""Điều hướng và Dừng riêng một run trong cây đang chạy (Spec 055 §4, slice 2).

- **Điều hướng**: chỉ dẫn của requester cho riêng một run thành tin `msg:<run>:guidance:<n>` (tác giả = requester,
  `addressed_to` = agent của run, `thread_id` = assignment của run con; run gốc: NULL) và tăng `runs.guidance_revision`.
  Graph đọc chỉ dẫn mới ở đầu lượt model kế tiếp của run (`PgRunSteering.guidance_since`); không interrupt, không ngắt lời
  gọi đang chạy. Run đang chờ (con, người) giữ chỉ dẫn tới khi chạy tiếp.
- **Chỉ dẫn của agent giao việc** (Spec 066 §3, `task_message`): cùng tin `msg:<run con>:guidance:<n>` nhưng tác giả là
  agent của run cha (`record_parent_guidance`, trong lượt worker); graph của run con đọc như điều hướng (`from_parent`).
  Run đang chờ con có chỉ dẫn chưa thấy (`guidance_revision > guidance_seen_revision`) được đánh thức một lượt
  (`pending_guidance_ancestor`, quét của worker).
- **Dừng**: cờ `runs.stop_requested_at` của run; run đó và cây con của nó kết thúc ở điểm an toàn kế tiếp với kết quả một
  phần `stopped_by_user` (graph), run đang chờ người/chờ provider/tạm dừng thì worker đóng (`stopped_waiting_runs`). Run
  cha nhận như kết quả con và làm tiếp.

Lock order như reply/tiếp tục (Spec 045): request → run → conversation.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, insert, select, text, update

from persistence.audit import append_audit
from persistence.lease_fence import check_in
from persistence.outbox import append_event
from persistence.run_tree import TERMINAL_RUN_STATUSES
from persistence.schema import (
    assignments, conversations, idempotency_keys, messages, proposals, runs, turn_requests,
)

GUIDANCE_OPERATION = "run.guidance"
# Spec 066 §3: idempotency của `task_message` theo (org, agent giao việc, operation, key do graph dựng).
TASK_MESSAGE_OPERATION = "run.task_message"
GUIDANCE_MESSAGE_PREFIX = "msg:{run_id}:guidance:"


class RunMissing(LookupError):
    pass


class RunNotActive(Exception):
    """Run không thuộc cây đang chạy (request không `active`, version khác, hoặc run đã kết thúc) (HTTP 409)."""


class GuidanceIdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


class SourceMessageMissing(LookupError):
    """Tin gốc của "Áp dụng" không thuộc hội thoại của run (HTTP 404)."""


@dataclass(frozen=True)
class RunTarget:
    """Run được điều hướng/dừng, run gốc và request của cây."""

    run: Any
    root: Any
    request: Any


def run_target(conn, org_id: str, run_id: str, *, lock_request: bool = False) -> RunTarget:
    """Run + run gốc (lần theo `parent_run_id`) + request gốc; request khóa FOR UPDATE khi `lock_request`."""
    run = conn.execute(select(runs).where(runs.c.org_id == org_id, runs.c.run_id == run_id)).one_or_none()
    if run is None:
        raise RunMissing(run_id)
    root, seen = run, {run.run_id}
    while root.parent_run_id is not None and root.parent_run_id not in seen:
        seen.add(root.parent_run_id)
        root = conn.execute(select(runs).where(runs.c.org_id == org_id, runs.c.run_id == root.parent_run_id)).one()
    request = None
    if root.request_id is not None:
        statement = select(turn_requests).where(turn_requests.c.org_id == org_id,
                                                turn_requests.c.request_id == root.request_id)
        if lock_request:
            statement = statement.with_for_update()
        request = conn.execute(statement).one_or_none()
    return RunTarget(run=run, root=root, request=request)


def guidance_message_id(run_id: str, revision: int) -> str:
    return f"{GUIDANCE_MESSAGE_PREFIX.format(run_id=run_id)}{revision}"


def record_guidance(engine: Engine, *, org_id: str, run_id: str, actor_id: str, guidance: str, expected_version: int,
                    source_message_id: str | None, idempotency_key: str, payload_digest: str) -> str:
    """Ghi chỉ dẫn cho riêng run; trả message_id. Service đã kiểm requester + `request.reply` (bind payload).

    Idempotent theo (org, actor, `run.guidance`, Idempotency-Key): cùng key + payload trả lại tin cũ; khác payload →
    `GuidanceIdempotencyConflict`. Request không `active`/version khác/run đã kết thúc → `RunNotActive`. Audit
    `run.guidance_sent`, event `message.created`.
    """
    with engine.begin() as conn:
        target = run_target(conn, org_id, run_id, lock_request=True)
        previous = conn.execute(select(idempotency_keys).where(
            idempotency_keys.c.org_id == org_id, idempotency_keys.c.requester_id == actor_id,
            idempotency_keys.c.operation == GUIDANCE_OPERATION,
            idempotency_keys.c.idempotency_key == idempotency_key)).one_or_none()
        if previous is not None:
            if previous.payload_digest != payload_digest:
                raise GuidanceIdempotencyConflict(idempotency_key)
            return previous.result_ref["message_id"]
        request = target.request
        if request is None or request.status != "active" or request.version != expected_version:
            raise RunNotActive("request của run không còn active hoặc version khác")
        run = conn.execute(select(runs).where(runs.c.run_id == run_id).with_for_update()).one()
        if run.status in TERMINAL_RUN_STATUSES:
            raise RunNotActive("run đã kết thúc")
        conversation_id = run.conversation_id or request.conversation_id
        if source_message_id is not None and conn.execute(select(messages.c.message_id).where(
                messages.c.org_id == org_id, messages.c.message_id == source_message_id,
                messages.c.conversation_id == conversation_id)).first() is None:
            raise SourceMessageMissing(source_message_id)
        revision = (run.guidance_revision or 0) + 1
        message_id = guidance_message_id(run_id, revision)
        thread_id = None
        if run.parent_run_id is not None:
            thread_id = conn.execute(select(assignments.c.assignment_id).where(
                assignments.c.org_id == org_id, assignments.c.child_run_id == run_id)).scalar_one_or_none()
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id).with_for_update()).one()
        sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
            messages.c.org_id == org_id, messages.c.conversation_id == conversation_id)).scalar() or 0) + 1
        conn.execute(insert(messages).values(
            message_id=message_id, org_id=org_id, conversation_id=conversation_id, sequence=sequence,
            author_ref=actor_id, request_id=request.request_id, run_id=run_id, text=guidance, thread_id=thread_id,
            addressed_to=[f"agent:{run.agent_id}"], source_message_id=source_message_id))
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(guidance_revision=revision))
        conn.execute(insert(idempotency_keys).values(
            org_id=org_id, requester_id=actor_id, operation=GUIDANCE_OPERATION, idempotency_key=idempotency_key,
            payload_digest=payload_digest, result_ref={"run_id": run_id, "message_id": message_id}))
        append_event(conn, org_id=org_id, aggregate_type="message", aggregate_id=message_id,
                     event_type="message.created",
                     payload={"conversation_id": conversation_id, "message_id": message_id, "sequence": sequence},
                     audience={"conversation_id": conversation_id}, correlation_id=request.request_id)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="run.guidance_sent", resource_type="run",
                     resource_id=run_id, decision="guided", run_id=run_id, agent_id=run.agent_id,
                     payload_digest=payload_digest)
    return message_id


def record_parent_guidance(engine: Engine, *, parent_run_id: str, assignment_id: str, text: str,
                           key: str) -> dict[str, Any]:
    """Spec 066 §3: chỉ dẫn của agent run cha cho run con trực tiếp đang chạy (`task_message`) — tin
    `msg:<run con>:guidance:<n>` (tác giả = agent cha, `addressed_to` = agent con, `thread_id` = việc), tăng
    `runs.guidance_revision` của run con, audit `run.task_message_sent`, event `message.created`. Trong lượt worker (kiểm
    lease, Spec 044). Idempotent theo `key` (node chạy lại trả tin cũ). Việc không phải con trực tiếp → `RunMissing`; việc
    đã có kết quả / run con đã kết thúc → `RunNotActive`. Trả `{"message_id", "run_id", "target_agent_id"}`."""
    import hashlib

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with engine.begin() as conn:
        check_in(conn)
        parent = conn.execute(select(runs.c.org_id, runs.c.agent_id).where(runs.c.run_id == parent_run_id)).one_or_none()
        if parent is None:
            raise RunMissing(parent_run_id)
        assignment = conn.execute(select(assignments).where(
            assignments.c.org_id == parent.org_id, assignments.c.assignment_id == assignment_id,
            assignments.c.parent_run_id == parent_run_id, assignments.c.assignee_kind == "agent")).one_or_none()
        if assignment is None or assignment.child_run_id is None:
            raise RunMissing(assignment_id)
        previous = conn.execute(select(idempotency_keys.c.result_ref).where(
            idempotency_keys.c.org_id == parent.org_id, idempotency_keys.c.requester_id == parent.agent_id,
            idempotency_keys.c.operation == TASK_MESSAGE_OPERATION,
            idempotency_keys.c.idempotency_key == key)).scalar_one_or_none()
        if previous is not None:
            return dict(previous)
        child = conn.execute(select(runs).where(runs.c.run_id == assignment.child_run_id).with_for_update()).one_or_none()
        if child is None or child.status in TERMINAL_RUN_STATUSES or assignment.result is not None:
            raise RunNotActive("việc đã kết thúc")
        target = run_target(conn, parent.org_id, child.run_id)
        request_id = target.request.request_id if target.request is not None else None
        conversation_id = child.conversation_id
        revision = (child.guidance_revision or 0) + 1
        message_id = guidance_message_id(child.run_id, revision)
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.org_id == parent.org_id,
            conversations.c.conversation_id == conversation_id).with_for_update()).one()
        sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
            messages.c.org_id == parent.org_id, messages.c.conversation_id == conversation_id)).scalar() or 0) + 1
        conn.execute(insert(messages).values(
            message_id=message_id, org_id=parent.org_id, conversation_id=conversation_id, sequence=sequence,
            author_ref=parent.agent_id, request_id=request_id, run_id=child.run_id, text=text, thread_id=assignment_id,
            addressed_to=[f"agent:{child.agent_id}"]))
        conn.execute(update(runs).where(runs.c.run_id == child.run_id).values(guidance_revision=revision))
        result = {"message_id": message_id, "run_id": child.run_id, "target_agent_id": child.agent_id}
        conn.execute(insert(idempotency_keys).values(
            org_id=parent.org_id, requester_id=parent.agent_id, operation=TASK_MESSAGE_OPERATION, idempotency_key=key,
            payload_digest=digest, result_ref=result))
        append_event(conn, org_id=parent.org_id, aggregate_type="message", aggregate_id=message_id,
                     event_type="message.created",
                     payload={"conversation_id": conversation_id, "message_id": message_id, "sequence": sequence},
                     audience={"conversation_id": conversation_id}, correlation_id=request_id or child.run_id)
        append_audit(conn, org_id=parent.org_id, actor_id=parent.agent_id, event="run.task_message_sent",
                     resource_type="run", resource_id=child.run_id, decision="guided", run_id=parent_run_id,
                     agent_id=parent.agent_id, payload_digest=digest)
    return result


_PENDING_GUIDANCE_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT r.run_id, r.parent_run_id, r.status, r.guidance_revision, r.guidance_seen_revision, 0 AS depth
        FROM runs r WHERE r.run_id = :run_id
        UNION ALL
        SELECT p.run_id, p.parent_run_id, p.status, p.guidance_revision, p.guidance_seen_revision, u.depth + 1
        FROM runs p JOIN up u ON p.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT run_id FROM up
    WHERE depth > 0 AND status = 'waiting_children' AND guidance_revision > guidance_seen_revision
    ORDER BY depth DESC LIMIT 1
    """
)


def pending_guidance_ancestor(engine: Engine, run_id: str) -> str | None:
    """Spec 066 §3: run tổ tiên (cấp cao nhất trước) của `run_id` đang chờ con mà có chỉ dẫn chưa thấy; None = không."""
    with engine.connect() as conn:
        return conn.execute(_PENDING_GUIDANCE_SQL, {"run_id": run_id}).scalar_one_or_none()


def request_stop(engine: Engine, *, org_id: str, run_id: str, actor_id: str, payload_digest: str) -> None:
    """Đặt cờ Dừng cho run (idempotent: đã có cờ → không đổi). Request không `active` hoặc run đã kết thúc →
    `RunNotActive`. Audit `run.stop_requested`; event `request.status_changed` (status giữ `active`) để web đọc lại."""
    with engine.begin() as conn:
        target = run_target(conn, org_id, run_id, lock_request=True)
        request = target.request
        if request is None or request.status != "active":
            raise RunNotActive("request của run không còn active")
        run = conn.execute(select(runs).where(runs.c.run_id == run_id).with_for_update()).one()
        if run.status in TERMINAL_RUN_STATUSES:
            raise RunNotActive("run đã kết thúc")
        if run.stop_requested_at is not None:
            return
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(stop_requested_at=func.now()))
        append_event(conn, org_id=org_id, aggregate_type="request", aggregate_id=request.request_id,
                     aggregate_version=request.version, event_type="request.status_changed",
                     payload={"request_id": request.request_id, "conversation_id": request.conversation_id,
                              "status": request.status},
                     audience={"conversation_id": request.conversation_id}, correlation_id=request.request_id)
        append_audit(conn, org_id=org_id, actor_id=actor_id, event="run.stop_requested", resource_type="run",
                     resource_id=run_id, decision="stopped", run_id=run_id, agent_id=run.agent_id,
                     payload_digest=payload_digest)


_STOP_FLAG_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, stop_requested_at, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.stop_requested_at, u.depth + 1 FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT bool_or(stop_requested_at IS NOT NULL) FROM up
    """
)


class PgRunSteering:
    """`RunSteeringPort` trên PostgreSQL: chỉ dẫn của riêng run và cờ Dừng của run hoặc tổ tiên của nó."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def guidance_since(self, run_id: str, seen: int) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            run = conn.execute(select(runs.c.guidance_revision, runs.c.parent_run_id).where(
                runs.c.run_id == run_id)).one_or_none()
            revision = run.guidance_revision if run is not None else None
            if not revision or revision <= seen:
                return []
            # Spec 066 §3: tin của agent run cha (`task_message`) là chỉ dẫn của agent giao việc, không phải requester.
            parent_agent = conn.execute(select(runs.c.agent_id).where(
                runs.c.run_id == run.parent_run_id)).scalar_one_or_none() if run.parent_run_id else None
            wanted = {guidance_message_id(run_id, number): number for number in range(seen + 1, revision + 1)}
            rows = conn.execute(select(messages.c.message_id, messages.c.author_ref, messages.c.text).where(
                messages.c.message_id.in_(list(wanted)))).all()
        return sorted(({"revision": wanted[row.message_id], "author_ref": row.author_ref, "text": row.text or "",
                        **({"from_parent": True} if parent_agent and row.author_ref == parent_agent else {})}
                       for row in rows), key=lambda item: item["revision"])

    def stop_requested(self, run_id: str) -> bool:
        with self._engine.connect() as conn:
            return bool(conn.execute(_STOP_FLAG_SQL, {"run_id": run_id}).scalar())


@dataclass(frozen=True)
class StoppedRun:
    """Run có cờ Dừng (của chính nó hoặc tổ tiên) đang chờ người/chờ provider/tạm dừng: không có điểm an toàn nào tới
    nên worker đóng nó (`Coordinator.stop_waiting`)."""

    run_id: str
    agent_id: str
    wait_id: str | None
    wait_revision: int | None
    request_id: str
    requester_id: str


_STOPPED_WAITING_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT r.run_id AS waiting_run_id, r.run_id, r.parent_run_id, r.request_id, r.stop_requested_at, 0 AS depth
        FROM runs r
        WHERE r.status = 'waiting_human' AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
        UNION ALL
        SELECT u.waiting_run_id, p.run_id, p.parent_run_id, p.request_id, p.stop_requested_at, u.depth + 1
        FROM runs p JOIN up u ON p.run_id = u.parent_run_id
        WHERE u.depth < 64
    ), flagged AS (
        SELECT waiting_run_id, bool_or(stop_requested_at IS NOT NULL) AS stopped,
               max(request_id) FILTER (WHERE parent_run_id IS NULL) AS request_id
        FROM up GROUP BY waiting_run_id
    )
    SELECT r.run_id, r.agent_id, r.wait_id, r.wait_revision, t.request_id, t.requester_id
    FROM flagged f
    JOIN runs r ON r.run_id = f.waiting_run_id
    JOIN turn_requests t ON t.request_id = f.request_id
    WHERE f.stopped AND t.status = 'active'
    ORDER BY r.created_seq DESC
    """
)


def stopped_waiting_runs(engine: Engine, org_id: str | None) -> list[StoppedRun]:
    """Run sâu trước (con trước cha) để kết quả con đánh thức cha như đường thường."""
    with engine.connect() as conn:
        rows = conn.execute(_STOPPED_WAITING_SQL, {"org_id": org_id}).all()
    return [StoppedRun(run_id=row.run_id, agent_id=row.agent_id, wait_id=row.wait_id, wait_revision=row.wait_revision,
                       request_id=row.request_id, requester_id=row.requester_id) for row in rows]


def expire_run_proposals(engine: Engine, org_id: str, run_id: str) -> None:
    """Phiếu duyệt đang chờ của run bị Dừng hết hạn ngay (như hủy request đang chờ, Spec 030 B1): quyết định sau đó bị
    409 như phiếu quá hạn. Trong lượt worker (kiểm lease, Spec 044)."""
    with engine.begin() as conn:
        check_in(conn)
        conn.execute(update(proposals).where(
            proposals.c.org_id == org_id, proposals.c.run_id == run_id, proposals.c.status == "pending",
            proposals.c.expires_at > func.now()).values(expires_at=func.now(), version=proposals.c.version + 1))
