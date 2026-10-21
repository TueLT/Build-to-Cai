"""Turn request queue FIFO bền theo conversation (Spec 003 §1, ADR 004 D04, ADR 005).

- Mỗi requester tối đa `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` request `active` trong một conversation (Spec 062 §4,
  migration 0058; Spec 055 §4/0047: một request; trước đó một request `active` mỗi conversation): claim chọn request đầu
  hàng của requester đó bằng `FOR UPDATE SKIP LOCKED` khi requester còn dưới trần, rồi đếm lại dưới khóa advisory theo
  (org, conversation, requester) — hai worker không cùng vượt trần. Request của requester khác chạy song song.
- Số việc `#n` (Spec 062 §4): request tạo từ tin người dùng (không phải hỏi tiếp việc của agent con) nhận
  `task_number` tăng dần theo conversation, gán trong transaction đã khóa conversation.
- Intake idempotent theo (org, requester, operation, Idempotency-Key); cùng key khác digest là conflict.
- Giới hạn theo tenant (Spec 112 §7, B7): tin tạo request bị `RateLimited` khi tenant đã tạo đủ
  `CAI_ORG_REQUESTS_PER_HOUR` request trong 60 phút; khóa tenant lấy trước khóa conversation (`persistence.rate_limits`).
- Hủy chỉ áp dụng request `queued` và serialize với claim qua row lock.
- Lease/attempt (B3/B5, migration 0017): mỗi lượt xử lý (claim hoặc resume) giữ lease trên request
  gốc và worker gia hạn khi đang chạy. Lease NULL nghĩa là không worker nào giữ (request queued,
  run đang chờ human/children hoặc đã kết thúc) nên không bao giờ bị reclaim. Mọi chuyển trạng thái
  của lease là UPDATE có điều kiện (fencing token của lượt, hoặc lease đã hết hạn) dưới row lock.
- Fencing token (Spec 044, migration 0038): `fencing_token` tăng ở mỗi claim/`begin_pass` và không bao giờ đặt lại
  (`attempts` về 0 ở điểm ổn định nên không dùng làm token được — ABA). Lượt còn giữ lease = `status = 'active'`, đúng
  token, `lease_expires_at` khác NULL; gia hạn, kết thúc lượt, khóa xử lý lượt lỗi và giải phóng slot đều theo điều kiện
  đó. Lần ghi trạng thái trong lượt kiểm cùng điều kiện qua `persistence.lease_fence`.
- Backoff (Phase H, migration 0018): request xếp lại sau lượt lỗi, hoặc lượt resume lỗi được thử
  lại, mang `next_attempt_at`; claim và mở lượt resume bỏ qua request chưa tới giờ. Request đầu
  hàng đang chờ backoff vẫn chặn request sau của cùng conversation (FIFO giữ nguyên).
"""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, Engine, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from persistence.outbox import append_event
from persistence.rate_limits import lock_org_requests, reserve_org_requests
from persistence.user_preferences import effective_approval_mode
from persistence.schema import conversations, idempotency_keys, messages, turn_requests
from runtime_config import max_active_requests_per_requester, org_requests_per_hour

ENQUEUE_OPERATION = "conversation.message.post"
CREATE_CONVERSATION_OPERATION = "conversation.create"
# Giá trị Project Lead duyệt 25/09/2026 (B3); worker đọc `CAI_WORKER_LEASE_SECONDS`.
DEFAULT_LEASE_SECONDS = 600


class IdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng payload khác (HTTP 409)."""


class ConversationNotFound(LookupError):
    pass


@dataclass(frozen=True)
class EnqueueResult:
    """`request_id` = request đầu tiên (None khi tin không tạo request); `request_ids` = mọi request của tin theo thứ tự
    agent đích (Spec 055 §4, sửa đổi 04/10/2026: một request mỗi agent được nhắc)."""

    request_id: str | None
    message_id: str
    conversation_id: str
    replayed: bool
    request_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClaimedRequest:
    request_id: str
    org_id: str
    conversation_id: str
    requester_id: str
    message_id: str
    target_agent_id: str
    version: int
    # Số thứ tự lượt thử (giá trị `attempts` sau claim), dùng cho dead letter.
    attempt: int = 1
    # Fencing token của lượt (Spec 044): mọi thao tác lease và lần ghi trạng thái của lượt đối chiếu số này.
    fencing_token: int = 0


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _after(seconds: float):
    """Thời điểm lượt thử kế tiếp theo đồng hồ DB; 0 = nhận được ngay (NULL)."""
    return func.now() + timedelta(seconds=seconds) if seconds > 0 else None


# Khóa advisory của hàng chờ một requester trong một conversation (Spec 062 §4): claim đếm lại request active dưới khóa.
_REQUESTER_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")
_ACTIVE_COUNT = text(
    "SELECT count(*) FROM turn_requests WHERE org_id = :org_id AND conversation_id = :conversation_id "
    "AND requester_id = :requester_id AND status = 'active'")


class TurnQueue:
    def __init__(self, engine: Engine, *, max_active: int | None = None) -> None:
        """`max_active`: trần request active mỗi requester mỗi conversation; None = `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER`
        (đọc và kiểm khi tạo hàng chờ)."""
        self._engine = engine
        self._max_active = max_active if max_active is not None else max_active_requests_per_requester()

    def create_conversation(
        self,
        *,
        org_id: str,
        created_by: str,
        target_agent_id: str,
        idempotency_key: str | None = None,
        payload_digest: str | None = None,
    ) -> str:
        """Tạo conversation; có Idempotency-Key thì cùng key + payload trả lại conversation cũ (B2).

        Cùng key khác payload → `IdempotencyConflict`. Key và conversation ghi cùng transaction;
        advisory lock theo key để hai request trùng key đồng thời không cùng tạo conversation.
        """
        with self._engine.begin() as conn:
            if idempotency_key is not None:
                if payload_digest is None:
                    raise ValueError("payload_digest bắt buộc khi có idempotency_key")
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                             {"key": f"{org_id}:{created_by}:{CREATE_CONVERSATION_OPERATION}:{idempotency_key}"})
                previous = conn.execute(select(idempotency_keys).where(
                    idempotency_keys.c.org_id == org_id,
                    idempotency_keys.c.requester_id == created_by,
                    idempotency_keys.c.operation == CREATE_CONVERSATION_OPERATION,
                    idempotency_keys.c.idempotency_key == idempotency_key,
                )).one_or_none()
                if previous is not None:
                    if previous.payload_digest != payload_digest:
                        raise IdempotencyConflict(idempotency_key)
                    return previous.result_ref["conversation_id"]
            conversation_id = _new_id("conv")
            conn.execute(
                insert(conversations).values(
                    conversation_id=conversation_id,
                    org_id=org_id,
                    created_by=created_by,
                    target_agent_id=target_agent_id,
                )
            )
            if idempotency_key is not None:
                conn.execute(insert(idempotency_keys).values(
                    org_id=org_id, requester_id=created_by, operation=CREATE_CONVERSATION_OPERATION,
                    idempotency_key=idempotency_key, payload_digest=payload_digest,
                    result_ref={"conversation_id": conversation_id},
                ))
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
        correlation_id: str,
        target_agent_id: str | None = None,
        target_agent_ids: list[str] | None = None,
        attachment_refs: list[str] | None = None,
        addressed_to: list[str] | None = None,
        follow_up_assignment_id: str | None = None,
    ) -> EnqueueResult:
        """Lưu message + request queued + idempotency key + outbox trong một transaction.

        `attachment_refs` (Spec 026): file của chính hội thoại đính kèm tin nhắn (service đã kiểm). `addressed_to`
        (Spec 055 §4): ref được @ (service đã kiểm). `follow_up_assignment_id`: việc đã xong của agent mà tin này hỏi tiếp
        (service đã kiểm; migration 0052).

        `target_agent_ids` (Spec 055 §4, sửa đổi 04/10/2026): một request `queued` cho mỗi agent, theo thứ tự, cùng trỏ
        **một** message (`turn_requests.message_id`); `messages.request_id` = request đầu tiên. Danh sách rỗng = tin chỉ
        lưu, không request (người nói chuyện trong phòng). Idempotency-Key giữ cả bộ request: gửi lại trả đúng bộ đó.
        `target_agent_id` (một agent) giữ cho caller cũ."""
        agents = list(target_agent_ids) if target_agent_ids is not None else (
            [target_agent_id] if target_agent_id else [])
        with self._engine.begin() as conn:
            if agents and org_requests_per_hour():
                # Spec 112 §7 (B7): khóa tenant trước conversation, cùng thứ tự với routine.
                lock_org_requests(conn, org_id)
            # Khóa conversation trước khi kiểm key để hai request trùng key đồng thời không cùng lọt qua. Hội thoại đã xóa
            # (migration 0066) coi như không tồn tại: tin gửi cùng lúc với lệnh xóa không vào hàng chờ.
            locked = conn.execute(
                select(conversations.c.deleted_at)
                .where(conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)
                .with_for_update()
            ).one_or_none()
            if locked is None or locked.deleted_at is not None:
                raise ConversationNotFound(conversation_id)
            replay = self._replay(conn, org_id, requester_id, idempotency_key, payload_digest)
            if replay is not None:
                return replay
            # Gửi lại cùng key vẫn trả kết quả cũ dù tenant đã chạm giới hạn; tin mới thì kiểm (`RateLimited`).
            reserve_org_requests(conn, org_id, len(agents))
            message_seq = self._next(conn, messages.c.sequence, messages.c.conversation_id, conversation_id)
            enqueue_seq = self._next(
                conn, turn_requests.c.enqueue_sequence, turn_requests.c.conversation_id, conversation_id
            )
            message_id = _new_id("msg")
            request_ids = [_new_id("req") for _ in agents]
            # Spec 062 §4: số việc `#n` cho request gốc từ tin người dùng; hỏi tiếp việc của agent con không có số.
            task_number = None if follow_up_assignment_id else (conn.execute(
                select(func.max(turn_requests.c.task_number)).where(
                    turn_requests.c.org_id == org_id, turn_requests.c.conversation_id == conversation_id)
            ).scalar() or 0) + 1
            conn.execute(
                insert(messages).values(
                    message_id=message_id,
                    org_id=org_id,
                    conversation_id=conversation_id,
                    sequence=message_seq,
                    author_ref=requester_id,
                    request_id=request_ids[0] if request_ids else None,
                    text=text_body,
                    attachment_refs=list(attachment_refs or []),
                    addressed_to=list(addressed_to or []),
                )
            )
            # Spec 054 §1: pin chế độ duyệt của requester (org tắt `auto` → `plan_first`) cho cả cây run của request.
            approval_mode = effective_approval_mode(conn, org_id, requester_id) if agents else None
            for offset, (request_id, agent_id) in enumerate(zip(request_ids, agents, strict=True)):
                conn.execute(
                    insert(turn_requests).values(
                        request_id=request_id,
                        org_id=org_id,
                        conversation_id=conversation_id,
                        requester_id=requester_id,
                        enqueue_sequence=enqueue_seq + offset,
                        message_id=message_id,
                        target_agent_id=agent_id,
                        approval_mode=approval_mode,
                        follow_up_assignment_id=follow_up_assignment_id,
                        task_number=task_number + offset if task_number is not None else None,
                    )
                )
            result = EnqueueResult(request_ids[0] if request_ids else None, message_id, conversation_id,
                                   replayed=False, request_ids=tuple(request_ids))
            conn.execute(
                insert(idempotency_keys).values(
                    org_id=org_id,
                    requester_id=requester_id,
                    operation=ENQUEUE_OPERATION,
                    idempotency_key=idempotency_key,
                    payload_digest=payload_digest,
                    result_ref={"request_id": result.request_id, "request_ids": request_ids,
                                "message_id": message_id, "conversation_id": conversation_id},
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
            for request_id in request_ids:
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

    @staticmethod
    def enqueue_task_result_turn(
        conn: Connection,
        *,
        org_id: str,
        conversation_id: str,
        requester_id: str,
        target_agent_id: str,
        author_ref: str,
        text_body: str,
        result_task_id: str,
        correlation_id: str,
    ) -> EnqueueResult:
        """Spec 085: lượt platform mở khi người nhận gửi kết quả cho task do effect tạo — message của `author_ref` (tác giả
        hệ thống, không phải requester) + một request `queued` cho agent của request gốc, trong transaction của caller.

        Như `enqueue`: khóa hội thoại (đã xóa → `ConversationNotFound`), `enqueue_sequence`, số việc `#n`, pin chế độ
        duyệt hiện hành của requester (Spec 054 §1), outbox. Không có Idempotency-Key: `turn_requests.result_task_id`
        unique nên một task mở tối đa một request (lần hai lỗi `IntegrityError`, caller rollback)."""
        locked = conn.execute(
            select(conversations.c.deleted_at)
            .where(conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)
            .with_for_update()
        ).one_or_none()
        if locked is None or locked.deleted_at is not None:
            raise ConversationNotFound(conversation_id)
        message_seq = TurnQueue._next(conn, messages.c.sequence, messages.c.conversation_id, conversation_id)
        enqueue_seq = TurnQueue._next(
            conn, turn_requests.c.enqueue_sequence, turn_requests.c.conversation_id, conversation_id
        )
        task_number = (conn.execute(
            select(func.max(turn_requests.c.task_number)).where(
                turn_requests.c.org_id == org_id, turn_requests.c.conversation_id == conversation_id)
        ).scalar() or 0) + 1
        message_id, request_id = _new_id("msg"), _new_id("req")
        conn.execute(insert(messages).values(
            message_id=message_id, org_id=org_id, conversation_id=conversation_id, sequence=message_seq,
            author_ref=author_ref, request_id=request_id, text=text_body,
        ))
        conn.execute(insert(turn_requests).values(
            request_id=request_id, org_id=org_id, conversation_id=conversation_id, requester_id=requester_id,
            enqueue_sequence=enqueue_seq, message_id=message_id, target_agent_id=target_agent_id,
            approval_mode=effective_approval_mode(conn, org_id, requester_id), task_number=task_number,
            result_task_id=result_task_id,
        ))
        audience = {"conversation_id": conversation_id}
        append_event(conn, org_id=org_id, aggregate_type="message", aggregate_id=message_id,
                     event_type="message.created",
                     payload={"conversation_id": conversation_id, "message_id": message_id, "sequence": message_seq},
                     audience=audience, correlation_id=correlation_id)
        append_event(conn, org_id=org_id, aggregate_type="request", aggregate_id=request_id, aggregate_version=0,
                     event_type="request.status_changed",
                     payload={"request_id": request_id, "conversation_id": conversation_id, "status": "queued"},
                     audience=audience, correlation_id=correlation_id)
        return EnqueueResult(request_id, message_id, conversation_id, replayed=False, request_ids=(request_id,))

    def claim_next(
        self, *, org_id: str | None = None, lease_seconds: float = DEFAULT_LEASE_SECONDS
    ) -> ClaimedRequest | None:
        """Claim request đầu hàng của một requester trong một conversation mà requester đó còn dưới trần request active
        (Spec 062 §4; Spec 055 §4: hàng chờ theo requester); lọc org nếu có. Trần đếm lại dưới khóa advisory của
        (org, conversation, requester) sau khi chọn: hai worker claim cùng lúc không cùng vượt trần.

        Giữa các conversation: request tạo trước claim trước theo `created_seq` (đơn điệu lúc
        insert), không theo `created_at` vì đồng hồ DB có thể lùi giữa hai connection (0016/0017).
        Claim mở một lượt xử lý: đặt lease và tăng `attempts`.
        """
        claim_sql = text(
            """
            SELECT r.request_id, r.org_id, r.conversation_id, r.requester_id FROM turn_requests r
            WHERE r.status = 'queued'
              AND (r.next_attempt_at IS NULL OR r.next_attempt_at <= now())
              AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
              AND (
                  SELECT count(*) FROM turn_requests a
                  WHERE a.org_id = r.org_id AND a.conversation_id = r.conversation_id
                    AND a.requester_id = r.requester_id AND a.status = 'active') < :max_active
              AND r.enqueue_sequence = (
                  SELECT min(q.enqueue_sequence) FROM turn_requests q
                  WHERE q.org_id = r.org_id AND q.conversation_id = r.conversation_id
                    AND q.requester_id = r.requester_id AND q.status = 'queued')
            ORDER BY r.created_seq
            LIMIT 1
            FOR UPDATE SKIP LOCKED
            """
        )
        try:
            with self._engine.begin() as conn:
                picked = conn.execute(claim_sql, {"org_id": org_id, "max_active": self._max_active}).first()
                if picked is None:
                    return None
                key = {"org_id": picked.org_id, "conversation_id": picked.conversation_id,
                       "requester_id": picked.requester_id}
                conn.execute(_REQUESTER_LOCK, {"key": "turn_requests:active:" + ":".join(key.values())})
                if conn.execute(_ACTIVE_COUNT, key).scalar_one() >= self._max_active:
                    return None  # worker khác vừa đưa request của requester này lên active: chờ lượt sau
                picked = picked.request_id
                row = conn.execute(
                    update(turn_requests)
                    .where(turn_requests.c.request_id == picked, turn_requests.c.status == "queued")
                    .values(
                        status="active",
                        claimed_at=func.now(),
                        updated_at=func.now(),
                        version=turn_requests.c.version + 1,
                        lease_expires_at=func.now() + timedelta(seconds=lease_seconds),
                        attempts=turn_requests.c.attempts + 1,
                        fencing_token=turn_requests.c.fencing_token + 1,
                        next_attempt_at=None,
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
            # Chốt chặn còn lại ở DB (ví dụ DB chưa migrate 0058 vẫn có unique index một-request-active).
            return None
        return ClaimedRequest(
            request_id=row.request_id,
            org_id=row.org_id,
            conversation_id=row.conversation_id,
            requester_id=row.requester_id,
            message_id=row.message_id,
            target_agent_id=row.target_agent_id,
            version=row.version,
            attempt=row.attempts,
            fencing_token=row.fencing_token,
        )

    # --- Lease của lượt xử lý (B3/B5) ---

    @staticmethod
    def _held(request_id: str, token: int):
        """Lượt `token` còn giữ lease của request (Spec 044): active, đúng token, lease khác NULL."""
        return (turn_requests.c.request_id == request_id, turn_requests.c.status == "active",
                turn_requests.c.fencing_token == token, turn_requests.c.lease_expires_at.is_not(None))

    def renew_lease(self, request_id: str, token: int, *, lease_seconds: float) -> bool:
        """Heartbeat: gia hạn lease của đúng lượt (fencing token); False nếu lượt đã bị reclaim/kết thúc."""
        with self._engine.begin() as conn:
            row = conn.execute(
                update(turn_requests)
                .where(*self._held(request_id, token))
                .values(lease_expires_at=func.now() + timedelta(seconds=lease_seconds))
                .returning(turn_requests.c.request_id)
            ).one_or_none()
        return row is not None

    def begin_pass(self, request_id: str, *, lease_seconds: float) -> int | None:
        """Mở lượt resume trên request active không ai giữ lease; trả fencing token của lượt mới. None nếu worker khác
        đang giữ hoặc lượt thử lại chưa tới giờ backoff (`next_attempt_at`)."""
        with self._engine.begin() as conn:
            row = conn.execute(
                update(turn_requests)
                .where(turn_requests.c.request_id == request_id, turn_requests.c.status == "active",
                       turn_requests.c.lease_expires_at.is_(None),
                       (turn_requests.c.next_attempt_at.is_(None)) | (turn_requests.c.next_attempt_at <= func.now()))
                .values(lease_expires_at=func.now() + timedelta(seconds=lease_seconds),
                        attempts=turn_requests.c.attempts + 1, next_attempt_at=None,
                        fencing_token=turn_requests.c.fencing_token + 1)
                .returning(turn_requests.c.fencing_token)
            ).one_or_none()
        return None if row is None else row.fencing_token

    def end_pass(self, request_id: str, token: int, *, reset_attempts: bool = True) -> bool:
        """Kết thúc lượt `token` ở điểm ổn định (run chờ human/children): nhả lease, slot giữ nguyên; False nếu lượt đã
        mất lease (Spec 044).

        `reset_attempts=False` khi lượt lỗi nhưng item còn resume được: lượt sau tính tiếp attempts.
        """
        values: dict[str, Any] = {"lease_expires_at": None}
        if reset_attempts:
            values["attempts"] = 0
            values["next_attempt_at"] = None
        with self._engine.begin() as conn:
            row = conn.execute(
                update(turn_requests)
                .where(*self._held(request_id, token))
                .values(**values)
                .returning(turn_requests.c.request_id)
            ).one_or_none()
        return row is not None

    def expired_request_ids(self, *, org_id: str | None = None, limit: int = 20) -> list[str]:
        """Request active có lease hết hạn (worker chết giữa lượt), request cũ trước."""
        statement = (
            select(turn_requests.c.request_id)
            .where(turn_requests.c.status == "active", turn_requests.c.lease_expires_at.is_not(None),
                   turn_requests.c.lease_expires_at < func.now())
            .order_by(turn_requests.c.created_seq)
            .limit(limit)
        )
        if org_id is not None:
            statement = statement.where(turn_requests.c.org_id == org_id)
        with self._engine.connect() as conn:
            return list(conn.execute(statement).scalars())

    @staticmethod
    def lock_for_recovery(conn: Connection, request_id: str, *, token: int | None = None,
                          expired: bool = False):
        """Khóa request active để xử lý lượt lỗi/lease hết hạn; None nếu điều kiện không còn đúng.

        `token`: chỉ khi lượt đó còn giữ lease (lượt lỗi trong tiến trình, Spec 044). `expired`: chỉ khi lease đã
        hết hạn — heartbeat kịp gia hạn trước khi khóa thì không reclaim. SKIP LOCKED để hai worker
        không cùng xử lý một request.
        """
        statement = (
            select(turn_requests)
            .where(turn_requests.c.request_id == request_id, turn_requests.c.status == "active")
            .with_for_update(skip_locked=True)
        )
        if token is not None:
            statement = statement.where(*TurnQueue._held(request_id, token))
        if expired:
            statement = statement.where(turn_requests.c.lease_expires_at.is_not(None),
                                        turn_requests.c.lease_expires_at < func.now())
        return conn.execute(statement).one_or_none()

    @staticmethod
    def requeue_locked(conn: Connection, request_id: str, *, retry_after_seconds: float = 0) -> None:
        """Đưa request về `queued` ở đúng vị trí FIFO cũ (giữ enqueue_sequence/created_seq).

        Lượt sau chạy lại từ đầu bằng run mới; `attempts` giữ nguyên để tính tới dead letter.
        `retry_after_seconds` > 0: không claim lại trước `now() + retry_after_seconds` (backoff).
        """
        TurnQueue._set_locked(conn, request_id, status="queued", run_id=None,
                              next_attempt_at=_after(retry_after_seconds))

    @staticmethod
    def fail_locked(conn: Connection, request_id: str, failure_code: str) -> None:
        """Dead letter: request `failed` kèm lý do, giải phóng slot của conversation."""
        TurnQueue._set_locked(conn, request_id, status="failed", failure_code=failure_code)

    @staticmethod
    def finish_locked(conn: Connection, request_id: str) -> None:
        TurnQueue._set_locked(conn, request_id, status="finished")

    @staticmethod
    def release_locked(conn: Connection, request_id: str, *, reset_attempts: bool = True,
                       retry_after_seconds: float = 0) -> None:
        """Run gốc đang chờ hợp lệ: chỉ nhả lease, không đổi status (slot giữ nguyên).

        Lượt resume lỗi (`reset_attempts=False`) được thử lại sau `retry_after_seconds` (backoff).
        """
        values: dict[str, Any] = {"lease_expires_at": None, "next_attempt_at": _after(retry_after_seconds)}
        if reset_attempts:
            values["attempts"] = 0
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id).values(**values))

    @staticmethod
    def _set_locked(conn: Connection, request_id: str, *, status: str, **values: Any) -> None:
        row = conn.execute(
            update(turn_requests)
            .where(turn_requests.c.request_id == request_id)
            .values(status=status, lease_expires_at=None, updated_at=func.now(),
                    version=turn_requests.c.version + 1, **values)
            .returning(turn_requests)
        ).one()
        append_event(
            conn,
            org_id=row.org_id,
            aggregate_type="request",
            aggregate_id=row.request_id,
            aggregate_version=row.version,
            event_type="request.status_changed",
            payload={"request_id": row.request_id, "conversation_id": row.conversation_id, "status": status},
            audience={"conversation_id": row.conversation_id},
            correlation_id=row.request_id,
        )

    def attach_run(self, request_id: str, run_id: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id).values(run_id=run_id))

    def cancel(self, *, org_id: str, request_id: str, expected_version: int) -> bool:
        """Chỉ hủy request còn queued và đúng version; False nếu đã bị claim/đổi version."""
        return self._transition(org_id, request_id, expected_version, frm="queued", to="cancelled")

    def finish(self, *, org_id: str, request_id: str, expected_version: int, fencing_token: int | None = None) -> bool:
        """Run terminal giải phóng slot để claim request kế tiếp. Trong lượt worker: chỉ khi lượt `fencing_token` còn
        giữ lease (Spec 044) — worker đã mất lease không giải phóng slot của lượt khác."""
        return self._transition(org_id, request_id, expected_version, frm="active", to="finished",
                                fencing_token=fencing_token)

    def _transition(self, org_id: str, request_id: str, expected_version: int, *, frm: str, to: str,
                    fencing_token: int | None = None) -> bool:
        held = () if fencing_token is None else self._held(request_id, fencing_token)
        with self._engine.begin() as conn:
            row = conn.execute(
                update(turn_requests)
                .where(
                    turn_requests.c.org_id == org_id,
                    turn_requests.c.request_id == request_id,
                    turn_requests.c.status == frm,
                    turn_requests.c.version == expected_version,
                    *held,
                )
                .values(status=to, updated_at=func.now(), version=turn_requests.c.version + 1,
                        lease_expires_at=None)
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
            if to == "finished":
                self.follow_up_late_guidance(conn, org_id, request_id)
        return True

    @staticmethod
    def follow_up_late_guidance(conn: Connection, org_id: str, request_id: str) -> list[str]:
        """Spec 049: chỉ dẫn của requester cho run gốc tới sau lượt model cuối (run đã xong mà chưa thấy:
        `guidance_revision > guidance_seen_revision`) không bị bỏ — mỗi tin chỉ dẫn chưa thấy thành một request `queued`
        mới (cùng requester, cùng agent, số việc `#n` mới) mở bằng chính tin đó (`messages.request_id` chuyển sang request
        mới), như tin gửi khi agent đã xong. Chỉ khi run gốc `succeeded` và không bị Dừng; request lỗi/hủy thì không.
        Trong transaction kết thúc request; trả các request_id đã tạo."""
        from persistence.audit import append_audit
        from persistence.run_steering import guidance_message_id
        from persistence.schema import runs

        request = conn.execute(select(turn_requests).where(
            turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id)).one_or_none()
        if request is None or request.run_id is None:
            return []
        root = conn.execute(select(runs.c.run_id, runs.c.status, runs.c.output, runs.c.parent_run_id,
                                   runs.c.guidance_revision, runs.c.guidance_seen_revision).where(
            runs.c.org_id == org_id, runs.c.run_id == request.run_id)).one_or_none()
        if (root is None or root.parent_run_id is not None or root.status != "succeeded"
                or root.guidance_revision <= root.guidance_seen_revision
                or ((root.output or {}).get("partial") or {}).get("reason") == "stopped_by_user"):
            return []
        ids = [guidance_message_id(root.run_id, revision)
               for revision in range(root.guidance_seen_revision + 1, root.guidance_revision + 1)]
        unseen = conn.execute(select(messages.c.message_id).where(
            messages.c.org_id == org_id, messages.c.message_id.in_(ids),
            messages.c.author_ref == request.requester_id, messages.c.request_id == request_id,
        ).order_by(messages.c.sequence)).scalars().all()
        if not unseen:
            return []
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.org_id == org_id, conversations.c.conversation_id == request.conversation_id)
            .with_for_update()).one()
        enqueue_seq = TurnQueue._next(conn, turn_requests.c.enqueue_sequence, turn_requests.c.conversation_id,
                                      request.conversation_id)
        task_number = (conn.execute(select(func.max(turn_requests.c.task_number)).where(
            turn_requests.c.org_id == org_id, turn_requests.c.conversation_id == request.conversation_id)
        ).scalar() or 0) + 1
        approval_mode = effective_approval_mode(conn, org_id, request.requester_id)
        created: list[str] = []
        for offset, message_id in enumerate(unseen):
            follow_up = _new_id("req")
            conn.execute(insert(turn_requests).values(
                request_id=follow_up, org_id=org_id, conversation_id=request.conversation_id,
                requester_id=request.requester_id, enqueue_sequence=enqueue_seq + offset, message_id=message_id,
                target_agent_id=request.target_agent_id, approval_mode=approval_mode,
                task_number=task_number + offset))
            conn.execute(update(messages).where(messages.c.org_id == org_id, messages.c.message_id == message_id)
                         .values(request_id=follow_up))
            audience = {"conversation_id": request.conversation_id}
            append_event(conn, org_id=org_id, aggregate_type="request", aggregate_id=follow_up, aggregate_version=0,
                         event_type="request.status_changed",
                         payload={"request_id": follow_up, "conversation_id": request.conversation_id,
                                  "status": "queued"},
                         audience=audience, correlation_id=request_id)
            append_audit(conn, org_id=org_id, actor_id=request.requester_id, event="run.guidance_follow_up",
                         resource_type="request", resource_id=follow_up, decision="queued", run_id=root.run_id,
                         agent_id=request.target_agent_id, reason_code="guidance_after_final_turn")
            created.append(follow_up)
        return created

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
        # Receipt ghi trước sửa đổi 04/10/2026 chỉ có `request_id`.
        request_ids = tuple(ref.get("request_ids") or ([ref["request_id"]] if ref.get("request_id") else []))
        return EnqueueResult(ref.get("request_id"), ref["message_id"], ref["conversation_id"], replayed=True,
                             request_ids=request_ids)
