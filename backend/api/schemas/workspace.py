"""Wire contract của workspace theo người (`/api/v1/me/workspace`, Spec 068 §4).

Không route nào nhận HTML từ client (`extra=forbid`): HTML của thẻ cá nhân chỉ vào từ file `.widget.html` của hội thoại
(`file_id`), thẻ dùng chung từ Template. `ref` của một widget: `platform:<id>` (component của core), `user:<widget_id>`
(thẻ cá nhân), `template:<widget_key>` (thẻ của Template).
"""

from typing import Annotated, Any, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, ErrorBody, OpaqueId, UtcDatetime

WidgetSize = Literal["s", "m", "l"]
WidgetRef = Annotated[str, Field(min_length=3, max_length=120, pattern=r"^(platform|user|template):[A-Za-z0-9_-]{1,100}$")]


class LayoutItem(ContractModel):
    ref: WidgetRef
    size: WidgetSize


class WorkspaceLayoutView(ContractModel):
    """Bố cục theo thứ tự hiện; `version` 0 = chưa lưu lần nào (bố cục mặc định)."""

    items: list[LayoutItem]
    version: int = Field(ge=0)


class WidgetSourceView(ContractModel):
    """Nguồn của version hiện hành (chỉ để truy nguồn; hội thoại/file có thể đã bị xoá)."""

    kind: Literal["widget_render"]
    file_id: OpaqueId | None = None
    conversation_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    agent_id: OpaqueId | None = None
    prompt: str | None = None


class UserWidgetView(ContractModel):
    """Thẻ cá nhân. `revision` (= `version` dạng chuỗi) là giá trị gửi ở `widget_version` khi lưu state."""

    ref: WidgetRef
    widget_id: OpaqueId
    title: str
    version: int = Field(ge=1)
    revision: str
    html_sha256: str
    size_bytes: int = Field(ge=0)
    source: WidgetSourceView
    archived: bool = False
    created_at: UtcDatetime
    updated_at: UtcDatetime


class TemplateWidgetView(ContractModel):
    """Thẻ dùng chung của Template viewer thấy được (theo `roles` của thẻ). `revision` = sha256 của file thẻ."""

    ref: WidgetRef
    widget_key: str
    title: str
    description: str = ""
    default_size: WidgetSize
    default_in_workspace: bool = False
    revision: str
    html_sha256: str
    size_bytes: int = Field(ge=0)


class WidgetStateView(ContractModel):
    """State của viewer cho một thẻ. `state` null + `widget_version` null = chưa có state cho version hiện hành của thẻ
    (thẻ vừa dựng lại, Q1); `version` vẫn là version của dòng để gửi `expected_version`."""

    state: Any = None
    version: int = Field(ge=0)
    widget_version: str | None = None


class WorkspaceView(ContractModel):
    """Workspace của chính viewer. Không kèm HTML: lấy qua `GET /me/workspace/widgets/{ref}/content`."""

    layout: WorkspaceLayoutView
    widgets: list[UserWidgetView]
    template_widgets: list[TemplateWidgetView]
    states: dict[str, WidgetStateView]


class WorkspaceLayoutCommand(CommandModel):
    items: list[LayoutItem] = Field(max_length=50)
    expected_version: int = Field(ge=0)


class CreateWidgetCommand(CommandModel):
    """Ghim thẻ từ file `.widget.html` của hội thoại (`widget_render`). `prompt`: câu người dùng gõ để tạo thẻ (nếu có)."""

    file_id: OpaqueId = Field(max_length=64)
    add_to_layout: bool = True
    size: WidgetSize = "m"
    prompt: str | None = Field(default=None, max_length=1000)


class WidgetVersionCommand(CommandModel):
    """"Dựng lại": version mới từ file thẻ mới của cùng hội thoại."""

    file_id: OpaqueId = Field(max_length=64)
    prompt: str | None = Field(default=None, max_length=1000)


class PatchWidgetCommand(CommandModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)
    archived: bool | None = None


class WidgetStateCommand(CommandModel):
    """`state` JSON bất kỳ (≤ 20 000 ký tự khi serialize); `widget_version` = `revision` của thẻ lúc đọc."""

    state: Any = None
    widget_version: str = Field(min_length=1, max_length=80)
    expected_version: int = Field(ge=0)


class WidgetCreatedView(ContractModel):
    widget: UserWidgetView
    layout: WorkspaceLayoutView


class WidgetChangedView(ContractModel):
    widget: UserWidgetView


class LayoutConflictBody(ErrorBody):
    """409 `version_conflict`: bố cục hiện hành để web gộp theo `ref` rồi lưu lần nữa."""

    current: WorkspaceLayoutView


class StateConflictBody(ErrorBody):
    """409 `version_conflict` / `widget_version_conflict`: state hiện hành của server."""

    current: WidgetStateView
