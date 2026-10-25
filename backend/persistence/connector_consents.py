"""Đồng ý cho agent dùng tài khoản riêng (Spec 164 §1–§2) trên PostgreSQL.

- `always`: tới khi người đó thu hồi; `agent_id` NULL = mọi agent.
- `once`: gắn hội thoại, hết hạn sau `ONCE_TTL`. Lượt đầu tiên **do chính người đó gửi sau khi cho phép** trong hội thoại đó
  (không phải lượt của routine) dùng nó thì ghi `request_id`; cả cây run của lượt ấy dùng tiếp, lượt khác thì không.

Gateway gọi `allowed` (qua `consent_checker` của runner) trước khi gọi server bằng tài khoản riêng. Không có token hay dữ liệu
của nhà cung cấp ở đây.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import and_, delete, func, or_, select, update

from persistence.schema import connector_consents, routine_occurrences, runs, turn_requests

ONCE_TTL = timedelta(minutes=30)


@dataclass(frozen=True)
class Turn:
    """Lượt (turn request) của một run: chỗ đồng ý `once` được dùng."""

    request_id: str
    conversation_id: str
    requester_id: str
    created_at: datetime
    unattended: bool  # lượt do routine mở (lịch, webhook, việc tiếp nối): không dùng được `once`


def _root_request_id(conn, run_id: str) -> str | None:
    """Lượt của run: run con có thể không ghi `request_id`, đi lên run cha tới run gốc."""
    seen: set[str] = set()
    current: str | None = run_id
    while current is not None and current not in seen:
        seen.add(current)
        row = conn.execute(select(runs.c.request_id, runs.c.parent_run_id).where(runs.c.run_id == current)).first()
        if row is None:
            return None
        if row.request_id:
            return row.request_id
        current = row.parent_run_id
    return None


def turn_of_run(conn, run_id: str) -> Turn | None:
    request_id = _root_request_id(conn, run_id)
    if not request_id:
        return None
    row = conn.execute(select(turn_requests.c.conversation_id, turn_requests.c.requester_id, turn_requests.c.created_at)
                       .where(turn_requests.c.request_id == request_id)).first()
    if row is None:
        return None
    unattended = conn.execute(select(routine_occurrences.c.occurrence_id)
                              .where(routine_occurrences.c.request_id == request_id).limit(1)).first() is not None
    return Turn(request_id, row.conversation_id, row.requester_id, row.created_at, unattended)


def allowed(conn, *, org_id: str, principal_id: str, connector_id: str, agent_id: str, turn: Turn | None) -> bool:
    """Có đồng ý cho (người, connector, agent) ở lượt này không; `once` chưa dùng thì gắn vào lượt (cần transaction)."""
    base = and_(connector_consents.c.org_id == org_id, connector_consents.c.principal_id == principal_id,
                connector_consents.c.connector_id == connector_id)
    standing = conn.execute(select(connector_consents.c.consent_id).where(
        base, connector_consents.c.scope == "always",
        or_(connector_consents.c.agent_id.is_(None), connector_consents.c.agent_id == agent_id)).limit(1)).first()
    if standing is not None:
        return True
    if turn is None:
        return False
    once = and_(base, connector_consents.c.scope == "once", connector_consents.c.agent_id == agent_id)
    if conn.execute(select(connector_consents.c.consent_id).where(
            once, connector_consents.c.request_id == turn.request_id).limit(1)).first() is not None:
        return True
    if turn.unattended or turn.requester_id != principal_id:
        return False
    candidate = (select(connector_consents.c.consent_id).where(
        once, connector_consents.c.request_id.is_(None), connector_consents.c.conversation_id == turn.conversation_id,
        connector_consents.c.expires_at > func.now(), connector_consents.c.created_at <= turn.created_at)
        .order_by(connector_consents.c.created_at).limit(1).with_for_update(skip_locked=True).scalar_subquery())
    claimed = conn.execute(update(connector_consents).where(connector_consents.c.consent_id == candidate)
                           .values(request_id=turn.request_id).returning(connector_consents.c.consent_id)).first()
    return claimed is not None


def grant(conn, *, org_id: str, principal_id: str, connector_id: str, agent_id: str | None, scope: str,
          conversation_id: str | None, now: datetime | None = None) -> tuple[dict, bool]:
    """(dòng đồng ý, mới tạo?). `always` trùng (người, connector, agent | mọi agent) trả dòng có sẵn."""
    if scope == "always":
        existing = conn.execute(select(connector_consents).where(
            connector_consents.c.org_id == org_id, connector_consents.c.principal_id == principal_id,
            connector_consents.c.connector_id == connector_id, connector_consents.c.scope == "always",
            connector_consents.c.agent_id.is_(None) if agent_id is None else connector_consents.c.agent_id == agent_id,
        )).mappings().first()
        if existing is not None:
            return dict(existing), False
    current = now or datetime.now(timezone.utc)
    row = {"consent_id": f"ccon_{uuid4().hex}", "org_id": org_id, "principal_id": principal_id,
           "connector_id": connector_id, "agent_id": agent_id, "scope": scope,
           "conversation_id": conversation_id if scope == "once" else None, "request_id": None,
           "expires_at": current + ONCE_TTL if scope == "once" else None}
    created = conn.execute(connector_consents.insert().values(**row).returning(connector_consents)).mappings().one()
    return dict(created), True


def standing(conn, *, org_id: str, principal_id: str) -> list[dict]:
    """Đồng ý `always` của một người, connector rồi mới nhất trước."""
    return [dict(row) for row in conn.execute(select(connector_consents).where(
        connector_consents.c.org_id == org_id, connector_consents.c.principal_id == principal_id,
        connector_consents.c.scope == "always",
    ).order_by(connector_consents.c.connector_id, connector_consents.c.created_at.desc())).mappings()]


def once_in_conversation(conn, *, org_id: str, principal_id: str, conversation_id: str, limit: int = 50) -> list[dict]:
    """Đồng ý `once` của một người trong hội thoại, đã dùng hay chưa, mới nhất trước (thẻ đã trả lời thì không vẽ lại)."""
    return [dict(row) for row in conn.execute(select(connector_consents).where(
        connector_consents.c.org_id == org_id, connector_consents.c.principal_id == principal_id,
        connector_consents.c.scope == "once", connector_consents.c.conversation_id == conversation_id,
    ).order_by(connector_consents.c.created_at.desc()).limit(limit)).mappings()]


def revoke(conn, *, org_id: str, principal_id: str, consent_id: str | None = None) -> list[dict]:
    """Xóa đồng ý của chính người đó (một, hoặc mọi đồng ý khi không có `consent_id`); trả các dòng đã xóa."""
    statement = delete(connector_consents).where(connector_consents.c.org_id == org_id,
                                                 connector_consents.c.principal_id == principal_id)
    if consent_id is not None:
        statement = statement.where(connector_consents.c.consent_id == consent_id)
    return [dict(row) for row in conn.execute(statement.returning(connector_consents)).mappings()]
