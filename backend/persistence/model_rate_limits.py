"""Bộ giới hạn TPM dùng chung trên PostgreSQL (Spec 051 §5): `RateLimiter` cho nhiều process worker (Spec 029) và nhiều
thread dispatch trong một process (`CAI_DISPATCH_MAX_CONCURRENCY`); không thêm hạ tầng mới.

Mỗi lần đặt chỗ là một transaction: khóa dòng bucket (`FOR UPDATE`), tính mức hiện tại (đầy lại tuyến tính
`capacity`/phút từ `refreshed_at`), trừ nhu cầu của người chờ đứng trước (ưu tiên cao hơn, hoặc cùng ưu tiên mà đến
trước) rồi `UPDATE … WHERE còn đủ … RETURNING`. Không đủ → ghi/giữ nhu cầu của người chờ (thứ tự đến giữ nguyên) và trả
số giây nên chờ. Không ghi gì về run: không kiểm fence (không phải trạng thái cây run).

`clock` (test): hàm trả thời điểm hiện tại (datetime có múi giờ) thay cho `clock_timestamp()` của DB.
"""

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta

from sqlalchemy import Engine, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from harness.runtime.provider_errors import RateHeaders
from harness.runtime.rate_limit import WAITER_TTL_SECONDS, Reservation, log_overadmission, refill, wait_for
from persistence.schema import model_rate_buckets, model_rate_waiters

logger = logging.getLogger("cai.rate_limit")

# ID cấu hình của khóa deployment (tên biến môi trường); không lưu khóa hay hash của khóa.
DEPLOYMENT_KEY_ID = "OPENAI_API_KEY"

_AHEAD = text(
    """
    SELECT COALESCE(SUM(tokens), 0) FROM model_rate_waiters
    WHERE key_id = :key AND model = :model AND holder <> :holder AND expires_at > :now
      AND (priority < :priority OR (priority = :priority AND (CAST(:seq AS bigint) IS NULL OR seq < :seq)))
    """
)


# Đặt chỗ nguyên tử: mức hiện tại tính trong câu lệnh (đầy lại theo thời gian), chỉ cấp khi mức trừ nhu cầu của người chờ
# đứng trước còn đủ.
_LEVEL = ("LEAST(capacity, available + capacity * GREATEST(0, EXTRACT(EPOCH FROM (CAST(:now AS timestamptz) "
          "- refreshed_at))) / 60.0)")
_GRANT = text(
    f"""
    UPDATE model_rate_buckets
    SET available = {_LEVEL} - :cost, refreshed_at = CAST(:now AS timestamptz), updated_at = now()
    WHERE key_id = :key AND model = :model AND capacity IS NOT NULL AND {_LEVEL} - :ahead >= :cost
    RETURNING available
    """
)


class PgModelRateLimiter:
    """`RateLimiter` bền; `limits`: trần theo model (`CAI_MODEL_TPM_LIMITS`) — header provider chỉ hạ được trần này,
    không nâng quá; model không khai thì học từ header."""

    def __init__(self, engine: Engine, *, key_id: str = DEPLOYMENT_KEY_ID, limits: Mapping[str, int] | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        self._engine = engine
        self._key = key_id
        self._limits = dict(limits or {})
        self._clock = clock

    def for_key(self, key_id: str) -> "PgModelRateLimiter":
        """Bucket của một khóa khác (khóa riêng của org, Spec 121 §5): trần học từ header provider, không dùng trần env
        (trần env mô tả khóa deployment). Không lưu khóa: `key_id` là id cấu hình (`byok:<org>:<provider>`)."""
        return PgModelRateLimiter(self._engine, key_id=key_id, clock=self._clock)

    def _now(self, conn) -> datetime:
        if self._clock is not None:
            return self._clock()
        return conn.execute(select(func.clock_timestamp())).scalar_one()

    def _locked(self, conn, model: str, now: datetime):
        capacity = self._limits.get(model)
        conn.execute(pg_insert(model_rate_buckets).values(
            key_id=self._key, model=model, capacity=capacity, available=float(capacity or 0), refreshed_at=now,
        ).on_conflict_do_nothing(index_elements=[model_rate_buckets.c.key_id, model_rate_buckets.c.model]))
        return conn.execute(select(model_rate_buckets).where(
            model_rate_buckets.c.key_id == self._key, model_rate_buckets.c.model == model).with_for_update()).one()

    @staticmethod
    def _level(row, now: datetime) -> float:
        if row.capacity is None:
            return 0.0
        return refill(float(row.available), int(row.capacity), (now - row.refreshed_at).total_seconds())

    def reserve(self, model: str, tokens: int, *, holder: str, priority: int) -> Reservation | float:
        with self._engine.begin() as conn:
            now = self._now(conn)
            row = self._locked(conn, model, now)
            if row.capacity is None:
                return Reservation(model=model, tokens=0)
            capacity = int(row.capacity)
            cost = min(max(0, int(tokens)), capacity)
            level = self._level(row, now)
            mine = conn.execute(select(model_rate_waiters.c.seq).where(
                model_rate_waiters.c.key_id == self._key, model_rate_waiters.c.model == model,
                model_rate_waiters.c.holder == holder, model_rate_waiters.c.expires_at > now)).scalar_one_or_none()
            ahead = float(conn.execute(_AHEAD, {"key": self._key, "model": model, "holder": holder, "now": now,
                                                "priority": priority, "seq": mine}).scalar_one())
            granted = conn.execute(_GRANT, {"key": self._key, "model": model, "now": now, "ahead": ahead,
                                            "cost": cost}).first()
            if granted is not None:
                conn.execute(delete(model_rate_waiters).where(
                    model_rate_waiters.c.key_id == self._key, model_rate_waiters.c.model == model,
                    model_rate_waiters.c.holder == holder))
                logger.debug("bucket TPM %s: cấp %d token cho %s (mức %.0f → %.0f, người chờ phía trước %.0f)", model,
                             cost, holder, level, float(granted.available), ahead)
                return Reservation(model=model, tokens=cost)
            # Ghi/gia hạn nhu cầu; người chờ cũ giữ `seq` (thứ tự đến), người chờ đã hết hạn nhận `seq` mới.
            expires = now + timedelta(seconds=WAITER_TTL_SECONDS)
            if mine is None:
                conn.execute(delete(model_rate_waiters).where(
                    model_rate_waiters.c.key_id == self._key, model_rate_waiters.c.model == model,
                    model_rate_waiters.c.holder == holder))
                conn.execute(model_rate_waiters.insert().values(
                    key_id=self._key, model=model, holder=holder, tokens=cost, priority=priority, expires_at=expires))
            else:
                conn.execute(update(model_rate_waiters).where(
                    model_rate_waiters.c.key_id == self._key, model_rate_waiters.c.model == model,
                    model_rate_waiters.c.holder == holder).values(tokens=cost, priority=priority, expires_at=expires))
            return wait_for(cost + ahead - level, capacity)

    def withdraw(self, model: str, *, holder: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(delete(model_rate_waiters).where(
                model_rate_waiters.c.key_id == self._key, model_rate_waiters.c.model == model,
                model_rate_waiters.c.holder == holder))

    def settle(self, reservation: Reservation, used_tokens: int | None) -> None:
        if reservation.tokens <= 0 or used_tokens is None:
            return  # lời gọi lỗi: provider vẫn tính phần đã đặt
        with self._engine.begin() as conn:
            now = self._now(conn)
            row = self._locked(conn, reservation.model, now)
            if row.capacity is None:
                return
            level = min(float(row.capacity), self._level(row, now) + reservation.tokens - int(used_tokens))
            conn.execute(update(model_rate_buckets).where(
                model_rate_buckets.c.key_id == self._key, model_rate_buckets.c.model == reservation.model,
            ).values(available=level, refreshed_at=now, updated_at=func.now()))

    def observe(self, model: str, headers: RateHeaders) -> None:
        if headers.empty:
            return
        with self._engine.begin() as conn:
            now = self._now(conn)
            row = self._locked(conn, model, now)
            capacity = int(headers.limit_tokens) if headers.limit_tokens else row.capacity
            if capacity is not None and model in self._limits:  # env là trần: header chỉ hạ được, không nâng quá env
                capacity = min(capacity, self._limits[model])
            if capacity is None:
                return
            level = float(capacity) if row.capacity is None else self._level(row, now)
            if headers.remaining_tokens is not None:
                if row.capacity is not None:  # vừa học trần thì chưa có sổ để so
                    log_overadmission(model, level, headers.remaining_tokens)
                level = min(level, float(headers.remaining_tokens))  # không coi còn nhiều hơn provider báo
            conn.execute(update(model_rate_buckets).where(
                model_rate_buckets.c.key_id == self._key, model_rate_buckets.c.model == model,
            ).values(capacity=capacity, available=min(level, float(capacity)), refreshed_at=now,
                     updated_at=func.now()))

    # Đọc cho test/báo cáo.
    def level(self, model: str) -> float:
        with self._engine.begin() as conn:
            now = self._now(conn)
            row = self._locked(conn, model, now)
            return self._level(row, now)
