"""Request body của mutation REST (Spec 004 §2); client không khai intent/quyền."""

from typing import Literal

from pydantic import Field, model_validator

from api.schemas.common import CommandModel, OpaqueId, Revision, Version
from api.schemas.enums import DecisionChoice


class CreateConversationCommand(CommandModel):
    target_agent_id: OpaqueId
    context_ref: OpaqueId | None = None


class PostMessageCommand(CommandModel):
    """Không có client_message_id; dedupe bằng Idempotency-Key header."""

    text: str = Field(min_length=1)
    target_agent_id: OpaqueId
    attachment_refs: list[OpaqueId] = Field(default_factory=list)


class CancelRequestCommand(CommandModel):
    expected_version: Version


class RunReplyCommand(CommandModel):
    wait_id: OpaqueId
    wait_revision: Revision
    text: str = Field(min_length=1)
    attachment_refs: list[OpaqueId] = Field(default_factory=list)


class SubmitTaskResultCommand(CommandModel):
    """Kết quả human task (Spec 009 §3 bước 4); chỉ assignee gửi, một lần mỗi task."""

    outcome: Literal["done", "cannot_do"]
    summary: str = Field(min_length=1)
    refs: list[OpaqueId] = Field(default_factory=list)


class CancelTaskCommand(CommandModel):
    """Requester hủy human task (S4); run đang chờ nhận `cannot_do`."""

    reason: str | None = None


class DecisionCommand(CommandModel):
    """Choice revise cần feedback, dùng field comment."""

    proposal_revision: Revision
    expected_version: Version
    choice: DecisionChoice
    comment: str | None = None

    @model_validator(mode="after")
    def _revise_requires_feedback(self) -> "DecisionCommand":
        if self.choice is DecisionChoice.REVISE and not (self.comment and self.comment.strip()):
            raise ValueError("choice = revise cần comment làm feedback")
        return self
