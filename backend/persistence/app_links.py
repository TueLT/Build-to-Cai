"""Kiểm link `cai:` trong chữ của agent trước khi lưu tin vào hội thoại (Spec 083).

`sanitize_message_links` chạy trong transaction ghi tin (`PgRunStore._publish_message`, `run_activity._append_message`):
link ticket chỉ giữ khi số ticket có trong org của run (với space: ticket space đó gửi lên org cha), link hội thoại chỉ
giữ khi hội thoại có trong org và chưa bị xóa; link trang đã qua danh sách đóng của `domain.app_links`. Link không giữ
chỉ còn nhãn. Kiểm tồn tại theo org, không theo người xem: bấm link không cấp quyền, trang đích vẫn tự kiểm quyền của
người xem.
"""

import logging

from sqlalchemy import select

from domain.app_links import CONVERSATION, PAGE, TICKET, AppLink, find_links, sanitize_links
from persistence.orgs import root_org
from persistence.schema import conversations, tickets

logger = logging.getLogger("cai.app_links")


def sanitize_message_links(conn, org_id: str, text: str | None) -> str | None:
    """Chữ tin của agent sau khi gỡ link `cai:` không hợp lệ (xem module); không có link `cai:` thì trả nguyên văn."""
    if not text:
        return text
    links = find_links(text)
    numbers = sorted({int(link.ref) for link in links if link.kind == TICKET})
    ids = sorted({link.ref for link in links if link.kind == CONVERSATION})
    # Ticket của space nằm ở hàng đợi org cha, ghi space ở `source_org_id` (Spec 087 §9).
    root = root_org(conn, org_id) if numbers else org_id
    in_org = (tickets.c.org_id == org_id if root == org_id
              else (tickets.c.org_id == root) & (tickets.c.source_org_id == org_id))
    known_tickets = set(conn.execute(select(tickets.c.number).where(
        in_org, tickets.c.number.in_(numbers))).scalars()) if numbers else set()
    known_conversations = set(conn.execute(select(conversations.c.conversation_id).where(
        conversations.c.org_id == org_id, conversations.c.conversation_id.in_(ids),
        conversations.c.deleted_at.is_(None))).scalars()) if ids else set()

    def keep(link: AppLink) -> bool:
        if link.kind == TICKET:
            return int(link.ref) in known_tickets
        if link.kind == CONVERSATION:
            return link.ref in known_conversations
        return link.kind == PAGE

    cleaned = sanitize_links(text, keep)
    if cleaned != text:
        logger.info("org %s: gỡ link cai: không hợp lệ hoặc không tồn tại khỏi tin của agent (chỉ còn nhãn)", org_id)
    return cleaned
