"""Tìm tin nhắn và tệp trong các hội thoại người xem đọc được (Spec 140 D4, D18; north-star NV-1, CV-16).

`GET /api/v1/search?q=`: bảng lệnh của web tìm trang, agent, thành viên, hội thoại trên dữ liệu đã tải; tin nhắn và tệp
thì cần server vì web không tải hết lịch sử. Khớp không dấu, không phân biệt hoa thường (`cai_search_text(lower(...))`,
migration 0036: unaccent IMMUTABLE), mọi từ của câu tìm phải có mặt (AND), mới nhất trước.

Quyền giống đọc lịch sử (`list_messages`): `conversation.read` của người xem (có audit); chỉ hội thoại riêng của chính họ
(chưa xóa) và phòng họ đang là thành viên theo Template hiện hành; tin "xem riêng" của người khác trong phòng và tin dựa
trên nguồn họ không còn đọc được (`redact_unreadable_sources`, có audit) bị bỏ khỏi kết quả, không chỉ bị che. Tệp agent
lưu kiểm như khi tải về (`authorize_history_source`). Không có index chữ riêng: truy vấn chỉ quét tin của các hội thoại đó
theo index (org_id, conversation_id, sequence); khi một người có rất nhiều tin, thêm index trigram (pg_trgm) là bước kế.
"""
from __future__ import annotations

import unicodedata
from typing import Any

from sqlalchemy import Connection, and_, func, literal, select

from governance.auth.actions import Action, ResourceType
from persistence.schema import conversation_files, conversations, messages
from task_services.rooms import ROOM_KIND, current_rooms, role_holders, room_conversation_ids

LIMIT_DEFAULT = 20
LIMIT_MAX = 50
FILE_LIMIT = 10
SNIPPET_CHARS = 160
SNIPPET_LEAD = 50
MAX_TERMS = 6
QUERY_MAX = 200
# Đọc dư để còn đủ kết quả sau khi bỏ tin "xem riêng"/nguồn không đọc được.
OVERFETCH = 3


def query_terms(query: str) -> list[str]:
    """Từ của câu tìm (tách theo khoảng trắng, tối đa `MAX_TERMS`); server gấp dấu bằng `cai_search_text`."""
    return [term for term in (query or "")[:QUERY_MAX].split() if term][:MAX_TERMS]


def _fold_char(char: str) -> str:
    if char in "đĐ":
        return "d"
    return "".join(part for part in unicodedata.normalize("NFD", char) if not unicodedata.combining(part)).lower()


def snippet(text: str, terms: list[str]) -> str:
    """Đoạn ≤ `SNIPPET_CHARS` ký tự quanh chỗ khớp đầu tiên (gộp khoảng trắng; `…` khi bị cắt). Gấp từng ký tự để vị trí
    trên chuỗi gốc đúng với chữ có dấu."""
    flat = " ".join(text.split())
    folded, owner = "", []
    for index, char in enumerate(flat):
        piece = _fold_char(char)
        folded += piece
        owner.extend([index] * len(piece))
    hits = [folded.find("".join(_fold_char(c) for c in term)) for term in terms]
    first = min((owner[hit] for hit in hits if hit >= 0 and hit < len(owner)), default=0)
    start = max(0, first - SNIPPET_LEAD) if len(flat) > SNIPPET_CHARS else 0
    end = min(len(flat), start + SNIPPET_CHARS)
    start = max(0, min(start, end - SNIPPET_CHARS))
    return ("…" if start > 0 else "") + flat[start:end].strip() + ("…" if end < len(flat) else "")


def _matches(column, terms: list[str]):
    folded = func.cai_search_text(func.lower(column))
    return and_(*[func.strpos(folded, func.cai_search_text(func.lower(literal(term)))) > 0 for term in terms])


class SearchServices:
    def __init__(self, platform: Any) -> None:
        self._platform = platform
        self._engine = platform.engine

    def search(self, verified_user_id: str, query: str, *, limit: int | None = None) -> dict[str, Any]:
        """`{"messages": [...], "files": [...]}`; mỗi kết quả mang `conversation` (kind, room, tên để web hiện)."""
        context = self._platform.viewer(verified_user_id)
        self._platform.authorize(context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, verified_user_id)
        terms = query_terms(query)
        if not terms:
            return {"messages": [], "files": []}
        limit = max(1, min(limit or LIMIT_DEFAULT, LIMIT_MAX))
        with self._engine.connect() as conn:
            readable = self._readable_conversations(conn, context.org_id, verified_user_id)
            if not readable:
                return {"messages": [], "files": []}
            message_rows = [dict(row._mapping) for row in conn.execute(
                select(messages.c.message_id, messages.c.conversation_id, messages.c.author_ref,
                       messages.c.request_id, messages.c.run_id, messages.c.text, messages.c.source_refs,
                       messages.c.visibility, messages.c.shared_by, messages.c.created_at)
                .where(messages.c.org_id == context.org_id, messages.c.conversation_id.in_(sorted(readable)),
                       messages.c.thread_id.is_(None), messages.c.text.is_not(None), _matches(messages.c.text, terms))
                .order_by(messages.c.created_at.desc(), messages.c.sequence.desc())
                .limit(limit * OVERFETCH)).all()]
            room_rows = [row for row in message_rows if readable[row["conversation_id"]]["kind"] == ROOM_KIND]
            if room_rows:
                self._platform._attach_room_fields(conn, context.org_id, verified_user_id, room_rows, room=True)
            file_rows = [dict(row._mapping) for row in conn.execute(
                select(conversation_files.c.file_id, conversation_files.c.conversation_id, conversation_files.c.name,
                       conversation_files.c.mime_type, conversation_files.c.origin, conversation_files.c.created_at)
                .where(conversation_files.c.org_id == context.org_id,
                       conversation_files.c.conversation_id.in_(sorted(readable)),
                       conversation_files.c.deleted_at.is_(None), _matches(conversation_files.c.name, terms))
                .order_by(conversation_files.c.created_seq.desc())
                .limit(FILE_LIMIT * OVERFETCH)).all()]
        message_rows = [row for row in message_rows if not row.get("withheld")]
        with self._platform.authorization_batch(context):
            self._platform.redact_unreadable_sources(context, message_rows)
        hits = [{
            "message_id": row["message_id"], "conversation_id": row["conversation_id"], "author_ref": row["author_ref"],
            "created_at": row["created_at"], "snippet": snippet(row["text"], terms),
            "conversation": readable[row["conversation_id"]],
        } for row in message_rows if not row.get("withheld")][:limit]
        files = []
        for row in file_rows:
            if len(files) >= FILE_LIMIT:
                break
            if row["origin"] == "agent" and not self._agent_file_readable(context, row):
                continue
            files.append({"file_id": row["file_id"], "conversation_id": row["conversation_id"], "name": row["name"],
                          "mime_type": row["mime_type"], "created_at": row["created_at"],
                          "conversation": readable[row["conversation_id"]]})
        return {"messages": hits, "files": files}

    def _agent_file_readable(self, context, row: dict[str, Any]) -> bool:
        from task_services.files import FileServices

        return FileServices(self._platform)._agent_file_readable(context, row)

    def _readable_conversations(self, conn: Connection, org_id: str, viewer_id: str) -> dict[str, dict[str, Any]]:
        """conversation_id → thông tin hiện (kind, room_id, tên đặt, tin đầu của người tạo hoặc tên phòng) của hội thoại
        riêng chưa xóa của người xem và phòng đã mở mà người xem là thành viên."""
        first_text = (
            select(messages.c.text)
            .where(messages.c.org_id == conversations.c.org_id,
                   messages.c.conversation_id == conversations.c.conversation_id,
                   messages.c.author_ref == conversations.c.created_by, messages.c.text.is_not(None))
            .order_by(messages.c.sequence).limit(1).scalar_subquery()
        )
        readable = {
            row.conversation_id: {"conversation_id": row.conversation_id, "kind": "direct", "room_id": None,
                                  "title": row.title, "first_message_text": row.first_text,
                                  "target_agent_id": row.target_agent_id}
            for row in conn.execute(select(conversations.c.conversation_id, conversations.c.title,
                                           conversations.c.target_agent_id, first_text.label("first_text")).where(
                conversations.c.org_id == org_id, conversations.c.created_by == viewer_id,
                conversations.c.kind == "direct", conversations.c.deleted_at.is_(None))).all()
        }
        version, rooms = current_rooms(conn, org_id)
        mine = [room for room in rooms if version is not None and viewer_id in role_holders(conn, org_id, version, room.roles)]
        opened = room_conversation_ids(conn, org_id, [room.id for room in mine])
        for room in mine:
            conversation_id = opened.get(room.id)
            if conversation_id:
                readable[conversation_id] = {"conversation_id": conversation_id, "kind": ROOM_KIND, "room_id": room.id,
                                             "title": room.name, "first_message_text": None, "target_agent_id": None}
        return readable
