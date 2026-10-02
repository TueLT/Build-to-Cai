"""Ngân sách của run và của cả cây run (Spec 036): phần harness, không phụ thuộc DB hay provider.

Ba loại ngân sách, đều là trần mềm (soft budget):

- **Lượt model** của một run (`CAI_RUN_MAX_MODEL_STEPS`, Template có thể hạ theo agent) và của cả cây
  (`CAI_RUN_TREE_MAX_MODEL_STEPS`).
- **Token** (vào + ra, theo usage provider báo) của một run (`CAI_RUN_MAX_TOKENS`) và của cả cây
  (`CAI_RUN_TREE_MAX_TOKENS`).
- **Thời gian chạy** của cả cây (`CAI_RUN_TREE_MAX_SECONDS`): hợp các khoảng worker đang chạy graph của một run trong
  cây; lúc chờ người (approval, hỏi requester, human task) và lúc nằm trong hàng chờ không tính.

Trước mỗi lượt model, `plan_run`/`plan_tree` quyết định lượt đó là lượt thường, **lượt cuối không tool** (`finalize`:
agent trả kết quả tốt nhất từ phần đã có) hay không được gọi model nữa (platform tự tổng hợp kết quả một phần). Phần
dự trữ của cây (`CAI_RUN_TREE_RESERVE_*`) chỉ run gốc được dùng, để run gốc luôn còn lượt tổng hợp kết quả con.

Token và thời gian không đoán trước được, nên lượt cuối được kích hoạt khi phần còn lại nhỏ hơn chi phí của lượt trước
(context chỉ lớn dần) hoặc đã hết; lượt cuối có thể vượt trần một lượt — đúng nghĩa trần mềm.
"""

import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from harness.runtime.messages import platform_message
from harness.runtime.types import BudgetKind, PartialResult

# Phần còn lại dưới ngưỡng này (tỷ lệ) hoặc ≤ LOW_STEPS lượt thì dòng ngân sách nhắc agent tổng hợp sớm.
LOW_FRACTION = 0.25
LOW_STEPS = 2


@dataclass(frozen=True)
class RunLimits:
    """Trần của một run (đã áp min(env, org, Template)); None = không giới hạn (test)."""

    steps: int | None = None
    tokens: int | None = None


@dataclass(frozen=True)
class TreeLimits:
    """Trần của cả cây run và phần dự trữ cho run gốc. Dự trữ không vượt nửa trần (org hạ trần thấp)."""

    steps: int
    tokens: int | None = None
    seconds: float | None = None
    reserve_steps: int = 0
    reserve_tokens: int = 0
    # Spec 041: trọng số token vào đã cache khi cộng token của cây (`CAI_BUDGET_CACHED_INPUT_WEIGHT`).
    cached_input_weight: float = 1.0

    def step_limit(self, *, root: bool) -> int:
        return self.steps if root else self.steps - min(self.reserve_steps, self.steps // 2)

    def token_limit(self, *, root: bool) -> int | None:
        if self.tokens is None:
            return None
        return self.tokens if root else self.tokens - min(self.reserve_tokens, self.tokens // 2)


@dataclass(frozen=True)
class TreeUsage:
    steps: int = 0
    tokens: int = 0
    active_seconds: float = 0.0


@dataclass(frozen=True)
class RunUsage:
    """Đã dùng trong run trước lượt sắp gọi; `last_*` là chi phí lượt model gần nhất (dự báo lượt tới)."""

    steps: int = 0
    tokens: int = 0
    last_step_tokens: int = 0
    last_step_seconds: float = 0.0


@dataclass(frozen=True)
class Decision:
    """`final`: lượt này là lượt cuối không tool vì ngân sách `final`. `stop`: không gọi model nữa."""

    final: BudgetKind | None = None
    stop: BudgetKind | None = None


def plan_run(limits: RunLimits, usage: RunUsage) -> Decision:
    """Ngân sách của chính run (không side effect)."""
    if limits.steps is not None:
        if usage.steps >= limits.steps:
            return Decision(stop="run_steps")
        if usage.steps + 1 >= limits.steps:
            return Decision(final="run_steps")
    if limits.tokens is not None and _nearly_spent(limits.tokens - usage.tokens, usage.last_step_tokens):
        return Decision(final="run_tokens")
    return Decision()


def plan_tree(limits: TreeLimits, after: TreeUsage | None, *, root: bool, usage: RunUsage) -> Decision:
    """Ngân sách cây sau khi đã thử ghi một lượt (`after` None = cây từ chối lượt này)."""
    if after is None:
        return Decision(stop="tree_steps")
    if after.steps >= limits.step_limit(root=root):
        return Decision(final="tree_steps")
    token_limit = limits.token_limit(root=root)
    if token_limit is not None and _nearly_spent(token_limit - after.tokens, usage.last_step_tokens):
        return Decision(final="tree_tokens")
    if limits.seconds is not None and _nearly_spent(limits.seconds - after.active_seconds, usage.last_step_seconds):
        return Decision(final="tree_time")
    return Decision()


def _nearly_spent(remaining: float, last_cost: float) -> bool:
    return remaining <= 0 or remaining < last_cost


def budget_line(run: RunLimits, usage: RunUsage, tree: TreeLimits | None, after: TreeUsage | None, *,
                root: bool, final_reason: str | None = None) -> str | None:
    """Dòng ngân sách cho context lượt model (máy sinh, không lấy câu chữ Template). None khi không có budget nào."""
    parts: list[str] = []
    low = False

    def add(key: str, left: float, total: float) -> None:
        nonlocal low
        left = max(0, int(left))
        parts.append(platform_message(key, left=str(left), total=str(int(total))))
        if total and left / total <= LOW_FRACTION:
            low = True

    if run.steps is not None:
        left = run.steps - (usage.steps + 1)
        add("budget.part.run_steps", left, run.steps)
        low = low or left <= LOW_STEPS
    if tree is not None and after is not None:
        limit = tree.step_limit(root=root)
        add("budget.part.tree_steps", limit - after.steps, limit)
    if run.tokens is not None:
        add("budget.part.run_tokens", run.tokens - usage.tokens, run.tokens)
    if tree is not None and after is not None:
        token_limit = tree.token_limit(root=root)
        if token_limit is not None:
            add("budget.part.tree_tokens", token_limit - after.tokens, token_limit)
        if tree.seconds is not None:
            add("budget.part.tree_time", tree.seconds - after.active_seconds, tree.seconds)
    if not parts:
        return None
    line = platform_message("budget.line", parts="; ".join(parts))
    if final_reason is not None:
        return f"{line} {platform_message('budget.final_step', reason=final_reason)}"
    return f"{line} {platform_message('budget.low')}" if low else line


def reason_text(partial: PartialResult) -> str:
    key = partial.budget if partial.reason == "budget_exhausted" else partial.reason
    return platform_message(f"budget.reason.{key}")


def budget_partial(kind: BudgetKind) -> PartialResult:
    return PartialResult(reason="budget_exhausted", budget=kind)


# --- Usage token của lượt model: model port báo qua contextvar, graph cộng vào ngân sách ---


@dataclass
class StepUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    # Spec 041: phần của `input_tokens` provider đọc từ prompt cache (Responses API
    # `usage.input_tokens_details.cached_tokens`); đã nằm trong `input_tokens`.
    cached_input_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def weighted(self, cached_weight: float) -> int:
        return weighted_tokens(self.input_tokens, self.output_tokens, self.cached_input_tokens, cached_weight)


def weighted_tokens(input_tokens: int, output_tokens: int, cached_input_tokens: int, cached_weight: float) -> int:
    """Token tính ngân sách (Spec 041 §4): vào chưa cache + vào đã cache × trọng số + ra. Trọng số 1 = như Spec 036."""
    cached = min(max(0, cached_input_tokens), max(0, input_tokens))
    return input_tokens - cached + round(cached * cached_weight) + output_tokens


_USAGE: ContextVar[StepUsage | None] = ContextVar("cai_step_usage", default=None)


@contextmanager
def usage_capture() -> Iterator[StepUsage]:
    """Gom usage token của một lượt model (mọi request provider trong lượt, kể cả lần gọi lại)."""
    usage = StepUsage()
    token = _USAGE.set(usage)
    try:
        yield usage
    finally:
        _USAGE.reset(token)


def report_usage(*, input_tokens: int | None, output_tokens: int | None,
                 cached_input_tokens: int | None = None) -> None:
    """Model port gọi sau mỗi response; ngoài lượt model (không có capture) thì bỏ qua. `cached_input_tokens` là phần
    của `input_tokens` đọc từ prompt cache (Spec 041), không cộng thêm vào token vào."""
    usage = _USAGE.get()
    if usage is None:
        return
    inputs = max(0, int(input_tokens or 0))
    usage.input_tokens += inputs
    usage.output_tokens += max(0, int(output_tokens or 0))
    usage.cached_input_tokens += min(inputs, max(0, int(cached_input_tokens or 0)))


# --- Loop guard: lặp lại đúng lời gọi tool lỗi ---


def tool_error_key(outcome: dict[str, Any], result: dict[str, Any] | None) -> str | None:
    """Khóa của một lời gọi tool lỗi: tool + đối số + lỗi. None khi kết quả không phải lỗi."""
    if not result or result.get("status") != "error":
        return None
    call = {key: value for key, value in outcome.items() if key != "outcome_kind"}
    error = result.get("error") or {"limitations": result.get("limitations", [])}
    raw = json.dumps({"call": call, "error": error}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# --- Bản in-memory của TreeBudgetPort (test, harness không có DB) ---


@dataclass
class _TreeRow:
    steps: int = 0
    tokens: int = 0
    active_seconds: float = 0.0
    active_since: float | None = None
    active_count: int = 0
    run_steps: dict[str, int] = field(default_factory=dict)
    run_tokens: dict[str, int] = field(default_factory=dict)
    run_seconds: dict[str, float] = field(default_factory=dict)
    run_retries: dict[str, int] = field(default_factory=dict)
    run_wait_ms: dict[str, int] = field(default_factory=dict)


class InMemoryTreeBudget:
    """TreeBudgetPort trong bộ nhớ; `root_of(run_id)` trả run gốc, `clock` để test điều khiển thời gian."""

    def __init__(self, limits: TreeLimits, root_of: Callable[[str], str],
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = limits
        self._root_of = root_of
        self._clock = clock
        self._rows: dict[str, _TreeRow] = {}
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return self.limits.steps

    def _row(self, run_id: str) -> _TreeRow:
        return self._rows.setdefault(self._root_of(run_id), _TreeRow())

    def _usage(self, row: _TreeRow) -> TreeUsage:
        active = row.active_seconds
        if row.active_count and row.active_since is not None:
            active += self._clock() - row.active_since
        return TreeUsage(steps=row.steps, tokens=row.tokens, active_seconds=active)

    def consume(self, run_id: str, *, agent_id: str, limit: int) -> TreeUsage | None:
        with self._lock:
            row = self._row(run_id)
            if row.steps >= limit:
                return None
            row.steps += 1
            row.run_steps[run_id] = row.run_steps.get(run_id, 0) + 1
            return self._usage(row)

    def release(self, run_id: str, *, agent_id: str) -> None:
        """Hoàn lượt vừa ghi khi lời gọi lỗi tạm thời (Spec 051 §3): lượt chạy lại không tính hai lần."""
        with self._lock:
            row = self._row(run_id)
            row.steps = max(0, row.steps - 1)
            row.run_steps[run_id] = max(0, row.run_steps.get(run_id, 0) - 1)

    def record_provider_wait(self, run_id: str, *, agent_id: str, retries: int, wait_ms: int) -> None:
        with self._lock:
            row = self._row(run_id)
            row.run_retries[run_id] = row.run_retries.get(run_id, 0) + max(0, retries)
            row.run_wait_ms[run_id] = row.run_wait_ms.get(run_id, 0) + max(0, wait_ms)

    def usage(self, run_id: str) -> TreeUsage:
        with self._lock:
            return self._usage(self._row(run_id))

    def record_tokens(self, run_id: str, *, agent_id: str, input_tokens: int, output_tokens: int,
                      cached_input_tokens: int = 0) -> None:
        weighted = weighted_tokens(input_tokens, output_tokens, cached_input_tokens, self.limits.cached_input_weight)
        with self._lock:
            row = self._row(run_id)
            row.tokens += weighted
            row.run_tokens[run_id] = row.run_tokens.get(run_id, 0) + weighted

    @contextmanager
    def segment(self, run_id: str, *, agent_id: str) -> Iterator[None]:
        started = self._clock()
        with self._lock:
            row = self._row(run_id)
            if row.active_count == 0:
                row.active_since = started
            row.active_count += 1
        try:
            yield
        finally:
            ended = self._clock()
            with self._lock:
                row.active_count -= 1
                row.run_seconds[run_id] = row.run_seconds.get(run_id, 0.0) + (ended - started)
                if row.active_count == 0 and row.active_since is not None:
                    row.active_seconds += ended - row.active_since
                    row.active_since = None

    # Đọc cho test.
    def tree(self, run_id: str) -> _TreeRow:
        return self._row(run_id)
