"""Enum đã được spec ghi rõ giá trị; enum chưa chốt không đặt ở đây."""

from enum import StrEnum

from domain.approval import ProposalStatus  # noqa: F401  (nguồn chung, re-export)


class RunStatus(StrEnum):
    """Spec 003 §3."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_CHILDREN = "waiting_children"
    WAITING_HUMAN = "waiting_human"
    # Spec 055 §5: run con đã hỏi agent cha (`ask_parent`), chờ câu trả lời; không phải chờ người.
    WAITING_PARENT = "waiting_parent"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WaitReason(StrEnum):
    """Spec 003 §3: wait_reason của waiting_human."""

    APPROVAL = "approval"
    ACCESS = "access"
    INPUT = "input"
    # Spec 045: run dừng ở điểm an toàn theo yêu cầu tạm dừng của request; requester tiếp tục bằng route resume.
    PAUSED = "paused"
    # Spec 051: lỗi tạm thời của provider hết retry trong lượt; worker chạy tiếp cùng run sau `RunView.resume_after`.
    # Không phải chờ người: không vào "Cần xử lý", không có nút Tiếp tục.
    PROVIDER_BACKOFF = "provider_backoff"


class TaskStatus(StrEnum):
    """Spec 003 §3: open → in_progress → waiting → completed|failed|cancelled."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EffectStatus(StrEnum):
    """Spec 004 §3, Spec 003 §5, ADR 004 D03; đổi tên từ HandoffStatus (Spec 009 §10), giá trị giữ nguyên."""

    PENDING = "pending"
    WAITING_ACCESS = "waiting_access"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    # Effect tool (Spec 022): đang gọi tool; đã gửi lời gọi mà không rõ kết quả (cần con người đối soát).
    EXECUTING = "executing"
    UNCONFIRMED = "unconfirmed"


class DecisionChoice(StrEnum):
    """Spec 004 §2 POST /approvals/{id}/decisions."""

    APPROVE = "approve"
    REJECT = "reject"
    REVISE = "revise"


class OutcomeKind(StrEnum):
    """Spec 004 §4 (ReportOutcome)."""

    TOOL_REQUEST = "tool_request"
    DELEGATE = "delegate"
    HUMAN_REQUEST = "human_request"
    FINAL = "final"
    FAILURE = "failure"


class SourceProvider(StrEnum):
    """Spec 006 §2 SourceRef.provider. "google" thêm theo ADR 008 (duyệt 21/09)."""

    SHAREPOINT = "sharepoint"
    GOOGLE = "google"
    FIXTURE = "fixture"
    # Kết quả một lần gọi tool connector MCP (Spec 012 §4.6): dữ liệu không tin cậy.
    MCP = "mcp"
    # Một lần chạy code trong sandbox (Spec 024 §4): phân tích thăm dò trên file của run.
    SANDBOX = "sandbox"
    # File người dùng tải lên hội thoại (Spec 026): `file:<file_id>`, dữ liệu do người dùng cung cấp.
    FILE = "file"
    # Trang/màn hình máy tính của agent lúc một hành động (Spec 170): `browser:<action_id>` / `computer:<action_id>`.
    COMPUTER = "computer"
    # Báo cáo của agent con trong danh sách nguồn của câu trả lời (sửa đổi Spec 050, 04/10/2026): nút của cây nguồn,
    # `source_kind = "agent_report"`, không phải nguồn dữ liệu.
    AGENT = "agent"


