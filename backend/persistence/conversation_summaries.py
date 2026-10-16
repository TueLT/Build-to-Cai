"""Lượt history, bản tóm tắt hội thoại và hàng đợi tóm tắt nền (Spec 055 §7, slice 5; migration 0050).

- `history_turns`: các lượt trước của một (hội thoại, agent đích) theo đúng bộ lọc của `history_for_request` (tin hội
  thoại chính, không câu tiến độ, không mục "Đã tự duyệt", request `finished` cùng agent đích), gom theo request. Không
  kiểm quyền: bên gọi (service history, bộ tóm tắt) tự kiểm theo requester.
- `conversation_summaries`: append-only theo `version`; bản mới nhất có hiệu lực. Lượt có mọi message
  `sequence <= covers_through_sequence` đã được tóm (lượt chạy tuần tự trong một hội thoại nên lượt sau luôn có message
  cuối lớn hơn — kể cả khi tin người dùng của lượt sau được xếp hàng trước câu trả lời của lượt trước).
- `conversation_summary_jobs`: một job mỗi (hội thoại, agent đích); xem `persistence.schema`.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.sources import evidence_refs

from persistence.schema import (
    conversation_summaries, conversation_summary_jobs, messages, run_usage, runs, turn_requests,
)


@dataclass(frozen=True)
class HistoryItem:
    """Một message history của lượt trước; `text` đã gồm report nối dòng như model nhận (Spec 054 §4)."""

    message_id: str
    sequence: int
    author_ref: str
    text: str
    source_refs: tuple[dict[str, Any], ...] = ()
    # Spec 055 §6: tin "xem riêng" (`messages.visibility = 'private'`).
    private: bool = False


@dataclass(frozen=True)
class HistoryTurn:
    request_id: str
    requester_id: str
    enqueue_sequence: int
    items: tuple[HistoryItem, ...] = field(default_factory=tuple)

    @property
    def last_sequence(self) -> int:
        return max(item.sequence for item in self.items)


def history_turns(conn, org_id: str, conversation_id: str, agent_id: str, *,
                  before_enqueue_sequence: int | None = None, requester_id: str | None = None) -> list[HistoryTurn]:
    """Lượt trước (cũ → mới) của agent đích trong hội thoại. `before_enqueue_sequence`: chỉ request xếp hàng trước request
    đó (không nạp request tương lai). `requester_id`: bỏ tin "xem riêng" (Spec 055 §6) của request người khác."""
    from domain.choices import render_choices_text
    from domain.message_report import text_with_report
    from persistence.auto_approvals import is_auto_approval_message
    from persistence.message_kinds import PROGRESS_MESSAGE_PATTERN

    prior_request = func.coalesce(messages.c.request_id, runs.c.request_id)
    columns = [messages.c.message_id, messages.c.sequence, messages.c.author_ref, messages.c.run_id, messages.c.text,
               messages.c.report, messages.c.source_refs, messages.c.visibility, messages.c.choices,
               turn_requests.c.request_id.label("turn_request_id"), turn_requests.c.requester_id,
               turn_requests.c.enqueue_sequence]
    statement = select(*columns).select_from(
        messages.outerjoin(runs, messages.c.run_id == runs.c.run_id)
        # Tin nhắc nhiều agent (Spec 055 §4, sửa đổi 04/10/2026) mở đầu nhiều request: vào lượt của từng agent một lần.
        .join(turn_requests, or_(prior_request == turn_requests.c.request_id,
                                 turn_requests.c.message_id == messages.c.message_id))
    ).where(
        messages.c.org_id == org_id,
        messages.c.conversation_id == conversation_id,
        messages.c.thread_id.is_(None),
        ~messages.c.message_id.like(PROGRESS_MESSAGE_PATTERN),
        turn_requests.c.status == "finished",
        turn_requests.c.target_agent_id == agent_id,
    ).order_by(turn_requests.c.enqueue_sequence, messages.c.sequence)
    if before_enqueue_sequence is not None:
        statement = statement.where(turn_requests.c.enqueue_sequence < before_enqueue_sequence)
    turns: dict[str, HistoryTurn] = {}
    for row in conn.execute(statement):
        if is_auto_approval_message(row.message_id, row.run_id):
            continue
        private = row.visibility == "private"
        if private and requester_id is not None and row.requester_id != requester_id:
            continue
        # Spec 086: câu hỏi trắc nghiệm vào history kèm phương án đánh số (tin chỉ lưu câu dẫn).
        text = text_with_report(render_choices_text(row.text, row.choices) if row.choices else row.text, row.report)
        if not text:
            continue
        item = HistoryItem(message_id=row.message_id, sequence=row.sequence, author_ref=row.author_ref, text=text,
                           # SourceRef thuần: bỏ nút báo cáo của agent con và field hiển thị (sửa đổi Spec 050).
                           source_refs=tuple(evidence_refs(row.source_refs or ())), private=private)
        turn = turns.get(row.turn_request_id) or HistoryTurn(row.turn_request_id, row.requester_id,
                                                              row.enqueue_sequence)
        turns[row.turn_request_id] = HistoryTurn(turn.request_id, turn.requester_id, turn.enqueue_sequence,
                                                 turn.items + (item,))
    return sorted(turns.values(), key=lambda turn: turn.enqueue_sequence)


def private_message_ids(conn, org_id: str, message_ids: set[str]) -> set[str]:
    """Message đang "xem riêng" (Spec 055 §6) trong `message_ids`."""
    if not message_ids:
        return set()
    return set(conn.execute(select(messages.c.message_id).where(
        messages.c.org_id == org_id, messages.c.message_id.in_(sorted(message_ids)),
        messages.c.visibility == "private")).scalars())


# --- Bản tóm tắt ---


@dataclass(frozen=True)
class ConversationSummary:
    org_id: str
    conversation_id: str
    agent_id: str
    version: int
    covers_through_sequence: int
    turns_covered: int
    lines: tuple[dict[str, Any], ...]
    model: str
    created_at: datetime | None = None


def _summary(row) -> ConversationSummary:
    return ConversationSummary(org_id=row.org_id, conversation_id=row.conversation_id, agent_id=row.agent_id,
                               version=row.version, covers_through_sequence=row.covers_through_sequence,
                               turns_covered=row.turns_covered, lines=tuple(row.lines or ()), model=row.model,
                               created_at=row.created_at)


def latest_summary(conn, org_id: str, conversation_id: str, agent_id: str, *,
                   as_of: datetime | None = None) -> ConversationSummary | None:
    """Bản mới nhất; `as_of`: bản mới nhất đã có lúc đó (ước lượng lại history mà một run cũ đã nhận)."""
    statement = select(conversation_summaries).where(
        conversation_summaries.c.org_id == org_id, conversation_summaries.c.conversation_id == conversation_id,
        conversation_summaries.c.agent_id == agent_id)
    if as_of is not None:
        statement = statement.where(conversation_summaries.c.created_at <= as_of)
    row = conn.execute(statement.order_by(conversation_summaries.c.version.desc()).limit(1)).one_or_none()
    return None if row is None else _summary(row)


def conversation_latest_summaries(conn, org_id: str, conversation_id: str) -> list[ConversationSummary]:
    """Bản mới nhất của mỗi agent đích trong hội thoại (mốc "Đã tóm tắt N lượt"), theo `covers_through_sequence`."""
    rows = conn.execute(select(conversation_summaries).where(
        conversation_summaries.c.org_id == org_id, conversation_summaries.c.conversation_id == conversation_id)
        .distinct(conversation_summaries.c.agent_id)
        .order_by(conversation_summaries.c.agent_id, conversation_summaries.c.version.desc())).all()
    return sorted((_summary(row) for row in rows), key=lambda item: (item.covers_through_sequence, item.agent_id))


def insert_summary(conn, *, org_id: str, conversation_id: str, agent_id: str, covers_through_sequence: int,
                   turns_covered: int, lines: list[dict[str, Any]], model: str) -> ConversationSummary:
    """Ghi version kế tiếp (append-only). Hai bên cùng ghi một version → lỗi khóa chính, bên sau ghi lại ở lần sau."""
    previous = conn.execute(select(func.max(conversation_summaries.c.version)).where(
        conversation_summaries.c.org_id == org_id, conversation_summaries.c.conversation_id == conversation_id,
        conversation_summaries.c.agent_id == agent_id)).scalar_one_or_none() or 0
    row = conn.execute(conversation_summaries.insert().values(
        org_id=org_id, conversation_id=conversation_id, agent_id=agent_id, version=previous + 1,
        covers_through_sequence=covers_through_sequence, turns_covered=turns_covered, lines=lines, model=model,
    ).returning(conversation_summaries)).one()
    return _summary(row)


def last_measured_turn(conn, org_id: str, conversation_id: str, agent_id: str) -> Any | None:
    """Request đã xong gần nhất của agent đích có token vào đo được ở lời gọi model đầu của run gốc: `(enqueue_sequence,
    requester_id, run_created_at, first_input_tokens)`."""
    return conn.execute(
        select(turn_requests.c.enqueue_sequence, turn_requests.c.requester_id, runs.c.created_at.label("run_created_at"),
               run_usage.c.first_input_tokens)
        .select_from(turn_requests.join(runs, runs.c.run_id == turn_requests.c.run_id)
                     .join(run_usage, run_usage.c.run_id == runs.c.run_id))
        .where(turn_requests.c.org_id == org_id, turn_requests.c.conversation_id == conversation_id,
               turn_requests.c.target_agent_id == agent_id, turn_requests.c.status == "finished",
               run_usage.c.first_input_tokens.is_not(None))
        .order_by(turn_requests.c.enqueue_sequence.desc()).limit(1)).one_or_none()


# --- Hàng đợi tóm tắt nền ---


def _job_key(org_id: str, conversation_id: str, agent_id: str):
    return (conversation_summary_jobs.c.org_id == org_id,
            conversation_summary_jobs.c.conversation_id == conversation_id,
            conversation_summary_jobs.c.agent_id == agent_id)


def enqueue_job(conn, org_id: str, conversation_id: str, agent_id: str) -> None:
    """Xếp job (idempotent): job đang chờ/chạy giữ nguyên; job đã park (`failed`) được mở lại từ đầu."""
    statement = pg_insert(conversation_summary_jobs).values(org_id=org_id, conversation_id=conversation_id,
                                                            agent_id=agent_id, status="queued")
    conn.execute(statement.on_conflict_do_update(
        index_elements=[conversation_summary_jobs.c.org_id, conversation_summary_jobs.c.conversation_id,
                        conversation_summary_jobs.c.agent_id],
        set_={"status": "queued", "attempts": 0, "next_attempt_at": None, "failure_code": None,
              "lease_expires_at": None, "updated_at": func.now()},
        where=conversation_summary_jobs.c.status == "failed"))


def claim_next_job(conn, *, lease_seconds: float, org_id: str | None = None) -> Any | None:
    """Nhận một job tới giờ (hoặc `running` có lease hết hạn — worker chết); SKIP LOCKED giữa nhiều worker."""
    due = or_(and_(conversation_summary_jobs.c.status == "queued",
                   or_(conversation_summary_jobs.c.next_attempt_at.is_(None),
                       conversation_summary_jobs.c.next_attempt_at <= func.now())),
              and_(conversation_summary_jobs.c.status == "running",
                   conversation_summary_jobs.c.lease_expires_at < func.now()))
    pick = select(conversation_summary_jobs.c.org_id, conversation_summary_jobs.c.conversation_id,
                  conversation_summary_jobs.c.agent_id).where(due)
    if org_id is not None:
        pick = pick.where(conversation_summary_jobs.c.org_id == org_id)
    row = conn.execute(pick.order_by(conversation_summary_jobs.c.updated_at).limit(1)
                       .with_for_update(skip_locked=True)).one_or_none()
    if row is None:
        return None
    return conn.execute(update(conversation_summary_jobs).where(*_job_key(*row)).values(
        status="running", attempts=conversation_summary_jobs.c.attempts + 1,
        lease_expires_at=func.now() + timedelta(seconds=lease_seconds), updated_at=func.now(),
    ).returning(conversation_summary_jobs)).one()


def claim_job(conn, org_id: str, conversation_id: str, agent_id: str, *, lease_seconds: float) -> Any | None:
    """Lượt đang chờ tóm tắt (vượt ngưỡng cứng) nhận job của chính nó, tạo nếu chưa có. None = worker khác đang chạy job
    này (lease còn hạn): bên gọi chờ job đó xong."""
    lease = func.now() + timedelta(seconds=lease_seconds)
    statement = pg_insert(conversation_summary_jobs).values(
        org_id=org_id, conversation_id=conversation_id, agent_id=agent_id, status="running", attempts=1,
        lease_expires_at=lease)
    return conn.execute(statement.on_conflict_do_update(
        index_elements=[conversation_summary_jobs.c.org_id, conversation_summary_jobs.c.conversation_id,
                        conversation_summary_jobs.c.agent_id],
        set_={"status": "running", "attempts": conversation_summary_jobs.c.attempts + 1, "lease_expires_at": lease,
              "next_attempt_at": None, "failure_code": None, "updated_at": func.now()},
        where=or_(conversation_summary_jobs.c.status != "running",
                  conversation_summary_jobs.c.lease_expires_at < func.now()),
    ).returning(conversation_summary_jobs)).one_or_none()


def job_row(conn, org_id: str, conversation_id: str, agent_id: str) -> Any | None:
    return conn.execute(select(conversation_summary_jobs).where(
        *_job_key(org_id, conversation_id, agent_id))).one_or_none()


def finish_job(conn, org_id: str, conversation_id: str, agent_id: str) -> None:
    conn.execute(delete(conversation_summary_jobs).where(*_job_key(org_id, conversation_id, agent_id)))


def retry_job_later(conn, org_id: str, conversation_id: str, agent_id: str, *, seconds: float) -> None:
    conn.execute(update(conversation_summary_jobs).where(*_job_key(org_id, conversation_id, agent_id)).values(
        status="queued", lease_expires_at=None, next_attempt_at=func.now() + timedelta(seconds=seconds),
        updated_at=func.now()))


def park_job(conn, org_id: str, conversation_id: str, agent_id: str, failure_code: str) -> None:
    conn.execute(update(conversation_summary_jobs).where(*_job_key(org_id, conversation_id, agent_id)).values(
        status="failed", lease_expires_at=None, next_attempt_at=None, failure_code=failure_code,
        updated_at=func.now()))


def summarizing_pairs(conn, org_id: str, conversation_id: str) -> set[str]:
    """Agent đích đang có job tóm tắt chạy (lease còn hạn) trong hội thoại — web hiện "Đang tóm tắt hội thoại…"."""
    return set(conn.execute(select(conversation_summary_jobs.c.agent_id).where(
        conversation_summary_jobs.c.org_id == org_id, conversation_summary_jobs.c.conversation_id == conversation_id,
        conversation_summary_jobs.c.status == "running",
        conversation_summary_jobs.c.lease_expires_at >= func.now())).scalars())
