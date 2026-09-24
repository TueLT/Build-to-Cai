"""Response view của REST contract tuần 1 (Spec 004 §2–§3)."""

from typing import Any, Literal

from pydantic import Field, model_validator

from api.schemas.common import (
    ContractModel,
    Cursor,
    OpaqueId,
    Revision,
    Sequence,
    UtcDatetime,
    Version,
)
from api.schemas.enums import (
    DecisionChoice,
    EffectStatus,
    ProposalStatus,
    RunStatus,
    SourceProvider,
    TaskStatus,
    WaitReason,
)


class SharePointLocator(ContractModel):
    """Spec 006 §2: locator SharePoint gồm site_id, drive_id, item_id."""

    site_id: OpaqueId
    drive_id: OpaqueId
    item_id: OpaqueId


class SourceRef(ContractModel):
    """Nguồn làm evidence theo Spec 006 §2; fixture dùng stable fixture ref."""

    source_id: OpaqueId
    connection_ref: OpaqueId
    provider: SourceProvider
    locator: SharePointLocator | OpaqueId
    source_version: str
    content_hash: str
    citation_ref: OpaqueId
    synthetic: bool
    access_ref: OpaqueId


class ConversationView(ContractModel):
    conversation_id: OpaqueId
    target_agent_id: OpaqueId
    created_at: UtcDatetime
    version: Version


class ConversationPage(ContractModel):
    items: list[ConversationView]
    next_cursor: Cursor | None = None


class Message(ContractModel):
    """Message có thể là progress/input request, không đồng nghĩa run completed."""

    message_id: OpaqueId
    conversation_id: OpaqueId
    sequence: Sequence
    author_ref: OpaqueId
    request_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    text: str | None = None
    content_ref: OpaqueId | None = None
    source_refs: list[SourceRef]
    created_at: UtcDatetime

    @model_validator(mode="after")
    def _text_or_content_ref(self) -> "Message":
        if self.text is None and self.content_ref is None:
            raise ValueError("Message cần text hoặc content_ref")
        return self


class MessagePage(ContractModel):
    items: list[Message]
    next_cursor: Cursor | None = None


class AcceptedRequest(ContractModel):
    """Receipt 202 sau durable intake; queued request chưa cần có run."""

    request_id: OpaqueId
    message_id: OpaqueId
    conversation_id: OpaqueId
    task_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    status: Literal["queued"]
    correlation_id: OpaqueId


class RequestView(ContractModel):
    """Turn request trong queue (Spec 003 §2); tập status cuối chưa chốt."""

    request_id: OpaqueId
    conversation_id: OpaqueId
    requester_id: OpaqueId
    enqueue_sequence: Sequence
    target_agent_id: OpaqueId
    status: str = Field(min_length=1)
    run_id: OpaqueId | None = None
    version: Version


class RequestPage(ContractModel):
    items: list[RequestView]
    next_cursor: Cursor | None = None


class ReplyReceipt(ContractModel):
    """Receipt của human reply vào đúng input wait của run."""

    run_id: OpaqueId
    wait_id: OpaqueId
    wait_revision: Revision
    message_id: OpaqueId
    correlation_id: OpaqueId


class TaskView(ContractModel):
    task_id: OpaqueId
    objective: str
    status: TaskStatus
    requester_ref: OpaqueId
    assignee_ref: OpaqueId
    conversation_id: OpaqueId | None = None
    source_task_id: OpaqueId | None = None
    result_ref: OpaqueId | None = None
    version: Version


class TaskPage(ContractModel):
    items: list[TaskView]
    next_cursor: Cursor | None = None


class RunView(ContractModel):
    """Không chứa raw checkpoint."""

    config_version: str | None = None
    agent_config_revision: Revision | None = None

    run_id: OpaqueId
    status: RunStatus
    wait_reason: WaitReason | None = None
    wait_id: OpaqueId | None = None
    wait_revision: Revision | None = None
    proposal_id: OpaqueId | None = None
    agent_ref: OpaqueId
    child_refs: list[OpaqueId]
    output_refs: list[OpaqueId]
    version: Version

    @model_validator(mode="after")
    def _wait_reason_only_when_waiting_human(self) -> "RunView":
        waiting = self.status is RunStatus.WAITING_HUMAN
        if waiting != (self.wait_reason is not None):
            raise ValueError("wait_reason bắt buộc khi và chỉ khi status = waiting_human")
        return self


class ApprovalView(ContractModel):
    """Canonical payload đầy đủ là nội dung effect sẽ dùng, không phải summary."""

    proposal_id: OpaqueId
    run_id: OpaqueId
    revision: Revision
    version: Version
    status: ProposalStatus
    action: str = Field(min_length=1)
    recipient_ref: OpaqueId
    canonical_payload: dict[str, Any]
    content_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: UtcDatetime
    source_refs: list[SourceRef]
    approver_ref: OpaqueId
    effect_ref: OpaqueId | None = None
    # Ứng viên người nhận platform giải từ role (Spec 009 §4, §10); rỗng với org legacy.
    candidates: list[OpaqueId] = []


class DecisionReceipt(ContractModel):
    """Decision đã được nhận; accepted không có nghĩa effect succeeded."""

    decision_id: OpaqueId
    proposal_id: OpaqueId
    proposal_revision: Revision
    choice: DecisionChoice
    processing_status: str = Field(min_length=1)


class EffectView(ContractModel):
    effect_id: OpaqueId
    effect_type: str | None = None
    proposal_id: OpaqueId
    proposal_revision: Revision
    status: EffectStatus
    version: Version
    reason: str | None = None
    task_ref: OpaqueId | None = None
    receipt_ref: OpaqueId | None = None


class NotificationView(ContractModel):
    notification_id: OpaqueId
    sequence: Sequence
    kind: str = Field(min_length=1)
    target_ref: OpaqueId
    summary: str
    read_at: UtcDatetime | None = None


class NotificationPage(ContractModel):
    items: list[NotificationView]
    next_cursor: Cursor | None = None
