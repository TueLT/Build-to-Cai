"""Gọi HTTP tới nhà cung cấp (Spec 130 §4, ADR 024 D5): backoff khi bị giới hạn tốc độ, không gửi trùng lời gọi ghi.

- `Transport`: hàm `(HttpRequest, timeout) -> HttpResponse`; `urllib_transport` cho production, `cassette` cho contract
  test, simulator của từng connector cho chế độ fake. Lỗi mạng → `TransportError(sent=...)`: `sent=False` khi chắc chắn
  request chưa rời máy (DNS, từ chối kết nối), `True` khi có thể đã tới nhà cung cấp (timeout lúc chờ response, đứt giữa
  chừng).
- `ProviderClient.send(request)`:
  - **Đọc** (`request.write=False`): thử lại khi lỗi mạng, 429, 500/502/503/504, hoặc khi `rate_limited(response)` của
    connector nhận ra lỗi giới hạn trong body (Meta mã 4/17/32/613/80000+, TikTok 40100…), tối đa `max_attempts`; chờ
    theo `Retry-After` nếu có, không thì exponential backoff + full jitter; cần chờ lâu hơn `max_wait` → lỗi
    `rate_limited` kèm `retry_after` (không giữ lời gọi tool quá lâu). Hết lượt → `provider_unavailable`.
  - **Ghi** (`write=True`): chỉ thử lại khi chắc chắn nhà cung cấp **chưa xử lý** — `TransportError(sent=False)`, 429,
    hoặc lỗi giới hạn tốc độ do `rate_limited` nhận ra (nhà cung cấp từ chối trước khi xử lý). 5xx, timeout, đứt kết
    nối sau khi gửi → `outcome_unknown` (không bao giờ gửi lại; cAI đánh dấu effect `unconfirmed`). Ngoại lệ: request khai
    `retry_safe=True` (thao tác đặt giá trị tuyệt đối, ví dụ cập nhật trạng thái/ngân sách) được thử lại như lời gọi đọc.
- Header nhạy cảm (Authorization, Access-Token, token trong query) không bao giờ vào message lỗi.
"""

import email.utils
import json
import random
import socket
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from connector_kit import errors
from connector_kit.errors import ConnectorError

DEFAULT_TIMEOUT_SECONDS = 20.0
DEFAULT_MAX_ATTEMPTS = 4
DEFAULT_BASE_DELAY = 0.5
DEFAULT_MAX_DELAY = 8.0
# Chờ tối đa (giây) cho một lần backoff trong một lời gọi tool; hơn thế trả `rate_limited` để model/người thử lại sau.
DEFAULT_MAX_WAIT = 20.0
MAX_RESPONSE_BYTES = 20_000_000
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
NOT_SENT_ERRORS = (ConnectionRefusedError, socket.gaierror, ssl.SSLError)


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | None = None
    write: bool = False
    # Ghi nhưng thử lại an toàn (đặt giá trị tuyệt đối, gửi lại cho cùng kết quả).
    retry_safe: bool = False

    @staticmethod
    def json_body(method: str, url: str, payload: Any, *, headers: dict[str, str] | None = None,
                  write: bool = False, retry_safe: bool = False) -> "HttpRequest":
        return HttpRequest(method, url, {"Content-Type": "application/json"} | (headers or {}),
                           json.dumps(payload, ensure_ascii=False).encode("utf-8"), write, retry_safe)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8")) if self.body else {}
        except (UnicodeDecodeError, ValueError):
            return None

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


class TransportError(Exception):
    def __init__(self, sent: bool, reason: str) -> None:
        super().__init__(reason)
        self.sent = sent
        self.reason = reason


Transport = Callable[[HttpRequest, float], HttpResponse]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 — chữ ký của urllib
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def urllib_transport(request: HttpRequest, timeout: float) -> HttpResponse:
    """HTTPS thật, không theo redirect, trần byte response."""
    raw = urllib.request.Request(request.url, data=request.body, method=request.method, headers=request.headers)
    try:
        with _OPENER.open(raw, timeout=timeout) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
            status, headers = response.status, {key.lower(): value for key, value in response.headers.items()}
    except urllib.error.HTTPError as error:
        body = error.read(MAX_RESPONSE_BYTES + 1) if error.fp is not None else b""
        status, headers = error.code, {key.lower(): value for key, value in (error.headers or {}).items()}
    except urllib.error.URLError as error:
        # Chưa kết nối được (DNS, từ chối, bắt tay TLS hỏng) = request chắc chắn chưa gửi; còn lại có thể đã gửi.
        reason = error.reason
        raise TransportError(not isinstance(reason, NOT_SENT_ERRORS), type(reason).__name__) from None
    except (TimeoutError, socket.timeout):
        raise TransportError(True, "timeout") from None
    except (ConnectionError, OSError) as error:
        raise TransportError(True, type(error).__name__) from None
    if len(body) > MAX_RESPONSE_BYTES:
        raise ConnectorError(errors.PROVIDER_ERROR, f"response vượt {MAX_RESPONSE_BYTES} byte")
    return HttpResponse(status, headers, body)


def retry_after_seconds(response: HttpResponse, now: Callable[[], float] = time.time) -> float | None:
    value = response.header("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, parsed.timestamp() - now())


@dataclass
class RateSignal:
    """Kết luận của connector về một response: bị giới hạn tốc độ (chưa xử lý) và nên chờ bao lâu."""

    limited: bool
    retry_after: float | None = None


class ProviderClient:
    """Gửi request với chính sách thử lại theo loại lời gọi. `rate_limited(response)` là hook của connector đọc mã lỗi
    giới hạn trong body/header (None = không có hook, chỉ dựa vào HTTP 429)."""

    def __init__(self, transport: Transport = urllib_transport, *, timeout: float = DEFAULT_TIMEOUT_SECONDS,
                 max_attempts: int = DEFAULT_MAX_ATTEMPTS, base_delay: float = DEFAULT_BASE_DELAY,
                 max_delay: float = DEFAULT_MAX_DELAY, max_wait: float = DEFAULT_MAX_WAIT,
                 rate_limited: Callable[[HttpResponse], RateSignal | None] | None = None,
                 sleep: Callable[[float], None] = time.sleep, jitter: Callable[[], float] = random.random) -> None:
        self.transport = transport
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.max_wait = max_wait
        self._rate_limited = rate_limited
        self._sleep = sleep
        self._jitter = jitter
        self.attempts: list[tuple[str, str, int | str]] = []  # (method, url không query, status|lỗi) cho test/log

    def _signal(self, response: HttpResponse) -> RateSignal:
        custom = self._rate_limited(response) if self._rate_limited is not None else None
        if custom is not None and custom.limited:
            return RateSignal(True, custom.retry_after if custom.retry_after is not None
                              else retry_after_seconds(response))
        if response.status == 429:
            return RateSignal(True, retry_after_seconds(response))
        return RateSignal(False)

    def _delay(self, attempt: int, hinted: float | None) -> float:
        if hinted is not None:
            return hinted
        return self._jitter() * min(self.max_delay, self.base_delay * (2 ** attempt))

    def send(self, request: HttpRequest) -> HttpResponse:
        retry_any = not request.write or request.retry_safe
        last_wait: float | None = None
        for attempt in range(self.max_attempts):
            final = attempt == self.max_attempts - 1
            try:
                response = self.transport(request, self.timeout)
            except TransportError as failure:
                self.attempts.append((request.method, request.url.split("?", 1)[0], failure.reason))
                if failure.sent and not retry_any:
                    raise ConnectorError(errors.OUTCOME_UNKNOWN, "lời gọi ghi đã gửi tới nhà cung cấp nhưng không nhận "
                                                                 "được kết quả; cần kiểm tra trên nền tảng trước khi "
                                                                 "làm lại") from None
                if final:
                    raise ConnectorError(errors.PROVIDER_UNAVAILABLE, "nhà cung cấp không phản hồi") from None
                self._sleep(self._delay(attempt, None))
                continue
            self.attempts.append((request.method, request.url.split("?", 1)[0], response.status))
            signal = self._signal(response)
            if signal.limited:
                wait = self._delay(attempt, signal.retry_after)
                last_wait = wait
                if final or wait > self.max_wait:
                    raise ConnectorError(errors.RATE_LIMITED, "nhà cung cấp đang giới hạn tốc độ; thử lại sau",
                                         retry_after=max(wait, 1.0))
                self._sleep(wait)
                continue
            if response.status in RETRY_STATUSES and response.status != 429:
                if not retry_any:
                    raise ConnectorError(errors.OUTCOME_UNKNOWN, f"nhà cung cấp trả HTTP {response.status} cho lời gọi "
                                                                 "ghi; không rõ đã áp dụng chưa, cần kiểm tra trên nền "
                                                                 "tảng trước khi làm lại")
                if final:
                    raise ConnectorError(errors.PROVIDER_UNAVAILABLE,
                                         f"nhà cung cấp lỗi tạm thời (HTTP {response.status})")
                self._sleep(self._delay(attempt, retry_after_seconds(response)))
                continue
            return response
        raise ConnectorError(errors.RATE_LIMITED, "nhà cung cấp đang giới hạn tốc độ; thử lại sau",
                             retry_after=last_wait)  # pragma: no cover — vòng lặp luôn return/raise
