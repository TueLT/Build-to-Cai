"""Outbox: ghi event cùng transaction với mutation, rồi phát theo delivery order (Spec 003 §5–§6).

**Ghi** (`append_event`): chỉ nhận Connection đang trong transaction của caller, không tự mở
transaction riêng, để event không thể commit mà thiếu mutation hoặc ngược lại.

**Phát** (`OutboxDispatcher`): gán `delivery_seq` SAU khi event đã commit. Dispatcher chạy ở
transaction riêng nên chỉ nhìn thấy row đã commit; vì vậy thứ tự delivery là thứ tự *commit*
chứ không phải thứ tự bắt đầu transaction hay `created_at`. Đây là điều Spec 003 §6 yêu cầu:
"không dùng max sequence/auto-increment cấp trước commit làm watermark vì transaction có thể
commit đảo thứ tự".

Vì sao phải có `pg_advisory_xact_lock`: nếu hai dispatcher gán số đồng thời, reader có thể thấy
`delivery_seq = 3` đã commit trong khi 1–2 còn trong transaction chưa commit; cursor nhảy qua 3
rồi 1–2 xuất hiện sau sẽ bị bỏ sót vĩnh viễn. Advisory lock ở mức transaction bắt các đợt gán
phải nối tiếp nhau, và PostgreSQL chỉ nhả lock *sau* khi transaction đã hiển thị với backend
khác (ProcArrayEndTransaction chạy trước khi giải phóng lock). Nhờ đó: thấy `delivery_seq = N`
đã commit ⇒ mọi seq < N cũng đã commit ⇒ reader đọc `delivery_seq > cursor` không bao giờ hở.

`FOR UPDATE SKIP LOCKED` giữ lại để dispatcher không kẹt sau row đang bị writer khác khóa;
row bị bỏ qua sẽ được gán ở lượt sau (dispatcher gọi định kỳ là đủ).
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, Row, func, insert, select, text

from persistence.schema import outbox_events
from persistence.tenancy import system_scope

SCHEMA_VERSION = "1"

# Khóa advisory cho toàn bộ việc gán delivery_seq (một không gian seq cho cả instance).
DELIVERY_LOCK_KEY = 4_811_926_305_140_001


def append_event(
    conn: Connection,
    *,
    org_id: str,
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    payload: dict[str, Any],
    audience: dict[str, Any],
    correlation_id: str,
    aggregate_version: int | None = None,
    causation_id: str | None = None,
) -> str:
    if not conn.in_transaction():
        raise RuntimeError("append_event phải chạy trong transaction của business mutation")
    event_id = f"evt_{uuid.uuid4().hex}"
    conn.execute(
        insert(outbox_events).values(
            event_id=event_id,
            org_id=org_id,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_version=aggregate_version,
            event_type=event_type,
            schema_version=SCHEMA_VERSION,
            payload=payload,
            audience=audience,
            correlation_id=correlation_id,
            causation_id=causation_id,
        )
    )
    return event_id


_LOCK_SQL = text("SELECT pg_advisory_xact_lock(:lock_key)")

# Đánh số liên tiếp từ max hiện tại. Subquery max là InitPlan chạy một lần trên snapshot đầu
# câu lệnh, nên cả lô nhận số liền nhau và không đụng số của lô trước.
_DISPATCH_SQL = text(
    """
    WITH picked AS (
        SELECT event_id,
               row_number() OVER (ORDER BY created_seq) AS offset_in_batch
        FROM (
            SELECT event_id, created_seq
            FROM outbox_events
            WHERE delivery_seq IS NULL
            ORDER BY created_seq
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
        ) AS candidates
    )
    UPDATE outbox_events o
    SET delivery_seq = (SELECT coalesce(max(delivery_seq), 0) FROM outbox_events) + picked.offset_in_batch,
        dispatched_at = now()
    FROM picked
    WHERE o.event_id = picked.event_id
    RETURNING o.event_id
    """
)


class OutboxDispatcher:
    """Gán delivery_seq cho event đã commit; gọi định kỳ trong worker loop là đủ."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def dispatch_once(self, *, batch_size: int) -> int:
        """Số event được gán seq ở lượt này; 0 nghĩa là không còn event chờ phát.

        Luôn ở phạm vi hệ thống, kể cả khi gọi từ lượt của một run (phát ngay sau commit): `delivery_seq` là một dãy chung
        của cả instance, đếm trong một tenant sẽ cấp trùng số (Spec 110). Chỉ gán số, không trả dữ liệu cho người gọi."""
        if batch_size < 1:
            raise ValueError("batch_size phải >= 1")
        with system_scope("outbox: gán delivery_seq cho event của mọi org"), self._engine.begin() as conn:
            # Lock trước, trong cùng transaction: đợt gán sau chỉ bắt đầu khi đợt trước đã commit.
            conn.execute(_LOCK_SQL, {"lock_key": DELIVERY_LOCK_KEY})
            dispatched = conn.execute(_DISPATCH_SQL, {"batch_size": batch_size}).all()
        return len(dispatched)

    def drain(self, *, batch_size: int) -> int:
        """Gán hết event đang chờ; dùng cho test và cho lượt khởi động lại sau crash."""
        total = 0
        while (count := self.dispatch_once(batch_size=batch_size)) > 0:
            total += count
        return total


def stream_head(engine: Engine, *, org_id: str) -> int:
    """delivery_seq lớn nhất đã phát của org; 0 khi chưa có event nào."""
    with engine.connect() as conn:
        return _scalar_seq(conn, org_id=org_id)


def expired_below(engine: Engine, *, org_id: str, cutoff: datetime) -> int:
    """delivery_seq cao nhất đã ra khỏi retention window; cursor nhỏ hơn giá trị này là quá hạn.

    Tuần 1 chưa có job xóa event; tham số retention chỉ quyết định cursor còn dùng được hay
    không (giá trị thật thuộc T08).
    """
    with engine.connect() as conn:
        value = conn.execute(
            select(func.coalesce(func.max(outbox_events.c.delivery_seq), 0)).where(
                outbox_events.c.org_id == org_id,
                outbox_events.c.delivery_seq.isnot(None),
                outbox_events.c.dispatched_at < cutoff,
            )
        ).scalar_one()
    return int(value)


def read_after(engine: Engine, *, org_id: str, after_seq: int, limit: int) -> Sequence[Row[Any]]:
    """Event đã phát của org có delivery_seq > cursor, theo đúng delivery order.

    Chưa lọc quyền: việc lọc theo viewer hiện tại do task_services.stream làm.
    """
    if limit < 1:
        raise ValueError("limit phải >= 1")
    with engine.connect() as conn:
        return conn.execute(
            select(outbox_events)
            .where(
                outbox_events.c.org_id == org_id,
                outbox_events.c.delivery_seq.isnot(None),
                outbox_events.c.delivery_seq > after_seq,
            )
            .order_by(outbox_events.c.delivery_seq)
            .limit(limit)
        ).all()


def _scalar_seq(conn: Connection, *, org_id: str) -> int:
    value = conn.execute(
        select(func.coalesce(func.max(outbox_events.c.delivery_seq), 0)).where(
            outbox_events.c.org_id == org_id
        )
    ).scalar_one()
    return int(value)
