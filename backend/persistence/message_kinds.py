"""Loại message theo ID ổn định do `PgRunStore._publish_message` sinh (Spec 037).

Message của run có ID `msg:<run_id>:final` (kết quả cuối), `msg:<run_id>:wait:<wait>:<revision>` (câu hỏi chờ
input/access) và `msg:<run_id>:proposal:<wait>:<revision>` (chờ duyệt); tin/reply của người và tin routine có ID riêng.
Module nhẹ để tầng API đọc được mà không kéo harness vào.
"""


def published_message_kind(message_id: str, run_id: str | None) -> str:
    """`result` | `question` | `approval`; còn lại (tin/reply của người, tin routine) là `message`."""
    if not run_id:
        return "message"
    prefix = f"msg:{run_id}:"
    if message_id == f"{prefix}final":
        return "result"
    if message_id.startswith(f"{prefix}wait:"):
        return "question"
    if message_id.startswith(f"{prefix}proposal:"):
        return "approval"
    return "message"
