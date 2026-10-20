"""Wire contract của màn Spaces (`/api/v1/admin/spaces`, Spec 087 §6): org con của org gốc.

Danh sách chỉ có cấu hình (Template, giá trị slot, người và role) và số đếm; không có nội dung của org con.
"""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from api.schemas.common import CommandModel, ContractModel, UtcDatetime
from api.schemas.corpora import CorpusRefreshReceipt
from api.schemas.template_config import MemberSlug

SpaceStatus = Literal["active", "disabled"]
SlotValue = str
# Cùng ràng buộc với `template.model.TemplateId`.
TemplateIdField = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")]


class SpaceMemberInput(ContractModel):
    member_id: MemberSlug = Field(description="Người `user` active của org cha")
    role_ids: list[MemberSlug] = Field(default_factory=list, description="Role của Template trong space")


class SpaceMemberView(ContractModel):
    principal_id: MemberSlug
    display_name: str
    role_ids: list[MemberSlug]


class SpaceCorpusError(ContractModel):
    code: str = Field(description="Mã lỗi lần nạp gần nhất (vd `google_reauth_required`)")
    hint: str | None = Field(default=None, description="Cách sửa cho admin")
    at: UtcDatetime | None = None


class SpaceCorpusView(ContractModel):
    """Trạng thái một corpus Drive của bản dựng hiện hành (Spec 093 §1); không tên file, không nội dung."""

    corpus_id: str
    description: str
    status: Literal["ready", "pending"]
    documents: int | None = Field(default=None, ge=0, description="Số tài liệu của snapshot hiện hành")
    last_error: SpaceCorpusError | None = None
    attempted: bool = Field(description="Đã thử nạp từ lúc có version hiện hành (false = đang chờ tự nạp)")


class SpaceView(ContractModel):
    org_id: MemberSlug
    name: str
    status: SpaceStatus
    template_id: TemplateIdField
    version: int = Field(ge=1, description="Version định nghĩa Template mà space ghim")
    latest_version: int = Field(ge=1, description="Version định nghĩa mới nhất của org cha")
    template_version: int | None = Field(default=None, ge=1, description="Version bản dựng hiện hành của space")
    slot_values: dict[str, SlotValue]
    members: list[SpaceMemberView]
    disabled_agents: list[MemberSlug] = Field(description="Agent tắt trong space: không ai giữ role giám sát")
    corpora: list[SpaceCorpusView] = Field(default_factory=list, description="Corpus Drive của space (Spec 093 §1)")
    request_count: int = Field(ge=0)
    run_count: int = Field(ge=0)
    last_activity_at: UtcDatetime | None = None


class SpaceSlotOption(ContractModel):
    name: str
    type: Literal["drive_folder", "drive_file", "text"]
    required: bool
    description: str


class SpaceRoleOption(ContractModel):
    role_id: MemberSlug
    title: str


class SpaceTemplateOption(ContractModel):
    template_id: TemplateIdField
    name: str
    latest_version: int = Field(ge=1)
    versions: list[int]
    slots: list[SpaceSlotOption]
    roles: list[SpaceRoleOption]


class SpacePersonOption(ContractModel):
    principal_id: MemberSlug
    display_name: str
    blocked: bool = Field(description="Đang giữ `space.manage` ở org cha: không thêm được vào space (Spec 087 Q2)")


class SpacesView(ContractModel):
    items: list[SpaceView]
    templates: list[SpaceTemplateOption]
    people: list[SpacePersonOption]


class OpenSpaceCommand(CommandModel):
    """Mở org con từ một version định nghĩa Template của org cha (không có `version` = mới nhất)."""

    name: str = Field(min_length=1, max_length=120)
    template_id: TemplateIdField
    version: int | None = Field(default=None, ge=1)
    slot_values: dict[str, SlotValue] = Field(default_factory=dict)
    members: list[SpaceMemberInput] = Field(default_factory=list)


class UpdateSpaceCommand(CommandModel):
    """Chỉ trường gửi lên được đổi; `version` hoặc `slot_values` → dựng lại Template của space (version mới)."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    status: SpaceStatus | None = None
    version: int | None = Field(default=None, ge=1)
    slot_values: dict[str, SlotValue] | None = None
    expected_template_version: int = Field(ge=1, description="Version bản dựng caller đang thấy; lệch → 409")


class SpaceMembersCommand(CommandModel):
    """Thay toàn bộ người của space."""

    members: list[SpaceMemberInput]
    expected_template_version: int = Field(ge=1, description="Version bản dựng caller đang thấy; lệch → 409")


class SpaceReceipt(ContractModel):
    org_id: MemberSlug
    template_version: int = Field(ge=1)
    digest: str = Field(min_length=1)
    disabled_agents: list[MemberSlug]


class SpaceCorporaReceipt(ContractModel):
    """Kết quả làm mới corpus Drive của space (tóm tắt từng corpus, không có nội dung)."""

    org_id: MemberSlug
    items: list[CorpusRefreshReceipt]
