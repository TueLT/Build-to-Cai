"""Wire contract của tab Role config (`/api/v1/admin/roles`, Spec 056).

Khác dashboard chỉ đọc (Spec 013), view ở đây trả **giá trị cấu hình role** của Template hiện hành
(role_id, title, permissions) — đây là dữ liệu cấu hình org, không phải nội dung hội thoại/payload.
Route đọc cần `admin.view`; route ghi cần `role.manage` và mỗi lần lưu tạo Template version mới.
"""

from typing import Annotated, Literal

from governance.auth.actions import Action
from pydantic import Field, StringConstraints
from template.connector_units import UNIT_PATTERN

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
    # Spec 058: caller không có `role.manage` nhưng có `template.propose` → lưu thành yêu cầu gửi admin duyệt.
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


# --- Policy role trên connector (Spec 069) ---

# Đơn vị connector: `google:<namespace>` (dịch vụ Google) hoặc `server_ref` (`directory:<id>` / `env:NAME`).
# Map theo đơn vị dùng khóa `str` (xem UpdateRoleConnectorPolicyCommand).
ConnectorUnit = Annotated[str, StringConstraints(pattern=UNIT_PATTERN)]
ConnectorLevel = Literal["none", "read", "write"]


class ConnectorColumnView(ContractModel):
    """Một cột của ma trận: đơn vị connector và các tool MCP thuộc đơn vị đó."""

    key: ConnectorUnit
    label: str
    kind: Literal["google", "other"]
    product: str | None = Field(default=None, description="Namespace dịch vụ Google; chỉ có khi kind = google")
    tool_ids: list[str] = Field(default_factory=list)


class RoleConnectorLevelsView(ContractModel):
    """Mức role đã khai trên từng đơn vị; đơn vị không có trong `levels` = Chưa khai (không giới hạn thêm)."""

    role_id: RoleSlug
    title: str
    levels: dict[str, ConnectorLevel] = Field(default_factory=dict)


class AgentConnectorCellView(ContractModel):
    """Quyền của agent trên một đơn vị, tính từ tool/effect đã bind; `capped` = có tool ghi nhưng connector không cho ghi."""

    access: Literal["read", "write"]
    capped: bool = False


class AgentConnectorRowView(ContractModel):
    agent_id: OpaqueId
    cells: dict[str, AgentConnectorCellView] = Field(default_factory=dict)


class RoleConnectorPolicyView(ContractModel):
    """Ma trận "Policy theo actor" theo Template version hiện hành."""

    org_id: OpaqueId
    template_version: int = Field(ge=1)
    can_manage: bool
    columns: list[ConnectorColumnView] = Field(default_factory=list)
    roles: list[RoleConnectorLevelsView] = Field(default_factory=list)
    agents: list[AgentConnectorRowView] = Field(default_factory=list)


class UpdateRoleConnectorPolicyCommand(CommandModel):
    """Đổi mức các ô: `roles[role_id][unit]` = mức mới, `null` = xóa (Chưa khai). Ô không gửi giữ nguyên."""

    # Khóa là role_id / đơn vị connector; kiểu `str` thay cho pattern để OpenAPI sinh `additionalProperties` (FE typegen
    # không hiểu `patternProperties`). Khóa sai bị check_template từ chối (422).
    roles: dict[str, dict[str, ConnectorLevel | None]] = Field(min_length=1)
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class RoleConnectorPolicyReceipt(ContractModel):
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")
