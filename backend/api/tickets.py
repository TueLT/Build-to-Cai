"""Route ticket yêu cầu thay đổi `/api/v1/tickets` (Spec 065 §2, §7).

Tạo cần `ticket.create` trên org của caller; xem/bình luận: người gửi (ticket của chính mình) hoặc `ticket.manage` (mọi ticket);
đổi trạng thái cần `ticket.manage`. Không có quyền ticket nào → 403; ticket không thuộc caller → 404 (che sự tồn tại). Mọi kiểm
quyền qua `PlatformServices.authorize` (có audit). Ticket không đổi Template: thay đổi Template của ticket đi qua
`template_update` của trợ lý quản trị (luôn có thẻ duyệt của con người).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Query

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.errors import ApiError
from api.schemas.common import ErrorBody
from api.schemas.tickets import (
    CreateTicketCommand, TicketCommentCommand, TicketList, TicketStatus, TicketStatusCommand, TicketView,
)
from task_services.tickets import TicketError, TicketServices

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
Number = Annotated[int, Path(ge=1, le=999_999_999)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


def _invalid(exc: TicketError) -> ApiError:
    return ApiError(422, "invalid_ticket", str(exc))


@router.get("", response_model=TicketList, responses=ERRORS)
def list_tickets(caller: Caller, services: Services, status: Annotated[TicketStatus | None, Query()] = None,
                 q: Annotated[str | None, Query(max_length=200)] = None) -> TicketList:
    """Ticket của caller (hoặc mọi ticket với `ticket.manage`), lọc theo trạng thái / từ khóa; kèm lựa chọn `area`."""
    service = TicketServices(services)
    try:
        listing = service.listing(caller, status=status, query=q)
    except TicketError as exc:
        raise _invalid(exc) from exc
    org = services.viewer(caller).org_id
    listing["area_options"] = service.area_options(org) if listing["can_create"] else []
    return TicketList.model_validate(listing)


@router.post("", response_model=TicketView, status_code=201, responses=ERRORS)
def create_ticket(body: CreateTicketCommand, idempotency_key: IdempotencyKey, caller: Caller,
                  services: Services) -> TicketView:
    """Tạo ticket (số `T-n` theo org); người có `ticket.manage` nhận chuông `ticket.created`; audit `ticket.created`."""
    try:
        view = TicketServices(services).create(caller, title=body.title, type=body.type, description=body.description,
                                               area=body.area, idempotency_key=idempotency_key)
    except TicketError as exc:
        raise _invalid(exc) from exc
    return TicketView.model_validate(view)


@router.get("/{number}", response_model=TicketView, responses=ERRORS)
def get_ticket(number: Number, caller: Caller, services: Services) -> TicketView:
    """Ticket + trích đoạn + luồng bình luận."""
    return TicketView.model_validate(TicketServices(services).get(caller, number))


@router.post("/{number}/comments", response_model=TicketView, status_code=201, responses=ERRORS)
def comment_ticket(number: Number, body: TicketCommentCommand, idempotency_key: IdempotencyKey, caller: Caller,
                   services: Services) -> TicketView:
    """Bình luận; phía bên kia nhận chuông `ticket.updated`."""
    try:
        view = TicketServices(services).comment(caller, number, body.text, idempotency_key=idempotency_key)
    except TicketError as exc:
        raise _invalid(exc) from exc
    return TicketView.model_validate(view)


@router.put("/{number}/status", response_model=TicketView, responses=ERRORS)
def set_ticket_status(number: Number, body: TicketStatusCommand, caller: Caller, services: Services) -> TicketView:
    """Đổi trạng thái (cần `ticket.manage`): thêm dòng hệ thống, người gửi nhận chuông `ticket.updated`. Idempotent: đã ở
    trạng thái đó thì không đổi gì (không cần Idempotency-Key)."""
    try:
        view = TicketServices(services).set_status(caller, number, body.status)
    except TicketError as exc:
        raise _invalid(exc) from exc
    return TicketView.model_validate(view)
