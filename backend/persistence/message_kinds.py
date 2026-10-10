"""Loại message theo ID ổn định do `PgRunStore._publish_message` và `PgRunActivity` sinh (Spec 037, Spec 054, Spec 055).

Message của run có ID `msg:<run_id>:final` (kết quả cuối), `msg:<run_id>:wait:<wait>:<revision>` (câu hỏi chờ
input/access), `msg:<run_id>:proposal:<wait>:<revision>` (chờ duyệt), `msg:<run_id>:progress:<step_no>` (câu tiến độ,
Spec 054 §3b; Spec 055 §2: cả run con, gắn việc của nó) và `msg:<run_id>:auto_approval:<proposal>:<revision>` (bộ duyệt tự
động đã duyệt thay requester, Spec 054 §7); tin/reply của người và tin routine có ID riêng (`msg_<hex>`).

Tin giữa agent (Spec 055 §2) mang `thread_id` = assignment của việc và `addressed_to`: giao việc
`msg:<run cha>:delegation:<assignment>`, con hỏi cha `msg:<run con>:ask_parent:<n>`, cha trả lời con
`msg:<run cha>:answer_child:<assignment>:<n>`, điều hướng `msg:<run>:guidance:<n>`.
Module nhẹ để tầng API đọc được mà không kéo harness vào.
"""

# Câu tiến độ: không vào history của model, không là nguồn (Spec 054 §3c). Dùng làm điều kiện LIKE trên `message_id`.
PROGRESS_MESSAGE_PATTERN = "msg:%:progress:%"

# Spec 055 §2: loại của tin giữa agent (tiền tố sau `msg:<run_id>:`), theo thứ tự kiểm.
_RUN_KINDS = (("wait:", "question"), ("proposal:", "approval"), ("progress:", "progress"),
              ("auto_approval:", "auto_approval"), ("delegation:", "delegation"), ("ask_parent:", "ask_parent"),
              ("answer_child:", "answer_child"), ("guidance:", "guidance"))


def progress_message_id(run_id: str, step_no: int) -> str:
    return f"msg:{run_id}:progress:{step_no}"


def final_message_id(run_id: str) -> str:
    """Kết quả cuối của run (`PgRunStore._publish_message`)."""
    return f"msg:{run_id}:final"


def delegation_message_id(parent_run_id: str, assignment_id: str) -> str:
    """Spec 055 §2: tin giao việc của run cha cho một assignment (chữ = objective)."""
    return f"msg:{parent_run_id}:delegation:{assignment_id}"


def agent_ref(agent_id: str) -> str:
    """Ref người nhận trong `messages.addressed_to` (Spec 055 §2)."""
    return f"agent:{agent_id}"


def joined_message_id(run_id: str) -> str:
    """Spec 062 §5: tin mở request đã chuyển vào việc #n (`join_task`) — dòng "→ Đã gửi vào #n …" thay câu trả lời."""
    return f"msg:{run_id}:joined"


def published_message_kind(message_id: str, run_id: str | None) -> str:
    """`result` | `question` | `approval` | `progress` | `auto_approval` | `delegation` | `ask_parent` | `answer_child` |
    `guidance` | `joined`; còn lại (tin/reply của người, tin routine) là `message`."""
    if not run_id:
        return "message"
    prefix = f"msg:{run_id}:"
    if message_id == f"{prefix}final":
        return "result"
    if message_id == f"{prefix}joined":
        return "joined"
    for marker, kind in _RUN_KINDS:
        if message_id.startswith(f"{prefix}{marker}"):
            return kind
    return "message"


def approval_wait_of(message_id: str, run_id: str | None) -> tuple[str, int] | None:
    """(proposal_id, revision) của tin chờ duyệt (`msg:<run_id>:proposal:<proposal_id>:<revision>`); None với tin khác."""
    if published_message_kind(message_id, run_id) != "approval":
        return None
    proposal_id, _, revision = message_id[len(f"msg:{run_id}:proposal:"):].rpartition(":")
    if not proposal_id or not revision.isdigit():
        return None
    return proposal_id, int(revision)
