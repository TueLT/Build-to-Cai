"""Route máy tính của chính người dùng (Spec 173 §3, §8; ADR 033).

HTTP: máy đã ghép, mã ghép, site được phép, máy cho hội thoại, tải helper, ghép từ helper. Quyền ở
`task_services.computer_devices`.

Websocket (không qua middleware phạm vi request; mọi route từ chối request có `Origin` — trang web luôn gửi `Origin`):

- `helper/connect`: kết nối điều khiển của helper (`Authorization: Bearer cdt_…`). Đóng 4401 (token sai; lý do `revoked`
  khi máy đã bị ngắt), 4409 (kết nối mới của cùng máy thắng). API báo nhịp `heartbeat` mỗi `HEARTBEAT_SECONDS`: ghi
  `last_seen_at`, gửi `forget_profiles` đang chờ, đóng khi máy bị ngắt.
- `helper/streams/{stream_id}`: luồng helper nối ngược cho một kênh của phiên.
- `relay/{session_id}/control`: lệnh `start`/`stop` của backend `device` (vé `computer.relay`).
- `relay/{session_id}/{rpc|cdp|frames}`: kênh của `sessiond` trên máy người (token phiên, so với hash helper đã báo).
"""

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import os
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from sqlalchemy import select
from starlette.websockets import WebSocketState

from api.client_ip import client_ip, ip_hint
from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.computer_devices import (
    AddDeviceSiteCommand,
    ComputerDevicesView,
    ComputerDeviceView,
    ConversationDeviceView,
    DevicePairingView,
    DeviceRevokedReceipt,
    DeviceSiteReceipt,
    DeviceSitesView,
    HelperPairCommand,
    HelperPairReceipt,
    RenameDeviceCommand,
    SelectConversationDeviceCommand,
)
from computer.devices import ComputerDevices
from computer.helper_bundle import helper_bundle
from computer.relay import (
    CHANNELS,
    CLOSE_GONE,
    CLOSE_INVALID,
    CLOSE_OFFLINE,
    CLOSE_ORIGIN,
    HelperLink,
    RelayError,
    bearer,
    hub,
    open_relay_ticket,
    pipe,
)
from persistence.schema import computer_sessions
from persistence.tenancy import tenant_scope
from task_services.computer_devices import ComputerDeviceServices

log = logging.getLogger("cai.computer.relay")

router = APIRouter(prefix="/api/v1/computer", tags=["computer"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
DeviceIdPath = Annotated[str, Path(pattern=r"^cd_[a-f0-9]{32}$")]
SitePath = Annotated[str, Path(min_length=1, max_length=253)]
ConversationIdPath = Annotated[str, Path(min_length=1, max_length=200)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (400, 401, 403, 404, 409, 422, 429)}

HEARTBEAT_SECONDS = 30
HELLO_SECONDS = 10


def _devices(services: Any) -> ComputerDeviceServices:
    return ComputerDeviceServices(services)


def relay_url() -> str:
    """Địa chỉ nội bộ của instance API này cho worker (Spec 173 §3)."""
    return (os.environ.get("CAI_COMPUTER_RELAY_URL", "").strip() or "http://127.0.0.1:8000").rstrip("/")


# --- HTTP ---


@router.get("/devices", response_model=ComputerDevicesView, responses=ERRORS)
def list_computer_devices(caller: Caller, services: Services,
                          scope: Annotated[Literal["mine", "org"], Query()] = "mine") -> ComputerDevicesView:
    """Máy đã ghép của chính mình (`mine`) hoặc của cả org (`org`, admin)."""
    return ComputerDevicesView.model_validate(_devices(services).list(caller, scope))


@router.post("/devices/pairings", response_model=DevicePairingView, responses=ERRORS)
def create_computer_device_pairing(caller: Caller, services: Services) -> DevicePairingView:
    """Mã ghép một lần (10 phút) cho `cai-helper pair`; mã cũ chưa dùng của mình bị huỷ."""
    return DevicePairingView.model_validate(_devices(services).create_pairing(caller))


@router.patch("/devices/{device_id}", response_model=ComputerDeviceView, responses=ERRORS)
def rename_computer_device(device_id: DeviceIdPath, body: RenameDeviceCommand, caller: Caller,
                           services: Services) -> ComputerDeviceView:
    return ComputerDeviceView.model_validate(_devices(services).rename(caller, device_id, body.name))


@router.delete("/devices/{device_id}", response_model=DeviceRevokedReceipt, responses=ERRORS)
def revoke_computer_device(device_id: DeviceIdPath, caller: Caller, services: Services) -> DeviceRevokedReceipt:
    """Ngắt máy (chủ máy hoặc admin org): helper bị đóng kết nối và xoá hồ sơ trình duyệt local."""
    return DeviceRevokedReceipt.model_validate(_devices(services).revoke(caller, device_id))


@router.get("/devices/{device_id}/sites", response_model=DeviceSitesView, responses=ERRORS)
def list_computer_device_sites(device_id: DeviceIdPath, caller: Caller, services: Services) -> DeviceSitesView:
    return DeviceSitesView.model_validate(_devices(services).sites(caller, device_id))


@router.post("/devices/{device_id}/sites", response_model=DeviceSiteReceipt, responses=ERRORS)
def add_computer_device_site(device_id: DeviceIdPath, body: AddDeviceSiteCommand, caller: Caller,
                             services: Services) -> DeviceSiteReceipt:
    """Luôn cho agent dùng site này trên máy (thẻ duyệt "Luôn cho phép site này")."""
    return DeviceSiteReceipt.model_validate(_devices(services).add_site(caller, device_id, body.site))


@router.delete("/devices/{device_id}/sites/{site}", response_model=DeviceSiteReceipt, responses=ERRORS)
def remove_computer_device_site(device_id: DeviceIdPath, site: SitePath, caller: Caller,
                                services: Services) -> DeviceSiteReceipt:
    return DeviceSiteReceipt.model_validate(_devices(services).remove_site(caller, device_id, site))


@router.get("/conversations/{conversation_id}/device", response_model=ConversationDeviceView, responses=ERRORS)
def get_conversation_computer_device(conversation_id: ConversationIdPath, caller: Caller,
                                     services: Services) -> ConversationDeviceView:
    """Máy agent dùng cho trình duyệt trong hội thoại (None = máy cloud) và các máy của mình để chọn."""
    return ConversationDeviceView.model_validate(_devices(services).conversation_device(caller, conversation_id))


@router.put("/conversations/{conversation_id}/device", response_model=ConversationDeviceView, responses=ERRORS)
def select_conversation_computer_device(conversation_id: ConversationIdPath, body: SelectConversationDeviceCommand,
                                        caller: Caller, services: Services) -> ConversationDeviceView:
    """"Dùng máy của tôi" (`device_id`) / "Dùng máy cloud" (`null`) cho hội thoại; phiên mới của agent theo lựa chọn."""
    return ConversationDeviceView.model_validate(
        _devices(services).select(caller, conversation_id, body.device_id))


@router.get("/helper/download", responses={**ERRORS, 200: {"content": {"application/octet-stream": {}}}})
def download_computer_helper(caller: Caller, services: Services) -> Response:
    """`cai-helper.pyz` (zipapp Python 3.12+) dựng từ chính code của API: helper và `sessiond` của máy cloud."""
    _devices(services).authorize_download(caller)
    return Response(content=helper_bundle(), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="cai-helper.pyz"',
                             "Cache-Control": "private, max-age=3600"})


@router.post("/helper/pair", response_model=HelperPairReceipt, responses=ERRORS)
def pair_computer_helper(body: HelperPairCommand, request: Request, services: Services) -> HelperPairReceipt:
    """Helper đổi mã ghép lấy token máy (công khai; mã là bằng chứng, giới hạn lần sai theo IP)."""
    return HelperPairReceipt.model_validate(_devices(services).pair(
        body.code, name=body.name, platform=body.platform, version=body.version,
        client_key=ip_hint(client_ip(request))))


# --- websocket: helper ---


def _from_browser(websocket: WebSocket) -> bool:
    return bool(websocket.headers.get("origin"))


async def _close(websocket: WebSocket, code: int, reason: str) -> None:
    if websocket.application_state == WebSocketState.CONNECTED and websocket.client_state == WebSocketState.CONNECTED:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close(code=code, reason=reason)


async def _in_org(org_id: str, work, *args, **kwargs):
    def run():
        with tenant_scope(org_id):
            return work(*args, **kwargs)
    return await asyncio.to_thread(run)


@router.websocket("/helper/connect")
async def computer_helper_connect(websocket: WebSocket) -> None:
    await websocket.accept()
    if _from_browser(websocket):
        await _close(websocket, CLOSE_ORIGIN, "origin_not_allowed")
        return
    devices = ComputerDevices(get_services(websocket).engine)  # type: ignore[arg-type]
    device = await asyncio.to_thread(devices.authenticate, bearer(websocket.headers))
    if device is None:
        await _close(websocket, CLOSE_INVALID, "invalid_token")
        return
    if device.status != "active":
        await _close(websocket, CLOSE_INVALID, "revoked")
        return
    try:
        hello = json.loads(await asyncio.wait_for(websocket.receive_text(), HELLO_SECONDS))
    except (TimeoutError, ValueError, WebSocketDisconnect, KeyError):
        await _close(websocket, CLOSE_GONE, "hello_expected")
        return
    if not isinstance(hello, dict) or hello.get("op") != "hello":
        await _close(websocket, CLOSE_GONE, "hello_expected")
        return
    link = HelperLink(device_id=device.device_id, org_id=device.org_id, principal_id=device.principal_id,
                      websocket=websocket, loop=asyncio.get_running_loop())
    for item in hello.get("sessions") or []:
        if isinstance(item, dict) and isinstance(item.get("session_id"), str) \
                and isinstance(item.get("token_sha256"), str):
            link.sessions[item["session_id"]] = item["token_sha256"]
    await hub().attach(link)
    await _in_org(device.org_id, devices.connected, device.org_id, device.device_id, relay_url=relay_url(),
                  platform=str(hello.get("platform") or "")[:40] or None,
                  version=str(hello.get("version") or "")[:40] or None)
    heartbeat = asyncio.create_task(_heartbeat(link, devices))
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict) or link.resolve(message):
                continue
            if message.get("op") == "event" and message.get("event") == "session_ended":
                link.sessions.pop(str(message.get("session_id") or ""), None)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        heartbeat.cancel()
        hub().detach(link)
        if hub().link(device.device_id) is None:
            with contextlib.suppress(Exception):
                await _in_org(device.org_id, devices.disconnected, device.org_id, device.device_id)


async def _heartbeat(link: HelperLink, devices: ComputerDevices) -> None:
    """Ghi `last_seen_at`; gửi hồ sơ chờ xoá; máy bị ngắt → đóng 4401 `revoked` (helper xoá token và hồ sơ)."""
    while not link.closed.is_set():
        try:
            status, forget = await _in_org(link.org_id, devices.heartbeat, link.org_id, link.device_id)
        except Exception:  # DB lỗi tạm thời: thử lại ở nhịp sau
            log.warning("relay: nhịp của máy %s lỗi", link.device_id, exc_info=True)
            status, forget = "active", []
        if status != "active":
            await _close(link.websocket, CLOSE_INVALID, "revoked")
            return
        if forget:
            with contextlib.suppress(RelayError):
                await link.call("forget_profiles", {"profile_ids": forget}, timeout=30)
        link.wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(link.wake.wait(), HEARTBEAT_SECONDS)


@router.websocket("/helper/streams/{stream_id}")
async def computer_helper_stream(websocket: WebSocket, stream_id: str) -> None:
    await websocket.accept()
    if _from_browser(websocket):
        await _close(websocket, CLOSE_ORIGIN, "origin_not_allowed")
        return
    devices = ComputerDevices(get_services(websocket).engine)  # type: ignore[arg-type]
    device = await asyncio.to_thread(devices.authenticate, bearer(websocket.headers))
    if device is None or device.status != "active":
        await _close(websocket, CLOSE_INVALID, "invalid_token")
        return
    done = hub().offer_stream(stream_id, device.device_id, websocket)
    if done is None:
        await _close(websocket, CLOSE_GONE, "stream_not_found")
        return
    await done.wait()  # consumer chuyển tin trên websocket này; handler giữ kết nối tới khi xong


# --- websocket: relay cho worker và API ---


def _session_row(engine: Any, session_id: str, org_id: str):
    with tenant_scope(org_id), engine.connect() as conn:
        return conn.execute(select(computer_sessions.c.device_id, computer_sessions.c.status).where(
            computer_sessions.c.session_id == session_id, computer_sessions.c.org_id == org_id)).first()


@router.websocket("/relay/{session_id}/{channel}")
async def computer_relay(websocket: WebSocket, session_id: str, channel: str) -> None:
    await websocket.accept()
    if _from_browser(websocket):
        await _close(websocket, CLOSE_ORIGIN, "origin_not_allowed")
        return
    if channel == "control":
        await _control(websocket, session_id)
        return
    if channel not in CHANNELS:
        await _close(websocket, CLOSE_GONE, "channel_not_found")
        return
    link = hub().session_link(session_id)
    presented = bearer(websocket.headers)
    expected = link.sessions.get(session_id, "") if link is not None else ""
    if link is None:
        await _close(websocket, CLOSE_OFFLINE, "device_offline")
        return
    if not presented or not hmac.compare_digest(hashlib.sha256(presented.encode()).hexdigest(), expected):
        await _close(websocket, CLOSE_INVALID, "invalid_token")
        return
    try:
        helper_side, done = await hub().open_stream(link, session_id, channel, f"Bearer {presented}")
    except RelayError as exc:
        log.info("relay: không mở được luồng %s của phiên %s: %s", channel, session_id, exc.code)
        await _close(websocket, CLOSE_OFFLINE, exc.code)
        return
    try:
        await pipe(websocket, helper_side)
    finally:
        done.set()


async def _control(websocket: WebSocket, session_id: str) -> None:
    """Một lệnh `start`/`stop` của backend `device` (worker), rồi đóng."""
    try:
        org_id = open_relay_ticket(bearer(websocket.headers), session_id)
    except RelayError:
        await _close(websocket, CLOSE_INVALID, "ticket_invalid")
        return
    row = await asyncio.to_thread(_session_row, get_services(websocket).engine, session_id,  # type: ignore[arg-type]
                                  org_id)
    if row is None or row.device_id is None:
        await _close(websocket, CLOSE_GONE, "session_not_found")
        return
    try:
        command = json.loads(await asyncio.wait_for(websocket.receive_text(), 10))
    except (TimeoutError, ValueError, WebSocketDisconnect):
        await _close(websocket, CLOSE_GONE, "command_expected")
        return
    op = command.get("op") if isinstance(command, dict) else None
    link = hub().link(row.device_id)
    reply: dict[str, Any]
    if link is None:
        reply = {"error": {"code": "device_offline", "message": "máy người dùng không nối"}}
    elif op == "start" and isinstance(command.get("config"), dict):
        config = command["config"]
        try:
            await link.call("start", {"session_id": session_id, "config": config}, timeout=90)
            link.sessions[session_id] = str(config.get("token_sha256") or "")
            reply = {"ok": True}
        except RelayError as exc:
            reply = {"error": {"code": exc.code, "message": exc.message[:300]}}
    elif op == "stop":
        try:
            await link.call("stop", {"session_id": session_id}, timeout=30)
            reply = {"ok": True}
        except RelayError as exc:
            reply = {"error": {"code": exc.code, "message": exc.message[:300]}}
        link.sessions.pop(session_id, None)
    else:
        reply = {"error": {"code": "bad_command", "message": "lệnh không hỗ trợ"}}
    with contextlib.suppress(RuntimeError, WebSocketDisconnect):
        await websocket.send_text(json.dumps(reply))
    await _close(websocket, 1000, "done")
