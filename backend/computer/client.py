"""Client đồng bộ cho API `/rpc` của `sessiond` (Spec 170 §3)."""

import itertools
import json
import threading
from typing import Any

from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI
from websockets.sync.client import ClientConnection, connect

RPC_MAX_BYTES = 160 * 1024 * 1024


class SessiondError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class SessiondClient:
    """Một kết nối `/rpc`; an toàn cho nhiều thread (gọi tuần tự)."""

    def __init__(self, endpoint: str, token: str, *, open_timeout: float = 10.0) -> None:
        self.endpoint = endpoint.rstrip("/")
        self._token = token
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        url = _ws_url(self.endpoint, "/rpc")
        try:
            self._ws: ClientConnection = connect(url, additional_headers=self.headers(), proxy=None,
                                                 max_size=RPC_MAX_BYTES, open_timeout=open_timeout,
                                                 compression=None, ping_interval=20, ping_timeout=60)
        except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as exc:
            raise SessiondError("unavailable", f"không nối được máy tính: {type(exc).__name__}") from None

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def cdp_url(self) -> str:
        return _ws_url(self.endpoint, "/cdp")

    def frames_url(self) -> str:
        return _ws_url(self.endpoint, "/frames")

    def call(self, method: str, params: dict | None = None, *, timeout: float = 60.0) -> Any:
        call_id = next(self._ids)
        with self._lock:
            try:
                self._ws.send(json.dumps({"id": call_id, "method": method, "params": params or {}}))
                while True:
                    raw = self._ws.recv(timeout=timeout)
                    reply = json.loads(raw)
                    if reply.get("id") == call_id:
                        break
            except TimeoutError:
                raise SessiondError("timeout", f"{method} quá thời gian") from None
            except (ConnectionClosed, OSError):
                raise SessiondError("unavailable", "máy tính ngắt kết nối") from None
        if "error" in reply:
            error = reply["error"] or {}
            raise SessiondError(str(error.get("code", "error")), str(error.get("message", "")))
        return reply.get("result")

    def close(self) -> None:
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001 — đóng muộn không ảnh hưởng kết quả
            pass

    def __enter__(self) -> "SessiondClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _ws_url(endpoint: str, path: str) -> str:
    if endpoint.startswith("https://"):
        return "wss://" + endpoint[len("https://"):] + path
    if endpoint.startswith("http://"):
        return "ws://" + endpoint[len("http://"):] + path
    return endpoint + path
