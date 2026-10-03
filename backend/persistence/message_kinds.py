"""Loại message theo ID ổn định do `PgRunStore._publish_message` và `PgRunActivity.progress_noted` sinh (Spec 037,
Spec 054).

Message của run có ID `msg:<run_id>:final` (kết quả cuối), `msg:<run_id>:wait:<wait>:<revision>` (câu hỏi chờ
input/access), `msg:<run_id>:proposal:<wait>:<revision>` (chờ duyệt), `msg:<run_id>:progress:<step_no>` (câu tiến độ
của agent gốc, Spec 054 §3b) và `msg:<run_id>:auto_approval:<proposal>:<revision>` (bộ duyệt tự động đã duyệt thay
requester, Spec 054 §7); tin/reply của người và tin routine có ID riêng (`msg_<hex>`).
Module nhẹ để tầng API đọc được mà không kéo harness vào.
"""

# Câu tiến độ: không vào history của model, không là nguồn (Spec 054 §3c). Dùng làm điều kiện LIKE trên `message_id`.
PROGRESS_MESSAGE_PATTERN = "msg:%:progress:%"


def progress_message_id(run_id: str, step_no: int) -> str:
    return f"msg:{run_id}:progress:{step_no}"


def published_message_kind(message_id: str, run_id: str | None) -> str:
    """`result` | `question` | `approval` | `progress` | `auto_approval`; còn lại (tin/reply của người, tin routine) là `message`."""
    if not run_id:
        return "message"
    prefix = f"msg:{run_id}:"
    if message_id == f"{prefix}final":
        return "result"
    if message_id.startswith(f"{prefix}wait:"):
        return "question"
    if message_id.startswith(f"{prefix}proposal:"):
        return "approval"
    if message_id.startswith(f"{prefix}progress:"):
        return "progress"
    if message_id.startswith(f"{prefix}auto_approval:"):
        return "auto_approval"
    return "message"


def approval_wait_of(message_id: str, run_id: str | None) -> tuple[str, int] | None:
    """(proposal_id, revision) của tin chờ duyệt (`msg:<run_id>:proposal:<proposal_id>:<revision>`); None với tin khác."""
    if published_message_kind(message_id, run_id) != "approval":
        return None
    proposal_id, _, revision = message_id[len(f"msg:{run_id}:proposal:"):].rpartition(":")
    if not proposal_id or not revision.isdigit():
        return None
    return proposal_id, int(revision)
