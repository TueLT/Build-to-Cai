"""Nền cho nhà cung cấp giả (chế độ fake của connector, Spec 130 §5): một `Transport` trả lời như API thật.

Chế độ fake chạy **đúng code adapter + backend thật** của connector; chỉ transport đổi sang simulator, và màn đồng ý trỏ
về `/oauth/fake-consent` của chính server. Simulator của từng connector kế thừa `SimulatedApi`:

- `@route(method, regex)` đăng ký handler `(match, query, body) -> SimResponse` theo đường dẫn; host bỏ qua.
- OAuth giả: `issue_code(product, identity, scopes)` (màn đồng ý giả gọi), `grant_for_code`, `refresh_for`,
  `token_info`; `expire(identity)` giả lập người dùng thu hồi quyền (làm mới → lỗi như nhà cung cấp thật).
- Lỗi tiêm (`inject`): giới hạn tốc độ, lỗi 5xx, timeout sau khi gửi, từ chối kết nối — cho test backoff và
  `outcome_unknown`.
- `requests` ghi mọi request (đã lọc secret) để test kiểm connector gọi đúng.
"""

import json
import re
import secrets
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from connector_kit.cassette import describe
from connector_kit.http import HttpRequest, HttpResponse, TransportError


@dataclass
class SimResponse:
    status: int = 200
    json: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None


@dataclass
class Fault:
    kind: str  # rate_limit | server_error | timeout_after_send | connection_refused
    path_contains: str = ""
    method: str | None = None
    count: int = 1
    retry_after: float | None = None
    status: int = 503


@dataclass
class SimIdentity:
    identity_id: str
    label: str
    provider_user_id: str
    revoked: bool = False


@dataclass
class SimToken:
    identity_id: str
    product: str
    scopes: tuple[str, ...]
    expires_at: float


Handler = Callable[[re.Match, dict[str, str], Any], SimResponse]


class SimulatedApi:
    def __init__(self, identities: list[SimIdentity], *, clock: Callable[[], float] = time.time) -> None:
        self.identities = {identity.identity_id: identity for identity in identities}
        self.clock = clock
        self.lock = threading.RLock()
        self.requests: list[dict[str, Any]] = []
        self._routes: list[tuple[str, re.Pattern, Handler]] = []
        self._faults: list[Fault] = []
        self.codes: dict[str, tuple[str, str, tuple[str, ...]]] = {}
        self.access: dict[str, SimToken] = {}
        self.refreshes: dict[str, SimToken] = {}
        self.revoked_tokens: list[str] = []
        self._register()

    # --- Định tuyến ---

    def _register(self) -> None:
        for name in dir(self):
            handler = getattr(self, name, None)
            spec = getattr(handler, "_sim_route", None)
            if spec is not None:
                self._routes.append((spec[0], re.compile(spec[1]), handler))

    def inject(self, fault: Fault) -> None:
        with self.lock:
            self._faults.append(fault)

    def _fault_for(self, request: HttpRequest) -> Fault | None:
        path = urllib.parse.urlsplit(request.url).path
        with self.lock:
            for fault in self._faults:
                if fault.count > 0 and fault.path_contains in path and fault.method in (None, request.method):
                    fault.count -= 1
                    return fault
        return None

    def __call__(self, request: HttpRequest, timeout: float) -> HttpResponse:
        with self.lock:
            self.requests.append(json.loads(describe(request)))
        fault = self._fault_for(request)
        if fault is not None:
            if fault.kind == "connection_refused":
                raise TransportError(False, "ConnectionRefusedError")
            if fault.kind == "timeout_after_send":
                raise TransportError(True, "timeout")
            if fault.kind == "rate_limit":
                return self.rate_limited_response(request, fault)
            return HttpResponse(fault.status, {}, b'{"error": {"message": "simulated outage"}}')
        parts = urllib.parse.urlsplit(request.url)
        query = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
        body: Any = None
        if request.body:
            kind = request.headers.get("Content-Type", "").lower()
            text = request.body.decode("utf-8", errors="replace")
            body = dict(urllib.parse.parse_qsl(text, keep_blank_values=True)) if "form" in kind else (
                json.loads(text) if "json" in kind else request.body)
        for method, pattern, handler in self._routes:
            match = pattern.fullmatch(parts.path)
            if match and method == request.method:
                with self.lock:
                    response = handler(match, query, body)
                raw = response.body if response.body is not None else json.dumps(
                    response.json if response.json is not None else {}, ensure_ascii=False).encode("utf-8")
                return HttpResponse(response.status, {key.lower(): value for key, value in response.headers.items()},
                                    raw)
        return self.not_found(request)

    def rate_limited_response(self, request: HttpRequest, fault: Fault) -> HttpResponse:
        headers = {"retry-after": str(fault.retry_after)} if fault.retry_after is not None else {}
        return HttpResponse(429, headers, b'{"error": {"message": "rate limited (simulated)"}}')

    def not_found(self, request: HttpRequest) -> HttpResponse:
        return HttpResponse(404, {}, b'{"error": {"message": "unknown endpoint (simulated)"}}')

    # --- OAuth giả ---

    def identity_list(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]:
        """Danh tính cho màn đồng ý giả; danh tính khớp `login_hint` (nhãn) đứng đầu."""
        listed = [(identity.identity_id, identity.label) for identity in self.identities.values()]
        hinted = (login_hint or "").lower()
        return sorted(listed, key=lambda item: item[1].lower() != hinted) if hinted else listed

    def issue_code(self, product: str, identity_id: str, scopes: tuple[str, ...]) -> str:
        code = f"simcode-{secrets.token_hex(8)}"
        with self.lock:
            if len(self.codes) > 500:
                self.codes.clear()
            self.codes[code] = (product, identity_id, tuple(scopes))
        return code

    def take_code(self, code: str) -> tuple[str, SimIdentity, tuple[str, ...]] | None:
        with self.lock:
            entry = self.codes.pop(code, None)
        if entry is None or entry[1] not in self.identities:
            return None
        return entry[0], self.identities[entry[1]], entry[2]

    def mint(self, product: str, identity: SimIdentity, scopes: tuple[str, ...], *,
             access_ttl: float = 3600.0, refresh: bool = True) -> tuple[str, str | None]:
        access = f"simaccess-{secrets.token_hex(8)}"
        refresh_token = f"simrefresh-{secrets.token_hex(8)}" if refresh else None
        with self.lock:
            self.access[access] = SimToken(identity.identity_id, product, scopes, self.clock() + access_ttl)
            if refresh_token:
                self.refreshes[refresh_token] = SimToken(identity.identity_id, product, scopes, self.clock() + 365 * 86400)
        return access, refresh_token

    def token_info(self, token: str | None) -> SimToken | None:
        if not token:
            return None
        with self.lock:
            info = self.access.get(token)
        if info is None or info.expires_at <= self.clock() or self.identities[info.identity_id].revoked:
            return None
        return info

    def refresh_for(self, token: str) -> SimToken | None:
        with self.lock:
            info = self.refreshes.get(token)
        if info is None or self.identities[info.identity_id].revoked:
            return None
        return info

    def revoke_token(self, token: str) -> None:
        with self.lock:
            self.revoked_tokens.append(token)
            self.access.pop(token, None)
            self.refreshes.pop(token, None)

    def expire(self, identity_id: str) -> None:
        """Người dùng thu hồi quyền của app phía nhà cung cấp: mọi token của danh tính này hết dùng được."""
        with self.lock:
            self.identities[identity_id].revoked = True

    def restore(self, identity_id: str) -> None:
        with self.lock:
            self.identities[identity_id].revoked = False


def route(method: str, pattern: str) -> Callable[[Handler], Handler]:
    def mark(handler: Handler) -> Handler:
        handler._sim_route = (method, pattern)  # type: ignore[attr-defined]
        return handler

    return mark


class SimConsent:
    """`FakeConsent` của `app` từ một simulator."""

    def __init__(self, api: SimulatedApi) -> None:
        self.api = api

    def identities(self, product: str, login_hint: str | None = None) -> list[tuple[str, str]]:
        return self.api.identity_list(product, login_hint)

    def issue_code(self, product: str, identity_id: str, scopes: tuple[str, ...]) -> str:
        return self.api.issue_code(product, identity_id, scopes)
