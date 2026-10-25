"""Route máy tính của chính người dùng `/api/v1/computer/devices`, `/helper`, `/conversations/{id}/device` (Spec 173 §8).

Quyền (qua `PlatformServices.authorize`, có audit):
- **Chủ máy**: `identity.read` (xem) / `identity.link` (ghép, đổi tên, ngắt, site, chọn máy cho hội thoại) trên principal
  của chính mình (owner rule S2). Máy của người khác → 404 (che sự tồn tại).
- **Admin org**: `connector.manage` — danh sách máy của org và ngắt máy (không đổi site hay chọn máy thay người dùng).
- **Chọn máy cho hội thoại**: thêm kiểm đọc hội thoại như route hội thoại khác (thành viên + `conversation.read`).
- **Ghép** (`pair`, công khai): mã ghép là bằng chứng; sai mã tối đa `PAIR_FAILURES` lần mỗi IP trong
  `PAIR_WINDOW_SECONDS` (429), không audit (chưa biết org).
"""

import threading
import time
from collections import defaultdict, deque
from typing import Any, Literal

from sqlalchemy import select

from api.errors import ApiError
from computer.devices import ComputerDevices, DeviceError, DeviceInfo
from computer.netpolicy import PolicyError
from governance.auth.actions import Action, ResourceType
from persistence.schema import principals
from runtime_config import ConfigurationError
from task_services.platform import Denied, NotFound

PAIR_FAILURES = 10
PAIR_WINDOW_SECONDS = 600
_FAILURES: dict[str, deque[float]] = defaultdict(deque)
_FAILURES_LOCK = threading.Lock()


def _not_found() -> ApiError:
    return ApiError(404, "computer_device_not_found", "Không có máy này.")


def _device_error(exc: DeviceError) -> ApiError:
    status = {"pairing_invalid": 400, "device_limit": 409, "device_site_limit": 409}.get(exc.code, 409)
    return ApiError(status, exc.code, exc.message, retryable=False)


def max_devices_per_person() -> int:
    import os
    raw = os.environ.get("CAI_COMPUTER_MAX_DEVICES_PER_PERSON", "").strip()
    if not raw:
        return 5
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError("CAI_COMPUTER_MAX_DEVICES_PER_PERSON phải là số nguyên") from None
    if not 1 <= value <= 50:
        raise ConfigurationError("CAI_COMPUTER_MAX_DEVICES_PER_PERSON phải trong khoảng 1–50")
    return value


def _rate_limited(key: str, now: float) -> bool:
    with _FAILURES_LOCK:
        window = _FAILURES[key]
        while window and window[0] < now - PAIR_WINDOW_SECONDS:
            window.popleft()
        return len(window) >= PAIR_FAILURES


def _record_failure(key: str, now: float) -> None:
    with _FAILURES_LOCK:
        _FAILURES[key].append(now)
        if len(_FAILURES) > 10000:  # chặn bộ nhớ khi bị quét từ nhiều IP
            for stale in [k for k, v in _FAILURES.items() if not v or v[-1] < now - PAIR_WINDOW_SECONDS]:
                _FAILURES.pop(stale, None)


def device_view(info: DeviceInfo) -> dict[str, Any]:
    return info.to_json()


class ComputerDeviceServices:
    def __init__(self, services: Any, devices: ComputerDevices | None = None) -> None:
        self.services = services
        self._devices = devices

    @property
    def devices(self) -> ComputerDevices:
        if self._devices is None:
            self._devices = ComputerDevices(self.services.engine, max_devices_per_person=max_devices_per_person())
        return self._devices

    # --- quyền ---

    def _self(self, caller: str, action: Action, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.IDENTITY, context.initiator_user_id,
                                payload_digest=digest)
        return context

    def _admin(self, caller: str, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=digest)
        return context

    def _owned(self, caller: str, device_id: str, action: Action, digest: str) -> tuple[Any, DeviceInfo]:
        context = self._self(caller, action, digest)
        info = self.devices.get(context.org_id, device_id)
        if info is None or info.principal_id != context.initiator_user_id or info.status != "active":
            raise _not_found()
        return context, info

    # --- máy ---

    def authorize_download(self, caller: str) -> None:
        self._self(caller, Action.IDENTITY_READ, "computer.helper.download")

    def list(self, caller: str, scope: Literal["mine", "org"]) -> dict[str, Any]:
        if scope == "org":
            context = self._admin(caller, "computer.devices.list:org")
            items = self.devices.devices(context.org_id)
        else:
            context = self._self(caller, Action.IDENTITY_READ, "computer.devices.list")
            items = self.devices.devices(context.org_id, principal_id=context.initiator_user_id)
        return {"items": [device_view(item) for item in items]}

    def create_pairing(self, caller: str) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_LINK, "computer.devices.pair")
        try:
            code, expires = self.devices.create_pairing(context.org_id, context.initiator_user_id)
        except DeviceError as exc:
            raise _device_error(exc) from None
        return {"code": code, "expires_at": expires.isoformat()}

    def rename(self, caller: str, device_id: str, name: str) -> dict[str, Any]:
        context, _info = self._owned(caller, device_id, Action.IDENTITY_LINK, f"computer.devices.rename:{device_id}")
        info = self.devices.rename(context.org_id, device_id, name, actor_id=context.initiator_user_id)
        if info is None:
            raise _not_found()
        return device_view(info)

    def revoke(self, caller: str, device_id: str) -> dict[str, Any]:
        """Chủ máy ngắt máy của mình; admin org ngắt máy bất kỳ trong org."""
        context = self.services.viewer(caller)
        info = self.devices.get(context.org_id, device_id)
        if info is None:
            raise _not_found()
        digest = f"computer.devices.revoke:{device_id}"
        if info.principal_id == context.initiator_user_id:
            self.services.authorize(context, Action.IDENTITY_LINK, ResourceType.IDENTITY, context.initiator_user_id,
                                    payload_digest=digest)
        else:
            try:
                self._admin(caller, digest)
            except Denied:
                raise _not_found() from None
        changed = self.devices.revoke(context.org_id, device_id, actor_id=context.initiator_user_id)
        kick_device(device_id)
        return {"device_id": device_id, "revoked": changed}

    # --- site được phép ---

    def sites(self, caller: str, device_id: str) -> dict[str, Any]:
        context, _info = self._owned(caller, device_id, Action.IDENTITY_READ, f"computer.devices.sites:{device_id}")
        return {"items": self.devices.sites(context.org_id, device_id)}

    def add_site(self, caller: str, device_id: str, site: str) -> dict[str, Any]:
        context, _info = self._owned(caller, device_id, Action.IDENTITY_LINK, f"computer.devices.site_add:{device_id}")
        try:
            added = self.devices.add_site(context.org_id, device_id, site, actor_id=context.initiator_user_id)
        except PolicyError as exc:
            raise ApiError(422, "invalid_site", str(exc)) from None
        except DeviceError as exc:
            raise _device_error(exc) from None
        return {"site": added, "items": self.devices.sites(context.org_id, device_id)}

    def remove_site(self, caller: str, device_id: str, site: str) -> dict[str, Any]:
        context, _info = self._owned(caller, device_id, Action.IDENTITY_LINK,
                                     f"computer.devices.site_remove:{device_id}")
        removed = self.devices.remove_site(context.org_id, device_id, site, actor_id=context.initiator_user_id)
        return {"site": site, "removed": removed, "items": self.devices.sites(context.org_id, device_id)}

    # --- máy cho hội thoại ---

    def _conversation(self, caller: str, conversation_id: str, action: Action, digest: str):
        context = self._self(caller, action, digest)
        try:
            self.services._read_conversation(context, caller, conversation_id)
        except NotFound:
            raise ApiError(404, "conversation_not_found", "Không có hội thoại này.") from None
        return context

    def conversation_device(self, caller: str, conversation_id: str) -> dict[str, Any]:
        context = self._conversation(caller, conversation_id, Action.IDENTITY_READ,
                                     f"computer.devices.conversation:{conversation_id}")
        info = self.devices.conversation_device(context.org_id, conversation_id, context.initiator_user_id)
        devices = self.devices.devices(context.org_id, principal_id=context.initiator_user_id)
        return {"device": device_view(info) if info else None, "devices": [device_view(item) for item in devices]}

    def select(self, caller: str, conversation_id: str, device_id: str | None) -> dict[str, Any]:
        context = self._conversation(caller, conversation_id, Action.IDENTITY_LINK,
                                     f"computer.devices.select:{conversation_id}:{device_id or 'cloud'}")
        if device_id is not None:
            info = self.devices.get(context.org_id, device_id)
            if info is None or info.principal_id != context.initiator_user_id or info.status != "active":
                raise _not_found()
        self.devices.select_for_conversation(context.org_id, conversation_id, context.initiator_user_id, device_id,
                                             actor_id=context.initiator_user_id)
        return self.conversation_device(caller, conversation_id)

    # --- ghép từ helper (công khai) ---

    def pair(self, code: str, *, name: str | None, platform: str | None, version: str | None,
             client_key: str | None) -> dict[str, Any]:
        key = client_key or "unknown"
        now = time.monotonic()
        if _rate_limited(key, now):
            raise ApiError(429, "pairing_rate_limited", "Nhập sai mã quá nhiều lần; thử lại sau 10 phút.",
                           retryable=True)

        def member_active(conn, org_id: str, principal_id: str) -> bool:
            status = conn.execute(select(principals.c.status).where(
                principals.c.org_id == org_id, principals.c.principal_id == principal_id,
                principals.c.kind == "user")).scalar_one_or_none()
            return status == "active"

        try:
            info, token = self.devices.pair(code, name=name, platform=platform, version=version,
                                            member_active=member_active)
        except DeviceError as exc:
            if exc.code == "pairing_invalid":
                _record_failure(key, now)
            raise _device_error(exc) from None
        return {"device_id": info.device_id, "token": token, "name": info.name}


def kick_device(device_id: str) -> None:
    """Máy vừa bị ngắt: kết nối helper ở process này kiểm trạng thái ngay (process khác đóng ở nhịp kế tiếp)."""
    from computer.relay import hub
    link = hub().link(device_id)
    if link is not None:
        link.nudge()
