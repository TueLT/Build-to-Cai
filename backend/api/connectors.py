"""Route trang "Kết nối" `/api/v1/connectors` (Spec 016 §3).

Mọi route cần `connector.manage` trên org của người gọi (qua `PlatformServices.authorize`, có audit) và chỉ
chạy ở `local`/`test`/`demo`. Chỉ bật được server có trong danh mục connector của deployment.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.connectors import (
    ConnectorDirectoryView,
    ConnectorPreviewView,
    ConnectorReceipt,
    DisableConnectorCommand,
    EnableConnectorCommand,
)
from task_services.connectors import ConnectorServices

router = APIRouter(prefix="/api/v1/connectors", tags=["connectors"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ConnectorId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("", response_model=ConnectorDirectoryView, responses=ERRORS)
def list_connectors(caller: Caller, services: Services) -> ConnectorDirectoryView:
    """Danh mục connector của deployment kèm trạng thái cho org: đã bật chưa, tool nào, truy cập được không.

    FE dùng 200/403 để hiện/ẩn mục "Kết nối"."""
    return ConnectorDirectoryView.model_validate(ConnectorServices(services).listing(caller))


@router.get("/{connector_id}/tools", response_model=ConnectorPreviewView, responses=ERRORS)
def preview_connector_tools(connector_id: ConnectorId, caller: Caller, services: Services) -> ConnectorPreviewView:
    """Xem trước: `initialize` + `tools/list` qua egress guard (không gọi tool); tool nào bind được."""
    return ConnectorPreviewView.model_validate(ConnectorServices(services).preview(caller, connector_id))


@router.post("/{connector_id}/enable", response_model=ConnectorReceipt, responses=ERRORS)
def enable_connector(connector_id: ConnectorId, body: EnableConnectorCommand, idempotency_key: IdempotencyKey,
                     caller: Caller, services: Services) -> ConnectorReceipt:
    """Bật: ghi binding + manifest đã pin vào Template version mới, audit `connector.enabled`."""
    return ConnectorReceipt.model_validate(
        ConnectorServices(services).enable(caller, connector_id, body, idempotency_key))


@router.post("/{connector_id}/disable", response_model=ConnectorReceipt, responses=ERRORS)
def disable_connector(connector_id: ConnectorId, body: DisableConnectorCommand, idempotency_key: IdempotencyKey,
                      caller: Caller, services: Services) -> ConnectorReceipt:
    """Tắt: gỡ binding và tool khỏi agent ở Template version mới, audit `connector.disabled`."""
    return ConnectorReceipt.model_validate(
        ConnectorServices(services).disable(caller, connector_id, body, idempotency_key))
