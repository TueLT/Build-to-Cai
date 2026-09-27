"""View và command cấu hình agent/routine tuần 1 (Spec 007 §3).

Routine hiện hỗ trợ daily HH:MM (và daily cron tương đương); timezone IANA.
"""

import re
from typing import Literal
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


class AgentSummary(ContractModel):
    agent_id: OpaqueId
    name: str
    description: str
    role: str
    applied_revision: Revision | None = None
    pending_revision: Revision | None = None
    # Spec 014: agent bị tắt không nhận request/trigger mới.
    disabled: bool = False


class AgentPage(ContractModel):
    items: list[AgentSummary]
    next_cursor: Cursor | None = None


class SkillOption(ContractModel):
    """Skill trong catalog của Template: hướng dẫn quy trình, không cấp quyền; không kèm thân skill."""

    skill_id: OpaqueId
    name: str
    description: str


class ToolOptionView(ContractModel):
    """Tool trong catalog của Template (built-in hoặc tool connector, Spec 012 §7); không cấp quyền."""

    tool_id: OpaqueId
    description: str
    connector: str | None = None
    risk_tier: Literal["R", "RX", "W", "X"]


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

    @field_validator("name", "role", "instructions")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Không được để trống")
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


# --- Tạo / tắt agent (Spec 014) ---

MemberIdPattern = r"^[a-z0-9][a-z0-9-]{0,62}$"


class AgentRefOption(ContractModel):
    agent_id: OpaqueId
    name: str
    description: str = ""


class CorpusOptionView(ContractModel):
    corpus_id: OpaqueId
    description: str
    strategy: Literal["full_context", "indexed"]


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
    default_model_ref: OpaqueId
    tool_options: list[ToolOptionView]
    corpus_options: list[CorpusOptionView]
    skill_options: list[SkillOption]
    delegate_options: list[AgentRefOption]
    effect_options: list[EffectOptionView]
    parent_options: list[AgentRefOption]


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


class RoutineView(ContractModel):
    routine_id: OpaqueId
    creator_ref: OpaqueId
    agent_id: OpaqueId
    task_content: str
    schedule: str
    timezone: str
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
    value = value.strip()
    if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        return value
    cron = re.fullmatch(r"(\d{1,2}) (\d{1,2}) \* \* \*", value)
    if cron and int(cron[1]) < 60 and int(cron[2]) < 24:
        return f"{int(cron[2]):02d}:{int(cron[1]):02d}"
    raise ValueError("Chỉ hỗ trợ lịch daily HH:MM hoặc minute hour * * *")


class RoutineFields(CommandModel):
    @field_validator("schedule", check_fields=False)
    @classmethod
    def validate_schedule(cls, value):
        return normalize_schedule(value) if value is not None else value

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
    enabled: bool


class UpdateRoutineCommand(RoutineFields):
    """PATCH: chỉ field gửi lên được đổi; expected_version bắt buộc."""

    expected_version: Version
    agent_id: OpaqueId | None = None
    task_content: str | None = Field(default=None, min_length=1)
    schedule: str | None = Field(default=None, min_length=1)
    timezone: str | None = Field(default=None, min_length=1)
    enabled: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "UpdateRoutineCommand":
        changed = self.model_fields_set - {"expected_version"}
        if not changed:
            raise ValueError("PATCH cần ít nhất một field thay đổi")
        if any(getattr(self, name) is None for name in changed):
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
