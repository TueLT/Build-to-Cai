"""Relay giữa cAI và helper trên máy người dùng (Spec 173 §3, ADR 033).

- **Vé relay** (`relay_ticket` / `open_relay_ticket`): JSON `{s: session_id, e: hết hạn}` mã hoá phong bì purpose
  `computer.relay` của org phiên; chỉ thành phần có khóa chủ của deployment (worker, API) tạo được. Dùng cho lệnh
  `start`/`stop` của backend `device`.
- **Hub** (một mỗi process API): kết nối điều khiển của helper đang nối (`HelperLink`), lệnh `{id, op, ...}` → trả lời
  `{id, result|error}`; luồng nối ngược chờ helper (`open_stream` / `offer_stream`). Phiên trên máy được biết qua `hello`
  và `start` (session id → sha256 token phiên), để luồng `rpc`/`cdp`/`frames` chỉ mở với đúng token.
- **Ghép luồng** (`pipe`): hai websocket ASGI, chữ ↔ chữ, byte ↔ byte; một đầu đóng thì đóng đầu kia.

Hub không chạm DB; route API (`api.computer_devices`) đọc/ghi trạng thái máy.
"""

import asyncio
import base64
import contextlib
import itertools
import json
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from governance import crypto

log = logging.getLogger("cai.computer.relay")

RELAY_PURPOSE = "computer.relay"
RELAY_TICKET_SECONDS = 120
STREAM_WAIT_SECONDS = 15.0
CALL_TIMEOUT = 60.0
CHANNELS = ("rpc", "cdp", "frames")

# Mã đóng websocket (Spec 173 §3).
CLOSE_INVALID = 4401  # token máy sai / máy đã thu hồi (lý do `revoked`)
CLOSE_ORIGIN = 4403  # request từ trang web (có `Origin`)
CLOSE_GONE = 4404  # luồng/phiên không còn
CLOSE_REPLACED = 4409  # máy vừa nối bằng kết nối mới
CLOSE_OFFLINE = 4503  # máy của phiên không nối


class RelayError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def relay_ticket(org_id: str, session_id: str, *, now: float | None = None) -> str:
    payload = {"s": session_id, "e": int(now if now is not None else time.time()) + RELAY_TICKET_SECONDS}
    sealed = crypto.seal_text(org_id, RELAY_PURPOSE, json.dumps(payload, separators=(",", ":")))
    return _b64(json.dumps({"o": org_id, "t": sealed}, separators=(",", ":")).encode())


def open_relay_ticket(ticket: str, session_id: str, *, now: float | None = None) -> str:
    """Org của vé hợp lệ cho `session_id`; sai/hết hạn → `RelayError("ticket_invalid")`."""
    try:
        outer = json.loads(_unb64(ticket))
        org_id = str(outer["o"])
        data = json.loads(crypto.open_text(org_id, RELAY_PURPOSE, outer["t"]))
    except (ValueError, KeyError, TypeError, crypto.CryptoError, crypto.CryptoUnavailable):
        raise RelayError("ticket_invalid", "vé relay không hợp lệ") from None
    if data.get("s") != session_id or int(data.get("e", 0)) < (now if now is not None else time.time()):
        raise RelayError("ticket_invalid", "vé relay không hợp lệ")
    return org_id


def bearer(headers) -> str:
    value = headers.get("authorization", "") or ""
    return value[7:].strip() if value.startswith("Bearer ") else ""


@dataclass
class HelperLink:
    """Kết nối điều khiển của một helper."""

    device_id: str
    org_id: str
    principal_id: str
    websocket: Any
    sessions: dict[str, str] = field(default_factory=dict)  # session_id → sha256 token phiên
    _pending: dict[int, asyncio.Future] = field(default_factory=dict)
    _ids: Any = field(default_factory=lambda: itertools.count(1))
    _send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    wake: asyncio.Event = field(default_factory=asyncio.Event)  # nhịp kiểm trạng thái chạy ngay (máy vừa bị ngắt)
    loop: asyncio.AbstractEventLoop | None = None

    def nudge(self) -> None:
        """Gọi được từ thread khác (route đồng bộ của API)."""
        if self.loop is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.wake.set)

    async def send(self, message: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.websocket.send_text(json.dumps(message, separators=(",", ":")))

    async def call(self, op: str, params: dict[str, Any] | None = None, *, timeout: float = CALL_TIMEOUT) -> Any:
        if self.closed.is_set():
            raise RelayError("device_offline", "máy đã ngắt kết nối")
        call_id = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._pending[call_id] = future
        try:
            await self.send({"id": call_id, "op": op, **(params or {})})
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise RelayError("timeout", f"máy không trả lời lệnh {op}") from None
        except (RuntimeError, OSError):
            raise RelayError("device_offline", "máy đã ngắt kết nối") from None
        finally:
            self._pending.pop(call_id, None)

    def resolve(self, message: dict[str, Any]) -> bool:
        """Trả lời của helper cho một lệnh; False = không phải trả lời."""
        call_id = message.get("id")
        if not isinstance(call_id, int) or call_id not in self._pending:
            return False
        future = self._pending.pop(call_id)
        if future.done():
            return True
        if message.get("error"):
            error = message["error"] if isinstance(message["error"], dict) else {"message": str(message["error"])}
            future.set_exception(RelayError(str(error.get("code") or "helper_error"), str(error.get("message") or "")))
        else:
            future.set_result(message.get("result"))
        return True

    def close(self) -> None:
        self.closed.set()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(RelayError("device_offline", "máy đã ngắt kết nối"))
        self._pending.clear()


@dataclass
class _PendingStream:
    device_id: str
    future: asyncio.Future


class RelayHub:
    def __init__(self) -> None:
        self.links: dict[str, HelperLink] = {}
        self._streams: dict[str, _PendingStream] = {}

    async def attach(self, link: HelperLink) -> None:
        """Kết nối mới của máy thắng; kết nối cũ đóng với 4409."""
        old = self.links.get(link.device_id)
        self.links[link.device_id] = link
        if old is not None and old is not link:
            old.close()
            with contextlib.suppress(Exception):
                await old.websocket.close(code=CLOSE_REPLACED, reason="replaced")

    def detach(self, link: HelperLink) -> None:
        link.close()
        if self.links.get(link.device_id) is link:
            del self.links[link.device_id]
        for stream_id, pending in list(self._streams.items()):
            if pending.device_id == link.device_id and not pending.future.done():
                pending.future.set_exception(RelayError("device_offline", "máy đã ngắt kết nối"))
                self._streams.pop(stream_id, None)

    def link(self, device_id: str) -> HelperLink | None:
        link = self.links.get(device_id)
        return link if link is not None and not link.closed.is_set() else None

    def session_link(self, session_id: str) -> HelperLink | None:
        for link in self.links.values():
            if session_id in link.sessions and not link.closed.is_set():
                return link
        return None

    async def open_stream(self, link: HelperLink, session_id: str, channel: str, authorization: str) -> tuple[Any,
                                                                                                         asyncio.Event]:
        """Nhờ helper nối ngược một luồng tới kênh của phiên; trả (websocket phía helper, sự kiện xong)."""
        stream_id = secrets.token_hex(16)
        future = asyncio.get_running_loop().create_future()
        self._streams[stream_id] = _PendingStream(device_id=link.device_id, future=future)
        try:
            await link.call("open", {"stream_id": stream_id, "session_id": session_id, "channel": channel,
                                     "authorization": authorization}, timeout=STREAM_WAIT_SECONDS)
            return await asyncio.wait_for(future, STREAM_WAIT_SECONDS)
        except TimeoutError:
            raise RelayError("timeout", "máy không mở được luồng") from None
        finally:
            self._streams.pop(stream_id, None)

    def offer_stream(self, stream_id: str, device_id: str, websocket: Any) -> asyncio.Event | None:
        """Helper vừa nối ngược `stream_id`: giao websocket cho consumer đang chờ. None = không có luồng chờ của máy."""
        pending = self._streams.get(stream_id)
        if pending is None or pending.device_id != device_id or pending.future.done():
            return None
        self._streams.pop(stream_id, None)
        done = asyncio.Event()
        pending.future.set_result((websocket, done))
        return done


async def _forward(source: Any, target: Any) -> None:
    while True:
        message = await source.receive()
        kind = message.get("type")
        if kind == "websocket.disconnect":
            return
        if kind != "websocket.receive":
            continue
        if message.get("text") is not None:
            await target.send_text(message["text"])
        elif message.get("bytes") is not None:
            await target.send_bytes(message["bytes"])


async def pipe(left: Any, right: Any) -> None:
    """Chuyển tin hai chiều tới khi một đầu đóng; đóng cả hai."""
    tasks = [asyncio.create_task(_forward(left, right)), asyncio.create_task(_forward(right, left))]
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            with contextlib.suppress(Exception):
                task.result()
    finally:
        for task in tasks:
            task.cancel()
        for side in (left, right):
            with contextlib.suppress(Exception):
                await side.close()


_HUB: RelayHub | None = None


def hub() -> RelayHub:
    global _HUB
    if _HUB is None:
        _HUB = RelayHub()
    return _HUB
