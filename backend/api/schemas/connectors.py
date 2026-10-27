"""View và command trang "Kết nối" (Spec 016 §3): danh mục connector MCP của deployment cho org.

Không trả URL đầy đủ hay credential: chỉ origin đã chuẩn hóa của mục danh mục.
"""

from typing import Annotated, Literal

from pydantic import Field

from api.schemas.common import CommandModel, ContractModel, OpaqueId, UtcDatetime, Version

Reachability = Literal["reachable", "unreachable", "blocked", "misconfigured"]
RiskTier = Literal["R", "RX"]
# Tier của binding (Spec 022): W/X là tool ghi, chỉ chạy qua effect `kind: tool` đã duyệt.
BindingRiskTier = Literal["R", "RX", "W", "X"]
LimitName = Literal["max_output_chars", "max_response_bytes", "timeout_seconds"]
# Trạng thái tài khoản của org ở server có luồng OAuth (Spec 018); `unavailable` = không hỏi được server.
AccountState = Literal["not_connected", "connected", "reauth_required", "unavailable"]
# Lý do một tool của server không bind được (mã ổn định để FE dịch).
# `write_tool` (Spec 091 §4): tool ghi trên mục danh mục không `allow_write: true`. `destructive_hint` không còn sinh ra
# (tool phá dữ liệu nay là tool ghi tier X), giữ trong enum cho tương thích.
UnbindableReason = Literal["destructive_hint", "write_tool", "unsupported_schema", "tool_id_invalid", "tool_id_conflict",
                           "already_enabled"]
# Sức khỏe tài khoản (Spec 130 §4) và hành động gợi ý cho trang Kết nối.
AccountHealth = Literal["ok", "expiring", "reauth_required", "missing_scopes", "rate_limited", "degraded"]
AccountAction = Literal["reconnect", "grant_write"]
AccountId = Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]
# Spec 175: chế độ tài khoản của connector — `personal` (tài khoản của người hỏi) | `shared` (tài khoản của tổ chức).
AccountMode = Literal["personal", "shared"]


class ConnectorToolView(ContractModel):
    tool_id: OpaqueId
    remote_tool: str | None = None
    bound_agents: list[OpaqueId]
    risk_tier: BindingRiskTier | None = None
    # Tool ghi (Spec 022): effect `kind: tool` trỏ tới tool này (agent dùng qua effect, không gọi trực tiếp).
    bound_effects: list[OpaqueId] = []
    # Spec 032 (cách cũ): phạm vi khai ở binding (`allowed_folders`), áp cho mọi agent dùng tool.
    binding_scope: list[str] = []


class AgentScopeView(ContractModel):
    """Phạm vi tài nguyên một agent khai cho connector (Spec 039): tham chiếu như Template khai (id hoặc `env:NAME`)."""

    agent_id: OpaqueId
    read: list[str] = []
    write: list[str] = []
    # Spec 163 §2: agent không giới hạn thư mục trên connector (khai trong Template).
    unrestricted: bool = False


class ConnectorLimitsView(ContractModel):
    """Giới hạn đang áp cho lời gọi tới connector (Spec 022 §3). `custom`: giới hạn do mục danh mục khai riêng;
    giới hạn khác lấy env chung (`CAI_MCP_MAX_OUTPUT_CHARS`, `CAI_MCP_MAX_RESPONSE_BYTES`, `CAI_MCP_TIMEOUT_SECONDS`)."""

    max_output_chars: int
    max_response_bytes: int
    timeout_seconds: float
    custom: list[LimitName] = []


class ConnectedAccountView(ContractModel):
    """Một tài khoản đã kết nối của connector (Spec 130 §9.2): nhãn (email/tên), mặc định, sức khỏe; không bao giờ có
    token. `account_id` None + `legacy`: server cũ chỉ có một tài khoản (ngắt/kết nối lại theo connector)."""

    account_id: AccountId | None = None
    label: str | None = None
    default: bool = False
    status: Literal["connected", "reauth_required"]
    health: AccountHealth
    problems: list[str] = []
    action: AccountAction | None = None
    write_access: bool | None = None
    missing_scopes: list[str] = []
    connected_at: UtcDatetime | None = None
    last_ok_at: UtcDatetime | None = None
    last_error_code: str | None = None
    last_error_at: UtcDatetime | None = None
    # Refresh token / token dài hạn hết hạn lúc này (người dùng phải kết nối lại); None = không hết hạn hoặc không biết.
    expires_at: UtcDatetime | None = None
    rate_limited_until: UtcDatetime | None = None
    assets_count: int | None = None
    legacy: bool = False


class ConnectorAccountsView(ContractModel):
    """Danh sách tài khoản của connector (org, hoặc của chính người gọi với connector cá nhân) và sức khỏe gộp (xấu
    nhất); None = chưa có tài khoản."""

    connector_id: OpaqueId
    accounts: list[ConnectedAccountView]
    health: AccountHealth | None = None


class AccountUnlinkOneReceipt(ConnectorAccountsView):
    """Kết quả ngắt một tài khoản: server đã thu hồi token với nhà cung cấp chưa, cùng danh sách tài khoản còn lại."""

    revoked: bool


class AccountLinkCommand(CommandModel):
    """Body tùy chọn của account-link (Spec 130 §2): `account_id` = kết nối lại đúng tài khoản đó; bỏ trống = thêm
    tài khoản mới."""

    account_id: AccountId | None = None


class ConnectorAssetView(ContractModel):
    """Tài sản của một tài khoản (Page, tài khoản Instagram, ad account, kênh YouTube, property GA4…)."""

    id: str
    name: str | None = None
    kind: str | None = None
    currency: str | None = None
    timezone: str | None = None
    status: str | None = None
    url: str | None = None
    # Trần chi tiêu tháng admin đặt cho tài khoản quảng cáo (Spec 135), theo `currency`; None = chưa đặt.
    monthly_cap: float | None = None


class ConnectorAssetsView(ContractModel):
    connector_id: OpaqueId
    account_id: AccountId | None = None
    assets: list[ConnectorAssetView]


class ConnectorAccountView(ContractModel):
    """Tài khoản của connector ở server có luồng OAuth: chỉ trạng thái và email, không bao giờ có token.

    `kind: org` (Spec 018): account chung của org, `status`/`email`/`write_access` có nghĩa. `kind: user`
    (Spec 032): connector cá nhân — admin view chỉ thấy `linked_accounts` (số user đã link; None = không hỏi
    được server), trạng thái từng user nằm ở `/connectors/my`.

    Spec 175: mục có hai chế độ thì `kind` theo chế độ hiệu lực (`user` = Của từng người); `linked_accounts` có khi mục có
    chế độ Cá nhân, `status`/`email`/`accounts` của tài khoản tổ chức có khi mục có chế độ Dùng chung (ở chế độ Của từng
    người, tài khoản tổ chức còn kết nối không được dùng).
    """

    kind: Literal["org", "user"] = "org"
    status: AccountState | None = None
    email: str | None = None
    error_code: str | None = None
    # Spec 023: tài khoản đã cấp quyền ghi (server báo); False = kết nối lại để tool ghi chạy được; None = server không
    # báo (server cũ / không hỏi được).
    write_access: bool | None = None
    linked_accounts: int | None = None
    # Spec 130 §9.2 (`kind: org`): mọi tài khoản đã kết nối và sức khỏe gộp; `status`/`email` là của tài khoản mặc định.
    accounts: list[ConnectedAccountView] = []
    health: AccountHealth | None = None


class ConnectorUsageAgent(ContractModel):
    agent_id: OpaqueId
    name: str


class ConnectorUsageView(ContractModel):
    """Spec 092 §1: một định nghĩa Template org sở hữu (khác Template org đang chạy, version mới nhất) có binding của
    connector: agent dùng tool của connector và tên các space đang chạy định nghĩa đó."""

    template_id: OpaqueId
    name: str
    version: Version
    agents: list[ConnectorUsageAgent] = []
    spaces: list[str] = []


class ConnectorView(ContractModel):
    """Một mục danh mục: đã bật cho org chưa (có binding trong Template hiện hành), truy cập được không."""

    connector_id: OpaqueId
    name: str
    description: str
    origin: str
    risk_tier: RiskTier
    enabled: bool
    tools: list[ConnectorToolView]
    reachability: Reachability
    error_code: str | None = None
    latency_ms: int | None = None
    checked_at: UtcDatetime | None = None
    # Chỉ có với mục danh mục `org_oauth: true` (Spec 018); None = connector không có luồng kết nối tài khoản.
    account: ConnectorAccountView | None = None
    # Spec 022: deployment cho Template bind tool ghi (W/X) của mục này; giới hạn đang áp.
    allow_write: bool = False
    # Spec 131 §5: server có trang chọn file (nút "Chọn file cho cAI" trên dòng tài khoản).
    picker: bool = False
    limits: ConnectorLimitsView | None = None
    # Spec 039: loại phạm vi tài nguyên của mục danh mục (None = không hỗ trợ), có bắt buộc không, và phạm vi theo agent.
    scope_kind: str | None = None
    scope_required: bool = False
    agent_scopes: list[AgentScopeView] = []
    # Spec 092 §1: định nghĩa khác của org dùng connector (org con/space: rỗng).
    used_elsewhere: list[ConnectorUsageView] = []
    # Spec 175 §5: chế độ tài khoản mục hỗ trợ, chế độ hiệu lực (của org gốc) và version để đổi chế độ (0 = chưa chọn,
    # theo mặc định của danh mục). Mục không có tài khoản: rỗng/None.
    account_modes: list[AccountMode] = []
    account_mode: AccountMode | None = None
    account_mode_version: int = Field(default=0, ge=0)
    # Đổi được ở đây: mục có hai chế độ và caller ở org gốc (space đọc chế độ của org gốc, không đổi được).
    account_mode_editable: bool = False


class SetAccountModeCommand(CommandModel):
    """Đổi chế độ tài khoản của connector cho org gốc (Spec 175 §5); `expected_version` lấy từ `account_mode_version`."""

    mode: AccountMode
    expected_version: int = Field(ge=0)


class ConnectorAccountModeView(ContractModel):
    connector_id: OpaqueId
    account_mode: AccountMode
    account_mode_version: int = Field(ge=1)
    previous_mode: AccountMode


class ConnectorDirectoryView(ContractModel):
    template_version: Version
    items: list[ConnectorView]


class ConnectorPreviewTool(ContractModel):
    remote_tool: str
    # Tool ID sẽ ghi vào `tools.yaml` khi bật.
    tool_id: str
    description: str
    # Annotation server tự khai: chỉ để hiển thị, không cấp gì.
    read_only_hint: bool | None = None
    # Spec 091 §1, §4: tier suy ra (ghi vào binding khi bật) và đường duyệt của tool ghi (`auto` = bộ duyệt tự động ở
    # chế độ Tự động; `human` = luôn người duyệt). Tool đọc: `approval` null.
    # Giữ thứ tự giá trị như `template.model.ApprovalRoute`: typing cache Literal theo tập giá trị, nên lệch thứ tự làm
    # enum trong OpenAPI đổi theo thứ tự import.
    risk_tier: BindingRiskTier | None = None
    approval: Literal["human", "auto"] | None = None
    bindable: bool
    reason: UnbindableReason | None = None


class ConnectorPreviewView(ContractModel):
    """Kết quả `initialize` + `tools/list` qua egress guard; `manifest_digest` gửi lại khi bật."""

    connector_id: OpaqueId
    origin: str
    template_version: Version
    manifest_digest: OpaqueId
    enabled: bool
    tools: list[ConnectorPreviewTool]


class EnableConnectorCommand(CommandModel):
    expected_template_version: Version
    manifest_digest: OpaqueId
    # Tên tool phía server (`remote_tool`) admin đã chọn trong bản xem trước.
    tools: list[OpaqueId] = Field(min_length=1, max_length=50)


class DisableConnectorCommand(CommandModel):
    expected_template_version: Version


class ConnectorReceipt(ContractModel):
    """Kết quả bật/tắt: Template version hiện hành sau thao tác.

    Spec 092 §1: tắt connector có tài khoản (`org_oauth`/`user_oauth`) chỉ ngắt tài khoản, không ghi version:
    `template_version` = version hiện hành, `enabled` = Template còn binding của connector, `tool_ids` và
    `removed_from_agents` rỗng."""

    connector_id: OpaqueId
    template_version: Version
    enabled: bool
    tool_ids: list[OpaqueId]
    # Tắt connector không có tài khoản: agent bị gỡ tool của connector (hoặc effect tool trỏ tới tool đó) trong cùng
    # version.
    removed_from_agents: list[OpaqueId]
    # Tắt connector không có tài khoản: effect `kind: tool` trỏ tới tool của connector bị gỡ khỏi Template (Spec 022).
    removed_effects: list[OpaqueId] = []
    # Tắt connector có tài khoản: server đã thu hồi + xóa token (của org, hoặc của mọi user đã link) chưa; None = không
    # áp dụng.
    account_unlinked: bool | None = None


class ConnectorAccountLinkView(ContractModel):
    """Authorization URL để trình duyệt của admin đăng nhập tài khoản cho org (Spec 018 §1).

    URL chứa `state` dùng một lần, hết hạn ngắn; server (không phải cAI) nhận token ở callback.
    """

    connector_id: OpaqueId
    authorization_url: str


class SpendCapCommand(CommandModel):
    """Trần chi tiêu tháng của một tài khoản quảng cáo (Spec 135), đơn vị chính của tiền tệ tài khoản (200000 VND,
    25.5 USD); `null` = bỏ trần. Áp cho mỗi thay đổi agent đề xuất (một chiến dịch, một nhóm, một lần đổi ngân sách)."""

    monthly_cap: Annotated[float, Field(gt=0, le=1e12)] | None


class ConnectorSpendCapView(ContractModel):
    connector_id: OpaqueId
    ad_account_id: str
    monthly_cap: float | None = None
    currency: str | None = None


class ConnectorPickerLinkView(ContractModel):
    """Trang chọn file của server cho một tài khoản (Spec 131 §5): URL mang state niêm phong dùng một lần, hết hạn sau
    `expires_in` giây; trình duyệt mở trong cửa sổ con, chọn xong server đưa về trang Kết nối
    (`?picker=picked&count=&account=`)."""

    connector_id: OpaqueId
    account_id: AccountId
    picker_url: str
    expires_in: int


# --- Tài khoản cá nhân của chính mình (Spec 032) ---


class MyAccountView(ContractModel):
    """Trạng thái tài khoản Google cá nhân của chính người gọi ở server (chỉ trạng thái và email, không token)."""

    kind: Literal["user"] = "user"
    status: AccountState
    email: str | None = None
    error_code: str | None = None
    write_access: bool | None = None
    accounts: list[ConnectedAccountView] = []
    health: AccountHealth | None = None


class MyConnectorView(ContractModel):
    """Một mục danh mục có chế độ Cá nhân (Spec 175: chế độ hiệu lực Cá nhân, hoặc Dùng chung mà người gọi còn tài khoản
    cá nhân cũ) nhìn từ phía người gọi: connector đã bật chưa + tài khoản của chính mình."""

    connector_id: OpaqueId
    name: str
    description: str
    risk_tier: RiskTier
    allow_write: bool = False
    picker: bool = False
    enabled: bool = False
    tool_ids: list[OpaqueId] = []
    account: MyAccountView
    # Spec 175 §5: `shared` = tổ chức đang dùng tài khoản chung; tài khoản cá nhân cũ của người gọi không được dùng.
    account_mode: AccountMode = "personal"


class MyConnectorsView(ContractModel):
    template_version: Version
    subject: OpaqueId
    items: list[MyConnectorView]
    # Spec 057 (sửa 06/10/2026): email Google đã liên kết của người gọi — kết nối tài khoản cá nhân chỉ nhận đúng tài
    # khoản này (server từ chối tài khoản khác, `reason=account_mismatch`). None = chưa liên kết (như trước).
    expected_email: str | None = None


class MyAccountLinkView(ContractModel):
    """Authorization URL để trình duyệt của người gọi đăng nhập tài khoản Google cá nhân (Spec 032)."""

    connector_id: OpaqueId
    authorization_url: str


class MyAccountUnlinkReceipt(ContractModel):
    """Kết quả ngắt tài khoản cá nhân của chính mình: server đã thu hồi token với Google chưa."""

    connector_id: OpaqueId
    revoked: bool
    account: MyAccountView
