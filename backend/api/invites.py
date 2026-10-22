"""Route lời mời vào tổ chức (Spec 114, AD-2).

- `/api/v1/admin/invites`: admin org gốc tạo (qua email hoặc bằng link), xem và thu hồi lời mời; cần `role.manage` (thêm
  `space.manage` khi lời mời có space), có audit.
- `/api/v1/auth/signup/invites/preview|accept` **công khai**: trang `/invite` của web gửi token lấy từ phần `#` của link
  trong thân JSON (token không bao giờ nằm trong URL nên không vào log). Danh tính khi nhận là cookie `cai_signup` (ký
  HMAC, từ ID token Google đã xác minh, chưa liên kết với ai) do callback đăng nhập Google cấp; cookie chỉ gửi tới
  `/api/v1/auth/signup`, nên hai route nằm dưới đường dẫn đó. Nhận xong: đặt phiên `cai_session`, xóa `cai_signup`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Request, status
from fastapi.responses import JSONResponse, Response

from api.client_ip import device_of
from api.deps import get_services
from api.dev_identity import verified_user_id
from api.errors import ApiError
from api.schemas.common import ErrorBody
from api.schemas.invites import (
    CreateInviteCommand, InviteAcceptedView, InviteCreated, InvitePage, InvitePreview, InviteTokenCommand, InviteView,
)
from runtime_config import SESSION_TTL_SECONDS
from task_services.auth import SESSION_COOKIE, SIGNUP_COOKIE, SIGNUP_COOKIE_PATH, secure_cookies
from task_services.invites import InviteAcceptance, InviteInvalid, InviteServices, invite_invalid

admin_router = APIRouter(prefix="/api/v1/admin/invites", tags=["admin"],
                         generate_unique_id_function=lambda route: route.name)
public_router = APIRouter(prefix="/api/v1/auth/signup/invites", tags=["auth"],
                          generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
InviteId = Annotated[str, Path(min_length=1, max_length=64, pattern=r"^inv_[a-f0-9]{32}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}
PUBLIC_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 404, 409, 422)}


@admin_router.get("", response_model=InvitePage, responses=ERRORS)
def list_invites(caller: Caller, services: Services) -> InvitePage:
    """Lời mời đang chờ và lời mời đã nhận/thu hồi trong 30 ngày, kèm lựa chọn cho form mời (role, space)."""
    return InvitePage.model_validate(InviteServices(services).list(caller))


@admin_router.post("", response_model=InviteCreated, status_code=status.HTTP_201_CREATED, responses=ERRORS)
def create_invite(body: CreateInviteCommand, idempotency_key: IdempotencyKey, caller: Caller,
                  services: Services) -> InviteCreated:
    """Lời mời mới (một lần, 7 ngày); có email thì gửi email. 409 `google_email_taken` khi email đã thuộc một người;
    409 `invite_limit_reached` khi đã đủ lời mời đang chờ; 503 `invite_email_unconfigured` khi chưa cấu hình
    `CAI_APP_BASE_URL` ở production (lời mời bằng link vẫn tạo được). Audit `invite.created`."""
    return InviteCreated.model_validate(InviteServices(services).create(caller, body, idempotency_key))


@admin_router.delete("/{invite_id}", response_model=InviteView, responses=ERRORS)
def revoke_invite(invite_id: InviteId, idempotency_key: IdempotencyKey, caller: Caller,
                  services: Services) -> InviteView:
    """Thu hồi lời mời đang chờ (link không còn dùng được); đã nhận/đã thu hồi → không đổi gì. Audit `invite.revoked`."""
    del idempotency_key  # thu hồi theo giá trị, gửi lại không đổi gì
    return InviteView.model_validate(InviteServices(services).revoke(caller, invite_id))


def _acceptance(request: Request, services: Any) -> InviteAcceptance:
    return InviteAcceptance(services, device=device_of(request))


@public_router.post("/preview", response_model=InvitePreview, responses=PUBLIC_ERRORS)
def preview_invite(request: Request, body: InviteTokenCommand, services: Services) -> InvitePreview:
    """Công khai: nội dung lời mời cho trang `/invite` (không cần đăng nhập) và tài khoản Google trong cookie
    `cai_signup` nếu có. Không còn dùng được → 404 `invite_invalid`."""
    try:
        return InvitePreview.model_validate(
            _acceptance(request, services).preview(body.token, request.cookies.get(SIGNUP_COOKIE)))
    except InviteInvalid:
        raise invite_invalid() from None


@public_router.post("/accept", response_model=InviteAcceptedView, responses=PUBLIC_ERRORS)
def accept_invite(request: Request, body: InviteTokenCommand, idempotency_key: IdempotencyKey,
                  services: Services) -> Response:
    """Công khai (cookie `cai_signup`): nhận lời mời bằng tài khoản Google vừa đăng nhập; vào org gốc (và space) với role
    của lời mời, đặt phiên `cai_session`. 401 `signup_ticket_invalid` khi chưa/hết phiên Google; 404 `invite_invalid`;
    409 `invite_email_mismatch` (lời mời qua email, tài khoản khác email), `google_email_taken` (tài khoản đã thuộc
    một người), `invite_outdated` (role/space trong lời mời không còn). Audit `invite.accepted`."""
    del idempotency_key  # lời mời chỉ nhận được một lần; lần gửi lại nhận 404 `invite_invalid`
    try:
        accepted = _acceptance(request, services).accept(body.token, request.cookies.get(SIGNUP_COOKIE))
    except InviteInvalid:
        raise invite_invalid() from None
    except ApiError:
        raise
    response = JSONResponse(InviteAcceptedView(org_id=accepted.org_id, member_id=accepted.member_id,
                                               next=accepted.next).model_dump())
    response.set_cookie(SESSION_COOKIE, accepted.session_token, max_age=SESSION_TTL_SECONDS, path="/",
                        secure=secure_cookies(), httponly=True, samesite="lax")
    response.delete_cookie(SIGNUP_COOKIE, path=SIGNUP_COOKIE_PATH, secure=secure_cookies(), httponly=True,
                           samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response
