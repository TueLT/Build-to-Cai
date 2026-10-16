"""Wire contract của ticket yêu cầu thay đổi (`/api/v1/tickets`, Spec 065)."""

from typing import Any, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime

TicketType = Literal["wrong_answer", "new_capability", "access", "data", "other"]
TicketStatus = Literal["open", "in_progress", "resolved", "rejected"]
TicketCommentKind = Literal["comment", "status", "resolution"]


class CreateTicketCommand(CommandModel):
    """Tạo ticket từ trang Tickets (không có trích đoạn). `area` = `agent:<id>`, `skill:<id>`, `role:<id>` của Template hiện
    hành hoặc `unknown`; bỏ trống = không rõ."""

    title: str = Field(min_length=1, max_length=120)
    type: TicketType
    description: str = Field(min_length=1, max_length=8000)
    area: str | None = Field(default=None, max_length=80)


class TicketCommentCommand(CommandModel):
    text: str = Field(min_length=1, max_length=8000)


class TicketStatusCommand(CommandModel):
    status: TicketStatus


class TicketCommentView(ContractModel):
    """Một dòng trong luồng: bình luận (`comment`; `via_agent_id` khi agent viết thay người) hoặc dòng hệ thống (`status`,
    `resolution`)."""

    comment_id: OpaqueId
    author_id: OpaqueId
    author_name: str
    via_agent_id: OpaqueId | None = None
    via_agent_name: str | None = None
    kind: TicketCommentKind
    text: str
    created_at: UtcDatetime


class TicketExcerptTool(ContractModel):
    agent_id: OpaqueId
    tool_id: OpaqueId


class TicketExcerptView(ContractModel):
    """Trích đoạn lưu lúc tạo (§3): câu hỏi, câu trả lời (mỗi phần đã cắt ≤ ~2.000 ký tự), tên tool đã chạy (không input/output)."""

    question: str = ""
    answer: str | None = None
    tools: list[TicketExcerptTool] = []
    run_id: OpaqueId | None = None
    truncated: bool = False


class TicketSummaryView(ContractModel):
    ticket_id: OpaqueId
    number: int = Field(ge=1)
    ref: str
    title: str
    type: TicketType
    status: TicketStatus
    area: str | None = None
    created_by: OpaqueId
    created_by_name: str
    created_at: UtcDatetime
    updated_at: UtcDatetime
    resolved_version: int | None = None
    # Spec 087 §9: ticket gửi từ space (org con) nằm ở hàng đợi org cha; NULL = gửi từ chính org này.
    source_org_id: OpaqueId | None = None
    source_org_name: str | None = None
    last_comment: TicketCommentView | None = None


class TicketView(TicketSummaryView):
    """Chi tiết: mô tả, trích đoạn, nguồn tham chiếu (`{conversation_id, run_id}`, không cấp quyền đọc), luồng bình luận."""

    description: str
    excerpt: TicketExcerptView | None = None
    source: dict[str, Any] | None = None
    comments: list[TicketCommentView] = []
    can_manage: bool = False
    can_comment: bool = True


class TicketAreaOption(ContractModel):
    area: str
    label: str


class TicketList(ContractModel):
    """Người gửi thấy ticket của mình; `ticket.manage` thấy mọi ticket của org (tối đa 100, cập nhật mới nhất trước)."""

    items: list[TicketSummaryView]
    can_create: bool
    can_manage: bool
    area_options: list[TicketAreaOption] = []
