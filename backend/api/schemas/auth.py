"""Schema của `/api/v1/auth` (Spec 057 §1): cấu hình đăng nhập, danh tính hiện tại, đăng xuất."""

from typing import Literal

from api.schemas.common import ContractModel, OpaqueId


class AuthConfigView(ContractModel):
    """Công khai: web dùng để hiện nút "Đăng nhập bằng Google" và bộ chọn người mẫu."""

    google_enabled: bool
    # Bộ chọn người mẫu (`X-Dev-User`) chỉ khi `CAI_DEV_IDENTITY=1` ở local/test/demo (Q1).
    dev_identity_enabled: bool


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
    """Một người mẫu: principal, tên hiển thị, tên các role theo Template hiện hành của org."""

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
