"""Nhận diện người dùng của request (Spec 057 §1): phiên đăng nhập Google, hoặc người mẫu (dev identity).

Thứ tự (`verified_user_id`):

1. Cookie phiên `cai_session` hợp lệ (đăng nhập bằng Google, `task_services.auth`) → principal của phiên, ở **mọi** môi
   trường. Có cả cookie hợp lệ lẫn `X-Dev-User` → cookie thắng.
2. Không có phiên hợp lệ → header `X-Dev-User` (người mẫu) chỉ khi `CAI_DEV_IDENTITY=1`, và chỉ cho phép khi `CAI_ENV`
   (bắt buộc) là `local`, `test` hoặc `demo` (deployment `demo` phải nằm sau access gate như Cloudflare Access / basic
   auth); `production` từ chối khởi động khi bật. Đây là bước authentication giả cho test/demo.
3. Còn lại → 401 `unauthenticated`.

Mọi bước authorize/approval/audit phía sau không đổi: danh tính chỉ là principal id đã xác minh. `request.state.auth_method`
(`google` | `dev`) cho `GET /auth/me`.

Mutation (POST/PUT/PATCH/DELETE) của danh tính đã xác minh đi qua giới hạn trong process `CAI_WRITES_PER_MINUTE` (Spec 112
§7): quá → 429 `rate_limited` kèm `Retry-After`, trước khi chạm handler.

Phạm vi DB của request (Spec 110): sau khi xác minh, request vào cây tenant của một org mà danh tính là thành viên active
— org chọn bằng `X-CAI-Org` nếu người đó là thành viên, không thì org của phiên Google hoặc org mặc định của người mẫu.
Header chỉ chọn trong các org của chính người đó (một người có thể thuộc nhiều org gốc, Spec 087 §7); org khác vẫn bị từ
chối có audit ở bước resolve viewer như trước.
"""

import os
import threading
from typing import Annotated

from fastapi import Header, Request
from sqlalchemy import Connection
from starlette.requests import HTTPConnection

from api.errors import ApiError, rate_limited, unauthorized
from api.request_guard import UNSAFE_METHODS, WriteLimiter
from persistence.tenancy import apply_scope, bind_request_org, bind_request_resolver, system_scope
from runtime_config import DEMO_FEATURE_ENVIRONMENTS, ENVIRONMENT_ENV, deployment_environment, writes_per_minute

DEV_IDENTITY_ENV = "CAI_DEV_IDENTITY"
DEV_USER_HEADER = "X-Dev-User"
ALLOWED_ENVIRONMENTS = DEMO_FEATURE_ENVIRONMENTS


def dev_identity_enabled() -> bool:
    return os.environ.get(DEV_IDENTITY_ENV) == "1"


def dev_persona_allowlist(request: Request) -> frozenset[str] | None:
    """Giới hạn danh tính mẫu do entrypoint deployment đặt. None giữ hành vi local/test."""
    allowed = getattr(request.app.state, "dev_persona_allowlist", None)
    guests = getattr(request.state, "preview_guest_users", None)
    if guests is None:
        return allowed
    return guests if allowed is None else guests & allowed


def assert_dev_identity_is_safe() -> None:
    """Chặn khởi động nếu bật nhận diện tạm ngoài môi trường local/test/demo.

    `CAI_ENV` thiếu/sai đã bị `create_app()` từ chối trước; đọc lại ở đây để hàm tự đứng được.
    """
    if not dev_identity_enabled():
        return
    environment = deployment_environment()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            f"{DEV_IDENTITY_ENV}=1 chỉ dùng được khi {ENVIRONMENT_ENV} là {sorted(ALLOWED_ENVIRONMENTS)}; "
            f"hiện tại là {environment!r}. Dùng đăng nhập bằng Google cho môi trường này."
        )


def _session_principal(request: Request) -> str | None:
    """Principal của cookie phiên hợp lệ; không có cookie → None mà không chạm DB."""
    from task_services.auth import SESSION_COOKIE, resolve_session

    if getattr(request.state, "preview_guest_users", None) is not None:
        return None
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    from api.deps import get_services

    with system_scope("auth: tra phiên đăng nhập theo cookie trước khi biết org"):
        resolved = resolve_session(get_services(request).engine, token)
    if resolved is None:
        return None
    request.state.auth_method = "google"
    request.state.session_id = resolved.session_id
    _bind_member_org(resolved.principal_id, default_org=resolved.org_id)
    return resolved.principal_id


def _bind_member_org(principal_id: str, *, default_org: str | None = None) -> None:
    """Org của danh tính đã xác minh cho phạm vi DB. Phiên Google không chọn org khác → org của phiên, không tra gì. Còn
    lại tra ở transaction đầu tiên của request (request sai bị từ chối trước khi chạm DB): org chọn bằng header nếu là
    thành viên, không thì `default_org` hoặc org mặc định; không là thành viên org nào → phạm vi rỗng (bước resolve viewer
    trả 403 có audit như trước)."""
    from task_services.org_context import requested_org

    requested = requested_org()
    if default_org is not None and requested in (None, default_org):
        bind_request_org(default_org)
        return

    def resolve(conn: Connection) -> str | None:
        from persistence.identity import user_memberships, working_orgs

        # Tra trên kết nối của transaction đầu tiên (không mượn thêm kết nối khi đang giữ một: pool cạn dưới tải).
        with system_scope("auth: org mà người đã xác minh là thành viên (mọi tenant)"):
            apply_scope(conn)
            memberships = user_memberships(conn, principal_id)
        if not memberships:
            return default_org
        chosen = next((item.org_id for item in memberships if item.org_id == requested), None)
        return chosen or default_org or working_orgs(memberships)[0].org_id

    bind_request_resolver(resolve)


def cookie_principal(connection: HTTPConnection) -> str | None:
    """Principal của cookie phiên hợp lệ cho kết nối không qua dependency thường (websocket live view, Spec 171 §2)."""
    return _session_principal(connection)  # type: ignore[arg-type]


def verified_user_id(
    request: Request,
    x_dev_user: Annotated[str | None, Header(alias=DEV_USER_HEADER)] = None,
) -> str:
    """Danh tính 'đã xác minh' của request: phiên Google trước, rồi header người mẫu khi dev identity bật."""
    principal = _session_principal(request)
    if principal is not None:
        _limit_writes(request, principal)
        return principal
    if not dev_identity_enabled():
        raise unauthorized("Chưa đăng nhập.")
    if not x_dev_user:
        raise ApiError(401, "unauthenticated", f"Chưa đăng nhập (thiếu phiên hoặc header {DEV_USER_HEADER}).")
    allowed = dev_persona_allowlist(request)
    if allowed is not None and x_dev_user not in allowed:
        raise unauthorized("Người dùng mẫu này không có quyền vào bản demo.")
    request.state.auth_method = "dev"
    _bind_member_org(x_dev_user)
    _limit_writes(request, x_dev_user)
    return x_dev_user


_limiter_lock = threading.Lock()


def _limit_writes(request: Request, principal: str) -> None:
    if request.method not in UNSAFE_METHODS:
        return
    per_minute = writes_per_minute()
    if not per_minute:
        return
    state = request.app.state
    with _limiter_lock:
        limiter = getattr(state, "write_limiter", None)
        if limiter is None:
            limiter = state.write_limiter = WriteLimiter()
    wait = limiter.take(principal, per_minute)
    if wait is not None:
        raise rate_limited("rate_limited", wait)
