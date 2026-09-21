"""Sequence chung cho notification của approval và handoff trong transaction caller."""

from sqlalchemy import Connection, func, select, text

from persistence.schema import notifications


def next_notification_sequence(conn: Connection, org_id: str, recipient_id: str) -> int:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                 {"key": f"ntf:{org_id}:{recipient_id}"})
    current = conn.execute(select(func.max(notifications.c.sequence)).where(
        notifications.c.org_id == org_id, notifications.c.recipient_id == recipient_id,
    )).scalar()
    return (current or 0) + 1
