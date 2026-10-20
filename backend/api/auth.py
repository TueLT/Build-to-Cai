"""Route đăng nhập `/api/v1/auth` (Spec 057 §1).

- `GET /config`, `GET /dev-personas` (chỉ khi dev identity bật), `GET /google/start`, `GET /google/callback` là **công khai** (chưa có danh tính: trang đăng nhập và
  trình duyệt quay về từ Google); không trả dữ liệu nghiệp vụ. start/callback trả 404 `google_signin_disabled` khi thiếu
  cấu hình. Callback luôn chuyển trình duyệt về web (`next` tương đối hoặc `/login?error=<mã>`), không lộ người nào tồn
  tại.
- `GET /me` qua `PlatformServices.authorize` (`identity.read` trên chính mình, owner rule S2).
- `GET /memberships`: org người dùng là thành viên cho bộ chuyển org (Spec 087 §7), cùng quyền như `/me`. Org của mỗi
  request chọn bằng header `X-CAI-Org` (chỉ trong các org này; org khác → 403 `org_not_member`).
- `POST /logout`: cookie hợp lệ → `identity.link` trên chính mình (owner rule, có audit) rồi thu hồi phiên; cookie lạ
  hoặc không có → chỉ xóa cookie.
- `GET /google/calendar-return` (sửa 06/10/2026) **công khai**: trang MCP server Google đưa trình duyệt về sau bước kết
  nối Calendar nối tiếp đăng nhập; chỉ chuyển về `next` (đường dẫn tương đối) kèm `calendar=connected|skipped|error`,
  không đọc/ghi dữ liệu nào.

Cookie phiên `cai_session`: httpOnly, `SameSite=Lax`, `Secure` khi `CAI_ENV` khác `local`, 7 ngày. Mutation khác vẫn cần
header `Idempotency-Key` + JSON nên form của site khác không gửi được (SameSite=Lax cũng không gửi cookie khi POST chéo
site).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse, Response

from api.deps import get_services
from api.dev_identity import dev_identity_enabled, verified_user_id
from api.errors import ApiError
from api.schemas.auth import AuthConfigView, AuthMembershipsView, AuthMeView, DevPersonasView, LogoutReceipt
from api.schemas.common import ErrorBody
from runtime_config import SESSION_TTL_SECONDS, SIGNIN_STATE_TTL_SECONDS, google_signin_settings
from task_services.auth import (
    SESSION_COOKIE, STATE_COOKIE, STATE_COOKIE_PATH, AuthServices, GoogleSigninDisabled, calendar_return,
    dev_personas, secure_cookies,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 503)}
REDIRECT = {302: {"description": "Chuyển trình duyệt (Location)."}, 404: {"model": ErrorBody}, 503: {"model": ErrorBody}}


def _disabled() -> ApiError:
    return ApiError(404, "google_signin_disabled", "Chưa cấu hình đăng nhập bằng Google.")


def _auth(request: Request, services: Any) -> AuthServices:
    # Test tiêm client giả (JWKS/token endpoint) qua `app.state.google_signin_client`.
    return AuthServices(services, client=getattr(request.app.state, "google_signin_client", None))


@router.get("/config", response_model=AuthConfigView)
def get_auth_config() -> AuthConfigView:
    """Công khai: đăng nhập Google có bật không (đủ biến môi trường), bộ chọn người mẫu có bật không."""
    return AuthConfigView(google_enabled=google_signin_settings() is not None,
                          dev_identity_enabled=dev_identity_enabled())


@router.get("/dev-personas", response_model=DevPersonasView, responses={404: {"model": ErrorBody}})
def get_dev_personas(services: Services) -> DevPersonasView:
    """Công khai, chỉ khi dev identity bật (local/test/demo): người mẫu của mỗi org gốc kèm tên Template và role, cho bộ
    chọn người mẫu ở màn đăng nhập. Tắt → 404 `dev_identity_disabled` (không lộ ai tồn tại)."""
    if not dev_identity_enabled():
        raise ApiError(404, "dev_identity_disabled", "Đăng nhập bằng người mẫu đang tắt.")
    return DevPersonasView.model_validate({"items": dev_personas(services.engine)})


@router.get("/me", response_model=AuthMeView, responses=ERRORS)
def get_auth_me(request: Request, caller: Caller, services: Services) -> AuthMeView:
    """Danh tính đã xác minh của request (phiên Google hoặc người mẫu): principal, org, tên hiển thị, cách đăng nhập."""
    method = getattr(request.state, "auth_method", "dev")
    return AuthMeView.model_validate(_auth(request, services).me(caller, auth_method=method))


@router.get("/memberships", response_model=AuthMembershipsView, responses=ERRORS)
def get_auth_memberships(request: Request, caller: Caller, services: Services) -> AuthMembershipsView:
    """Org người dùng là thành viên (org gốc và space) cho bộ chuyển org (Spec 087 §7)."""
    return AuthMembershipsView.model_validate(_auth(request, services).memberships(caller))


@router.post("/logout", response_model=LogoutReceipt, responses=ERRORS)
def logout(request: Request, services: Services) -> Response:
    """Đăng xuất: thu hồi phiên của cookie `cai_session` (audit `auth.signed_out`) và xóa cookie; web về trang đăng
    nhập. Không có phiên hợp lệ → vẫn 200, `signed_out: false`."""
    signed_out = _auth(request, services).logout(request.cookies.get(SESSION_COOKIE))
    response = Response(content=LogoutReceipt(signed_out=signed_out).model_dump_json(), media_type="application/json")
    response.delete_cookie(SESSION_COOKIE, path="/", secure=secure_cookies(), httponly=True, samesite="lax")
    return response


@router.get("/google/start", response_class=RedirectResponse, status_code=302, responses=REDIRECT)
def start_google_signin(request: Request, services: Services,
                        next: Annotated[str | None, Query(max_length=512)] = None) -> RedirectResponse:  # noqa: A002
    """Công khai: chuyển tới trang đăng nhập Google (Authorization Code + PKCE S256, `state` + `nonce` một lần, TTL 10
    phút, `prompt=select_account`, chỉ `openid email profile`). `next`: đường dẫn tương đối của web để quay về."""
    try:
        started = _auth(request, services).start(next)
    except GoogleSigninDisabled:
        raise _disabled() from None
    response = RedirectResponse(started.authorization_url, status_code=302)
    response.set_cookie(STATE_COOKIE, started.state, max_age=SIGNIN_STATE_TTL_SECONDS, path=STATE_COOKIE_PATH,
                        secure=secure_cookies(), httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/google/callback", response_class=RedirectResponse, status_code=302, responses=REDIRECT)
def finish_google_signin(
    request: Request, services: Services,
    state: Annotated[str | None, Query(max_length=256)] = None,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    error: Annotated[str | None, Query(max_length=128)] = None,
) -> RedirectResponse:
    """Công khai (Google chuyển trình duyệt về): xác minh ID token, khớp người theo `sub`/email đã nhập, tạo phiên
    cookie `cai_session` rồi về `next`. Không khớp → `/login?error=google_not_linked`; hủy ở Google →
    `google_cancelled`; lỗi khác (state hết hạn, đổi code lỗi, ID token sai) → `google_failed`.

    Sửa 06/10/2026: đăng nhập thành công mà org đã bật tài khoản Google cá nhân và người này chưa kết nối (hoặc cần
    kết nối lại) → chuyển tới màn đồng ý Calendar của Google với cùng tài khoản (`login_hint`), quay về qua
    `/google/calendar-return`; không đủ điều kiện hoặc lỗi → về `next` như trước."""
    try:
        result = _auth(request, services).callback(state=state, code=code, error=error,
                                                   state_cookie=request.cookies.get(STATE_COOKIE))
    except GoogleSigninDisabled:
        raise _disabled() from None
    response = RedirectResponse(result.redirect, status_code=302)
    response.delete_cookie(STATE_COOKIE, path=STATE_COOKIE_PATH, secure=secure_cookies(), httponly=True,
                           samesite="lax")
    if result.session_token is not None:
        response.set_cookie(SESSION_COOKIE, result.session_token, max_age=SESSION_TTL_SECONDS, path="/",
                            secure=secure_cookies(), httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/google/calendar-return", response_class=RedirectResponse, status_code=302,
            responses={302: {"description": "Chuyển trình duyệt (Location)."}})
def finish_calendar_chain(
    next: Annotated[str | None, Query(max_length=512)] = None,  # noqa: A002
    oauth: Annotated[str | None, Query(max_length=32)] = None,
    reason: Annotated[str | None, Query(max_length=64)] = None,
    connector: Annotated[str | None, Query(max_length=63)] = None,
) -> RedirectResponse:
    """Công khai (MCP server Google chuyển trình duyệt về sau bước kết nối Calendar nối tiếp đăng nhập): về `next`
    (đường dẫn tương đối của web; khác → `/`) kèm `calendar=connected` (đã kết nối), `skipped` (hủy/từ chối ở Google —
    vẫn vào cAI) hoặc `error` (+ `reason`, ví dụ `account_mismatch` khi chọn tài khoản Google khác tài khoản đăng
    nhập) và `connector`. Không đọc/ghi dữ liệu."""
    response = RedirectResponse(calendar_return(next, oauth=oauth, reason=reason, connector=connector),
                                status_code=302)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
