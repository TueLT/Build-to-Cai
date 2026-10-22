"""Spec 096 §1–§2: thông báo có việc đi kèm tự đánh dấu đã đọc khi việc đó đóng.

Dọn lúc đọc (danh sách, đếm) thay vì móc vào từng chỗ đổi trạng thái: luôn đúng với mọi đường đóng việc (duyệt, hết hạn,
hủy, trả lời, run dừng), không thêm cột. Mỗi loại một câu UPDATE, chỉ trên thông báo chưa đọc của một người nhận.
"""

from sqlalchemy import Connection, String, cast, exists, func, not_, text, update

from persistence.schema import conversation_reads, notifications, proposals, runs, tasks, tickets

_TERMINAL_RUN = ("succeeded", "failed", "cancelled")
_CLOSED_TASK = ("completed", "failed", "cancelled")
_CLOSED_TICKET = ("resolved", "rejected")


def _approval_closed():
    """`approval.requested` (target = proposal): không còn revision `pending` chưa hết hạn mà run còn chạy. Run đã kết thúc
    tính là đóng; run chưa tới `waiting_human` thì chưa: proposal được ghi (kèm thông báo) trước khi run chuyển sang chờ,
    nên điều kiện "run còn `waiting_human`" sẽ đóng nhầm thông báo vừa tạo nếu danh sách được đọc giữa hai bước đó."""
    return not_(exists().where(
        proposals.c.org_id == notifications.c.org_id,
        proposals.c.proposal_id == notifications.c.target_ref,
        proposals.c.status == "pending",
        proposals.c.expires_at > func.now(),
        exists().where(runs.c.org_id == proposals.c.org_id, runs.c.run_id == proposals.c.run_id,
                       runs.c.status.not_in(_TERMINAL_RUN)),
    ))


def _task_closed():
    """`task.assigned` (target = task): task đã xong, lỗi hoặc bị hủy."""
    return exists().where(tasks.c.org_id == notifications.c.org_id, tasks.c.task_id == notifications.c.target_ref,
                          tasks.c.status.in_(_CLOSED_TASK))


def _conversation_wait_closed(*, reason: str, addressee):
    """Hội thoại (target) không còn run nào chờ người nhận theo `reason`."""
    return not_(exists().where(
        runs.c.org_id == notifications.c.org_id, runs.c.conversation_id == notifications.c.target_ref,
        runs.c.status == "waiting_human", runs.c.wait_reason == reason, addressee,
    ))


def _conversation_seen():
    """`request.finished` (target = hội thoại, Spec 168 §1): người nhận đã mở hội thoại sau khi có kết quả — mốc đã đọc
    (Spec 140 §6, web gửi khi tab hiện và hội thoại đang mở) mới hơn thông báo."""
    return exists().where(conversation_reads.c.org_id == notifications.c.org_id,
                          conversation_reads.c.conversation_id == notifications.c.target_ref,
                          conversation_reads.c.principal_id == notifications.c.recipient_id,
                          conversation_reads.c.read_at >= notifications.c.created_at)


def _ticket_closed():
    """`ticket.created` (target = `T-n` của hàng đợi ticket cùng org): ticket đã giải quyết hoặc từ chối."""
    from task_services.tickets import TICKET_REF_PREFIX  # task_services.tickets import platform → tránh vòng import

    return exists().where(
        tickets.c.org_id == notifications.c.org_id,
        notifications.c.target_ref == func.concat(TICKET_REF_PREFIX, cast(tickets.c.number, String)),
        tickets.c.status.in_(_CLOSED_TICKET),
    )


def _rules():
    return {
        "approval.requested": _approval_closed(),
        "task.assigned": _task_closed(),
        # Chờ quyền thuộc requester của run (người nhận thông báo).
        "access.requested": _conversation_wait_closed(
            reason="access", addressee=runs.c.initiator_id == notifications.c.recipient_id),
        # `ask_member` hỏi đích danh người nhận (Spec 055 §6).
        "room.question": _conversation_wait_closed(
            reason="input", addressee=runs.c.wait_addressee == notifications.c.recipient_id),
        "ticket.created": _ticket_closed(),
        # Spec 168 §1: agent hỏi requester trong hội thoại của họ (không hỏi đích danh ai khác).
        "request.question": _conversation_wait_closed(
            reason="input", addressee=(runs.c.initiator_id == notifications.c.recipient_id) & runs.c.wait_addressee.is_(None)),
        "request.finished": _conversation_seen(),
    }


def close_resolved_notifications(conn: Connection, org_id: str, recipient_id: str) -> int:
    """Đánh dấu đã đọc thông báo có việc đi kèm mà việc đã đóng (Spec 096 §1); trả số thông báo vừa đóng. Chạy trong
    transaction của caller, trước khi đọc danh sách/đếm."""
    # Các lần đọc song song của cùng người nhận (danh sách, số chưa đọc, chuông) dọn lần lượt: hai UPDATE nhiều dòng trên
    # cùng các thông báo không khóa chéo nhau; lần sau chỉ còn thấy mục đã đọc.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"ntf-close:{org_id}:{recipient_id}"})
    closed = 0
    for kind, resolved in _rules().items():
        closed += conn.execute(update(notifications).where(
            notifications.c.org_id == org_id,
            notifications.c.recipient_id == recipient_id,
            notifications.c.kind == kind,
            notifications.c.read_at.is_(None),
            resolved,
        ).values(read_at=func.now())).rowcount
    return closed
