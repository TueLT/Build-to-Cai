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


class RoleAssigneeView(ContractModel):
    """Một người/agent đang gắn với role (chỉ hiển thị + chọn khi gán; `id` là principal/member ID)."""

    id: OpaqueId
    display_name: str = Field(min_length=1)


class RoleView(ContractModel):
    """Role của Template hiện hành; `updated_at` là thời điểm ghi version chứa nội dung này.

    `people` là người đang giữ role (role_memberships của version hiện hành); `agents` là agent có
    `supervisor_role` = role này — người giữ role chạy được đúng các agent đó (`agent.execute`).
    """

    role_id: RoleSlug
    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)
    people: list[RoleAssigneeView] = Field(default_factory=list)
    agents: list[RoleAssigneeView] = Field(default_factory=list)


class RoleConfigView(ContractModel):
    """Toàn bộ role của org theo Template version hiện hành.

    `can_manage` cho FE biết caller có `role.manage` (hiện chế độ sửa) hay chỉ `admin.view`
    (chỉ đọc). `available_people`/`available_agents` là danh sách gán được của org (người active,
    agent của Template) để FE dựng dropdown gán. Route ẩn/hiện tab vẫn theo `admin.view`.
    """

    org_id: OpaqueId
    template_version: int = Field(ge=1)
    can_manage: bool
    roles: list[RoleView] = Field(default_factory=list)
    available_people: list[RoleAssigneeView] = Field(default_factory=list)
    available_agents: list[RoleAssigneeView] = Field(default_factory=list)


class RoleWriteReceipt(ContractModel):
    """Kết quả một lần lưu: mỗi lưu tạo Template version mới (bất biến) rồi mới trả receipt."""

    role_id: RoleSlug
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")


class CreateRoleCommand(CommandModel):
    """Tạo role mới; `role_id` là định danh vĩnh viễn (được member/interaction/effect tham chiếu).

    Gán (tùy chọn, gộp trong cùng lần lưu version): `people` = principal giữ role; `agents` = agent
    có `supervisor_role` = role này (agent chỉ có một role giám sát nên gán là chuyển role giám sát);
    `agent_moves` = agent bị gỡ khỏi role này cần chuyển tới role đích (tránh agent mất người giám
    sát). Không gửi (`None`) = không đụng gán hiện có.
    """

    role_id: RoleSlug
    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)
    people: list[RoleSlug] | None = None
    agents: list[RoleSlug] | None = None
    agent_moves: dict[str, str] = Field(default_factory=dict)
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class UpdateRoleCommand(CommandModel):
    """Sửa role: replace toàn bộ trường khai được. `role_id` không đổi (đường dẫn là định danh).

    `people`/`agents` là tập cuối sau lưu; `None` = giữ nguyên gán hiện có (tương thích client cũ —
    không bao giờ vô tình gỡ hết người). `agent_moves` chỉ định role đích cho agent bị gỡ.
    """

    title: str = Field(min_length=1)
    responsibilities: str = ""
    reports_to: RoleSlug | None = None
    permissions: list[RolePermissionView] = Field(default_factory=list)
    people: list[RoleSlug] | None = None
    agents: list[RoleSlug] | None = None
    agent_moves: dict[str, str] = Field(default_factory=dict)
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class DeleteRoleCommand(CommandModel):
    """Xóa role chỉ khi không còn tham chiếu (member giữ role, interaction, effect, corpora, room)."""

    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")
