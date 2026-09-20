"""Cursor pagination cho list route (Spec 004 §1–§2).

Cursor là chuỗi opaque: client không suy luận cấu trúc và không dùng nó thay quyền — mọi
trang đều authorize lại theo viewer hiện hành. `kind` gắn cursor với đúng loại danh sách nên
cursor của endpoint này không dùng được ở endpoint khác.

Chưa đặt default/max cho `limit` và chưa đặt lifetime cho cursor: hai giá trị này còn mở
(Spec 004 §1 "pagination default/max, quota và cursor lifetime cần BE/FE chốt"; T08).
"""

import base64
import json
from dataclasses import dataclass
from typing import Any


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
    """Cắt trang từ danh sách đã đọc dư một dòng; không có limit thì trả nguyên danh sách.

    Không tự áp default limit: giá trị mặc định/tối đa chưa chốt nên route nào không truyền
    `limit` sẽ nhận đủ phần dữ liệu mà viewer được phép đọc.
    """
    if limit is None:
        return Page(items=rows)
    if len(rows) <= limit:
        return Page(items=rows)
    page = rows[:limit]
    return Page(items=page, next_cursor=encode_cursor(kind, key_of(page[-1])))
