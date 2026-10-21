"""Dòng hoạt động của run trên PostgreSQL (Spec 025): bảng `run_steps` + event outbox cùng transaction.

`PgRunActivity` là `ActivityPort` của worker:

- Mỗi bước (lượt model, lời gọi tool, lần chạy code, việc giao cho agent con) là một dòng `run_steps` với `step_id`
  tất định (`<run_id>:step:<n>`, `<run_id>:tool:<n>`, `<run_id>:sandbox:<call_id>`, `<run_id>:delegation:<assignment>`),
  ghi bằng upsert nên lượt worker chạy lại một node (sau crash, sau khi chờ quyền) ghi đè đúng dòng đó.
- Cùng transaction ghi event outbox (`run.step_started`, `run.step_finished`, `tool.call_started`, `tool.call_finished`,
  `sandbox.exec`, `assignment.dispatched`) cho audience là conversation của run gốc (run không thuộc conversation chỉ
  lưu dòng, không phát event). Event chỉ mang ref + dữ liệu rút gọn; web đọc lại qua `GET /runs/{run_id}/activity`.
- Event commit xong thì gán `delivery_seq` ngay (`after_commit`, thường là `OutboxDispatcher.dispatch_once`): vòng
  worker chỉ phát outbox giữa các lượt xử lý, mà một run có thể chạy nhiều phút, nên không phát ngay thì người xem
  phải đợi run xong mới thấy các bước.
- Câu tiến độ (Spec 054 §3b): `progress_noted` ghi message `progress` vào hội thoại của run gốc, cùng transaction với
  `message.created`. Spec 055 §2: câu của run con là tin giữa agent — `thread_id` = assignment của run con,
  `addressed_to` = agent cha.
- Tin giao việc (Spec 055 §2): `delegation_dispatched` ghi thêm message `msg:<run cha>:delegation:<assignment>` (tác giả
  agent cha → @con, chữ = objective) cùng transaction với `assignment.dispatched`.
- Tóm tắt suy nghĩ: `open_reasoning` trả `ReasoningCapture` (None khi `CAI_REASONING_SUMMARY=off`); delta đi ra
  NOTIFY (`run.reasoning_delta`, không lưu, không replay) qua kênh của Spec 021; bản đầy đủ (cắt theo
  `CAI_REASONING_SUMMARY_MAX_CHARS`) lưu vào `run_steps.reasoning_summary` khi bước xong.

Mọi lỗi ở đây do graph bắt (`safely`): dòng hoạt động không bao giờ làm hỏng run.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from harness.runtime.activity import (
    OBJECTIVE_PREVIEW_CHARS, ReasoningCapture, first_code_line, truncate,
)
from harness.runtime.budget import weighted_tokens
from persistence.app_links import sanitize_message_links
from persistence.answer_stream import DEFAULT_FLUSH_SECONDS, REASONING_DELTA_FRAME, PgAnswerSink
from persistence.outbox import append_event
from persistence.message_kinds import agent_ref, delegation_message_id, progress_message_id
from persistence.schema import (
    assignments, conversations, messages, run_steps, run_tree_budgets, runs, sandbox_executions,
)

logger = logging.getLogger("cai.activity")

_RUN_META = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, conversation_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, r.conversation_id, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT run_id AS root_run_id, org_id, conversation_id FROM chain WHERE parent_run_id IS NULL
    """
)


@dataclass(frozen=True)
class RunMeta:
    org_id: str
    root_run_id: str
    conversation_id: str | None


def model_step_id(run_id: str, step_no: int) -> str:
    return f"{run_id}:step:{step_no}"


def tool_step_id(run_id: str, step_no: int, call_index: int = 0) -> str:
    """Lời gọi đầu của lượt giữ khóa cũ; lời gọi song song sau đó (Spec 062 D19) thêm vị trí trong lô."""
    return f"{run_id}:tool:{step_no}" if not call_index else f"{run_id}:tool:{step_no}:{call_index}"


class PgRunActivity:
    """`ActivityPort` bền. `tree_budget`: trần lượt model của cả cây (hiển thị "6/48 bước"); `tree_token_budget`: trần
    token của cả cây (Spec 036, hiển thị "120k/1,2M token"; None = không hiển thị).

    `reasoning_max_chars` None = tắt tóm tắt suy nghĩ. `stream_reasoning`: phát delta tóm tắt qua NOTIFY (False thì
    chỉ lưu bản đầy đủ khi bước xong).
    """

    def __init__(self, engine: Engine, *, tree_budget: int | None, reasoning_max_chars: int | None,
                 stream_reasoning: bool = True, after_commit: Callable[[], Any] | None = None,
                 flush_seconds: float = DEFAULT_FLUSH_SECONDS, tree_token_budget: int | None = None,
                 cached_input_weight: float = 1.0) -> None:
        self._engine = engine
        self._cached_input_weight = cached_input_weight
        self._tree_budget = tree_budget
        self._tree_token_budget = tree_token_budget
        self._reasoning_max_chars = reasoning_max_chars
        self._stream_reasoning = stream_reasoning
        self._after_commit = after_commit
        self._flush_seconds = flush_seconds
        self._meta: dict[str, RunMeta] = {}
        self._lock = threading.Lock()

    # --- Tra cứu ---

    def _run_meta(self, conn: Connection, run_id: str) -> RunMeta:
        with self._lock:
            cached = self._meta.get(run_id)
        if cached is not None:
            return cached
        row = conn.execute(_RUN_META, {"run_id": run_id}).first()
        if row is None:
            raise KeyError(f"run {run_id} không nối được về run gốc")
        meta = RunMeta(org_id=row.org_id, root_run_id=row.root_run_id, conversation_id=row.conversation_id)
        with self._lock:
            if len(self._meta) > 10_000:
                self._meta.clear()
            self._meta[run_id] = meta
        return meta

    # --- Ghi dòng + event ---

    def _upsert(self, conn: Connection, meta: RunMeta, *, step_id: str, run_id: str, agent_id: str, kind: str,
                step_no: int | None, status: str, detail: dict[str, Any], finished: bool = False,
                duration_ms: int | None = None) -> int:
        values = dict(step_id=step_id, org_id=meta.org_id, root_run_id=meta.root_run_id, run_id=run_id,
                      agent_id=agent_id, kind=kind, step_no=step_no, status=status, detail=detail,
                      duration_ms=duration_ms)
        if finished:
            values["finished_at"] = func.now()
        statement = pg_insert(run_steps).values(**values)
        # Chạy lại cùng bước: làm mới dòng (bắt đầu lại), giữ `created_seq` (thứ tự) và tăng version.
        statement = statement.on_conflict_do_update(
            index_elements=[run_steps.c.step_id],
            set_={"status": status, "detail": detail, "outcome_kind": None, "reasoning_summary": None,
                  "started_at": func.now(), "finished_at": func.now() if finished else None,
                  "duration_ms": duration_ms, "version": run_steps.c.version + 1, "updated_at": func.now()},
        ).returning(run_steps.c.version)
        return int(conn.execute(statement).scalar_one())

    def _finish(self, conn: Connection, step_id: str, **changes: Any) -> tuple[int, dict[str, Any]] | None:
        row = conn.execute(
            update(run_steps).where(run_steps.c.step_id == step_id)
            .values(**changes, finished_at=func.now(), version=run_steps.c.version + 1, updated_at=func.now())
            .returning(run_steps.c.version, run_steps.c.detail)).first()
        return None if row is None else (int(row.version), dict(row.detail or {}))

    def _event(self, conn: Connection, meta: RunMeta, *, step_id: str, version: int, event_type: str,
               payload: dict[str, Any]) -> None:
        if not meta.conversation_id:
            return  # run không thuộc conversation: không có audience đọc được, chỉ lưu dòng
        append_event(
            conn, org_id=meta.org_id, aggregate_type="run_step", aggregate_id=step_id, aggregate_version=version,
            event_type=event_type, payload={"step_id": step_id, "root_run_id": meta.root_run_id, **payload},
            audience={"conversation_id": meta.conversation_id}, correlation_id=meta.root_run_id,
        )

    def _write(self, run_id: str, write: Callable[[Connection, RunMeta], None]) -> None:
        with self._engine.begin() as conn:
            write(conn, self._run_meta(conn, run_id))
        if self._after_commit is not None:
            try:
                self._after_commit()
            except Exception:  # vòng worker sẽ phát ở lượt kế
                logger.warning("không phát ngay được event dòng hoạt động", exc_info=True)

    # --- ActivityPort ---

    def open_reasoning(self, *, run_id: str, step_no: int) -> ReasoningCapture | None:
        if self._reasoning_max_chars is None:
            return None
        publish = None
        if self._stream_reasoning:
            with self._engine.connect() as conn:
                meta = self._run_meta(conn, run_id)
            if meta.conversation_id:
                publish = PgAnswerSink(
                    self._engine, org_id=meta.org_id, conversation_id=meta.conversation_id, run_id=run_id,
                    flush_seconds=self._flush_seconds,
                    extra={"frame": REASONING_DELTA_FRAME, "root_run_id": meta.root_run_id, "step_no": step_no})
        return ReasoningCapture(max_chars=self._reasoning_max_chars, publish=publish)

    def step_started(self, *, run_id: str, agent_id: str, step_no: int, reasoning: bool) -> None:
        step_id = model_step_id(run_id, step_no)

        def write(conn: Connection, meta: RunMeta) -> None:
            used = conn.execute(select(
                run_tree_budgets.c.model_steps, run_tree_budgets.c.input_tokens, run_tree_budgets.c.output_tokens,
                run_tree_budgets.c.cached_input_tokens).where(
                run_tree_budgets.c.root_run_id == meta.root_run_id)).first()
            detail = {"tree_steps_used": int(used.model_steps) if used else 0, "tree_budget": self._tree_budget,
                      "reasoning": reasoning}
            if self._tree_token_budget is not None:
                # Spec 036: token cả cây đã dùng trước bước này / trần token của cây. Spec 041: token tính ngân sách
                # (token vào đã cache nhân trọng số), cùng đơn vị với trần.
                tokens = weighted_tokens(int(used.input_tokens), int(used.output_tokens), int(used.cached_input_tokens),
                                         self._cached_input_weight) if used else 0
                detail |= {"tree_tokens_used": tokens, "tree_token_budget": self._tree_token_budget}
            version = self._upsert(conn, meta, step_id=step_id, run_id=run_id, agent_id=agent_id, kind="model_step",
                                   step_no=step_no, status="running", detail=detail)
            self._event(conn, meta, step_id=step_id, version=version, event_type="run.step_started",
                        payload={"run_id": run_id, "agent_id": agent_id, "step_no": step_no, **detail})

        self._write(run_id, write)

    def step_finished(self, *, run_id: str, agent_id: str, step_no: int, outcome_kind: str, duration_ms: int,
                      reasoning_summary: str | None) -> None:
        step_id = model_step_id(run_id, step_no)
        if reasoning_summary is not None and self._reasoning_max_chars is not None:
            reasoning_summary = truncate(reasoning_summary, self._reasoning_max_chars)

        def write(conn: Connection, meta: RunMeta) -> None:
            finished = self._finish(conn, step_id, status="error" if outcome_kind == "failed" else "ok",
                                    outcome_kind=outcome_kind, duration_ms=duration_ms,
                                    reasoning_summary=reasoning_summary)
            if finished is None:
                return
            self._event(conn, meta, step_id=step_id, version=finished[0], event_type="run.step_finished",
                        payload={"run_id": run_id, "agent_id": agent_id, "step_no": step_no,
                                 "outcome_kind": outcome_kind, "duration_ms": duration_ms,
                                 "reasoning_summary_ref": step_id if reasoning_summary else None})

        self._write(run_id, write)

    def tool_started(self, *, run_id: str, agent_id: str, step_no: int, tool_id: str, args_preview: str,
                     activity_label: str | None = None, call_index: int = 0) -> None:
        step_id = tool_step_id(run_id, step_no, call_index)

        def write(conn: Connection, meta: RunMeta) -> None:
            detail = {"tool_id": tool_id, "args_preview": args_preview, "activity_label": activity_label}
            version = self._upsert(conn, meta, step_id=step_id, run_id=run_id, agent_id=agent_id, kind="tool_call",
                                   step_no=step_no, status="running", detail=detail)
            self._event(conn, meta, step_id=step_id, version=version, event_type="tool.call_started",
                        payload={"run_id": run_id, "agent_id": agent_id, "step_no": step_no, **detail})

        self._write(run_id, write)

    def tool_finished(self, *, run_id: str, agent_id: str, step_no: int, tool_id: str, status: str,
                      quality_flag: str | None, business_status: str | None, result_chars: int | None,
                      duration_ms: int, call_index: int = 0, connection_needed: dict[str, Any] | None = None) -> None:
        step_id = tool_step_id(run_id, step_no, call_index)

        def write(conn: Connection, meta: RunMeta) -> None:
            facts = {"quality_flag": quality_flag, "business_status": business_status, "result_chars": result_chars}
            # Spec 137: thẻ "Kết nối" chỉ ở detail (đọc qua GET /runs/{id}/activity); event chỉ báo có thay đổi.
            need = {"connection_needed": connection_needed} if connection_needed else {}
            current = conn.execute(select(run_steps.c.detail).where(run_steps.c.step_id == step_id)).scalar()
            finished = self._finish(conn, step_id, status=status, duration_ms=duration_ms,
                                    detail={**(current or {}), **facts, **need})
            if finished is None:
                return
            self._event(conn, meta, step_id=step_id, version=finished[0], event_type="tool.call_finished",
                        payload={"run_id": run_id, "agent_id": agent_id, "step_no": step_no, "tool_id": tool_id,
                                 "args_preview": finished[1].get("args_preview"),
                                 "activity_label": finished[1].get("activity_label"), "status": status,
                                 "duration_ms": duration_ms, **facts})

        self._write(run_id, write)

    def sandbox_executed(self, *, run_id: str, agent_id: str, step_no: int, call_id: str, status: str) -> None:
        step_id = f"{run_id}:sandbox:{call_id}"

        def write(conn: Connection, meta: RunMeta) -> None:
            row = conn.execute(select(sandbox_executions.c.code, sandbox_executions.c.status,
                                      sandbox_executions.c.duration_ms).where(
                sandbox_executions.c.org_id == meta.org_id, sandbox_executions.c.call_id == call_id)).first()
            code_line = first_code_line(row.code) if row is not None else ""
            duration = int(row.duration_ms) if row is not None else None
            detail = {"call_id": call_id, "code_line": code_line, "provider_status": row.status if row else None}
            version = self._upsert(conn, meta, step_id=step_id, run_id=run_id, agent_id=agent_id,
                                   kind="sandbox_exec", step_no=step_no, status="ok" if status == "ok" else "error",
                                   detail=detail, finished=True, duration_ms=duration)
            self._event(conn, meta, step_id=step_id, version=version, event_type="sandbox.exec",
                        payload={"run_id": run_id, "agent_id": agent_id, "call_id": call_id, "code_line": code_line,
                                 "status": "ok" if status == "ok" else "error", "duration_ms": duration})

        self._write(run_id, write)

    def delegation_dispatched(self, *, parent_run_id: str, agent_id: str, assignment_id: str, child_run_id: str,
                              target_agent_id: str, objective: str) -> None:
        step_id = f"{parent_run_id}:delegation:{assignment_id}"

        def write(conn: Connection, meta: RunMeta) -> None:
            detail = {"assignment_id": assignment_id, "child_run_id": child_run_id,
                      "target_agent_id": target_agent_id,
                      "objective_preview": truncate(objective, OBJECTIVE_PREVIEW_CHARS)}
            version = self._upsert(conn, meta, step_id=step_id, run_id=parent_run_id, agent_id=agent_id,
                                   kind="delegation", step_no=None, status="ok", detail=detail, finished=True)
            self._event(conn, meta, step_id=step_id, version=version, event_type="assignment.dispatched",
                        payload={"parent_run_id": parent_run_id, **detail})
            # Spec 055 §2: việc giao là một tin của phòng tại lúc giao (cha → @con), thuộc việc của con.
            _append_message(conn, meta, message_id=delegation_message_id(parent_run_id, assignment_id),
                            run_id=parent_run_id, author_ref=agent_id, text=objective, thread_id=assignment_id,
                            addressed_to=[agent_ref(target_agent_id)])

        self._write(parent_run_id, write)

    def progress_noted(self, *, run_id: str, agent_id: str, step_no: int, text: str, source: str) -> None:
        """Spec 054 §3b: câu tiến độ là message `progress` (`msg:<run>:progress:<n>`) của hội thoại run gốc, cùng
        transaction với `message.created`; lượt chạy lại cùng bước không ghi thêm. Run không thuộc hội thoại: bỏ qua.
        Spec 055 §2: câu của run con thuộc việc của nó (`thread_id` = assignment) và gửi agent cha (`addressed_to`).
        `source` (model/platform) chỉ để log; message không mang nguồn, không vào history của model."""
        message_id = progress_message_id(run_id, step_no)

        def write(conn: Connection, meta: RunMeta) -> None:
            thread_id, addressed_to = None, []
            if meta.root_run_id != run_id:
                parent = conn.execute(select(assignments.c.assignment_id, runs.c.agent_id).select_from(
                    assignments.join(runs, (runs.c.org_id == assignments.c.org_id)
                                     & (runs.c.run_id == assignments.c.parent_run_id))).where(
                    assignments.c.org_id == meta.org_id, assignments.c.child_run_id == run_id)).first()
                if parent is None:
                    return  # run con không có assignment (không thuộc việc nào): không có chỗ hiển thị
                thread_id, addressed_to = parent.assignment_id, [agent_ref(parent.agent_id)]
            if _append_message(conn, meta, message_id=message_id, run_id=run_id, author_ref=agent_id, text=text,
                               thread_id=thread_id, addressed_to=addressed_to):
                logger.debug("run %s bước %s: câu tiến độ (%s)", run_id, step_no, source)

        self._write(run_id, write)


def _append_message(conn: Connection, meta: RunMeta, *, message_id: str, run_id: str, author_ref: str, text: str,
                    thread_id: str | None, addressed_to: list[str]) -> bool:
    """Thêm một tin của agent vào hội thoại của run gốc (khóa hội thoại để cấp sequence), cùng transaction với
    `message.created`; tin đã có (lượt chạy lại) hoặc run không thuộc hội thoại thì bỏ qua. `request_id` là request
    của run gốc (run con không mang request), để web xếp tin vào đúng lượt."""
    if not meta.conversation_id:
        return False
    conn.execute(select(conversations.c.conversation_id).where(
        conversations.c.org_id == meta.org_id, conversations.c.conversation_id == meta.conversation_id,
    ).with_for_update()).one()
    if conn.execute(select(messages.c.message_id).where(messages.c.message_id == message_id)).first():
        return False
    text = sanitize_message_links(conn, meta.org_id, text)  # Spec 083: link `cai:` không hợp lệ chỉ còn nhãn
    request_id = conn.execute(select(runs.c.request_id).where(
        runs.c.org_id == meta.org_id, runs.c.run_id == meta.root_run_id)).scalar_one_or_none()
    sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
        messages.c.org_id == meta.org_id, messages.c.conversation_id == meta.conversation_id,
    )).scalar() or 0) + 1
    conn.execute(pg_insert(messages).values(
        message_id=message_id, org_id=meta.org_id, conversation_id=meta.conversation_id, sequence=sequence,
        author_ref=author_ref, request_id=request_id, run_id=run_id, text=text, source_refs=[],
        thread_id=thread_id, addressed_to=addressed_to))
    append_event(conn, org_id=meta.org_id, aggregate_type="message", aggregate_id=message_id,
                 event_type="message.created",
                 payload={"conversation_id": meta.conversation_id, "message_id": message_id, "sequence": sequence},
                 audience={"conversation_id": meta.conversation_id}, correlation_id=run_id)
    return True


# --- Đọc (API) ---


def steps_for_tree(conn: Connection, org_id: str, root_run_id: str) -> list[dict[str, Any]]:
    """Mọi dòng hoạt động của cây run gốc, theo thứ tự bắt đầu."""
    rows = conn.execute(select(run_steps).where(run_steps.c.org_id == org_id, run_steps.c.root_run_id == root_run_id)
                        .order_by(run_steps.c.created_seq)).all()
    return [dict(row._mapping) for row in rows]


def root_of(conn: Connection, run_id: str) -> str | None:
    row = conn.execute(_RUN_META, {"run_id": run_id}).first()
    return None if row is None else row.root_run_id
