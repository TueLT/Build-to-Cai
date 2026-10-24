"""Wire contract của cấu hình Template và quản trị thành viên (`/api/v1/admin/template-config`, `/admin/members`; Spec 061).

Các mục của Template (`agents`, `skills`, `corpora`, ...) có đúng hình dạng file YAML tương ứng (`template.model`); wire
chỉ khai là danh sách object, server validate bằng chính model đó (`check_template`) nên lỗi chỉ đúng đường dẫn trường.
"""

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints

from api.schemas.common import CommandModel, ContractModel, OpaqueId

# Cùng ràng buộc với `template.model.Slug`.
MemberSlug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
Availability = Literal["available", "unavailable"]


class TemplateConfigContent(ContractModel):
    """Nội dung sửa được của Template hiện hành (không gồm `eval/`, `fixtures/`, `tool_manifests`).

    `people` là `{people: [...], supervisors: [...]}` đúng hình dạng people file (Spec 009 §2) của org hiện tại: người,
    role được gắn, tuyến báo cáo và người giám sát từng agent; lưu trong DB theo version chứ không nằm trong file Template.
    """

    name: str
    description: str
    shared_instructions: str
    agents: list[dict[str, Any]]
    skills: list[dict[str, Any]]
    corpora: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    effects: list[dict[str, Any]]
    roles: list[dict[str, Any]]
    rooms: list[dict[str, Any]]
    triggers: list[dict[str, Any]]
    rules: dict[str, Any]
    # Spec 047: phạm vi mặc định theo connector (`template.yaml`) cho agent không tự khai `connector_scopes`.
    default_scopes: dict[str, Any] = Field(default_factory=dict)
    people: dict[str, Any]


class ConfigRoleOption(ContractModel):
    role_id: MemberSlug
    title: str


class TemplateConfigOptions(ContractModel):
    """Giá trị chọn được cho các dropdown của form: model của catalog, tool built-in, role của Template."""

    model_refs: list[str]
    builtin_tools: list[str]
    roles: list[ConfigRoleOption]


class TemplateChoice(ContractModel):
    """Một mục của bộ chọn Template (Spec 087 §5): Template org đang dùng hoặc định nghĩa org gốc sở hữu mà không dùng."""

    template_id: OpaqueId
    name: str
    in_use: bool = Field(description="Org đang dùng (ghim) Template này")
    spaces: int = Field(ge=0, description="Số space đang hoạt động ghim Template này")


class TemplateSlotView(ContractModel):
    """Slot của định nghĩa (Spec 087 §3) và giá trị đang hiện ở chỗ dùng slot trong màn sửa: giá trị của org, hoặc giá trị
    giả `cai-slot-<tên>` khi org không dùng Template; None = slot tùy chọn org chưa điền."""

    name: str
    type: Literal["drive_folder", "drive_file", "text"]
    required: bool
    description: str = ""
    value: str | None = None


class TemplateConfigView(ContractModel):
    org_id: OpaqueId
    template_id: OpaqueId
    template_version: int = Field(ge=1, description="Version Template của org; khi `in_use` = false là version định nghĩa")
    in_use: bool = Field(default=True, description="False: Template org gốc sở hữu mà không dùng (Spec 087 §5); lưu chỉ "
                                                   "tạo version định nghĩa, không có mục người")
    digest: str = Field(min_length=1)
    managed_by: str | None = Field(default=None, description="Tên org cha khi org là space: Template chỉ đọc (Spec 087 §5)")
    content: TemplateConfigContent
    options: TemplateConfigOptions
    templates: list[TemplateChoice] = Field(default_factory=list, description="Bộ chọn Template (Spec 087 §5)")
    slots: list[TemplateSlotView] = Field(default_factory=list)


class SaveTemplateConfigCommand(CommandModel):
    """Mục vắng mặt = giữ nguyên; mục có mặt thay thế toàn bộ mục đó. Lệch `expected_template_version` → 409."""

    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")
    note: str | None = Field(default=None, max_length=500, description="Lý do thay đổi, hiện trong lịch sử version")
    template_id: OpaqueId | None = Field(default=None, description="Template cần sửa (Spec 087 §5); vắng = Template org "
                                                                   "đang dùng")
    name: str | None = Field(default=None, min_length=1)
    description: str | None = None
    shared_instructions: str | None = None
    agents: list[dict[str, Any]] | None = None
    skills: list[dict[str, Any]] | None = None
    corpora: list[dict[str, Any]] | None = None
    tools: list[dict[str, Any]] | None = None
    effects: list[dict[str, Any]] | None = None
    roles: list[dict[str, Any]] | None = None
    rooms: list[dict[str, Any]] | None = None
    triggers: list[dict[str, Any]] | None = None
    rules: dict[str, Any] | None = None
    default_scopes: dict[str, Any] | None = Field(default=None, description="Spec 047: phạm vi mặc định theo connector; "
                                                                          "cần agent.configure trên agent bị ảnh hưởng")
    people: dict[str, Any] | None = None


class SkillFileView(ContractModel):
    """Một file trong thư mục skill (Spec 063 §3): `text` = nội dung khi là text UTF-8 (file `references/…` sửa được trong
    `content.skills[].references`; `scripts/`, `assets/` chỉ xem), None khi là file nhị phân."""

    skill_id: MemberSlug
    path: str
    size: int = Field(ge=0)
    text: str | None = None
    truncated: bool = False


class TemplateConfigReceipt(ContractModel):
    template_version: int = Field(ge=1, description="Template version mới; version định nghĩa khi sửa Template org không "
                                                    "dùng")
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")
    changed_sections: list[str]


class CreateMemberCommand(CommandModel):
    """Thêm người vào org; `member_id` là định danh toàn cục, bất biến."""

    member_id: MemberSlug
    display_name: str = Field(min_length=1)
    role_ids: list[MemberSlug] = Field(default_factory=list)
    reports_to: MemberSlug | None = None
    availability: Availability = "available"
    position: str | None = None
    responsibilities: str | None = None
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class UpdateMemberCommand(CommandModel):
    """Chỉ các trường gửi lên được đổi. Người: tên, role, tuyến báo cáo, khả dụng, vị trí. Agent: `reports_to`
    (agent cha) và `supervisor_id` (người giám sát)."""

    display_name: str | None = Field(default=None, min_length=1)
    role_ids: list[MemberSlug] | None = None
    reports_to: MemberSlug | None = None
    availability: Availability | None = None
    position: str | None = None
    responsibilities: str | None = None
    supervisor_id: MemberSlug | None = None
    expected_template_version: int = Field(ge=1, description="Version caller đang thấy; lệch → 409")


class MemberWriteReceipt(ContractModel):
    member_id: MemberSlug
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")


class DeleteAgentReceipt(ContractModel):
    agent_id: MemberSlug
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1, description="Digest của Template version mới vừa ghi")
