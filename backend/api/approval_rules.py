"""Route quy tắc duyệt `/api/v1/approval-rules` (Spec 167 §8).

- Quy tắc của mình: owner rule S2 (`preference.read`/`preference.write` trên principal của chính mình).
- `scope: org` (quy tắc, mức ứng dụng, thiết lập của tổ chức): người quản trị thiết lập model của tổ chức (`agent.configure`
  trên mọi agent, Spec 033); thiếu quyền → 403.
- Mọi kiểm quyền qua `PlatformServices.authorize` có audit; mọi thay đổi có audit `approval_rule.*` /
  `approval_settings.updated`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Response, status

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.approval_rules import (
    ApprovalAppView,
    ApprovalRulesView,
    ApprovalRuleView,
    ApprovalSettingsView,
    CreateApprovalRuleCommand,
    SetAppLevelCommand,
    UpdateApprovalRuleCommand,
    UpdateApprovalSettingsCommand,
)
from api.schemas.common import ErrorBody
from task_services.approval_rules import ApprovalRuleServices
from template.connectors import CONNECTOR_ID_PATTERN

router = APIRouter(prefix="/api/v1/approval-rules", tags=["approvals"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
RuleId = Annotated[str, Path(pattern=r"^arule_[0-9a-f]{32}$")]
ConnectorId = Annotated[str, Path(pattern=CONNECTOR_ID_PATTERN)]
READ_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403)}
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422)}


@router.get("", response_model=ApprovalRulesView, responses=READ_ERRORS)
def get_approval_rules(caller: Caller, services: Services) -> ApprovalRulesView:
    """Quy tắc của mình, quy tắc của tổ chức (chỉ đọc với thành viên), ứng dụng có tool ghi kèm mức của mình và của tổ
    chức, `members_can_allow`, `can_manage_org`."""
    return ApprovalRulesView.model_validate(ApprovalRuleServices(services).overview(caller))


@router.post("", response_model=ApprovalRuleView, status_code=status.HTTP_201_CREATED, responses=ERRORS)
def create_approval_rule(body: CreateApprovalRuleCommand, idempotency_key: IdempotencyKey, caller: Caller,
                         services: Services) -> ApprovalRuleView:
    """Thêm quy tắc (Hỏi trước / Tự cho phép). Thành viên thêm Tự cho phép khi tổ chức tắt → 403 `members_cannot_allow`;
    quá 50 quy tắc của mình (100 của tổ chức) → 422 `too_many_approval_rules`. Audit `approval_rule.created`."""
    return ApprovalRuleView.model_validate(
        ApprovalRuleServices(services).create(caller, body.model_dump(), idempotency_key))


@router.put("/org-settings", response_model=ApprovalSettingsView, responses=ERRORS)
def update_approval_settings(body: UpdateApprovalSettingsCommand, idempotency_key: IdempotencyKey, caller: Caller,
                             services: Services) -> ApprovalSettingsView:
    """Người quản trị bật/tắt "Thành viên được thêm quy tắc Tự cho phép"; lệch `expected_version` → 409. Header
    `Idempotency-Key` theo quy ước mọi mutation; gửi lại cùng giá trị sau khi đã lưu → 409 (version đã tăng). Audit
    `approval_settings.updated`."""
    return ApprovalSettingsView.model_validate(ApprovalRuleServices(services).set_org_settings(
        caller, members_can_allow=body.members_can_allow, expected_version=body.expected_version))


@router.put("/apps/{connector_id}", response_model=ApprovalAppView, responses=ERRORS)
def set_approval_app_level(connector_id: ConnectorId, body: SetAppLevelCommand, idempotency_key: IdempotencyKey,
                           caller: Caller, services: Services) -> ApprovalAppView:
    """Mức duyệt của một ứng dụng: `ask` (luôn hỏi trước), `default`, `allow_all` (bộ duyệt tự động duyệt mọi thao tác
    ghi được hạ). Ứng dụng `human_only` không đặt được `allow_all` (422 `app_always_human`). Gọi lại cùng mức không đổi
    gì."""
    return ApprovalAppView.model_validate(ApprovalRuleServices(services).set_app_level(
        caller, connector_id, scope=body.scope, level=body.level))


@router.put("/{rule_id}", response_model=ApprovalRuleView, responses=ERRORS)
def update_approval_rule(rule_id: RuleId, body: UpdateApprovalRuleCommand, idempotency_key: IdempotencyKey,
                         caller: Caller, services: Services) -> ApprovalRuleView:
    """Sửa hành vi và câu của quy tắc (của mình, hoặc của tổ chức với người quản trị); lệch `expected_version` → 409; quy
    tắc của người khác → 404. Audit `approval_rule.updated`."""
    return ApprovalRuleView.model_validate(ApprovalRuleServices(services).update(caller, rule_id, body.model_dump()))


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, responses=ERRORS)
def delete_approval_rule(rule_id: RuleId, idempotency_key: IdempotencyKey, caller: Caller,
                         services: Services) -> Response:
    """Xóa quy tắc; quy tắc của người khác → 404. Audit `approval_rule.deleted`."""
    ApprovalRuleServices(services).delete(caller, rule_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
