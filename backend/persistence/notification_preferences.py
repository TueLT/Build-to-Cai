"""Preference thông báo của người dùng (Spec 140 §5): kênh × nhóm, lưu ở `user_preferences.notification_preferences`.

Một thông báo đi qua kênh `channel` khi kênh đó bật (`channels`) và nhóm của thông báo bật cho kênh đó (`categories`).
Trong app (`in_app`) luôn bật: chuông, "Cần bạn xử lý" và hộp việc không tắt được, vì chỗ con người quyết định phải nổi
rõ (nguyên tắc sản phẩm 2). Sender email và web push (bước 7) gọi `allows` trước khi gửi.

JSON lưu chỉ gồm khóa đã biết; khóa lạ bị bỏ khi chuẩn hóa. Không có dòng hoặc `{}` = `DEFAULTS`.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Literal

from sqlalchemy import select

from persistence.schema import user_preferences

Channel = Literal["in_app", "email", "browser"]
CHANNELS: tuple[Channel, ...] = ("in_app", "email", "browser")
# Kênh người dùng bật/tắt được (in_app luôn bật).
OPTIONAL_CHANNELS: tuple[str, ...] = ("email", "browser")
CATEGORIES: tuple[str, ...] = ("approvals", "questions", "task_results", "mentions", "tickets", "routines")

# Email bật cho việc cần người quyết định; trình duyệt tắt ở kênh tới khi người dùng tự bật (và cấp quyền trong trình
# duyệt), còn theo nhóm thì bật sẵn để bật kênh là nhận được ngay.
DEFAULTS: dict = {
    "channels": {"email": True, "browser": False},
    "categories": {
        "approvals": {"email": True, "browser": True},
        "questions": {"email": True, "browser": True},
        "task_results": {"email": False, "browser": True},
        "mentions": {"email": False, "browser": True},
        "tickets": {"email": True, "browser": True},
        "routines": {"email": False, "browser": False},
    },
}

# Tiền tố kind → nhóm; khớp tiền tố dài nhất trước. Kind lạ → "approvals" (an toàn: vẫn báo theo mặc định chặt nhất).
_PREFIXES: tuple[tuple[str, str], ...] = (
    ("approval.", "approvals"),
    ("access.requested", "approvals"),
    ("template_change.", "approvals"),
    ("room.question", "questions"),
    ("task.assigned", "questions"),
    ("request.question", "questions"),
    ("room.mention", "mentions"),
    ("ticket.", "tickets"),
    ("routine.", "routines"),
    ("task.", "task_results"),
    ("effect.", "task_results"),
    ("agent.message", "task_results"),
    ("request.", "task_results"),
    ("org.", "task_results"),
)


def category_of(kind: str) -> str:
    for prefix, category in sorted(_PREFIXES, key=lambda item: -len(item[0])):
        if kind.startswith(prefix):
            return category
    return "approvals"


def normalize(raw: object) -> dict:
    """Bản đầy đủ: mặc định đè bằng giá trị bool hợp lệ trong `raw`; khóa lạ hoặc sai kiểu bị bỏ."""
    result = deepcopy(DEFAULTS)
    if not isinstance(raw, dict):
        return result
    channels = raw.get("channels")
    if isinstance(channels, dict):
        for channel in OPTIONAL_CHANNELS:
            if isinstance(channels.get(channel), bool):
                result["channels"][channel] = channels[channel]
    categories = raw.get("categories")
    if isinstance(categories, dict):
        for category in CATEGORIES:
            entry = categories.get(category)
            if not isinstance(entry, dict):
                continue
            for channel in OPTIONAL_CHANNELS:
                if isinstance(entry.get(channel), bool):
                    result["categories"][category][channel] = entry[channel]
    return result


def view(stored: object) -> dict:
    """Dạng trả cho API: thêm `in_app: true` (luôn bật) vào kênh."""
    prefs = normalize(stored)
    prefs["channels"] = {"in_app": True, **prefs["channels"]}
    return prefs


def decide(stored: object, kind: str, channel: Channel) -> bool:
    if channel == "in_app":
        return True
    prefs = normalize(stored)
    return bool(prefs["channels"].get(channel)) and bool(prefs["categories"][category_of(kind)].get(channel))


def allows(conn, org_id: str, principal_id: str, kind: str, channel: Channel) -> bool:
    """Thông báo `kind` có được gửi cho người này qua `channel` không (theo preference đã lưu hoặc mặc định)."""
    if channel == "in_app":
        return True
    stored = conn.execute(select(user_preferences.c.notification_preferences).where(
        user_preferences.c.org_id == org_id, user_preferences.c.principal_id == principal_id)).scalar_one_or_none()
    return decide(stored, kind, channel)
