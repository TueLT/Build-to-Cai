"""Route phiên đăng nhập của chính người gọi `/api/v1/me/sessions` (Spec 112 §3, hợp đồng Spec 140 §9).

- `GET` qua `identity.read`, `DELETE /{session_id}` và `POST /revoke-others` qua `identity.link` trên principal của chính
  caller (owner rule S2, như `/auth/me` và đăng xuất); có audit `auth.session_revoked` / `auth.sessions_revoked_others`.
- Thu hồi tự nhiên lặp lại được (lần sau trả 404 hoặc `revoked: 0`) nên không cần `Idempotency-Key`, như `/auth/logout`.
- Xóa phiên hiện tại thì xóa luôn cookie `cai_session`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import Response

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.errors import ApiError
from api.schemas.auth import RevokeOtherSessionsReceipt, SessionsView
from api.schemas.common import ErrorBody
from task_services.auth import SESSION_COOKIE, secure_cookies
from task_services.platform import NotFound
from task_services.sessions import NoCurrentSession, SessionServices

router = APIRouter(prefix="/api/v1/me/sessions", tags=["sessions"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
SessionId = Annotated[str, Path(pattern=r"^ses_[0-9a-f]{32}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 503)}


def _current(request: Request) -> str | None:
    return getattr(request.state, "session_id", None)


@router.get("", response_model=SessionsView, responses=ERRORS)
def list_my_sessions(request: Request, caller: Caller, services: Services) -> SessionsView:
    """Phiên Google còn hiệu lực của chính mình (thiết bị, lần dùng cuối, IP rút gọn), đánh dấu phiên hiện tại."""
    return SessionsView.model_validate(SessionServices(services).listing(caller, _current(request)))


@router.delete("/{session_id}", status_code=204, response_class=Response, responses=ERRORS)
def revoke_my_session(session_id: SessionId, request: Request, caller: Caller, services: Services) -> Response:
    """Đăng xuất một phiên của chính mình. Phiên không thuộc mình, đã thu hồi hay hết hạn → 404 `session_not_found`."""
    try:
        current = SessionServices(services).revoke(caller, session_id, _current(request))
    except NotFound:
        raise ApiError(404, "session_not_found", "Không tìm thấy phiên đăng nhập này.") from None
    response = Response(status_code=204)
    if current:
        response.delete_cookie(SESSION_COOKIE, path="/", secure=secure_cookies(), httponly=True, samesite="lax")
    return response


@router.post("/revoke-others", response_model=RevokeOtherSessionsReceipt, responses=ERRORS)
def revoke_my_other_sessions(request: Request, caller: Caller, services: Services) -> RevokeOtherSessionsReceipt:
    """Đăng xuất mọi phiên khác của chính mình, giữ phiên hiện tại. Không đi bằng phiên Google (người mẫu) → 409
    `no_current_session`."""
    try:
        revoked = SessionServices(services).revoke_others(caller, _current(request))
    except NoCurrentSession:
        raise ApiError(409, "no_current_session", "Bạn không đăng nhập bằng phiên Google nên không có phiên nào để giữ lại.") \
            from None
    return RevokeOtherSessionsReceipt(revoked=revoked)
