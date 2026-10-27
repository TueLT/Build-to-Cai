"""View và command cấu hình agent/routine tuần 1 (Spec 007 §3).

Routine: bốn dạng lịch (Spec 165 §1: hằng ngày nhiều giờ, theo giờ, hằng tháng, một lần), timezone IANA.
"""

import re
from datetime import date
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from api.schemas.common import (
    CommandModel,
    ContractModel,
    Cursor,
    OpaqueId,
    Revision,
    UtcDatetime,
    Version,
)
from domain.routine_schedule import (
    MAX_EVERY_HOURS,
    Schedule,
    ScheduleError,
    normalize_times,
)
from template.model import MascotColor

ModelUnavailableReason = Literal["provider_key_invalid", "provider_not_configured"]


class SkillOption(ContractModel):
    """Skill trong catalog của Template: hướng dẫn quy trình, không cấp quyền; không kèm thân skill."""

    skill_id: OpaqueId
    name: str
    description: str


class AgentSummary(ContractModel):
    agent_id: OpaqueId
    name: str
    description: str
    role: str
    applied_revision: Revision | None = None
    pending_revision: Revision | None = None
    # Spec 014: agent bị tắt không nhận request/trigger mới.
    disabled: bool = False
    # Màu mascot admin đã chọn (Template); None = giao diện tự gán từ agent_id.
    mascot_color: MascotColor | None = None
    # Sửa đổi 12/10/2026 (F9): viewer có `agent.execute` trên agent (chỉ để hiển thị: thanh bên, ô "Giao cho").
    can_execute: bool = False
    # Sửa đổi 13/10/2026: agent bind `template_update` (trợ lý quản trị, Spec 065) — dẫn xuất từ tool bind, không phải cờ trong
    # Template; web dùng để hiện nút "Hỏi trợ lý" trên màn Quản trị mà không cần biết tên agent của từng org.
    administers_template: bool = False
    # Spec 140 §1 (ON-4, ON-8): việc gợi ý khai trong Template (`starters`) và skill agent đang bind (gợi ý dự phòng khi
    # Template không khai). Web hiện trong hội thoại trống và thẻ "Gặp đội của bạn"; bấm thì chỉ điền ô nhập.
    starters: list[str] = Field(default_factory=list)
    skills: list[SkillOption] = Field(default_factory=list)


class AgentPage(ContractModel):
    items: list[AgentSummary]
    next_cursor: Cursor | None = None


class ToolOptionView(ContractModel):
    """Tool trong catalog của Template (built-in hoặc tool connector, Spec 012 §7); không cấp quyền."""

    tool_id: OpaqueId
    description: str
    connector: str | None = None
    risk_tier: Literal["R", "RX", "W", "X"]


# Spec 039: tham chiếu tài nguyên trong phạm vi agent (id hoặc `env:NAME`), connector là mục danh mục.
ScopeRefValue = Annotated[str, Field(pattern=r"^(env:[A-Z][A-Z0-9_]*|[A-Za-z0-9_-]{1,200})$")]
CONNECTOR_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")


class ConnectorScopeView(ContractModel):
    """Phạm vi tài nguyên của agent trên một connector (Spec 039): đọc cho tool R/RX, ghi cho tool W/X qua effect."""

    read: list[ScopeRefValue] = Field(default_factory=list, max_length=20)
    write: list[ScopeRefValue] = Field(default_factory=list, max_length=20)
    # Spec 163 §2: Template cố ý không giới hạn thư mục cho agent (không đi cùng read/write). Editor không thêm được.
    unrestricted: bool = False


class ConnectorScopeOption(ContractModel):
    """Lựa chọn phạm vi trong editor (Spec 039): đọc chọn trong các tham chiếu Template đã khai cho connector; ghi chỉ
    thu hẹp được trong phạm vi ghi hiện có của agent hoặc phạm vi ghi mặc định của Template (Spec 047)."""

    connector_id: OpaqueId
    kind: str | None = None
    read_refs: list[str] = Field(default_factory=list)
    write_refs: list[str] = Field(default_factory=list)
    # Spec 047: phạm vi mặc định của Template cho connector (None = không có); `uses_default` = agent chưa có mục riêng
    # nên đang dùng mặc định. Tham chiếu mặc định nằm trong `read_refs`/`write_refs`.
    default: ConnectorScopeView | None = None
    uses_default: bool = False
    # Spec 163 §2: mục riêng của agent là `unrestricted` (không giới hạn thư mục, khai trong Template).
    unrestricted: bool = False


ReasoningEffort = Literal["minimal", "low", "medium", "high"]


class AgentBudgetValue(ContractModel):
    """Trần riêng của agent cho một run (Spec 036, Spec 170 §13): `max_model_steps` = số lượt gọi model, `max_tokens` =
    token vào + ra. Không khai một trường = trần mặc định của agent (`budget_ceilings.default_*`). Nâng hoặc hạ trần, tối đa
    trần platform (`budget_ceilings.max_*`)."""

    max_model_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1)


class AgentBudgetCeilings(ContractModel):
    """Giới hạn của thanh trượt budget trong editor: `max_*` = trần platform (`CAI_AGENT_MAX_*_CEILING`), `default_*` = trần
    một run của agent này khi không đặt riêng (trần chung env ∩ thiết lập org; agent có tool máy tính dùng trần máy tính)."""

    max_model_steps: int
    max_tokens: int
    default_max_model_steps: int
    default_max_tokens: int


class AgentConfigurationView(ContractModel):
    """Config đang áp dụng + revision chờ; catalog chỉ gồm model/tool/skill được phép."""

    agent_id: OpaqueId
    name: str
    description: str
    role: str
    instructions: str
    model_ref: OpaqueId
    skill_ids: list[OpaqueId]
    tool_ids: list[OpaqueId]
    delegate_agent_ids: list[OpaqueId]
    model_catalog: list[OpaqueId]
    model_labels: dict[str, str] = Field(default_factory=dict)
    # Spec 121 §5: mục catalog org chưa gọi được → lý do (`provider_key_invalid`, `provider_not_configured`).
    model_unavailable: dict[str, ModelUnavailableReason] = Field(default_factory=dict)
    skill_catalog: list[OpaqueId]
    # Chi tiết của skill_catalog (cùng thứ tự) để UI hiển thị lựa chọn.
    skill_options: list[SkillOption] = Field(default_factory=list)
    tool_catalog: list[OpaqueId]
    # Chi tiết của tool_catalog (cùng thứ tự) để UI hiển thị lựa chọn kèm risk tier.
    tool_options: list[ToolOptionView] = Field(default_factory=list)
    applied_revision: Revision | None = None
    pending_revision: Revision | None = None
    version: Version
    disabled: bool = False
    # Version Template hiện hành: body tắt/bật agent gửi lại để kiểm tranh chấp (Spec 014).
    template_version: Version | None = None
    # Spec 039: phạm vi tài nguyên theo connector và lựa chọn sửa được.
    connector_scopes: dict[str, ConnectorScopeView] = Field(default_factory=dict)
    scope_options: list[ConnectorScopeOption] = Field(default_factory=list)
    # Spec 048: quy ước chung của Template (`AGENTS.md`) đứng trước instructions của agent; chỉ đọc (sửa trong Template).
    shared_instructions: str = ""
    # Spec 054 §8: mức suy nghĩ riêng của agent (None = theo mục catalog của model); `model_reasoning_efforts` là giá trị
    # catalog theo model_ref (model không khai thì không có mục) để UI hiện "Theo catalog (…)".
    reasoning_effort: ReasoningEffort | None = None
    model_reasoning_efforts: dict[str, ReasoningEffort] = Field(default_factory=dict)
    # Spec 058: `can_configure` = caller có `agent.configure` (lưu trực tiếp); không có mà `can_propose` → FE gửi yêu
    # cầu sửa cho admin duyệt (`agent.configure` / `agent.set_status`).
    can_configure: bool = True
    can_propose: bool = False
    # Trần riêng của agent (None = dùng trần chung) và trần chung hiệu lực để editor giới hạn thanh trượt.
    budget: AgentBudgetValue | None = None
    budget_ceilings: AgentBudgetCeilings | None = None


class CreateConfigurationRevisionCommand(CommandModel):
    """Lưu và apply version atomically; không draft/approval config trong demo."""

    expected_version: Version
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(max_length=4000)
    role: str = Field(min_length=1, max_length=1000)
    instructions: str = Field(min_length=1, max_length=30000)
    model_ref: OpaqueId
    skill_ids: list[OpaqueId]
    tool_ids: list[OpaqueId]
    delegate_agent_ids: list[OpaqueId]
    # Spec 039: None = giữ phạm vi hiện có; có thì thay toàn bộ (chỉ chọn trong `scope_options`).
    connector_scopes: dict[str, ConnectorScopeView] | None = None
    # Spec 054 §8: không gửi = giữ giá trị hiện có; null = theo catalog của model; giá trị = ghi đè `reasoning.effort`.
    reasoning_effort: ReasoningEffort | None = None
    # Spec 058 §11: không gửi = giữ trần hiện có; null (hoặc object rỗng) = bỏ trần riêng, dùng trần chung; giá trị = đặt trần.
    budget: AgentBudgetValue | None = None

    @field_validator("name", "role", "instructions")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Không được để trống")
        return value

    @field_validator("connector_scopes")
    @classmethod
    def connector_ids(cls, value):
        # Khóa là `connector_id` của danh mục (khai bằng validator: patternProperties không sinh được kiểu TS).
        for key in value or {}:
            if not CONNECTOR_ID_RE.match(key):
                raise ValueError(f"connector_id '{key}' không hợp lệ")
        return value


class AgentConfigurationRevisionView(ContractModel):
    agent_id: OpaqueId
    revision: Revision
    status: str = Field(min_length=1)
    name: str
    description: str
    role: str
    instructions: str
    model_ref: OpaqueId
    skill_ids: list[OpaqueId]
    tool_ids: list[OpaqueId]
    delegate_agent_ids: list[OpaqueId]
    created_at: UtcDatetime
    version: Version
    disabled: bool = False
    connector_scopes: dict[str, ConnectorScopeView] = Field(default_factory=dict)
    reasoning_effort: ReasoningEffort | None = None
    budget: AgentBudgetValue | None = None


# --- Tạo / tắt agent (Spec 014) ---

MemberIdPattern = r"^[a-z0-9][a-z0-9-]{0,62}$"


class AgentRefOption(ContractModel):
    agent_id: OpaqueId
    name: str
    description: str = ""


class CorpusOptionView(ContractModel):
    corpus_id: OpaqueId
    description: str
    strategy: Literal["full_context", "indexed", "outline"]


class EffectOptionView(ContractModel):
    effect_type: OpaqueId
    description: str
    recipient_role: OpaqueId


class AgentCreationOptions(ContractModel):
    """Lựa chọn khi tạo agent: chỉ gồm thứ người tạo đang có quyền gắn (không tăng quyền, Spec 014 §2).

    `supervisor_roles` là role của chính người tạo; `parent_options` là agent người tạo có
    `agent.configure` (gắn agent mới dưới agent đó).
    """

    template_version: Version
    supervisor_roles: list[OpaqueId]
    model_catalog: list[OpaqueId]
    model_labels: dict[str, str] = Field(default_factory=dict)
    # Spec 121 §5: mục catalog org chưa gọi được → lý do (`provider_key_invalid`, `provider_not_configured`).
    model_unavailable: dict[str, ModelUnavailableReason] = Field(default_factory=dict)
    default_model_ref: OpaqueId
    tool_options: list[ToolOptionView]
    corpus_options: list[CorpusOptionView]
    skill_options: list[SkillOption]
    delegate_options: list[AgentRefOption]
    effect_options: list[EffectOptionView]
    parent_options: list[AgentRefOption]
    # Spec 048: quy ước chung của Template áp cho mọi agent (kể cả agent sắp tạo); chỉ đọc.
    shared_instructions: str = ""


class CreateAgentCommand(CommandModel):
    expected_template_version: Version
    member_id: str = Field(pattern=MemberIdPattern)
    display_name: str = Field(min_length=1, max_length=200)
    position: str = Field(min_length=1, max_length=1000)
    responsibilities: str = Field(default="", max_length=4000)
    instructions: str = Field(min_length=1, max_length=30000)
    model_ref: OpaqueId | None = None
    supervisor_role: OpaqueId
    tools: list[OpaqueId] = Field(default_factory=list)
    corpora: list[OpaqueId] = Field(default_factory=list)
    skills: list[OpaqueId] = Field(default_factory=list)
    delegates: list[OpaqueId] = Field(default_factory=list)
    effects: list[OpaqueId] = Field(default_factory=list)
    reports_to: OpaqueId | None = None
    mascot_color: MascotColor | None = None

    @field_validator("display_name", "position", "instructions")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Không được để trống")
        return value


class SetAgentStatusCommand(CommandModel):
    expected_template_version: Version
    disabled: bool


class AgentLifecycleReceipt(ContractModel):
    """Kết quả tạo/tắt/bật agent: Template version mới đã đặt hiện hành."""

    agent_id: OpaqueId
    template_version: Version
    disabled: bool
    revision: Revision


class ApplyConfigurationCommand(CommandModel):
    expected_version: Version


class ConfigurationApplyReceipt(ContractModel):
    """Accepted khác applied; approval theo framework chung khi policy yêu cầu."""

    agent_id: OpaqueId
    revision: Revision
    processing_status: str = Field(min_length=1)
    proposal_id: OpaqueId | None = None
    correlation_id: OpaqueId


# Spec 063 §3 (C4): ngày chạy trong tuần theo ISO (1 = thứ Hai … 7 = Chủ nhật).
Weekday = Annotated[int, Field(ge=1, le=7)]


# Spec 165: field lịch được gửi null trong PATCH (xóa giá trị); field khác null = lỗi.
NULLABLE_ROUTINE_FIELDS = frozenset({"weekdays", "every_hours", "until_time", "month_day", "run_on", "ends_on"})
SCHEDULE_FIELDS = ("frequency", "schedule", "timezone", "weekdays", "every_hours", "until_time", "month_day", "run_on",
                   "ends_on")


def schedule_fields(data: dict) -> dict:
    """Phần lịch của một routine/command (tên tham số của `Schedule.build`)."""
    return {name: data.get(name) for name in SCHEDULE_FIELDS}


def normalize_weekdays(value: list[int] | None) -> list[int] | None:
    """Ngày trong tuần: bỏ trùng, sắp tăng; rỗng hoặc đủ 7 ngày = mọi ngày (None)."""
    if value is None:
        return None
    days = sorted(set(value))
    return None if not days or len(days) == 7 else days


RoutineFrequency = Literal["daily", "hourly", "monthly", "once"]
# Spec 165 §2: `paused` = tắt; `completed` = Đã xong (việc một lần đã tới giờ, hoặc qua `ends_on`).
RoutineState = Literal["active", "paused", "completed"]
ClockTime = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class RoutineWebhookView(ContractModel):
    """Spec 165 §3: webhook đang bật; khóa không bao giờ trả lại, chỉ 4 ký tự cuối để nhận diện."""

    key_hint: str
    created_at: UtcDatetime


class RoutineView(ContractModel):
    routine_id: OpaqueId
    creator_ref: OpaqueId
    agent_id: OpaqueId
    task_content: str
    # Spec 165 §1: giờ HH:MM; lịch hằng ngày có thể nhiều giờ ("08:00,17:00").
    schedule: str
    timezone: str
    # Spec 063 §3: null = mọi ngày.
    weekdays: list[Weekday] | None = None
    frequency: RoutineFrequency = "daily"
    every_hours: int | None = None
    until_time: ClockTime | None = None
    month_day: int | None = None
    run_on: date | None = None
    ends_on: date | None = None
    state: RoutineState = "active"
    completed_at: UtcDatetime | None = None
    webhook: RoutineWebhookView | None = None
    enabled: bool
    version: Version
    last_occurrence_at: UtcDatetime | None = None
    last_run_id: OpaqueId | None = None
    next_scheduled_at: UtcDatetime | None = None
    conversation_id: OpaqueId | None = None
    last_occurrence_status: str | None = None


class RoutinePage(ContractModel):
    items: list[RoutineView]
    next_cursor: Cursor | None = None


def normalize_schedule(value: str) -> str:
    """Spec 165 §1: một hoặc nhiều giờ HH:MM (hoặc cron `minute hour * * *`), tăng dần, không trùng."""
    try:
        return normalize_times(value)
    except ScheduleError as exc:
        raise ValueError(str(exc)) from None


class RoutineFields(CommandModel):
    @field_validator("schedule", check_fields=False)
    @classmethod
    def validate_schedule(cls, value):
        return normalize_schedule(value) if value is not None else value

    @field_validator("weekdays", check_fields=False)
    @classmethod
    def validate_weekdays(cls, value):
        return normalize_weekdays(value)

    @field_validator("timezone", check_fields=False)
    @classmethod
    def validate_timezone(cls, value):
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("timezone phải là IANA timezone hợp lệ") from exc
        return value


class CreateRoutineCommand(RoutineFields):
    """Creator lấy từ identity server, không nhận từ client."""

    agent_id: OpaqueId
    task_content: str = Field(min_length=1)
    schedule: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    # Spec 063 §3 (C4): ngày chạy trong tuần (1 = thứ Hai … 7 = Chủ nhật); bỏ trống/null = mọi ngày.
    weekdays: list[Weekday] | None = None
    # Spec 165 §1: dạng lịch và field riêng của từng dạng (field không thuộc dạng lịch phải null).
    frequency: RoutineFrequency = "daily"
    every_hours: int | None = Field(default=None, ge=1, le=MAX_EVERY_HOURS)
    until_time: ClockTime | None = None
    month_day: int | None = Field(default=None, ge=1, le=31)
    run_on: date | None = None
    ends_on: date | None = None
    enabled: bool

    @model_validator(mode="after")
    def _schedule_is_consistent(self) -> "CreateRoutineCommand":
        try:
            Schedule.build(**schedule_fields(self.model_dump()))
        except ScheduleError as exc:
            raise ValueError(str(exc)) from None
        return self


class UpdateRoutineCommand(RoutineFields):
    """PATCH: chỉ field gửi lên được đổi; expected_version bắt buộc. Đổi `frequency` thì field của dạng lịch cũ không gửi
    kèm được xóa; lịch sau khi gộp được kiểm ở server (422 `invalid_schedule`)."""

    expected_version: Version
    agent_id: OpaqueId | None = None
    task_content: str | None = Field(default=None, min_length=1)
    schedule: str | None = Field(default=None, min_length=1)
    timezone: str | None = Field(default=None, min_length=1)
    # Spec 063 §3: gửi `[]` hoặc đủ 7 ngày = mọi ngày.
    weekdays: list[Weekday] | None = None
    frequency: RoutineFrequency | None = None
    # Spec 165: null = xóa giá trị (vd bỏ ngày kết thúc).
    every_hours: int | None = Field(default=None, ge=1, le=MAX_EVERY_HOURS)
    until_time: ClockTime | None = None
    month_day: int | None = Field(default=None, ge=1, le=31)
    run_on: date | None = None
    ends_on: date | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "UpdateRoutineCommand":
        changed = self.model_fields_set - {"expected_version"}
        if not changed:
            raise ValueError("PATCH cần ít nhất một field thay đổi")
        if any(getattr(self, name) is None for name in changed - NULLABLE_ROUTINE_FIELDS):
            raise ValueError("PATCH không nhận null; bỏ field nếu không đổi")
        return self


class RoutineTriggerReceipt(ContractModel):
    """Chạy thử có trigger identity riêng, không giả scheduled occurrence."""

    routine_id: OpaqueId
    trigger_id: OpaqueId
    request_id: OpaqueId | None = None
    run_id: OpaqueId | None = None
    correlation_id: OpaqueId
    conversation_id: OpaqueId | None = None


class RoutineWebhookSecret(ContractModel):
    """Spec 165 §3: trả **một lần** khi tạo hoặc đổi khóa; server chỉ lưu SHA-256 và 4 ký tự cuối."""

    routine_id: OpaqueId
    # Đường dẫn tương đối của API (web ghép origin của trang); gọi bằng POST với header bên dưới.
    path: str
    key: str
    key_hint: str
    header: str
    created_at: UtcDatetime


class RoutineWebhookFireReceipt(ContractModel):
    """Spec 165 §3: 202 = lần chạy đã vào hàng đợi (chưa chạy xong). Không trả id nội bộ của hội thoại hay request."""

    trigger_id: OpaqueId
    status: Literal["queued"] = "queued"


ReasoningSummaryMode = Literal["off", "auto", "detailed"]


class ModelSettingsRevisionView(ContractModel):
    """Một revision thiết lập model của org (Spec 033); null = không ghi đè (env hoặc model riêng của agent)."""

    max_output_tokens: int | None = None
    model_ref: OpaqueId | None = None
    max_model_steps: int | None = None
    tree_max_model_steps: int | None = None
    reasoning_summary: ReasoningSummaryMode | None = None
    # Spec 036: budget token (vào + ra) của một run / cả cây và thời gian chạy (giây) của cây.
    max_tokens: int | None = None
    tree_max_tokens: int | None = None
    tree_max_seconds: int | None = None
    # Spec 054 §1: admin org tắt chế độ duyệt `auto` — request mới của mọi người trong org chạy `plan_first`.
    auto_mode_disabled: bool = False
    # Spec 055 §7: ngưỡng tóm tắt hội thoại — % cửa sổ context của model trên tổng input của một lượt. Vượt mềm: tóm tắt
    # nền sau lượt; vượt cứng khi chưa có bản tóm tắt đủ: lượt chờ tóm tắt xong.
    compaction_soft_pct: int = 50
    compaction_hard_pct: int = 75
    version: Version
    updated_by: OpaqueId | None = None
    updated_at: UtcDatetime | None = None


class ModelSettingsRevisionPage(ContractModel):
    items: list[ModelSettingsRevisionView]
    next_cursor: Cursor | None = None


class ModelSettingsView(ModelSettingsRevisionView):
    """Thiết lập hiện hành của org (Spec 033); cần `agent.configure` trên mọi agent của org.

    `effective_*` là giá trị run mới sẽ pin; `*_ceiling` là giá trị env (trần, không nâng được). `default_reasoning_summary`
    là giá trị env; `reasoning_summary_available` false khi env tắt tóm tắt suy nghĩ (org chỉ đặt được `off`).
    """

    effective_max_output_tokens: int = Field(gt=0)
    max_output_tokens_ceiling: int = Field(gt=0)
    effective_max_model_steps: int = Field(gt=0)
    max_model_steps_ceiling: int = Field(gt=0)
    effective_tree_max_model_steps: int = Field(gt=0)
    tree_max_model_steps_ceiling: int = Field(gt=0)
    effective_max_tokens: int = Field(gt=0)
    max_tokens_ceiling: int = Field(gt=0)
    effective_tree_max_tokens: int = Field(gt=0)
    tree_max_tokens_ceiling: int = Field(gt=0)
    effective_tree_max_seconds: int = Field(gt=0)
    tree_max_seconds_ceiling: int = Field(gt=0)
    effective_reasoning_summary: ReasoningSummaryMode
    default_reasoning_summary: ReasoningSummaryMode
    reasoning_summary_available: bool
    model_catalog: list[OpaqueId]
    model_labels: dict[str, str] = Field(default_factory=dict)
    # Spec 121 §5: mục catalog org chưa gọi được → lý do (`provider_key_invalid`, `provider_not_configured`).
    model_unavailable: dict[str, ModelUnavailableReason] = Field(default_factory=dict)


class UpdateModelSettingsCommand(CommandModel):
    """PUT: thay toàn bộ thiết lập; null = bỏ ghi đè. Trần env, catalog model và quan hệ budget kiểm ở server (422)."""

    expected_version: Version
    max_output_tokens: int | None = Field(default=None, gt=0)
    model_ref: OpaqueId | None = None
    max_model_steps: int | None = Field(default=None, gt=0)
    tree_max_model_steps: int | None = Field(default=None, gt=0)
    reasoning_summary: ReasoningSummaryMode | None = None
    max_tokens: int | None = Field(default=None, gt=0)
    tree_max_tokens: int | None = Field(default=None, gt=0)
    tree_max_seconds: int | None = Field(default=None, gt=0)
    # Spec 054 §1: tắt chế độ duyệt `auto` cho cả org (không gửi = bật `auto`).
    auto_mode_disabled: bool = False
    # Spec 055 §7: ngưỡng tóm tắt hội thoại (%); không gửi = mặc định 50 / 75. Server kiểm 0 < mềm < cứng ≤ 100 (422).
    compaction_soft_pct: int = Field(default=50, gt=0, lt=100)
    compaction_hard_pct: int = Field(default=75, gt=1, le=100)


# --- Preference của người dùng (Spec 054 §1) ---

ApprovalModeValue = Literal["auto", "plan_first"]

# --- Ngôn ngữ và preference thông báo (Spec 140 §5) ---

LocaleValue = Literal["vi", "en"]


class NotificationChannelsView(ContractModel):
    """Kênh gửi: `in_app` luôn bật (chuông, hộp việc); `email`, `browser` người dùng bật/tắt."""

    in_app: Literal[True] = True
    email: bool
    browser: bool


class NotificationCategoryChannels(ContractModel):
    email: bool
    browser: bool


class NotificationCategoriesView(ContractModel):
    approvals: NotificationCategoryChannels
    questions: NotificationCategoryChannels
    task_results: NotificationCategoryChannels
    mentions: NotificationCategoryChannels
    tickets: NotificationCategoryChannels
    routines: NotificationCategoryChannels


class NotificationPreferencesView(ContractModel):
    channels: NotificationChannelsView
    categories: NotificationCategoriesView


class NotificationChannelsCommand(CommandModel):
    email: bool
    browser: bool


class NotificationPreferencesCommand(CommandModel):
    """Bản đầy đủ kênh × nhóm; nhóm thiếu giữ mặc định của platform. Không có `in_app` (luôn bật)."""

    channels: NotificationChannelsCommand
    categories: dict[Literal["approvals", "questions", "task_results", "mentions", "tickets", "routines"],
                     NotificationChannelsCommand] = Field(default_factory=dict)


class AccessView(ContractModel):
    """Mục người gọi dùng được, cho giao diện ẩn/hiện (Spec 140 PR 8b); route vẫn tự kiểm quyền. Mỗi cờ = route tương ứng
    không trả 403: `admin` (`/admin/overview`; cũng là `/admin/roles`, `/settings/usage`), `tickets` (`/tickets`: tạo hoặc
    xử lý), `model_settings` (`/settings/model`), `provider_keys` (`/settings/provider-keys`), `connectors_admin`
    (`/connectors`), `data_export` (`/org/exports`), `computer_policy` (`/computer/policy`), `org_settings`
    (`/settings/organization`)."""

    admin: bool
    tickets: bool
    model_settings: bool
    provider_keys: bool
    connectors_admin: bool
    data_export: bool
    computer_policy: bool
    org_settings: bool


class UserPreferencesView(ContractModel):
    """Preference của chính viewer. `approval_mode` là lựa chọn của người dùng (chưa chọn = `auto`, version 0);
    `effective_approval_mode` là chế độ request mới sẽ pin — `plan_first` khi admin org tắt `auto`
    (`org_auto_mode_disabled`, chip hiện lý do)."""

    approval_mode: ApprovalModeValue
    effective_approval_mode: ApprovalModeValue
    org_auto_mode_disabled: bool = False
    # Spec 057 Q14: đồng nghiệp tìm giờ họp thấy khối bận (không tiêu đề/người/địa điểm) của chính viewer; mặc định bật.
    calendar_freebusy_shared: bool = True
    # Spec 140 §5: ngôn ngữ của người dùng (null = theo trình duyệt) để email/thông báo gửi đúng ngôn ngữ.
    locale: LocaleValue | None = None
    # Spec 140 §8c (ST-3): múi giờ IANA của người dùng (null = theo trình duyệt ở web, múi giờ của org ở agent).
    timezone: str | None = None
    notification_preferences: NotificationPreferencesView
    version: Annotated[int, Field(ge=0)]
    updated_at: UtcDatetime | None = None


class UpdateUserPreferencesCommand(CommandModel):
    """PUT: đặt preference của chính mình; lệch `expected_version` → 409. Mỗi trường tùy chọn, không gửi = giữ.
    `approval_mode` áp cho request kế tiếp; `calendar_freebusy_shared` (Spec 057 Q14): cho đồng nghiệp xem lúc rảnh/bận;
    `locale`, `notification_preferences` (Spec 140 §5): gửi bản đầy đủ của nhóm/kênh muốn đổi (khóa thiếu = mặc định).
    `timezone` (Spec 140 §8c): tên IANA; chuỗi rỗng = bỏ múi giờ riêng (theo trình duyệt / org)."""

    approval_mode: ApprovalModeValue | None = None
    expected_version: Annotated[int, Field(ge=0)]
    calendar_freebusy_shared: bool | None = None
    locale: LocaleValue | None = None
    timezone: Annotated[str, Field(max_length=64)] | None = None
    notification_preferences: NotificationPreferencesCommand | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value):
        if value:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("timezone phải là IANA timezone hợp lệ") from exc
        return value


# --- Agent ghim của người dùng (Spec 040) ---

MAX_AGENT_PINS = 5


class AgentPinsView(ContractModel):
    """Agent đã ghim của chính viewer, theo thứ tự hiển thị; chỉ gồm agent viewer còn `agent.execute`."""

    agent_ids: list[OpaqueId]
    max_pins: int


# --- Memory bền của agent (Spec 054) ---


class MemoryFileView(ContractModel):
    """Một file trong kho `/memories` của agent (không kèm nội dung)."""

    path: str
    revision: int
    size_bytes: int
    updated_at: UtcDatetime | None = None


class MemoryLimitsView(ContractModel):
    """Trần đọc chỉ mục `MEMORY.md` để FE hiển thị cảnh báo."""

    index_path: str
    max_lines: int
    max_chars: int


class MemoryPage(ContractModel):
    agent_id: OpaqueId
    items: list[MemoryFileView]
    limits: MemoryLimitsView


class MemoryFileContent(ContractModel):
    agent_id: OpaqueId
    path: str
    content: str
    revision: int
    size_bytes: int
    updated_at: UtcDatetime | None = None


class MemoryWriteCommand(CommandModel):
    """Ghi đè một file memory từ FE (tương đương lệnh create của tool); path phải nằm trong `/memories`."""

    path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=200_000)


class MemoryDeletedReceipt(ContractModel):
    agent_id: OpaqueId
    deleted: list[str]


class AgentActivityItem(ContractModel):
    """Một agent đang có run hoạt động do chính viewer khởi tạo (kể cả run con).

    `working`: có run đang chạy, đang xếp hàng hoặc đang chờ việc đã giao; `waiting`: chỉ còn run chờ người.
    """

    agent_id: OpaqueId
    state: Literal["working", "waiting"]
    working_runs: int = Field(ge=0)
    waiting_runs: int = Field(ge=0)


class AgentActivityView(ContractModel):
    """Trạng thái làm việc của agent theo run của chính viewer; agent không có trong danh sách là không có việc."""

    items: list[AgentActivityItem]


# --- Hoạt động của chính viewer (Spec 166, AC-1) ---

ActivityState = Literal["queued", "working", "waiting_you", "paused", "finished", "failed", "cancelled"]
# Cách dừng theo trạng thái, mỗi giá trị là một route sẵn có: `cancel` = POST /requests/{id}/cancel (đang xếp hàng),
# `stop_run` = POST /runs/{run_id}/stop (run gốc đang chạy), `cancel_waiting` = POST /requests/{id}/cancel-waiting.
ActivityStop = Literal["cancel", "stop_run", "cancel_waiting"]


class ActivityWorkItem(ContractModel):
    """Một việc (turn request, việc `#n` của hội thoại) do chính viewer gửi."""

    request_id: OpaqueId
    version: Version
    conversation_id: OpaqueId
    conversation_title: str | None = None
    agent_id: OpaqueId
    task_number: int | None = Field(default=None, ge=1)
    # Đoạn đầu (tối đa 180 ký tự) của tin mở việc.
    text: str
    state: ActivityState
    run_id: OpaqueId | None = None
    created_at: UtcDatetime
    started_at: UtcDatetime | None = None
    # Lúc việc kết thúc (chỉ có ở Đã xong).
    finished_at: UtcDatetime | None = None
    stop: ActivityStop | None = None
    # Việc do routine mở (lần chạy theo lịch, chạy ngay hoặc webhook).
    routine_id: OpaqueId | None = None


class ActivityView(ContractModel):
    """Spec 166: việc đang làm, lịch đang bật (theo lần chạy tới), việc đã xong trong 7 ngày (phân trang)."""

    in_progress: list[ActivityWorkItem]
    scheduled: list[RoutineView]
    completed: list[ActivityWorkItem]
    next_cursor: Cursor | None = None


class UpdateAgentPinsCommand(CommandModel):
    """PUT: lưu đè cả danh sách ghim theo thứ tự gửi lên; tối đa 5 agent, không trùng; [] = bỏ hết."""

    agent_ids: list[OpaqueId] = Field(max_length=MAX_AGENT_PINS)

    @field_validator("agent_ids")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("agent_ids không được trùng")
        return value


# --- Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4) ---

MAX_HIDDEN_AGENTS = 100


class HiddenAgentsView(ContractModel):
    """Agent chính viewer đã ẩn khỏi nhóm "Agent & cuộc trò chuyện" ở thanh bên, theo thứ tự ẩn (cũ trước)."""

    agent_ids: list[OpaqueId]
    max_hidden: int


class UpdateHiddenAgentsCommand(CommandModel):
    """PUT: lưu đè cả danh sách agent ẩn; tối đa 100, không trùng; [] = hiện lại hết."""

    agent_ids: list[OpaqueId] = Field(max_length=MAX_HIDDEN_AGENTS)

    @field_validator("agent_ids")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("agent_ids không được trùng")
        return value


# --- Thông báo ngoài app: agent tắt thông báo, hiện diện, thiết bị web push (Spec 168) ---

MAX_MUTED_AGENTS = 200
MAX_PUSH_LABEL_CHARS = 120


class MutedAgentsView(ContractModel):
    """Agent chính viewer đã tắt thông báo ngoài app (push, email), theo thứ tự tắt (cũ trước); chuông vẫn có."""

    agent_ids: list[OpaqueId]
    max_muted: int


class UpdateMutedAgentsCommand(CommandModel):
    """PUT: lưu đè cả danh sách agent tắt thông báo ngoài app; tối đa 200, không trùng; [] = bật lại hết."""

    agent_ids: list[OpaqueId] = Field(max_length=MAX_MUTED_AGENTS)

    @field_validator("agent_ids")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("agent_ids không được trùng")
        return value


class PresenceCommand(CommandModel):
    """PUT /presence: thiết bị này đang có cAI hiện và đang focus (`active`), hoặc vừa ẩn/đóng (`active: false`)."""

    device_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    active: bool


class PushConfigView(ContractModel):
    """Web push có bật trên hệ thống không, và khóa công khai VAPID để trình duyệt đăng ký (`applicationServerKey`)."""

    enabled: bool
    public_key: str | None


class PushDeviceView(ContractModel):
    """Một thiết bị nhận web push của viewer; endpoint và khóa của thiết bị không bao giờ trả lại."""

    subscription_id: OpaqueId
    label: str
    created_at: UtcDatetime
    last_sent_at: UtcDatetime | None
    last_error: str | None


class PushDeviceList(ContractModel):
    items: list[PushDeviceView]


class PushSubscriptionKeys(ContractModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class SubscribePushCommand(CommandModel):
    """POST /push/subscriptions: endpoint và keys từ `PushSubscription.toJSON()` của trình duyệt, kèm nhãn thiết bị."""

    endpoint: str = Field(min_length=1, max_length=2048)
    keys: PushSubscriptionKeys
    label: str = Field(default="", max_length=MAX_PUSH_LABEL_CHARS)

# --- Khóa API riêng của org (BYOK, Spec 121 §3) ---

ByokProvider = Literal["openai", "anthropic"]


class ProviderKeyView(ContractModel):
    """Một provider: khóa riêng của org (chỉ 4 ký tự cuối) hoặc chưa đặt. `platform_key`: deployment có khóa của
    provider này (org chưa đặt khóa thì dùng khóa đó); `last_error`: lý do provider từ chối khóa lúc chạy."""

    provider: ByokProvider
    label: str
    configured: bool
    status: Literal["active", "invalid", "not_configured"]
    last4: str | None = None
    validated_at: UtcDatetime | None = None
    last_error: str | None = None
    updated_by: str | None = None
    updated_at: UtcDatetime | None = None
    platform_key: bool


class ProviderKeysView(ContractModel):
    """Khóa của org gốc theo provider (Spec 121); cần `connector.manage`, chỉ ở org gốc."""

    items: list[ProviderKeyView]


class SaveProviderKeyCommand(CommandModel):
    """PUT: khóa API mới (kiểm với provider trước khi lưu, không bao giờ trả lại). Độ dài/ký tự kiểm ở server để lỗi
    validate không in lại khóa."""

    api_key: str = Field(json_schema_extra={"format": "password", "writeOnly": True})


# --- Thiết lập của tổ chức (Spec 177 §3) ---

OrgSettingField = Literal["timezone", "workday_start", "workday_end", "workdays", "approval_ttl_hours"]


class OrgSettingsDefaultsView(ContractModel):
    timezone: str
    workday_start: str
    workday_end: str
    workdays: list[int]
    approval_ttl_hours: int


class OrgSettingsView(OrgSettingsDefaultsView):
    """Giá trị hiệu lực của tổ chức (org gốc): múi giờ IANA, giờ làm việc `HH:MM`, ngày làm việc ISO (1 = thứ Hai),
    hạn duyệt (giờ). `defaults`: mặc định trong code; `using_defaults`: trường chưa đặt (đang theo mặc định); `version`
    0 = chưa đặt gì."""

    defaults: OrgSettingsDefaultsView
    using_defaults: list[OrgSettingField]
    version: int = Field(ge=0)


class UpdateOrgSettingsCommand(CommandModel):
    """PUT: trường không gửi = giữ, gửi `null` = về mặc định; lệch `expected_version` → 409; giá trị sai → 422
    `invalid_org_setting` (message bắt đầu bằng tên trường)."""

    expected_version: int = Field(ge=0)
    timezone: Annotated[str, Field(max_length=64)] | None = None
    workday_start: Annotated[str, Field(max_length=5)] | None = None
    workday_end: Annotated[str, Field(max_length=5)] | None = None
    workdays: Annotated[list[int], Field(max_length=7)] | None = None
    approval_ttl_hours: int | None = None


# --- Usage và chi phí model (Spec 122 §5) ---

UsageState = Literal["ok", "warning", "reached", "exhausted", "unlimited"]
UsagePurpose = Literal["agent", "approval", "summary", "rerank", "embedding", "sandbox", "other"]


class UsageTotalsView(ContractModel):
    """Tổng của một nhóm dòng sổ usage. `input_tokens` gồm cả token đọc cache và ghi cache; `unpriced_calls`: lời gọi
    tới model chưa có giá trong bảng giá (chi phí tính 0)."""

    calls: int = Field(ge=0)
    unpriced_calls: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    cached_input_tokens: int = Field(ge=0)
    cache_write_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class UsageModelRowView(UsageTotalsView):
    provider: str = Field(max_length=80)
    model: str = Field(max_length=200)
    billing: Literal["platform", "byok"]


class UsagePurposeRowView(UsageTotalsView):
    purpose: UsagePurpose


class UsageOrgRowView(UsageTotalsView):
    org_id: str = Field(max_length=200)
    name: str = Field(max_length=200)


class UsageDayView(ContractModel):
    date: str = Field(max_length=10, description="Ngày UTC, YYYY-MM-DD")
    platform_usd: float = Field(ge=0)
    byok_usd: float = Field(ge=0)


class UsageRunRowView(ContractModel):
    run_id: str = Field(max_length=200)
    org_id: str = Field(max_length=200)
    agent_id: str = Field(max_length=200)
    status: str = Field(max_length=40)
    created_at: UtcDatetime
    cost_usd: float = Field(ge=0, description="Chi phí cả cây run (run con cộng vào run gốc)")
    platform_usd: float = Field(ge=0)


class UsageReportView(ContractModel):
    """Usage và chi phí model của một tháng dương lịch UTC (Spec 122 §5); cần `admin.view`. Org gốc thấy cả tenant (org
    gốc + space, `scope = tenant`), space chỉ thấy dòng của chính nó; hạn mức luôn là của org gốc và chỉ tính chi phí trả
    bằng khóa của nền tảng (`spent_usd`). `cap_usd` null = không giới hạn."""

    org_id: str = Field(max_length=200)
    billing_org_id: str = Field(max_length=200)
    scope: Literal["tenant", "space"]
    month: str = Field(max_length=7, description="YYYY-MM")
    period_start: UtcDatetime
    period_end: UtcDatetime
    generated_at: UtcDatetime
    current: bool
    state: UsageState
    cap_usd: float | None = Field(default=None, ge=0)
    grace_usd: float | None = Field(default=None, ge=0)
    warning_percent: int = Field(ge=0, le=100)
    spent_usd: float = Field(ge=0)
    byok_usd: float = Field(ge=0)
    percent: float | None = Field(default=None, ge=0)
    total_usd: float = Field(ge=0, description="Tổng chi phí các dòng trong phạm vi xem (cả khóa riêng)")
    prices_as_of: str | None = Field(default=None, max_length=40)
    by_model: list[UsageModelRowView]
    by_purpose: list[UsagePurposeRowView]
    by_org: list[UsageOrgRowView]
    daily: list[UsageDayView]
    top_runs: list[UsageRunRowView]
