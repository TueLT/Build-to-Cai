"""Route trang "Kết nối" `/api/v1/connectors` (Spec 016 §3, Spec 032).

Mục quản trị (danh sách, xem trước, bật/tắt, tài khoản của org) cần `connector.manage` trên org của người gọi
(qua `PlatformServices.authorize`, có audit), ở mọi môi trường (Spec 130 §9.3, Spec 112 §3.8). Chỉ bật được server có trong danh mục connector của deployment. Mục
`org_oauth` có thêm bước kết nối tài khoản của org (Spec 018), nhiều tài khoản mỗi connector (Spec 130).

Route tự phục vụ (`/my`, Spec 032) dành cho **mọi member**: xem trạng thái và kết nối/ngắt tài khoản Google cá nhân
của chính mình trên mục danh mục `user_oauth` — authorized bằng `identity.read`/`identity.link` trên principal của
chính caller (owner rule S2, như Telegram).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Path, Query

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.connectors import (
    AccountLinkCommand,
    AccountUnlinkOneReceipt,
    ConnectorAccountLinkView,
    ConnectorAccountModeView,
    ConnectorAccountsView,
    ConnectorAssetsView,
    ConnectorDirectoryView,
    ConnectorPickerLinkView,
    ConnectorPreviewView,
    ConnectorReceipt,
    ConnectorSpendCapView,
    DisableConnectorCommand,
    EnableConnectorCommand,
    MyAccountLinkView,
    MyAccountUnlinkReceipt,
    MyConnectorsView,
    SetAccountModeCommand,
    SpendCapCommand,
)
from task_services.connectors import ConnectorServices

router = APIRouter(prefix="/api/v1/connectors", tags=["connectors"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ConnectorId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9-]{0,62}$")]
AccountIdPath = Annotated[str, Path(pattern=r"^[a-f0-9]{16}$")]
AdAccountPath = Annotated[str, Path(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")]
LinkBody = Annotated[AccountLinkCommand | None, Body()]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("/my", response_model=MyConnectorsView, responses=ERRORS)
def list_my_connectors(caller: Caller, services: Services) -> MyConnectorsView:
    """Mục connector có chế độ Cá nhân + trạng thái tài khoản của chính caller (Spec 032, Spec 175 §5)."""
    return MyConnectorsView.model_validate(ConnectorServices(services).my_listing(caller))


@router.post("/my/{connector_id}/account-link", response_model=MyAccountLinkView, responses=ERRORS)
def start_my_account_link(connector_id: ConnectorId, caller: Caller, services: Services,
                          body: LinkBody = None) -> MyAccountLinkView:
    """Kết nối tài khoản **cá nhân của chính mình** (Spec 032): server tạo phiên đăng nhập (state một lần, PKCE,
    subject = caller) và trả authorization URL; FE chuyển trình duyệt tới đó. `account_id` = kết nối lại đúng tài khoản
    đó (Spec 130 §2)."""
    return MyAccountLinkView.model_validate(ConnectorServices(services).link_my_account(
        caller, connector_id, body.account_id if body else None))


@router.get("/my/{connector_id}/accounts", response_model=ConnectorAccountsView, responses=ERRORS)
def list_my_accounts(connector_id: ConnectorId, caller: Caller, services: Services) -> ConnectorAccountsView:
    """Các tài khoản cá nhân của chính mình ở connector `user_oauth`, kèm sức khỏe (Spec 130 §9.2)."""
    return ConnectorAccountsView.model_validate(ConnectorServices(services).my_accounts(caller, connector_id))


@router.post("/my/{connector_id}/accounts/{account_id}/default", response_model=ConnectorAccountsView, responses=ERRORS)
def set_my_default_account(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                           services: Services) -> ConnectorAccountsView:
    """Chọn tài khoản cá nhân mặc định của chính mình (tool không chỉ định tài khoản dùng tài khoản này)."""
    return ConnectorAccountsView.model_validate(
        ConnectorServices(services).my_set_default_account(caller, connector_id, account_id))


@router.delete("/my/{connector_id}/accounts/{account_id}", response_model=AccountUnlinkOneReceipt, responses=ERRORS)
def unlink_my_account_one(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                          services: Services) -> AccountUnlinkOneReceipt:
    """Ngắt một tài khoản cá nhân của chính mình: server thu hồi token với nhà cung cấp rồi xóa."""
    return AccountUnlinkOneReceipt.model_validate(
        ConnectorServices(services).my_unlink_one(caller, connector_id, account_id))


@router.post("/my/{connector_id}/accounts/{account_id}/picker-link", response_model=ConnectorPickerLinkView,
             responses=ERRORS)
def start_my_picker_link(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                         services: Services) -> ConnectorPickerLinkView:
    """Trang chọn file (Google Picker) cho một tài khoản cá nhân của chính mình (Spec 131 §5, mục `picker: true`)."""
    return ConnectorPickerLinkView.model_validate(
        ConnectorServices(services).my_picker_link(caller, connector_id, account_id))


@router.get("/my/{connector_id}/assets", response_model=ConnectorAssetsView, responses=ERRORS)
def list_my_assets(connector_id: ConnectorId, caller: Caller, services: Services,
                   account_id: Annotated[str | None, Query(pattern=r"^[a-f0-9]{16}$")] = None,
                   kind: Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{0,31}$")] = None,
                   ) -> ConnectorAssetsView:
    """Tài sản của một tài khoản cá nhân của chính mình (file và thư mục Drive đã chọn cho cAI)."""
    return ConnectorAssetsView.model_validate(
        ConnectorServices(services).my_assets(caller, connector_id, account_id, kind))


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
def start_connector_account_link(connector_id: ConnectorId, caller: Caller, services: Services,
                                 body: LinkBody = None) -> ConnectorAccountLinkView:
    """Kết nối tài khoản của org (Spec 018, mục `org_oauth`): server tạo phiên đăng nhập (state một lần, PKCE) và
    trả authorization URL; FE chuyển trình duyệt tới đó, server nhận token ở callback rồi đưa về trang Kết nối.
    Body `{account_id}` = kết nối lại đúng tài khoản đó; không có body = thêm tài khoản (Spec 130 §2)."""
    return ConnectorAccountLinkView.model_validate(ConnectorServices(services).link(
        caller, connector_id, body.account_id if body else None))


@router.get("/{connector_id}/accounts", response_model=ConnectorAccountsView, responses=ERRORS)
def list_connector_accounts(connector_id: ConnectorId, caller: Caller, services: Services) -> ConnectorAccountsView:
    """Các tài khoản org của connector kèm sức khỏe và hành động gợi ý (Spec 130 §9.2)."""
    return ConnectorAccountsView.model_validate(ConnectorServices(services).accounts(caller, connector_id))


@router.post("/{connector_id}/accounts/{account_id}/default", response_model=ConnectorAccountsView, responses=ERRORS)
def set_connector_default_account(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                                  services: Services) -> ConnectorAccountsView:
    """Chọn tài khoản org mặc định; audit `connector.account_default`."""
    return ConnectorAccountsView.model_validate(
        ConnectorServices(services).set_default_account(caller, connector_id, account_id))


@router.delete("/{connector_id}/accounts/{account_id}", response_model=AccountUnlinkOneReceipt, responses=ERRORS)
def unlink_connector_account(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                             services: Services) -> AccountUnlinkOneReceipt:
    """Ngắt một tài khoản org: server thu hồi token với nhà cung cấp rồi xóa; binding và tool của agent giữ nguyên.
    Audit `connector.account_unlinked`."""
    return AccountUnlinkOneReceipt.model_validate(
        ConnectorServices(services).unlink_account(caller, connector_id, account_id))


@router.get("/{connector_id}/assets", response_model=ConnectorAssetsView, responses=ERRORS)
def list_connector_assets(connector_id: ConnectorId, caller: Caller, services: Services,
                          account_id: Annotated[str | None, Query(pattern=r"^[a-f0-9]{16}$")] = None,
                          kind: Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{0,31}$")] = None,
                          ) -> ConnectorAssetsView:
    """Tài sản của một tài khoản org (Page, ad account kèm tiền tệ, kênh…); bỏ `account_id` = tài khoản mặc định."""
    return ConnectorAssetsView.model_validate(
        ConnectorServices(services).assets(caller, connector_id, account_id, kind))


@router.put("/{connector_id}/spend-caps/{ad_account_id}", response_model=ConnectorSpendCapView, responses=ERRORS)
def set_connector_spend_cap(connector_id: ConnectorId, ad_account_id: AdAccountPath, body: SpendCapCommand,
                            caller: Caller, services: Services) -> ConnectorSpendCapView:
    """Trần chi tiêu tháng của một tài khoản quảng cáo (Spec 135): tài khoản phải có trong tài sản của một tài khoản
    org (`GET …/assets`), tiền tệ theo tài sản; `monthly_cap: null` = bỏ trần. Connector server chặn lệnh ghi có khoản
    chi cam kết vượt trần; thẻ duyệt hiện trần. Audit `connector.spend_cap_set`."""
    return ConnectorSpendCapView.model_validate(
        ConnectorServices(services).set_spend_cap(caller, connector_id, ad_account_id, body.monthly_cap))


@router.post("/{connector_id}/accounts/{account_id}/picker-link", response_model=ConnectorPickerLinkView,
             responses=ERRORS)
def start_connector_picker_link(connector_id: ConnectorId, account_id: AccountIdPath, caller: Caller,
                                services: Services) -> ConnectorPickerLinkView:
    """Trang chọn file (Google Picker) cho một tài khoản org (Spec 131 §5, mục `picker: true`); audit
    `connector.picker_opened`. Mục đã chọn thành tài sản của tài khoản (`GET …/assets`)."""
    return ConnectorPickerLinkView.model_validate(
        ConnectorServices(services).picker_link(caller, connector_id, account_id))


@router.put("/{connector_id}/account-mode", response_model=ConnectorAccountModeView, responses=ERRORS)
def set_connector_account_mode(connector_id: ConnectorId, body: SetAccountModeCommand, idempotency_key: IdempotencyKey,
                               caller: Caller, services: Services) -> ConnectorAccountModeView:
    """Chế độ tài khoản của connector cho org gốc (Spec 175 §5): `personal` = agent dùng tài khoản của người hỏi, `shared`
    = tài khoản của tổ chức. Lệch version → 409; mục không có hai chế độ → 422 `account_mode_unsupported`; space → 403.
    Không ngắt tài khoản nào; audit `connector.account_mode_changed`."""
    return ConnectorAccountModeView.model_validate(
        ConnectorServices(services).set_account_mode(caller, connector_id, body, idempotency_key))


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
