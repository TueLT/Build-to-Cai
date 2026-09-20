"""Cursor pagination cho list route (Spec 004 §1–§2).

Cursor là chuỗi opaque: client không suy luận cấu trúc và không dùng nó thay quyền — mọi
trang đều authorize lại theo viewer hiện hành. `kind` gắn cursor với đúng loại danh sách nên
cursor của endpoint này không dùng được ở endpoint khác.

Default/max đọc từ config T08; lifetime của cursor REST vẫn chưa chốt.
"""

import base64
import json
from dataclasses import dataclass
from typing import Any

from runtime_config import page_limits


class InvalidLimit(Exception):
    pass


def resolve_limit(limit: int | None) -> int:
    default, maximum = page_limits()
    if limit is None:
        return default
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= maximum:
        raise InvalidLimit(f"limit phải từ 1 đến {maximum}")
    return limit


class InvalidCursor(Exception):
    """Cursor không giải mã được hoặc không thuộc danh sách đang đọc."""


@dataclass(frozen=True)
class Page:
    items: list[dict[str, Any]]
    next_cursor: str | None = None


def encode_cursor(kind: str, key: dict[str, Any]) -> str:
    raw = json.dumps({"k": kind, "v": key}, sort_keys=True, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(kind: str, cursor: str | None) -> dict[str, Any]:
    """Trả key đã lưu trong cursor; {} khi không có cursor."""
    if cursor is None:
        return {}
    padding = "=" * (-len(cursor) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor + padding).decode("utf-8"))
    except Exception as exc:
        raise InvalidCursor(kind) from exc
    if not isinstance(payload, dict) or payload.get("k") != kind or not isinstance(payload.get("v"), dict):
        raise InvalidCursor(kind)
    return payload["v"]


def paginate(rows: list[dict[str, Any]], *, limit: int | None, kind: str, key_of) -> Page:
    """Cắt trang từ danh sách đã authorize và đọc dư một dòng."""
    limit = resolve_limit(limit)
    if len(rows) <= limit:
        return Page(items=rows)
    page = rows[:limit]
    return Page(items=page, next_cursor=encode_cursor(kind, key_of(page[-1])))


def paginate_authorized(rows, *, limit, kind, cursor, key_of, descending=False) -> Page:
    """Phân trang các list cũ sau policy filtering; không đưa row bị deny vào cursor.

    Các list cũ vẫn đọc/filter trong bộ nhớ. Conversations/messages giới hạn ngay tại SQL.
    """
    key = decode_cursor(kind, cursor)
    if key:
        if not rows:
            return Page(items=[])
        sample = key_of(rows[0])
        if set(key) != set(sample) or any(type(key[k]) is not type(v) for k, v in sample.items()):
            raise InvalidCursor(kind)
        boundary = tuple(key[k] for k in sample)
        rows = [row for row in rows if (
            tuple(key_of(row).values()) < boundary if descending
            else tuple(key_of(row).values()) > boundary
        )]
    return paginate(rows, limit=limit, kind=kind, key_of=key_of)
