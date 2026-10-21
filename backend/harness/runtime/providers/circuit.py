"""Circuit breaker theo (provider, khóa, model) (Spec 120 §6), trong bộ nhớ của mỗi process worker.

Theo kiểu cooldown của LiteLLM Router và outlier detection của Envoy: `failure_threshold` lần thử lỗi tạm thời liên tiếp
trong `window_seconds` → mở mạch `open_seconds`; lỗi khóa/model không dùng được (401/402/403, hết hạn mức, model không
tồn tại) mở ngay `unusable_open_seconds`. Hết thời gian mở → nửa mở: đúng một lần thử được đi; thành công đóng mạch,
lỗi mở lại với thời gian gấp đôi (trần `max_open_seconds`). Mạch mở chỉ làm port bỏ qua model đó khi còn model khác
trong chuỗi dự phòng; model cuối cùng vẫn được gọi (retry trong lượt và chờ ngoài lượt của Spec 051 giữ nguyên).

Mỗi process một trạng thái là đủ: mạch chỉ để run sau không tốn cả lượt thử lại một provider đang sập; worker mới học
lại sau vài lần thử. Trạng thái chung giữa process (DB) không đáng thêm một lần ghi mỗi lời gọi model.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

State = Literal["closed", "open", "half_open"]


@dataclass(frozen=True)
class CircuitPolicy:
    failure_threshold: int = 4
    window_seconds: float = 60.0
    open_seconds: float = 30.0
    unusable_open_seconds: float = 300.0
    max_open_seconds: float = 300.0


@dataclass
class _Circuit:
    failures: int = 0
    first_failure: float = 0.0
    opened_at: float | None = None
    open_for: float = 0.0
    probing: bool = False


class CircuitBreaker:
    def __init__(self, policy: CircuitPolicy | None = None, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._policy = policy or CircuitPolicy()
        self._clock = clock
        self._circuits: dict[str, _Circuit] = {}
        self._lock = threading.Lock()

    def state(self, key: str) -> State:
        with self._lock:
            return self._state(self._circuits.get(key))

    def _state(self, circuit: _Circuit | None) -> State:
        if circuit is None or circuit.opened_at is None:
            return "closed"
        if self._clock() - circuit.opened_at < circuit.open_for:
            return "open"
        return "half_open"

    def allow(self, key: str) -> bool:
        """Được gọi model này không: mạch đóng, hoặc nửa mở và chưa có lần thử nào đang chạy (lần thử đó được giữ)."""
        with self._lock:
            circuit = self._circuits.get(key)
            state = self._state(circuit)
            if state == "closed":
                return True
            if state == "open" or circuit is None or circuit.probing:
                return False
            circuit.probing = True
            return True

    def success(self, key: str) -> None:
        with self._lock:
            self._circuits.pop(key, None)

    def failure(self, key: str, *, unusable: bool = False) -> None:
        policy = self._policy
        with self._lock:
            now = self._clock()
            circuit = self._circuits.setdefault(key, _Circuit())
            state = self._state(circuit)
            if state == "half_open" or (state == "open" and circuit.probing):
                circuit.opened_at, circuit.probing = now, False
                circuit.open_for = min(policy.max_open_seconds, max(circuit.open_for * 2, policy.open_seconds))
                return
            if unusable:
                circuit.opened_at, circuit.open_for, circuit.probing = now, policy.unusable_open_seconds, False
                return
            if circuit.failures == 0 or now - circuit.first_failure > policy.window_seconds:
                circuit.failures, circuit.first_failure = 0, now
            circuit.failures += 1
            if circuit.failures >= policy.failure_threshold:
                circuit.opened_at, circuit.open_for, circuit.failures = now, policy.open_seconds, 0

    def release(self, key: str) -> None:
        """Lần thử nửa mở kết thúc không rõ kết quả (lỗi khác loại): cho lần thử khác đi."""
        with self._lock:
            circuit = self._circuits.get(key)
            if circuit is not None:
                circuit.probing = False
