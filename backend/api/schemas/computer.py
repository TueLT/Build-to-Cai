"""View và command của máy tính agent `/api/v1/computer` (Spec 171 §6, Spec 172 §4/§7).

Không trả token, endpoint hay header của backend; mật khẩu đã lưu chỉ có gợi ý tài khoản (`ng•••@example.com`). Giá trị
người dùng nhập ở thẻ đăng nhập riêng chỉ đi trong body của `POST .../sign-in`, không có trong view nào.
"""

from typing import Annotated, Any, Literal

from pydantic import Field

from api.schemas.common import (
    CommandModel,
    ContractModel,
    OpaqueId,
    Sequence,
    UtcDatetime,
    Version,
)

ComputerKind = Literal["browser", "desktop"]
SessionStatus = Literal["starting", "ready", "ending", "ended", "failed"]
Controller = Literal["agent", "user"]
ActionClass = Literal["read", "navigate", "interact", "consequential", "handoff", "blocked", "control"]
ActionDecision = Literal["allowed", "pending", "approved", "denied", "refused", "failed", "blocked"]
Actor = Literal["agent", "user", "platform"]
PolicyMode = Literal["allow_all", "allowlist"]
FieldKind = Literal["username", "password", "code", "other"]
FieldId = Annotated[str, Field(pattern=r"^f_[0-9]{1,12}$")]
SignInValue = Annotated[str, Field(min_length=1, max_length=512)]
DomainPattern = Annotated[str, Field(min_length=1, max_length=253)]
LoginId = Annotated[str, Field(pattern=r"^cl_[a-f0-9]{32}$")]


class BlockedHostView(ContractModel):
    host: str
    count: int = Field(ge=0)


class ComputerSessionView(ContractModel):
    """Một phiên máy tính (một agent × một người × một loại). `waiting_for_user`: agent đang chờ người (đăng nhập,
    giao bước); `blocked`: host trang đã chặn trong phiên (chính sách mạng, mạng nội bộ)."""

    session_id: OpaqueId
    agent_id: OpaqueId
    principal_id: OpaqueId
    kind: ComputerKind
    backend: str
    status: SessionStatus
    controller: Controller
    control_since: UtcDatetime | None = None
    url: str | None = None
    title: str | None = None
    viewport: list[int] = Field(min_length=2, max_length=2)
    blocked: list[BlockedHostView] = []
    created_at: UtcDatetime
    last_active_at: UtcDatetime
    expires_at: UtcDatetime
    ended_at: UtcDatetime | None = None
    end_reason: str | None = None
    waiting_for_user: bool
    # Phiên trên máy của chính người dùng (Spec 173); None = máy cloud.
    device_id: OpaqueId | None = None


class ComputerSessionsView(ContractModel):
    items: list[ComputerSessionView]


class ControlCommand(CommandModel):
    """`take`: người tiếp quản (agent dừng ở bước kế); `return`: trả quyền cho agent."""

    action: Literal["take", "return"]


class EndSessionReceipt(ContractModel):
    ended: bool
    session: ComputerSessionView | None = None


class ComputerActionView(ContractModel):
    """Một dòng trace (Spec 172 §7): hành động của agent, thao tác của người (tiếp quản, đăng nhập) hoặc của nền tảng.
    `reason` là mã ổn định (`submit_detected`, `deny_list`, `private_network`…) để FE dịch."""

    action_id: OpaqueId
    session_id: OpaqueId
    run_id: OpaqueId | None = None
    agent_id: OpaqueId
    member: str
    args: dict[str, Any] = {}
    classification: ActionClass
    reason: str | None = None
    decision: ActionDecision
    outcome: str | None = None
    url: str | None = None
    title: str | None = None
    has_screenshot: bool
    actor: Actor
    started_at: UtcDatetime
    duration_ms: int | None = None
    seq: Sequence


class ComputerActionsView(ContractModel):
    items: list[ComputerActionView]


class LiveTicketView(ContractModel):
    """Vé một lần dùng trong `expires_in` giây cho websocket `path?ticket=` (Spec 171 §2)."""

    ticket: str
    expires_in: int
    path: str


class SignInFieldView(ContractModel):
    field_id: FieldId
    label: str
    kind: FieldKind


class SavedLoginView(ContractModel):
    login_id: LoginId
    agent_id: OpaqueId
    origin: str
    username_hint: str
    created_at: UtcDatetime
    last_used_at: UtcDatetime | None = None


class SignInFieldsView(ContractModel):
    """Ô đăng nhập trên trang đang mở (nhãn + loại, không giá trị) và mật khẩu đã lưu cho đúng origin đó."""

    url: str
    origin: str
    fields: list[SignInFieldView]
    saved_logins: list[SavedLoginView]


class SignInCommand(CommandModel):
    """Giá trị cho từng ô (`field_id` của danh sách ô). `origin` là origin lúc đọc ô: trang đã sang origin khác → 409
    `page_changed`, không gõ gì. `save`: mã hoá tài khoản + mật khẩu để lần sau dùng lại (cần cả hai)."""

    origin: str = Field(min_length=1, max_length=300)
    values: dict[FieldId, SignInValue] = Field(min_length=1, max_length=8)
    submit: bool = True
    save: bool = False


class SavedSignInCommand(CommandModel):
    """Dùng mật khẩu đã lưu — người phải chọn nó trên thẻ (không bao giờ tự điền)."""

    login_id: LoginId
    submit: bool = True


class SignInReceipt(ContractModel):
    filled: int = Field(ge=0)
    submitted: bool
    saved_login: SavedLoginView | None = None


class SavedLoginsView(ContractModel):
    items: list[SavedLoginView]


class DeletedReceipt(ContractModel):
    deleted: bool


class ResetCommand(CommandModel):
    """Đặt lại máy của agent: kết thúc phiên, xoá hồ sơ (cookie, đăng nhập của trang); `logins` xoá cả mật khẩu đã lưu."""

    logins: bool = True


class AdminResetCommand(CommandModel):
    """Admin đặt lại máy của một agent: một người (`principal_id`) hoặc mọi người dùng agent đó trong org."""

    agent_id: OpaqueId
    principal_id: OpaqueId | None = None
    logins: bool = True


class ResetReceipt(ContractModel):
    sessions: int = Field(ge=0)
    profiles: int = Field(ge=0)
    logins: int = Field(ge=0)


class NetworkPolicyView(ContractModel):
    """Chính sách mạng của org (Spec 172 §4). `deployment_deny`: danh sách chặn của deployment, luôn áp, không sửa
    được ở đây; mạng nội bộ luôn bị chặn."""

    mode: PolicyMode
    allow: list[str]
    deny: list[str]
    ask: list[str]
    version: Version
    deployment_deny: list[str]


class NetworkPolicyCommand(CommandModel):
    """Ghi đè cả chính sách. Mẫu: `example.com` (gồm subdomain) hoặc `*.example.com`. `expected_version` lệch → 409."""

    mode: PolicyMode
    allow: list[DomainPattern] = Field(default=[], max_length=500)
    deny: list[DomainPattern] = Field(default=[], max_length=500)
    ask: list[DomainPattern] = Field(default=[], max_length=500)
    expected_version: Version
