"""Xem trực tiếp và tiếp quản (Spec 171 §2): khung hình của máy agent tới trình duyệt người dùng, input của người về máy.

- Trình duyệt (`browser`): CDP `Page.startScreencast` trên tab đang dùng (JPEG 60, ack từng khung), theo tab khi agent
  đổi tab; input qua `Input.dispatchMouseEvent` / `dispatchKeyEvent` / `insertText`.
- Desktop: luồng `/frames` của `sessiond` (chụp X khi đổi, ≤ 4 khung/giây); input đi chung websocket đó (xdotool).

Bridge không quyết quyền: endpoint API đã kiểm chủ phiên; mỗi sự kiện input còn được kiểm "người này đang điều khiển"
theo trạng thái phiên mới nhất (`may_control`). Khung hình và sự kiện của người không được lưu hay gửi model.
"""

import asyncio
import base64
import contextlib
import json
import logging
import threading
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from computer.cdp import AsyncCDP, CDPError

log = logging.getLogger(__name__)

MAX_VIEWERS = 3
STATE_INTERVAL = 1.0
SCREENCAST_QUALITY = 60
# Screencast chỉ gửi khung khi trang vẽ lại: trang tĩnh/trống (about:blank, trang bị chặn) có thể không có khung nào.
# Chờ chừng này sau khi bắt đầu theo một tab, không có khung thì gửi một ảnh chụp để người xem không kẹt ở "đang kết nối".
FIRST_FRAME_WAIT_SECONDS = 1.0
MAX_TEXT = 2000
_BUTTONS = {"left": 1, "right": 2, "middle": 4}
_KEY_CODES = {"Enter": 13, "Backspace": 8, "Tab": 9, "Escape": 27, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39,
              "ArrowDown": 40, "Delete": 46, "Home": 36, "End": 35, "PageUp": 33, "PageDown": 34, "Insert": 45,
              " ": 32, "Shift": 16, "Control": 17, "Alt": 18, "Meta": 91, "CapsLock": 20,
              **{f"F{n}": 111 + n for n in range(1, 13)}}

_viewers: dict[str, int] = {}
_viewers_lock = threading.Lock()


class ViewerLimit(Exception):
    pass


class LiveUnavailable(Exception):
    pass


@contextlib.contextmanager
def viewer_slot(session_id: str, limit: int = MAX_VIEWERS):
    """Tối đa `limit` người xem mỗi phiên trên một process API."""
    with _viewers_lock:
        if _viewers.get(session_id, 0) >= limit:
            raise ViewerLimit
        _viewers[session_id] = _viewers.get(session_id, 0) + 1
    try:
        yield
    finally:
        with _viewers_lock:
            left = _viewers.get(session_id, 1) - 1
            if left > 0:
                _viewers[session_id] = left
            else:
                _viewers.pop(session_id, None)


def _number(value: Any, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(min(max(value, low), high))


def parse_input(raw: str, viewport: tuple[int, int]) -> dict[str, Any] | None:
    """Sự kiện input của người (JSON từ live view), đã kiểm hình dạng và kẹp toạ độ; sai → None."""
    if len(raw) > 8192:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    kind = data.get("type")
    mods = {name: bool(data.get(name)) for name in ("ctrl", "alt", "shift", "meta")}
    if kind == "mouse":
        action = data.get("action")
        if action not in ("move", "down", "up", "wheel"):
            return None
        x = _number(data.get("x"), 0, viewport[0] - 1)
        y = _number(data.get("y"), 0, viewport[1] - 1)
        if x is None or y is None:
            return None
        button = data.get("button", "left")
        if button not in _BUTTONS:
            return None
        clicks = int(_number(data.get("clicks", 1), 1, 3) or 1)
        dx = _number(data.get("dx", 0), -5000, 5000) or 0.0
        dy = _number(data.get("dy", 0), -5000, 5000) or 0.0
        return {"type": "mouse", "action": action, "x": int(x), "y": int(y), "button": button, "clicks": clicks,
                "dx": dx, "dy": dy, **mods}
    if kind == "key":
        action = data.get("action")
        key = data.get("key")
        code = data.get("code", "")
        if action not in ("down", "up") or not isinstance(key, str) or not 0 < len(key) <= 32:
            return None
        if not isinstance(code, str) or len(code) > 32:
            return None
        return {"type": "key", "action": action, "key": key, "code": code, **mods}
    if kind == "text":
        text = data.get("text")
        if not isinstance(text, str) or not text or len(text) > MAX_TEXT:
            return None
        return {"type": "text", "text": text}
    return None


def _modifiers(event: dict[str, Any]) -> int:
    return (1 if event.get("alt") else 0) | (2 if event.get("ctrl") else 0) | (4 if event.get("meta") else 0) | \
        (8 if event.get("shift") else 0)


class Screen(Protocol):
    async def next_frame(self) -> bytes | None: ...

    async def follow(self, target_id: str | None) -> None: ...

    async def page(self) -> tuple[str, str] | None:
        """(url, tiêu đề) của trang đang hiện, đọc thẳng từ máy; None khi không biết (desktop)."""

    async def send_input(self, event: dict[str, Any]) -> None: ...

    async def close(self) -> None: ...


class BrowserScreen:
    """Screencast CDP của tab đang dùng."""

    def __init__(self, cdp: AsyncCDP, viewport: tuple[int, int]) -> None:
        self._cdp = cdp
        self._viewport = viewport
        self._target: str | None = None
        self._sid: str | None = None
        self._needs_frame = False

    @classmethod
    async def open(cls, url: str, headers: dict[str, str], viewport: tuple[int, int],
                   target_id: str | None) -> "BrowserScreen":
        try:
            cdp = await AsyncCDP.open(url, headers)
        except CDPError as exc:
            raise LiveUnavailable(str(exc)) from None
        screen = cls(cdp, viewport)
        await screen.follow(target_id)
        return screen

    async def _pick(self, target_id: str | None) -> str | None:
        targets = (await self._cdp.call("Target.getTargets")).get("targetInfos", [])
        pages = [t["targetId"] for t in targets if t.get("type") == "page"]
        if target_id in pages:
            return target_id
        return pages[-1] if pages else None

    async def follow(self, target_id: str | None) -> None:
        wanted = await self._pick(target_id)
        if wanted is None or wanted == self._target:
            return
        if self._sid is not None:
            with contextlib.suppress(CDPError):
                await self._cdp.call("Page.stopScreencast", session_id=self._sid, timeout=5)
            with contextlib.suppress(CDPError):
                await self._cdp.call("Target.detachFromTarget", {"sessionId": self._sid}, timeout=5)
        attached = await self._cdp.call("Target.attachToTarget", {"targetId": wanted, "flatten": True})
        self._sid, self._target = attached["sessionId"], wanted
        width, height = self._viewport
        await self._cdp.call("Page.enable", session_id=self._sid)
        await self._cdp.call("Page.startScreencast", {"format": "jpeg", "quality": SCREENCAST_QUALITY,
                                                      "maxWidth": width, "maxHeight": height, "everyNthFrame": 1},
                             session_id=self._sid)
        self._needs_frame = True

    async def _still(self) -> bytes | None:
        if self._sid is None:
            return None
        try:
            shot = await self._cdp.call("Page.captureScreenshot", {"format": "jpeg", "quality": SCREENCAST_QUALITY},
                                        session_id=self._sid, timeout=5)
            return base64.b64decode(shot.get("data") or "") or None
        except (CDPError, ValueError):
            return None

    async def page(self) -> tuple[str, str] | None:
        if self._target is None:
            return None
        try:
            info = (await self._cdp.call("Target.getTargetInfo", {"targetId": self._target}, timeout=5)
                    ).get("targetInfo") or {}
        except CDPError:
            return None
        return str(info.get("url") or ""), str(info.get("title") or "")

    async def next_frame(self) -> bytes | None:
        while True:
            if self._needs_frame:
                try:
                    message = await asyncio.wait_for(self._cdp.events.get(), FIRST_FRAME_WAIT_SECONDS)
                except TimeoutError:
                    self._needs_frame = False
                    still = await self._still()
                    if still:
                        return still
                    continue
            else:
                message = await self._cdp.events.get()
            method = message.get("method")
            if method == "cai.disconnected":
                return None
            if method == "Page.screencastFrame" and message.get("sessionId") == self._sid:
                self._needs_frame = False
                params = message.get("params") or {}
                with contextlib.suppress(CDPError):
                    await self._cdp.call("Page.screencastFrameAck", {"sessionId": params.get("sessionId")},
                                         session_id=self._sid, timeout=5)
                try:
                    return base64.b64decode(params.get("data") or "")
                except ValueError:
                    continue
            if method == "Target.detachedFromTarget" and (message.get("params") or {}).get("sessionId") == self._sid:
                self._sid = self._target = None
                await self.follow(None)

    async def send_input(self, event: dict[str, Any]) -> None:
        if self._sid is None:
            return
        sid = self._sid
        if event["type"] == "text":
            await self._cdp.call("Input.insertText", {"text": event["text"]}, session_id=sid)
            return
        modifiers = _modifiers(event)
        if event["type"] == "mouse":
            kind = {"move": "mouseMoved", "down": "mousePressed", "up": "mouseReleased", "wheel": "mouseWheel"}
            params: dict[str, Any] = {"type": kind[event["action"]], "x": event["x"], "y": event["y"],
                                      "modifiers": modifiers}
            if event["action"] in ("down", "up"):
                params.update(button=event["button"], clickCount=event["clicks"],
                              buttons=_BUTTONS[event["button"]] if event["action"] == "down" else 0)
            if event["action"] == "wheel":
                params.update(deltaX=event["dx"], deltaY=event["dy"])
            await self._cdp.call("Input.dispatchMouseEvent", params, session_id=sid)
            return
        key, code = event["key"], event["code"]
        vk = _KEY_CODES.get(key) or (ord(key.upper()) if len(key) == 1 else 0)
        params = {"type": "rawKeyDown" if event["action"] == "down" else "keyUp", "key": key, "code": code,
                  "windowsVirtualKeyCode": vk, "modifiers": modifiers}
        await self._cdp.call("Input.dispatchKeyEvent", params, session_id=sid)
        if event["action"] == "down" and key == "Enter" and not modifiers & 0b0111:
            # Enter có ký tự: Chromium cần sự kiện `char` để gửi form như người gõ. Tab chuyển ô ngay ở `rawKeyDown`
            # (thêm `char` "\t" là chuyển hai ô).
            await self._cdp.call("Input.dispatchKeyEvent", {"type": "char", "text": "\r", "key": key, "code": code,
                                                            "modifiers": modifiers}, session_id=sid)

    async def close(self) -> None:
        if self._sid is not None:
            with contextlib.suppress(CDPError):
                await self._cdp.call("Page.stopScreencast", session_id=self._sid, timeout=5)
        await self._cdp.close()


class DesktopScreen:
    """Luồng khung hình `/frames` của `sessiond`; input gửi cùng websocket."""

    def __init__(self, ws) -> None:
        self._ws = ws

    @classmethod
    async def open(cls, url: str, headers: dict[str, str]) -> "DesktopScreen":
        try:
            ws = await ws_connect(url, additional_headers=headers, proxy=None, max_size=16 * 1024 * 1024,
                                  open_timeout=10, compression=None)
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as exc:
            raise LiveUnavailable(type(exc).__name__) from None
        return cls(ws)

    async def follow(self, target_id: str | None) -> None:
        return None

    async def page(self) -> tuple[str, str] | None:
        return None

    async def next_frame(self) -> bytes | None:
        while True:
            try:
                message = await self._ws.recv()
            except ConnectionClosed:
                return None
            if isinstance(message, bytes):
                return message

    async def send_input(self, event: dict[str, Any]) -> None:
        payload = dict(event)
        if payload["type"] == "key":
            payload["super"] = payload.pop("meta", False)
        try:
            await self._ws.send(json.dumps(payload))
        except ConnectionClosed:
            pass

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._ws.close()


async def serve(websocket, screen: Screen, *, poll: Callable[[], Awaitable[dict[str, Any] | None]],
                may_control: Callable[[dict[str, Any]], bool], viewport: tuple[int, int]) -> None:
    """Ba vòng song song tới khi một bên đóng: khung hình → người xem; trạng thái phiên (mỗi giây) → người xem;
    input của người → máy, chỉ khi `may_control(trạng thái mới nhất)`."""
    state: dict[str, Any] = await poll() or {}

    async def frames() -> None:
        while True:
            frame = await screen.next_frame()
            if frame is None:
                return
            await websocket.send_bytes(frame)

    async def status() -> None:
        nonlocal state
        sent: dict[str, Any] | None = None
        while True:
            current = await poll()
            if current is None:
                await websocket.send_text(json.dumps({"type": "state", "status": "ended"}))
                return
            state = current
            view = {key: current.get(key) for key in ("status", "controller", "url", "title", "waiting_for_user")}
            # Trang đang hiện đọc từ máy: người tiếp quản tự mở trang khác thì tiêu đề live view theo kịp (cột của phiên
            # chỉ đổi khi agent làm một bước).
            shown = await screen.page() if current.get("status") == "ready" else None
            if shown and shown[0].startswith(("http://", "https://")):
                view["url"], view["title"] = shown
            if view != sent:
                await websocket.send_text(json.dumps({"type": "state", **view}))
                sent = view
            if current.get("status") not in ("starting", "ready"):
                return
            await screen.follow(current.get("active_target_id"))
            await asyncio.sleep(STATE_INTERVAL)

    async def inputs() -> None:
        nonlocal state
        warned = False
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            raw = message.get("text")
            if raw is None:
                continue
            event = parse_input(raw, viewport)
            if event is None:
                continue
            if not may_control(state):
                # Trạng thái đọc mỗi giây: người vừa bấm Tiếp quản rồi gõ ngay thì đọc lại một lần trước khi từ chối.
                state = await poll() or state
            if not may_control(state):
                if not warned:
                    await websocket.send_text(json.dumps({"type": "error", "code": "not_in_control"}))
                    warned = True
                continue
            warned = False
            try:
                await screen.send_input(event)
            except CDPError as exc:
                log.info("live: input không gửi được: %s", type(exc).__name__)

    tasks = [asyncio.create_task(job()) for job in (frames, status, inputs)]
    try:
        done, _pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, (ConnectionClosed, RuntimeError)):
                log.info("live: vòng kết thúc vì %s", type(exc).__name__)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await screen.close()
