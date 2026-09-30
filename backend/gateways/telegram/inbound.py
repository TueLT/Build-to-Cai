"""Chuẩn hóa update Telegram và chính sách trigger (ADR 012 D6, Spec 027).

- DM (chat `private`): mọi tin nhắn văn bản đều trigger.
- Group (`group`/`supergroup`): chỉ trigger khi bot bị mention (`@username` qua entity `mention`/
  `text_mention`) hoặc tin nhắn là reply vào tin nhắn của bot. Trùng với mặc định privacy mode của
  Telegram nên bot không cần đọc toàn bộ group.
- Tin nhắn của bot khác và tin đã edit bị bỏ qua. Command là text bắt đầu bằng `/`.
"""

import re
from dataclasses import dataclass

DM = "private"
GROUP = "group"

COMMAND_RE = re.compile(r"^/([a-z0-9_]+)(?:@\S+)?(?:\s+(.*))?$", re.DOTALL)


@dataclass(frozen=True)
class InboundText:
    chat_id: int
    chat_type: str  # "private" | "group"
    message_id: int
    user_id: int
    display_name: str
    text: str
    triggered: bool
    is_command: bool


def parse_update(update: dict, *, bot_id: int, bot_username: str) -> InboundText | None:
    """Update → tin nhắn văn bản hợp lệ (kèm verdict trigger), hoặc None khi không cần xử lý."""
    message = update.get("message")
    if not message:
        return None
    chat = message.get("chat", {})
    sender = message.get("from") or {}
    text = (message.get("text") or message.get("caption") or "").strip()
    if not text or message.get("via_bot"):
        return None
    if sender.get("is_bot") and sender.get("id") != bot_id:
        return None  # bỏ tin của bot khác; tin của chính bot không có trong getUpdates
    user_id = sender.get("id")
    chat_id = chat.get("id")
    if not isinstance(user_id, int) or not isinstance(chat_id, int):
        return None
    chat_type = DM if chat.get("type") == "private" else GROUP
    if chat_type == DM:
        triggered = True
    else:
        triggered = (_mentions_bot(text, message.get("entities") or [], bot_username=bot_username)
                     or (message.get("reply_to_message", {}).get("from", {}).get("id") == bot_id))
    names = [part for part in (sender.get("first_name"), sender.get("last_name")) if part]
    return InboundText(
        chat_id=chat_id, chat_type=chat_type, message_id=message["message_id"], user_id=user_id,
        display_name=" ".join(names) or sender.get("username") or str(user_id),
        text=text, triggered=triggered, is_command=text.startswith("/"),
    )


def parse_command(text: str) -> tuple[str, str] | None:
    """`/start KQ2M-7XPD` → ("start", "KQ2M-7XPD"); không phải command → None. `/cmd@bot` cũng nhận."""
    match = COMMAND_RE.match(text)
    if match is None:
        return None
    return match.group(1), (match.group(2) or "").strip()


def _mentions_bot(text: str, entities: list[dict], *, bot_username: str) -> bool:
    for entity in entities:
        kind = entity.get("type")
        if kind == "text_mention":
            return True
        if kind == "mention":
            offset, length = entity.get("offset", 0), entity.get("length", 0)
            if text[offset:offset + length].lower() == f"@{bot_username.lower()}":
                return True
    return False


def chunk_text(text: str, limit: int = 3900) -> list[str]:
    """Tách dài hơn giới hạn Telegram, ưu tiên ngắt ở dòng/khoảng trắng để không cắt giữa từ."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        chunks.append(rest)
    return chunks
