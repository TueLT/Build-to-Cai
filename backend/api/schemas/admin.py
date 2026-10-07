"""Response view của dashboard quản trị chỉ đọc (Spec 013 §2–§4).

Chỉ metadata: ID, trạng thái, thời điểm, người/agent, mã lý do/lỗi, digest. Không có field nào chứa
nội dung hội thoại, output, payload, evidence, kết quả tool, giá trị Template hay secret.
"""

from typing import Literal

from pydantic import Field

from api.schemas.common import ContractModel, Cursor, OpaqueId, Revision, Sequence, UtcDatetime
from api.schemas.enums import RunStatus, WaitReason

RequestStatus = Literal["queued", "active", "finished", "cancelled", "failed"]
ApprovalKind = Literal["effect", "assignment", "step"]
ApprovalState = Literal["pending", "expired", "approved", "rejected", "superseded"]
Reachability = Literal["reachable", "unreachable", "blocked", "misconfigured", "not_checked"]
DriftState = Literal["in_sync", "drift", "unknown"]
AuditDecision = Literal["allow", "deny"]
ChangeKind = Literal["added", "removed", "changed"]


class AdminOverviewView(ContractModel):
    """Tổng quan của org: số đang chạy/chờ theo trạng thái hiện tại (không lọc thời gian); số sự kiện
    (run lỗi, phê duyệt hết hạn, dead letter, lỗi tool call) trong 24 giờ gần nhất theo thời điểm xảy ra."""

    org_id: OpaqueId
    window_start: UtcDatetime = Field(description="Đầu cửa sổ 24 giờ, chỉ áp cho các số liệu sự kiện")
    generated_at: UtcDatetime
    runs_running: int = Field(ge=0, description="Run đang ở trạng thái running, bất kể lúc tạo")
    runs_waiting: int = Field(ge=0, description="Run đang queued/waiting_children/waiting_human, bất kể lúc tạo")
    runs_failed: int = Field(ge=0, description="Run chuyển failed trong 24 giờ (theo lần cập nhật cuối)")
    approvals_pending: int = Field(ge=0, description="Proposal pending chưa quá hạn, bất kể lúc tạo")
    approvals_expired: int = Field(ge=0, description="Proposal pending có hạn (expires_at) rơi vào 24 giờ gần nhất")
    dead_letters: int = Field(ge=0, description="Request chuyển failed trong 24 giờ (theo lần cập nhật cuối)")
    tool_call_errors: int = Field(ge=0, description="Audit tool_call khác ok trong 24 giờ")
    # Chỗ nối LangSmith (Spec 013 §4): tracing luôn tắt ở spec này; link trace khi có CAI_TRACE_URL_TEMPLATE.
    tracing_enabled: bool
    trace_links_enabled: bool


class AdminRunView(ContractModel):
    run_id: OpaqueId
    status: RunStatus
    wait_reason: WaitReason | None = None
    agent_id: OpaqueId
    initiator_id: OpaqueId
    parent_run_id: OpaqueId | None = None
    request_id: OpaqueId | None = None
    conversation_id: OpaqueId | None = None
    failure_code: str | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    sequence: Sequence
    # trace_id ổn định của run (UUID suy từ run_id, Spec 038; run gốc = trace id); trace_url chỉ có khi cấu hình
    # CAI_TRACE_URL_TEMPLATE.
    trace_id: OpaqueId
    trace_url: str | None = None


class AdminRunPage(ContractModel):
    items: list[AdminRunView]
    next_cursor: Cursor | None = None


class AdminRequestView(ContractModel):
    request_id: OpaqueId
    conversation_id: OpaqueId
    requester_id: OpaqueId
    target_agent_id: OpaqueId
    status: RequestStatus
    run_id: OpaqueId | None = None
    enqueue_sequence: Sequence
    attempts: int = Field(ge=0)
    lease_expires_at: UtcDatetime | None = None
    next_attempt_at: UtcDatetime | None = None
    failure_code: str | None = None
    claimed_at: UtcDatetime | None = None
    created_at: UtcDatetime
    updated_at: UtcDatetime
    sequence: Sequence


class AdminRequestPage(ContractModel):
    items: list[AdminRequestView]
    next_cursor: Cursor | None = None


class AdminDecisionView(ContractModel):
    """Decision của đúng revision; không có comment (nội dung người duyệt viết)."""

    decision_id: OpaqueId
    actor_id: OpaqueId
    choice: Literal["approve", "reject", "revise"]
    decided_at: UtcDatetime


class AdminApprovalView(ContractModel):
    proposal_id: OpaqueId
    revision: Revision
    kind: ApprovalKind
    action: str
    status: Literal["pending", "approved", "rejected", "superseded"]
    # `expired` = còn pending nhưng đã quá hạn.
    state: ApprovalState
    run_id: OpaqueId
    approver_ref: OpaqueId
    recipient_ref: OpaqueId
    created_at: UtcDatetime
    expires_at: UtcDatetime
    sequence: Sequence
    decision: AdminDecisionView | None = None


class AdminApprovalPage(ContractModel):
    items: list[AdminApprovalView]
    next_cursor: Cursor | None = None


class AdminConnectorServerView(ContractModel):
    """Một MCP server: `origin` đã resolve (không path, không credential); `server_ref` là tên biến env."""

    origin: str | None = None
    server_ref: str | None = None
    allowlisted: bool
    reachability: Reachability
    error_code: str | None = None
    latency_ms: int | None = None
    checked_at: UtcDatetime | None = None
    cached: bool
    tool_ids: list[OpaqueId]


class AdminConnectorLimitsView(ContractModel):
    """Giới hạn đang áp cho lời gọi tool (Spec 022 §3); `custom` = giới hạn do mục danh mục khai riêng."""

    max_output_chars: int
    max_response_bytes: int
    timeout_seconds: float
    custom: list[Literal["max_output_chars", "max_response_bytes", "timeout_seconds"]] = []


class AdminConnectorToolView(ContractModel):
    tool_id: OpaqueId
    connector: Literal["mcp"]
    remote_tool: str
    # W/X (Spec 022): tool ghi, chỉ chạy qua effect `kind: tool` đã được con người duyệt.
    risk_tier: Literal["R", "RX", "W", "X"]
    server_ref: str
    server_origin: str | None = None
    input_schema_digest: str | None = None
    drift: DriftState
    drift_reason: Literal["not_pinned", "origin_changed", "tool_missing", "schema_changed", "destructive_hint"] | None = None
    # Agent dùng tool: bind trực tiếp hoặc qua effect `kind: tool` (Spec 022).
    bound_agents: list[OpaqueId]
    allow_write: bool = False
    limits: AdminConnectorLimitsView | None = None


class AdminToolCallView(ContractModel):
    """Dòng audit `tool_call` (Spec 012 §4.8): không có args thô hay nội dung trả về."""

    sequence: Sequence
    created_at: UtcDatetime
    requester_id: OpaqueId
    agent_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    tool_id: OpaqueId
    decision: AuditDecision
    result: str | None = None
    duration_ms: int | None = None
    target_origin: str | None = None
    call_id: str | None = None


class AdminConnectorsView(ContractModel):
    template_version: int | None = None
    servers: list[AdminConnectorServerView]
    tools: list[AdminConnectorToolView]
    recent_calls: list[AdminToolCallView]


class AdminAuditEventView(ContractModel):
    event_id: OpaqueId
    sequence: Sequence
    created_at: UtcDatetime
    event: str
    actor_id: str
    agent_id: str | None = None
    run_id: str | None = None
    resource_type: str
    resource_id: str
    decision: str
    reason_code: str | None = None
    policy_version: str | None = None
    call_id: str | None = None
    connector: str | None = None
    target_origin: str | None = None
    duration_ms: int | None = None


class AdminAuditPage(ContractModel):
    items: list[AdminAuditEventView]
    next_cursor: Cursor | None = None


class AdminTemplateVersionView(ContractModel):
    version: int = Field(ge=1)
    template_id: str
    digest: str
    created_by: str
    created_at: UtcDatetime
    current: bool
    # Spec 061: lý do admin ghi khi lưu từ màn Template; None với version do seed/CLI hoặc editor khác.
    note: str | None = None


class AdminTemplateVersionPage(ContractModel):
    items: list[AdminTemplateVersionView]
    next_cursor: Cursor | None = None


class AdminFieldChange(ContractModel):
    """Đường dẫn trường (list theo ID phần tử nếu có) và loại thay đổi; không kèm giá trị."""

    path: str
    change: ChangeKind


class AdminFileChange(ContractModel):
    file: str
    change: ChangeKind
    fields: list[AdminFieldChange]


class AdminTemplateDiffView(ContractModel):
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)
    from_digest: str
    to_digest: str
    files: list[AdminFileChange]
