"""Bước dựng context của một lượt model (mọi Context Builder trước lời gọi provider): kiểm quyền theo lô + span.

`ContextBuildModel` đặt ngoài cùng chuỗi Context Builder, mở phạm vi kiểm quyền của lượt
(`PlatformServices.authorization_step`, Spec 059 áp cho worker): run, run context, viewer, scope và policy chỉ đọc một
lần mỗi lượt; kiểm trùng trong lượt đánh giá và audit một lần. `ContextBuildBoundary` đặt ngay quanh port model, đóng
phạm vi — audit của mọi kiểm quyền trong lượt ghi **một** transaction — rồi mới gọi port, nên bằng chứng audit luôn có
trước lời gọi provider. Lượt dừng trước port (deny → chờ quyền, exception) vẫn đóng phạm vi khi thoát. Không giữ gì
qua lượt: lượt sau đọc lại policy (thu hồi quyền có hiệu lực từ lượt kế tiếp).

Span `context:build` (Spec 038): cùng cha và ngay trước `openai.responses` của lượt; thời lượng dựng context, số lần
kiểm quyền, số dòng audit, số lần lấy policy, thời gian ghi audit. Chỉ đi tới exporter, không lưu ở DB.
"""

import time
from collections.abc import Callable
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from harness.runtime.provider_errors import trace_step
from harness.runtime.types import ModelContext

Trace = Callable[..., None]


class _Build:
    def __init__(self, step: Any, trace: Trace | None, context: ModelContext) -> None:
        self.step = step
        self._trace = trace
        self._inputs = {"run_id": context.run_id, "agent_id": context.agent_id}
        self._started = time.perf_counter()
        self._started_at = datetime.now(timezone.utc)
        self.done = False

    def finish(self, *, reached_model: bool) -> None:
        """Đóng phạm vi kiểm quyền (ghi audit) và ghi span; gọi lại không làm gì."""
        if self.done:
            return
        self.done = True
        writing = time.perf_counter()
        error = None
        try:
            self.step.close()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            now = time.perf_counter()
            trace_step(self._trace, "context:build", self._inputs, {
                "duration_ms": round((now - self._started) * 1000), "audit_write_ms": round((now - writing) * 1000),
                "authorization_checks": self.step.checks, "audit_rows": self.step.audit_rows,
                "policy_loads": self.step.policy_loads, "reached_model": reached_model,
            }, started_at=self._started_at, error=error)


_BUILD: ContextVar[_Build | None] = ContextVar("context_build", default=None)


class ContextBuildModel:
    """Ngoài cùng chuỗi Context Builder: phạm vi kiểm quyền của lượt và span `context:build`."""

    def __init__(self, model, services, *, trace: Trace | None = None) -> None:
        self.model = model
        self._services = services
        self._trace = trace

    def decide(self, context: ModelContext):
        if _BUILD.get() is not None:  # lồng (không có ở worker): phạm vi ngoài đã mở
            return self.model.decide(context)
        with self._services.authorization_step() as step:
            build = _Build(step, self._trace, context)
            token = _BUILD.set(build)
            try:
                return self.model.decide(context)
            finally:
                _BUILD.reset(token)
                build.finish(reached_model=False)  # đã đóng ở ranh giới thì không làm gì


class ContextBuildBoundary:
    """Ngay quanh port model: context đã dựng xong → ghi audit của lượt rồi mới gọi provider."""

    def __init__(self, model) -> None:
        self.model = model

    def decide(self, context: ModelContext):
        build = _BUILD.get()
        if build is not None:
            build.finish(reached_model=True)
        return self.model.decide(context)
