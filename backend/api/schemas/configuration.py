"""View và command cấu hình agent/routine tuần 1 (Spec 007 §3).

Cron grammar, timezone và missed-occurrence chưa chốt (blocker T03) nên
`schedule`/`timezone` là chuỗi mở, chưa validate cú pháp.
"""

from pydantic import Field, model_validator

from api.schemas.common import (
    CommandModel,
    ContractModel,
    Cursor,
    OpaqueId,
    Revision,
    UtcDatetime,
    Version,
)
from api.schemas.enums import DelegationRole


class AgentSummary(ContractModel):
    agent_id: OpaqueId
    name: str
    description: str
    role: str
    delegation_role: DelegationRole
    applied_revision: Revision | None = None
    pending_revision: Revision | None = None


class AgentPage(ContractModel):
    items: list[AgentSummary]
    next_cursor: Cursor | None = None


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
    delegation_role: DelegationRole
    delegate_agent_ids: list[OpaqueId]
    model_catalog: list[OpaqueId]
    skill_catalog: list[OpaqueId]
    tool_catalog: list[OpaqueId]
    applied_revision: Revision | None = None
    pending_revision: Revision | None = None
    version: Version


class CreateConfigurationRevisionCommand(CommandModel):
    """Tạo draft version đầy đủ từ expected_version; draft chưa có hiệu lực."""

    expected_version: Version
    name: str = Field(min_length=1)
    description: str
    role: str
    instructions: str
    model_ref: OpaqueId
    skill_ids: list[OpaqueId]
    tool_ids: list[OpaqueId]
    delegation_role: DelegationRole
    delegate_agent_ids: list[OpaqueId]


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
    delegation_role: DelegationRole
    delegate_agent_ids: list[OpaqueId]
    created_at: UtcDatetime
    version: Version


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


class RoutinePage(ContractModel):
    items: list[RoutineView]
    next_cursor: Cursor | None = None


class CreateRoutineCommand(CommandModel):
    """Creator lấy từ identity server, không nhận từ client."""

    agent_id: OpaqueId
    task_content: str = Field(min_length=1)
    schedule: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    enabled: bool


class UpdateRoutineCommand(CommandModel):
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
