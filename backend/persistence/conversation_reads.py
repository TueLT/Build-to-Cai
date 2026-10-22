"""Đã đọc tới đâu trong hội thoại (Spec 140 §6, AC-3): bảng `conversation_reads` theo `(org_id, conversation_id, principal_id)`."""
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from persistence.schema import conversation_reads, messages


def mark_read(conn, org_id: str, conversation_id: str, principal_id: str, through_sequence: int) -> dict[str, Any]:
    """Đẩy mốc đã đọc lên `through_sequence` (không lùi: hai tab gửi lệch thứ tự vẫn giữ mốc lớn hơn); trả dòng sau khi ghi."""
    statement = insert(conversation_reads).values(org_id=org_id, conversation_id=conversation_id,
                                                  principal_id=principal_id, last_read_sequence=through_sequence)
    statement = statement.on_conflict_do_update(
        index_elements=[conversation_reads.c.org_id, conversation_reads.c.conversation_id, conversation_reads.c.principal_id],
        set_={"last_read_sequence": func.greatest(conversation_reads.c.last_read_sequence,
                                                  statement.excluded.last_read_sequence),
              "read_at": func.now()},
    ).returning(conversation_reads)
    return dict(conn.execute(statement).one()._mapping)


def unread_conversation_ids(conn, org_id: str, principal_id: str, conversation_ids: list[str]) -> set[str]:
    """Hội thoại có tin của người khác (agent, người được hỏi) ở luồng chính sau mốc đã đọc của `principal_id`; không có
    mốc = chưa đọc gì. Tin của chính mình không tính."""
    if not conversation_ids:
        return set()
    marks = dict(conn.execute(select(conversation_reads.c.conversation_id, conversation_reads.c.last_read_sequence).where(
        conversation_reads.c.org_id == org_id, conversation_reads.c.principal_id == principal_id,
        conversation_reads.c.conversation_id.in_(conversation_ids))).all())
    latest = conn.execute(select(messages.c.conversation_id, func.max(messages.c.sequence)).where(
        messages.c.org_id == org_id, messages.c.conversation_id.in_(conversation_ids),
        messages.c.author_ref != principal_id, messages.c.thread_id.is_(None),
    ).group_by(messages.c.conversation_id)).all()
    return {conversation_id for conversation_id, sequence in latest if sequence > marks.get(conversation_id, -1)}
