"""Daemon của một phiên máy tính agent (Spec 170 §3, ADR 032 §2).

Một process cho mỗi phiên, chạy ngoài sandbox, sở hữu:

- Chromium (trong sandbox) nối qua `--remote-debugging-pipe`: không mở cổng debug nào. `CdpMux` chia một pipe cho
  nhiều client websocket (`/cdp`): đổi `id` của từng client, sự kiện có `sessionId` chỉ về client đã attach phiên đó.
- Bộ quan sát nội bộ: tab, hộp thoại JS (alert/beforeunload tự đồng ý; confirm/prompt chờ agent hoặc người), tải xuống
  (`Browser.setDownloadBehavior`, giới hạn cỡ và số file — Spec 172 §6).
- Loại `desktop`: Xvfb (`-nolisten tcp -nolisten local`, Xauthority riêng), openbox và ứng dụng trong sandbox, thao tác
  màn hình bằng xdotool, ảnh chụp bằng ImageMagick, luồng khung hình `/frames` cho live view.
- Proxy egress của phiên (`computer.egress`).
- API websocket có bearer token: `/rpc` (JSON-RPC), `/cdp` (relay CDP), `/frames` (desktop); `/health` không cần token.

Worker giữ khóa mã hoá: hồ sơ vào/ra `sessiond` dưới dạng tar.gz thô qua RPC `start` / `export_profile`; `sessiond` không
bao giờ thấy khóa hay DB.

Chạy: `python -m computer.sessiond --config-file <json>` (backend local; file bị xoá ngay sau khi đọc vì chứa token)
hoặc `python -m computer.sessiond --from-env` (container ECS: `CAI_SESSIOND_TOKEN_SHA256`, `CAI_SESSIOND_KIND`,
`CAI_SESSIOND_RULES`, `CAI_SESSIOND_MAX_SECONDS`…).
"""

import argparse
import asyncio
import base64
import contextlib
import hashlib
import hmac
import io
import itertools
import json
import logging
import os
import re
import secrets
import shutil
import signal
import tarfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from computer import sandbox as sb
from computer.egress import EgressProxy
from computer.netpolicy import NetworkRules, PolicyError
from computer.xkeys import KeyBinder

log = logging.getLogger("computer.sessiond")

PROTOCOL_VERSION = 1
RPC_MAX_BYTES = 160 * 1024 * 1024
CDP_MAX_BYTES = 64 * 1024 * 1024
SHUTDOWN_GRACE_SECONDS = 300
FRAME_INTERVAL = 0.25
CALL_TIMEOUT = 20.0
# Lời gọi CDP đầu tiên sau khi mở Chromium: máy vừa khởi động (đĩa chưa cache) có thể mất lâu hơn CALL_TIMEOUT.
LAUNCH_TIMEOUT = 60.0
PROFILE_DIR = "profile"
DOWNLOADS_DIR = "Downloads"
DOCUMENTS_DIR = "Documents"
# Bỏ khỏi hồ sơ lưu: cache và dữ liệu tạm, không cần để giữ đăng nhập.
PROFILE_EXCLUDES = ("Cache", "Code Cache", "GPUCache", "GrShaderCache", "GraphiteDawnCache", "ShaderCache",
                    "Crash Reports", "Crashpad", "component_crx_cache", "Service Worker/CacheStorage",
                    "Service Worker/ScriptCache", "optimization_guide_model_store", "Safe Browsing",
                    "SingletonLock", "SingletonSocket", "SingletonCookie", "DevToolsActivePort", "BrowserMetrics")
_SAFE_NAME = re.compile(r"[^\w.\- ()\[\]]+", re.UNICODE)


@dataclass
class Config:
    kind: str
    token_sha256: str  # sha256 hex của bearer token: env/DescribeTasks của ECS không lộ token
    session_dir: str
    viewport: tuple[int, int] = (1280, 800)
    rules: NetworkRules = field(default_factory=NetworkRules)
    sandbox: str = "bwrap"
    chromium: str = ""
    max_seconds: int = 3600
    bind: str = "127.0.0.1"
    port: int = 0
    ready_file: str | None = None
    max_download_bytes: int = 25 * 1024 * 1024
    max_downloads: int = 20
    # Máy của chính người dùng (Spec 173 §4): Windows không truyền được fd 3/4 nên CDP qua cổng 127.0.0.1; helper có
    # thể mở cửa sổ trình duyệt thật (`headless=False`).
    cdp: str = "pipe"  # pipe | port
    headless: bool | None = None  # None = headless khi loại browser
    chromium_sandbox: bool = False  # chế độ `none` trên máy người dùng: không thêm `--no-sandbox`

    @classmethod
    def from_json(cls, data: dict) -> "Config":
        kind = data.get("kind")
        if kind not in ("browser", "desktop"):
            raise ValueError("kind phải là browser hoặc desktop")
        token = str(data.get("token") or "")
        digest = str(data.get("token_sha256") or "").lower()
        if token:
            if len(token) < 32:
                raise ValueError("token quá ngắn")
            digest = hashlib.sha256(token.encode()).hexdigest()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("thiếu token")
        width, height = data.get("viewport") or (1280, 800)
        return cls(kind=kind, token_sha256=digest, session_dir=os.path.abspath(str(data["session_dir"])),
                   viewport=(int(width), int(height)),
                   rules=NetworkRules.from_json(data.get("rules") or {"policy": {}}),
                   sandbox=str(data.get("sandbox") or "bwrap"), chromium=str(data.get("chromium") or ""),
                   max_seconds=int(data.get("max_seconds") or 3600), bind=str(data.get("bind") or "127.0.0.1"),
                   port=int(data.get("port") or 0), ready_file=data.get("ready_file"),
                   max_download_bytes=int(data.get("max_download_bytes") or 25 * 1024 * 1024),
                   max_downloads=int(data.get("max_downloads") or 20),
                   cdp=_cdp_transport(data.get("cdp")),
                   headless=None if data.get("headless") is None else bool(data.get("headless")),
                   chromium_sandbox=bool(data.get("chromium_sandbox")))

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ
        viewport = env.get("CAI_SESSIOND_VIEWPORT", "1280x800").lower().split("x")
        return cls.from_json({
            "kind": env.get("CAI_SESSIOND_KIND", "desktop"), "token_sha256": env.get("CAI_SESSIOND_TOKEN_SHA256", ""),
            "session_dir": env.get("CAI_SESSIOND_DIR", "/var/cai/session"),
            "viewport": (int(viewport[0]), int(viewport[1])),
            "rules": json.loads(env.get("CAI_SESSIOND_RULES") or '{"policy": {}}'),
            "sandbox": env.get("CAI_SESSIOND_SANDBOX", "none"), "chromium": env.get("CAI_COMPUTER_CHROMIUM", ""),
            "max_seconds": int(env.get("CAI_SESSIOND_MAX_SECONDS", "3600")), "bind": "0.0.0.0",
            "max_download_bytes": int(env.get("CAI_SESSIOND_MAX_DOWNLOAD_BYTES", str(25 * 1024 * 1024))),
            "max_downloads": int(env.get("CAI_SESSIOND_MAX_DOWNLOADS", "20")),
            "port": int(env.get("CAI_SESSIOND_PORT", "7070")),
        })


def _cdp_transport(value: object) -> str:
    if value in (None, ""):
        return "port" if os.name == "nt" else "pipe"
    if value not in ("pipe", "port"):
        raise ValueError("cdp phải là pipe hoặc port")
    return str(value)


class RpcError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# --- CDP qua pipe, chia cho nhiều client ---


class WebSocketPipe:
    """Websocket CDP của Chromium (cổng debug) giả làm pipe NUL cho `CdpMux`: `reader` nhận tin + `\0`, `write` gửi."""

    def __init__(self, socket) -> None:
        self.socket = socket
        self.reader = asyncio.StreamReader(limit=CDP_MAX_BYTES)
        self._outgoing: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(self._pump_in()), loop.create_task(self._pump_out())]

    def write(self, data: bytes) -> None:
        for part in data.split(b"\0"):
            if part:
                self._outgoing.put_nowait(part.decode())

    async def _pump_in(self) -> None:
        try:
            async for message in self.socket:
                self.reader.feed_data((message if isinstance(message, bytes) else message.encode()) + b"\0")
        except ConnectionClosed:
            pass
        finally:
            self.reader.feed_eof()
            for task in self._tasks:
                if task is not asyncio.current_task():
                    task.cancel()

    async def _pump_out(self) -> None:
        with contextlib.suppress(ConnectionClosed):
            while True:
                await self.socket.send(await self._outgoing.get())


class CdpMux:
    """Một pipe CDP, nhiều client. Client key 0 là bộ quan sát nội bộ của sessiond."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.WriteTransport) -> None:
        self._reader = reader
        self._writer = writer
        self._ids = itertools.count(1)
        self._clients: dict[int, Callable[[str], Awaitable[None]]] = {}
        self._pending: dict[int, tuple[int, int, str]] = {}
        self._internal: dict[int, tuple[asyncio.Future, str]] = {}
        self._owners: dict[str, int] = {}
        self.internal_sessions: set[str] = set()
        self.listeners: list[Callable[[dict], None]] = []
        self.closed = asyncio.Event()

    def add_client(self, key: int, send: Callable[[str], Awaitable[None]]) -> None:
        self._clients[key] = send

    async def remove_client(self, key: int) -> None:
        self._clients.pop(key, None)
        for gid in [gid for gid, (owner, _cid, _m) in self._pending.items() if owner == key]:
            self._pending.pop(gid, None)
        for sid in [sid for sid, owner in self._owners.items() if owner == key]:
            self._owners.pop(sid, None)
            with contextlib.suppress(Exception):
                await self.call("Target.detachFromTarget", {"sessionId": sid}, timeout=3)

    def _write(self, message: dict) -> None:
        if self.closed.is_set():
            raise RpcError("browser_closed", "Trình duyệt đã đóng")
        self._writer.write(json.dumps(message, separators=(",", ":")).encode() + b"\0")

    async def client_message(self, key: int, text: str) -> None:
        try:
            message = json.loads(text)
            client_id = int(message["id"])
            method = str(message["method"])
        except (ValueError, KeyError, TypeError):
            return
        gid = next(self._ids)
        self._pending[gid] = (key, client_id, method)
        message["id"] = gid
        self._write(message)

    async def call(self, method: str, params: dict | None = None, *, session_id: str | None = None,
                   timeout: float = CALL_TIMEOUT) -> dict:
        gid = next(self._ids)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._internal[gid] = (future, method)
        message: dict[str, Any] = {"id": gid, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        try:
            self._write(message)
            return await asyncio.wait_for(future, timeout)
        finally:
            self._internal.pop(gid, None)

    async def run(self) -> None:
        try:
            while True:
                raw = await self._reader.readuntil(b"\0")
                try:
                    message = json.loads(raw[:-1])
                except ValueError:
                    continue
                await self._dispatch(message)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.closed.set()
            for future, _method in self._internal.values():
                if not future.done():
                    future.set_exception(RpcError("browser_closed", "Trình duyệt đã đóng"))

    async def _dispatch(self, message: dict) -> None:
        if "id" in message:
            gid = message["id"]
            internal = self._internal.get(gid)
            if internal is not None:
                future, method = internal
                if method == "Target.attachToTarget":
                    # Đánh dấu ngay để sự kiện của phiên nội bộ không tới client.
                    sid = (message.get("result") or {}).get("sessionId")
                    if sid:
                        self.internal_sessions.add(sid)
                if not future.done():
                    if "error" in message:
                        future.set_exception(RpcError("cdp_error", str(message["error"].get("message", ""))))
                    else:
                        future.set_result(message.get("result") or {})
                return
            route = self._pending.pop(gid, None)
            if route is None:
                return
            key, client_id, method = route
            if method == "Target.attachToTarget":
                sid = (message.get("result") or {}).get("sessionId")
                if sid:
                    self._owners[sid] = key
            message["id"] = client_id
            send = self._clients.get(key)
            if send is not None:
                with contextlib.suppress(Exception):
                    await send(json.dumps(message, separators=(",", ":")))
            return
        for listener in self.listeners:
            try:
                listener(message)
            except Exception:
                log.exception("lỗi bộ quan sát CDP")
        if message.get("method") == "Target.detachedFromTarget":
            self._owners.pop((message.get("params") or {}).get("sessionId", ""), None)
        sid = message.get("sessionId")
        if sid and sid in self.internal_sessions:
            return
        targets = [self._owners[sid]] if sid and sid in self._owners else list(self._clients)
        text = json.dumps(message, separators=(",", ":"))
        for key in targets:
            send = self._clients.get(key)
            if send is not None:
                with contextlib.suppress(Exception):
                    await send(text)


class BrowserObserver:
    """Theo dõi tab, hộp thoại và tải xuống qua phiên CDP nội bộ."""

    def __init__(self, mux: CdpMux, *, download_dir: str, download_dir_host: str, max_bytes: int,
                 max_count: int, viewport: tuple[int, int] | None = None) -> None:
        self._mux = mux
        self._viewport = viewport
        self._download_dir = download_dir
        self._download_dir_host = download_dir_host
        self._max_bytes = max_bytes
        self._max_count = max_count
        self.targets: dict[str, dict] = {}
        self.sessions: dict[str, str] = {}
        self.dialogs: dict[str, dict] = {}
        self.downloads: dict[str, dict] = {}
        self._tasks: set[asyncio.Task] = set()
        mux.listeners.append(self._on_event)

    async def start(self) -> None:
        await self._mux.call("Target.setDiscoverTargets", {"discover": True}, timeout=LAUNCH_TIMEOUT)
        await self._mux.call("Browser.setDownloadBehavior", {"behavior": "allowAndName",
                                                              "downloadPath": self._download_dir,
                                                              "eventsEnabled": True})

    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _quiet(self, method: str, params: dict, session_id: str | None = None) -> None:
        with contextlib.suppress(Exception):
            await self._mux.call(method, params, session_id=session_id, timeout=10)

    def _on_event(self, message: dict) -> None:
        method = message.get("method", "")
        params = message.get("params") or {}
        if method in ("Target.targetCreated", "Target.targetInfoChanged"):
            info = params.get("targetInfo") or {}
            if info.get("type") == "page":
                known = info["targetId"] in self.targets
                self.targets[info["targetId"]] = {"url": info.get("url", ""), "title": info.get("title", ""),
                                                  "opener": info.get("openerId")}
                if not known:
                    self._spawn(self._attach(info["targetId"]))
        elif method == "Target.targetDestroyed":
            self.targets.pop(params.get("targetId", ""), None)
            self.dialogs.pop(params.get("targetId", ""), None)
        elif method == "Target.detachedFromTarget":
            sid = params.get("sessionId", "")
            self.sessions.pop(sid, None)
            self._mux.internal_sessions.discard(sid)
        elif method == "Page.javascriptDialogOpening":
            sid = message.get("sessionId", "")
            if sid not in self.sessions:
                return
            target = self.sessions[sid]
            kind = params.get("type", "alert")
            if kind in ("alert", "beforeunload"):
                self._spawn(self._quiet("Page.handleJavaScriptDialog", {"accept": True}, sid))
                return
            self.dialogs[target] = {"type": kind, "message": str(params.get("message", ""))[:2000],
                                    "url": params.get("url", ""), "default": params.get("defaultPrompt", "")}
        elif method == "Page.javascriptDialogClosed":
            target = self.sessions.get(message.get("sessionId", ""))
            if target:
                self.dialogs.pop(target, None)
        elif method == "Browser.downloadWillBegin":
            guid = params.get("guid", "")
            started = sum(1 for item in self.downloads.values() if item["state"] != "canceled")
            record = {"guid": guid, "url": str(params.get("url", ""))[:2000],
                      "name": safe_filename(params.get("suggestedFilename") or "download"), "state": "inProgress",
                      "total": 0, "received": 0, "error": None, "acked": False}
            self.downloads[guid] = record
            if started >= self._max_count:
                record.update(state="canceled", error="too_many_downloads")
                self._spawn(self._quiet("Browser.cancelDownload", {"guid": guid}))
        elif method == "Browser.downloadProgress":
            record = self.downloads.get(params.get("guid", ""))
            if record is None or record["state"] == "canceled" and record["error"]:
                return
            record["total"] = int(params.get("totalBytes") or 0)
            record["received"] = int(params.get("receivedBytes") or 0)
            if max(record["total"], record["received"]) > self._max_bytes:
                record.update(state="canceled", error="too_large")
                self._spawn(self._quiet("Browser.cancelDownload", {"guid": record["guid"]}))
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(self._download_dir_host, record["guid"]))
                return
            record["state"] = params.get("state", record["state"])

    async def _attach(self, target_id: str) -> None:
        """Phiên CDP riêng của bộ quan sát cho mỗi tab (hộp thoại JS)."""
        try:
            result = await self._mux.call("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        except Exception:
            return
        sid = result.get("sessionId")
        if sid:
            self.sessions[sid] = target_id
            await self._quiet("Page.enable", {}, sid)
            if self._viewport:
                # Trình duyệt headless: viewport cố định cho mọi client (ảnh chụp, toạ độ, live view).
                width, height = self._viewport
                await self._quiet("Emulation.setDeviceMetricsOverride",
                                  {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}, sid)

    def snapshot(self) -> dict:
        return {"targets": [{"target_id": tid, **info} for tid, info in self.targets.items()],
                "dialogs": [{"target_id": tid, **info} for tid, info in self.dialogs.items()],
                "downloads": list(self.downloads.values())}


def safe_filename(name: str) -> str:
    base = os.path.basename(str(name).replace("\\", "/")).strip().strip(".")
    cleaned = _SAFE_NAME.sub("_", base)[:120]
    return cleaned or "download"


# --- Màn hình desktop ---


_KEY_ALIASES = {"enter": "Return", "return": "Return", "backspace": "BackSpace", "esc": "Escape", "escape": "Escape",
                "tab": "Tab", "space": "space", "delete": "Delete", "del": "Delete", "arrowleft": "Left",
                "arrowright": "Right", "arrowup": "Up", "arrowdown": "Down", "left": "Left", "right": "Right",
                "up": "Up", "down": "Down", "pageup": "Prior", "pagedown": "Next", "home": "Home", "end": "End",
                "insert": "Insert", "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
                "super": "super", "meta": "super", "cmd": "super", "win": "super", "capslock": "Caps_Lock"}
_BUTTONS = {"left": "1", "middle": "2", "right": "3"}
_SCROLL_BUTTONS = {"up": "4", "down": "5", "left": "6", "right": "7"}


def xdotool_key(text: str) -> str:
    """`ctrl+a`, `Enter`, `shift+Tab` → cú pháp xdotool; ký tự đơn giữ nguyên."""
    parts = []
    for part in text.split("+"):
        token = part.strip()
        if not token:
            raise RpcError("bad_input", "phím rỗng")
        alias = _KEY_ALIASES.get(token.lower())
        if alias:
            parts.append(alias)
        elif re.fullmatch(r"[Ff]([1-9]|1[0-2])", token):
            parts.append(token.upper())
        elif re.fullmatch(r"[A-Za-z0-9_]+", token) or len(token) == 1:
            parts.append(token)
        else:
            raise RpcError("bad_input", f"phím không hỗ trợ: {token[:20]}")
    return "+".join(parts)


def _type_segments(text: str) -> list[tuple[str, str]]:
    """Chia chữ cho xdotool: chữ hoa Latin-1 (Á, À, Ê…) thành `key shift+U00XX` vì `xdotool type` gõ ra chữ thường
    (keysym Latin-1 có cặp hoa/thường trong X); phần còn lại gõ theo khúc ≤ 200 ký tự."""
    out: list[tuple[str, str]] = []
    buffer = ""
    for ch in text:
        if 0xC0 <= ord(ch) <= 0xDE and ch.isupper():
            if buffer:
                out.append(("type", buffer))
                buffer = ""
            out.append(("key", f"shift+U{ord(ch):04X}"))
            continue
        buffer += ch
        if len(buffer) >= 200:
            out.append(("type", buffer))
            buffer = ""
    if buffer:
        out.append(("type", buffer))
    return out


# Dòng con của `xwininfo -children`: 0x400003 "tiêu đề": ("instance" "Class")  1280x800+0+0  +0+0
_XWININFO_CHILD = re.compile(r'^\s+(0x[0-9a-f]+) (?:"[^"]*"|\(has no name\)): \((?:"([^"]*)" "([^"]*)")?\)\s+'
                             r'(\d+)x(\d+)', re.MULTILINE)


class XScreen:
    def __init__(self, display: str, xauthority: str, viewport: tuple[int, int]) -> None:
        self.display = display
        self.env = {**os.environ, "DISPLAY": display, "XAUTHORITY": xauthority}
        self.viewport = viewport
        self._lock = asyncio.Lock()
        self._keys = KeyBinder(display, xauthority)

    async def _run(self, *args: str, timeout: float = 30, stdout: bool = False) -> bytes:
        proc = await asyncio.create_subprocess_exec(*args, env=self.env, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError:
            proc.kill()
            raise RpcError("timeout", f"{args[0]} quá thời gian") from None
        if proc.returncode != 0:
            raise RpcError("screen_error", f"{args[0]} lỗi: {err.decode(errors='replace')[:200]}")
        return out if stdout else b""

    async def shot(self, *, quality: int = 80, region: list[int] | None = None) -> bytes:
        args = ["import", "-silent", "-window", "root"]
        width, height = self.viewport
        if region:
            x0, y0, x1, y1 = (int(v) for v in region)
            x0, x1 = sorted((max(0, min(width, x0)), max(0, min(width, x1))))
            y0, y1 = sorted((max(0, min(height, y0)), max(0, min(height, y1))))
            if x1 - x0 < 4 or y1 - y0 < 4:
                raise RpcError("bad_input", "vùng zoom quá nhỏ")
            args += ["-crop", f"{x1 - x0}x{y1 - y0}+{x0}+{y0}", "+repage", "-resize", f"{width}x{height}"]
        args += ["-quality", str(quality), "jpeg:-"]
        return await self._run(*args, stdout=True)

    def _point(self, value: Any) -> tuple[str, str]:
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise RpcError("bad_input", "toạ độ phải là [x, y]")
        x, y = (int(round(float(v))) for v in value)
        width, height = self.viewport
        if not (0 <= x < width and 0 <= y < height):
            raise RpcError("bad_input", f"toạ độ ngoài màn hình {width}x{height}")
        return str(x), str(y)

    async def _with_modifiers(self, modifiers: str | None, command: list[str]) -> None:
        mods = [xdotool_key(m) for m in (modifiers or "").split("+") if m.strip()]
        for mod in mods:
            await self._run("xdotool", "keydown", mod)
        try:
            await self._run("xdotool", *command)
        finally:
            for mod in reversed(mods):
                await self._run("xdotool", "keyup", mod)

    async def action(self, member: str, args: dict) -> str:
        async with self._lock:
            return await self._action(member, args)

    async def _action(self, member: str, args: dict) -> str:
        if member in ("left_click", "right_click", "middle_click", "double_click", "triple_click"):
            if args.get("coordinate") is not None:
                await self._run("xdotool", "mousemove", "--sync", *self._point(args["coordinate"]))
            button = {"right_click": "3", "middle_click": "2"}.get(member, "1")
            repeat = {"double_click": "2", "triple_click": "3"}.get(member, "1")
            await self._with_modifiers(args.get("text"), ["click", "--repeat", repeat, "--delay", "80", button])
            return "OK"
        if member == "mouse_move":
            await self._run("xdotool", "mousemove", "--sync", *self._point(args.get("coordinate")))
            return "OK"
        if member == "left_click_drag":
            sx, sy = self._point(args.get("start_coordinate"))
            ex, ey = self._point(args.get("coordinate"))
            await self._run("xdotool", "mousemove", "--sync", sx, sy, "mousedown", "1")
            await self._run("xdotool", "mousemove", "--sync", str((int(sx) + int(ex)) // 2),
                            str((int(sy) + int(ey)) // 2), "mousemove", "--sync", ex, ey, "mouseup", "1")
            return "OK"
        if member == "left_mouse_down":
            await self._run("xdotool", "mousedown", "1")
            return "OK"
        if member == "left_mouse_up":
            await self._run("xdotool", "mouseup", "1")
            return "OK"
        if member == "cursor_position":
            out = (await self._run("xdotool", "getmouselocation", "--shell", stdout=True)).decode()
            values = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
            return f"X={values.get('X', '?')},Y={values.get('Y', '?')}"
        if member == "scroll":
            direction = str(args.get("scroll_direction", "down"))
            if direction not in _SCROLL_BUTTONS:
                raise RpcError("bad_input", "scroll_direction phải là up/down/left/right")
            amount = max(1, min(int(args.get("scroll_amount") or 3), 30))
            if args.get("coordinate") is not None:
                await self._run("xdotool", "mousemove", "--sync", *self._point(args["coordinate"]))
            await self._with_modifiers(args.get("text"), ["click", "--repeat", str(amount), "--delay", "30",
                                                          _SCROLL_BUTTONS[direction]])
            return "OK"
        if member == "type":
            text = str(args.get("text", ""))
            if len(text) > 5000:
                raise RpcError("bad_input", "text tối đa 5000 ký tự")
            await self._type(text)
            return "OK"
        if member == "key":
            repeat = max(1, min(int(args.get("repeat") or 1), 100))
            keys = [xdotool_key(item) for item in str(args.get("text", "")).split()]
            if not keys:
                raise RpcError("bad_input", "text của key rỗng")
            for _ in range(repeat):
                await self._run("xdotool", "key", "--clearmodifiers", "--delay", "30", *keys)
            return "OK"
        if member == "hold_key":
            key = xdotool_key(str(args.get("text", "")))
            duration = max(0.0, min(float(args.get("duration") or 1), 30.0))
            await self._run("xdotool", "keydown", key)
            await asyncio.sleep(duration)
            await self._run("xdotool", "keyup", key)
            return "OK"
        if member == "wait":
            await asyncio.sleep(max(0.0, min(float(args.get("duration") or 1), 30.0)))
            return "OK"
        raise RpcError("bad_input", f"member không hỗ trợ: {member}")

    async def _type(self, text: str, *, delay: str = "8") -> None:
        if await asyncio.to_thread(self._keys.prepare, text):
            await asyncio.sleep(0.05)  # ứng dụng nhận MappingNotify trước phím đầu tiên
        for kind, chunk in _type_segments(text):
            if kind == "key":
                await self._run("xdotool", "key", "--clearmodifiers", chunk)
            else:
                await self._run("xdotool", "type", "--delay", delay, "--", chunk, timeout=60)

    async def window_at(self, x: int, y: int) -> dict:
        """Cửa sổ dưới điểm (x, y) — di chuột tới đó (vô hại) rồi hỏi xdotool."""
        await self._run("xdotool", "mousemove", "--sync", str(x), str(y))
        return await self._window_info("getmouselocation")

    async def active_window(self) -> dict:
        return await self._window_info("getactivewindow")

    async def _window_info(self, how: str) -> dict:
        try:
            if how == "getmouselocation":
                out = (await self._run("xdotool", "getmouselocation", "--shell", stdout=True)).decode()
                values = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
                window = values.get("WINDOW", "")
            else:
                window = (await self._run("xdotool", "getactivewindow", stdout=True)).decode().strip()
            if not window or window == "0":
                return {"window": None}
            name, window = await self._client_class(window)
            title = (await self._run("xdotool", "getwindowname", window, stdout=True)).decode().strip()
            geo = (await self._run("xdotool", "getwindowgeometry", "--shell", window, stdout=True)).decode()
            values = dict(line.split("=", 1) for line in geo.splitlines() if "=" in line)
            return {"window": window, "class": name, "title": title[:300],
                    "x": int(values.get("X", 0)), "y": int(values.get("Y", 0)),
                    "width": int(values.get("WIDTH", 0)), "height": int(values.get("HEIGHT", 0))}
        except RpcError:
            return {"window": None}

    async def _client_class(self, window: str) -> tuple[str, str]:
        """(WM_CLASS, id) của cửa sổ ứng dụng: khung của openbox không có WM_CLASS → xuống cửa sổ con lớn nhất có
        WM_CLASS; vùng vẽ con của ứng dụng không có WM_CLASS → leo lên cửa sổ cha."""
        props = (await self._run("xprop", "-id", window, "WM_CLASS", stdout=True)).decode()
        classes = re.findall(r'"([^"]*)"', props)
        if classes:
            return classes[-1], window
        tree = (await self._run("xwininfo", "-children", "-id", window, stdout=True)).decode()
        best: tuple[int, str, str] | None = None
        for match in _XWININFO_CHILD.finditer(tree):
            child, klass, width, height = match.group(1), match.group(3), int(match.group(4)), int(match.group(5))
            if klass and width > 1 and height > 1 and (best is None or width * height > best[0]):
                best = (width * height, klass, str(int(child, 16)))
        if best:
            return best[1], best[2]
        parent = re.search(r"Parent window id: (0x[0-9a-f]+)(.*)", tree)
        if parent and "root window" not in parent.group(2):
            props = (await self._run("xprop", "-id", parent.group(1), "WM_CLASS", stdout=True)).decode()
            classes = re.findall(r'"([^"]*)"', props)
            if classes:
                return classes[-1], str(int(parent.group(1), 16))
        return "", window

    async def user_input(self, event: dict) -> None:
        """Input của người khi tiếp quản (Spec 171 §2); API đã kiểm quyền điều khiển."""
        kind = event.get("type")
        if kind == "mouse":
            action = event.get("action")
            x, y = self._point([event.get("x", 0), event.get("y", 0)])
            if action == "move":
                await self._run("xdotool", "mousemove", x, y)
            elif action in ("down", "up"):
                button = _BUTTONS.get(str(event.get("button", "left")), "1")
                await self._run("xdotool", "mousemove", x, y, f"mouse{action}", button)
            elif action == "wheel":
                dy = float(event.get("dy") or 0)
                dx = float(event.get("dx") or 0)
                button = _SCROLL_BUTTONS["down" if dy > 0 else "up"] if abs(dy) >= abs(dx) else \
                    _SCROLL_BUTTONS["right" if dx > 0 else "left"]
                await self._run("xdotool", "mousemove", x, y, "click", button)
        elif kind == "key" and event.get("action") == "down":
            key = str(event.get("key", ""))
            mods = [m for m in ("ctrl", "alt", "shift", "super") if event.get(m)]
            if len(key) == 1 and not (set(mods) - {"shift"}):
                await self._type(key)
            else:
                name = xdotool_key(key) if key else ""
                if name and name not in ("ctrl", "alt", "shift", "super"):
                    await self._run("xdotool", "key", "+".join([*mods, name]))
        elif kind == "text":
            text = str(event.get("text", ""))[:2000]
            if text:
                await self._type(text, delay="4")


# --- Daemon ---


class Sessiond:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.started_at = time.time()
        self.home = os.path.join(config.session_dir, "home")
        self.proxy = EgressProxy(config.rules)
        self.mux: CdpMux | None = None
        self.observer: BrowserObserver | None = None
        self.screen: XScreen | None = None
        self.chromium: asyncio.subprocess.Process | None = None
        self._display_procs: list[asyncio.subprocess.Process] = []
        self._display: str | None = None
        self._display_lock: int | None = None
        self._stop = asyncio.Event()
        self._client_keys = itertools.count(1)
        self._frame_clients: set[ServerConnection] = set()
        self._frame_task: asyncio.Task | None = None
        self._browser_started = False
        self._restarts: list[float] = []
        self._shutting_down = False
        self._closing_browser = False
        self._lock = asyncio.Lock()

    # -- vòng đời --

    async def run(self) -> None:
        os.makedirs(self.home, mode=0o700, exist_ok=True)
        for sub in (PROFILE_DIR, DOWNLOADS_DIR, DOCUMENTS_DIR):
            os.makedirs(os.path.join(self.home, sub), exist_ok=True)
        await self.proxy.start()
        if self.config.kind == "desktop":
            await self._start_display()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, self._stop.set)
        if hasattr(signal, "SIGBREAK"):  # Windows: helper dừng phiên bằng CTRL_BREAK_EVENT (Spec 173 §4)
            signal.signal(signal.SIGBREAK, lambda *_: loop.call_soon_threadsafe(self._stop.set))
        async with serve(self._handler, self.config.bind, self.config.port, process_request=self._process_request,
                         max_size=RPC_MAX_BYTES, compression=None, ping_interval=20, ping_timeout=60) as server:
            port = server.sockets[0].getsockname()[1] if server.sockets else self.config.port
            self._write_ready(port)
            deadline = self.started_at + self.config.max_seconds + SHUTDOWN_GRACE_SECONDS
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), max(1.0, deadline - time.time()))
            await self.shutdown()

    def _write_ready(self, port: int) -> None:
        if not self.config.ready_file:
            log.info("sessiond sẵn sàng trên cổng %s", port)
            return
        temp = self.config.ready_file + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump({"port": port, "pid": os.getpid(), "protocol": PROTOCOL_VERSION}, handle)
        os.replace(temp, self.config.ready_file)

    async def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        await self._close_browser()
        if self._frame_task:
            self._frame_task.cancel()
        for proc in reversed(self._display_procs):
            await _terminate(proc)
        if self._display_lock is not None:
            os.close(self._display_lock)  # nhả số display sau khi Xvfb đã dừng
            self._display_lock = None
        await self.proxy.close()
        self._stop.set()

    async def _close_browser(self) -> None:
        self._closing_browser = True
        if self.chromium is None or self.chromium.returncode is not None:
            return
        if self.mux is not None and not self.mux.closed.is_set():
            with contextlib.suppress(Exception):
                await self.mux.call("Browser.close", timeout=5)
        try:
            await asyncio.wait_for(self.chromium.wait(), 8)
        except TimeoutError:
            await _terminate(self.chromium)

    def _sandbox(self) -> sb.SandboxSpec:
        # Desktop: ứng dụng mở trong ~/Documents (hộp lưu file mặc định ở đó, Spec 170 §6).
        workdir = DOCUMENTS_DIR if self.config.kind == "desktop" else None
        spec = sb.SandboxSpec(home=self.home, mode=self.config.sandbox, workdir=workdir)
        policy_dir = os.path.join(self.config.session_dir, "policy")
        sb.write_chromium_policy(policy_dir, download_dir=spec.home_path(DOWNLOADS_DIR))
        if spec.mode == "bwrap":
            spec.ro_binds.append((policy_dir, sb.POLICY_DIR_IN_SANDBOX))
        if self._display:
            number = self._display.lstrip(":")
            socket_path = f"/tmp/.X11-unix/X{number}"
            if spec.mode == "bwrap":
                spec.binds.append((socket_path, socket_path))
            spec.env.update({"DISPLAY": self._display, "XAUTHORITY": spec.home_path(".Xauthority")})
        return spec

    async def _start_display(self) -> None:
        os.makedirs("/tmp/.X11-unix", mode=0o1777, exist_ok=True)
        number = self._reserve_display()
        display = f":{number}"
        xauth = os.path.join(self.home, ".Xauthority")
        await self._xauth(xauth, display, secrets.token_hex(16))
        width, height = self.config.viewport
        # Không MIT-SHM: ứng dụng trong sandbox có namespace IPC riêng nên không chia được bộ nhớ với Xvfb (GTK
        # chết với BadAccess khi thử); tắt hẳn để mọi client vẽ qua socket.
        xvfb = await asyncio.create_subprocess_exec(
            "Xvfb", display, "-screen", "0", f"{width}x{height}x24", "-nolisten", "tcp", "-nolisten", "local",
            "-extension", "MIT-SHM", "-auth", xauth, "-noreset", stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        self._display_procs.append(xvfb)
        for _ in range(100):
            if os.path.exists(f"/tmp/.X11-unix/X{number}"):
                break
            if xvfb.returncode is not None:
                raise RuntimeError(f"Xvfb thoát ({xvfb.returncode})")
            await asyncio.sleep(0.05)
        else:
            raise RuntimeError("Xvfb không khởi động")
        self._display = display
        self.screen = XScreen(display, xauth, self.config.viewport)
        self._write_openbox_config()
        spec = self._sandbox()
        openbox = await asyncio.create_subprocess_exec(
            *spec.command(["openbox", "--config-file", spec.home_path(".config", "openbox", "rc.xml")]),
            env=spec.environ() or None, cwd=spec.cwd(), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        self._display_procs.append(openbox)
        await asyncio.sleep(0.3)

    def _reserve_display(self) -> int:
        """Giữ một số display bằng `flock` suốt đời process: nhiều phiên khởi động cùng lúc không chọn trùng (Xvfb tự
        xoá socket cũ khi bind, nên hai Xvfb cùng số sẽ cướp socket của nhau). Process chết thì khoá tự nhả."""
        for number in range(90, 400):
            if os.path.exists(f"/tmp/.X11-unix/X{number}") or os.path.exists(f"/tmp/.X{number}-lock"):
                continue
            import fcntl  # chỉ desktop (Linux); helper trên Windows import module này không cần fcntl

            fd = os.open(f"/tmp/.cai-display-{number}.lock", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                continue
            if os.path.exists(f"/tmp/.X11-unix/X{number}"):  # phiên khác vừa nhả khoá mà Xvfb của nó còn sống
                os.close(fd)
                continue
            self._display_lock = fd
            return number
        raise RuntimeError("hết số display trống")

    @staticmethod
    async def _xauth(path: str, display: str, cookie: str) -> None:
        proc = await asyncio.create_subprocess_exec("xauth", "-f", path, "add", display, ".", cookie,
                                                    stdout=asyncio.subprocess.DEVNULL,
                                                    stderr=asyncio.subprocess.DEVNULL)
        if await proc.wait() != 0:
            raise RuntimeError("xauth không ghi được cookie")

    def _write_openbox_config(self) -> None:
        directory = os.path.join(self.home, ".config", "openbox")
        os.makedirs(directory, exist_ok=True)
        spec = sb.SandboxSpec(home=self.home, mode=self.config.sandbox)
        menu = spec.home_path(".config", "openbox", "menu.xml")
        # Hộp lưu file của GTK mở ở thư mục làm việc: chạy trình soạn thảo trong ~/Documents (vùng được lưu và xuất).
        editor = "sh -c 'cd \"$HOME/Documents\" &amp;&amp; exec l3afpad'"
        with open(os.path.join(directory, "menu.xml"), "w", encoding="utf-8") as handle:
            handle.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<openbox_menu xmlns="http://openbox.org/3.4/menu">
  <menu id="root-menu" label="cAI">
    <item label="Soạn thảo văn bản / Text editor"><action name="Execute"><command>{editor}</command></action></item>
  </menu>
</openbox_menu>
""")
        with open(os.path.join(directory, "rc.xml"), "w", encoding="utf-8") as handle:
            handle.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <focus><focusNew>yes</focusNew><followMouse>no</followMouse></focus>
  <placement><policy>Smart</policy><center>yes</center></placement>
  <desktops><number>1</number></desktops>
  <keyboard>
    <keybind key="W-e"><action name="Execute"><command>{editor}</command></action></keybind>
  </keyboard>
  <mouse><context name="Root"><mousebind button="Right" action="Press">
    <action name="ShowMenu"><menu>root-menu</menu></action></mousebind></context></mouse>
  <menu><file>{menu}</file></menu>
  <applications><application class="*"><decor>yes</decor></application>
    <application class="*" type="normal"><maximized>yes</maximized></application></applications>
</openbox_config>
""")

    async def start_browser(self, profile: bytes | None) -> None:
        async with self._lock:
            if self._browser_started:
                return
            if profile:
                restore_archive(profile, self.home)
            self._browser_started = True
            await self._launch_chromium()

    async def _launch_chromium(self) -> None:
        spec = self._sandbox()
        root = getattr(os, "geteuid", lambda: -1)() == 0
        headless = self.config.kind == "browser" if self.config.headless is None else self.config.headless
        argv = [self.config.chromium or sb.find_chromium(),
                *sb.chromium_args(profile_dir=spec.home_path(PROFILE_DIR), proxy_port=self.proxy.port,
                                  viewport=self.config.viewport, headless=headless,
                                  # Máy người dùng: không sandbox ngoài nhưng giữ sandbox riêng của Chromium.
                                  root=root or (spec.mode == "none" and not self.config.chromium_sandbox))]
        if self.config.cdp == "port":
            await self._launch_chromium_port(spec, argv)
            return
        to_child_r, to_child_w = os.pipe()
        from_child_r, from_child_w = os.pipe()
        # Chromium đọc lệnh ở fd 3, ghi phản hồi ở fd 4.
        child_in = os.dup(to_child_r)
        child_out = os.dup(from_child_w)

        def _fds() -> None:
            # Lên fd cao trước để dup2 sang 3/4 không ghi đè nhau; close_fds chạy sau preexec và giữ pass_fds (3, 4).
            high_in = os.dup2(child_in, 1000)
            high_out = os.dup2(child_out, 1001)
            os.dup2(high_in, 3)
            os.dup2(high_out, 4)

        self.chromium = await asyncio.create_subprocess_exec(
            *spec.command(argv), env=spec.environ() or None, cwd=spec.cwd(), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, preexec_fn=_fds,
            close_fds=True, pass_fds=(3, 4))
        for fd in (to_child_r, from_child_w, child_in, child_out):
            os.close(fd)
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=CDP_MAX_BYTES)
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), os.fdopen(from_child_r, "rb", 0))
        transport, _ = await loop.connect_write_pipe(asyncio.Protocol, os.fdopen(to_child_w, "wb", 0))
        await self._after_launch(spec, CdpMux(reader, transport))

    async def _launch_chromium_port(self, spec: sb.SandboxSpec, argv: list[str]) -> None:
        """CDP qua cổng debug 127.0.0.1 ngẫu nhiên (Windows, Spec 173 §4): đọc `DevToolsActivePort` của hồ sơ."""
        argv = [("--remote-debugging-port=0" if arg == "--remote-debugging-pipe" else arg) for arg in argv]
        active = os.path.join(self.home, PROFILE_DIR, "DevToolsActivePort")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(active)
        self.chromium = await asyncio.create_subprocess_exec(
            *spec.command(argv), env=spec.environ() or None, cwd=spec.cwd(), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        for _ in range(300):
            if os.path.exists(active):
                with open(active, encoding="utf-8") as handle:
                    lines = handle.read().split()
                if len(lines) >= 2:
                    break
            if self.chromium.returncode is not None:
                raise RuntimeError(f"Chromium thoát ({self.chromium.returncode})")
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("Chromium không mở cổng debug")
        from websockets.asyncio.client import connect as ws_connect
        socket = await ws_connect(f"ws://127.0.0.1:{int(lines[0])}{lines[1]}", max_size=CDP_MAX_BYTES, proxy=None,
                                  compression=None, ping_interval=None, open_timeout=20)
        pipe = WebSocketPipe(socket)
        pipe.start()
        await self._after_launch(spec, CdpMux(pipe.reader, pipe))

    async def _after_launch(self, spec: sb.SandboxSpec, mux: "CdpMux") -> None:
        loop = asyncio.get_running_loop()
        self.mux = mux
        mux_task = loop.create_task(self.mux.run())
        self.observer = BrowserObserver(self.mux, download_dir=spec.home_path(DOWNLOADS_DIR),
                                        download_dir_host=os.path.join(self.home, DOWNLOADS_DIR),
                                        max_bytes=self.config.max_download_bytes,
                                        max_count=self.config.max_downloads,
                                        viewport=self.config.viewport if self.config.kind == "browser" else None)
        await self.observer.start()
        if self.config.kind == "browser":
            # Một tab sẵn sàng với kích thước cố định cho ảnh chụp ổn định.
            await self._ensure_page()
        loop.create_task(self._watch_chromium(self.chromium, mux_task))

    async def _ensure_page(self) -> None:
        targets = await self.mux.call("Target.getTargets")
        pages = [t for t in targets.get("targetInfos", []) if t.get("type") == "page"]
        if not pages:
            await self.mux.call("Target.createTarget", {"url": "about:blank"})

    async def _watch_chromium(self, proc: asyncio.subprocess.Process, mux_task: asyncio.Task) -> None:
        await proc.wait()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(mux_task, 2)
        if self._shutting_down or self._closing_browser or proc is not self.chromium:
            return
        now = time.time()
        self._restarts = [t for t in self._restarts if now - t < 60] + [now]
        if self.config.kind == "desktop" and len(self._restarts) <= 5:
            log.info("Chromium của desktop đã thoát; mở lại")
            await asyncio.sleep(1)
            await self._launch_chromium()
        else:
            log.warning("Chromium đã thoát (mã %s)", proc.returncode)

    # -- websocket --

    async def _process_request(self, connection: ServerConnection, request):
        path = request.path.split("?", 1)[0]
        if path == "/health":
            return connection.respond(200, "ok\n")
        if path not in ("/rpc", "/cdp", "/frames"):
            return connection.respond(404, "not found\n")
        header = request.headers.get("Authorization", "")
        presented = header[7:] if header.startswith("Bearer ") else ""
        digest = hashlib.sha256(presented.encode()).hexdigest()
        if not presented or not hmac.compare_digest(digest, self.config.token_sha256):
            return connection.respond(401, "unauthorized\n")
        return None

    async def _handler(self, connection: ServerConnection) -> None:
        path = connection.request.path.split("?", 1)[0]
        if path == "/rpc":
            await self._serve_rpc(connection)
        elif path == "/cdp":
            await self._serve_cdp(connection)
        elif path == "/frames":
            await self._serve_frames(connection)

    async def _serve_cdp(self, connection: ServerConnection) -> None:
        mux = self.mux
        if mux is None or mux.closed.is_set():
            await connection.close(1011, "browser not started")
            return
        key = next(self._client_keys)
        mux.add_client(key, connection.send)
        closer = asyncio.get_running_loop().create_task(_close_when(mux.closed, connection))
        try:
            async for text in connection:
                if isinstance(text, str):
                    try:
                        await mux.client_message(key, text)
                    except RpcError:
                        break
                if mux.closed.is_set():
                    break
        except ConnectionClosed:
            pass
        finally:
            closer.cancel()
            await mux.remove_client(key)
            with contextlib.suppress(Exception):
                await connection.close()

    async def _serve_frames(self, connection: ServerConnection) -> None:
        if self.screen is None:
            await connection.close(1011, "not a desktop session")
            return
        self._frame_clients.add(connection)
        if self._frame_task is None or self._frame_task.done():
            self._frame_task = asyncio.get_running_loop().create_task(self._frames_loop())
        try:
            async for message in connection:
                if isinstance(message, str):
                    try:
                        await self.screen.user_input(json.loads(message))
                    except (RpcError, ValueError, TypeError):
                        continue
        except ConnectionClosed:
            pass
        finally:
            self._frame_clients.discard(connection)

    async def _frames_loop(self) -> None:
        last = b""
        while self._frame_clients and self.screen is not None:
            try:
                frame = await self.screen.shot(quality=60)
            except RpcError:
                await asyncio.sleep(1)
                continue
            digest = hashlib.sha256(frame).digest()
            if digest != last:
                last = digest
                for client in list(self._frame_clients):
                    with contextlib.suppress(Exception):
                        await client.send(frame)
            await asyncio.sleep(FRAME_INTERVAL)

    async def _serve_rpc(self, connection: ServerConnection) -> None:
        try:
            async for text in connection:
                if not isinstance(text, str):
                    continue
                try:
                    request = json.loads(text)
                    call_id = request.get("id")
                    method = str(request.get("method", ""))
                    params = request.get("params") or {}
                except (ValueError, AttributeError):
                    continue
                try:
                    result = await self._rpc(method, params)
                    reply = {"id": call_id, "result": result}
                except RpcError as exc:
                    reply = {"id": call_id, "error": {"code": exc.code, "message": exc.message}}
                except Exception as exc:  # lỗi bất ngờ của một lệnh không làm chết daemon
                    log.exception("rpc %s lỗi", method)
                    reply = {"id": call_id, "error": {"code": "internal", "message": type(exc).__name__}}
                await connection.send(json.dumps(reply, separators=(",", ":")))
        except ConnectionClosed:
            pass

    async def _rpc(self, method: str, params: dict) -> Any:
        if method == "health":
            return self.health()
        if method == "start":
            profile = base64.b64decode(params["profile"]) if params.get("profile") else None
            await self.start_browser(profile)
            return self.health()
        if method == "state":
            return {**self.health(), **(self.observer.snapshot() if self.observer else {}),
                    "blocked": [b.__dict__ for b in self.proxy.blocked()]}
        if method == "set_rules":
            try:
                self.proxy.set_rules(NetworkRules.from_json(params.get("rules")))
            except PolicyError as exc:
                raise RpcError("bad_input", str(exc)) from None
            return {"ok": True}
        if method == "downloads.ack":
            if self.observer:
                for guid in params.get("guids") or []:
                    record = self.observer.downloads.get(guid)
                    if record:
                        record["acked"] = True
            return {"ok": True}
        if method == "file.read":
            return {"data": base64.b64encode(self._read_file(params)).decode()}
        if method == "file.write":
            return {"path": self._write_file(params)}
        if method == "file.list":
            return {"files": self._list_files(str(params.get("area", DOCUMENTS_DIR)))}
        if method == "export_profile":
            if params.get("close", True):
                await self._close_browser()
            return {"profile": base64.b64encode(build_archive(self.home, self.config.kind)).decode()}
        if method == "shutdown":
            asyncio.get_running_loop().call_soon(self._stop.set)
            return {"ok": True}
        if self.screen is None:
            raise RpcError("bad_input", f"lệnh không hỗ trợ: {method}")
        if method == "screen.shot":
            region = params.get("region")
            data = await self.screen.shot(quality=int(params.get("quality") or 80), region=region)
            return {"data": base64.b64encode(data).decode()}
        if method == "screen.action":
            return {"text": await self.screen.action(str(params.get("member", "")), params.get("args") or {})}
        if method == "screen.window_at":
            return await self.screen.window_at(int(params.get("x", 0)), int(params.get("y", 0)))
        if method == "screen.active_window":
            return await self.screen.active_window()
        raise RpcError("bad_input", f"lệnh không hỗ trợ: {method}")

    def health(self) -> dict:
        running = self.chromium is not None and self.chromium.returncode is None
        return {"protocol": PROTOCOL_VERSION, "kind": self.config.kind, "started_at": self.started_at,
                "browser_running": running, "browser_started": self._browser_started,
                "display": self._display, "viewport": list(self.config.viewport)}

    def _area(self, area: str) -> str:
        if area not in (DOWNLOADS_DIR, DOCUMENTS_DIR):
            raise RpcError("bad_input", "vùng file không hợp lệ")
        return os.path.join(self.home, area)

    def _resolve(self, area: str, name: str) -> str:
        base = os.path.realpath(self._area(area))
        path = os.path.realpath(os.path.join(base, str(name)))
        if not path.startswith(base + os.sep):
            raise RpcError("bad_input", "đường dẫn ra ngoài thư mục cho phép")
        return path

    def _read_file(self, params: dict) -> bytes:
        path = self._resolve(str(params.get("area", DOCUMENTS_DIR)), str(params.get("name", "")))
        limit = int(params.get("limit") or self.config.max_download_bytes)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                raise RpcError("not_found", "không có file")
            if os.path.getsize(path) > limit:
                raise RpcError("too_large", "file vượt giới hạn")
            with open(path, "rb") as handle:
                return handle.read()
        except OSError:
            raise RpcError("not_found", "không đọc được file") from None

    def _write_file(self, params: dict) -> str:
        name = safe_filename(str(params.get("name", "")))
        path = self._resolve(str(params.get("area", DOCUMENTS_DIR)), name)
        data = base64.b64decode(str(params.get("data", "")))
        if len(data) > int(params.get("limit") or 10 * 1024 * 1024):
            raise RpcError("too_large", "file vượt giới hạn")
        with open(path, "wb") as handle:
            handle.write(data)
        return name

    def _list_files(self, area: str) -> list[dict]:
        base = self._area(area)
        out = []
        for root, _dirs, files in os.walk(base):
            for name in files:
                full = os.path.join(root, name)
                if os.path.islink(full):
                    continue
                rel = os.path.relpath(full, base)
                with contextlib.suppress(OSError):
                    out.append({"name": rel, "size": os.path.getsize(full)})
            if len(out) > 500:
                break
        return out[:500]


async def _close_when(event: asyncio.Event, connection: ServerConnection) -> None:
    await event.wait()
    with contextlib.suppress(Exception):
        await connection.close(1011, "browser closed")


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), 5)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()


# --- Hồ sơ: nén và khôi phục ---


def _excluded(rel: str) -> bool:
    parts = rel.split(os.sep)
    for excluded in PROFILE_EXCLUDES:
        pieces = excluded.split("/")
        for i in range(len(parts) - len(pieces) + 1):
            if parts[i:i + len(pieces)] == pieces:
                return True
    return False


def build_archive(home: str, kind: str) -> bytes:
    """tar.gz của hồ sơ Chromium (bỏ cache) và, với desktop, thư mục Documents."""
    roots = [PROFILE_DIR] + ([DOCUMENTS_DIR] if kind == "desktop" else [])
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", compresslevel=6) as archive:
        for root in roots:
            base = os.path.join(home, root)
            if not os.path.isdir(base):
                continue
            for current, dirs, files in os.walk(base):
                rel_dir = os.path.relpath(current, home)
                dirs[:] = [d for d in dirs if not _excluded(os.path.join(rel_dir, d))]
                for name in files:
                    rel = os.path.join(rel_dir, name)
                    full = os.path.join(home, rel)
                    if _excluded(rel) or os.path.islink(full) or not os.path.isfile(full):
                        continue
                    with contextlib.suppress(OSError):
                        archive.add(full, arcname=rel, recursive=False)
    return buffer.getvalue()


def restore_archive(data: bytes, home: str) -> None:
    """Giải nén an toàn: chỉ file và thư mục thường dưới `profile/` hoặc `Documents/`."""
    base = os.path.realpath(home)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive.getmembers():
            name = member.name
            if not (member.isfile() or member.isdir()) or name.startswith("/") or ".." in name.split("/"):
                continue
            if name.split("/", 1)[0] not in (PROFILE_DIR, DOCUMENTS_DIR):
                continue
            target = os.path.realpath(os.path.join(base, name))
            if not target.startswith(base + os.sep):
                continue
            if member.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                continue
            with open(target, "wb") as handle:
                shutil.copyfileobj(source, handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="computer.sessiond")
    parser.add_argument("--config-file")
    parser.add_argument("--from-env", action="store_true")
    args = parser.parse_args(argv)
    if args.from_env:
        config = Config.from_env()
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    elif args.config_file:
        with open(args.config_file, encoding="utf-8") as handle:
            data = json.load(handle)
        os.unlink(args.config_file)  # chứa token: xoá ngay
        config = Config.from_json(data)
        logging.basicConfig(level=logging.INFO, filename=os.path.join(config.session_dir, "sessiond.log"),
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
    else:
        parser.error("cần --config-file hoặc --from-env")
        return 2
    os.makedirs(config.session_dir, mode=0o700, exist_ok=True)
    asyncio.run(Sessiond(config).run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
