"""Sinh hiệu của process worker trên ECS (Spec 103 §3–§4): nhịp sống cho health check và metric hàng đợi.

- `progress()` được vòng worker gọi mỗi bước; thread nền ghi heartbeat (observability.heartbeat) mỗi
  `HEARTBEAT_INTERVAL` giây **chỉ khi** vòng còn tiến trong `stall_seconds` (mặc định bằng lease của request): vòng treo
  thì file cũ dần và ECS thay task.
- `emit_metrics_if_due()` (leader, mỗi `METRICS_INTERVAL` giây, khi `CAI_WORKER_METRICS_ENABLED=true`): ghi EMF
  `QueuedRequests`, `OldestQueuedRequestAgeSeconds`, `ActiveRequests`, `ClaimableRequests` và các nguồn đăng ký thêm
  (`add_source`, vd outbox email). `ClaimableRequests` chỉ đếm request worker rảnh claim được ngay (đầu hàng của
  requester còn dưới trần active, Spec 062 §4): autoscaling của worker dựa trên `ActiveRequests + ClaimableRequests`
  (Spec 104 §6), không tính request đang chờ trần của chính requester.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable, Mapping

from sqlalchemy import text

from observability import heartbeat, metrics
from persistence.tenancy import system_scope
from runtime_config import max_active_requests_per_requester

logger = logging.getLogger("cai.worker")
HEARTBEAT_INTERVAL = 15.0
METRICS_INTERVAL = 60.0

# Request trên mọi org (hoặc một org cho test): chờ worker (đủ điều kiện thời gian), tuổi tính từ lúc tạo; đang chạy;
# claim được ngay theo cùng điều kiện với `TurnQueue.claim_next`.
_QUEUE_SQL = text(
    """
    SELECT
      (SELECT count(*) FROM turn_requests r
        WHERE r.status = 'queued' AND (r.next_attempt_at IS NULL OR r.next_attempt_at <= now())
          AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)) AS queued,
      (SELECT coalesce(extract(epoch FROM now() - min(r.created_at)), 0) FROM turn_requests r
        WHERE r.status = 'queued' AND (r.next_attempt_at IS NULL OR r.next_attempt_at <= now())
          AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)) AS oldest_seconds,
      (SELECT count(*) FROM turn_requests r
        WHERE r.status = 'active' AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)) AS active,
      (SELECT count(*) FROM turn_requests r
        WHERE r.status = 'queued' AND (r.next_attempt_at IS NULL OR r.next_attempt_at <= now())
          AND (CAST(:org_id AS text) IS NULL OR r.org_id = :org_id)
          AND (SELECT count(*) FROM turn_requests a
               WHERE a.org_id = r.org_id AND a.conversation_id = r.conversation_id
                 AND a.requester_id = r.requester_id AND a.status = 'active') < :max_active
          AND r.enqueue_sequence = (
               SELECT min(q.enqueue_sequence) FROM turn_requests q
               WHERE q.org_id = r.org_id AND q.conversation_id = r.conversation_id
                 AND q.requester_id = r.requester_id AND q.status = 'queued')) AS claimable
    """
)


def queue_metrics(conn, *, org_id: str | None = None, max_active: int | None = None) -> dict[str, float]:
    if max_active is None:
        max_active = max_active_requests_per_requester()
    row = conn.execute(_QUEUE_SQL, {"org_id": org_id, "max_active": max_active}).one()
    return {"QueuedRequests": float(row.queued), "OldestQueuedRequestAgeSeconds": float(row.oldest_seconds),
            "ActiveRequests": float(row.active), "ClaimableRequests": float(row.claimable)}


class WorkerVitals:
    def __init__(self, engine, stop: threading.Event, *, stall_seconds: float = 600.0, environ=None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._engine = engine
        self._stop = stop
        self._stall = stall_seconds
        self._environ = environ
        self._clock = clock
        self._last_progress = clock()
        self._last_metrics: float | None = None
        self._sources: list[Callable[[object], Mapping[str, float]]] = [queue_metrics]
        self._units = {"OldestQueuedRequestAgeSeconds": "Seconds"}
        self._thread: threading.Thread | None = None

    def add_source(self, source: Callable[[object], Mapping[str, float]], units: Mapping[str, str] | None = None) -> None:
        self._sources.append(source)
        self._units.update(units or {})

    def progress(self) -> None:
        self._last_progress = self._clock()

    def healthy(self) -> bool:
        return self._clock() - self._last_progress <= self._stall

    def beat_once(self) -> bool:
        if not self.healthy():
            return False
        try:
            heartbeat.beat(self._environ)
        except OSError:
            logger.warning("không ghi được heartbeat của worker", exc_info=True)
            return False
        return True

    def start(self) -> None:
        if not (self._environ or os.environ).get(heartbeat.FILE_ENV):
            return
        self.beat_once()

        def loop() -> None:
            while not self._stop.wait(HEARTBEAT_INTERVAL):
                if not self.beat_once():
                    logger.warning("vòng worker không tiến trong %ss; ngừng ghi heartbeat", int(self._stall))

        self._thread = threading.Thread(target=loop, name="cai-worker-heartbeat", daemon=True)
        self._thread.start()

    def emit_metrics_if_due(self, *, stream=None) -> bool:
        if not metrics.metrics_enabled(self._environ):
            return False
        now = self._clock()
        if self._last_metrics is not None and now - self._last_metrics < METRICS_INTERVAL:
            return False
        self._last_metrics = now
        values: dict[str, float] = {}
        # Spec 110: số đo của cả deployment (mọi org), không trả dữ liệu của org nào ra ngoài.
        with system_scope("worker vitals: đếm hàng đợi của mọi org"), self._engine.connect() as conn:
            for source in self._sources:
                values.update(source(conn))
        metrics.emit(values, units=self._units, stream=stream)
        return True

    def join(self, timeout: float = 1.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout)
