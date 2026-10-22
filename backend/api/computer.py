"""Route máy tính của agent `/api/v1/computer` (Spec 171 §6, Spec 172 §4/§7).

Quyền ở `task_services.computer.ComputerServices` (qua `PlatformServices.authorize`, có audit): chủ phiên xem, tiếp quản,
đăng nhập riêng, kết thúc phiên và đặt lại máy của chính mình; admin org xem phiên của org, trace, chính sách mạng và
đặt lại máy của agent. Thao tác chạy theo trạng thái (tiếp quản khi đã tiếp quản, kết thúc phiên đã kết thúc không đổi
gì); chính sách mạng ghi theo `expected_version`.

Websocket live view (`.../live?ticket=`): websocket không mang header danh tính/org như fetch, nên quyền được kiểm khi
cấp vé (`POST .../live-ticket`) và vé mã hoá gắn với phiên + người + org, sống một phút. Có cookie phiên thì cookie phải
cùng người với vé; trình duyệt gửi `Origin` thì origin phải cùng host với trang (chống trang lạ mở websocket). Mã đóng:
4401 vé sai/hết hạn (lấy vé mới), 4403 origin lạ, 4404 phiên đã kết thúc (sau một tin trạng thái cuối), 4429 quá số người
xem, 1011 không nối được màn hình của phiên còn sống (nối lại).
"""

import asyncio
import json
import logging
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Path, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from starlette.websockets import WebSocketState

from api.deps import get_services
from api.dev_identity import cookie_principal, verified_user_id
from api.errors import ApiError
from api.schemas.common import ErrorBody
from api.schemas.computer import (
    AdminResetCommand,
    ComputerActionsView,
    ComputerSessionsView,
    ComputerSessionView,
    ControlCommand,
    DeletedReceipt,
    EndSessionReceipt,
    LiveTicketView,
    NetworkPolicyCommand,
    NetworkPolicyView,
    ResetCommand,
    ResetReceipt,
    SavedLoginsView,
    SavedSignInCommand,
    SignInCommand,
    SignInFieldsView,
    SignInReceipt,
)
from computer.backends import BackendUnavailable
from computer.live import (
    BrowserScreen,
    DesktopScreen,
    LiveUnavailable,
    ViewerLimit,
    serve,
    viewer_slot,
)
from computer.service import ComputerError
from task_services.computer import ComputerServices
from task_services.platform import Denied

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/computer", tags=["computer"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
SessionId = Annotated[str, Path(pattern=r"^cs_[a-f0-9]{32}$")]
ActionId = Annotated[str, Path(pattern=r"^ca_[a-f0-9]{32}$")]
LoginIdPath = Annotated[str, Path(pattern=r"^cl_[a-f0-9]{32}$")]
AgentId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}

CLOSE_TICKET = 4401
CLOSE_ORIGIN = 4403
CLOSE_GONE = 4404
CLOSE_VIEWERS = 4429
CLOSE_UNAVAILABLE = 1011
# Phiên đang mở máy (Chromium/desktop khởi động; task Fargate có thể tới một phút): live view chờ thay vì báo đã kết thúc.
STARTING_WAIT_SECONDS = 90


def _computer(services: Any) -> ComputerServices:
    return ComputerServices(services)


@router.get("/sessions", response_model=ComputerSessionsView, responses=ERRORS)
def list_computer_sessions(caller: Caller, services: Services,
                           scope: Annotated[Literal["mine", "org"], Query()] = "mine") -> ComputerSessionsView:
    """Phiên đang sống: của chính mình (`mine`) hoặc của cả org (`org`, admin)."""
    return ComputerSessionsView.model_validate(_computer(services).list_sessions(caller, scope))


@router.get("/sessions/{session_id}", response_model=ComputerSessionView, responses=ERRORS)
def get_computer_session(session_id: SessionId, caller: Caller, services: Services) -> ComputerSessionView:
    return ComputerSessionView.model_validate(_computer(services).get_session(caller, session_id))


@router.post("/sessions/{session_id}/control", response_model=ComputerSessionView, responses=ERRORS)
def control_computer_session(session_id: SessionId, body: ControlCommand, caller: Caller,
                             services: Services) -> ComputerSessionView:
    """Tiếp quản / trả quyền (PC-2). Khi người điều khiển, agent dừng trước hành động kế và chờ."""
    return ComputerSessionView.model_validate(_computer(services).control(caller, session_id, body.action))


@router.post("/sessions/{session_id}/end", response_model=EndSessionReceipt, responses=ERRORS)
def end_computer_session(session_id: SessionId, caller: Caller, services: Services) -> EndSessionReceipt:
    """Kết thúc phiên (lưu hồ sơ rồi dừng máy); chủ phiên hoặc admin org."""
    return EndSessionReceipt.model_validate(_computer(services).end(caller, session_id))


@router.get("/sessions/{session_id}/actions", response_model=ComputerActionsView, responses=ERRORS)
def list_computer_actions(session_id: SessionId, caller: Caller, services: Services,
                          after_seq: Annotated[int | None, Query(ge=0)] = None,
                          limit: Annotated[int, Query(ge=1, le=200)] = 100) -> ComputerActionsView:
    """Trace của phiên theo thứ tự (Spec 172 §7); `after_seq` để đọc tiếp."""
    return ComputerActionsView.model_validate(_computer(services).actions(caller, session_id, after_seq, limit))


@router.get("/actions/{action_id}/screenshot", responses={**ERRORS, 200: {"content": {"image/jpeg": {}}}})
def get_computer_action_screenshot(action_id: ActionId, caller: Caller, services: Services) -> Response:
    """Ảnh chụp sau bước (ảnh đã che ô mật khẩu ở trình duyệt); không cache ở proxy."""
    content = _computer(services).screenshot(caller, action_id)
    return Response(content=content, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"})


@router.post("/sessions/{session_id}/live-ticket", response_model=LiveTicketView, responses=ERRORS)
def create_computer_live_ticket(session_id: SessionId, caller: Caller, services: Services) -> LiveTicketView:
    """Vé một phút cho websocket live view của phiên của chính mình."""
    return LiveTicketView.model_validate(_computer(services).live_ticket(caller, session_id))


@router.websocket("/sessions/{session_id}/live")
async def computer_live_view(websocket: WebSocket, session_id: str,
                             ticket: Annotated[str, Query(min_length=16, max_length=4096)]) -> None:
    """Khung hình (binary JPEG) + trạng thái (`{"type":"state",...}`) tới người xem; input của người (JSON) về máy khi
    chính người đó đang điều khiển (Spec 171 §2)."""
    await websocket.accept()
    if not _same_site(websocket):
        await websocket.close(code=CLOSE_ORIGIN, reason="origin_not_allowed")
        return
    try:
        services = get_services(websocket)  # type: ignore[arg-type]
        computer = _computer(services)
        principal = await asyncio.to_thread(cookie_principal, websocket)
        grant = await asyncio.to_thread(computer.open_live, session_id, ticket, cookie_principal=principal)
    except (Denied, ApiError):
        await websocket.close(code=CLOSE_TICKET, reason="live_ticket_invalid")
        return
    try:
        with viewer_slot(session_id):
            await _stream(websocket, computer, grant)
    except ViewerLimit:
        await _close(websocket, CLOSE_VIEWERS, "too_many_viewers")


async def _connect(websocket: WebSocket, computer: ComputerServices, grant):
    """(backend, handle, phiên) khi phiên `ready`. Phiên còn `starting` (người mở khung lúc agent vừa gọi máy): báo
    trạng thái "đang khởi động" mỗi giây tới khi sẵn sàng; quá `STARTING_WAIT_SECONDS` thì `ComputerError` như cũ."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + STARTING_WAIT_SECONDS
    while True:
        try:
            return await asyncio.to_thread(computer.live_connect, grant)
        except ComputerError as exc:
            if exc.code != "computer_starting" or loop.time() >= deadline:
                raise
        if websocket.client_state != WebSocketState.CONNECTED:
            return None
        await _send(websocket, {"type": "state", "status": "starting"})
        await asyncio.sleep(1)


async def _stream(websocket: WebSocket, computer: ComputerServices, grant) -> None:
    session_id = grant.session.session_id
    try:
        connected = await _connect(websocket, computer, grant)
        if connected is None:
            return
        backend, handle, info = connected
        if info.kind == "desktop":
            url, headers = backend.frames_endpoint(handle)
            screen = await DesktopScreen.open(url, headers)
        else:
            url, headers = backend.cdp_endpoint(handle)
            screen = await BrowserScreen.open(url, headers, info.viewport, info.active_target_id)
    except ComputerError as exc:
        if exc.code == "computer_starting":  # khởi động quá lâu: người xem nối lại theo nhịp lùi
            await _close(websocket, CLOSE_UNAVAILABLE, "computer_starting")
        else:
            await _close(websocket, CLOSE_GONE, "computer_session_lost")
        return
    except (LiveUnavailable, BackendUnavailable) as exc:
        log.info("live: không nối được máy của phiên %s: %s", session_id, exc)
        await _close(websocket, CLOSE_UNAVAILABLE, "computer_unavailable")
        return

    async def poll() -> dict[str, Any] | None:
        return await asyncio.to_thread(computer.live_state, grant)

    def may_control(state: dict[str, Any]) -> bool:
        return state.get("controller") == "user" and state.get("controller_principal_id") == grant.principal_id

    await serve(websocket, screen, poll=poll, may_control=may_control, viewport=info.viewport)
    # Màn hình hoặc phiên vừa mất: báo trạng thái cuối để người xem biết nên nối lại (phiên còn sống) hay dừng.
    final = await poll()
    if final is not None and final.get("status") in ("starting", "ready"):
        await _close(websocket, CLOSE_UNAVAILABLE, "computer_screen_lost")
        return
    await _send(websocket, {"type": "state", "status": (final or {}).get("status") or "ended"})
    await _close(websocket, CLOSE_GONE, "computer_session_ended")


def _same_site(websocket: WebSocket) -> bool:
    """Không có `Origin` (client không phải trình duyệt) thì vé là đủ; có thì host của origin phải là host của request
    (qua proxy: `X-Forwarded-Host`)."""
    origin = websocket.headers.get("origin")
    if not origin:
        return True
    hosts = {websocket.headers.get("host", "")}
    hosts.update(h.strip() for h in websocket.headers.get("x-forwarded-host", "").split(",") if h.strip())
    return urlsplit(origin).netloc.lower() in {h.lower() for h in hosts if h}


async def _send(websocket: WebSocket, message: dict[str, Any]) -> None:
    if websocket.application_state == WebSocketState.CONNECTED and websocket.client_state == WebSocketState.CONNECTED:
        try:
            await websocket.send_text(json.dumps(message))
        except (RuntimeError, WebSocketDisconnect):
            pass


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    if websocket.application_state == WebSocketState.CONNECTED and websocket.client_state == WebSocketState.CONNECTED:
        try:
            await websocket.close(code=code, reason=reason)
        except (RuntimeError, WebSocketDisconnect):  # người xem vừa ngắt
            pass


@router.post("/sessions/{session_id}/sign-in/fields", response_model=SignInFieldsView, responses=ERRORS)
def read_computer_sign_in_fields(session_id: SessionId, caller: Caller, services: Services) -> SignInFieldsView:
    """Ô đăng nhập trên trang đang mở khi agent đang xin đăng nhập (PC-4, CV-11): nhãn + loại, không giá trị."""
    return SignInFieldsView.model_validate(_computer(services).sign_in_fields(caller, session_id))


@router.post("/sessions/{session_id}/sign-in", response_model=SignInReceipt, responses=ERRORS)
def submit_computer_sign_in(session_id: SessionId, body: SignInCommand, caller: Caller,
                            services: Services) -> SignInReceipt:
    """Gõ giá trị người nhập vào từng ô, ngoài model: không log, không trace, không ảnh; `save` mã hoá để dùng lại."""
    return SignInReceipt.model_validate(_computer(services).sign_in(
        caller, session_id, dict(body.values), submit=body.submit, save=body.save, origin=body.origin))


@router.post("/sessions/{session_id}/sign-in/saved", response_model=SignInReceipt, responses=ERRORS)
def use_computer_saved_login(session_id: SessionId, body: SavedSignInCommand, caller: Caller,
                             services: Services) -> SignInReceipt:
    """Điền mật khẩu đã lưu mà người vừa chọn (cùng agent, cùng origin với trang)."""
    return SignInReceipt.model_validate(
        _computer(services).sign_in_saved(caller, session_id, body.login_id, submit=body.submit))


@router.get("/saved-logins", response_model=SavedLoginsView, responses=ERRORS)
def list_computer_saved_logins(caller: Caller, services: Services) -> SavedLoginsView:
    return SavedLoginsView.model_validate(_computer(services).saved_logins(caller))


@router.delete("/saved-logins/{login_id}", response_model=DeletedReceipt, responses=ERRORS)
def delete_computer_saved_login(login_id: LoginIdPath, caller: Caller, services: Services) -> DeletedReceipt:
    return DeletedReceipt.model_validate(_computer(services).delete_saved_login(caller, login_id))


@router.post("/agents/{agent_id}/reset", response_model=ResetReceipt, responses=ERRORS)
def reset_my_agent_computer(agent_id: AgentId, body: ResetCommand, caller: Caller,
                            services: Services) -> ResetReceipt:
    """Đặt lại máy của agent cho chính mình (PC-8): kết thúc phiên, xoá hồ sơ, tuỳ chọn xoá mật khẩu đã lưu."""
    return ResetReceipt.model_validate(_computer(services).reset_mine(caller, agent_id, logins=body.logins))


@router.get("/policy", response_model=NetworkPolicyView, responses=ERRORS)
def get_computer_network_policy(caller: Caller, services: Services) -> NetworkPolicyView:
    """Chính sách mạng của org (AD-7, admin)."""
    return NetworkPolicyView.model_validate(_computer(services).policy(caller))


@router.put("/policy", response_model=NetworkPolicyView, responses=ERRORS)
def put_computer_network_policy(body: NetworkPolicyCommand, caller: Caller, services: Services) -> NetworkPolicyView:
    """Ghi chính sách mạng (áp ngay cho phiên đang sống); `expected_version` lệch → 409 `version_conflict`."""
    data = body.model_dump(exclude={"expected_version"})
    return NetworkPolicyView.model_validate(
        _computer(services).set_policy(caller, data, expected_version=body.expected_version))


@router.post("/admin/reset", response_model=ResetReceipt, responses=ERRORS)
def admin_reset_agent_computer(body: AdminResetCommand, caller: Caller, services: Services) -> ResetReceipt:
    """Admin đặt lại máy của một agent (AD-10): một người hoặc mọi người dùng agent đó."""
    return ResetReceipt.model_validate(
        _computer(services).admin_reset(caller, body.agent_id, body.principal_id, logins=body.logins))
