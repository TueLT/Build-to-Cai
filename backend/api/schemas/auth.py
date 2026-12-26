"""Schema của `/api/v1/auth` (Spec 057 §1): cấu hình đăng nhập, danh tính hiện tại, đăng xuất; tự đăng ký org (Spec 098)."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from api.schemas.common import CommandModel, ContractModel, OpaqueId

# Spec 098 §2: tên tổ chức và tên người 1–80 ký tự (bỏ khoảng trắng đầu/cuối).
SignupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class AuthConfigView(ContractModel):
    """Công khai: web dùng để hiện nút "Đăng nhập bằng Google" và bộ chọn người mẫu."""

    google_enabled: bool
    # Bộ chọn người mẫu (`X-Dev-User`) chỉ khi `CAI_DEV_IDENTITY=1` ở local/test/demo (Q1).
    dev_identity_enabled: bool
    # Spec 140 §7: trang Trợ giúp hiện link trang trạng thái / trung tâm trợ giúp ngoài khi deployment cấu hình.
    status_page_url: str | None = None
    help_center_url: str | None = None


class AuthMeView(ContractModel):
    """Danh tính đã xác minh của request. `auth_method`: `google` (cookie phiên) hoặc `dev` (người mẫu, banner Q1)."""

    principal_id: OpaqueId
    org_id: OpaqueId
    display_name: str
    auth_method: Literal["google", "dev"]
    # Email Google admin đã nhập cho người này (nếu có).
    google_email: str | None = None


class OrgMembershipView(ContractModel):
    """Một org người dùng là thành viên (Spec 087 §7). `parent_org_id` có giá trị = space của org đó."""

    org_id: OpaqueId
    name: str
    parent_org_id: OpaqueId | None = None
    # Org của request này (header `X-CAI-Org`, mặc định org gốc).
    current: bool


class AuthMembershipsView(ContractModel):
    """Org của người dùng cho bộ chuyển org; org gốc trước. Web gửi org đang chọn trong header `X-CAI-Org`."""

    items: list[OrgMembershipView]


class DevPersonaView(ContractModel):
    """Một người mẫu: principal, tên hiển thị, role ở org gốc và ``Tên space · Tên role`` cho role trong space."""

    principal_id: OpaqueId
    display_name: str
    roles: list[str]


class DevPersonaOrgView(ContractModel):
    """Người mẫu của một org gốc; `template_name` là tên Template org đang dùng (None khi org chưa có Template)."""

    org_id: OpaqueId
    org_name: str
    template_name: str | None = None
    people: list[DevPersonaView]


class DevPersonasView(ContractModel):
    """Công khai khi bật dev identity: người mẫu cho bộ chọn ở màn đăng nhập, lấy từ DB thay vì chép tay ở web."""

    items: list[DevPersonaOrgView]


class LogoutReceipt(ContractModel):
    """`signed_out` = có phiên Google bị thu hồi; cookie luôn bị xóa."""

    signed_out: bool


class SignupTemplateText(ContractModel):
    vi: str
    en: str


class SignupTemplate(ContractModel):
    """Template của danh mục dùng được khi tự đăng ký (Spec 162 §3)."""

    entry_id: str
    title: SignupTemplateText
    summary: SignupTemplateText
    category: str
    agents: int
    skills: int


class SignupView(ContractModel):
    """Màn tạo tổ chức (Spec 098 §2): tài khoản Google vừa đăng nhập (chưa thuộc org nào); `available` = hôm nay còn suất
    tự đăng ký; `templates` = Template chọn được (Spec 162), mục đầu là mặc định."""

    email: str
    display_name: str
    available: bool
    templates: list[SignupTemplate]


class CreateSignupOrgCommand(CommandModel):
    """Tạo org mới; người gửi thành admin (`org-admin`). Không có trường chọn org có sẵn. `template`: mục danh mục
    `signup` (Spec 162), mặc định `starter`."""

    org_name: SignupName
    display_name: SignupName
    template: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")


class SignupOrgCreated(ContractModel):
    """Org vừa tạo; phiên `cai_session` đặt bằng cookie. `next`: đường dẫn web, hoặc URL đồng ý kết nối Calendar của
    Google như lần đăng nhập đầu (Spec 057)."""

    org_id: OpaqueId
    next: str


class SessionView(ContractModel):
    """Một phiên đăng nhập Google còn hiệu lực của chính người gọi (Spec 112 §3). `current` = phiên của request này.
    `user_agent` cắt ở 256 ký tự; `ip_hint` là mạng rút gọn (IPv4 /24, IPv6 /48), không phải IP đầy đủ."""

    session_id: OpaqueId
    current: bool
    auth_method: Literal["google"]
    created_at: datetime
    last_seen_at: datetime
    # Hạn tuyệt đối (phải đăng nhập lại); phiên còn hết hạn sớm hơn nếu không dùng quá `CAI_SESSION_IDLE_SECONDS`.
    expires_at: datetime
    user_agent: str | None = None
    ip_hint: str | None = None


class SessionsView(ContractModel):
    """Phiên còn hiệu lực của chính người gọi, dùng gần nhất trước. Người mẫu (dev identity) không có phiên → rỗng.
    `idle_timeout_seconds` = hạn khi không dùng của deployment (`CAI_SESSION_IDLE_SECONDS`) để trang giải thích cho người
    dùng."""

    items: list[SessionView]
    idle_timeout_seconds: int


class RevokeOtherSessionsReceipt(ContractModel):
    """Số phiên khác vừa bị đăng xuất (phiên hiện tại giữ nguyên)."""

    revoked: int
