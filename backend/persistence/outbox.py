"""Ghi outbox event trong cùng transaction với business mutation (Spec 003 §5).

Chỉ nhận Connection đang trong transaction của caller: không tự mở transaction riêng, để event
không thể commit mà thiếu mutation hoặc ngược lại. Dispatcher/SSE replay thuộc task khác.
"""

import uuid
from typing import Any

from sqlalchemy import Connection, insert

from persistence.schema import outbox_events

SCHEMA_VERSION = "1"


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
