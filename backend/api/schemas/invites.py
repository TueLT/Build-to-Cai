"""Schema lời mời vào tổ chức (Spec 114, AD-2): phía quản trị `/api/v1/admin/invites` và trang nhận lời mời công khai
`/api/v1/auth/signup/invites/*`."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId

RoleId = Annotated[str, Field(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
# Token của link: base64url 43 ký tự (32 byte); nhận rộng hơn một chút, sai thì như lời mời không còn dùng được.
InviteToken = Annotated[str, Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
InviteStatus = Literal["pending", "accepted", "revoked", "expired"]


class CreateInviteCommand(CommandModel):
    """Lời mời mới. `email` có → gửi email (lời mời chỉ dùng được với tài khoản Google có đúng email đó); không có → lời
    mời bằng link (ai mở link và đăng nhập Google bằng tài khoản chưa thuộc tổ chức nào cũng nhận được, một lần).
    `role_ids`: role ở org gốc (có thể rỗng khi có space). `space_org_id` + `space_role_ids`: vào một space với các role
    đó. `locale`: ngôn ngữ email (mặc định ngôn ngữ của người mời)."""

    email: str | None = Field(default=None, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role_ids: list[RoleId] = Field(default_factory=list, max_length=20)
    space_org_id: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    space_role_ids: list[RoleId] = Field(default_factory=list, max_length=20)
    locale: Literal["vi", "en"] | None = None


class InviteView(ContractModel):
    """Một lời mời của org gốc. `status`: `expired` = đang chờ nhưng quá `expires_at`. `email_sent`: đã đưa email vào
    hàng gửi (trạng thái gửi ở outbox email)."""

    invite_id: OpaqueId
    kind: Literal["email", "link"]
    email: str | None
    role_ids: list[str]
    space_org_id: str | None
    space_name: str | None
    space_role_ids: list[str]
    locale: Literal["vi", "en"]
    status: InviteStatus
    created_by: OpaqueId
    created_by_name: str
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    accepted_member_id: str | None
    accepted_member_name: str | None
    email_sent: bool


class InviteCreated(ContractModel):
    """`accept_path`: `/invite#<token>`, chỉ trả một lần (web ghép origin của mình để admin sao chép); gửi lại cùng
    `Idempotency-Key` thì null. Server chỉ giữ hash của token."""

    invite: InviteView
    accept_path: str | None


class InviteRoleOption(ContractModel):
    role_id: str
    title: str
    # Role cấp `space.manage`: không đi cùng việc vào space (Spec 087 Q2).
    manages_spaces: bool = False


class InviteSpaceOption(ContractModel):
    org_id: str
    name: str
    roles: list[InviteRoleOption]


class InviteOptions(ContractModel):
    roles: list[InviteRoleOption]
    spaces: list[InviteSpaceOption]


class InvitePage(ContractModel):
    """Lời mời đang chờ và lời mời đã nhận/thu hồi trong 30 ngày, mới nhất trước; lựa chọn cho form mời."""

    items: list[InviteView]
    options: InviteOptions
    pending_limit: int


class InviteTokenCommand(CommandModel):
    """Token lấy từ phần `#` của link (không bao giờ nằm trong URL gửi lên server)."""

    token: InviteToken


class InvitePreview(ContractModel):
    """Trang `/invite` trước khi nhận: tổ chức, người mời, role, space, email được mời đã che một phần, hạn dùng.
    `google_email`: tài khoản Google vừa đăng nhập (cookie `cai_signup`) hoặc null; `email_matches`: khớp email được mời
    (null khi chưa đăng nhập hoặc lời mời bằng link)."""

    org_name: str
    inviter_name: str
    roles: list[str]
    space_name: str | None
    space_roles: list[str]
    email_hint: str | None
    expires_at: datetime
    google_email: str | None
    email_matches: bool | None


class InviteAcceptedView(ContractModel):
    """Đã vào tổ chức; phiên `cai_session` đặt bằng cookie. `next`: đường dẫn web."""

    org_id: OpaqueId
    member_id: OpaqueId
    next: str
