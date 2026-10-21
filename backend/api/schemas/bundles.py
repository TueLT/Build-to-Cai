"""Wire contract của xuất/nhập gói `cai-bundle` (ADR 030; Spec 160 skill, Spec 161 Template và space).

Xuất trả thẳng `application/zip`. Nhập gửi multipart: phần `file` (gói) cộng field chữ (`template_id`, `as_template_id`,
`options` là JSON của lệnh áp). Xem trước không ghi gì; lệnh áp gửi lại đúng file kèm `expected_bundle_digest`.
"""

from typing import Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel


class BundleIssue(ContractModel):
    file: str
    path: str
    message: str


class BundleFileChange(ContractModel):
    path: str
    change: Literal["add", "update", "remove"]
    diff: str = Field(description="Unified diff (rỗng với file byte)")


class BundleAgentSummary(ContractModel):
    agent_id: str
    name: str
    disabled: bool = False


class BundleSlotSummary(ContractModel):
    name: str
    type: str
    required: bool
    description: str = ""


class BundleConnectorSummary(ContractModel):
    server_ref: str
    available: bool = Field(description="Connector có trong danh mục của deployment này")
    tools: int


class BundleTemplateSummary(ContractModel):
    agents: list[BundleAgentSummary]
    skills: list[str]
    roles: list[str]
    slots: list[BundleSlotSummary]
    connectors: list[BundleConnectorSummary]
    corpora: int
    artifacts: int
    triggers: int
    has_scripts: bool


class BundleSpaceMember(ContractModel):
    principal_id: str
    display_name: str
    role_ids: list[str]
    match: Literal["ok", "not_in_org", "space_manager"] = Field(
        description="ok = người active của org nhập; not_in_org = bỏ qua; space_manager = hàng rào Q2, bỏ qua")


class BundleSpacePrefill(ContractModel):
    name: str
    slot_values: dict[str, str]
    members: list[BundleSpaceMember]


class TemplateImportPreview(ContractModel):
    """Xem trước nhập Template/space (Spec 161 §2); `issues` không rỗng hoặc `mode` in_use/unchanged → không áp được."""

    bundle_digest: str
    kind: Literal["template", "space"]
    template_id: str
    source_template_id: str | None = None
    name: str
    description: str
    mode: Literal["new", "new_version", "unchanged", "in_use", "invalid"]
    current_version: int | None = None
    next_version: int | None = None
    summary: BundleTemplateSummary | None = None
    files: list[BundleFileChange]
    issues: list[BundleIssue]
    needs_connector_manage: bool
    space: BundleSpacePrefill | None = None


class TemplateImportCommand(CommandModel):
    """Field `options` (JSON) của `POST /admin/template-config/import`."""

    expected_bundle_digest: str = Field(min_length=1)
    expected_version: int | None = Field(default=None, ge=1, description="Version mới nhất lúc xem trước; null = mới")
    as_template_id: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")
    note: str | None = Field(default=None, max_length=500)


class TemplateImportReceipt(ContractModel):
    template_id: str
    name: str
    version: int
    created: bool
    digest: str
    space: BundleSpacePrefill | None = None


class SkillImportFile(ContractModel):
    path: str
    size: int


class SkillImportItem(ContractModel):
    source_id: str
    skill_id: str
    name: str
    description: str
    status: Literal["new", "conflict", "unchanged", "invalid"]
    required_tools: list[str]
    files: list[SkillImportFile]
    has_scripts: bool
    notes: list[str]
    issues: list[BundleIssue]
    diff: str
    bound_agents: list[str] = Field(description="Agent đang gắn skill cùng id (ghi đè đổi hành vi ở run mới)")


class SkillImportAgent(ContractModel):
    agent_id: str
    name: str
    disabled: bool
    tools: list[str]


class SkillImportPreview(ContractModel):
    bundle_digest: str
    template_id: str
    template_name: str
    template_version: int
    skills: list[SkillImportItem]
    ignored_files: list[str]
    agents: list[SkillImportAgent]


class SkillImportChoice(CommandModel):
    source_id: str = Field(min_length=1)
    action: Literal["add", "overwrite", "rename", "skip"]
    skill_id: str | None = Field(default=None, description="Id mới khi action = rename")
    bind_agents: list[str] = Field(default_factory=list, max_length=50)


class SkillImportCommand(CommandModel):
    """Field `options` (JSON) của `POST /admin/template-config/skills/import`."""

    expected_bundle_digest: str = Field(min_length=1)
    expected_template_version: int = Field(ge=1)
    template_id: str | None = Field(default=None, min_length=1, max_length=63)
    note: str | None = Field(default=None, max_length=500)
    skills: list[SkillImportChoice] = Field(min_length=1, max_length=100)


class SkillImportReceipt(ContractModel):
    template_version: int
    digest: str
    changed_sections: list[str]
    skills: list[str]
