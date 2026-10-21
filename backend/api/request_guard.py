"""Lớp chặn ở cửa API (Spec 112 §5–§7): CSRF bằng Fetch Metadata + Origin, header bảo mật mặc định cho mọi response,
giới hạn mutation theo người trong process (`WriteLimiter`).

Middleware thuần ASGI (như `OrgContextMiddleware`) để chạy trước định tuyến và xác thực, không đệm stream SSE.

CSRF, với method đổi trạng thái (POST, PUT, PATCH, DELETE):

1. `Sec-Fetch-Site: same-origin | none` → qua.
2. `Sec-Fetch-Site: same-site | cross-site` → 403 `csrf_rejected`, trừ khi `Origin` nằm trong `CAI_ALLOWED_ORIGINS`.
3. Không có `Sec-Fetch-Site`: có `Origin` thì phải trùng origin của chính request (scheme + host, theo
   `X-Forwarded-Proto`/`X-Forwarded-Host` khi có) hoặc nằm trong `CAI_ALLOWED_ORIGINS`; `Origin: null` → 403. Không có cả
   hai → qua (client không phải trình duyệt).

Lớp thứ hai vẫn là `Idempotency-Key` + JSON (buộc preflight; API không bật CORS) và cookie `SameSite=Lax`.

Giới hạn mutation (§7): token bucket theo principal, `CAI_WRITES_PER_MINUTE` lần mỗi phút (dồn tối đa bằng mức đó), mỗi
instance API đếm riêng; gọi từ `verified_user_id` sau khi biết danh tính. Không chính xác khi nhiều instance — mục tiêu là
chặn bùng nổ của script lỗi, không phải tính tiền.
"""

import json
import logging
import math
import threading
import time
from collections.abc import Callable
from uuid import uuid4

from runtime_config import allowed_origins, deployment_environment

logger = logging.getLogger("cai.security")

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_TRUSTED_SITES = frozenset({"same-origin", "none"})

# Header mặc định; route tự đặt thì giữ của route (ví dụ artifact HTML có CSP `sandbox` riêng).
_DEFAULT_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"cache-control", b"no-store"),
    (b"cross-origin-resource-policy", b"same-origin"),
)
_HSTS = (b"strict-transport-security", b"max-age=31536000")


class WriteLimiter:
    """Token bucket theo khóa (principal), an toàn giữa các thread của một process."""

    MAX_KEYS = 10000

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def take(self, key: str, per_minute: int) -> int | None:
        """Dùng một lượt: None khi còn lượt, không thì số giây (làm tròn lên) tới khi có lượt."""
        now, rate = self._clock(), per_minute / 60
        with self._lock:
            tokens, at = self._buckets.get(key, (float(per_minute), now))
            tokens = min(float(per_minute), tokens + (now - at) * rate)
            if tokens < 1:
                self._buckets[key] = (tokens, now)
                return max(1, math.ceil((1 - tokens) / rate))
            self._buckets[key] = (tokens - 1, now)
            if len(self._buckets) > self.MAX_KEYS:
                # Bucket đã đầy lại thì như chưa từng có: bỏ để bộ nhớ không lớn theo số người.
                self._buckets = {k: (t, a) for k, (t, a) in self._buckets.items() if t + (now - a) * rate < per_minute}
        return None


def _first(value: bytes | None) -> str | None:
    if value is None:
        return None
    return value.decode("latin-1").split(",")[0].strip() or None


def request_origin(headers: dict[bytes, bytes], scheme: str) -> str | None:
    """Origin của chính request theo header proxy (khi có) hoặc `Host`."""
    host = _first(headers.get(b"x-forwarded-host")) or _first(headers.get(b"host"))
    if host is None:
        return None
    proto = _first(headers.get(b"x-forwarded-proto")) or scheme
    return f"{proto.lower()}://{host.lower()}"


def csrf_rejection(method: str, headers: dict[bytes, bytes], scheme: str,
                   allowed: frozenset[str] = frozenset()) -> str | None:
    """Lý do từ chối (để log), hoặc None khi request được đi tiếp."""
    if method not in UNSAFE_METHODS:
        return None
    origin = _first(headers.get(b"origin"))
    site = _first(headers.get(b"sec-fetch-site"))
    if site is not None:
        site = site.lower()
        if site in _TRUSTED_SITES or (origin is not None and origin.lower() in allowed):
            return None
        return f"sec-fetch-site:{site}"
    if origin is None:
        return None
    if origin == "null":
        return "origin:null"
    if origin.lower() in allowed or origin.lower() == request_origin(headers, scheme):
        return None
    return "origin:mismatch"


async def _reject(send) -> None:
    body = json.dumps({"code": "csrf_rejected", "message": "Request bị chặn vì không đến từ trang của cAI.",
                       "correlation_id": uuid4().hex, "retryable": False}).encode()
    await send({"type": "http.response.start", "status": 403, "headers": [
        (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
        *_DEFAULT_HEADERS]})
    await send({"type": "http.response.body", "body": body})


class RequestGuardMiddleware:
    def __init__(self, app) -> None:
        self.app = app
        # Đọc env ở request đầu (không phải lúc dựng app): `build_app()` còn dùng để sinh contract khi chưa có env.
        self._settings: tuple[frozenset[str], tuple[tuple[bytes, bytes], ...]] | None = None

    def _resolved(self) -> tuple[frozenset[str], tuple[tuple[bytes, bytes], ...]]:
        if self._settings is None:
            hsts = (_HSTS,) if deployment_environment() == "production" else ()
            self._settings = (allowed_origins(), _DEFAULT_HEADERS + hsts)
        return self._settings

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        allowed, defaults = self._resolved()
        headers = dict(scope.get("headers", ()))
        reason = csrf_rejection(scope["method"], headers, scope.get("scheme", "http"), allowed)
        if reason is not None:
            logger.warning("security.csrf_rejected method=%s path=%s reason=%s", scope["method"],
                           scope.get("path", ""), reason)
            await _reject(send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                present = {name.lower() for name, _ in message.get("headers", ())}
                extra = [(name, value) for name, value in defaults if name not in present]
                if extra:
                    message = {**message, "headers": [*message.get("headers", ()), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)
