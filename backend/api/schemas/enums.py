"""Enum đã được spec ghi rõ giá trị; enum chưa chốt không đặt ở đây."""

from enum import StrEnum


class RunStatus(StrEnum):
    """Spec 003 §3."""

    QUEUED = "queued"
    RUNNING = "running"
    WAITING_CHILDREN = "waiting_children"
    WAITING_HUMAN = "waiting_human"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WaitReason(StrEnum):
    """Spec 003 §3: wait_reason của waiting_human."""

    APPROVAL = "approval"
    ACCESS = "access"
    INPUT = "input"


class TaskStatus(StrEnum):
    """Spec 003 §3: open → in_progress → waiting → completed|failed|cancelled."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    WAITING = "waiting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class HandoffStatus(StrEnum):
    """Spec 004 §3, Spec 003 §5, ADR 004 D03."""

    PENDING = "pending"
    WAITING_ACCESS = "waiting_access"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DecisionChoice(StrEnum):
    """Spec 004 §2 POST /approvals/{id}/decisions."""

    APPROVE = "approve"
    REJECT = "reject"
    REVISE = "revise"


class ProposalStatus(StrEnum):
    """Spec 005: pending → approved/rejected/superseded."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class OutcomeKind(StrEnum):
    """Spec 004 §4 (ReportOutcome)."""

    TOOL_REQUEST = "tool_request"
    DELEGATE = "delegate"
    HUMAN_REQUEST = "human_request"
    FINAL = "final"
    FAILURE = "failure"


class SourceProvider(StrEnum):
    """Spec 006 §2 SourceRef.provider."""

    SHAREPOINT = "sharepoint"
    FIXTURE = "fixture"


class DelegationRole(StrEnum):
    """Spec 007 §1: vai trò trong delegation graph."""

    COORDINATOR = "coordinator"
    SPECIALIST = "specialist"
