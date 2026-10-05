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


class LogoutReceipt(ContractModel):
    """`signed_out` = có phiên Google bị thu hồi; cookie luôn bị xóa."""

    signed_out: bool
