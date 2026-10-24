"""Wire contract của thư viện Template (Spec 162): thẻ danh mục và Template của org, trang chi tiết, thêm vào org.

Không có người, kết nối hay giá trị slot. Xem trước thêm dùng đúng hình của xem trước nhập gói (`TemplateImportPreview`,
`bundle_digest` là digest định nghĩa) để FE dùng chung một hộp thoại.
"""

from typing import Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel

Category = Literal["general", "marketing", "sales", "operations", "support"]


class LocalizedText(ContractModel):
    vi: str
    en: str


class LibraryCounts(ContractModel):
    agents: int
    skills: int
    routines: int
    apps: int


class CatalogCopy(ContractModel):
    template_id: str
    version: int
    current: bool = Field(description="Bản thêm gần nhất trùng nội dung danh mục hiện tại; false = danh mục có bản mới hơn")


class CatalogCard(ContractModel):
    entry_id: str
    template_id: str
    title: LocalizedText
    summary: LocalizedText
    category: Category
    publisher: str
    signup: bool = Field(description="Dùng được khi tự đăng ký org")
    sample: bool = Field(description="Mẫu: dữ liệu và connector demo")
    counts: LibraryCounts
    in_org: CatalogCopy | None = Field(description="Bản org đã thêm từ mục này (gần nhất), null = chưa thêm")


class OrgTemplateCard(ContractModel):
    template_id: str
    name: str
    description: str
    version: int
    in_use: bool = Field(description="Org gốc đang chạy Template này")
    spaces: int = Field(description="Số space đang hoạt động ghim Template này")
    origin: str = Field(description="`catalog:<mục>` (thêm từ thư viện), `import` (nhập gói) hoặc `org`")
    counts: LibraryCounts


class LibraryView(ContractModel):
    catalog: list[CatalogCard]
    templates: list[OrgTemplateCard]


class LibraryAgent(ContractModel):
    agent_id: str
    name: str
    position: str
    responsibilities: str
    skills: list[str]
    reports_to: str | None = None
    disabled: bool
    starters: list[str] = Field(default_factory=list, description="Việc gợi ý ở hội thoại trống (TP-4)")


class LibraryCorpus(ContractModel):
    corpus_id: str
    description: str
    source: str = Field(description="Connector nguồn của corpus")


class LibraryKnowledge(ContractModel):
    conventions: str = Field(description="Quy ước chung (AGENTS.md), rút gọn")
    corpora: list[LibraryCorpus]


class LibrarySkill(ContractModel):
    skill_id: str
    name: str
    description: str
    required_tools: list[str]


class LibraryRoutine(ContractModel):
    routine_id: str
    schedule: str = Field(description="HH:MM hằng ngày")
    timezone: str
    target: str
    target_name: str
    task: str = Field(description="Nội dung việc, rút gọn")


class LibraryApp(ContractModel):
    app_id: str
    name: str
    kind: str = Field(description="`mcp` hoặc tên connector khác")
    tools: list[str]
    writes: int = Field(description="Số tool ghi hoặc có thể ghi (mọi lời gọi ghi luôn qua duyệt)")
    available: bool = Field(description="Connector có trong deployment này")


class LibraryRole(ContractModel):
    role_id: str
    title: str
    responsibilities: str


class LibrarySlot(ContractModel):
    name: str
    type: str
    required: bool
    description: str


class _Detail(ContractModel):
    team: list[LibraryAgent]
    knowledge: LibraryKnowledge
    skills: list[LibrarySkill]
    routines: list[LibraryRoutine]
    apps: list[LibraryApp]
    roles: list[LibraryRole]
    slots: list[LibrarySlot]


class CatalogDetail(CatalogCard, _Detail):
    name: str
    description: str


class OrgTemplateDetail(OrgTemplateCard, _Detail):
    pass


class LibraryAddPreviewCommand(CommandModel):
    as_template_id: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")


class LibraryAddCommand(CommandModel):
    expected_digest: str = Field(min_length=1, description="`bundle_digest` của bản xem trước")
    expected_version: int | None = Field(default=None, ge=1, description="Version mới nhất lúc xem trước; null = mới")
    as_template_id: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")
    note: str | None = Field(default=None, max_length=500)


class LibraryAddReceipt(ContractModel):
    template_id: str
    name: str
    version: int
    created: bool
    digest: str
