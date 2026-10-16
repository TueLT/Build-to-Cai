"""Route Telegram gateway `/api/v1/telegram` (Spec 027): liên kết tài khoản và resolve định danh.

**Legacy từ 16/10/2026:** router này không gắn vào `api.main` (Telegram đã tháo khỏi app; xem `gateways/telegram`).

Self-service route (`link-codes`, `links`) chạy với danh tính của viewer qua owner rule S2; route
`links` (POST) là xác nhận code do gateway gọi — authorize dưới context của **chủ code**; route
`identities` (GET) chỉ dành cho principal gateway, cần `admin.view` trên org; route `identities`
(DELETE) gỡ binding theo external id, authorize dưới context của **principal đang giữ binding**
(sở hữu tài khoản kênh là bằng chứng). Mọi quyết định được ghi
audit qua `PlatformServices.authorize`. Xem `docs/specs/027-telegram-gateway.md` và ADR 012.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.telegram import (
    ConfirmLinkCommand,
    ConfirmLinkView,
    LinkCodeView,
    LinkStatusView,
    ResolvedIdentityView,
)
from task_services.telegram_identity import TelegramIdentityServices

router = APIRouter(prefix="/api/v1/telegram", tags=["telegram"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ExternalId = Annotated[str, Path(min_length=1, max_length=64)]
# v1 chỉ có Telegram; khi thêm kênh mới, Literal này mở rộng thành đa giá trị.
ChannelQuery = Annotated[Literal["telegram"], Query()]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.post("/link-codes", response_model=LinkCodeView, responses=ERRORS)
def create_link_code(idempotency_key: IdempotencyKey, caller: Caller, services: Services) -> LinkCodeView:
    """Tạo code liên kết một lần cho chính mình (TTL ~10 phút); user gõ `/start <code>` trong DM bot.

    Key không dedupe: tạo hai code chỉ làm code cũ của cùng principal bị thay thế."""
    return LinkCodeView.model_validate(TelegramIdentityServices(services).create_code(caller))


@router.get("/links", response_model=LinkStatusView, responses=ERRORS)
def link_status(caller: Caller, services: Services) -> LinkStatusView:
    """Trạng thái liên kết của chính viewer; chưa liên kết → danh sách rỗng."""
    return LinkStatusView.model_validate(TelegramIdentityServices(services).status(caller))


@router.post("/links", response_model=ConfirmLinkView, responses=ERRORS)
def confirm_link(body: ConfirmLinkCommand, idempotency_key: IdempotencyKey, caller: Caller,
                 services: Services) -> ConfirmLinkView:
    """Xác nhận code một lần (gateway gọi sau `/start <code>`); sai/hết hạn/đã dùng → 404 che tồn tại.

    `external_id` đang liên kết account khác → 409; liên kết mới thay binding cũ của chính user."""
    return ConfirmLinkView.model_validate(TelegramIdentityServices(services).confirm(caller, body.model_dump()))


@router.delete("/links", response_model=LinkStatusView, responses=ERRORS)
def unlink_channel(channel: ChannelQuery, idempotency_key: IdempotencyKey, caller: Caller,
                   services: Services) -> LinkStatusView:
    """Gỡ liên kết của chính viewer theo kênh; idempotent (chưa liên kết → vẫn 200, không đổi gì).

    Quyền qua kênh chấm dứt ngay sau khi gỡ."""
    identity = TelegramIdentityServices(services)
    identity.unlink(caller, channel)
    return LinkStatusView.model_validate(identity.status(caller))


@router.get("/identities/{external_id}", response_model=ResolvedIdentityView, responses=ERRORS)
def resolve_identity(external_id: ExternalId, channel: ChannelQuery, caller: Caller,
                     services: Services) -> ResolvedIdentityView:
    """Gateway tra binding telegram id → principal trong org của mình; cần `admin.view` trên org."""
    return ResolvedIdentityView.model_validate(
        TelegramIdentityServices(services).resolve(caller, channel, external_id))


@router.delete("/identities/{external_id}", response_model=ConfirmLinkView, responses=ERRORS)
def unlink_external_identity(external_id: ExternalId, channel: ChannelQuery,
                             idempotency_key: IdempotencyKey, caller: Caller,
                             services: Services) -> ConfirmLinkView:
    """Gateway gỡ binding của một external id (lệnh `/unlink`) — kể cả binding ở org khác.

    Sở hữu tài khoản kênh là bằng chứng kiểm soát tài khoản platform đang giữ binding, nên
    authorize chạy dưới context của principal đó; binding là unique toàn cục (D9) nên đây là
    lối thoát duy nhất khi user muốn đổi account/org mà bot hiện tại không thấy binding cũ."""
    return ConfirmLinkView.model_validate(
        TelegramIdentityServices(services).gateway_unlink(caller, channel, external_id))
