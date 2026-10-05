"""Wire contract của tab Role config (`/api/v1/admin/roles`, Spec 056).

Khác dashboard chỉ đọc (Spec 013), view ở đây trả **giá trị cấu hình role** của Template hiện hành
(role_id, title, permissions) — đây là dữ liệu cấu hình org, không phải nội dung hội thoại/payload.
Route đọc cần `admin.view`; route ghi cần `role.manage` và mỗi lần lưu tạo Template version mới.
"""

from typing import Annotated

from governance.auth.actions import Action
from pydantic import Field, StringConstraints

from api.schemas.common import CommandModel, ContractModel, OpaqueId

# Cùng ràng buộc với `template.model.ResourceSpec` (nguồn sự thật là validate Template; khai lại ở
# đây để 400/422 của wire rõ ràng, không phụ thuộc parse model Template).
ResourceSpec = Annotated[str, StringConstraints(
    pattern=r"^(self|(agent|corpus|role|tool|org):[a-z0-9][a-z0-9_-]{0,62})$")]
# Cùng ràng buộc với `template.model.Slug`.
RoleSlug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]


class RolePermissionView(ContractModel):
    """Một dòng permission của role: action + resource, đúng ngữ nghĩa `roles.yaml`."""

    action: Action
    resource: ResourceSpec


class RoleView(ContractModel):
    """Role của Template hiện hành; `updated_at` là thời điểm ghi version chứa nội dung này."""

    role_id: RoleSlug
    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)


class RoleConfigView(ContractModel):
    """Toàn bộ role của org theo Template version hiện hành.

    `can_manage` cho FE biết caller có `role.manage` (hiện chế độ sửa) hay chỉ `admin.view`
    (chỉ đọc). Route ẩn/hiện tab vẫn theo `admin.view` như các tab khác.
    """

    org_id: OpaqueId
    template_version: int = Field(ge=1)
    can_manage: bool
    # Spec 057: caller không có `role.manage` nhưng có `template.propose` → lưu thành yêu cầu gửi admin duyệt.
    can_propose: bool = False
    roles: list[RoleView] = Field(default_factory=list)


class RoleWriteReceipt(ContractModel):
    """Kết quả một lần lưu: mỗi lưu tạo Template version mới (bất biến) rồi mới trả receipt."""

    role_id: RoleSlug
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")


class CreateRoleCommand(CommandModel):
    """Tạo role mới; `role_id` là định danh vĩnh viễn (được member/interaction/effect tham chiếu)."""

    role_id: RoleSlug
    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class UpdateRoleCommand(CommandModel):
    """Sửa role: replace toàn bộ trường khai được. `role_id` không đổi (đường dẫn là định danh)."""

    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class DeleteRoleCommand(CommandModel):
    """Xóa role chỉ khi không còn tham chiếu (member giữ role, interaction, effect, corpora, room)."""

    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")
