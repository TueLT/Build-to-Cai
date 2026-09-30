"""Worker leader qua advisory lock phiên của PostgreSQL (Spec 029 §1).

Khi chạy nhiều process worker, vài việc định kỳ chỉ chạy ở một chỗ: process nào giữ được advisory lock
`WORKER_LEADER_LOCK_KEY` trên một connection riêng là leader, giữ tới khi process dừng hoặc connection đứt
(PostgreSQL tự nhả lock khi session kết thúc, process khác nhận lại ở lượt sau). Không dựa vào số thứ tự
process. Việc an toàn khi chạy song song (claim, reclaim, resume, routine tick, outbox) không cần leader.
"""

import logging

from sqlalchemy import Connection, Engine, text

logger = logging.getLogger("cai.worker")

# Khóa riêng của leader worker; khác `DELIVERY_LOCK_KEY` của outbox (khóa theo transaction).
WORKER_LEADER_LOCK_KEY = 4_811_926_305_140_002


class WorkerLeader:
    def __init__(self, engine: Engine, *, key: int = WORKER_LEADER_LOCK_KEY) -> None:
        self._engine = engine
        self._key = key
        self._conn: Connection | None = None

    def is_leader(self) -> bool:
        """True khi process này đang giữ lock; chưa giữ thì thử nhận (không chờ). Lỗi DB → False, thử lại sau."""
        if self._conn is not None:
            try:
                self._conn.execute(text("SELECT 1"))
                return True
            except Exception:
                logger.warning("mất connection giữ khóa leader; thử nhận lại ở lượt sau")
                self._drop()
                return False
        try:
            conn = self._engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        except Exception:
            logger.exception("không mở được connection cho khóa leader")
            return False
        try:
            acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": self._key}).scalar())
        except Exception:
            logger.exception("thử nhận khóa leader lỗi")
            conn.close()
            return False
        if not acquired:
            conn.close()
            return False
        self._conn = conn
        logger.info("worker này là leader (việc định kỳ chỉ chạy một chỗ)")
        return True

    def release(self) -> None:
        if self._conn is None:
            return
        try:
            self._conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": self._key})
        except Exception:
            logger.exception("nhả khóa leader lỗi (session kết thúc cũng nhả)")
        self._drop()

    def _drop(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        try:
            conn.invalidate()  # không trả connection còn giữ lock về pool
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
