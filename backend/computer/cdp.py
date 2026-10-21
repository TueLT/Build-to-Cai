"""Client Chrome DevTools Protocol qua websocket (Spec 170 §3).

- `CDPConnection`: đồng bộ, cho worker (thread đọc riêng; `call` chờ phản hồi; `abort_on` dừng chờ khi một sự kiện tới —
  ví dụ hộp thoại JS mở làm `Input.dispatchMouseEvent` treo).
- `AsyncCDP`: bất đồng bộ, cho API (live view: screencast, input khi tiếp quản).

Endpoint là `/cdp` của `sessiond` (bearer token) hoặc automation stream của AgentCore (header ký SigV4). Luôn
`proxy=None`: không đi qua proxy HTTP của môi trường.
"""

import asyncio
import contextlib
import itertools
import json
import logging
import threading
from collections.abc import Callable
from typing import Any

from websockets.asyncio.client import ClientConnection as AsyncClientConnection
from websockets.asyncio.client import connect as async_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI
from websockets.sync.client import ClientConnection, connect

log = logging.getLogger(__name__)

MAX_MESSAGE_BYTES = 64 * 1024 * 1024
DEFAULT_TIMEOUT = 30.0


class CDPError(Exception):
    """Lỗi do Chromium trả về hoặc kết nối hỏng."""

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class CDPDisconnected(CDPError):
    pass


class CDPAborted(CDPError):
    """Một sự kiện trong `abort_on` tới trước phản hồi."""

    def __init__(self, event: dict) -> None:
        super().__init__(f"aborted by {event.get('method')}")
        self.event = event


class _Waiter:
    __slots__ = ("event", "result", "error", "abort_on", "session_id")

    def __init__(self, abort_on: frozenset[str], session_id: str | None) -> None:
        self.event = threading.Event()
        self.result: dict | None = None
        self.error: Exception | None = None
        self.abort_on = abort_on
        self.session_id = session_id


class CDPConnection:
    def __init__(self, url: str, headers: dict[str, str] | None = None, *, open_timeout: float = 10.0) -> None:
        try:
            self._ws: ClientConnection = connect(url, additional_headers=headers or {}, proxy=None,
                                                 max_size=MAX_MESSAGE_BYTES, open_timeout=open_timeout,
                                                 compression=None, ping_interval=20, ping_timeout=60)
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as exc:
            raise CDPDisconnected(f"không nối được trình duyệt: {type(exc).__name__}") from None
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._waiters: dict[int, _Waiter] = {}
        self._listeners: dict[int, tuple[str | None, Callable[[dict], None]]] = {}
        self._listener_ids = itertools.count(1)
        self._closed = threading.Event()
        self._thread = threading.Thread(target=self._read_loop, name="cdp-reader", daemon=True)
        self._thread.start()

    @property
    def closed(self) -> bool:
        return self._closed.is_set()

    def close(self) -> None:
        self._closed.set()
        with contextlib.suppress(Exception):
            self._ws.close()
        self._fail_all(CDPDisconnected("kết nối đã đóng"))

    def __enter__(self) -> "CDPConnection":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _fail_all(self, error: Exception) -> None:
        with self._lock:
            waiters = list(self._waiters.values())
            self._waiters.clear()
        for waiter in waiters:
            waiter.error = error
            waiter.event.set()

    def _read_loop(self) -> None:
        try:
            for raw in self._ws:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if "id" in message:
                    with self._lock:
                        waiter = self._waiters.pop(message["id"], None)
                    if waiter is None:
                        continue
                    if "error" in message:
                        error = message["error"] or {}
                        waiter.error = CDPError(str(error.get("message", "CDP error")), code=error.get("code"))
                    else:
                        waiter.result = message.get("result") or {}
                    waiter.event.set()
                    continue
                self._on_event(message)
        except ConnectionClosed:
            pass
        except Exception:
            log.exception("cdp: lỗi đọc")
        finally:
            self._closed.set()
            self._fail_all(CDPDisconnected("trình duyệt ngắt kết nối"))

    def _on_event(self, message: dict) -> None:
        method = message.get("method")
        session_id = message.get("sessionId")
        with self._lock:
            listeners = list(self._listeners.values())
            aborting = [w for w in self._waiters.values()
                        if method in w.abort_on and (w.session_id is None or w.session_id == session_id)]
        for waiter in aborting:
            waiter.error = CDPAborted(message)
            waiter.event.set()
        for wanted, callback in listeners:
            if wanted is None or wanted == method:
                try:
                    callback(message)
                except Exception:
                    log.exception("cdp: lỗi listener")

    def on(self, method: str | None, callback: Callable[[dict], None]) -> int:
        token = next(self._listener_ids)
        with self._lock:
            self._listeners[token] = (method, callback)
        return token

    def off(self, token: int) -> None:
        with self._lock:
            self._listeners.pop(token, None)

    def call(self, method: str, params: dict | None = None, *, session_id: str | None = None,
             timeout: float = DEFAULT_TIMEOUT, abort_on: frozenset[str] = frozenset()) -> dict:
        if self._closed.is_set():
            raise CDPDisconnected("kết nối đã đóng")
        call_id = next(self._ids)
        waiter = _Waiter(abort_on, session_id)
        message: dict[str, Any] = {"id": call_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        with self._lock:
            self._waiters[call_id] = waiter
        try:
            self._ws.send(json.dumps(message, separators=(",", ":")))
        except ConnectionClosed:
            with self._lock:
                self._waiters.pop(call_id, None)
            raise CDPDisconnected("trình duyệt ngắt kết nối") from None
        if not waiter.event.wait(timeout):
            with self._lock:
                self._waiters.pop(call_id, None)
            raise CDPError(f"{method} quá {timeout:g}s")
        if waiter.error is not None:
            raise waiter.error
        return waiter.result or {}

    def send(self, method: str, params: dict | None = None, *, session_id: str | None = None) -> None:
        """Gửi không chờ phản hồi — dùng được trong listener (chạy trên thread đọc, `call` ở đó sẽ treo)."""
        message: dict[str, Any] = {"id": next(self._ids), "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        try:
            self._ws.send(json.dumps(message, separators=(",", ":")))
        except ConnectionClosed:
            pass

    def wait_for(self, method: str, *, session_id: str | None = None, timeout: float = DEFAULT_TIMEOUT,
                 predicate: Callable[[dict], bool] | None = None) -> dict | None:
        """Chờ một sự kiện (đăng ký trước khi gây ra nó bằng `expect`)."""
        with self.expect(method, session_id=session_id, predicate=predicate) as box:
            return box.wait(timeout)

    def expect(self, method: str, *, session_id: str | None = None,
               predicate: Callable[[dict], bool] | None = None) -> "_Expectation":
        return _Expectation(self, method, session_id, predicate)


class _Expectation:
    def __init__(self, conn: CDPConnection, method: str, session_id: str | None,
                 predicate: Callable[[dict], bool] | None) -> None:
        self._conn = conn
        self._method = method
        self._session_id = session_id
        self._predicate = predicate
        self._event = threading.Event()
        self.message: dict | None = None
        self._token: int | None = None

    def _on(self, message: dict) -> None:
        if self._event.is_set():
            return
        if self._session_id and message.get("sessionId") != self._session_id:
            return
        if self._predicate and not self._predicate(message):
            return
        self.message = message
        self._event.set()

    def __enter__(self) -> "_Expectation":
        self._token = self._conn.on(self._method, self._on)
        return self

    def __exit__(self, *exc) -> None:
        if self._token is not None:
            self._conn.off(self._token)

    def wait(self, timeout: float) -> dict | None:
        self._event.wait(timeout)
        return self.message


class AsyncCDP:
    """Client bất đồng bộ tối giản cho API: `call` + hàng đợi sự kiện."""

    def __init__(self, ws: AsyncClientConnection) -> None:
        self._ws = ws
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self.events: asyncio.Queue[dict] = asyncio.Queue(maxsize=256)
        self._reader: asyncio.Task | None = None

    @classmethod
    async def open(cls, url: str, headers: dict[str, str] | None = None) -> "AsyncCDP":
        try:
            ws = await async_connect(url, additional_headers=headers or {}, proxy=None, max_size=MAX_MESSAGE_BYTES,
                                     open_timeout=10, compression=None, ping_interval=20, ping_timeout=60)
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as exc:
            raise CDPDisconnected(f"không nối được trình duyệt: {type(exc).__name__}") from None
        client = cls(ws)
        client._reader = asyncio.get_running_loop().create_task(client._read())
        return client

    async def _read(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if "id" in message:
                    future = self._pending.pop(message["id"], None)
                    if future is not None and not future.done():
                        if "error" in message:
                            future.set_exception(CDPError(str((message["error"] or {}).get("message", ""))))
                        else:
                            future.set_result(message.get("result") or {})
                    continue
                if self.events.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        self.events.get_nowait()  # bỏ sự kiện cũ nhất: live view chỉ cần khung mới
                self.events.put_nowait(message)
        except ConnectionClosed:
            pass
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(CDPDisconnected("trình duyệt ngắt kết nối"))
            self._pending.clear()
            with contextlib.suppress(asyncio.QueueFull):
                self.events.put_nowait({"method": "cai.disconnected"})

    async def call(self, method: str, params: dict | None = None, *, session_id: str | None = None,
                   timeout: float = DEFAULT_TIMEOUT) -> dict:
        call_id = next(self._ids)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[call_id] = future
        message: dict[str, Any] = {"id": call_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        try:
            await self._ws.send(json.dumps(message, separators=(",", ":")))
        except ConnectionClosed:
            self._pending.pop(call_id, None)
            raise CDPDisconnected("trình duyệt ngắt kết nối") from None
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            self._pending.pop(call_id, None)

    async def close(self) -> None:
        with contextlib.suppress(Exception):
            await self._ws.close()
        if self._reader:
            self._reader.cancel()
