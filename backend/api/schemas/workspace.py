"""Wire contract của workspace và artifact theo người (`/api/v1/me/workspace`, `/api/v1/me/artifacts`; Spec 068 §4, tên
theo Spec 084).

Không route nào nhận HTML từ client (`extra=forbid`): HTML của artifact cá nhân chỉ vào từ file `.artifact.html` của hội
thoại (`file_id`), artifact dùng chung từ Template. `ref` của một widget trên bố cục: `platform:<id>` (component của core),
`user:<artifact_id>` (artifact cá nhân), `template:<artifact_key>` (artifact của Template); route `/me/artifacts/{ref}` chỉ
nhận hai loại sau.
"""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from api.schemas.common import CommandModel, ContractModel, ErrorBody, OpaqueId, UtcDatetime

# Cỡ khởi đầu của widget (`default_size` của thẻ Template, `size` khi ghim): đổi ra ô lưới bằng `SIZE_GRID`
# (task_services/workspace.py).
WidgetSize = Literal["s", "m", "l"]
WidgetRef = Annotated[str, Field(min_length=3, max_length=120, pattern=r"^(platform|user|template):[A-Za-z0-9_-]{1,100}$")]
ArtifactRef = Annotated[str, Field(min_length=3, max_length=120, pattern=r"^(user|template):[A-Za-z0-9_-]{1,100}$")]

# Lưới của bố cục (Spec 068 §1): 12 cột, hàng cao cố định; một widget cao tối đa 24 hàng. `y` có trần để JSONB không
# nhận số tuỳ ý: bố cục đã dồn lên (float up) của 50 widget cao nhất cũng không vượt 50 × 24 hàng.
GRID_COLUMNS = 12
MAX_ITEM_ROWS = 24
MAX_LAYOUT_Y = 50 * MAX_ITEM_ROWS


class LayoutItem(ContractModel):
    """Vị trí và cỡ của một widget trên lưới (như `gridPos` của Grafana): `x`, `w` tính theo cột (0–11, 1–12), `y`, `h`
    theo hàng; `x + w ≤ 12`. Server không kiểm chồng lấn — web dồn bố cục lên khi đọc."""

    ref: WidgetRef
    x: int = Field(ge=0, le=GRID_COLUMNS - 1)
    y: int = Field(ge=0, le=MAX_LAYOUT_Y)
    w: int = Field(ge=1, le=GRID_COLUMNS)
    h: int = Field(ge=1, le=MAX_ITEM_ROWS)

    @model_validator(mode="after")
    def _inside_grid(self) -> "LayoutItem":
        if self.x + self.w > GRID_COLUMNS:
            raise ValueError(f"widget vượt lưới: x + w phải ≤ {GRID_COLUMNS}")
        return self


class WorkspaceLayoutView(ContractModel):
    """Bố cục (mỗi widget một ô lưới, theo thứ tự hàng rồi cột); `version` 0 = chưa lưu lần nào (bố cục mặc định)."""

    items: list[LayoutItem]
    version: int = Field(ge=0)


class ArtifactSourceView(ContractModel):
    """Nguồn của version hiện hành (chỉ để truy nguồn; hội thoại/file có thể đã bị xoá)."""

    kind: Literal["artifact_render"]
    file_id: OpaqueId | None = None
    conversation_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    agent_id: OpaqueId | None = None
    prompt: str | None = None


class ArtifactView(ContractModel):
    """Artifact cá nhân. `revision` (= `version` dạng chuỗi) là giá trị gửi ở `artifact_version` khi lưu state."""

    ref: WidgetRef
    artifact_id: OpaqueId
    title: str
    version: int = Field(ge=1)
    revision: str
    html_sha256: str
    size_bytes: int = Field(ge=0)
    source: ArtifactSourceView
    archived: bool = False
    created_at: UtcDatetime
    updated_at: UtcDatetime
    # Spec 068 §7: artifact có nguồn số liệu làm mới được (`POST …/refresh`); không kèm số liệu.
    refreshable: bool = False


class TemplateArtifactView(ContractModel):
    """Artifact dùng chung của Template viewer thấy được (theo `roles` của artifact). `revision` = sha256 của file."""

    ref: WidgetRef
    artifact_key: str
    title: str
    description: str = ""
    default_size: WidgetSize
    default_in_workspace: bool = False
    revision: str
    html_sha256: str
    size_bytes: int = Field(ge=0)
    refreshable: bool = False


class ArtifactStateView(ContractModel):
    """State của viewer cho một artifact. `state` null + `artifact_version` null = chưa có state cho version hiện hành
    (artifact vừa dựng lại, Q1); `version` vẫn là version của dòng để gửi `expected_version`."""

    state: Any = None
    version: int = Field(ge=0)
    artifact_version: str | None = None


class ArtifactDataError(ContractModel):
    """Lỗi của một nguồn ở lần làm mới gần nhất: `code` ∈ `denied`, `source_unavailable`, `tool_error`, `not_json`,
    `too_large`, `truncated`. Không kèm nội dung kết quả tool."""

    key: str
    code: Literal["denied", "source_unavailable", "tool_error", "not_json", "too_large", "truncated"]
    message: str


class ArtifactDataView(ContractModel):
    """Số liệu của artifact theo người xem (Spec 068 §7): `data` theo `key` của nguồn (`caiCard.data`), `data_as_of` là
    mốc lấy số; artifact Template chưa làm mới lần nào → `data` và `data_as_of` null. Nguồn lỗi giữ số của lần trước và
    nằm trong `errors`."""

    data: dict[str, Any] | None = None
    data_as_of: UtcDatetime | None = None
    errors: list[ArtifactDataError] = []


class RefreshTooSoonBody(ErrorBody):
    """429 `refresh_too_soon`: bấm Làm mới dồn trong 5 giây; thử lại sau `retry_after` giây."""

    retry_after: int = Field(ge=1)


class WorkspaceView(ContractModel):
    """Workspace của chính viewer. Không kèm HTML: lấy qua `GET /me/artifacts/{ref}/content`."""

    layout: WorkspaceLayoutView
    artifacts: list[ArtifactView]
    template_artifacts: list[TemplateArtifactView]
    states: dict[str, ArtifactStateView]


class WorkspaceLayoutCommand(CommandModel):
    items: list[LayoutItem] = Field(max_length=50)
    expected_version: int = Field(ge=0)


class CreateArtifactCommand(CommandModel):
    """Lưu artifact từ file `.artifact.html` của hội thoại (`artifact_render`). `prompt`: câu người dùng gõ để tạo
    artifact (nếu có)."""

    file_id: OpaqueId = Field(max_length=64)
    add_to_layout: bool = True
    size: WidgetSize = "m"
    prompt: str | None = Field(default=None, max_length=1000)


class ArtifactVersionCommand(CommandModel):
    """"Dựng lại": version mới từ file artifact mới của cùng hội thoại."""

    file_id: OpaqueId = Field(max_length=64)
    prompt: str | None = Field(default=None, max_length=1000)


class PatchArtifactCommand(CommandModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    archived: bool | None = None


class ArtifactStateCommand(CommandModel):
    """`state` JSON bất kỳ (≤ 20 000 ký tự khi serialize); `artifact_version` = `revision` của artifact lúc đọc."""

    state: Any = None
    artifact_version: str = Field(min_length=1, max_length=80)
    expected_version: int = Field(ge=0)


class ArtifactCreatedView(ContractModel):
    artifact: ArtifactView
    layout: WorkspaceLayoutView


class ArtifactChangedView(ContractModel):
    artifact: ArtifactView


class LayoutConflictBody(ErrorBody):
    """409 `version_conflict`: bố cục hiện hành để web gộp theo `ref` rồi lưu lần nữa."""

    current: WorkspaceLayoutView


class StateConflictBody(ErrorBody):
    """409 `version_conflict` / `artifact_version_conflict`: state hiện hành của server."""

    current: ArtifactStateView
