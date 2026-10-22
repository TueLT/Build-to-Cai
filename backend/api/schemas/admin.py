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


class AdminAttentionItem(ContractModel):
    """Việc cần admin chú ý (Spec 093 §2); chỉ số đếm và mã, không tên file hay nội dung của space."""

    kind: Literal["documents_not_loaded", "connection_needs_reconnect"]
    org_id: OpaqueId = Field(description="Org có tài liệu chưa nạp, hoặc org kết nối (org gốc) của tài khoản")
    name: str = Field(description="Tên org/space, hoặc tên connector")
    detail: str | None = Field(default=None, description="Mã lỗi nạp gần nhất, hoặc trạng thái tài khoản")
    hint: str | None = Field(default=None, description="Cách sửa")
    pending: int | None = Field(default=None, ge=0, description="Số corpus Drive chưa sẵn sàng")
    total: int | None = Field(default=None, ge=0, description="Số corpus Drive của org")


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
    attention: list[AdminAttentionItem] = Field(default_factory=list, description="Mục cần chú ý (Spec 093 §2)")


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


class AdminAgentStatView(ContractModel):
    """Số liệu 24 giờ gần nhất của một agent (theo lúc tạo run). Chỉ đếm và thời lượng, không có nội dung."""

    agent_id: OpaqueId
    runs: int = Field(ge=0, description="Số run tạo trong 24 giờ")
    succeeded: int = Field(ge=0)
    failed: int = Field(ge=0)
    waiting_approvals: int = Field(ge=0, description="Phê duyệt đang chờ của run thuộc agent này, tính theo hiện tại")
    p50_duration_ms: int | None = Field(default=None, ge=0, description="Trung vị thời lượng của run đã thành công")
    hourly: list[int] = Field(description="24 phần tử, từ 24 giờ trước tới giờ hiện tại: số run tạo mỗi giờ")


class AdminAgentStatsView(ContractModel):
    """Số liệu theo agent của org. Chỉ có agent có hoạt động trong cửa sổ hoặc có phê duyệt đang chờ."""

    window_start: UtcDatetime
    generated_at: UtcDatetime
    hourly: list[int] = Field(description="24 phần tử, từ 24 giờ trước tới giờ hiện tại: số run tạo mỗi giờ của cả org")
    hourly_failed: list[int] = Field(description="Như `hourly` nhưng chỉ run đã lỗi")
    agents: list[AdminAgentStatView]


MetricsRange = Literal["24h", "7d", "14d"]
MetricsGroup = Literal["none", "agent"]


class AdminMetricSeries(ContractModel):
    """Một chuỗi theo thời gian (cả org, hoặc một agent khi nhóm theo agent). Mọi danh sách có đúng một phần tử mỗi khoảng."""

    key: str = Field(max_length=256, description="`all` khi không nhóm; mã agent khi nhóm theo agent")
    runs: list[int] = Field(description="Số trace (run gốc) tạo trong khoảng")
    success: list[int] = Field(description="Trong đó đã thành công")
    error: list[int] = Field(description="Trong đó đã lỗi")
    p50_ms: list[int | None] = Field(description="Thời lượng trung vị của trace đã kết thúc; null khi không có")
    p99_ms: list[int | None] = Field(description="Phân vị 99 của thời lượng; null khi không có")
    tool_calls: list[int] = Field(description="Số lời gọi tool (audit) trong khoảng")
    tool_errors: list[int] = Field(description="Trong đó không thành công")


class AdminRunMetricsView(ContractModel):
    """Số liệu theo thời gian cho tab Trace (kiểu Monitoring của LangSmith). Chỉ số đếm và thời lượng, không nội dung."""

    window_start: UtcDatetime
    generated_at: UtcDatetime
    range: MetricsRange
    group_by: MetricsGroup
    bucket_hours: int = Field(ge=1, description="Độ dài mỗi khoảng, tính bằng giờ")
    buckets: list[UtcDatetime] = Field(description="Thời điểm bắt đầu của từng khoảng")
    series: list[AdminMetricSeries]


LangSmithState = Literal["ok", "tracing_off", "unavailable"]
LlmGroup = Literal["none", "model"]


class AdminLlmSeries(ContractModel):
    """Một chuỗi lời gọi model theo thời gian (cả org, hoặc một model khi nhóm theo model)."""

    key: str = Field(max_length=256, description="`all` khi không nhóm; tên model khi nhóm theo model")
    calls: list[int]
    errors: list[int]
    prompt_tokens: list[int]
    completion_tokens: list[int]
    cost_usd: list[float] = Field(description="Chi phí theo bảng giá model (LangSmith cho `llm-metrics`, sổ usage của cAI "
                                              "cho `cost-metrics`)")
    p50_ms: list[int | None]
    p99_ms: list[int | None]


class AdminTraceRowView(ContractModel):
    """Một trace gốc đọc từ LangSmith. Nếu khớp một run cAI của org thì kèm run_id, agent, người yêu cầu (mở được chi tiết);
    không khớp thì các trường đó rỗng. Chỉ số đo."""

    trace_id: str = Field(max_length=64)
    run_id: str | None = Field(default=None, max_length=80)
    agent_id: str | None = Field(default=None, max_length=200)
    initiator_id: str | None = Field(default=None, max_length=200)
    run_status: RunStatus | None = None
    name: str = Field(max_length=200)
    state: Literal["ok", "error", "running"]
    started_at: UtcDatetime
    duration_ms: int | None = Field(default=None, ge=0)
    total_tokens: int = Field(ge=0)
    total_cost_usd: float | None = Field(default=None, ge=0)
    trace_url: str | None = None


class AdminTraceListView(ContractModel):
    """Danh sách mọi trace gốc của project LangSmith trong khoảng thời gian (Spec 062)."""

    state: LangSmithState
    error_type: str | None = Field(default=None, max_length=80)
    truncated: bool = False
    window_start: UtcDatetime
    generated_at: UtcDatetime
    range: MetricsRange
    total: int = Field(default=0, ge=0)  # số trace gốc LangSmith trả về trong khoảng thời gian
    matched: int = Field(default=0, ge=0)  # trong đó số khớp một run cAI của org
    traces: list[AdminTraceRowView]


class AdminLlmMetricsView(ContractModel):
    """Lời gọi model, token và chi phí theo thời gian, đọc từ LangSmith (Spec 062). Chỉ số đo, không nội dung."""

    state: LangSmithState
    error_type: str | None = Field(default=None, max_length=80)
    truncated: bool = False
    window_start: UtcDatetime
    generated_at: UtcDatetime
    range: MetricsRange
    group_by: LlmGroup
    bucket_hours: int = Field(ge=1)
    buckets: list[UtcDatetime]
    series: list[AdminLlmSeries]


class AdminFeedbackSeries(ContractModel):
    key: str = Field(max_length=256, description="Tên khóa phản hồi (feedback key) trên LangSmith")
    count: list[int] = Field(description="Số lượt chấm trong khoảng")
    avg: list[float | None] = Field(description="Điểm trung bình trong khoảng; null khi chưa có điểm")


class AdminFeedbackMetricsView(ContractModel):
    """Điểm phản hồi của trace theo thời gian, đọc từ LangSmith. Hệ thống cAI chưa tự tạo điểm; chỉ hiện điểm đã có ở đó."""

    state: LangSmithState
    error_type: str | None = Field(default=None, max_length=80)
    truncated: bool = False
    window_start: UtcDatetime
    generated_at: UtcDatetime
    range: MetricsRange
    bucket_hours: int = Field(ge=1)
    buckets: list[UtcDatetime]
    series: list[AdminFeedbackSeries]


TraceState = Literal["ok", "tracing_off", "not_found", "unavailable"]
TraceSpanKind = Literal["agent", "model", "tool", "assignment", "wait", "step"]
TraceSpanStatus = Literal["ok", "error", "running", "wait"]


class AdminTraceSpanView(ContractModel):
    """Một bước của run: chỉ cấu trúc (tên, loại, trạng thái, thời lượng, token, mã lỗi), không có input/output."""

    span_id: str = Field(min_length=1, max_length=64)
    parent_span_id: str | None = Field(default=None, max_length=64)
    depth: int = Field(ge=0)
    name: str = Field(max_length=120)
    kind: TraceSpanKind
    status: TraceSpanStatus
    offset_ms: int = Field(ge=0, description="Lúc bắt đầu, tính từ đầu cây đang xem")
    duration_ms: int = Field(ge=0)
    tokens: int | None = Field(default=None, ge=0, description="Chỉ có ở bước model")
    error_code: str | None = Field(default=None, max_length=80)


class AdminRunTraceView(ContractModel):
    """Cây bước của run (Spec 062). `state`: `ok` có cây; `tracing_off` tracing đang tắt; `not_found` chưa có trace
    cho run này; `unavailable` không đọc được LangSmith (lỗi tạm thời, thử lại được)."""

    run_id: OpaqueId
    trace_id: OpaqueId
    state: TraceState
    total_ms: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    truncated: bool = False
    error_type: str | None = Field(default=None, max_length=80, description="Chỉ khi `state` = `unavailable`: tên loại lỗi (không có nội dung lỗi) để chẩn đoán")
    spans: list[AdminTraceSpanView] = Field(default_factory=list)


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


class AdminFeedbackView(ContractModel):
    """Một góp ý (Spec 140 §7): `space_id`/`space_name` khi gửi từ một space của org gốc."""

    feedback_id: OpaqueId
    category: Literal["bug", "idea", "other"]
    message: str
    page_path: str | None = None
    app_version: str | None = None
    user_agent: str | None = None
    author_id: str
    author_name: str
    space_id: str | None = None
    space_name: str | None = None
    created_at: UtcDatetime


class AdminFeedbackPage(ContractModel):
    items: list[AdminFeedbackView]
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
