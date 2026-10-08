"""Wire contract của yêu cầu sửa Template gửi admin duyệt (`/api/v1/template-changes`, Spec 058).

`body` là đúng command của route ghi trực tiếp tương ứng (`CreateRoleCommand`, `CreateConfigurationRevisionCommand`…);
server parse lại theo `operation` nên ở đây giữ dạng object. Quyết định duyệt/từ chối đi qua
`POST /approvals/{proposal_id}/decisions` như mọi phiếu duyệt.
"""

from typing import Any, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime, Version

TemplateChangeOperation = Literal["role.create", "role.update", "role.delete", "agent.configure", "agent.create",
                                  "agent.set_status", "connector.enable", "connector.disable"]
TemplateChangeStatus = Literal["pending", "approved", "applied", "rejected", "failed", "expired"]


class CreateTemplateChangeCommand(CommandModel):
    """Gửi yêu cầu sửa Template. `target` = role/agent/connector bị sửa; với thao tác tạo mới có thể bỏ trống (lấy từ
    `body`). `summary` = lý do cho admin đọc."""

    operation: TemplateChangeOperation
    target: str | None = Field(default=None, max_length=63)
    body: dict[str, Any]
    summary: str = Field(default="", max_length=2000)


class TemplateChangeApprover(ContractModel):
    """Người đang giữ quyền duyệt của thao tác (Spec 058 §12), để FE nói rõ yêu cầu đã chuyển cho ai."""

    principal_id: OpaqueId
    display_name: str


class TemplateChangeReceipt(ContractModel):
    proposal_id: OpaqueId
    run_id: OpaqueId
    status: Literal["pending"]
    title: str
    approvers: list[TemplateChangeApprover] = Field(default_factory=list)


class TemplateChangeDecisionView(ContractModel):
    actor_id: OpaqueId
    choice: Literal["approve", "reject", "revise"]
    comment: str | None = None
    created_at: UtcDatetime


class TemplateChangeResultView(ContractModel):
    """`template_version` khi đã áp; `code`/`message` khi áp thất bại hoặc hết hạn."""

    template_version: int | None = None
    code: str | None = None
    message: str | None = None


class TemplateChangeFieldView(ContractModel):
    """Một trường cấu hình agent bị đổi lúc gửi yêu cầu (Spec 058 §11). `before`/`after` là giá trị JSON; null = theo model
    (mức suy nghĩ) hoặc theo trần chung (`budget.*`)."""

    field: str
    before: Any = None
    after: Any = None


class TemplateChangeView(ContractModel):
    """Một yêu cầu: nội dung (thuộc digest của proposal), trạng thái suy ra, decision và kết quả áp.

    `expected_version` là version của proposal để gửi decision; `can_decide` = viewer giữ quyền ghi của thao tác
    (không bao giờ đúng với người gửi)."""

    proposal_id: OpaqueId
    revision: int = Field(ge=1)
    expected_version: Version
    run_id: OpaqueId
    status: TemplateChangeStatus
    title: str
    summary: str
    operation: TemplateChangeOperation
    target: str
    body: dict[str, Any]
    base_template_version: int = Field(ge=1)
    gate_action: str
    # Spec 058 §8: agent đã gửi yêu cầu thay requester trong hội thoại; None = gửi từ màn hình.
    via_agent_id: OpaqueId | None = None
    # Spec 058 §11: trường agent đổi (trống với thao tác khác hoặc yêu cầu gửi trước khi có tính năng này).
    changes: list[TemplateChangeFieldView] = Field(default_factory=list)
    approvers: list[TemplateChangeApprover] = Field(default_factory=list)
    requester_id: OpaqueId
    requester_name: str | None = None
    created_at: UtcDatetime
    expires_at: UtcDatetime
    updated_at: UtcDatetime
    decision: TemplateChangeDecisionView | None = None
    result: TemplateChangeResultView | None = None
    can_decide: bool
    # Viewer đã ẩn yêu cầu này khỏi "Yêu cầu của tôi" (chỉ ảnh hưởng hiển thị phía người gửi).
    dismissed: bool = False


class TemplateChangeList(ContractModel):
    """Mới nhất trước, tối đa 100. `can_propose` = viewer gửi được yêu cầu (FE đổi nút Lưu thành Gửi yêu cầu)."""

    items: list[TemplateChangeView]
    can_propose: bool
