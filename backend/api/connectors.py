"""Route trang "Kết nối" `/api/v1/connectors` (Spec 016 §3, Spec 032).

Mục quản trị (danh sách, xem trước, bật/tắt, account-link của org) cần `connector.manage` trên org của người gọi
(qua `PlatformServices.authorize`, có audit) và chỉ chạy ở `local`/`test`/`demo`. Chỉ bật được server có trong danh
mục connector của deployment. Mục `org_oauth` có thêm bước kết nối tài khoản của org (Spec 018).

Route tự phục vụ (`/my`, Spec 032) dành cho **mọi member**: xem trạng thái và kết nối/ngắt tài khoản Google cá nhân
của chính mình trên mục danh mục `user_oauth` — authorized bằng `identity.read`/`identity.link` trên principal của
chính caller (owner rule S2, như Telegram).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.connectors import (
    ConnectorAccountLinkView,
    ConnectorDirectoryView,
    ConnectorPreviewView,
    ConnectorReceipt,
    DisableConnectorCommand,
    EnableConnectorCommand,
    MyAccountLinkView,
    MyAccountUnlinkReceipt,
    MyConnectorsView,
)
from task_services.connectors import ConnectorServices

router = APIRouter(prefix="/api/v1/connectors", tags=["connectors"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ConnectorId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("/my", response_model=MyConnectorsView, responses=ERRORS)
def list_my_connectors(caller: Caller, services: Services) -> MyConnectorsView:
    """Mục connector cá nhân (`user_oauth`) + trạng thái tài khoản Google của chính caller (Spec 032)."""
    return MyConnectorsView.model_validate(ConnectorServices(services).my_listing(caller))


@router.post("/my/{connector_id}/account-link", response_model=MyAccountLinkView, responses=ERRORS)
def start_my_account_link(connector_id: ConnectorId, caller: Caller, services: Services) -> MyAccountLinkView:
    """Kết nối tài khoản Google **cá nhân của chính mình** (Spec 032): server tạo phiên đăng nhập (state một lần,
    PKCE, subject = caller) và trả authorization URL; FE chuyển trình duyệt tới đó."""
    return MyAccountLinkView.model_validate(ConnectorServices(services).link_my_account(caller, connector_id))


@router.delete("/my/{connector_id}/account", response_model=MyAccountUnlinkReceipt, responses=ERRORS)
def unlink_my_account(connector_id: ConnectorId, caller: Caller, services: Services) -> MyAccountUnlinkReceipt:
    """Ngắt tài khoản Google cá nhân của chính mình: server thu hồi token với Google rồi xóa bản ghi (Spec 032)."""
    return MyAccountUnlinkReceipt.model_validate(ConnectorServices(services).unlink_my_account(caller, connector_id))


@router.get("", response_model=ConnectorDirectoryView, responses=ERRORS)
def list_connectors(caller: Caller, services: Services) -> ConnectorDirectoryView:
    """Danh mục connector của deployment kèm trạng thái cho org: đã bật chưa, tool nào, truy cập được không.

    FE dùng 200/403 để hiện/ẩn mục "Kết nối"."""
    return ConnectorDirectoryView.model_validate(ConnectorServices(services).listing(caller))


@router.get("/{connector_id}/tools", response_model=ConnectorPreviewView, responses=ERRORS)
def preview_connector_tools(connector_id: ConnectorId, caller: Caller, services: Services) -> ConnectorPreviewView:
    """Xem trước: `initialize` + `tools/list` qua egress guard (không gọi tool); tool nào bind được."""
    return ConnectorPreviewView.model_validate(ConnectorServices(services).preview(caller, connector_id))


@router.post("/{connector_id}/account-link", response_model=ConnectorAccountLinkView, responses=ERRORS)
def start_connector_account_link(connector_id: ConnectorId, caller: Caller, services: Services) -> ConnectorAccountLinkView:
    """Kết nối tài khoản của org (Spec 018, mục `org_oauth`): server tạo phiên đăng nhập (state một lần, PKCE) và
    trả authorization URL; FE chuyển trình duyệt tới đó, server nhận token ở callback rồi đưa về trang Kết nối."""
    return ConnectorAccountLinkView.model_validate(ConnectorServices(services).link(caller, connector_id))


@router.post("/{connector_id}/enable", response_model=ConnectorReceipt, responses=ERRORS)
def enable_connector(connector_id: ConnectorId, body: EnableConnectorCommand, idempotency_key: IdempotencyKey,
                     caller: Caller, services: Services) -> ConnectorReceipt:
    """Bật: ghi binding + manifest đã pin vào Template version mới, audit `connector.enabled`."""
    return ConnectorReceipt.model_validate(
        ConnectorServices(services).enable(caller, connector_id, body, idempotency_key))


@router.post("/{connector_id}/disable", response_model=ConnectorReceipt, responses=ERRORS)
def disable_connector(connector_id: ConnectorId, body: DisableConnectorCommand, idempotency_key: IdempotencyKey,
                      caller: Caller, services: Services) -> ConnectorReceipt:
    """Tắt: gỡ binding và tool khỏi agent ở Template version mới, audit `connector.disabled`; connector `org_oauth`
    còn thu hồi + xóa token của org ở server (Spec 018 Q5)."""
    return ConnectorReceipt.model_validate(
        ConnectorServices(services).disable(caller, connector_id, body, idempotency_key))
