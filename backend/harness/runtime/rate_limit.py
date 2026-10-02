"""Bộ giới hạn TPM dùng chung (Spec 051 §5): một token bucket cho mỗi (khóa API, model).

Trước mỗi lời gọi model, port đặt chỗ `ước lượng token vào + max_output_tokens`; không đủ chỗ thì **chờ** (tính vào thời
gian chờ của lượt, kiểm lease/cờ tạm dừng khi chờ), quá hạn thì đi §3 như 429 — không fail vì thiếu chỗ. Sau response:
trả phần dư theo usage thật (token cache tính đủ); lời gọi lỗi vẫn tính phần đã đặt (provider tính cả request không
thành công). Header `x-ratelimit-*` của mọi response hiệu chỉnh bucket: không bao giờ coi còn nhiều hơn provider báo.

Ưu tiên (Project Lead chốt 03/10/2026): lời gọi của run gốc (lượt tổng hợp) đứng trước lời gọi của run con. Người chờ
ghi nhu cầu vào bucket; đặt chỗ chỉ được cấp từ phần còn lại sau khi trừ nhu cầu của người chờ đứng trước (ưu tiên cao
hơn, hoặc cùng ưu tiên mà đến trước). Chưa chia phần theo org.

Bản bền (nhiều process worker, Spec 029) là `persistence.model_rate_limits.PgModelRateLimiter`; bản trong bộ nhớ ở đây
cho test và harness không có DB. Trần ban đầu từ `CAI_MODEL_TPM_LIMITS` (tùy chọn), thiếu thì học từ header; chưa biết
trần thì không giới hạn.
"""

import json
import math
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from harness.runtime.provider_errors import (
    ProviderError, ProviderTurn, ProviderUnavailable, RateHeaders, TraceStep, TransientPolicy,
)

# Q-04 (review 02/10/2026) đo ~2,6 ký tự/token cho input của Template demo.
CHARS_PER_TOKEN = 2.6
# Ảnh đính kèm (data URL) không đếm theo ký tự base64: ước lượng cố định mỗi ảnh.
IMAGE_TOKENS = 1500
# Nhịp kiểm lại khi chờ chỗ; nhu cầu của người chờ hết hạn sau khoảng này nếu người chờ biến mất (worker chết).
POLL_SECONDS = 1.0
WAITER_TTL_SECONDS = 120.0
ROOT_PRIORITY = 0
CHILD_PRIORITY = 1


def estimate_input_tokens(request: Mapping[str, Any]) -> int:
    """Ước lượng token vào theo ký tự (instructions + input + tools), làm tròn lên; ảnh tính cố định."""
    images = 0

    def strip(value: Any) -> Any:
        nonlocal images
        if isinstance(value, str) and value.startswith("data:") and ";base64," in value[:80]:
            images += 1
            return ""
        if isinstance(value, Mapping):
            return {key: strip(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [strip(item) for item in value]
        return value

    chars = 0
    for key in ("instructions", "input", "tools"):
        value = request.get(key)
        if value is None:
            continue
        if isinstance(value, str):
            chars += len(value)
        else:
            chars += len(json.dumps(strip(value), ensure_ascii=False, default=str))
    return math.ceil(chars / CHARS_PER_TOKEN) + images * IMAGE_TOKENS


@dataclass(frozen=True)
class Reservation:
    """Chỗ đã đặt trong bucket; `tokens = 0` khi bucket chưa biết trần (không giới hạn, không ghi sổ)."""

    model: str
    tokens: int


class RateLimiter(Protocol):
    def reserve(self, model: str, tokens: int, *, holder: str, priority: int) -> Reservation | float:
        """Đặt chỗ nguyên tử; không đủ chỗ thì ghi nhu cầu của `holder` và trả số giây nên chờ trước khi thử lại."""
        ...

    def withdraw(self, model: str, *, holder: str) -> None:
        """Bỏ nhu cầu đang chờ của `holder` (thôi chờ: hết hạn chờ, tạm dừng, mất lease)."""
        ...

    def settle(self, reservation: Reservation, used_tokens: int | None) -> None:
        """Sau lời gọi: trả phần dư theo usage thật; `None` (lời gọi lỗi) = giữ nguyên phần đã đặt."""
        ...

    def observe(self, model: str, headers: RateHeaders) -> None:
        """Hiệu chỉnh theo header provider: trần = `limit`, mức còn lại ≤ `remaining`."""
        ...


def acquire(limiter: RateLimiter | None, model: str, tokens: int, *, policy: TransientPolicy, turn: ProviderTurn,
            trace: TraceStep | None = None) -> Reservation | None:
    """Đặt chỗ, chờ khi thiếu (span `model.rate_wait`); quá thời gian chờ còn lại của lượt → `ProviderUnavailable`."""
    if limiter is None:
        return None
    holder = turn.holder or "anonymous"
    waited = 0.0
    granted = False
    try:
        while True:
            result = limiter.reserve(model, tokens, holder=holder, priority=turn.priority)
            if isinstance(result, Reservation):
                granted = True
                return result
            pause = max(0.05, min(float(result), POLL_SECONDS))
            if pause > policy.remaining(turn):
                limiter.withdraw(model, holder=holder)
                raise ProviderUnavailable(ProviderError(transient=True, kind="RateLimitWait", code="local_tpm_limit",
                                                        retry_after=float(result)))
            try:
                turn.stop_if_needed()
            except BaseException:
                limiter.withdraw(model, holder=holder)
                raise
            policy.sleep(pause)
            turn.waited += pause
            turn.rate_waited += pause
            waited += pause
    finally:
        if waited:
            _trace(trace, waited, tokens, model, granted=granted)


def _trace(trace: TraceStep | None, waited: float, tokens: int, model: str, *, granted: bool) -> None:
    if trace is None:
        return
    try:
        trace("model.rate_wait", {"model": model, "tokens": tokens}, {"waited_seconds": round(waited, 3),
                                                                      "granted": granted})
    except Exception:  # noqa: BLE001
        pass


def refill(level: float, capacity: int, elapsed_seconds: float) -> float:
    """Bucket đầy lại tuyến tính `capacity` token mỗi phút, không vượt `capacity`."""
    return min(float(capacity), level + capacity * max(0.0, elapsed_seconds) / 60.0)


def wait_for(deficit: float, capacity: int) -> float:
    """Số giây để bucket đầy thêm `deficit` token."""
    return max(POLL_SECONDS / 10, deficit * 60.0 / capacity) if capacity > 0 else POLL_SECONDS


# --- Bản trong bộ nhớ (test; harness không có DB) ---


@dataclass
class _Bucket:
    capacity: int | None
    level: float
    at: float
    waiters: dict[str, tuple[int, int, int, float]] = field(default_factory=dict)  # holder → (prio, seq, tokens, exp)


class InMemoryRateLimiter:
    """`RateLimiter` một process (khóa thread); `clock` tiêm được (giây đơn điệu)."""

    def __init__(self, limits: Mapping[str, int] | None = None, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._limits = dict(limits or {})
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        self._seq = 0

    def _bucket(self, model: str) -> _Bucket:
        bucket = self._buckets.get(model)
        if bucket is None:
            capacity = self._limits.get(model)
            bucket = self._buckets[model] = _Bucket(capacity=capacity, level=float(capacity or 0), at=self._clock())
        return bucket

    def _level(self, bucket: _Bucket, now: float) -> float:
        if bucket.capacity is None:
            return 0.0
        return refill(bucket.level, bucket.capacity, now - bucket.at)

    def reserve(self, model: str, tokens: int, *, holder: str, priority: int) -> Reservation | float:
        with self._lock:
            now = self._clock()
            bucket = self._bucket(model)
            if bucket.capacity is None:
                bucket.waiters.pop(holder, None)
                return Reservation(model=model, tokens=0)
            cost = min(max(0, int(tokens)), bucket.capacity)
            level = self._level(bucket, now)
            bucket.waiters = {key: value for key, value in bucket.waiters.items() if value[3] > now}
            mine = bucket.waiters.get(holder)
            seq = mine[1] if mine else None
            ahead = sum(value[2] for key, value in bucket.waiters.items() if key != holder and (
                value[0] < priority or (value[0] == priority and (seq is None or value[1] < seq))))
            if level - ahead >= cost:
                bucket.level, bucket.at = level - cost, now
                bucket.waiters.pop(holder, None)
                return Reservation(model=model, tokens=cost)
            if seq is None:
                self._seq += 1
                seq = self._seq
            bucket.waiters[holder] = (priority, seq, cost, now + WAITER_TTL_SECONDS)
            return wait_for(cost + ahead - level, bucket.capacity)

    def withdraw(self, model: str, *, holder: str) -> None:
        with self._lock:
            self._bucket(model).waiters.pop(holder, None)

    def settle(self, reservation: Reservation, used_tokens: int | None) -> None:
        if reservation.tokens <= 0 or used_tokens is None:
            return
        with self._lock:
            bucket = self._bucket(reservation.model)
            if bucket.capacity is None:
                return
            now = self._clock()
            level = self._level(bucket, now)
            bucket.level, bucket.at = min(float(bucket.capacity), level + reservation.tokens - used_tokens), now

    def observe(self, model: str, headers: RateHeaders) -> None:
        if headers.empty:
            return
        with self._lock:
            bucket = self._bucket(model)
            now = self._clock()
            if headers.limit_tokens:
                if bucket.capacity is None:
                    bucket.level = float(headers.limit_tokens)
                    bucket.at = now
                bucket.capacity = headers.limit_tokens
            if bucket.capacity is None:
                return
            level = self._level(bucket, now)
            if headers.remaining_tokens is not None:
                level = min(level, float(headers.remaining_tokens))
            bucket.level, bucket.at = min(level, float(bucket.capacity)), now

    # Đọc cho test.
    def level(self, model: str) -> float:
        with self._lock:
            return self._level(self._bucket(model), self._clock())
