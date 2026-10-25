"""Schema của `/api/v1/approval-rules` (Spec 167 §8): quy tắc duyệt của mình và của tổ chức, mức theo ứng dụng."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator

from api.schemas.common import CommandModel, ContractModel, OpaqueId

RuleBehavior = Literal["ask_first", "allow_auto"]
RuleOrigin = Literal["settings", "card", "app_level"]
RuleScope = Literal["own", "org"]
AppLevel = Literal["ask", "default", "allow_all"]
RuleText = Annotated[str, Field(min_length=1, max_length=300)]
ScopeValue = Annotated[str, Field(min_length=1, max_length=200)]


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("câu quy tắc không được trống")
    return value


class ApprovalRuleView(ContractModel):
    """Một quy tắc. `owner`: `me` (của viewer) hoặc `org` (của tổ chức, chỉ người quản trị sửa). `applies` = false khi tổ
    chức tắt "Thành viên được thêm quy tắc Tự cho phép" (quy tắc vẫn lưu, không áp). Không khai `agent_id`/`action`/
    `connector_id` = quy tắc chỉ có câu chữ, bộ duyệt tự động đọc."""

    rule_id: OpaqueId
    behavior: RuleBehavior
    text: str
    agent_id: str | None = None
    action: str | None = None
    connector_id: str | None = None
    origin: RuleOrigin
    owner: Literal["me", "org"]
    applies: bool = True
    version: int = Field(ge=1)
    created_at: datetime
    updated_at: datetime


class ApprovalAppView(ContractModel):
    """Ứng dụng có tool ghi trong Template hiện hành. `human_only`: mục danh mục khai `human_approval` (đăng bài, chi tiền,
    nhắn khách hàng): không đặt được `allow_all`. `level` của viewer, `org_level` của tổ chức."""

    connector_id: str
    name: str
    human_only: bool
    level: AppLevel
    org_level: AppLevel


class ApprovalRulesView(ContractModel):
    rules: list[ApprovalRuleView]
    org_rules: list[ApprovalRuleView]
    apps: list[ApprovalAppView]
    members_can_allow: bool
    settings_version: int = Field(ge=0)
    max_rules: int
    can_manage_org: bool


class ApprovalSettingsView(ContractModel):
    members_can_allow: bool
    settings_version: int = Field(ge=0)


class CreateApprovalRuleCommand(CommandModel):
    """`scope: org` cần quyền quản trị. Phạm vi tùy chọn: khai trường nào thì effect phải bằng trường đó mới khớp."""

    scope: RuleScope = "own"
    behavior: RuleBehavior
    text: RuleText
    agent_id: ScopeValue | None = None
    action: ScopeValue | None = None
    connector_id: ScopeValue | None = None

    _text = field_validator("text")(_not_blank)


class UpdateApprovalRuleCommand(CommandModel):
    behavior: RuleBehavior
    text: RuleText
    expected_version: int = Field(ge=1)

    _text = field_validator("text")(_not_blank)


class SetAppLevelCommand(CommandModel):
    scope: RuleScope = "own"
    level: AppLevel


class UpdateApprovalSettingsCommand(CommandModel):
    members_can_allow: bool
    expected_version: int = Field(ge=0)
