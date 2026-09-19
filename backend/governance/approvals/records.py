"""Record approval đã resolve mà gate và ApprovalStore dùng chung (Spec 003 §2, Spec 005 §4)."""

from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from governance.auth.context import ConcreteId


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class ProposalRecord(BaseModel):
    """Proposal một revision; expires_at bắt buộc nhưng giá trị mặc định do cấu hình chọn sau."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    org_id: ConcreteId
    proposal_id: ConcreteId
    revision: int = Field(ge=1)
    status: ProposalStatus
    action: str = Field(min_length=1)
    content_digest: ConcreteId
    recipient_ref: ConcreteId
    payload_ref: ConcreteId
    expires_at: AwareDatetime
    version: int = Field(ge=0)


class DispatchIntent(BaseModel):
    """Binding mà dispatch muốn thực hiện: phải khớp chính xác proposal đã approve."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    org_id: ConcreteId
    proposal_id: ConcreteId
    revision: int = Field(ge=1)
    payload_digest: ConcreteId
    recipient_ref: ConcreteId
