"""Lỗi tạm thời của provider model (Spec 051 §1–§2): phân loại ở ranh giới model port và retry trong lượt.

- **Phân loại** (`classify`): lỗi của SDK OpenAI và Anthropic (Spec 120). Tạm thời = 429 (trừ hết hạn mức/thanh toán),
  500/502/503/504, 529/overloaded, timeout, lỗi kết nối (kể cả khi tạo container/tải file sandbox) và lỗi giữa stream có
  mã tạm thời. Mọi lỗi khác — kể cả lỗi không phân loại được — là xác định: fail ngay như trước (fail closed, Q5 không
  đổi). Lỗi xác định mà khóa/model không dùng được nữa (`unusable`: 401/402/403, hết hạn mức, model không tồn tại) cho
  phép port chuyển sang model dự phòng (Spec 120 §6) thay vì fail.
- **Retry trong lượt** (`run_attempts`): client model tạo với `max_retries=0`, port tự thử lại theo Retry-After của
  provider (không có thì backoff mũ) cộng jitter; tối đa `max_attempts` lần gọi và `max_wait_seconds` tổng chờ của lượt
  (gồm cả chờ chỗ trong bucket TPM, `rate_limit`). Hết lần thử hoặc chờ vượt phần còn lại → `ProviderUnavailable`: graph
  cho run chờ provider ngoài lượt (§3). Giữa hai lần thử: kiểm lượt còn giữ lease (Spec 044) và cờ tạm dừng (Spec 045).
- **Header rate limit**: client model có event hook (`record_rate_headers`) ghi header `x-ratelimit-*` của mọi response
  (cả 429) vào lượt đang chạy để bộ giới hạn TPM hiệu chỉnh.

Không lưu chi tiết lỗi ở DB: span LangSmith (`trace`) và log; `FailureOutcome.message` chỉ có tên lỗi, HTTP status và mã
lỗi provider (không có nội dung request/response).
"""

import math
import random
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

T = TypeVar("T")

TRANSIENT_STATUS = frozenset({429, 500, 502, 503, 504, 529})
# Mã lỗi provider trong body/event stream được coi là tạm thời (lỗi giữa stream không có HTTP status).
TRANSIENT_CODES = frozenset({"rate_limit_exceeded", "server_error", "overloaded", "overloaded_error",
                             "service_unavailable", "rate_limit_error", "api_error"})
# 429 vì hết hạn mức thanh toán: chờ không giúp gì.
QUOTA_CODES = frozenset({"insufficient_quota", "billing_hard_limit_reached", "billing_error",
                         "enforced_spend_limit_reached"})
# Khóa hoặc model không dùng được (Spec 120 §6): không thử lại, nhưng model dự phòng có thể chạy.
UNUSABLE_STATUS = frozenset({401, 402, 403})
UNUSABLE_CODES = QUOTA_CODES | {"invalid_api_key", "authentication_error", "permission_error", "model_not_found",
                                "not_found_error"}

# (tên bước, inputs, outputs) → span con của span hiện hành (Spec 038); None = không trace.
TraceStep = Callable[[str, Mapping[str, Any], Mapping[str, Any]], None]


@dataclass(frozen=True)
class ProviderError:
    """Lỗi provider đã phân loại: `transient` quyết định retry; `retry_after` (giây) theo header của provider."""

    transient: bool
    kind: str
    status: int | None = None
    code: str | None = None
    retry_after: float | None = None
    unusable: bool = False

    def describe(self) -> str:
        """Tên lỗi + HTTP status + mã lỗi provider; không có nội dung request/response."""
        parts = [f"HTTP {self.status}"] if self.status is not None else []
        if self.code:
            parts.append(self.code)
        return f"{self.kind} ({', '.join(parts)})" if parts else self.kind


def _openai():
    try:
        import openai
    except ImportError:  # pragma: no cover - backend luôn cài openai
        return None
    return openai


def _anthropic():
    try:
        import anthropic
    except ImportError:  # pragma: no cover - backend luôn cài anthropic
        return None
    return anthropic


def _error_code(exc: Exception) -> str | None:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    body = getattr(exc, "body", None)
    if isinstance(body, Mapping):
        inner = body.get("error") if isinstance(body.get("error"), Mapping) else body
        for key in ("code", "type"):
            value = inner.get(key) if isinstance(inner, Mapping) else None
            if isinstance(value, str) and value:
                return value
    return None


def _headers(exc: Exception) -> Mapping[str, str]:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    return headers if headers is not None else {}


def classify(exc: BaseException) -> ProviderError:
    """Lỗi tạm thời hay xác định. Exception của SDK OpenAI và Anthropic được phân loại; còn lại là xác định (fail
    closed)."""
    kind = type(exc).__name__
    if not isinstance(exc, Exception):
        return ProviderError(transient=False, kind=kind)
    for sdk in (_openai(), _anthropic()):
        if sdk is not None and isinstance(exc, sdk.APIError):
            return _classify_sdk(exc, sdk, kind)
    return ProviderError(transient=False, kind=kind)


def _classify_sdk(exc: Exception, sdk: Any, kind: str) -> ProviderError:
    if isinstance(exc, sdk.APIConnectionError):  # gồm APITimeoutError
        return ProviderError(transient=True, kind=kind)
    code = _error_code(exc)
    if isinstance(exc, sdk.APIStatusError):
        status = getattr(exc, "status_code", None)
        # Lỗi giữa stream của Anthropic (event `error` sau HTTP 200): phân loại theo mã trong body.
        transient = (status in TRANSIENT_STATUS or (status == 200 and code in TRANSIENT_CODES)) \
            and code not in QUOTA_CODES
        unusable = not transient and (status in UNUSABLE_STATUS or code in UNUSABLE_CODES)
        return ProviderError(transient=transient, kind=kind, status=status, code=code, unusable=unusable,
                             retry_after=retry_after_seconds(_headers(exc)) if transient else None)
    # Lỗi giữa stream của OpenAI (event `error`): không có HTTP status.
    return ProviderError(transient=code in TRANSIENT_CODES, kind=kind, code=code,
                         unusable=code in UNUSABLE_CODES)


def retry_after_seconds(headers: Mapping[str, str], *, now: datetime | None = None) -> float | None:
    """`retry-after-ms` (mili giây) hoặc `retry-after` (giây hoặc HTTP-date); None khi không có/không đọc được."""
    raw_ms = _header(headers, "retry-after-ms")
    if raw_ms is not None:
        try:
            value = float(raw_ms) / 1000
            if math.isfinite(value) and value >= 0:
                return value
        except ValueError:
            pass
    raw = _header(headers, "retry-after")
    if raw is None:
        return None
    try:
        value = float(raw)
        return value if math.isfinite(value) and value >= 0 else None
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - (now or datetime.now(timezone.utc))).total_seconds())


def _header(headers: Mapping[str, str], name: str) -> str | None:
    try:
        value = headers.get(name)
    except Exception:  # noqa: BLE001 — header lạ không làm hỏng phân loại
        return None
    if value is None and hasattr(headers, "items"):
        value = next((item for key, item in headers.items() if str(key).lower() == name), None)
    return None if value is None else str(value).strip()


# --- Header rate limit của response (hiệu chỉnh bộ giới hạn TPM, §5) ---


@dataclass(frozen=True)
class RateHeaders:
    """`x-ratelimit-limit-tokens`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-tokens` (giây)."""

    limit_tokens: int | None = None
    remaining_tokens: int | None = None
    reset_tokens_seconds: float | None = None

    @property
    def empty(self) -> bool:
        return self.limit_tokens is None and self.remaining_tokens is None


_DURATION_UNITS = (("ms", 0.001), ("h", 3600.0), ("m", 60.0), ("s", 1.0))


def parse_duration(raw: str | None) -> float | None:
    """Thời lượng kiểu OpenAI (`6m0s`, `1.5s`, `120ms`, `1h2m`) → giây; None khi không đọc được."""
    if not raw:
        return None
    text = raw.strip().lower()
    total, number = 0.0, ""
    index = 0
    matched = False
    while index < len(text):
        char = text[index]
        if char.isdigit() or char == ".":
            number += char
            index += 1
            continue
        unit = next(((name, factor) for name, factor in _DURATION_UNITS if text.startswith(name, index)), None)
        if unit is None or not number:
            return None
        try:
            total += float(number) * unit[1]
        except ValueError:
            return None
        number, matched = "", True
        index += len(unit[0])
    if number:  # số trơn = giây
        try:
            total += float(number)
            matched = True
        except ValueError:
            return None
    return total if matched else None


def _int(raw: str | None) -> int | None:
    try:
        value = int(float(raw)) if raw is not None else None
    except ValueError:
        return None
    return value if value is None or value >= 0 else None


def _reset_at(raw: str | None, *, now: datetime | None = None) -> float | None:
    """Thời điểm RFC 3339 (header `anthropic-ratelimit-*-reset`) → số giây tới lúc đó."""
    if not raw:
        return None
    try:
        when = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - (now or datetime.now(timezone.utc))).total_seconds())


def rate_headers(headers: Mapping[str, str] | None) -> RateHeaders:
    """Header của OpenAI (`x-ratelimit-*-tokens`) hoặc Anthropic (`anthropic-ratelimit-tokens-*`: bucket token chặt
    nhất trong các giới hạn đang áp)."""
    if not headers:
        return RateHeaders()
    if _header(headers, "anthropic-ratelimit-tokens-limit") is not None:
        return RateHeaders(limit_tokens=_int(_header(headers, "anthropic-ratelimit-tokens-limit")),
                           remaining_tokens=_int(_header(headers, "anthropic-ratelimit-tokens-remaining")),
                           reset_tokens_seconds=_reset_at(_header(headers, "anthropic-ratelimit-tokens-reset")))
    return RateHeaders(limit_tokens=_int(_header(headers, "x-ratelimit-limit-tokens")),
                       remaining_tokens=_int(_header(headers, "x-ratelimit-remaining-tokens")),
                       reset_tokens_seconds=parse_duration(_header(headers, "x-ratelimit-reset-tokens")))


_SEEN: ContextVar[list[RateHeaders] | None] = ContextVar("cai_rate_headers", default=None)


@contextmanager
def capture_rate_headers() -> Iterator[list[RateHeaders]]:
    """Gom header rate limit của các response HTTP trong khối (event hook của client model ghi vào)."""
    seen: list[RateHeaders] = []
    token = _SEEN.set(seen)
    try:
        yield seen
    finally:
        _SEEN.reset(token)


def record_rate_headers(response: Any) -> None:
    """Event hook `response` của httpx: ghi header rate limit khi đang có lượt gom; lỗi không bao giờ lan ra."""
    seen = _SEEN.get()
    if seen is None:
        return
    try:
        parsed = rate_headers(getattr(response, "headers", None))
    except Exception:  # noqa: BLE001
        return
    if not parsed.empty:
        seen.append(parsed)


def model_client(api_key: str, *, factory: Callable[..., Any] | None = None) -> Any:
    """Client OpenAI của model port và sandbox (§2): `max_retries=0` để không nhân retry (SDK × port) và để mọi lần thử
    hiện trong trace; event hook ghi header rate limit. Embedding/rerank dùng client riêng (giữ retry của SDK/rerank).
    `factory`: hàm dựng client (mặc định `openai.OpenAI`; runner truyền tên `OpenAI` của nó để test thay được)."""
    from openai import DefaultHttpxClient, OpenAI

    return (factory or OpenAI)(api_key=api_key, max_retries=0,
                               http_client=DefaultHttpxClient(event_hooks={"response": [record_rate_headers]}))


def compatible_client(base_url: str, api_key: str | None, *, factory: Callable[..., Any] | None = None) -> Any:
    """Client OpenAI trỏ endpoint tương thích (Spec 120 §5): như `model_client`, `base_url` riêng; endpoint không cần
    khóa (model tự host trong mạng riêng) nhận khóa giữ chỗ vì SDK đòi có giá trị."""
    from openai import DefaultHttpxClient, OpenAI

    return (factory or OpenAI)(api_key=api_key or "not-needed", base_url=base_url, max_retries=0,
                               http_client=DefaultHttpxClient(event_hooks={"response": [record_rate_headers]}))


def anthropic_client(api_key: str, *, factory: Callable[..., Any] | None = None) -> Any:
    """Client Anthropic của model port (Spec 120 §4): `max_retries=0` (port tự thử lại, §2) và event hook ghi header
    rate limit như client OpenAI."""
    from anthropic import Anthropic, DefaultHttpxClient

    return (factory or Anthropic)(api_key=api_key, max_retries=0,
                                  http_client=DefaultHttpxClient(event_hooks={"response": [record_rate_headers]}))


# --- Lượt model: điều kiện dừng giữa các lần thử và số liệu của lượt ---


class ProviderSignal(Exception):
    """Tín hiệu từ vòng thử của port lên graph; không phải lỗi của run."""


class ProviderUnavailable(ProviderSignal):
    """Hết lần thử hoặc thời gian chờ trong lượt: run chờ provider ngoài lượt (§3)."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(error.describe())
        self.error = error


class ProviderUnusable(ProviderSignal):
    """Khóa/model không dùng được (`ProviderError.unusable`) khi còn model dự phòng: port chuyển sang model kế tiếp
    (Spec 120 §6). Không còn model dự phòng thì lỗi gốc đi như lỗi xác định."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(error.describe())
        self.error = error


class PauseRequested(ProviderSignal):
    """Cờ tạm dừng của request đặt giữa hai lần thử: bỏ retry, node dừng như điểm an toàn (Spec 045)."""


class TurnInterrupted(ProviderSignal):
    """Kiểm lượt giữa hai lần thử thất bại (mất lease, Spec 044 §3 mục 6): mang exception gốc để port raise lại."""

    def __init__(self, cause: BaseException) -> None:
        super().__init__(str(cause))
        self.cause = cause


@dataclass
class ProviderTurn:
    """Một lượt model do graph mở (`provider_turn`).

    `check`: raise khi lượt không còn hợp lệ (mất lease); `paused`: cờ tạm dừng của request; `priority`: 0 = run gốc
    (ưu tiên trong bucket TPM), 1 = run con; `holder`: định danh người chờ chỗ trong bucket (run_id).
    Số liệu: `retries` (lần thử lại sau lỗi tạm thời), `waited` (giây đã chờ trong lượt: retry + bucket),
    `retry_after` (Retry-After cuối khi lượt hết retry).
    """

    check: Callable[[], None] | None = None
    paused: Callable[[], bool] | None = None
    priority: int = 1
    holder: str = ""
    retries: int = 0
    waited: float = 0.0
    rate_waited: float = 0.0
    retry_after: float | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def wait_ms(self) -> int:
        return int(round(self.waited * 1000))

    def stop_if_needed(self) -> None:
        """Mất lease → `TurnInterrupted` (port raise lại exception gốc); cờ tạm dừng → `PauseRequested`."""
        if self.check is not None:
            try:
                self.check()
            except Exception as exc:  # noqa: BLE001
                raise TurnInterrupted(exc) from exc
        if self.paused is not None:
            try:
                requested = self.paused()
            except Exception:  # noqa: BLE001 — cờ đọc lỗi: chạy tiếp (không phải cổng quyền)
                requested = False
            if requested:
                raise PauseRequested()


_TURN: ContextVar[ProviderTurn | None] = ContextVar("cai_provider_turn", default=None)


@contextmanager
def provider_turn(**fields: Any) -> Iterator[ProviderTurn]:
    turn = ProviderTurn(**fields)
    token = _TURN.set(turn)
    try:
        yield turn
    finally:
        _TURN.reset(token)


def current_turn() -> ProviderTurn:
    """Lượt hiện hành; ngoài graph (gọi port trực tiếp) là một lượt rời không kiểm gì."""
    return _TURN.get() or ProviderTurn()


@dataclass(frozen=True)
class TransientPolicy:
    """Retry trong lượt (§2, Project Lead chốt 03/10/2026: 3 lần gọi, tổng chờ 60 giây).

    Không có Retry-After: backoff mũ `base_backoff_seconds × 2^(n-1)` (trần `max_backoff_seconds`). Mỗi lần chờ cộng
    jitter ngẫu nhiên trong [0, `jitter_seconds`). `sleep`/`random` tiêm được cho test.
    """

    max_attempts: int = 3
    max_wait_seconds: float = 60.0
    base_backoff_seconds: float = 1.0
    max_backoff_seconds: float = 20.0
    jitter_seconds: float = 1.0
    sleep: Callable[[float], None] = time.sleep
    random: Callable[[], float] = random.random

    def delay(self, attempt: int, retry_after: float | None) -> float:
        base = retry_after if retry_after is not None else min(
            self.max_backoff_seconds, self.base_backoff_seconds * (2 ** max(0, attempt - 1)))
        return max(0.0, base) + self.jitter_seconds * self.random()

    def remaining(self, turn: ProviderTurn) -> float:
        return max(0.0, self.max_wait_seconds - turn.waited)


def run_attempts(attempt: Callable[[int], T], policy: TransientPolicy, turn: ProviderTurn, *,
                 before_retry: Callable[[ProviderError], None] | None = None,
                 trace: TraceStep | None = None, what: str = "model") -> T:
    """Gọi `attempt(n)` tới khi thành công. Lỗi xác định raise nguyên; lỗi tạm thời thử lại trong giới hạn của
    `policy`, hết thì `ProviderUnavailable`. Mỗi lần thử lỗi là một span `<what>.attempt` (status, mã lỗi,
    Retry-After, thời gian chờ)."""
    number = 0
    while True:
        number += 1
        try:
            return attempt(number)
        except ProviderSignal:
            raise
        except Exception as exc:
            error = classify(exc)
            if not error.transient:
                raise
            turn.retry_after = error.retry_after
            turn.errors.append(error.describe())
            delay = policy.delay(number, error.retry_after)
            last = number >= policy.max_attempts or delay > policy.remaining(turn)
            trace_step(trace, f"{what}.attempt", {"attempt": number, "status": error.status, "code": error.code,
                                              "error": error.kind, "retry_after": error.retry_after},
                   {"retry": not last, "wait_seconds": 0 if last else round(delay, 3)})
            if last:
                raise ProviderUnavailable(error) from exc
            turn.stop_if_needed()
            policy.sleep(delay)
            turn.waited += delay
            turn.retries += 1
            turn.stop_if_needed()
            if before_retry is not None:
                before_retry(error)


def trace_step(trace: TraceStep | None, name: str, inputs: Mapping[str, Any], outputs: Mapping[str, Any], *,
               started_at: datetime | None = None, error: str | None = None) -> None:
    """`started_at`: bước có thời lượng (span bắt đầu từ thời điểm này thay vì lúc ghi); `error`: bước lỗi."""
    if trace is None:
        return
    extra = {key: value for key, value in (("started_at", started_at), ("error", error)) if value is not None}
    try:
        trace(name, inputs, outputs, **extra)
    except Exception:  # noqa: BLE001 — tracing không bao giờ làm hỏng lượt
        pass
