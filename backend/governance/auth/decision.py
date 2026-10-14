"""Decision trả về từ authorize (Spec 005 §3)."""

from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Authorization(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class ApprovalRequirement(StrEnum):
    NOT_REQUIRED = "not_required"
    REQUIRED = "required"


class ReasonCode(StrEnum):
    """Mã lý do an toàn: không chứa dữ liệu resource hay nội dung grant."""

    ALLOWED = "allowed"
    CONTEXT_INVALID = "context_invalid"
    ACTION_UNKNOWN = "action_unknown"
    RESOURCE_INVALID = "resource_invalid"
    ORG_MISMATCH = "org_mismatch"
    PAYLOAD_DIGEST_REQUIRED = "payload_digest_required"
    SCOPE_MISSING = "scope_missing"
    SCOPE_UNRESOLVED = "scope_unresolved"
    SCOPE_INVALID = "scope_invalid"
    DELEGATION_WIDENED = "delegation_widened"
    VIEWER_DENIED = "viewer_denied"
    REQUESTER_DENIED = "requester_denied"
    AGENT_DENIED = "agent_denied"
    SCOPE_DENIED = "scope_denied"
    # Spec 069 D4: requester thiếu grant dùng tool vì policy của role trên connector (không phải vì thiếu agent.execute).
    ROLE_CONNECTOR_DENIED = "role_connector_denied"
    OBLIGATION_UNSUPPORTED = "obligation_unsupported"
    EVALUATOR_ERROR = "evaluator_error"


class Decision(BaseModel):
    """Kết quả một check; consumer không cache như grant lâu dài.

    matched_policy chỉ phục vụ audit nội bộ, bị loại khỏi model_dump/JSON.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision_id: str
    policy_version: str
    evaluated_at: AwareDatetime
    authorization: Authorization
    approval: ApprovalRequirement
    reason_code: ReasonCode
    obligations: tuple[str, ...] = ()
    matched_policy: tuple[str, ...] = Field(default=(), exclude=True, repr=False)

    @model_validator(mode="after")
    def _deny_never_needs_approval(self) -> "Decision":
        # Approval không mở deny, nên deny không được mang approval required.
        if self.authorization is Authorization.DENY and (
            self.approval is ApprovalRequirement.REQUIRED or self.obligations
        ):
            raise ValueError("deny không mang approval/obligation")
        return self

    @property
    def allowed(self) -> bool:
        return self.authorization is Authorization.ALLOW
