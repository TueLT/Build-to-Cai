"""Backend `device`: phiên trình duyệt trên máy của chính người dùng, qua relay của API (Spec 173 §4, ADR 033).

- `start`: sinh token phiên, gửi lệnh `start` qua kênh `control` của relay (vé `computer.relay`), helper chạy `sessiond`
  local; rồi RPC `start` qua relay như backend local. `endpoint` = `<relay_url>/api/v1/computer/relay/<session_id>`, nên
  `SessiondClient`, CDP và `/frames` đi qua relay mà driver không đổi gì.
- Hồ sơ trình duyệt ở lại máy người: `snapshot_profile` không trả gì, `delete_profile` không làm gì (đặt lại máy gửi
  `forget_profiles` qua `ComputerDevices`).
"""

import contextlib
import hashlib
import json
import logging
import secrets

from websockets.exceptions import (
    ConnectionClosed,
    InvalidHandshake,
    InvalidStatus,
    InvalidURI,
)
from websockets.sync.client import connect

from computer.backends import (
    BackendUnavailable,
    ComputerBackend,
    Handle,
    ProfileSnapshot,
    StartRequest,
)
from computer.client import SessiondClient, SessiondError
from computer.relay import relay_ticket

log = logging.getLogger(__name__)

START_TIMEOUT = 90.0
RELAY_PATH = "/api/v1/computer/relay"
# Tin qua relay tối đa 16 MiB (uvicorn): file tải xuống trên máy người tối đa 10 MB (base64 ~13,4 MB).
MAX_TRANSFER_BYTES = 10 * 1024 * 1024


def relay_endpoint(relay_url: str, session_id: str) -> str:
    return relay_url.rstrip("/") + f"{RELAY_PATH}/{session_id}"


def _ws(url: str) -> str:
    if url.startswith("https://"):
        return "wss://" + url[len("https://"):]
    if url.startswith("http://"):
        return "ws://" + url[len("http://"):]
    return url


class DeviceBackend(ComputerBackend):
    name = "device"
    kinds = frozenset({"browser"})

    def _control(self, endpoint: str, org_id: str, session_id: str, message: dict, *, timeout: float) -> dict:
        headers = {"Authorization": f"Bearer {relay_ticket(org_id, session_id)}"}
        try:
            with connect(_ws(endpoint) + "/control", additional_headers=headers, proxy=None, open_timeout=10,
                         max_size=1024 * 1024, compression=None) as ws:
                ws.send(json.dumps(message))
                reply = json.loads(ws.recv(timeout=timeout))
        except InvalidStatus as exc:
            raise BackendUnavailable(f"relay từ chối ({exc.response.status_code})") from None
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError, ConnectionClosed, ValueError) as exc:
            raise BackendUnavailable(f"không nối được relay: {type(exc).__name__}") from None
        if not isinstance(reply, dict):
            raise BackendUnavailable("relay trả lời không hợp lệ")
        if reply.get("error"):
            error = reply["error"] if isinstance(reply["error"], dict) else {}
            code = str(error.get("code") or "helper_error")
            raise BackendUnavailable(code if code == "device_offline" else f"máy người dùng lỗi: {code}")
        return reply

    def start(self, request: StartRequest) -> Handle:
        if request.device is None:
            raise BackendUnavailable("phiên không có máy người dùng")
        device_id, relay_url = request.device
        endpoint = relay_endpoint(relay_url, request.session_id)
        token = secrets.token_urlsafe(32)
        config = {"kind": request.kind, "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                  "viewport": list(request.viewport), "rules": request.rules.to_json(),
                  "max_seconds": request.max_seconds,
                  "max_download_bytes": min(request.max_download_bytes, MAX_TRANSFER_BYTES),
                  "max_downloads": request.max_downloads, "profile_id": request.device_profile_id}
        self._control(endpoint, request.org_id, request.session_id, {"op": "start", "config": config},
                      timeout=START_TIMEOUT)
        handle = Handle(session_id=request.session_id, backend=self.name, kind=request.kind, external_id=device_id,
                        endpoint=endpoint, token=token, org_id=request.org_id)
        try:
            with SessiondClient(endpoint, token) as client:
                client.call("start", {}, timeout=START_TIMEOUT)
        except SessiondError as exc:
            log.warning("computer: phiên %s trên máy %s không khởi động được: %s", request.session_id, device_id,
                        exc.code)
            self.stop(handle)
            raise BackendUnavailable(f"máy người dùng không khởi động được trình duyệt: {exc.code}") from None
        return handle

    def stop(self, handle: Handle) -> None:
        with contextlib.suppress(SessiondError):  # đóng trình duyệt êm (hồ sơ ghi xong) trước khi helper dừng process
            with SessiondClient(handle.endpoint, handle.token, open_timeout=3) as client:
                client.call("shutdown", timeout=5)
        try:
            self._control(handle.endpoint, handle.org_id, handle.session_id, {"op": "stop"}, timeout=20)
        except BackendUnavailable as exc:
            log.info("computer: không dừng được phiên %s trên máy người dùng: %s", handle.session_id, exc)

    def alive(self, handle: Handle) -> bool:
        try:
            with SessiondClient(handle.endpoint, handle.token, open_timeout=5) as client:
                health = client.call("health", timeout=5)
        except SessiondError:
            return False
        return bool(health.get("browser_running"))

    def snapshot_profile(self, handle: Handle, *, close: bool) -> ProfileSnapshot:
        return ProfileSnapshot()

    def cdp_endpoint(self, handle: Handle) -> tuple[str, dict[str, str]]:
        return _ws(handle.endpoint) + "/cdp", {"Authorization": f"Bearer {handle.token}"}
