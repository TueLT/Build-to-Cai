"""Điều phối tóm tắt hội thoại (Spec 055 §7, slice 5): khi nào tóm, chờ tóm, lưu, retry/park.

Worker gọi ba điểm (quyết định và cách ước lượng: `task_services.history_compaction`):

- `prepare(request_id)` — **đầu lượt**, trước khi dựng history: ước lượng tổng input; ≤ ngưỡng cứng → trả `HistoryBudget`
  (history = bản tóm tắt + lượt sau nó, không trần cũ); > cứng → **chờ** tóm tắt ngay trong lượt (job của (hội thoại, agent
  đích) chuyển `running`, web hiện "Đang tóm tắt hội thoại…"). Tóm tắt lỗi tạm thời → thử lại theo lịch Spec 051
  (`CAI_MODEL_BACKOFF_SCHEDULE_SECONDS`, chờ trong lượt; heartbeat giữ lease, kiểm fence giữa các lần chờ); vẫn lỗi → gửi
  history đầy đủ nếu vừa trần input thật của model, không thì `HistoryTooLong` (request lỗi `history_too_long`).
  None = không bật được (model không khai `context_window_tokens`): worker dùng history theo trần cũ.
- `after_turn(request_id)` — **sau lượt**: ước lượng lượt kế tiếp > ngưỡng mềm → xếp job tóm tắt nền.
- `run_jobs()` — vòng nền của worker: nhận job tới giờ, tóm, lưu; lỗi tạm thời → `queued` lại sau phần tử kế tiếp của lịch;
  hết lịch hoặc lỗi xác định → park (`failed`, lượt sau gửi đầy đủ tới trần thật). Job nhận lại khi lease hết hạn.

Không bao giờ cắt lượt cũ: tin gốc vẫn trong `messages`/audit; bản tóm tắt chỉ thay phần gửi model.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, select

from harness.coordination.history_summarizer import SummarizerPort, SummaryFailed, SummaryInput
from harness.runtime.metering import metering_scope
from harness.runtime.provider_errors import ProviderUnavailable
from persistence.conversation_summaries import (
    claim_job, claim_next_job, finish_job, history_turns, insert_summary, job_row, last_measured_turn,
    latest_summary, park_job, retry_job_later, enqueue_job,
)
from persistence.lease_fence import LeaseLost, current as current_fence
from persistence.model_settings import current_model_settings
from persistence.outbox import append_event
from persistence.schema import turn_requests
from persistence.source_handles import conversation_handles
from task_services.history_compaction import (
    HistoryBudget, HistoryEstimate, estimate, estimate_tokens, fits_model, history_chars, needs_background_summary,
    start_decision, turn_tokens, turns_to_summarize,
)
from task_services.org_context import acting_in_org

logger = logging.getLogger("cai.history_compactor")

PROVIDER_UNAVAILABLE = "provider_unavailable"
SUMMARY_FAILED = "summary_failed"
# Một lần gọi bộ tóm tắt nhận tối đa phần này trần input của model tóm tắt (phần còn lại cho JSON, instructions, output).
SUMMARIZER_INPUT_RATIO = 0.5


class HistoryTooLong(Exception):
    """History đầy đủ vượt trần input thật của model và không tóm tắt được: request lỗi `history_too_long`."""


@dataclass(frozen=True)
class ModelWindow:
    """`context_window_tokens` / `max_input_tokens` (không khai = cửa sổ) của model agent dùng (`configs/models.json`)."""

    window_tokens: int
    input_limit_tokens: int


class HistoryCompactor:
    def __init__(self, engine: Engine, *, summarizer: SummarizerPort | None,
                 window_of: Callable[[str, str], ModelWindow | None],
                 backoff_schedule: tuple[float, ...] = (30.0, 30.0, 30.0), lease_seconds: float = 600,
                 summarizer_input_tokens: int | None = None, sleep: Callable[[float], None] = time.sleep,
                 wait_poll_seconds: float = 1.0, org_id: str | None = None) -> None:
        self._engine = engine
        self._summarizer = summarizer
        self._window_of = window_of
        self._schedule = tuple(backoff_schedule)
        self._lease_seconds = lease_seconds
        self._chunk_tokens = (int(summarizer_input_tokens * SUMMARIZER_INPUT_RATIO)
                              if summarizer_input_tokens else None)
        self._sleep = sleep
        self._poll = wait_poll_seconds
        self._org_id = org_id

    # --- Ngân sách và ước lượng ---

    def budget(self, org_id: str, conversation_id: str, agent_id: str) -> HistoryBudget | None:
        try:
            window = self._window_of(org_id, agent_id)
        except Exception:  # noqa: BLE001 — không biết cửa sổ: history theo trần cũ, không làm hỏng lượt
            logger.warning("không xác định được cửa sổ context của agent %s (org %s)", agent_id, org_id, exc_info=True)
            window = None
        if window is None:
            return None
        with self._engine.connect() as conn:
            settings = current_model_settings(conn, org_id)
            overhead = self._overhead(conn, org_id, conversation_id, agent_id)
        return HistoryBudget(window_tokens=window.window_tokens, input_limit_tokens=window.input_limit_tokens,
                             soft_pct=settings.compaction_soft_pct, hard_pct=settings.compaction_hard_pct,
                             overhead_tokens=overhead)

    def _overhead(self, conn, org_id: str, conversation_id: str, agent_id: str) -> int:
        """Phần cố định (system + tools + thẻ outline + objective) = token vào đo ở lời gọi model đầu của run gốc lượt
        gần nhất − ước lượng history run đó đã nhận (lượt trước request đó + bản tóm tắt đã có lúc run được tạo)."""
        measured = last_measured_turn(conn, org_id, conversation_id, agent_id)
        if measured is None:
            return 0
        turns = history_turns(conn, org_id, conversation_id, agent_id,
                              before_enqueue_sequence=measured.enqueue_sequence, requester_id=measured.requester_id)
        summary = latest_summary(conn, org_id, conversation_id, agent_id, as_of=measured.run_created_at)
        handles = conversation_handles(conn, org_id, conversation_id)
        sent = estimate(turns, summary, handles, overhead_tokens=0)
        return max(0, int(measured.first_input_tokens) - sent.history_tokens)

    def _estimate(self, org_id: str, conversation_id: str, agent_id: str, budget: HistoryBudget, *,
                  before_enqueue_sequence: int | None = None) -> HistoryEstimate:
        with self._engine.connect() as conn:
            turns = history_turns(conn, org_id, conversation_id, agent_id,
                                  before_enqueue_sequence=before_enqueue_sequence)
            summary = latest_summary(conn, org_id, conversation_id, agent_id)
            handles = conversation_handles(conn, org_id, conversation_id)
        return estimate(turns, summary, handles, overhead_tokens=budget.overhead_tokens)

    def _request(self, request_id: str) -> Any:
        with self._engine.connect() as conn:
            return conn.execute(select(turn_requests).where(turn_requests.c.request_id == request_id)).one()

    # --- Sau lượt / đầu lượt ---

    def after_turn(self, request_id: str) -> bool:
        """Lượt đã xong: lượt kế tiếp của (hội thoại, agent đích) vượt ngưỡng mềm → xếp job nền. True nếu đã xếp."""
        request = self._request(request_id)
        if request.status != "finished":
            return False
        org, conversation, agent = request.org_id, request.conversation_id, request.target_agent_id
        budget = self.budget(org, conversation, agent)
        if budget is None:
            return False
        current = self._estimate(org, conversation, agent, budget)
        if not needs_background_summary(current, budget):
            return False
        with self._engine.begin() as conn:
            enqueue_job(conn, org, conversation, agent)
        logger.info("hội thoại %s (agent %s): ước lượng %s token > ngưỡng mềm %s, xếp tóm tắt nền", conversation, agent,
                    current.total_tokens, budget.soft_tokens)
        return True

    def prepare(self, request_id: str) -> HistoryBudget | None:
        """Đầu lượt (xem docstring module). Raise `HistoryTooLong`/`LeaseLost`."""
        request = self._request(request_id)
        org, conversation, agent = request.org_id, request.conversation_id, request.target_agent_id
        budget = self.budget(org, conversation, agent)
        if budget is None:
            return None
        current = self._estimate(org, conversation, agent, budget, before_enqueue_sequence=request.enqueue_sequence)
        if start_decision(current, budget) == "send":
            return budget
        logger.info("request %s: ước lượng %s token > ngưỡng cứng %s, chờ tóm tắt hội thoại", request_id,
                    current.total_tokens, budget.hard_tokens)
        self._summarize_blocking(request)
        current = self._estimate(org, conversation, agent, budget, before_enqueue_sequence=request.enqueue_sequence)
        if start_decision(current, budget) == "send":
            return budget
        if fits_model(current, budget):
            logger.warning("request %s: chưa tóm tắt được, gửi history đầy đủ %s token (trần input %s)", request_id,
                           current.total_tokens, budget.input_limit_tokens)
            return budget
        raise HistoryTooLong(request_id)

    def _summarize_blocking(self, request: Any) -> bool:
        """Tóm ngay trong lượt; True nếu xong. Worker khác đang chạy job này → chờ nó (tối đa một lease)."""
        org, conversation, agent = request.org_id, request.conversation_id, request.target_agent_id
        deadline = time.monotonic() + self._lease_seconds
        while True:
            with self._engine.begin() as conn:
                claimed = claim_job(conn, org, conversation, agent, lease_seconds=self._lease_seconds)
                if claimed is not None:
                    self._touch(conn, request)
            if claimed is not None:
                break
            self._wait(self._poll)
            with self._engine.connect() as conn:
                other = job_row(conn, org, conversation, agent)
            if other is None:
                return True  # worker khác đã tóm xong
            if other.status == "failed" or time.monotonic() > deadline:
                return False
        try:
            for wait in (*self._schedule, None):
                try:
                    self._summarize(org, conversation, agent)
                except ProviderUnavailable:
                    if wait is None:
                        break
                    logger.warning("tóm tắt hội thoại %s: provider không phản hồi, thử lại sau %ss", conversation, wait)
                    self._wait(wait)
                    continue
                except (SummaryFailed, Exception) as exc:  # noqa: BLE001 — lỗi xác định: park, lượt gửi đầy đủ nếu vừa
                    if isinstance(exc, LeaseLost):
                        raise
                    logger.warning("tóm tắt hội thoại %s lỗi: %s", conversation, exc, exc_info=True)
                    with self._engine.begin() as conn:
                        park_job(conn, org, conversation, agent, SUMMARY_FAILED)
                    return False
                with self._engine.begin() as conn:
                    finish_job(conn, org, conversation, agent)
                return True
            with self._engine.begin() as conn:
                park_job(conn, org, conversation, agent, PROVIDER_UNAVAILABLE)
            return False
        finally:
            with self._engine.begin() as conn:
                self._touch(conn, request)

    def _wait(self, seconds: float) -> None:
        """Chờ trong lượt theo nhịp ≤ 1 giây; mất lease (heartbeat báo) → `LeaseLost` như mọi điểm kiểm của lượt."""
        remaining = max(0.0, seconds)
        while True:
            fence = current_fence()
            if fence is not None and fence.lost:
                raise LeaseLost(fence.request_id, fence.token)
            if remaining <= 0:
                return
            step = min(1.0, remaining)
            self._sleep(step)
            remaining -= step

    @staticmethod
    def _touch(conn, request: Any) -> None:
        """Event `request.status_changed` (status không đổi) để web đọc lại request (`summarizing`) và bản tóm tắt."""
        append_event(conn, org_id=request.org_id, aggregate_type="request", aggregate_id=request.request_id,
                     aggregate_version=request.version, event_type="request.status_changed",
                     payload={"request_id": request.request_id, "conversation_id": request.conversation_id,
                              "status": request.status},
                     audience={"conversation_id": request.conversation_id}, correlation_id=request.request_id)

    # --- Job nền ---

    def run_jobs(self, limit: int = 1) -> int:
        """Chạy tối đa `limit` job tới giờ; trả số job đã nhận. Lỗi của job không lan ra vòng worker."""
        processed = 0
        while processed < limit:
            with self._engine.begin() as conn:
                job = claim_next_job(conn, lease_seconds=self._lease_seconds, org_id=self._org_id)
            if job is None:
                break
            processed += 1
            key = (job.org_id, job.conversation_id, job.agent_id)
            try:
                with acting_in_org(job.org_id):
                    self._summarize(*key)
            except ProviderUnavailable:
                with self._engine.begin() as conn:
                    if job.attempts <= len(self._schedule):
                        retry_job_later(conn, *key, seconds=self._schedule[job.attempts - 1])
                    else:
                        park_job(conn, *key, PROVIDER_UNAVAILABLE)
                continue
            except Exception:  # noqa: BLE001 — lỗi xác định: park, lượt sau gửi đầy đủ tới trần thật của model
                logger.exception("tóm tắt hội thoại %s (agent %s) lỗi; park job", job.conversation_id, job.agent_id)
                with self._engine.begin() as conn:
                    park_job(conn, *key, SUMMARY_FAILED)
                continue
            with self._engine.begin() as conn:
                finish_job(conn, *key)
                latest = conn.execute(select(turn_requests).where(
                    turn_requests.c.org_id == job.org_id, turn_requests.c.conversation_id == job.conversation_id,
                    turn_requests.c.target_agent_id == job.agent_id)
                    .order_by(turn_requests.c.enqueue_sequence.desc()).limit(1)).one_or_none()
                if latest is not None:
                    self._touch(conn, latest)  # web hiện mốc "Đã tóm tắt…" không cần đợi lượt sau
        return processed

    # --- Tóm tắt ---

    def _summarize(self, org_id: str, conversation_id: str, agent_id: str) -> None:
        """Tóm các lượt cũ nhất cho tới khi phần còn lại dưới ngưỡng mềm; bản mới gộp bản cũ. Raise `ProviderUnavailable`
        (lỗi tạm thời hết retry trong lượt) hoặc lỗi khác (xác định)."""
        if self._summarizer is None:
            raise SummaryFailed("summarizer_unavailable")
        budget = self.budget(org_id, conversation_id, agent_id)
        if budget is None:
            raise SummaryFailed("context_window_unknown")
        with self._engine.connect() as conn:
            turns = history_turns(conn, org_id, conversation_id, agent_id)
            summary = latest_summary(conn, org_id, conversation_id, agent_id)
            handles = conversation_handles(conn, org_id, conversation_id)
        current = estimate(turns, summary, handles, overhead_tokens=budget.overhead_tokens)
        count = turns_to_summarize(current, budget, handles)
        if count == 0:
            return
        chosen = list(current.turns[:count])
        lines = [dict(line) for line in summary.lines] if summary is not None else []
        model = summary.model if summary is not None else ""
        for chunk in self._chunks(lines, chosen, handles):
            # Spec 122 §1: usage của bộ tóm tắt tính cho org và agent của hội thoại (không gắn run).
            with metering_scope(org_id=org_id, agent_id=agent_id, purpose="summary"):
                result = self._summarizer.summarize(SummaryInput(previous_lines=tuple(lines), turns=tuple(chunk),
                                                                 handles=handles))
            lines, model = result.lines, result.model
        with self._engine.begin() as conn:
            latest = latest_summary(conn, org_id, conversation_id, agent_id)
            if (latest.version if latest else 0) != (summary.version if summary else 0):
                return  # bên khác vừa ghi bản mới hơn (lượt chờ + job nền cùng lúc): giữ bản đó
            insert_summary(conn, org_id=org_id, conversation_id=conversation_id, agent_id=agent_id,
                           covers_through_sequence=chosen[-1].last_sequence,
                           turns_covered=(summary.turns_covered if summary else 0) + count, lines=lines, model=model)
        logger.info("hội thoại %s (agent %s): đã tóm %s lượt (%s dòng)", conversation_id, agent_id, count, len(lines))

    def _chunks(self, lines: list[dict[str, Any]], turns: list[Any], handles: dict[str, str]) -> list[list[Any]]:
        """Chia các lượt cần tóm thành lần gọi vừa trần input của model tóm tắt (mỗi lần gộp bản tóm tắt của lần trước).
        Không biết trần → một lần gọi."""
        if self._chunk_tokens is None:
            return [turns]
        base = estimate_tokens(history_chars(lines, [], handles))
        chunks: list[list[Any]] = [[]]
        used = base
        for turn, cost in zip(turns, turn_tokens(turns, handles)):
            if chunks[-1] and used + cost > self._chunk_tokens:
                chunks.append([])
                used = base
            chunks[-1].append(turn)
            used += cost
        return chunks
