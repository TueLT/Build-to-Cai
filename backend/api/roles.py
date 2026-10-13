"""Route tab Role config `/api/v1/admin/roles` (Spec 056).

Đọc cần `admin.view` trên org của caller (như dashboard Spec 013); ghi cần `role.manage` trên cùng
resource, mỗi lần lưu ghi Template version mới (bất biến) rồi mới trả receipt, có audit. Ghi chỉ chạy
ở `local`/`test`/`demo`; `production` → 403 `demo_configuration_only`. FE dùng 200/403 của route đọc
để hiện/ẩn tab, và `can_manage` trong response để bật/tắt chế độ sửa.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.role_config import (
    CreateRoleCommand,
    RoleConfigView,
    RoleConnectorPolicyReceipt,
    RoleConnectorPolicyView,
    RoleWriteReceipt,
    UpdateRoleCommand,
    UpdateRoleConnectorPolicyCommand,
)
from task_services.role_config import RoleConfigServices

router = APIRouter(prefix="/api/v1/admin/roles", tags=["admin"], generate_unique_id_function=lambda route: route.name)
# Spec 069: ma trận "Policy theo actor" (policy role trên connector) — cùng quyền và quy ước ghi với tab Role config.
policy_router = APIRouter(prefix="/api/v1/admin/role-connector-policy", tags=["admin"],
                          generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
# Cùng ràng buộc slug với `template.model.Slug`.
RoleId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("", response_model=RoleConfigView, responses=ERRORS)
def get_role_config(caller: Caller, services: Services) -> RoleConfigView:
    """Role + permission theo Template version hiện hành; `can_manage` = caller có `role.manage`."""
    return RoleConfigView.model_validate(RoleConfigServices(services).listing(caller))


@router.post("", response_model=RoleWriteReceipt, responses=ERRORS)
def create_role(body: CreateRoleCommand, idempotency_key: IdempotencyKey, caller: Caller,
                services: Services) -> RoleWriteReceipt:
    """Tạo role mới: validate, ghi Template version mới, audit `role.created`."""
    return RoleWriteReceipt.model_validate(RoleConfigServices(services).create(caller, body, idempotency_key))


@router.put("/{role_id}", response_model=RoleWriteReceipt, responses=ERRORS)
def update_role(role_id: RoleId, body: UpdateRoleCommand, idempotency_key: IdempotencyKey, caller: Caller,
                services: Services) -> RoleWriteReceipt:
    """Sửa title/responsibilities/reports_to/permissions (replace toàn bộ): Template version mới, audit `role.updated`."""
    return RoleWriteReceipt.model_validate(
        RoleConfigServices(services).update(caller, role_id, body, idempotency_key))


@router.delete("/{role_id}", response_model=RoleWriteReceipt, responses=ERRORS)
def delete_role(role_id: RoleId, expected_template_version: Annotated[int, Query(ge=1)],
                idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> RoleWriteReceipt:
    """Xóa role chỉ khi không còn member/tham chiếu: Template version mới, audit `role.deleted`."""
    return RoleWriteReceipt.model_validate(
        RoleConfigServices(services).delete(caller, role_id, expected_template_version, idempotency_key))


@policy_router.get("", response_model=RoleConnectorPolicyView, responses=ERRORS)
def get_role_connector_policy(caller: Caller, services: Services) -> RoleConnectorPolicyView:
    """Cột connector, mức của từng role và quyền agent theo Template version hiện hành (cần `admin.view`)."""
    return RoleConnectorPolicyView.model_validate(RoleConfigServices(services).connector_policy(caller))


@policy_router.put("", response_model=RoleConnectorPolicyReceipt, responses=ERRORS)
def update_role_connector_policy(body: UpdateRoleConnectorPolicyCommand, idempotency_key: IdempotencyKey,
                                 caller: Caller, services: Services) -> RoleConnectorPolicyReceipt:
    """Lưu các ô đã đổi của ma trận: một Template version mới, audit `role.connector_policy_updated` (`role.manage`)."""
    return RoleConnectorPolicyReceipt.model_validate(
        RoleConfigServices(services).update_connector_policy(caller, body, idempotency_key))
