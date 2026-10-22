"""Graph hợp nhất cho mọi agent (Spec 015); mỗi run chạy trên thread riêng (thread_id = run_id).

Không còn phân biệt coordinator/specialist: trong cùng vòng lặp, agent được gọi tool (`tool_request`,
`tool_call`), giao việc cho agent/người (`delegate`), hỏi requester (`human_request` input), đề xuất
effect (`human_request` approval kèm proposal), xin duyệt một bước (`step_approval`) và trả kết quả
(`final`). Tool/nguồn khả dụng chỉ là port được inject theo binding của agent. Spec 055 §5: run con hỏi cha (`ask_parent`
→ `await_parent`); run cha đang chờ con được đánh thức một lượt trả lời (`answer_turn` → `deliver_answer`/`relay_answer`)
rồi chờ lại đúng các con cũ. Spec 066 §3: run cha đang chờ con có chỉ dẫn mới được đánh thức một lượt `guidance_waiting`
(`guidance_turn`) để nhắn vào việc đang chạy (`send_task_messages`) rồi chờ lại đúng các con cũ.

Tranh luận có điều phối (Spec 019): agent khai `interaction.mode: debate` có thêm outcome `open_debate`;
platform chạy các vòng tất định (`prepare_debate_round` → `await_debate_round` → `assess_debate`), lập
tổng hợp (`summarize_debate`) rồi chờ requester phân xử (`await_judgment`) hoặc để moderator tự kết luận.

Node chứa interrupt không có side effect trước interrupt, vì LangGraph chạy lại node từ đầu khi
resume. Model call và effect nằm ở node riêng. State chỉ giữ dict JSON để checkpoint không phụ
thuộc class Python. Checkpoint resume theo tên node nên đổi graph phải tăng `GRAPH_VERSION`
(`agents.snapshot`); run pin phiên bản cũ bị kết thúc với `graph_version_retired` (Spec 015 §3).
"""

import json
import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import partial
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, Literal, TypedDict

from langgraph.config import get_config
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from xxhash import xxh3_128_hexdigest

from agents.snapshot import GRAPH_VERSION
from domain.choices import model_answer_text, render_choices_text
from domain.sources import SOURCE_VIEWS_KEY
from harness.runtime.activity import (
    ActivityPort, ReasoningCapture, reasoning_sink, safely, step_outcome, tool_args_preview, tool_result_facts,
)
from harness.runtime.answer_stream import AnswerSink, AnswerStreamPort, answer_sink
from harness.runtime.attachments import dedupe_results
from harness.runtime.budget import (
    RunLimits, RunUsage, TreeUsage, budget_line, budget_partial, plan_run, plan_tree, reason_text, tool_error_key,
    usage_capture,
)
from harness.runtime.checks import (
    citation_aliases, collect_source_ids, find_evidence_violations, normalize_claims, report_violations,
)
from harness.runtime.context_window import (
    ContextPolicy, condense_children, note_new_results, restore_own_results, view_state,
)
from harness.runtime.debate import (
    DEBATE_JUDGMENT_WAIT, DebateSourceAccessPort, argument_from_result, filter_summary_sources, judge_question, limitation_for,
    parse_judgment, parse_round_key, platform_summary, render_summary, round_delegations,
)
from harness.runtime.effects import EffectCatalogPort, check_effect_proposal
from harness.runtime.evidence_rules import EvidenceRuleSpec, evaluate_rules, returned_sources
from harness.runtime.messages import platform_message
from harness.runtime.progress import (
    clean_note, fallback_note, finished_children, model_text_capture, reset_model_text, tool_activity_label,
)
from harness.runtime.sandbox import sandbox_results
from harness.runtime.skills import SkillLoader, requested_skill
from harness.runtime.source_views import SourceCatalog, build_source_views
from harness.runtime.transcript import transcript_capture
from harness.runtime.artifact_data import ArtifactDataContext
from harness.runtime.ports import (
    ConnectorToolPort, ContextKnowledgePort, EffectPort, FileReadPort, KnowledgePort, MeetingPort, MemberQuestionPort,
    MemoryPort,
    MetricsPort, ModelPort, PausePort, PlanStorePort, RetrievalApprovalPort, RunSteeringPort, SandboxExecPort, TaskContextPort,
    TaskJoinPort, TemplateChangePort, ToolDrift, TreeBudgetPort, ConversationFilesPort,
)
from harness.runtime.step_approval import (
    action_key, build_step_proposal, decision_feedback, is_rejected, step_wait,
)
from harness.runtime.provider_errors import provider_turn
from harness.runtime.rate_limit import CHILD_PRIORITY, ROOT_PRIORITY
from harness.runtime.planning import (
    MAX_PLAN_NOTICES, PLAN_MAX_REVISIONS, PlanPolicy, build_plan_proposal, link_delegations, load_plan, plan_auto_applies,
    plan_context, plan_diff, plan_id_for, plan_question, plan_wait, planning_option, validate_plan, with_removed,
)
from computer.members import HALT_TEXT as COMPUTER_HALT_TEXT
from harness.runtime.types import (
    BROWSER_TOOL_ID,
    COMPUTER_TOOL_ID,
    COMPUTER_TOOL_IDS,
    MODEL_OUTPUT_INVALID,
    OUTCOME_ADAPTER,
    PAUSE_REQUESTED,
    PROVIDER_BACKOFF,
    PROVIDER_UNAVAILABLE,
    FILES_LIST_TOOL_ID,
    FILES_READ_TOOL_ID,
    FILES_SAVE_TOOL_ID,
    ARTIFACT_RENDER_TOOL_ID,
    FILES_TOOL_IDS,
    KNOWLEDGE_READ_TOOL_ID,
    KNOWLEDGE_SEARCH_TOOL_ID,
    KNOWLEDGE_TOOL_IDS,
    LOAD_SKILL_TOOL_ID,
    MEETING_TOOL_ID,
    MEMORY_TOOL_ID,
    METRICS_TOOL_ID,
    SANDBOX_TOOL_ID,
    TEMPLATE_CHANGE_TOOL_ID,
    ROUTINE_LIST_TOOL_ID,
    NOTIFY_TOOL_ID,
    PLATFORM_QUERY_TOOL_IDS,
    FileQuery,
    AskParentOutcome,
    ChildResult,
    JoinTaskOutcome,
    TaskMessageOutcome,
    DebateAssessment,
    DebateAssessmentOutcome,
    DebateConfig,
    DebateOption,
    DebateRound,
    DebateState,
    DebateSummary,
    DebateSummaryOutcome,
    DecisionInput,
    DelegateOutcome,
    EffectReceipt,
    EffectRequest,
    FailureOutcome,
    FinalOutcome,
    HumanRequestOutcome,
    KnowledgeResult,
    MetricQuery,
    MetricsResult,
    MetricWindow,
    ModelContext,
    OpenDebateOutcome,
    PartialResult,
    PlanAttempt,
    PlanProposalOutcome,
    PlanState,
    PlanVersion,
    Proposal,
    Report,
    SourceRef,
    StepApprovalOutcome,
    ToolCallError,
    ToolCallOutcome,
    ToolCallResult,
    ToolRequestOutcome,
    preloaded_knowledge,
    validation_summary,
)

__all__ = ["GRAPH_VERSION", "build_agent_graph", "thread_config", "recursion_limit_for"]

logger = logging.getLogger("cai.worker")

RunStatus = Literal["running", "succeeded", "failed"]

WAIT_CHILDREN = "waiting_children"
WAIT_HUMAN = "waiting_human"
# Spec 045: run dừng ở điểm an toàn theo yêu cầu tạm dừng của request; lượt resume mang `configurable.pause_resume`.
WAIT_PAUSED = "paused"
PAUSE_RESUME_KEY = "pause_resume"
# Spec 051: run chờ provider (lỗi tạm thời hết retry trong lượt) rồi chạy tiếp cùng run; `waiting_human` với lý do này.
WAIT_PROVIDER = "provider_backoff"
# Spec 055 §4: người yêu cầu bấm Dừng riêng một run; run kết thúc ở điểm an toàn kế tiếp với kết quả một phần.
STOPPED_BY_USER = "stopped_by_user"
# Node có lượt model đánh số các interrupt của một lần chạy node (`node_seq` trong payload). Lượt resume mang số interrupt
# đã có giá trị (`configurable.node_replay`) để node phát lại đúng chừng đó interrupt theo thứ tự và áp từng giá trị theo
# nội dung (tạm dừng: `pause_resume`; chờ provider: `provider_resume`), nên hai loại chờ không nhận nhầm giá trị của nhau.
NODE_REPLAY_KEY = "node_replay"
# Payload của interrupt đang chờ (crash giữa lượt resume, giá trị chưa kịp lưu): node dừng lại đúng lần chờ đó.
NODE_PENDING_KEY = "node_pending"
# ID của interrupt đang chờ (`Interrupt.id` = hash của checkpoint namespace của task): chỉ đúng task đã dừng phát lại;
# node có lượt model chạy sau nó trong cùng lượt invoke không phát lại gì.
NODE_INTERRUPT_KEY = "node_interrupt"
# Key tạm trong state truyền vào node (không ghi vào checkpoint): số lần đã chờ provider trong lần chạy node này, và
# Retry-After cuối của lượt model lỗi (graph tính `resume_after`).
PROVIDER_WAITS_KEY = "_provider_waits"
RETRY_AFTER_KEY = "_provider_retry_after"
# Spec 055 §5: run con hỏi agent cha (`ask_parent`) → interrupt `waiting_parent`; orchestrator chuyển run con sang
# `waiting_parent` và đánh thức run cha (đang `waiting_children`) một lượt trả lời bằng resume value có khóa
# `CHILD_QUESTION_KEY`. Mỗi run con hỏi tối đa `MAX_PARENT_QUESTIONS` câu (chặn vòng hỏi lặp).
WAIT_PARENT = "waiting_parent"
CHILD_QUESTION_KEY = "child_question"
MAX_PARENT_QUESTIONS = 3
# Spec 066 §3: run đang chờ con có chỉ dẫn mới → orchestrator đánh thức `await_children` bằng resume value có khóa này (số
# chỉ dẫn đã thấy); một lượt `guidance_waiting` rồi chờ lại. Mỗi run nhắn tối đa `max_task_messages` lần (mặc định 10).
GUIDANCE_WAKE_KEY = "guidance_wake"
DEFAULT_MAX_TASK_MESSAGES = 10
TASK_MESSAGE_TOOL_ID = "task_message"
# Câu đầu của chỉ dẫn trên dòng vết "Nhắn @A02: …" (Spec 066 §4).
TASK_MESSAGE_PREVIEW_CHARS = 80
# Spec 055 §6: wait `input` của `ask_member` có ID `<run_id>:member:<revision>` (đếm số câu đã hỏi trong request).
MEMBER_WAIT = "member"
ACCESS_QUESTION = ("Việc này đang thiếu quyền truy cập một nguồn cần thiết. Hãy nhờ quản trị viên của tổ chức cấp quyền; sau khi "
                   "được cấp, trả lời tại đây để kiểm tra lại. Phản hồi này không tự cấp quyền.")

# Output có claim không nguồn được trả lại model sửa đúng 1 lần (Project Lead duyệt 19/09, T08). Vẫn sai sau lượt sửa
# thì lượt cuối không tool, claim không nguồn bị bỏ kèm hạn chế (AB-14, review 01/10/2026) thay vì run `failed`.
MAX_EVIDENCE_REPAIRS = 1
# Lượt sửa (AB-05) liệt kê tối đa từng này source_id cite được; còn lại chỉ báo số lượng.
MAX_REPAIR_SOURCE_IDS = 60

LOOP_BUDGET_EXCEEDED = "loop_budget_exceeded"
TREE_BUDGET_EXCEEDED = "tree_budget_exceeded"
# Effect đã gọi nhưng receipt chưa xác nhận kết quả (pending/không rõ/không hợp lệ): cần đối soát.
EFFECT_OUTCOME_UNCONFIRMED = "effect_outcome_unconfirmed"


def denied_refs(request: ToolRequestOutcome) -> list[str]:
    """Corpus của lần truy xuất bị từ chối (review UX 04/10 #4): `corpus_refs` hoặc corpus của `section_refs`
    (`<corpus>#<n>`, Spec 053). Truy xuất không nêu corpus → [] (câu chờ quyền chung)."""
    query = request.knowledge_query
    if request.tool not in KNOWLEDGE_TOOL_IDS or query is None:
        return []
    corpora = [*query.corpus_refs, *(ref.rpartition("#")[0] for ref in query.section_refs or [])]
    return [f"knowledge:{corpus}" for corpus in dict.fromkeys(corpus for corpus in corpora if corpus)]


def thread_config(run_id: str, recursion_limit: int | None = None, *, pause_resume: int | None = None,
                  node_replay: int | None = None, node_pending: dict[str, Any] | None = None,
                  node_interrupt: str | None = None) -> dict[str, Any]:
    """Mỗi run là một LangGraph thread riêng: thread_id = run_id (P03.1).

    `recursion_limit` (số superstep mỗi lượt invoke) đặt theo loop budget, xem `recursion_limit_for`.
    `pause_resume` (Spec 045): lượt này tiếp tục lần dừng thứ n của run; node đã dừng chạy lại đúng nhánh interrupt để
    nhận giá trị resume dù cờ tạm dừng của request đã được xóa.
    `node_replay` / `node_pending` / `node_interrupt` (Spec 051): task có interrupt `node_interrupt` (node có lượt model)
    phát lại `node_replay` interrupt đã có giá trị (xem `NODE_REPLAY_KEY`); payload của interrupt đang chờ để dừng lại
    đúng chỗ nếu giá trị chưa được lưu.
    """
    config: dict[str, Any] = {"configurable": {"thread_id": run_id}}
    if pause_resume is not None:
        config["configurable"][PAUSE_RESUME_KEY] = pause_resume
    if node_replay is not None:
        config["configurable"][NODE_REPLAY_KEY] = node_replay
    if node_pending is not None:
        config["configurable"][NODE_PENDING_KEY] = node_pending
    if node_interrupt is not None:
        config["configurable"][NODE_INTERRUPT_KEY] = node_interrupt
    if recursion_limit is not None:
        config["recursion_limit"] = recursion_limit
    return config


def recursion_limit_for(max_model_steps: int) -> int:
    """Recursion limit của LangGraph nhất quán với loop budget (B4).

    Mỗi lượt model tốn tối đa 3 superstep (model → tool/route → chuẩn bị wait) cộng phần cố định
    (nạp context, gate, kết thúc), nên budget luôn chặn trước recursion limit và run dừng bằng
    lỗi `loop_budget_exceeded` rõ ràng thay vì GraphRecursionError.
    """
    return 3 * max_model_steps + 10


def budget_exceeded(limit: int) -> dict[str, Any]:
    """Outcome thay cho lượt model vượt budget của run; route sang node `fail` như failure của model."""
    return FailureOutcome(code=LOOP_BUDGET_EXCEEDED,
                          message=platform_message("run.loop_budget_exceeded", limit=str(limit))).model_dump(mode="json")


def tree_budget_exceeded(limit: int) -> dict[str, Any]:
    """Outcome thay cho lượt model khi cả cây run đã hết budget (Spec 015 §2, Q15.13)."""
    return FailureOutcome(code=TREE_BUDGET_EXCEEDED,
                          message=platform_message("run.tree_budget_exceeded", limit=str(limit))).model_dump(mode="json")


# Trả lời cổng điều tra: chỉ câu mở đầu bằng từ đồng ý rõ ràng mới tiếp tục (fail closed).
_YES = ("có", "co", "yes", "y", "ok", "okay", "đồng ý", "dong y", "tiếp tục", "tiep tuc", "ừ", "được", "duoc")
_NO = ("không", "khong", "ko", "no", "thôi", "dừng", "hủy", "huỷ",
       # "có thể/có lẽ" mở đầu bằng "có" nhưng không phải đồng ý rõ ràng.
       "có thể", "co the", "có lẽ", "co le")


def confirms_investigation(text: str) -> bool:
    """True khi requester đồng ý điều tra; câu phủ định hoặc không rõ ràng đều là không."""
    words = text.strip().casefold()
    for mark in ",.!?;:":
        words = words.replace(mark, " ")
    words = words.split()
    if not words:
        return False
    heads = {words[0], " ".join(words[:2])}
    if heads & set(_NO):
        return False
    return bool(heads & set(_YES))


def proposal_id_for(run_id: str) -> str:
    # Dấu ':' để ID dùng được trực tiếp trong path của URL (Spec 004: ID là opaque string).
    return f"{run_id}:proposal"


def effect_key_for(proposal: Proposal) -> str:
    """Khóa effect ổn định theo proposal/revision; không đổi khi node chạy lại."""
    return f"{proposal.proposal_id}:r{proposal.revision}:{proposal.action}"


def _open_sink(streams: Callable[[], AnswerSink | None] | None) -> AnswerSink | None:
    if streams is None:
        return None
    try:
        return streams()
    except Exception:  # stream chỉ là bản tạm: lỗi mở sink không chặn lượt model
        logger.warning("không mở được stream câu trả lời; lượt model chạy không stream", exc_info=True)
        return None


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.monotonic() - started) * 1000))


def _open_reasoning(activity: ActivityPort | None, context: ModelContext, step_no: int | None) -> ReasoningCapture | None:
    """Spec 025: báo bước bắt đầu và mở capture tóm tắt suy nghĩ (None khi tắt); lỗi port không chặn lượt model."""
    if activity is None or step_no is None:
        return None
    capture = safely(lambda: activity.open_reasoning(run_id=context.run_id, step_no=step_no), "open_reasoning")
    safely(lambda: activity.step_started(run_id=context.run_id, agent_id=context.agent_id, step_no=step_no,
                                         reasoning=capture is not None), "step_started")
    return capture


def _close_step(activity: ActivityPort | None, context: ModelContext, step_no: int | None, outcome: Any,
                started: float, capture: ReasoningCapture | None) -> None:
    if capture is not None:
        capture.close()
    if activity is None or step_no is None:
        return
    summary = capture.summary() if capture is not None else None
    kind = step_outcome(outcome.model_dump(mode="json") if outcome is not None else None)
    safely(lambda: activity.step_finished(run_id=context.run_id, agent_id=context.agent_id, step_no=step_no,
                                          outcome_kind=kind, duration_ms=_elapsed_ms(started),
                                          reasoning_summary=summary), "step_finished")


def _call_model(model: ModelPort, context: ModelContext,
                streams: Callable[[], AnswerSink | None] | None = None,
                activity: ActivityPort | None = None, step_no: int | None = None) -> dict[str, Any]:
    """Một lượt model. `streams` (Spec 021, chỉ run gốc): mỗi lượt một sink riêng; lượt không ra outcome
    `final` hợp lệ thì báo sink bỏ phần đã stream.

    `activity` (Spec 025): báo `run.step_started`/`run.step_finished` (bước thứ `step_no` của run) và gom tóm tắt
    suy nghĩ của lượt. Tóm tắt chỉ đi ra port hoạt động, không vào outcome/state nên không vào context lượt sau."""
    sink = _open_sink(streams)
    capture = _open_reasoning(activity, context, step_no)
    started = time.monotonic()
    outcome: Any = None
    reset_model_text()  # Spec 054: chữ model (câu tiến độ) là của lượt này, không của lượt sửa trước đó
    try:
        with answer_sink(sink), reasoning_sink(capture):
            decided = model.decide(context)
        outcome = OUTCOME_ADAPTER.validate_python(decided)
    except ValueError as exc:  # ValidationError: port trả outcome sai contract
        summary = validation_summary(exc)
        logger.warning("run %s agent %s: output model không hợp lệ: %s", context.run_id, context.agent_id, summary)
        outcome = FailureOutcome(code=MODEL_OUTPUT_INVALID, message=summary)
    finally:
        if sink is not None:
            try:
                sink.finish(final=isinstance(outcome, FinalOutcome))
            except Exception:
                logger.warning("không đóng được stream câu trả lời", exc_info=True)
        _close_step(activity, context, step_no, outcome, started, capture)
    return outcome.model_dump(mode="json")


# Outcome hợp lệ về hình dạng nhưng hành động không dùng được (tool không bind, xin duyệt bước chỉ đọc): đi đường sửa
# như output sai contract (AB-04, AB-21) — không chạy, không tạo phiếu duyệt.
ACTION_NOT_AVAILABLE = "action_not_available"
_RETRYABLE_CODES = frozenset({MODEL_OUTPUT_INVALID, ACTION_NOT_AVAILABLE})


def _is_invalid_output(outcome: dict[str, Any]) -> bool:
    return outcome.get("outcome_kind") == "failure" and outcome.get("code") in _RETRYABLE_CODES


def _retry_notice(outcome: dict[str, Any]) -> str:
    key = "model.action_invalid_retry" if outcome.get("code") == ACTION_NOT_AVAILABLE else "model.output_invalid_retry"
    return platform_message(key, error=outcome["message"])


ActionCheck = Callable[[dict[str, Any]], str | None]


def _with_feedback(context: ModelContext, notice: str) -> ModelContext:
    feedback = f"{context.feedback}\n{notice}" if context.feedback else notice
    return context.model_copy(update={"feedback": feedback})


@dataclass(frozen=True)
class ProviderBackoff:
    """Chờ provider ngoài lượt (Spec 051 §3, Project Lead chốt 03/10/2026: `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS=30,30,30`).

    Số phần tử của lịch = số lần chờ tối đa cho một lượt model lỗi; lần chờ thứ n chờ max(Retry-After cuối, phần tử thứ
    n) + jitter ngẫu nhiên trong [0, `jitter_seconds`). Hết lịch → kết thúc mềm hoặc `provider_unavailable` (§4).
    """

    schedule: tuple[float, ...] = (30.0, 30.0, 30.0)
    jitter_seconds: float = 5.0
    random: Any = field(default=random.random, compare=False)

    def delay(self, index: int, retry_after: float | None) -> float:
        base = self.schedule[min(index, len(self.schedule) - 1)] if self.schedule else 0.0
        return max(base, retry_after or 0.0) + self.jitter_seconds * self.random()


@dataclass(frozen=True)
class Budgets:
    """Ngân sách áp cho các lượt model của một agent (Spec 036): trần của run + port ngân sách cây (None = không có).

    Spec 051: `provider` = lịch chờ provider ngoài lượt; `pause` = cờ tạm dừng (kiểm giữa hai lần thử của lượt model)."""

    run: RunLimits = RunLimits()
    tree: TreeBudgetPort | None = None
    # Spec 041: trọng số token vào đã cache khi tính ngân sách (1 = như token thường, Spec 036).
    cached_input_weight: float = 1.0
    provider: ProviderBackoff = ProviderBackoff()
    pause: PausePort | None = None


def _lease_check() -> None:
    """Giữa hai lần thử của lượt model (Spec 051 §2): lượt worker đã mất lease → `LeaseLost` (Spec 044 §3 mục 6)."""
    from persistence.lease_fence import LeaseLost, current

    fence = current()
    if fence is not None and fence.lost:
        raise LeaseLost(fence.request_id, fence.token)


def _reraise_control_flow(exc: Exception) -> None:
    """Ranh giới tool (R-02, review 03/10/2026): exception điều khiển luồng không bao giờ thành kết quả lỗi của tool mà
    lan nguyên ra ngoài — mất lease (`LeaseLost`, hoặc fence của lượt đã mất dù exception là loại khác), `TurnInterrupted`
    (raise lại exception gốc như model port), tín hiệu tạm dừng giữa hai lần thử (`PauseRequested`), interrupt/command của
    LangGraph (`GraphBubbleUp`: chờ người, tạm dừng, Dừng), quyền (`Denied`: run chờ quyền) và lệch manifest (`ToolDrift`:
    run `failed`). Hủy/thoát tiến trình (`CancelledError`, `KeyboardInterrupt`, `SystemExit`) là `BaseException`, không
    vào `except Exception`. Còn lại (kể cả `ProviderUnavailable` của lời gọi model bên trong tool) là lỗi của tool."""
    from langgraph.errors import GraphBubbleUp

    from harness.runtime.provider_errors import PauseRequested, TurnInterrupted
    from persistence.lease_fence import LeaseLost, current
    from task_services.platform import Denied

    if isinstance(exc, TurnInterrupted):
        raise exc.cause from None
    fence = current()
    if isinstance(exc, (LeaseLost, PauseRequested, GraphBubbleUp, Denied, ToolDrift)) or (
            fence is not None and fence.lost):
        raise exc


def _resumed_task(configurable: dict[str, Any]) -> bool:
    """Task đang chạy là task có interrupt được resume (`Interrupt.id` của LangGraph = xxh3-128 của checkpoint namespace
    của task)."""
    expected = configurable.get(NODE_INTERRUPT_KEY)
    namespace = configurable.get("checkpoint_ns")
    if not expected or not isinstance(namespace, str):
        return False
    return xxh3_128_hexdigest(namespace.encode()) == expected


def _collected(state: dict[str, Any]) -> bool:
    """Run đã thu được gì (Spec 051 §4): kết quả tool/evidence của chính run (không tính corpus nạp sẵn) hoặc kết quả
    con."""
    if state.get("tool_results") or state.get("metrics_results") or state.get("child_results"):
        return True
    return any(item.get("strategy") != "full_context" for item in state.get("knowledge_results", []))


def _provider_signal(outcome: dict[str, Any] | None) -> str | None:
    if not outcome or outcome.get("outcome_kind") != "failure":
        return None
    code = outcome.get("code")
    return code if code in (PROVIDER_BACKOFF, PAUSE_REQUESTED) else None


_TREE_KINDS = frozenset({"tree_steps", "tree_tokens", "tree_time"})


class _Meter:
    """Đếm lượt/token/thời gian của run trong một node và hỏi ngân sách trước mỗi lượt model."""

    def __init__(self, state: dict[str, Any], budgets: Budgets) -> None:
        self.state = state
        self.budgets = budgets
        self.root = bool(state.get("is_root"))
        self.steps = state.get("model_steps", 0)
        self.tokens = state.get("model_tokens", 0)
        self.last_tokens = state.get("last_step_tokens", 0)
        self.last_seconds = state.get("last_step_seconds", 0.0)
        # Spec 046: input đã gửi ở lượt trước (append-only); lượt gọi lại model trong cùng node nối tiếp transcript mới.
        self.transcript = state.get("model_transcript")
        self.transcript_changed = False
        # Spec 051: usage cây sau lượt vừa được phép (lượt cuối khi hết lịch chờ provider dùng lại lượt đó) và Retry-After
        # cuối của lượt model gần nhất.
        self.last_after: TreeUsage | None = None
        self.retry_after: float | None = None

    def usage(self) -> RunUsage:
        return RunUsage(steps=self.steps, tokens=self.tokens, last_step_tokens=self.last_tokens,
                        last_step_seconds=self.last_seconds)

    def admit(self) -> tuple[str, Any, TreeUsage | None]:
        """("call" | "final" | "stop", loại ngân sách, usage cây sau lượt này). Ngân sách run kiểm trước (không tốn
        lượt của cây); cây ghi nhận lượt ngay khi được phép, kể cả lượt cuối."""
        decision = plan_run(self.budgets.run, self.usage())
        if decision.stop:
            return "stop", decision.stop, None
        tree = self.budgets.tree
        after = None
        if tree is not None:
            after = tree.consume(self.state["run_id"], agent_id=self.state["agent_id"],
                                 limit=tree.limits.step_limit(root=self.root))
            tree_decision = plan_tree(tree.limits, after, root=self.root, usage=self.usage())
            if tree_decision.stop:
                return "stop", tree_decision.stop, None
            decision = decision if decision.final else tree_decision
        self.last_after = after
        return ("final" if decision.final else "call"), decision.final, after

    def refund(self) -> None:
        """Hoàn lượt cây vừa ghi (Spec 051 §3): lời gọi lỗi tạm thời và node sẽ chạy lại lượt đó sau khi chờ."""
        tree = self.budgets.tree
        release = getattr(tree, "release", None) if tree is not None else None
        if release is None:
            return
        try:
            release(self.state["run_id"], agent_id=self.state["agent_id"])
        except Exception:  # sổ lỗi: đếm dư một lượt, không đếm thiếu
            logger.warning("run %s: không hoàn được lượt cây", self.state["run_id"], exc_info=True)

    def line(self, after: TreeUsage | None, final_reason: str | None = None) -> str | None:
        tree = self.budgets.tree
        return budget_line(self.budgets.run, self.usage(), tree.limits if tree else None, after, root=self.root,
                           final_reason=final_reason)

    def call(self, model: ModelPort, context: ModelContext, streams, activity) -> dict[str, Any]:
        started = time.monotonic()
        context = context.model_copy(update={"transcript": self.transcript})
        run_id = self.state["run_id"]
        pause = self.budgets.pause
        paused = (lambda: pause.pause_requested(run_id)) if pause is not None else None
        # Spec 051: lượt model của port (retry trong lượt, bucket TPM): kiểm lease + cờ tạm dừng giữa hai lần thử; run
        # gốc được ưu tiên trong bucket.
        with usage_capture() as usage, transcript_capture() as published, provider_turn(
                check=_lease_check, paused=paused, priority=ROOT_PRIORITY if self.root else CHILD_PRIORITY,
                holder=run_id) as turn:
            try:
                return _call_model(model, context, streams, activity, self.steps + 1)
            finally:
                self.retry_after = turn.retry_after
                self._record_provider(turn)
                if published:
                    self.transcript = published[-1]
                    self.transcript_changed = True
                self.steps += 1
                # Spec 041: token tính ngân sách = vào chưa cache + vào đã cache × trọng số + ra.
                weighted = usage.weighted(self.budgets.cached_input_weight)
                self.tokens += weighted
                self.last_tokens = weighted
                self.last_seconds = time.monotonic() - started
                if self.budgets.tree is not None and usage.total:
                    try:
                        self.budgets.tree.record_tokens(self.state["run_id"], agent_id=self.state["agent_id"],
                                                        input_tokens=usage.input_tokens,
                                                        output_tokens=usage.output_tokens,
                                                        cached_input_tokens=usage.cached_input_tokens)
                    except Exception:  # sổ usage lỗi: không làm hỏng lượt model; ngân sách run vẫn đếm trong state
                        logger.warning("run %s: không ghi được token vào ngân sách cây", self.state["run_id"],
                                       exc_info=True)

    def _record_provider(self, turn: Any) -> None:
        """`run_usage.model_retries` / `provider_wait_ms` (Spec 051 §6): chỉ con số, chi tiết ở span LangSmith."""
        tree = self.budgets.tree
        record = getattr(tree, "record_provider_wait", None) if tree is not None else None
        if record is None or not (turn.retries or turn.wait_ms):
            return
        try:
            record(self.state["run_id"], agent_id=self.state["agent_id"], retries=turn.retries, wait_ms=turn.wait_ms)
        except Exception:  # sổ usage lỗi: không làm hỏng lượt model
            logger.warning("run %s: không ghi được số lần thử lại provider", self.state["run_id"], exc_info=True)

    def fields(self) -> dict[str, Any]:
        fields = {"model_steps": self.steps, "model_tokens": self.tokens, "last_step_tokens": self.last_tokens,
                  "last_step_seconds": self.last_seconds}
        if self.transcript_changed:
            fields["model_transcript"] = self.transcript
        return fields


def _legacy_stop(kind: Any, budgets: Budgets) -> dict[str, Any]:
    """Outcome failure cũ (Spec 015/019) cho lượt model của moderator tranh luận khi ngân sách hết."""
    if kind in _TREE_KINDS:
        return tree_budget_exceeded(budgets.tree.limits.steps if budgets.tree else 0)
    return budget_exceeded(budgets.run.steps or 0)


def platform_final(state: dict[str, Any], partial: PartialResult) -> dict[str, Any]:
    """Kết quả một phần do platform tự lập (không gọi model): lý do + summary của các nhánh con + số kết quả tool.
    Evidence thô của run vẫn nằm trong state và đi theo kết quả về run cha."""
    lines = [platform_message("budget.platform_summary", reason=reason_text(partial))]
    for result in _child_results(state).values():
        summary = (result.summary or (result.human_result.summary if result.human_result else "") or "").strip()
        if summary:
            lines.append(platform_message("budget.platform_child", agent=result.agent_id, summary=summary))
    own = (len(state.get("tool_results", [])) + len(state.get("metrics_results", []))
           + len(state.get("knowledge_results", [])))
    if own:
        lines.append(platform_message("budget.platform_tools", count=str(own)))
    return FinalOutcome(summary="\n".join(lines)).model_dump(mode="json")


def _model_step(model: ModelPort, state: dict[str, Any], context: ModelContext, budgets: Budgets,
                streams: Callable[[], AnswerSink | None] | None = None,
                activity: ActivityPort | None = None, *, finalize: bool = True,
                check: ActionCheck | None = None) -> dict[str, Any]:
    """Một lượt model; kết quả chạy code trong sandbox của các lượt (Spec 024) và file đính kèm mới đưa vào context
    (Spec 026, `tool_id = attachment`) gộp vào `tool_results` cùng update với outcome, để outcome cite được
    `sandbox:<call_id>`/`file:<file_id>` ngay (evidence của chính run). Kết quả trùng (lượt gọi lại model trong cùng
    bước) chỉ gộp một lần."""
    with sandbox_results() as published:
        update = _guarded_model_step(model, state, context, budgets, streams, activity, finalize=finalize, check=check)
    executed = dedupe_results(state.get("tool_results", []), published)
    if executed:
        update["tool_results"] = [*state.get("tool_results", []),
                                  *(result.model_dump(mode="json") for result in executed)]
        # Spec 041: bước tạo ra kết quả (để lược khi cũ); kết quả chạy code đã được model xem ngay trong lượt.
        update = note_new_results(state, update, step=update.get("model_steps", state.get("model_steps", 0)))
        if activity is not None:
            # Spec 025: mỗi lần chạy code là một dòng `sandbox.exec` (ghi sau bước model chứa nó).
            step_no = update.get("model_steps", state.get("model_steps", 0))
            for result in (item for item in executed if item.tool_id == SANDBOX_TOOL_ID):
                safely(lambda result=result: activity.sandbox_executed(
                    run_id=state["run_id"], agent_id=state["agent_id"], step_no=step_no, call_id=result.call_id,
                    status=result.status), "sandbox_executed")
    return update


def _guarded_model_step(model: ModelPort, state: dict[str, Any], context: ModelContext, budgets: Budgets,
                        streams: Callable[[], AnswerSink | None] | None = None,
                        activity: ActivityPort | None = None, *, finalize: bool = True,
                        check: ActionCheck | None = None) -> dict[str, Any]:
    """Một lượt model trong ngân sách của run và của cây (Spec 036), chặn làm lại hành động đã bị từ chối (Phase H).

    - Mỗi lượt mang dòng ngân sách còn lại (`context.budget`).
    - Lượt cuối được phép (lượt model, token hoặc thời gian sắp hết; loop guard; output vẫn sai sau khi cho sửa) là
      lượt `finalize` không tool: agent trả `final` với phần đã có, run kết thúc `succeeded` với kết quả một phần.
      Lượt cuối không dùng được (cây từ chối lượt, lỗi, outcome khác `final`) → platform tự lập kết quả một phần.
      Lý do kết thúc mềm do node khác đặt (`finish_note`: tool không khả dụng, vi phạm bằng chứng còn lại) đi vào
      feedback của lượt cuối.
    - Output sai contract, hoặc hành động không dùng được theo `check` (tool không bind, xin duyệt bước chỉ đọc —
      AB-04/AB-21): gửi lỗi cho model sửa đúng một lần; vẫn sai thì vào lượt cuối (`model_output_invalid`).
    - Model trả đúng tool/giao việc người duyệt đã từ chối trong run → gọi lại một lần kèm feedback; vẫn lặp thì
      outcome thành failure `step_rejected`. Xin duyệt lại (`step_approval`) không bị chặn.

    `finalize=False` (lượt đánh giá/tổng hợp của moderator tranh luận, Spec 019): không có lượt cuối riêng; hết ngân
    sách thì trả failure cũ (`tree_budget_exceeded`/`loop_budget_exceeded`) để tranh luận tự kết thúc với phần đã có.
    Mỗi lần gọi model là một bước (`step_no` = số lượt model đã dùng của run sau lượt đó) trong dòng hoạt động.

    Spec 051: lượt model lỗi tạm thời hết retry (`provider_backoff`) hoặc có cờ tạm dừng giữa hai lần thử
    (`pause_requested`) → hoàn lượt cây và trả ngay tín hiệu để node dừng chờ (node chạy lại lượt đó sau). Đã chờ hết lịch
    (`_provider_waits` ≥ số phần tử lịch): run đã thu được gì → lượt cuối không tool (kết quả một phần
    `provider_unavailable`); chưa có gì → failure `provider_unavailable`, không gọi lượt cuối.
    """
    meter = _Meter(state, budgets)
    exhausted = state.get(PROVIDER_WAITS_KEY, 0) >= len(budgets.provider.schedule)

    def finish_by_platform(partial: PartialResult) -> dict[str, Any]:
        partial = partial.model_copy(update={"finished_by": "platform"})
        return {"last_outcome": platform_final(state, partial), "finishing": True,
                "partial": partial.model_dump(mode="json"), **meter.fields()}

    def final_step(after: TreeUsage | None, partial: PartialResult) -> dict[str, Any]:
        ctx = restore_own_results(context, state).model_copy(update={
            "phase": "finalize", "budget": meter.line(after, final_reason=reason_text(partial))})
        if state.get("finish_note"):
            ctx = _with_feedback(ctx, state["finish_note"])
        try:
            outcome = meter.call(model, ctx, streams, activity)
        except Exception:  # lượt cuối lỗi: vẫn trả phần đã có
            logger.warning("run %s: lượt cuối không tool lỗi; platform tự lập kết quả một phần", context.run_id,
                           exc_info=True)
            outcome = None
        if outcome is None or outcome["outcome_kind"] != "final":
            return finish_by_platform(partial)
        return {"last_outcome": outcome, "finishing": True, "partial": partial.model_dump(mode="json"),
                **meter.fields()}

    def gate(default: PartialResult | None = None):
        """None = được gọi lượt thường (kèm dòng ngân sách); ngược lại update kết thúc node ngay."""
        if state.get("finishing"):
            # Lượt cuối đã dùng mà graph còn xin lượt model: backstop, không gọi model nữa.
            partial = PartialResult.model_validate(state["partial"]) if state.get("partial") else budget_partial(
                "run_steps")
            if not finalize:
                return None, {"last_outcome": _legacy_stop(partial.budget, budgets), **meter.fields()}
            return None, finish_by_platform(partial)
        action, kind, after = meter.admit()
        if not finalize:
            if action == "stop" or (kind is not None and kind not in {"run_steps", "tree_steps"}):
                return None, {"last_outcome": _legacy_stop(kind, budgets),
                              "partial": budget_partial(kind).model_dump(mode="json"), **meter.fields()}
            return meter.line(after), None
        if action == "stop":
            return None, finish_by_platform(default or budget_partial(kind))
        forced = state.get("force_finish")
        partial = (PartialResult.model_validate(forced) if forced else default
                   or (budget_partial(kind) if kind is not None else None))
        if partial is not None:
            return None, final_step(after, partial)
        return meter.line(after), None

    def call(ctx: ModelContext, line: str | None) -> dict[str, Any]:
        outcome = meter.call(model, ctx.model_copy(update={"budget": line}), streams, activity)
        problem = check(outcome) if check is not None and not _is_invalid_output(outcome) else None
        if problem is None:
            return outcome
        logger.warning("run %s agent %s: hành động model chọn không dùng được (%s): %s", context.run_id,
                       context.agent_id, outcome.get("outcome_kind"), problem)
        return FailureOutcome(code=ACTION_NOT_AVAILABLE, message=problem).model_dump(mode="json")

    def provider_stop(outcome: dict[str, Any]) -> dict[str, Any] | None:
        """None = outcome thường; ngược lại update kết thúc node (Spec 051)."""
        signal = _provider_signal(outcome)
        if signal is None:
            return None
        if signal == PAUSE_REQUESTED or not exhausted:
            meter.refund()
            update = {"last_outcome": outcome, **meter.fields()}
            if signal == PROVIDER_BACKOFF:
                update[RETRY_AFTER_KEY] = meter.retry_after
            return update
        logger.warning("run %s: provider vẫn lỗi sau %s lần chờ; %s", context.run_id, len(budgets.provider.schedule),
                       "lượt cuối với phần đã có" if finalize and _collected(state) else "chưa có gì, run dừng")
        if finalize and _collected(state):
            # Dùng lại lượt cây của lời gọi vừa lỗi; lượt cuối không tool, không sandbox, vẫn qua bucket TPM.
            return final_step(meter.last_after, PartialResult(reason=PROVIDER_UNAVAILABLE))
        failure = FailureOutcome(code=PROVIDER_UNAVAILABLE, message=platform_message("provider.unavailable"))
        return {"last_outcome": failure.model_dump(mode="json"), **meter.fields()}

    line, done = gate()
    if done is not None:
        return done
    outcome = call(context, line)
    if (stopped := provider_stop(outcome)) is not None:
        return stopped
    if _is_invalid_output(outcome):
        # Output sai contract outcome / hành động không dùng được: gửi lỗi cho model sửa đúng một lần, tính vào ngân sách.
        if not finalize:
            return {"last_outcome": outcome, **meter.fields()}
        line, done = gate()
        if done is not None:
            return done
        logger.warning("run %s: gửi lỗi validate cho model sửa output một lần", context.run_id)
        outcome = call(_with_feedback(context, _retry_notice(outcome)), line)
        if (stopped := provider_stop(outcome)) is not None:
            return stopped
        if _is_invalid_output(outcome):
            # Vẫn sai: lượt cuối không tool để agent trả phần đã có thay vì run failed (Spec 036).
            logger.warning("run %s: output vẫn không hợp lệ sau khi sửa; chuyển lượt cuối", context.run_id)
            _, done = gate(PartialResult(reason="model_output_invalid"))
            return done if done is not None else {"last_outcome": outcome, **meter.fields()}
    rejected = state.get("rejected_actions", [])
    if rejected and is_rejected(outcome, rejected):
        line, done = gate()
        if done is not None:
            return done
        notice = platform_message("step.rejected_retry")
        outcome = call(_with_feedback(context, notice), line)
        if (stopped := provider_stop(outcome)) is not None:
            return stopped
        if is_rejected(outcome, rejected):
            outcome = FailureOutcome(code="step_rejected", message=notice).model_dump(mode="json")
    return {"last_outcome": outcome, **meter.fields()}


def unbatch(update: dict[str, Any]) -> dict[str, Any]:
    """Spec 043: lượt model trả `tool_batch` (protocol native) → `last_outcome` là lời gọi đầu (đúng outcome nội bộ như
    protocol decision, route như cũ), `native_call_ref` là call_id của nó, phần còn lại vào `pending_tool_calls`. Lượt
    model khác xóa hai key này (lời gọi còn treo của response trước không chạy nữa)."""
    if "last_outcome" not in update:
        return update
    outcome = update.get("last_outcome")
    if outcome and outcome.get("outcome_kind") == "tool_batch":
        calls, refs = outcome["calls"], outcome["call_refs"]
        rest = [{"call": call, "call_ref": ref} for call, ref in zip(calls[1:], refs[1:])]
        return {**update, "last_outcome": calls[0], "native_call_ref": refs[0], "pending_tool_calls": rest or None}
    return {**update, "native_call_ref": None, "pending_tool_calls": None}


def _decided_step(state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    return state["step_proposal"], state["step_decision"]


def _step_is_current(state: dict[str, Any]) -> bool:
    proposal, decision = _decided_step(state)
    return decision["proposal_revision"] == proposal["revision"]


def _rejected_update(state: dict[str, Any]) -> dict[str, Any]:
    """Bước bị từ chối/yêu cầu sửa: ghi hành động + corpus để không bị làm lại trong run."""
    proposal, _ = _decided_step(state)
    payload = proposal["payload"]
    update: dict[str, Any] = {}
    key = action_key(payload["action"]) if payload.get("action") else None
    if key is not None:
        update["rejected_actions"] = list(dict.fromkeys([*state.get("rejected_actions", []), key]))
    if payload.get("corpus_refs"):
        update["rejected_corpora"] = sorted({*state.get("rejected_corpora", []), *payload["corpus_refs"]})
    return update


def _failed(code: str, message: str) -> dict[str, Any]:
    return {"status": "failed", "failure": {"code": code, "message": message}}


def _finish_softly(note: str) -> dict[str, Any]:
    """Kết thúc mềm (Spec 036, AB-14) thay cho `failed`: lượt model kế tiếp là lượt cuối không tool, agent trả phần đã
    có kèm hạn chế; run `succeeded` với kết quả một phần (`model_output_invalid`)."""
    return {"force_finish": PartialResult(reason="model_output_invalid").model_dump(mode="json"), "finish_note": note,
            "repair_feedback": None}


def _finish_pending(state: dict[str, Any]) -> bool:
    """Node vừa yêu cầu kết thúc mềm và lượt cuối chưa chạy."""
    return bool(state.get("force_finish")) and not state.get("finishing") and state.get("status") != "failed"


_NO_PLAN = PlanState(plan_id="", status="revising")


class AgentState(TypedDict, total=False):
    run_id: str
    agent_id: str
    task_id: str | None
    objective: str
    input_refs: list[str]
    scope_ref: str
    history: list[dict[str, str]]
    # Run gốc (không có run cha): kiểm evidence của report cuối và cổng điều tra chỉ ở đây (Q15.10–11).
    is_root: bool
    last_outcome: dict[str, Any] | None
    # Kết quả delegate (agent con hoặc human task), keyed theo assignment_id.
    child_results: dict[str, dict[str, Any]]
    # Spec 054 §3b: assignment_id của kết quả con đã được nhắc trong câu tiến độ của run (không lặp ở câu sau).
    progress_seen: list[str]
    # Kết quả tool của chính run; corpus full_context và thẻ mục lục outline nạp đầu run nằm trong `knowledge_results`.
    metrics_results: list[dict[str, Any]]
    knowledge_results: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    # Tool connector đã kiểm drift trong run (kiểm một lần mỗi run, Spec 012).
    tool_manifest_verified: list[str]
    report: dict[str, Any] | None
    proposal: dict[str, Any] | None
    decision: dict[str, Any] | None
    receipt: dict[str, Any] | None
    status: RunStatus
    result: dict[str, Any] | None
    failure: dict[str, Any] | None
    evidence_repairs: int
    input_revision: int
    input_question: str
    # Spec 086: câu hỏi trắc nghiệm của câu đang chờ (`ChoiceQuestion` dạng JSON); None = câu hỏi chữ.
    input_choices: list[dict[str, Any]] | None
    # Spec 055 §6: câu hỏi `ask_member` đang chờ — người được hỏi và tên hiển thị (nhãn "Trả lời của <Người>").
    input_addressee: str | None
    input_addressee_name: str | None
    repair_feedback: str | None
    access_pending: bool
    access_revision: int
    # Node chạy lại sau khi requester trả lời wait access: node model, `tool` hoặc `effect`.
    access_retry: str
    # Review UX 04/10 (#4): resource bị từ chối của lần chờ quyền này (`knowledge:<corpus>`, `tool:<id>`…) và câu chờ quyền
    # dựng từ đó (`access_question` port); xóa khi requester trả lời.
    access_missing: list[str]
    access_question: str | None
    # Cổng điều tra (Spec 009 §6): chỉ run gốc được Coordinator bật khi Template khai (và request không ở `auto`).
    investigate_gate: bool
    investigate_confirmed: bool
    # Spec 054 §1: chế độ duyệt của request gốc (`auto` | `plan_first`), Coordinator đặt cho run gốc và run con; thiếu =
    # hành vi trước Spec 054 (kế hoạch chờ duyệt).
    approval_mode: str
    # Loop budget (B4): số lượt gọi model đã dùng trong run.
    model_steps: int
    # Spec 036: token (vào + ra) đã dùng trong run, chi phí lượt model gần nhất (dự báo lượt tới), lượt cuối đã dùng
    # (`finishing`), lý do kết quả một phần (`partial`, PartialResult JSON), lượt kế tiếp bắt buộc là lượt cuối
    # (`force_finish`, loop guard) và chuỗi lời gọi tool lỗi giống hệt liên tiếp (`tool_error_streak`).
    model_tokens: int
    last_step_tokens: int
    last_step_seconds: float
    finishing: bool
    partial: dict[str, Any] | None
    force_finish: dict[str, Any] | None
    # AB-14: vì sao run kết thúc mềm khi lý do không phải ngân sách (tool không khả dụng, vi phạm bằng chứng còn lại sau
    # lượt sửa); đi vào feedback của lượt cuối.
    finish_note: str | None
    tool_error_streak: dict[str, Any] | None
    # Spec 041: `<field>:<index>` → {step, seq, args, tool} của kết quả tool/knowledge của run (bước tạo ra, thứ tự),
    # để context lược kết quả cũ đã dùng thành một dòng tóm tắt. Thiếu = kết quả cũ hơn mọi kết quả có ghi chú.
    result_notes: dict[str, dict[str, Any]]
    # Spec 043 (protocol native): `call_id` của lời gọi tool đang chạy (`last_outcome`), các lời gọi còn lại của cùng
    # response ({call, call_ref}, chạy lần lượt qua gate) và lời gọi đã có kết quả ({call_id, result: "<field>:<index>"})
    # để lượt sau trả `function_call_output` đúng call_id. Thiếu = rỗng (protocol decision, checkpoint cũ).
    native_call_ref: str | None
    pending_tool_calls: list[dict[str, Any]] | None
    native_calls: list[dict[str, Any]]
    # Spec 046: input đã gửi model ở lượt trước (`harness.runtime.transcript`), lượt sau chỉ nối thêm. Thiếu = lượt đầu
    # dựng mới (checkpoint cũ resume được, mất cache một lượt).
    model_transcript: dict[str, Any] | None
    # Duyệt một bước (Phase H): proposal `step.approval`, decision, feedback cho lượt model kế tiếp.
    step_proposal: dict[str, Any] | None
    step_decision: dict[str, Any] | None
    step_pending: bool
    step_seq: int
    step_feedback: str | None
    rejected_actions: list[str]
    # Spec 172 §3: thẻ máy tính vừa được duyệt (`payload.computer`) cho đúng lời gọi `last_outcome` chạy lại; xóa sau lời
    # gọi đó (lời gọi khác không dùng được duyệt này).
    computer_approval: dict[str, Any] | None
    # Spec 170 §5: lời gọi máy tính trước trong cùng lô đã lỗi — lời gọi máy tính còn lại không chạy (chỉ trong lô).
    computer_halt: bool | None
    # Corpus cần duyệt (Template `requires_approval`) đã được duyệt / bị từ chối truy xuất trong run.
    approved_corpora: list[str]
    rejected_corpora: list[str]
    # Spec 019: tranh luận do run này điều phối (DebateState JSON), delegation của vòng đang chạy, lượt
    # hỏi phân xử và thông báo khi phân xử không hợp lệ. `debate_participant`: run con là một bên tranh
    # luận (evidence rule áp cho lập luận của nó như ở run gốc).
    debate: dict[str, Any] | None
    debate_pending: list[dict[str, Any]] | None
    judgment_revision: int
    judgment_notice: str | None
    debate_participant: bool
    # Spec 042: kế hoạch của run (PlanState JSON), proposal `plan.approval` đang chờ và quyết định của người duyệt,
    # thông báo cho lượt model kế tiếp (quyết định kế hoạch / bị chặn vì cần kế hoạch) và số lần đã nhắc.
    plan: dict[str, Any] | None
    plan_proposal: dict[str, Any] | None
    plan_decision: dict[str, Any] | None
    plan_feedback: str | None
    plan_notices: int
    # Spec 045: số lần run đã dừng theo yêu cầu tạm dừng (wait `<run>:paused:<n>`); thiếu = 0 (checkpoint cũ).
    pause_revision: int
    # Spec 051: số lần run đã chờ provider (wait `<run>:provider_backoff:<n>`); thiếu = 0.
    provider_waits: int
    # Spec 055 §5. Run con: số câu đã hỏi cha (wait `<run>:ask_parent:<n>`) và câu đang hỏi. Run cha: câu hỏi của con đang
    # được trả lời (lượt trả lời), câu trả lời chờ orchestrator giao cho con (đi trong lần chờ con kế tiếp), delegation của
    # lần chờ con đang dở (chờ lại sau lượt trả lời, không ghi assignment lần nữa).
    parent_question_revision: int
    parent_question: str
    child_question: dict[str, Any] | None
    child_answer: dict[str, Any] | None
    waiting_delegations: list[dict[str, Any]] | None
    # Spec 055 §4: số chỉ dẫn (`msg:<run>:guidance:<n>`) đã đưa vào history của run; thiếu = 0.
    guidance_revision: int
    # Spec 066 §3: lượt `guidance_waiting` đang dở (số chỉ dẫn đã thấy khi được đánh thức; None = không) và số
    # `task_message` run đã gửi (trần mỗi run).
    guidance_wake: int | None
    task_messages_sent: int


def delegate_round(outcome: DelegateOutcome, previous_results: dict[str, Any]) -> list[dict[str, Any]]:
    """Delegation của một lượt `delegate`, với `delegation_key` lưu do platform dựng (D-1, audit 01/10/2026).

    Assignment idempotent theo (run cha, delegation_key) để ghi lại đúng một lượt (retry sau wait access, chạy lại sau
    crash) không tạo con trùng. Key do model đặt có thể trùng key của lượt delegate trước trong cùng run; nếu giữ nguyên,
    lượt mới nhận lại assignment cũ và kết quả cũ. Vì vậy key đã có kết quả trong run (`child_results`) được đổi thành
    `<key>#<n>` (n nhỏ nhất từ 2 chưa dùng); key mới giữ nguyên nên lượt đầu và mọi run đang dở không đổi. Hàm tất định
    theo state tại node chờ, nên chạy lại node (resume, retry) cho đúng các key cũ. Key vòng tranh luận (`debate:`) do
    `await_debate_round` dựng riêng, không đi qua đây.
    """
    used = {value.get("delegation_key") for value in previous_results.values()}
    taken = used | {item.delegation_key for item in outcome.assignments}
    delegations = []
    for item in outcome.assignments:
        key = item.delegation_key
        if key in used:
            number = 2
            while f"{key}#{number}" in taken:
                number += 1
            key = f"{key}#{number}"
            taken.add(key)
        delegations.append({**item.model_dump(mode="json"), "delegation_key": key})
    return delegations


def _child_results(state: dict[str, Any]) -> dict[str, ChildResult]:
    return {key: ChildResult.model_validate(value) for key, value in state.get("child_results", {}).items()}


def _own_results(state: dict[str, Any]) -> ChildResult:
    """Kết quả tool của chính run, gói như một nhánh để dùng chung luật nguồn với kết quả con."""
    return ChildResult(
        assignment_id="self", delegation_key="self", child_run_id=state.get("run_id"),
        agent_id=state.get("agent_id", ""), status="succeeded",
        metrics_results=state.get("metrics_results", []),
        knowledge_results=state.get("knowledge_results", []),
        tool_results=state.get("tool_results", []),
    )


def _all_results(state: dict[str, Any]) -> list[ChildResult]:
    return [_own_results(state), *_child_results(state).values()]


def known_source_ids(state: dict[str, Any]) -> set[str]:
    """Source trả về trong cây của run: tool của chính run + evidence thô của mọi nhánh con."""
    return collect_source_ids(_all_results(state))


def history_source_refs(state: dict[str, Any]) -> dict[str, SourceRef]:
    """R-04 (Project Lead 04/10/2026): nguồn của câu trả lời trước trong cùng hội thoại cite được. Gồm `source_refs` của
    message history (và dòng tóm tắt Spec 055 §7) của chính run — history đã kiểm lại `source.read` theo requester hiện
    tại khi dựng, message bị bỏ vì quyền / tin "xem riêng" của người khác / hội thoại khác không có ở đây — và nguồn
    history mà nhánh con đã cite (`ChildResult.history_sources`). Mục không đúng dạng SourceRef bị bỏ (không cite được)."""
    refs: dict[str, SourceRef] = {}
    for message in state.get("history", []) or []:
        for ref in (message.get("source_refs") or []) if isinstance(message, Mapping) else []:
            try:
                source = ref if isinstance(ref, SourceRef) else SourceRef.model_validate(ref)
            except ValueError:
                continue
            refs.setdefault(source.source_id, source)
    for child in _child_results(state).values():
        for source in child.history_sources:
            refs.setdefault(source.source_id, source)
    return refs


def citable_source_ids(state: dict[str, Any]) -> set[str]:
    """Nguồn report cuối được cite: nguồn trong cây run + nguồn history (R-04). Đề xuất effect vẫn chỉ cite nguồn trong
    cây run (`known_source_ids`): bản bàn giao dựng lineage từ kết quả tool bền của run."""
    return known_source_ids(state) | set(history_source_refs(state))


def own_cited_source_refs(state: dict[str, Any], ids: Sequence[str]) -> list[Any]:
    """SourceRef đầy đủ của các nguồn trong `ids` do chính run trả về (tool, truy xuất, metrics). Retest 04/10: run gốc trả
    lời thẳng (không giao việc) chỉ cite trong report thì tin nhắn vẫn phải mang nguồn để "Chi tiết & nguồn" và kiểm quyền
    history lượt sau có lineage; nguồn của nhánh con đã đi theo kết quả con. R-04: nguồn cite từ history cũng vào đây."""
    own = _own_results(state)
    refs: dict[str, Any] = {}
    for metrics in own.metrics_results:
        for ref in metrics.source_refs:
            refs.setdefault(ref.source_id, ref)
    for result in [*own.knowledge_results, *own.tool_results]:
        for item in result.evidence:
            refs.setdefault(item.source_ref.source_id, item.source_ref)
    for source_id, ref in history_source_refs(state).items():
        refs.setdefault(source_id, ref)
    return [refs[item] for item in dict.fromkeys(ids) if item in refs]


def cited_source_ids(report: Report | None, source_refs: Sequence[Any] = ()) -> list[str]:
    """Source ID mà output cite (observation, giả thuyết, source_refs của report/final)."""
    ids: list[str] = []
    if report is not None:
        for item in report.observations:
            ids += item.source_refs
        for item in report.hypotheses:
            ids += item.source_refs
        ids += report.source_refs
    ids += [ref.source_id for ref in source_refs]
    return list(dict.fromkeys(ids))


def _drop_unverified(report: Report, known: set[str], violations: list[str]) -> Report:
    """Lượt cuối (Spec 036): không còn lượt để model sửa, nên claim trỏ nguồn không có (hoặc observation không nguồn)
    bị bỏ khỏi report kèm limitation liệt kê vi phạm; claim hợp lệ giữ nguyên."""
    observations = [item for item in report.observations if item.source_refs and set(item.source_refs) <= known]
    hypotheses = [item for item in report.hypotheses if set(item.source_refs) <= known]
    note = platform_message("budget.unverified_removed", details="; ".join(violations))
    return report.model_copy(update={
        "observations": observations, "hypotheses": hypotheses,
        "source_refs": [item for item in report.source_refs if item in known],
        "limitations": list(dict.fromkeys([*report.limitations, note]))})


def _unique(items: Sequence[Any]) -> list[Any]:
    seen: dict[str, Any] = {}
    for item in items:
        seen.setdefault(item.model_dump_json(), item)
    return list(seen.values())


def _base_context(state: dict[str, Any],
             phase: Literal["act", "synthesize", "revise", "repair", "step_decided", "debate_assess", "debate_summarize",
                            "plan_decided"],
             feedback: str | None = None, debate_config: DebateConfig | None = None,
             policy: ContextPolicy | None = None, plan_policy: PlanPolicy | None = None) -> ModelContext:
    """Context lượt model từ state. `policy` (Spec 041): kết quả tool cũ đã dùng thành dòng tóm tắt, kết quả con cô
    đọng; state (evidence thô) không đổi. `plan_policy` (Spec 042): agent bind tool `plan_update` → `planning` + kế hoạch của
    run kèm trạng thái từng bước."""
    view = view_state(state, policy, phase)
    proposal = state.get("proposal")
    debate = state.get("debate")
    option = None
    if debate_config is not None and not debate:
        option = DebateOption(participants=list(debate_config.participants), max_rounds=debate_config.max_rounds,
                              stop=debate_config.stop, judge=debate_config.judge)
    context = ModelContext(
        run_id=state["run_id"],
        agent_id=state["agent_id"],
        phase=phase,
        objective=state["objective"],
        input_refs=state.get("input_refs", []),
        scope_ref=state["scope_ref"],
        history=state.get("history", []),
        child_results=_child_results(state),
        metrics_results=state.get("metrics_results", []),
        knowledge_results=view.get("knowledge_results", []),
        tool_results=view.get("tool_results", []),
        proposal=Proposal.model_validate(proposal) if proposal else None,
        feedback=feedback,
        debate_option=option,
        debate=DebateState.model_validate(debate) if debate else None,
        planning=planning_option(plan_policy, state),
        plan=plan_context(state),
        native_calls=state.get("native_calls", []),
        approval_mode=state.get("approval_mode") if state.get("approval_mode") in ("auto", "plan_first") else None,
        can_ask_parent=state.get("is_root") is False and not state.get("debate_participant"),
    )
    return condense_children(context, policy)


def build_agent_graph(
    *,
    model: ModelPort,
    checkpointer: Any,
    effect: EffectPort | None = None,
    effect_catalog: EffectCatalogPort | None = None,
    evidence_rules: Sequence[EvidenceRuleSpec] = (),
    context_loader: ContextKnowledgePort | None = None,
    max_model_steps: int | None = None,
    max_tokens: int | None = None,
    metrics: MetricsPort | None = None,
    knowledge: KnowledgePort | None = None,
    retrieval_approvals: RetrievalApprovalPort | None = None,
    tools: ConnectorToolPort | None = None,
    tree_budget: TreeBudgetPort | None = None,
    debate: DebateConfig | None = None,
    debate_access: DebateSourceAccessPort | None = None,
    answer_stream: AnswerStreamPort | None = None,
    activity: ActivityPort | None = None,
    files: FileReadPort | None = None,
    memory: MemoryPort | None = None,
    meeting: MeetingPort | None = None,
    template_change: TemplateChangePort | None = None,
    routines: Any = None,
    notify: Any = None,
    computer: Any = None,
    computer_tools: Collection[str] | None = None,
    ticket_tools: Any = None,
    ticket_tool_ids: Collection[str] | None = None,
    sandbox_exec: SandboxExecPort | None = None,
    conversation_files: ConversationFilesPort | None = None,
    knowledge_tools: Collection[str] | None = None,
    files_tools: Collection[str] | None = None,
    skills: SkillLoader | None = None,
    context_policy: ContextPolicy | None = None,
    cached_input_weight: float = 1.0,
    planning: PlanPolicy | None = None,
    plan_store: PlanStorePort | None = None,
    pause: PausePort | None = None,
    provider_backoff: ProviderBackoff | None = None,
    agent_names: Mapping[str, str] | None = None,
    steering: RunSteeringPort | None = None,
    member_questions: MemberQuestionPort | None = None,
    access_question: Callable[[list[str]], str | None] | None = None,
    source_catalog: SourceCatalog | None = None,
    task_join: TaskJoinPort | None = None,
    task_context: TaskContextPort | None = None,
    max_task_messages: int = DEFAULT_MAX_TASK_MESSAGES,
    guidance_wake: Callable[[str], None] | None = None,
):
    """Một graph cho mọi agent; port tool/nguồn được inject theo binding của agent.

    - `max_model_steps` / `max_tokens` (B4, Spec 036): số lượt model / token tối đa mỗi run của agent này. None = không
      giới hạn (test không cấu hình). `tree_budget` (Spec 015, Spec 036): ngân sách lượt model, token và thời gian của
      cả cây run. Sắp hết ngân sách thì lượt cuối không tool và run `succeeded` với kết quả một phần (`partial`), không
      còn `failed` với `loop_budget_exceeded`/`tree_budget_exceeded` (trừ lượt của moderator tranh luận).
    - `metrics`/`knowledge`/`tools`: None = agent không được bind tool đó; outcome gọi tool đó (hoặc xin duyệt gọi
      tool) bị trả lại model sửa kèm danh sách tool khả dụng, vẫn gọi thì lượt cuối không tool (AB-04/AB-14/AB-21,
      không còn run `failed` với `tool_not_available`). `tools` là gate `tool.execute` (Spec 012): deny → chờ quyền; drift
      → run `failed` với `tool_drift`; lỗi khác là kết quả có cấu trúc trong `tool_results`. Port nào raise exception
      ngoài dự kiến (R-02) thì graph đổi thành kết quả lỗi model thấy (`_guarded_tool`), run không sập.
    - `retrieval_approvals` (luật Template, lớp sàn): truy xuất corpus cần duyệt dừng chờ requester
      trước khi chạy, ở mọi agent (Spec 015 §2).
    - `effect_catalog`: proposal effect phải khớp catalog của Template version run đã pin và ứng
      viên theo role; None thì mọi proposal bị trả model sửa (fail closed). Evidence rule áp ở agent
      đề xuất effect (mọi cấp); report cuối chỉ kiểm ở run gốc (Q15.11).
    - `context_loader` nạp corpus full_context và thẻ mục lục outline của agent trước lượt model đầu tiên.
    - Delegate: graph chỉ trả outcome và chờ (`WAIT_CHILDREN`); orchestrator ghi assignment, dispatch
      song song và resume run bằng kết quả khi đủ (Q15.2).
    - `debate` (Spec 019): `interaction` của agent moderator; None = agent không mở tranh luận được
      (`open_debate` → run `failed` với `debate_not_enabled`). `debate_access`: participant có được đọc
      nội dung nguồn của bên khác không; None = chỉ nhãn citation (fail closed).
    - `answer_stream` (Spec 021): chỉ run gốc mở sink cho mỗi lượt model để stream chữ `summary` của outcome
      final; run con không stream. None = tắt.
    - `activity` (Spec 025): dòng hoạt động của run (bước model, lời gọi tool, lần chạy sandbox; tóm tắt suy nghĩ
      của từng bước). None = không ghi. Lỗi ghi không chặn run.
    - `files` (Spec 026; Spec 063: phần đọc file đính kèm của `files_read`, thay `read_file`): đọc văn bản của file đính
      kèm được đưa cho run; None = agent không bind `files_read`. Kết quả vào `tool_results`.
    - `memory` (F16): built-in `memory` chạy sáu lệnh trên kho `/memories` của (org, agent); None = agent không
      bind `memory`. Kết quả (kèm evidence của revision) vào `tool_results`; lỗi lệnh là kết quả có cấu trúc, run
      không chết.
    - `meeting` (Spec 057 §4): built-in `calendar_find_free_slots` (khung giờ trống chung với đồng nghiệp); None = agent
      không bind tool đó. Kết quả vào `tool_results`.
    - `template_change` (Spec 058 §8): built-in `template_request_change` gửi yêu cầu sửa Template cho admin duyệt thay
      requester (không áp thay đổi); None = agent không bind tool đó. Kết quả vào `tool_results`.
    - `ticket_tools` (Spec 065): built-in `ticket_create`/`ticket_list`/`ticket_read`/`ticket_comment`/
      `ticket_update_status`, `template_read`, `trace_read` — một port, quyền của requester kiểm trong service;
      `ticket_tool_ids` = các tool trong nhóm agent bind (None = cả nhóm khi có port). Kết quả vào `tool_results`.
    - `sandbox_exec` (Spec 031 §2): built-in `sandbox_run` backend docker — code chạy trong container không mạng của
      cây run như tool call thường; None = agent không bind tool đó (hoặc backend hosted, code đi trong lượt model theo
      Spec 024, không qua `tool_request`). Kết quả vào `tool_results`.
    - `conversation_files` (Spec 031 §1, tách theo Spec 063): built-in `files_list` / `files_read` / `files_save` — file
      của hội thoại (bền qua các yêu cầu) và file của yêu cầu; `files_save` lưu file mới vào hội thoại kèm nguồn run đã
      dùng (`citable_source_ids`, ghi gốc). None = agent không bind tool file nào. Kết quả vào `tool_results`.
    - `knowledge_tools` / `files_tools` (Spec 063): tool built-in agent bind trong nhóm dùng chung port `knowledge` /
      `conversation_files` (`knowledge_search`/`knowledge_read`; `files_list`/`files_read`/`files_save`). None = cả
      nhóm khi có port.
    - `skills` (Spec 062 D24): built-in `skill_load` — thân skill bind cho agent theo snapshot đã pin (prompt native chỉ
      có danh sách skill). None = agent không bind skill nào. Kết quả vào `tool_results` (không evidence).
    - `context_policy` (Spec 041): context gọn — kết quả con cô đọng, kết quả tool cũ đã dùng thành dòng tóm tắt. None
      = context đủ như trước. `cached_input_weight`: trọng số token vào đã cache khi tính ngân sách (Spec 041 §4).
    - `planning` (Spec 042; Spec 062 sửa đổi 10/10/2026): agent được bind built-in tool `plan_update` (+ delegate của agent).
      Outcome `plan_proposal` (lời gọi tool) tạo / cập nhật kế hoạch và thẻ bước: chế độ duyệt Tự động áp dụng ngay, Duyệt
      kế hoạch chờ con người duyệt / sửa / yêu cầu lập lại (proposal `plan.approval`). Không có cổng: việc giao gắn bước
      khi khớp, không khớp vẫn chạy (không có thẻ bước). None = agent không bind tool (`plan_proposal` bị trả lại với
      thông báo).
    - `plan_store` (Spec 062, sửa đổi 12/10/2026): `created_at` của bản kế hoạch theo giờ database (cùng đồng hồ với tin
      tiến độ, không sớm hơn câu tiến độ của lượt gọi `plan_update` — F6) và bản áp dụng ngay (Tự động, bản sửa chỉ đổi câu chữ) được lưu ngay trong `record_plan` để thẻ kế hoạch
      hiện liền. None = giờ máy chạy graph, lưu khi hết đoạn graph như trước.
    - `pause` (Spec 045): cờ tạm dừng của request. Điểm an toàn là đầu các node có lượt model (`act`, `synthesize`,
      `revise`, `repair`) và đầu `run_tool` (trước lời gọi tool): có cờ → interrupt `wait_reason = paused`; tiếp tục kèm chỉ
      dẫn → chỉ dẫn vào `history` của run, dừng ở `run_tool` thì bỏ lời gọi tool đã chọn để lượt model quyết định lại.
      None = không tạm dừng được.
    - `provider_backoff` (Spec 051): lượt model lỗi tạm thời hết retry trong lượt → node có lượt model interrupt
      `wait_reason = provider_backoff` (`resume_after` theo lịch), worker chạy lại lượt đó cùng run; checkpoint giữ mọi
      kết quả tool/con đã có. None = lịch mặc định `30,30,30`.
    - `agent_names` (Spec 054 §6): tên hiển thị của agent trong registry (agent_id → tên) cho câu platform dựng (tin kế
      hoạch, câu tiến độ); thiếu thì dùng ID. Câu tiến độ (§3b) ghi qua `activity`, ở mọi run (Spec 055 §2: run con).
    - `steering` (Spec 055 §4): Điều hướng/Dừng riêng một run. Đầu node có lượt model: chỉ dẫn mới của run vào `history`
      (không interrupt, không ngắt lời gọi đang chạy; run đang chờ con nhận khi chạy tiếp); cờ Dừng → không gọi model,
      kết quả một phần `stopped_by_user` do platform lập. Đầu `run_tool`: cờ Dừng → bỏ lời gọi tool. None = tắt.
    - `member_questions` (Spec 055 §6): kiểm câu hỏi `ask_member` (thành viên phòng, không phải requester, trần số câu mỗi
      request); câu hỏi không dùng được trả lại model như hành động không dùng được. None = không hỏi thành viên được.
    - `access_question` (review UX 04/10 #4): ref resource bị từ chối → câu chờ quyền nêu nguồn thiếu (tên đọc được) và
      role cấp được, theo Template của run (`harness.runtime.access_needs`). None hoặc không dựng được → `ACCESS_QUESTION`.
    - `source_catalog` (sửa đổi Spec 050, 04/10/2026): tên đọc được của tool/corpus/agent theo Template của run, để
      `complete` dựng nguồn cho người đọc (`output.source_views`: tiêu đề, loại, `derived_from`, báo cáo của agent con).
      None = chỉ tên agent (`agent_names`); tiêu đề dữ liệu/tài liệu None.
    - `task_join` (Spec 062 §5): run gốc của request hội thoại — lượt đầu có `running_tasks` (việc khác của chính
      requester với cùng agent đang chạy); `task_join(#n)` chuyển tin mở request vào việc đó (trả lời hoặc điều hướng) và
      kết thúc run `succeeded` với dòng "→ Đã gửi vào #n …" (không câu trả lời riêng). None = không join.
    - `task_context` (Spec 066): lượt đầu có `handed_tasks` (việc đã xong agent này đã giao cho requester trong hội thoại),
      `continue_task` của assignment được kiểm trước khi giao (sai → trả model sửa), lượt `guidance_waiting` liệt kê việc
      đang chạy và `task_message` ghi chỉ dẫn cho run con (tối đa `max_task_messages` mỗi run). None = không tiếp nối, không
      nhắn được (lượt chỉ dẫn chỉ còn hỏi requester / chờ tiếp).
    - `guidance_wake` (Spec 066 §3): gọi ở đầu mỗi lượt model của run con, trước khi đọc chỉ dẫn — đánh thức run tổ tiên
      đang chờ con có chỉ dẫn mới (lượt `guidance_waiting` của nó chạy xong trước khi run con đọc chỉ dẫn). None = chỉ
      worker quét khi cây ổn định.
    """

    catalog = source_catalog or SourceCatalog(agents=dict(agent_names or {}))
    budgets = Budgets(run=RunLimits(steps=max_model_steps, tokens=max_tokens), tree=tree_budget,
                      cached_input_weight=cached_input_weight, provider=provider_backoff or ProviderBackoff(),
                      pause=pause)

    def display_name(ref: str) -> str:
        return (agent_names or {}).get(ref) or ref

    def step(state: AgentState, context: ModelContext, *, finalize: bool = True,
             check: ActionCheck | None = None) -> dict[str, Any]:
        streams = None
        if answer_stream is not None and state.get("is_root"):
            streams = partial(answer_stream.open, state["run_id"])
        with model_text_capture() as captured:
            update = _model_step(model, state, context, budgets, streams, activity, finalize=finalize,
                                 check=check or partial(action_problem, state))
        return unbatch(note_progress(state, update, captured.text))

    def note_progress(state: AgentState, update: dict[str, Any], text: str | None) -> dict[str, Any]:
        """Spec 054 §3b: lượt có lời gọi tool/giao việc → đúng một câu tiến độ (chữ model viết; không có thì câu
        platform dựng từ sự kiện của lượt). Spec 055 §2 (Q16): run con cũng vậy — câu của nó là tin "con → @cha" trong
        việc được giao (hiện trong phòng và khung việc). `progress_seen`: kết quả con đã được nhắc, để câu sau không lặp.

        Spec 062 (D19): run gốc chỉ ghi câu model viết — dòng vết của lượt (tool, đọc kỹ năng, giao việc, agent con xong)
        đã nói điều câu platform dựng sẽ nói; lượt gọi tool `plan_update` có chữ của model thì chữ đó cũng là câu tiến độ (lý do
        sửa kế hoạch đứng ngay trước bản sửa)."""
        outcome = update.get("last_outcome") or {}
        if outcome.get("outcome_kind") in {"task_message", "keep_waiting"}:
            return update  # Spec 066 §4: nhắn vào việc chỉ là dòng vết, không có câu tiến độ
        root = state.get("is_root") is True
        planned = root and outcome.get("outcome_kind") == "plan_proposal"
        if (activity is None or update.get("finishing")
                or (step_outcome(outcome) not in {"tool_call", "delegate"} and not planned)):
            return update
        seen = list(state.get("progress_seen") or [])
        children = state.get("child_results") or {}
        fresh = finished_children(children, seen)
        note, source = clean_note(text), "model"
        if note is None and (root or planned):
            return update
        if note is None:
            note, source = fallback_note(outcome, [children[key] for key in fresh], display_name,
                                         tools=catalog.tools), "platform"
        if note is None:
            return update
        step_no = update.get("model_steps", state.get("model_steps", 0))
        safely(lambda: activity.progress_noted(run_id=state["run_id"], agent_id=state["agent_id"], step_no=step_no,
                                               text=note, source=source), "progress_noted")
        return {**update, "progress_seen": [*seen, *fresh]} if fresh else update

    # --- Hành động model chọn có dùng được không (AB-04, AB-21) ---

    knowledge_bound = KNOWLEDGE_TOOL_IDS if knowledge_tools is None else frozenset(knowledge_tools)
    files_bound = FILES_TOOL_IDS if files_tools is None else frozenset(files_tools)
    ticket_bound = (frozenset() if ticket_tools is None else PLATFORM_QUERY_TOOL_IDS if ticket_tool_ids is None
                    else frozenset(ticket_tool_ids))
    computer_bound = (frozenset() if computer is None else COMPUTER_TOOL_IDS if computer_tools is None
                      else frozenset(computer_tools))

    def builtin_tools() -> list[str]:
        def grouped(tool: str, port: Any, bound: frozenset[str]) -> Any:
            return port if tool in bound else None

        return [name for name, port in (
            (METRICS_TOOL_ID, metrics),
            (KNOWLEDGE_SEARCH_TOOL_ID, grouped(KNOWLEDGE_SEARCH_TOOL_ID, knowledge, knowledge_bound)),
            (KNOWLEDGE_READ_TOOL_ID, grouped(KNOWLEDGE_READ_TOOL_ID, knowledge, knowledge_bound)),
            (FILES_LIST_TOOL_ID, grouped(FILES_LIST_TOOL_ID, conversation_files, files_bound)),
            (FILES_READ_TOOL_ID, grouped(FILES_READ_TOOL_ID, conversation_files or files, files_bound)),
            (FILES_SAVE_TOOL_ID, grouped(FILES_SAVE_TOOL_ID, conversation_files, files_bound)),
            (ARTIFACT_RENDER_TOOL_ID, grouped(ARTIFACT_RENDER_TOOL_ID, conversation_files, files_bound)),
            (MEMORY_TOOL_ID, memory), (MEETING_TOOL_ID, meeting), (TEMPLATE_CHANGE_TOOL_ID, template_change),
            (SANDBOX_TOOL_ID, sandbox_exec), (LOAD_SKILL_TOOL_ID, skills), (ROUTINE_LIST_TOOL_ID, routines),
            (NOTIFY_TOOL_ID, notify),
            (BROWSER_TOOL_ID, grouped(BROWSER_TOOL_ID, computer, computer_bound)),
            (COMPUTER_TOOL_ID, grouped(COMPUTER_TOOL_ID, computer, computer_bound)),
            *((tool, ticket_tools if tool in ticket_bound else None) for tool in sorted(PLATFORM_QUERY_TOOL_IDS)))
                if port is not None]

    def connector_tools(agent_id: str) -> list[str]:
        bound = getattr(tools, "bound_tools", None) if tools is not None else None
        return list(bound(agent_id)) if bound is not None else []

    def tool_not_bound(state: dict[str, Any], tool: str | None) -> str:
        available = ", ".join([*builtin_tools(), *connector_tools(state["agent_id"])])
        return platform_message("action.tool_not_bound", tool=tool or "?",
                                available=available or platform_message("action.no_tools"))

    def action_problem(state: dict[str, Any], outcome: dict[str, Any]) -> str | None:
        """Lý do hành động không dùng được (trả model sửa), None = được làm. Không suy luận ngữ nghĩa:

        - `tool_request` tool built-in agent không được bind, `tool_call` khi agent không bind tool connector nào → báo
          tool khả dụng (trước đây run `failed` với `tool_not_available`).
        - `step_approval` mà hành động là gọi tool: tool gọi trực tiếp được đều chỉ đọc (built-in, connector R/RX; tool
          ghi chỉ qua effect) nên không cần người duyệt — không tạo phiếu; tool không bind thì báo như trên. Xin duyệt
          giao việc hoặc bước chỉ mô tả bằng lời vẫn đi tiếp như cũ.
        """
        kind = outcome.get("outcome_kind")
        if kind == "ask_parent":  # Spec 055 §5: chỉ run con (không phải bên tranh luận), trong trần số câu hỏi
            if state.get("is_root") is not False or state.get("debate_participant"):
                return platform_message("ask_parent.root_only")
            if state.get("parent_question_revision", 0) >= MAX_PARENT_QUESTIONS:
                return platform_message("ask_parent.limit", count=str(MAX_PARENT_QUESTIONS))
            return None
        if kind == "answer_child":  # chỉ trong lượt trả lời (`answer_problem`)
            return platform_message("ask_parent.not_answer_turn")
        if kind in {"task_message", "keep_waiting"}:  # Spec 066 §3: chỉ trong lượt chỉ dẫn (`guidance_problem`)
            return platform_message("task_message.not_waiting")
        if kind == "delegate":  # Spec 066 §2: `continue_task` phải là việc đã xong của cùng agent, cùng người giao
            return next((problem for item in outcome.get("assignments", [])
                         if item.get("continue_task") and (problem := continue_problem(state, item)) is not None), None)
        if kind == "task_join":  # Spec 062 §5: chỉ run gốc, việc #n phải là việc đang chạy của requester với agent này
            if task_join is None or state.get("is_root") is not True:
                return platform_message("join.not_available")
            try:
                return task_join.problem(state["run_id"], int(outcome.get("task_number") or 0))
            except Exception:  # không kiểm được → làm như việc mới (fail closed)
                logger.warning("run %s: không kiểm được task_join", state["run_id"], exc_info=True)
                return platform_message("join.not_available")
        if kind == "human_request" and outcome.get("addressee"):
            # Spec 055 §6: `ask_member` — người được hỏi phải là thành viên phòng khác requester, trong trần số câu.
            if member_questions is None:
                return platform_message("member.not_available")
            try:
                return member_questions.problem(state["run_id"], str(outcome["addressee"]))
            except Exception:  # không kiểm được → không hỏi (fail closed), model chọn cách khác
                logger.warning("run %s: không kiểm được câu hỏi ask_member", state["run_id"], exc_info=True)
                return platform_message("member.not_available")
        if kind == "tool_batch":  # Spec 043: một lời gọi không dùng được → cả response trả lại model sửa
            return next((problem for call in outcome.get("calls", [])
                         if (problem := action_problem(state, call)) is not None), None)
        if kind == "tool_request":
            tool = outcome.get("tool")
            return None if tool in builtin_tools() else tool_not_bound(state, tool)
        if kind == "tool_call" and tools is None:
            # Agent không bind tool connector nào; có bind thì gateway trả lỗi `tool_not_bound` có cấu trúc như cũ.
            return tool_not_bound(state, outcome.get("tool_id"))
        if kind != "step_approval":
            return None
        action = outcome.get("action") or {}
        if action.get("outcome_kind") == "delegate":  # Spec 066 §2: bước giao việc cũng kiểm `continue_task`
            return action_problem(state, action)
        if action.get("outcome_kind") == "tool_request":
            tool = action.get("tool")
        elif action.get("outcome_kind") == "tool_call":
            tool = action.get("tool_id")
        else:
            return None
        if tool not in builtin_tools() and tool not in connector_tools(state["agent_id"]):
            return tool_not_bound(state, tool)
        return platform_message("action.read_needs_no_approval", tool=tool)

    def continue_problem(state: dict[str, Any], item: dict[str, Any]) -> str | None:
        assignment = str(item.get("continue_task") or "")
        if task_context is None:
            return platform_message("continue.invalid", assignment=assignment,
                                    reason=platform_message("continue.reason.unavailable"))
        try:
            return task_context.continue_problem(state["run_id"], str(item.get("target_agent_id") or ""), assignment)
        except Exception:  # không kiểm được → không tiếp nối (fail closed), model chọn việc mới
            logger.warning("run %s: không kiểm được continue_task", state["run_id"], exc_info=True)
            return platform_message("continue.invalid", assignment=assignment,
                                    reason=platform_message("continue.reason.unavailable"))

    def handed_tasks(state: dict[str, Any], phase: Any) -> list[str]:
        """Spec 066 §2: lượt đầu của run — việc đã giao có thể tiếp nối (ổn định cho prompt cache: chỉ một lần)."""
        if task_context is None or phase != "act" or state.get("model_steps") or state.get("debate_participant"):
            return []
        try:
            return list(task_context.handed_tasks(state["run_id"]))
        except Exception:  # không đọc được → việc giao mới không tiếp nối
            logger.warning("run %s: không đọc được việc đã giao", state["run_id"], exc_info=True)
            return []

    def _context(state: dict[str, Any], phase: Any, feedback: str | None = None) -> ModelContext:
        context = _base_context(state, phase, feedback, debate_config=debate, policy=context_policy,
                                plan_policy=planning)
        handed = handed_tasks(state, phase)
        if handed:
            context = context.model_copy(update={"handed_tasks": handed})
        if task_join is None or state.get("is_root") is not True:
            return context
        # Spec 062 §5: `task_join` ổn định trong run gốc (prompt cache); việc đang chạy chỉ ở lượt đầu.
        running: list[str] = []
        if phase == "act" and not state.get("model_steps"):
            try:
                running = list(task_join.running_tasks(state["run_id"]))
            except Exception:  # không đọc được → làm như việc mới
                logger.warning("run %s: không đọc được việc đang chạy của requester", state["run_id"], exc_info=True)
        return context.model_copy(update={"can_join_task": True, "running_tasks": running})

    # --- Tạm dừng (Spec 045) ---

    def pause_wait(state: dict[str, Any], revision: int, node_seq: int | None = None) -> dict[str, Any]:
        wait = {"wait": WAIT_HUMAN, "wait_reason": WAIT_PAUSED, "wait_id": f"{state['run_id']}:paused:{revision}",
                "wait_revision": revision}
        if node_seq is not None:
            wait["node_seq"] = node_seq
        return wait

    def apply_pause(state: dict[str, Any], resumed: Any, revision: int) -> dict[str, Any]:
        """Giá trị resume của một lần dừng → update (lần dừng, chỉ dẫn vào history)."""
        update: dict[str, Any] = {"pause_revision": revision}
        resumed = resumed if isinstance(resumed, dict) else {}
        guidance = str(resumed.get("guidance") or "").strip()
        if guidance:
            update["history"] = [*state.get("history", []), {
                "author_ref": resumed.get("actor_id") or "requester",
                "text": platform_message("pause.guidance", text=guidance)}]
        return update

    def pause_flag(run_id: str) -> bool:
        if pause is None:
            return False
        try:
            return bool(pause.pause_requested(run_id))
        except Exception:
            logger.warning("run %s: không đọc được cờ tạm dừng; chạy tiếp", run_id, exc_info=True)
            return False

    def pause_point(state: AgentState, node_seq: int | None = None) -> dict[str, Any] | None:
        """Điểm an toàn: None = chạy tiếp; ngược lại run đã dừng rồi được tiếp tục, trả update (lần dừng, chỉ dẫn).

        Không side effect trước `interrupt`. Lượt resume (`configurable.pause_resume` = lần dừng này) luôn đi nhánh
        interrupt để nhận giá trị resume, kể cả khi cờ của request đã xóa; node sau đó có `pause_revision` mới nên không
        dừng lại vì giá trị này. Cờ đọc lỗi → chạy tiếp (không phải cổng quyền). `node_seq` (Spec 051): vị trí của
        interrupt trong node có lượt model.
        """
        if pause is None:
            return None
        revision = state.get("pause_revision", 0) + 1
        try:
            configurable = get_config().get("configurable") or {}
        except RuntimeError:
            configurable = {}
        resuming = configurable.get(PAUSE_RESUME_KEY) == revision
        if not resuming and not pause_flag(state["run_id"]):
            return None
        resumed = interrupt(pause_wait(state, revision, node_seq))
        return apply_pause(state, resumed, revision)

    # --- Điều hướng và Dừng một run (Spec 055 §4) ---

    def stop_flag(run_id: str) -> bool:
        if steering is None:
            return False
        try:
            return bool(steering.stop_requested(run_id))
        except Exception:
            logger.warning("run %s: không đọc được cờ Dừng; chạy tiếp", run_id, exc_info=True)
            return False

    def stopped_update(state: dict[str, Any]) -> dict[str, Any]:
        """Run bị Dừng: không gọi model; kết quả một phần do platform lập từ phần đã có (kết quả tool/con giữ nguyên
        trong state, đi theo kết quả về run cha)."""
        stopped = PartialResult(reason=STOPPED_BY_USER, finished_by="platform")
        return {"last_outcome": platform_final(state, stopped), "finishing": True,
                "partial": stopped.model_dump(mode="json"), "native_call_ref": None, "pending_tool_calls": None}

    def apply_guidance(state: dict[str, Any]) -> dict[str, Any] | None:
        """Chỉ dẫn mới gửi cho riêng run (số thứ tự > `guidance_revision` của state) → update (history + số đã áp);
        None = không có gì mới. Không side effect: node chạy lại (resume, retry) đọc lại đúng các chỉ dẫn chưa áp."""
        if steering is None:
            return None
        seen = int(state.get("guidance_revision", 0) or 0)
        try:
            items = steering.guidance_since(state["run_id"], seen)
        except Exception:
            logger.warning("run %s: không đọc được chỉ dẫn; chạy tiếp", state["run_id"], exc_info=True)
            return None
        items = [item for item in items if int(item.get("revision", 0)) > seen and str(item.get("text") or "").strip()]
        if not items:
            return None
        def text(item: dict[str, Any]) -> str:
            if item.get("from_parent"):  # Spec 066 §3: `task_message` của agent giao việc
                return platform_message("run.parent_guidance", agent=display_name(str(item.get("author_ref") or "")),
                                        text=str(item["text"]).strip())
            return platform_message("run.guidance", text=str(item["text"]).strip())

        history = [*state.get("history", []), *({
            "author_ref": item.get("author_ref") or "requester", "text": text(item)} for item in items)]
        return {"history": history, "guidance_revision": max(int(item["revision"]) for item in items)}

    def wake_ancestors(state: dict[str, Any]) -> None:
        """Spec 066 §3: run tổ tiên đang chờ con có chỉ dẫn mới chạy lượt `guidance_waiting` trước khi run con đọc chỉ
        dẫn (tin `task_message` của nó tới ngay lượt này). Lỗi không chặn run con (worker quét lại khi cây ổn định)."""
        if guidance_wake is None or state.get("is_root") is not False:
            return
        try:
            guidance_wake(state["run_id"])
        except Exception as exc:
            _reraise_control_flow(exc)
            logger.warning("run %s: không đánh thức được run giao việc có chỉ dẫn mới", state["run_id"], exc_info=True)

    def model_node(node: Callable[[AgentState], dict[str, Any]], *,
                   pausable: bool = True) -> Callable[[AgentState], dict[str, Any]]:
        """Node có lượt model (Spec 045 + Spec 051).

        - Điểm an toàn đầu node (`pausable`): cờ tạm dừng → interrupt `paused`.
        - Lượt model trả `pause_requested` (cờ đặt giữa hai lần thử của port) → interrupt `paused`; trả `provider_backoff`
          → interrupt `provider_backoff` với `retry_after_seconds` theo lịch. Update của node bị bỏ (chưa ghi checkpoint);
          lượt cây đã được hoàn nên lượt chạy lại không tính hai lần.
        - Resume: node chạy lại từ đầu, phát lại `node_replay` interrupt đã có giá trị theo đúng thứ tự (LangGraph khớp giá
          trị resume theo vị trí interrupt trong node) và áp từng giá trị theo nội dung: tạm dừng → lần dừng + chỉ dẫn;
          chờ provider → đếm số lần đã chờ (hết lịch → §4). Checkpoint giữ mọi kết quả tool/con đã có nên không gọi lại
          tool đã xong.
        """
        def wrapped(state: AgentState) -> dict[str, Any]:
            try:
                configurable = get_config().get("configurable") or {}
            except RuntimeError:
                configurable = {}
            replay = configurable.get(NODE_REPLAY_KEY) if _resumed_task(configurable) else None
            view: dict[str, Any] = dict(state)
            extra: dict[str, Any] = {}
            waits = 0
            if replay is None:
                # Lần chạy đầu của node (hoặc tiếp tục lần dừng của checkpoint cũ, Spec 045).
                seq = 0
                paused = pause_point(state, node_seq=1) if pausable else None
                if paused is not None:
                    extra.update(paused)
                    view.update(paused)
                    seq = 1
            else:
                seq = int(replay)
                pending = configurable.get(NODE_PENDING_KEY)
                for index in range(1, seq + 1):
                    value = interrupt(pending if index == seq and isinstance(pending, dict) else
                                      replay_wait(view, index, waits))
                    value = value if isinstance(value, dict) else {}
                    if "provider_resume" in value:
                        waits += 1
                    if "pause_resume" in value:
                        applied = apply_pause(view, value, int(value["pause_resume"]))
                        extra.update(applied)
                        view.update(applied)
                if pausable and pause_flag(state["run_id"]):
                    interrupt(pause_wait(view, view.get("pause_revision", 0) + 1, seq + 1))
                    raise RuntimeError("interrupt tạm dừng không được có giá trị ở lần chạy này")
            if stop_flag(state["run_id"]):
                return {**extra, **stopped_update(view)}
            wake_ancestors(view)
            guided = apply_guidance(view)
            if guided is not None:
                extra.update(guided)
                view.update(guided)
            view[PROVIDER_WAITS_KEY] = waits
            update = dict(node(view))  # type: ignore[arg-type]
            retry_after = update.pop(RETRY_AFTER_KEY, None)
            signal = _provider_signal(update.get("last_outcome"))
            if signal == PAUSE_REQUESTED:
                interrupt(pause_wait(view, view.get("pause_revision", 0) + 1, seq + 1))
                raise RuntimeError("interrupt tạm dừng không được có giá trị ở lần chạy này")
            if signal == PROVIDER_BACKOFF:
                interrupt(provider_wait(view, waits, seq + 1, retry_after, update["last_outcome"]))
                raise RuntimeError("interrupt chờ provider không được có giá trị ở lần chạy này")
            result = {**extra, **update}
            if waits:
                result["provider_waits"] = state.get("provider_waits", 0) + waits
            return result
        wrapped.__name__ = node.__name__
        return wrapped

    def provider_wait(state: dict[str, Any], waits: int, node_seq: int, retry_after: float | None,
                      outcome: dict[str, Any]) -> dict[str, Any]:
        """Payload của lần chờ provider thứ `waits + 1` trong lần chạy node (Spec 051 §3)."""
        number = state.get("provider_waits", 0) + waits + 1
        delay = budgets.provider.delay(waits, retry_after)
        retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
        return {"wait": WAIT_HUMAN, "wait_reason": WAIT_PROVIDER,
                "wait_id": f"{state['run_id']}:provider_backoff:{number}", "wait_revision": number,
                "node_seq": node_seq, "retry_after_seconds": round(delay, 3), "retry_at": retry_at.isoformat(),
                "retry_after_provider": retry_after, "error": outcome.get("message"),
                # Tạm dừng khi đang chờ provider: run chuyển sang `paused` với lần dừng này (request_waits).
                "pause_revision": state.get("pause_revision", 0) + 1}

    def replay_wait(state: dict[str, Any], index: int, waits: int) -> dict[str, Any]:
        """Payload thay thế khi phát lại interrupt thứ `index` mà giá trị chưa được lưu (chỉ xảy ra khi thiếu payload
        gốc): chờ provider, thử lại ngay."""
        number = state.get("provider_waits", 0) + waits + 1
        return {"wait": WAIT_HUMAN, "wait_reason": WAIT_PROVIDER,
                "wait_id": f"{state['run_id']}:provider_backoff:{number}", "wait_revision": number,
                "node_seq": index, "retry_after_seconds": 0, "retry_at": datetime.now(timezone.utc).isoformat(),
                "pause_revision": state.get("pause_revision", 0) + 1}

    # --- Lượt model ---

    def load_context(state: AgentState) -> dict[str, Any]:
        try:
            loaded = context_loader.load(state["agent_id"], state["scope_ref"]) if context_loader else []
        except Exception as exc:
            # R-02: nguồn tài liệu nền lỗi ngoài dự kiến → một kết quả lỗi nạp sẵn (model thấy hạn chế), run chạy tiếp.
            _reraise_control_flow(exc)
            logger.error("run %s agent %s: nạp tài liệu nền lỗi (%s); chạy tiếp không có tài liệu nền", state["run_id"],
                         state["agent_id"], type(exc).__name__, exc_info=exc)
            loaded = [KnowledgeResult(status="error", strategy="full_context", query_id=f"full_context:{state['run_id']}",
                                      limitations=[platform_message("context.load_failed", error=type(exc).__name__)])]
        return {"knowledge_results": [result.model_dump(mode="json") for result in loaded]}

    def note_requested_skill(state: AgentState) -> None:
        """Spec 062 (D24): skill được yêu cầu bằng `/<skill_id>` đã nạp sẵn trong prompt — vẫn là một dòng hoạt động
        `skill_load` (bước 0, trước lượt model đầu) để người xem thấy skill nào được dùng. Idempotent theo khóa bước."""
        if skills is None or activity is None or state.get("model_steps"):
            return
        names = skills.names(state["agent_id"])
        skill_id = requested_skill(state.get("objective"))
        if skill_id not in names:
            return
        base = {"run_id": state["run_id"], "agent_id": state["agent_id"], "step_no": 0, "tool_id": LOAD_SKILL_TOOL_ID}
        label = platform_message("progress.tool_skill_requested", detail=names[skill_id])
        safely(lambda: activity.tool_started(**base, args_preview=json.dumps({"skill_id": skill_id}),
                                             activity_label=label), "tool_started")
        safely(lambda: activity.tool_finished(**base, status="ok", quality_flag=None, business_status=None,
                                              result_chars=None, duration_ms=0), "tool_finished")

    def act(state: AgentState) -> dict[str, Any]:
        plan_feedback = state.get("plan_feedback")
        step_feedback = state.get("step_feedback")
        feedback = "\n".join(item for item in (plan_feedback, step_feedback) if item) or None
        phase = "plan_decided" if plan_feedback else "step_decided" if step_feedback else "act"
        context = _context(state, phase, feedback)
        note_requested_skill(state)
        return {"status": "running", "step_feedback": None, "plan_feedback": None, "access_retry": "act",
                **step(state, context)}

    def synthesize(state: AgentState) -> dict[str, Any]:
        return {"access_retry": "synthesize", **step(state, _context(state, "synthesize"))}

    def revise(state: AgentState) -> dict[str, Any]:
        feedback = state["decision"]["comment"]
        return {**step(state, _context(state, "revise", feedback)), "access_retry": "revise", "evidence_repairs": 0}

    def repair(state: AgentState) -> dict[str, Any]:
        """Trả vi phạm evidence cho model sửa; harness không tự sửa nội dung. Feedback nêu từng vi phạm và các
        source_id cite được (AB-05), để model không phải đoán id."""
        update = step(state, _context(state, "repair", repair_notice(state)))
        outcome = update["last_outcome"]
        access_wait = outcome["outcome_kind"] == "human_request" and outcome["wait_reason"] == "access"
        return {**update, "access_retry": "repair",
                "repair_feedback": state["repair_feedback"] if access_wait else None}

    # --- Tool ---

    def request_retrieval_approval(state: AgentState, request: ToolRequestOutcome) -> dict[str, Any] | None:
        """Luật Template: corpus cần duyệt mà truy vấn chạm tới. None = không cần dừng."""
        if retrieval_approvals is None or request.tool not in KNOWLEDGE_TOOL_IDS:
            return None
        sensitive = retrieval_approvals.approval_targets(request.knowledge_query, scope_ref=state["scope_ref"])
        blocked = [corpus for corpus in sensitive if corpus in state.get("rejected_corpora", [])]
        if blocked:
            # Người duyệt đã từ chối corpus này trong run: không hỏi lại, không truy xuất.
            return {"step_feedback": platform_message("step.corpus_rejected", corpora=", ".join(blocked)),
                    "access_pending": False}
        pending = [corpus for corpus in sensitive if corpus not in state.get("approved_corpora", [])]
        if not pending:
            return None
        return build_step_proposal(
            state, origin="approval_rule", action=request.model_dump(mode="json"), corpus_refs=pending,
            description=platform_message("step.corpus_description", corpora=", ".join(pending),
                                         query=request.knowledge_query.query),
            reason=platform_message("step.corpus_reason"))

    def tool_unavailable(state: AgentState, tool: str | None, detail: str) -> dict[str, Any]:
        """Backstop (AB-14): hành động cần tool agent không có port (lượt model đã chặn trước qua `action_problem`, còn
        lại là bước đã duyệt từ trước khi có kiểm này) → kết thúc mềm thay vì run `failed` sau khi người đã duyệt."""
        logger.warning("run %s: tool %s không khả dụng (%s); chuyển lượt cuối", state["run_id"], tool, detail)
        return _finish_softly(platform_message("action.tool_unavailable_finish", tool=tool or "?", detail=detail))

    def run_connector_tool(state: AgentState) -> dict[str, Any]:
        request = ToolCallOutcome.model_validate(state["last_outcome"])
        if tools is None:
            return tool_unavailable(state, request.tool_id, "agent không được bind tool connector")
        verified = state.get("tool_manifest_verified", [])
        # Spec 111 §6: URL của tool đọc trang phải đến từ requester hoặc nguồn link tin được của run (không do model ghép).
        url_refusal = getattr(tools, "url_refusal", None)
        refused = url_refusal(request, run_id=state["run_id"], agent_id=state["agent_id"], results=lambda: [
            *state.get("tool_results", []), *state.get("knowledge_results", [])]) if url_refusal else None
        try:
            result = refused or tools.call_tool(request, run_id=state["run_id"], agent_id=state["agent_id"],
                                                scope_ref=state["scope_ref"],
                                                verify_manifest=request.tool_id not in verified)
        except ToolDrift as drift:
            return _failed("tool_drift", str(drift))
        if result.status == "denied":
            # Không lưu kết quả bị từ chối vào context/checkpoint; run chờ quyền rồi gọi lại.
            return {"access_pending": True, "access_retry": "tool", "access_missing": [f"tool:{request.tool_id}"]}
        if result.args is None:  # Spec 050: args có cấu trúc của lời gọi → nhãn chú giải nguồn
            result = result.model_copy(update={"args": dict(request.args)})
        update: dict[str, Any] = {"access_pending": False,
                                  "tool_results": [*state.get("tool_results", []), result.model_dump(mode="json")]}
        if result.status == "ok" and result.reused_from_call is None and request.tool_id not in verified:
            update["tool_manifest_verified"] = [*verified, request.tool_id]
        return update

    def record_side_tokens(state: AgentState, usage) -> dict[str, Any]:
        """Token model gọi trong tool (rerank của knowledge_search, ADR 010 sửa đổi 01/10) tính vào ngân sách run/cây và
        sổ `run_usage` như một lượt model, nhưng không tính là một bước."""
        if not usage.total:
            return {}
        if budgets.tree is not None:
            try:
                budgets.tree.record_tokens(state["run_id"], agent_id=state["agent_id"], input_tokens=usage.input_tokens,
                                           output_tokens=usage.output_tokens,
                                           cached_input_tokens=usage.cached_input_tokens)
            except Exception:  # sổ usage lỗi: không làm hỏng lượt tool; ngân sách run vẫn đếm trong state
                logger.warning("run %s: không ghi được token rerank vào ngân sách cây", state["run_id"], exc_info=True)
        return {"model_tokens": state.get("model_tokens", 0) + usage.weighted(budgets.cached_input_weight)}

    def run_tool(state: AgentState) -> dict[str, Any]:
        """Điểm an toàn trước lời gọi tool (Spec 045): tiếp tục kèm chỉ dẫn thì bỏ lời gọi tool model đã chọn (route về
        `act`, lượt model quyết định lại theo chỉ dẫn); tiếp tục không chỉ dẫn thì gọi đúng tool đó.

        Spec 055 §4: cờ Dừng của run → không gọi tool (cả phần còn lại của lô); `act` kết thúc run với kết quả một phần."""
        if stop_flag(state["run_id"]):
            return {"pending_tool_calls": None, "access_pending": False}
        paused = pause_point(state)
        if paused is None:
            return call_batch(state)
        if "history" in paused:
            # Lời gọi đã chọn (và phần còn lại của lô, Spec 043) không chạy; lượt model sau nhận `not_executed`.
            return {**paused, "pending_tool_calls": None}
        return {**paused, **call_batch({**state, **paused})}  # type: ignore[typeddict-item]

    def call_batch(state: AgentState) -> dict[str, Any]:
        """Gọi tool của `last_outcome`, rồi (Spec 043, protocol native) lần lượt các lời gọi còn lại của cùng response
        (`pending_tool_calls`) — mỗi lời gọi qua đúng gate, loop guard và dòng hoạt động như một lời gọi lẻ. Dừng ở lời
        gọi phải chờ (quyền, duyệt corpus), làm run dừng (`failed`) hoặc kích hoạt lượt cuối (loop guard): lời gọi đó ở
        lại `last_outcome` (chạy lại sau khi chờ), phần còn lại ở `pending_tool_calls`. Một node, không thêm superstep."""
        update = call_tool(state)
        merged = {**state, **update}
        total = dict(update)
        index = 0
        halted = _computer_failed(state, update)
        while merged.get("pending_tool_calls") and not _batch_stops(update):
            following, *rest = merged["pending_tool_calls"]
            moved = {"last_outcome": following["call"], "native_call_ref": following["call_ref"],
                     "pending_tool_calls": rest or None, "computer_halt": halted or None}
            index += 1
            update = call_tool({**merged, **moved}, index)  # type: ignore[typeddict-item]
            halted = halted or _computer_failed(merged, update)
            merged = {**merged, **moved, **update}
            total.update(moved)
            total.update(update)
        if "computer_halt" in total:
            total["computer_halt"] = None
        return total

    def _computer_failed(state: AgentState, update: dict[str, Any]) -> bool:
        """Spec 170 §5: lời gọi máy tính vừa lỗi → các lời gọi máy tính sau trong cùng lô không chạy."""
        outcome = state.get("last_outcome") or {}
        if outcome.get("tool") not in COMPUTER_TOOL_IDS:
            return False
        results = update.get("tool_results") or []
        return len(results) > len(state.get("tool_results", [])) and results[-1].get("status") == "error"

    def _batch_stops(update: dict[str, Any]) -> bool:
        return bool(update.get("status") == "failed" or update.get("access_pending") or update.get("step_pending")
                    or update.get("force_finish"))

    def _record_native(state: AgentState, update: dict[str, Any]) -> dict[str, Any]:
        """Lời gọi native có kết quả mới → `native_calls` (call_id, vị trí kết quả)."""
        ref = state.get("native_call_ref")
        if not ref:
            return update
        for field in ("tool_results", "metrics_results", "knowledge_results"):
            if field in update and len(update[field]) > len(state.get(field, [])):
                record = {"call_id": ref, "result": f"{field}:{len(update[field]) - 1}"}
                return {**update, "native_calls": [*state.get("native_calls", []), record]}
        return update

    def call_tool(state: AgentState, index: int = 0) -> dict[str, Any]:
        """Gọi tool (built-in hoặc connector); Spec 025: báo `tool.call_started`/`tool.call_finished` quanh lời gọi
        (args rút gọn, trạng thái, cờ chất lượng, số ký tự kết quả; không kèm nội dung kết quả). `index`: vị trí của lời
        gọi trong lô song song của cùng lượt model (Spec 062 D19: mỗi lời gọi một dòng hoạt động; lời gọi đầu giữ khóa
        cũ)."""
        step_no = state.get("model_steps", 0)
        tool_id, preview = tool_args_preview(state["last_outcome"])
        if activity is None:
            return _record_native(state, note_new_results(state, _guard_repeats(state, _guarded_tool(state)),
                                                          step=step_no, args=preview, tool=tool_id))
        base = {"run_id": state["run_id"], "agent_id": state["agent_id"], "step_no": step_no, "tool_id": tool_id,
                **({"call_index": index} if index else {})}
        label = tool_activity_label(named_files(state, state["last_outcome"]),
                                    skill_names=skills.names(state["agent_id"])
                                    if skills is not None and tool_id == LOAD_SKILL_TOOL_ID else None,
                                    tools=catalog.tools)
        safely(lambda: activity.tool_started(**base, args_preview=preview, activity_label=label), "tool_started")
        started = time.monotonic()
        update: dict[str, Any] = {}
        try:
            update = _record_native(state, note_new_results(state, _guard_repeats(state, _guarded_tool(state)),
                                                            step=step_no, args=preview, tool=tool_id))
        finally:
            facts = _tool_facts(state, update)
            if facts is not None:
                status, quality, business, chars = facts
                connection = _connection_needed(state, update)
                safely(lambda: activity.tool_finished(
                    **base, status=status, quality_flag=quality, business_status=business, result_chars=chars,
                    duration_ms=_elapsed_ms(started), **({"connection_needed": connection} if connection else {})),
                    "tool_finished")
        return update

    def named_files(state: AgentState, outcome: dict[str, Any]) -> dict[str, Any]:
        """F11 (sửa đổi 12/10/2026): `files_read`/`files_save` theo `file_id` → nhãn dòng vết dùng tên file (tra theo id),
        không bao giờ id `rf_…`. Chỉ cho nhãn; outcome thật không đổi. Tra lỗi → nhãn không có tên."""
        query = outcome.get("conversation_files_query") or {}
        lookup = getattr(conversation_files, "file_name", None)
        if query.get("name") or not query.get("file_id") or lookup is None:
            return outcome
        name = safely(lambda: lookup(str(query["file_id"]), run_id=state["run_id"]), "file_name")
        return {**outcome, "conversation_files_query": {**query, "name": name}} if name else outcome

    def _guard_repeats(state: AgentState, update: dict[str, Any]) -> dict[str, Any]:
        """Loop guard (Spec 036 §5): lời gọi tool lỗi lặp lại y hệt (tool + đối số + lỗi) liên tiếp. Lần lặp thứ nhất:
        kết quả tool mang thêm ghi chú của platform; lần lặp thứ hai: lượt model kế tiếp là lượt cuối không tool với
        lý do `repeated_tool_error`. Lời gọi khác hoặc thành công thì đếm lại."""
        for field in ("tool_results", "metrics_results", "knowledge_results"):
            if field in update and len(update[field]) > len(state.get(field, [])):
                break
        else:
            return update  # tool chưa chạy (chờ quyền/duyệt) hoặc run dừng: không đổi chuỗi
        result = update[field][-1]
        key = tool_error_key(state["last_outcome"], result)
        if key is None:
            return {**update, "tool_error_streak": None}
        streak = state.get("tool_error_streak") or {}
        count = streak.get("count", 0) + 1 if streak.get("key") == key else 1
        update = {**update, "tool_error_streak": {"key": key, "count": count}}
        if count >= 2:
            noted = {**result, "limitations": [*result.get("limitations", []), platform_message("tool.repeated_error")]}
            update[field] = [*update[field][:-1], noted]
        if count >= 3:
            update["force_finish"] = PartialResult(reason="repeated_tool_error").model_dump(mode="json")
        return update

    def _tool_facts(state: AgentState, update: dict[str, Any]):
        """Kết quả mới của lượt gọi tool (so với state trước) → facts, không giữ nội dung kết quả."""
        if update.get("step_pending"):
            return "waiting", None, None, None  # corpus cần duyệt: tool chưa chạy, chờ người duyệt
        if update.get("access_pending") or ("step_feedback" in update and len(update) <= 2):
            return "denied", None, None, None  # thiếu quyền (chờ quyền) hoặc corpus đã bị từ chối trong run
        if update.get("status") == "failed" or not update:
            return "error", None, None, None
        for field in ("tool_results", "metrics_results", "knowledge_results"):
            if field in update and len(update[field]) > len(state.get(field, [])):
                return tool_result_facts(update[field][-1])
        return "error", None, None, None

    def _connection_needed(state: AgentState, update: dict[str, Any]) -> dict[str, Any] | None:
        """Spec 137: tài khoản connector cần kết nối của kết quả tool MCP mới (gateway dựng) → dòng hoạt động."""
        results = update.get("tool_results") or []
        if len(results) <= len(state.get("tool_results", [])):
            return None
        need = results[-1].get("connection_needed") if isinstance(results[-1], dict) else None
        return need if isinstance(need, dict) else None

    def _guarded_tool(state: AgentState) -> dict[str, Any]:
        """Ranh giới tool (R-02, review 03/10/2026): exception ngoài dự kiến của một lời gọi tool (connector/MCP, file
        sandbox của connector, `knowledge_search`/`knowledge_read`, `metrics_query`, `files_read`, luật duyệt corpus) thành
        kết quả lỗi model
        thấy ở lượt sau, đếm như mọi lỗi tool (loop guard Spec 036 §5), thay vì làm sập run — và run cha đang chạy run con
        này trong lượt của nó. Exception điều khiển luồng lan nguyên (`_reraise_control_flow`)."""
        try:
            return _run_tool(state)
        except Exception as exc:
            _reraise_control_flow(exc)
            return tool_failed(state, exc)

    def tool_failed(state: AgentState, exc: Exception) -> dict[str, Any]:
        """Kết quả lỗi của lời gọi tool vừa raise, đúng field của tool. Model chỉ thấy câu của platform kèm tên loại
        exception (không stack trace, không nội dung lỗi có thể chứa secret/URL); traceback ghi ở log server."""
        outcome = state["last_outcome"]
        connector = outcome["outcome_kind"] == "tool_call"
        tool = str((outcome.get("tool_id") if connector else outcome.get("tool")) or "?")
        logger.error("run %s agent %s: tool %s raise %s; trả kết quả lỗi cho model", state["run_id"], state["agent_id"],
                     tool, type(exc).__name__, exc_info=exc)
        message = platform_message("tool.internal_error", tool=tool, error=type(exc).__name__)
        if connector or tool in {*FILES_TOOL_IDS, MEMORY_TOOL_ID, MEETING_TOOL_ID, TEMPLATE_CHANGE_TOOL_ID,
                                 SANDBOX_TOOL_ID, LOAD_SKILL_TOOL_ID, ROUTINE_LIST_TOOL_ID, NOTIFY_TOOL_ID,
                                 *PLATFORM_QUERY_TOOL_IDS, *COMPUTER_TOOL_IDS}:
            field = "tool_results"
            result: Any = ToolCallResult(tool_id=tool, call_id=uuid.uuid4().hex, status="error",
                                         error=ToolCallError(code="internal_error", message=message),
                                         args=dict(outcome.get("args") or {}) if connector else None)
        elif tool == METRICS_TOOL_ID:
            field = "metrics_results"
            query = MetricQuery.model_validate(outcome["metric_query"])
            result = MetricsResult(status="error", metric_id=query.metric_id,
                                   window=MetricWindow(start=query.window_start, end=query.window_end),
                                   dimensions=query.dimensions, unit="unknown", formula_ref="unknown",
                                   limitations=[message])
        else:
            field = "knowledge_results"
            query = outcome.get("knowledge_query") or {}
            result = KnowledgeResult(status="error", query_id=uuid.uuid4().hex,
                                     strategy="outline" if query.get("section_refs") else "indexed",
                                     corpus_refs=list(query.get("corpus_refs") or []), limitations=[message])
        return {"access_pending": False, field: [*state.get(field, []), result.model_dump(mode="json")]}

    def _run_tool(state: AgentState) -> dict[str, Any]:
        if state["last_outcome"]["outcome_kind"] == "tool_call":
            return run_connector_tool(state)
        request = ToolRequestOutcome.model_validate(state["last_outcome"])
        from task_services.platform import Denied
        try:
            side_tokens: dict[str, Any] = {}
            gated = request_retrieval_approval(state, request)
            if gated is not None:
                return gated
            if request.tool == "memory":
                if memory is None:
                    return tool_unavailable(state, "memory", "agent không được bind memory")
                result = memory.run(request.memory_query, run_id=state["run_id"], agent_id=state["agent_id"],
                                    scope_ref=state["scope_ref"], call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == MEETING_TOOL_ID:
                if meeting is None:
                    return tool_unavailable(state, MEETING_TOOL_ID, f"agent không được bind {MEETING_TOOL_ID}")
                result = meeting.find(request.meeting_query, run_id=state["run_id"], scope_ref=state["scope_ref"],
                                      call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == TEMPLATE_CHANGE_TOOL_ID:
                if template_change is None:
                    return tool_unavailable(state, TEMPLATE_CHANGE_TOOL_ID,
                                            f"agent không được bind {TEMPLATE_CHANGE_TOOL_ID}")
                result = template_change.propose(request.template_change_query, run_id=state["run_id"],
                                                 scope_ref=state["scope_ref"], call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == SANDBOX_TOOL_ID:
                if sandbox_exec is None:
                    return tool_unavailable(state, SANDBOX_TOOL_ID,
                                            "agent không được bind sandbox_run (hoặc sandbox chạy hosted, không qua "
                                            "tool_request)")
                result = sandbox_exec.run(request.sandbox_query.code, run_id=state["run_id"],
                                          agent_id=state["agent_id"], scope_ref=state["scope_ref"],
                                          call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool in FILES_TOOL_IDS:
                query = request.conversation_files_query
                if request.tool not in builtin_tools():
                    return tool_unavailable(state, request.tool, f"agent không được bind {request.tool}")
                if (request.tool == FILES_READ_TOOL_ID and files is not None and query.file_id
                        and files.serves(state["run_id"], query.file_id)):
                    # Spec 063 (thay `read_file`, Spec 026): file văn bản đính kèm được đưa cho run đọc theo đoạn ký
                    # tự, quyền theo nguồn `file:<file_id>`.
                    result = files.read_file(FileQuery(file_id=query.file_id, offset=query.offset or 0,
                                                       limit=query.limit),
                                             run_id=state["run_id"], scope_ref=state["scope_ref"],
                                             call_id=uuid.uuid4().hex)
                elif conversation_files is None:
                    return tool_unavailable(state, request.tool, f"agent không được bind {request.tool}")
                else:
                    # Spec 031 §1: file lưu vào hội thoại ghi nguồn run đã dùng (cây run + history) làm gốc của file.
                    # Spec 068 §7, §8.1: `artifact_render data` / `artifact_key` kiểm nguồn trong cây run — kết quả tool của chính run nằm ở state
                    # (chưa có ở DB), gate "tool đọc gọi trực tiếp" là của gateway connector của run.
                    extra = ({"artifact_data": ArtifactDataContext(
                        own_results=state.get("tool_results", []),
                        source_problem=getattr(tools, "source_problem", None))}
                        if query.op == "artifact" and (query.data or query.artifact_key) else {})
                    result = conversation_files.run(query, run_id=state["run_id"], agent_id=state["agent_id"],
                                                    scope_ref=state["scope_ref"], call_id=uuid.uuid4().hex,
                                                    sources=sorted(citable_source_ids(state)), **extra)
                field = "tool_results"
            elif request.tool == ROUTINE_LIST_TOOL_ID:
                # Spec 063 §3 (C4): routine của chính requester.
                if routines is None:
                    return tool_unavailable(state, ROUTINE_LIST_TOOL_ID, f"agent không được bind {ROUTINE_LIST_TOOL_ID}")
                result = routines.run(request.routine_query, run_id=state["run_id"], scope_ref=state["scope_ref"],
                                      call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == NOTIFY_TOOL_ID:
                # Spec 063 §3 (C5): thông báo chuông cho requester của run (không người nhận nào khác).
                if notify is None:
                    return tool_unavailable(state, NOTIFY_TOOL_ID, f"agent không được bind {NOTIFY_TOOL_ID}")
                result = notify.send(request.notify_query, run_id=state["run_id"], agent_id=state["agent_id"],
                                     scope_ref=state["scope_ref"], call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool in COMPUTER_TOOL_IDS:
                # Spec 170–172: máy tính riêng của agent theo requester. Hành động hệ quả / đăng nhập / giao bước dừng
                # chờ người (luật của platform, không qua bộ duyệt tự động); duyệt xong lời gọi chạy lại kèm thẻ đã
                # duyệt, đúng một lần.
                if computer is None or request.tool not in computer_bound:
                    return tool_unavailable(state, request.tool, f"agent không được bind {request.tool}")
                if state.get("computer_halt"):
                    halted = ToolCallResult(
                        tool_id=request.tool, call_id=state.get("native_call_ref") or uuid.uuid4().hex, status="error",
                        error=ToolCallError(code="tool_error", message=COMPUTER_HALT_TEXT[request.tool]))
                    return {"access_pending": False,
                            "tool_results": [*state.get("tool_results", []), halted.model_dump(mode="json")]}
                approval = state.get("computer_approval")
                outcome = computer.run(request, run_id=state["run_id"], agent_id=state["agent_id"],
                                       scope_ref=state["scope_ref"],
                                       call_id=state.get("native_call_ref") or uuid.uuid4().hex, approval=approval)
                if not isinstance(outcome, ToolCallResult):
                    gate = build_step_proposal(state, origin="approval_rule", action=request.model_dump(mode="json"),
                                               description=outcome.description, reason=outcome.reason,
                                               computer=outcome.approval)
                    return {**gate, "access_pending": False, "computer_approval": None}
                result = outcome
                field = "tool_results"
                side_tokens = {"computer_approval": None} if approval is not None else {}
            elif request.tool in PLATFORM_QUERY_TOOL_IDS:
                # Spec 065: ticket / template_read / trace_read dưới danh tính requester (service kiểm quyền, có audit).
                if ticket_tools is None or request.tool not in ticket_bound:
                    return tool_unavailable(state, request.tool, f"agent không được bind {request.tool}")
                result = ticket_tools.run(request, run_id=state["run_id"], agent_id=state["agent_id"],
                                          scope_ref=state["scope_ref"], call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == LOAD_SKILL_TOOL_ID:
                if skills is None:
                    return tool_unavailable(state, LOAD_SKILL_TOOL_ID, "agent không bind skill nào")
                result = skills.run(request.skill_query, agent_id=state["agent_id"], call_id=uuid.uuid4().hex)
                field = "tool_results"
            elif request.tool == METRICS_TOOL_ID:
                if metrics is None:
                    return tool_unavailable(state, METRICS_TOOL_ID, f"agent không được bind {METRICS_TOOL_ID}")
                result = metrics.read_metrics(request.metric_query, scope_ref=state["scope_ref"])
                field = "metrics_results"
            else:
                if request.tool not in builtin_tools():
                    return tool_unavailable(state, request.tool, f"agent không được bind {request.tool}")
                # Spec 053: đọc section corpus outline đối chiếu với thẻ mục lục đã nạp đầu run (phiên bản tài liệu).
                outlines = ({"outlines": [KnowledgeResult.model_validate(item)
                                          for item in state.get("knowledge_results", [])
                                          if item.get("strategy") == "outline" and preloaded_knowledge(item)]}
                            if request.knowledge_query.section_refs else {})
                with usage_capture() as side_usage:
                    result = knowledge.retrieve_evidence(request.knowledge_query, scope_ref=state["scope_ref"],
                                                         approved_corpora=frozenset(state.get("approved_corpora", [])),
                                                         **outlines)
                side_tokens = record_side_tokens(state, side_usage)
                field = "knowledge_results"
        except Denied as denied:
            missing = [denied.resource] if getattr(denied, "resource", None) else denied_refs(request)
            return {"access_pending": True, "access_retry": "tool", "access_missing": missing}
        if result.status == "denied":
            # Không lưu denied payload có thể chứa metadata nhạy cảm vào context/checkpoint.
            return {"access_pending": True, "access_retry": "tool", "access_missing": denied_refs(request)}
        return {"access_pending": False, field: [*state.get(field, []), result.model_dump(mode="json")], **side_tokens}

    # --- Chờ con người: input, access ---

    def prepare_input(state: AgentState) -> dict[str, Any]:
        outcome = HumanRequestOutcome.model_validate(state["last_outcome"])
        addressee = outcome.addressee
        name = None
        if addressee is not None and member_questions is not None:
            name = safely(lambda: member_questions.display_name(state["run_id"], addressee), "member_display_name")
        choices = [item.model_dump(mode="json") for item in outcome.choices] if outcome.choices else None
        return {"input_revision": state.get("input_revision", 0) + 1, "input_question": outcome.question,
                "input_choices": choices, "input_addressee": addressee, "input_addressee_name": name or addressee}

    def await_input(state: AgentState) -> dict[str, Any]:
        revision = state["input_revision"]
        addressee = state.get("input_addressee")
        choices = state.get("input_choices")
        wait = {"wait": WAIT_HUMAN, "wait_reason": "input", "wait_id": f"{state['run_id']}:input:{revision}",
                "wait_revision": revision, "question": state["input_question"]}
        if choices:
            # Spec 086: phương án đi cùng wait (orchestrator ghi `runs.output.choices`, tin câu hỏi mang thẻ trắc nghiệm).
            wait["choices"] = choices
        if addressee:
            # Spec 055 §6: câu hỏi cho một thành viên phòng; người đó hoặc requester trả lời (API kiểm).
            wait.update(wait_id=f"{state['run_id']}:{MEMBER_WAIT}:{revision}", addressee=addressee)
        reply = interrupt(wait)
        text = reply["text"]
        if choices and reply.get("choice_answers"):
            # Spec 086: model đọc "câu hỏi → phương án" (API đã kiểm câu trả lời theo đúng câu đã hỏi; lệch thì giữ chữ
            # của tin trả lời).
            try:
                text = model_answer_text(choices, reply["choice_answers"])
            except ValueError:
                pass
        if addressee:
            # Câu trả lời là input dữ liệu, ghi rõ ai trả lời; không cấp quyền, không là phê duyệt.
            name = state.get("input_addressee_name") or addressee
            key = "member.answer" if reply["actor_id"] == addressee else "member.answer_by_requester"
            text = platform_message(key, name=name, text=text)
        return {"input_addressee": None, "input_addressee_name": None, "input_choices": None,
                "history": [*state.get("history", []),
                            {"author_ref": state["agent_id"],
                             "text": render_choices_text(state["input_question"], choices)},
                            {"author_ref": reply["actor_id"], "text": text}]}

    def prepare_access(state: AgentState) -> dict[str, Any]:
        """Review UX 04/10 (#4): câu chờ quyền nêu nguồn thiếu và ai cấp được (ref từ tool bị từ chối, hoặc từ lần kiểm
        context của platform trong `last_outcome`); không có ref/port → câu chung."""
        missing = list(state.get("access_missing") or [])
        outcome = state.get("last_outcome") or {}
        if outcome.get("outcome_kind") == "human_request" and outcome.get("wait_reason") == "access":
            missing += [ref for ref in outcome.get("access_refs") or [] if ref not in missing]
        question = None
        if missing and access_question is not None:
            question = safely(lambda: access_question(missing), "access_question")
        return {"access_revision": state.get("access_revision", 0) + 1, "access_question": question or ACCESS_QUESTION}

    def await_access(state: AgentState) -> dict[str, Any]:
        revision = state["access_revision"]
        interrupt({"wait": WAIT_HUMAN, "wait_reason": "access",
                   "wait_id": f"{state['run_id']}:access:{revision}", "wait_revision": revision,
                   "question": state.get("access_question") or ACCESS_QUESTION})
        # Human chỉ yêu cầu retry; không trở thành grant hoặc tool payload.
        return {"access_pending": False, "access_missing": [], "access_question": None}

    # --- Delegate ---

    def await_children(state: AgentState) -> dict[str, Any]:
        delegations = state.get("waiting_delegations")
        wait: dict[str, Any] = {"wait": WAIT_CHILDREN}
        if delegations is None:
            outcome = DelegateOutcome.model_validate(state["last_outcome"])
            # Key lưu của lượt delegate này (D-1): key model đã dùng ở lượt trước trong run được platform đổi thành key
            # mới, để lượt mới luôn tạo assignment/run con mới và cha chỉ nhận kết quả của đúng lượt này.
            delegations = delegate_round(outcome, state.get("child_results", {}))
        else:
            # Spec 055 §5: chờ lại sau lượt trả lời — assignment đã ghi và dispatch (orchestrator không ghi lại); câu trả
            # lời của lượt đó đi kèm để orchestrator giao cho run con đang hỏi.
            wait["rewait"] = True
            if state.get("child_answer"):
                wait["child_answer"] = state["child_answer"]
        expected = {item["delegation_key"] for item in delegations}
        resumed = interrupt({**wait, "delegations": delegations})
        if isinstance(resumed, dict) and CHILD_QUESTION_KEY in resumed:
            # Một run con hỏi (`ask_parent`): lượt trả lời rồi chờ lại đúng các delegation này.
            return {"child_question": resumed[CHILD_QUESTION_KEY], "child_answer": None,
                    "waiting_delegations": delegations}
        if isinstance(resumed, dict) and GUIDANCE_WAKE_KEY in resumed:
            # Spec 066 §3: chỉ dẫn mới cho run đang chờ con → một lượt `guidance_waiting` rồi chờ lại đúng các delegation.
            return {"guidance_wake": int(resumed[GUIDANCE_WAKE_KEY] or 0), "child_question": None, "child_answer": None,
                    "waiting_delegations": delegations}
        results = {key: ChildResult.model_validate(value) for key, value in resumed.items()}
        if any(key != result.assignment_id for key, result in results.items()):
            raise ValueError("kết quả con phải keyed theo assignment_id")
        received = {result.delegation_key for result in results.values()}
        if not expected <= received:
            raise ValueError(f"thiếu kết quả cho delegation {sorted(expected - received)}")
        merged = dict(state.get("child_results", {}))
        merged.update({key: value.model_dump(mode="json") for key, value in results.items()})
        return {"child_results": merged, "waiting_delegations": None, "child_question": None, "child_answer": None}

    # --- Trao đổi con ↔ cha (Spec 055 §5) ---

    def prepare_ask_parent(state: AgentState) -> dict[str, Any]:
        outcome = AskParentOutcome.model_validate(state["last_outcome"])
        return {"parent_question_revision": state.get("parent_question_revision", 0) + 1,
                "parent_question": outcome.question.strip()}

    def await_parent(state: AgentState) -> dict[str, Any]:
        """Run con chờ agent cha trả lời (`waiting_parent`); không side effect trước interrupt. Câu trả lời (của cha, của
        requester qua cha, hoặc câu platform khi cha không trả lời được) vào history của run, là dữ liệu cho lượt sau."""
        revision = state["parent_question_revision"]
        answer = interrupt({"wait": WAIT_PARENT, "wait_id": f"{state['run_id']}:ask_parent:{revision}",
                            "wait_revision": revision, "question": state["parent_question"]})
        answer = answer if isinstance(answer, dict) else {}
        text = str(answer.get("text") or "")
        if answer.get("via") == "requester":
            text = platform_message("ask_parent.requester_answer", text=text)
        return {"history": [*state.get("history", []),
                            {"author_ref": state["agent_id"], "text": state["parent_question"]},
                            {"author_ref": answer.get("author_ref") or "parent", "text": text}]}

    def answer_problem(state: dict[str, Any], outcome: dict[str, Any]) -> str | None:
        """Lượt trả lời chỉ được `answer_child` cho đúng việc đang hỏi hoặc hỏi requester (không giao việc mới)."""
        question = state.get("child_question") or {}
        kind = outcome.get("outcome_kind")
        if kind == "answer_child" and outcome.get("assignment_id") == question.get("assignment_id"):
            return None
        if kind == "human_request" and outcome.get("wait_reason") == "input":
            return None
        return platform_message("ask_parent.answer_only", assignment=str(question.get("assignment_id") or ""))

    @partial(model_node, pausable=False)
    def answer_turn(state: AgentState) -> dict[str, Any]:
        """Lượt trả lời của run cha (tính vào ngân sách cây như mọi lượt model). Output sai được sửa một lần; vẫn sai hoặc
        hết ngân sách thì `deliver_answer` gửi câu platform để run con không treo."""
        question = state["child_question"]
        notice = platform_message("ask_parent.answer_turn", agent=display_name(question["agent_id"]),
                                  assignment=question["assignment_id"], question=question["question"])
        check = partial(answer_problem, state)
        update = step(state, _context(state, "answer_child", notice), finalize=False, check=check)
        outcome = update.get("last_outcome") or {}
        if _is_invalid_output(outcome):
            retried = {**state, **update}
            context = _context(retried, "answer_child", f"{notice}\n{_retry_notice(outcome)}")
            update = {**update, **step(retried, context, finalize=False, check=check)}  # type: ignore[arg-type]
        return update

    def route_after_answer(state: AgentState) -> str:
        outcome = state.get("last_outcome") or {}
        if outcome.get("outcome_kind") == "human_request" and outcome.get("wait_reason") == "input":
            return "prepare_input"  # câu trả lời của requester được chuyển cho run con (`relay_answer`)
        return "deliver_answer"

    def deliver_answer(state: AgentState) -> dict[str, Any]:
        question = state["child_question"]
        outcome = state.get("last_outcome") or {}
        if outcome.get("outcome_kind") == "answer_child" and outcome.get("assignment_id") == question["assignment_id"]:
            text, via = str(outcome["answer"]).strip(), "parent"
        else:
            text, via = platform_message("ask_parent.no_answer"), "platform"
        return {"child_answer": {**question, "text": text, "author_ref": state["agent_id"], "via": via},
                "child_question": None}

    def relay_answer(state: AgentState) -> dict[str, Any]:
        """Requester đã trả lời câu cha hỏi trong lượt trả lời: câu đó là câu trả lời cho run con."""
        question = state["child_question"]
        reply = state["history"][-1]
        return {"child_answer": {**question, "text": reply["text"], "author_ref": reply["author_ref"],
                                 "via": "requester"}, "child_question": None}

    # --- Chỉ dẫn mới khi đang chờ con (Spec 066 §3) ---

    def guidance_problem(state: dict[str, Any], outcome: dict[str, Any]) -> str | None:
        """Lượt chỉ dẫn chỉ được `task_message` (con trực tiếp đang chạy, trong trần mỗi run), `ask_requester` hoặc
        `keep_waiting`."""
        kind = outcome.get("outcome_kind")
        if kind == "keep_waiting":
            return None
        if kind == "human_request" and outcome.get("wait_reason") == "input" and not outcome.get("addressee"):
            return None
        if kind != "task_message":
            return platform_message("guidance.only")
        items = outcome.get("messages") or []
        sent = int(state.get("task_messages_sent", 0) or 0)
        if sent + len(items) > max_task_messages:
            return platform_message("task_message.limit", count=str(max_task_messages))
        if task_context is None:
            return platform_message("task_message.unavailable")
        for item in items:
            try:
                problem = task_context.message_problem(state["run_id"], str(item.get("assignment_id") or ""))
            except Exception:
                logger.warning("run %s: không kiểm được task_message", state["run_id"], exc_info=True)
                problem = platform_message("task_message.unavailable")
            if problem is not None:
                return problem
        return None

    def running_lines(state: dict[str, Any]) -> str:
        lines: list[str] = []
        if task_context is not None:
            try:
                lines = list(task_context.running_children(state["run_id"]))
            except Exception:
                logger.warning("run %s: không đọc được việc đang chạy", state["run_id"], exc_info=True)
        return "\n".join(f"- {line}" for line in lines) or platform_message("guidance.no_running")

    @partial(model_node, pausable=False)
    def guidance_turn(state: AgentState) -> dict[str, Any]:
        """Lượt `guidance_waiting` (tính vào ngân sách cây như mọi lượt model): chỉ dẫn mới đã vào history (đầu node),
        feedback là các việc đang chạy. Output sai/không dùng được sửa một lần; vẫn sai hoặc hết ngân sách → chờ tiếp."""
        notice = platform_message("guidance.turn", tasks=running_lines(state))
        check = partial(guidance_problem, state)
        update = step(state, _context(state, "guidance_waiting", notice), finalize=False, check=check)
        outcome = update.get("last_outcome") or {}
        if _is_invalid_output(outcome):
            retried = {**state, **update}
            context = _context(retried, "guidance_waiting", f"{notice}\n{_retry_notice(outcome)}")
            update = {**update, **step(retried, context, finalize=False, check=check)}  # type: ignore[arg-type]
        return update

    def route_after_guidance(state: AgentState) -> str:
        outcome = state.get("last_outcome") or {}
        if outcome.get("outcome_kind") == "task_message":
            return "send_task_messages"
        if outcome.get("outcome_kind") == "human_request" and outcome.get("wait_reason") == "input":
            return "prepare_input"  # câu trả lời của requester vào history; lượt chỉ dẫn chạy lại
        return "end_guidance"

    def send_task_messages(state: AgentState) -> dict[str, Any]:
        """Ghi từng chỉ dẫn cho run con (idempotent theo lượt + vị trí: node chạy lại không ghi hai lần) và một dòng vết
        "Nhắn @A02: …" cho mỗi tin; việc vừa kết thúc giữa chừng thì bỏ tin đó (dòng vết lỗi), run vẫn chờ tiếp."""
        outcome = TaskMessageOutcome.model_validate(state["last_outcome"])
        step_no = state.get("model_steps", 0)
        sent = 0
        for index, item in enumerate(outcome.messages):
            started = time.monotonic()
            target, status = item.assignment_id, "ok"
            try:
                if task_context is None:
                    raise RuntimeError("task_context không có")
                result = task_context.send(state["run_id"], item.assignment_id, item.text.strip(),
                                           key=f"{state['run_id']}:task_message:{step_no}:{index}")
                target = display_name(str(result.get("target_agent_id") or item.assignment_id))
                sent += 1
            except Exception as exc:
                _reraise_control_flow(exc)
                logger.warning("run %s: không gửi được task_message tới %s", state["run_id"], item.assignment_id,
                               exc_info=True)
                status = "error"
            if activity is None:
                continue
            first = item.text.strip().splitlines()[0] if item.text.strip() else ""
            label = platform_message("trace.task_message", agent=target,
                                     text=first if len(first) <= TASK_MESSAGE_PREVIEW_CHARS
                                     else first[: TASK_MESSAGE_PREVIEW_CHARS - 1].rstrip() + "…")
            base = {"run_id": state["run_id"], "agent_id": state["agent_id"], "step_no": step_no,
                    "tool_id": TASK_MESSAGE_TOOL_ID, **({"call_index": index} if index else {})}
            preview = json.dumps({"assignment_id": item.assignment_id}, ensure_ascii=False)
            safely(lambda: activity.tool_started(**base, args_preview=preview, activity_label=label), "tool_started")
            safely(lambda: activity.tool_finished(**base, status=status, quality_flag=None, business_status=None,
                                                  result_chars=None, duration_ms=_elapsed_ms(started)),
                   "tool_finished")
        return {"task_messages_sent": int(state.get("task_messages_sent", 0) or 0) + sent, "guidance_wake": None}

    def end_guidance(state: AgentState) -> dict[str, Any]:
        return {"guidance_wake": None}

    def await_investigate(state: AgentState) -> dict[str, Any]:
        """Cổng "có điều tra không?" trước lần delegate đầu tiên của run gốc (Spec 009 §6).

        Dùng wait `input` + reply hiện có; không side effect trước interrupt. Assignment chưa được
        ghi: `last_outcome` delegate giữ nguyên để dispatch sau khi requester đồng ý.
        """
        question = platform_message("investigate.confirm")
        reply = interrupt({"wait": WAIT_HUMAN, "wait_reason": "input",
                           "wait_id": f"{state['run_id']}:investigate", "wait_revision": 1, "question": question})
        return {"investigate_confirmed": confirms_investigation(str(reply.get("text", ""))),
                "history": [*state.get("history", []),
                            {"author_ref": state["agent_id"], "text": question},
                            {"author_ref": reply["actor_id"], "text": reply["text"]}]}

    def close_not_investigated(state: AgentState) -> dict[str, Any]:
        return {"status": "succeeded", "result": {"summary": platform_message("investigate.declined"),
                                                  "investigation": "declined"}}

    # --- Evidence ---

    def repair_notice(state: AgentState) -> str:
        # R-04: sửa report cuối thì nguồn history cũng cite được; sửa đề xuất effect thì chỉ nguồn trong cây run.
        final = (state.get("last_outcome") or {}).get("outcome_kind") == "final"
        known = sorted(citable_source_ids(state) if final else known_source_ids(state))
        if not known:
            sources = platform_message("evidence.repair_no_sources")
        else:
            sources = platform_message("evidence.repair_sources", ids=", ".join(known[:MAX_REPAIR_SOURCE_IDS]))
            if len(known) > MAX_REPAIR_SOURCE_IDS:
                sources += " " + platform_message("evidence.repair_sources_more",
                                                  count=str(len(known) - MAX_REPAIR_SOURCE_IDS))
        return "\n".join([platform_message("evidence.repair", violations=state["repair_feedback"]), sources])

    def normalized(state: AgentState, claims):
        """Bí danh citation (`evidence_id`, `<source_id>:<n>`) → source_id thật trước khi kiểm (AB-05)."""
        if claims is None:
            return None
        return normalize_claims(claims, citable_source_ids(state), citation_aliases(_all_results(state)))

    def repair_or_fail(state: AgentState, violations: list[str], code: str = "unsupported_claim") -> dict[str, Any]:
        """Lượt sửa còn thì trả vi phạm cho model sửa; hết lượt sửa thì kết thúc mềm (AB-14: lượt cuối không tool, claim
        không nguồn bị bỏ kèm hạn chế) thay vì run `failed` không có gì cho người dùng. `code` ghi vào log."""
        message = "; ".join(violations)
        used = state.get("evidence_repairs", 0)
        if used < MAX_EVIDENCE_REPAIRS:
            return {"repair_feedback": message, "evidence_repairs": used + 1}
        logger.warning("run %s: output vẫn vi phạm (%s) sau lượt sửa; chuyển lượt cuối", state["run_id"], code)
        return _finish_softly(platform_message("evidence.unresolved_finish", violations=message))

    def close_evidence_missing(messages: list[str], report: Report | None = None) -> dict[str, Any]:
        """Đóng run, không tạo proposal: báo lại requester thay vì đưa claim thiếu evidence đi duyệt."""
        base = report or Report()
        closed = base.model_copy(update={"limitations": list(dict.fromkeys([*base.limitations, *messages]))})
        closed_json = closed.model_dump(mode="json")
        return {
            "status": "succeeded",
            "proposal": None,
            "report": closed_json,
            "repair_feedback": None,
            "result": {"effect": "not_applied", "reason": "evidence_missing", "summary": "; ".join(messages),
                       "report": closed_json},
        }

    def apply_rules(state: AgentState, payload, report):
        """Evidence rule engine: trả (payload, report, None) hoặc (None, None, update)."""
        outcome = evaluate_rules(
            evidence_rules,
            observations=_unique([*payload.observations, *(report.observations if report else [])]),
            hypotheses=_unique([*payload.hypotheses, *(report.hypotheses if report else [])]),
            returned=returned_sources(_all_results(state)),
        )
        if outcome.blocked:
            used = state.get("evidence_repairs", 0)
            if used < MAX_EVIDENCE_REPAIRS:
                return None, None, {"repair_feedback": "; ".join(outcome.blocked), "evidence_repairs": used + 1}
            return None, None, close_evidence_missing(outcome.blocked, report)
        if outcome.limitations:
            payload = payload.model_copy(update={
                "limitations": list(dict.fromkeys([*payload.limitations, *outcome.limitations]))})
            report = (report or Report()).model_copy(update={
                "limitations": list(dict.fromkeys([*(report.limitations if report else []), *outcome.limitations]))})
        return payload, report, None

    def final_rules(state: AgentState, report: Report, *,
                    allow_repair: bool = True) -> tuple[Report, dict[str, Any] | None]:
        """Evidence rule cho report cuối/routine alert của run gốc.

        Không có bước duyệt để chặn: claim vi phạm rule `block` được trả model sửa một lần; còn vi
        phạm thì hạ thành limitation (message của rule) để người đọc thấy claim chưa được xác minh.
        `allow_repair=False` (lượt cuối, Spec 036): hạ thành limitation ngay.
        """
        kwargs = {"observations": report.observations, "hypotheses": report.hypotheses,
                  "returned": returned_sources(_all_results(state))}
        outcome = evaluate_rules(evidence_rules, **kwargs)
        if outcome.blocked and allow_repair:
            used = state.get("evidence_repairs", 0)
            if used < MAX_EVIDENCE_REPAIRS:
                return report, {"repair_feedback": "; ".join(outcome.blocked), "evidence_repairs": used + 1}
        degraded = evaluate_rules(evidence_rules, degrade_block=True, **kwargs)
        if degraded.limitations:
            report = report.model_copy(update={
                "limitations": list(dict.fromkeys([*report.limitations, *degraded.limitations]))})
        return report, None

    # --- Effect ---

    def record_proposal(state: AgentState) -> dict[str, Any]:
        outcome = HumanRequestOutcome.model_validate(state["last_outcome"])
        if outcome.wait_reason != "approval" or outcome.proposal is None:
            return _failed("wait_reason_not_supported", f"harness chưa hỗ trợ wait_reason={outcome.wait_reason}")
        known = known_source_ids(state)
        payload = normalized(state, outcome.proposal.payload)
        report = normalized(state, outcome.report)
        outcome = outcome.model_copy(update={"proposal": outcome.proposal.model_copy(update={"payload": payload})})
        violations = find_evidence_violations(observations=payload.observations, hypotheses=payload.hypotheses,
                                              source_refs=payload.source_refs, known_source_ids=known)
        if report is not None:
            violations += report_violations(report, known)
        if violations:
            return repair_or_fail(state, violations)
        payload, report, stop = apply_rules(state, payload, report)
        if stop is not None:
            return stop
        # Catalog effect + routing theo role (Spec 009 §4, §5): kiểm ở server, không tin model.
        view = effect_catalog.view(state["run_id"], state["agent_id"]) if effect_catalog is not None else None
        check = check_effect_proposal(outcome.proposal, view, state.get("history", []))
        if check.kind == "repair":
            return repair_or_fail(state, [check.message], code="invalid_effect_proposal")
        if check.kind == "ask":
            # Không chọn được người nhận hợp lệ: hỏi requester bằng wait input, không đoán.
            question = HumanRequestOutcome(wait_reason="input", question=check.message)
            return {"last_outcome": question.model_dump(mode="json"), "repair_feedback": None}
        previous = state.get("proposal")
        proposal = Proposal(
            proposal_id=proposal_id_for(state["run_id"]),
            run_id=state["run_id"],
            revision=(previous["revision"] + 1) if previous else 1,
            action=outcome.proposal.action,
            # Effect tool (Spec 022): tool đích do harness đặt, không lấy recipient_ref của model.
            recipient_ref=check.recipient_ref or outcome.proposal.recipient_ref,
            candidates=list(check.candidates),
            payload=payload,
        )
        report = report.model_dump(mode="json") if report else state.get("report")
        return {"proposal": proposal.model_dump(mode="json"), "report": report, "decision": None,
                "evidence_repairs": 0}

    def await_decision(state: AgentState) -> dict[str, Any]:
        resumed = interrupt({"wait": WAIT_HUMAN, "wait_reason": "approval", "proposal": state["proposal"]})
        decision = DecisionInput.model_validate(resumed)
        update: dict[str, Any] = {"decision": decision.model_dump(mode="json")}
        if decision.effect_payload is not None:
            # Spec 167 §6: người duyệt sửa chữ rồi duyệt — effect chạy bản sửa (gate binding so digest của bản này).
            update["proposal"] = {**state["proposal"], "payload": decision.effect_payload.model_dump(mode="json")}
        return update

    def apply_effect(state: AgentState) -> dict[str, Any]:
        if effect is None:
            return _failed("effect_not_available", "graph không có EffectPort")
        proposal = Proposal.model_validate(state["proposal"])
        request = EffectRequest(
            effect_key=effect_key_for(proposal), effect_type=proposal.action, proposal_id=proposal.proposal_id,
            proposal_revision=proposal.revision, run_id=state["run_id"], source_task_id=state.get("task_id"),
            recipient_ref=proposal.recipient_ref, payload=proposal.payload,
        )
        raw_receipt = effect.apply(request)
        # Receipt không đọc được, không khớp request hoặc chưa ở trạng thái xác định: không coi là
        # thành công và không tự gọi lại effect; kết quả thật cần đối soát (Spec 017 mục 2).
        try:
            receipt = EffectReceipt.model_validate(
                raw_receipt.model_dump(mode="python") if isinstance(raw_receipt, EffectReceipt) else raw_receipt)
        except Exception:
            return _failed(EFFECT_OUTCOME_UNCONFIRMED, "Effect trả receipt không hợp lệ; cần đối soát, không tự thử lại.")
        if receipt.effect_key != request.effect_key:
            return _failed(EFFECT_OUTCOME_UNCONFIRMED, "Effect receipt không khớp request; cần đối soát, không tự thử lại.")
        update: dict[str, Any] = {"receipt": receipt.model_dump(mode="json", exclude={"tool_result"})}
        if receipt.tool_result is not None and receipt.status in {"succeeded", "failed"}:
            # Effect tool (Spec 022 §2): kết quả tool (ok hoặc lỗi có cấu trúc do server trả) vào context để agent
            # làm tiếp; tool đã chạy đúng một lần, không gọi lại.
            result = receipt.tool_result.model_dump(mode="json")
            update = update | {"tool_results": [*state.get("tool_results", []), result], "access_pending": False}
            return note_new_results(state, update, step=state.get("model_steps", 0), tool=receipt.tool_result.tool_id)
        if receipt.status != "succeeded":
            if receipt.status == "waiting_access":
                return update | {"access_retry": "effect"}
            if receipt.status == "failed":
                return update | _failed(receipt.failure_code or "effect_not_succeeded",
                                        f"effect status={receipt.status}")
            return update | _failed(EFFECT_OUTCOME_UNCONFIRMED,
                                    f"Kết quả effect chưa được xác minh (status={receipt.status}); "
                                    "cần đối soát, không tự thử lại.")
        return update | {"status": "succeeded", "result": {
            "effect": "applied", "proposal_revision": proposal.revision, "effect_key": receipt.effect_key,
            "task_ref": receipt.task_ref,
        }}

    def close_rejected(state: AgentState) -> dict[str, Any]:
        return {"status": "succeeded", "result": {"effect": "not_applied", "reason": "rejected",
                                                  "proposal_revision": state["proposal"]["revision"]}}

    # --- Duyệt một bước do agent xin hoặc luật Template (Phase H) ---

    def prepare_step_approval(state: AgentState) -> dict[str, Any]:
        outcome = StepApprovalOutcome.model_validate(state["last_outcome"])
        corpora: list[str] = []
        if (retrieval_approvals is not None and isinstance(outcome.action, ToolRequestOutcome)
                and outcome.action.tool in KNOWLEDGE_TOOL_IDS):
            # Bước xin duyệt có truy xuất corpus cần duyệt: ghi rõ corpus để người duyệt thấy;
            # duyệt bước này cũng là duyệt truy xuất các corpus đó trong run.
            corpora = [corpus for corpus in retrieval_approvals.approval_targets(
                outcome.action.knowledge_query, scope_ref=state["scope_ref"])
                if corpus not in state.get("approved_corpora", [])]
        return build_step_proposal(
            state, description=outcome.description, reason=outcome.reason, origin="agent_request",
            action=outcome.action.model_dump(mode="json") if outcome.action else None, corpus_refs=corpora)

    def await_step_decision(state: AgentState) -> dict[str, Any]:
        resumed = interrupt(step_wait(state["step_proposal"]))
        return {"step_decision": DecisionInput.model_validate(resumed).model_dump(mode="json"), "step_pending": False}

    def apply_step(state: AgentState) -> dict[str, Any]:
        """Được duyệt: chạy đúng hành động trong proposal, không gọi lại model.

        Corpus trong proposal được duyệt cho run. Người duyệt bước là requester (initiator của run):
        duyệt một bước giao việc (`delegate`) cũng là xác nhận của cổng "có điều tra không?" nên
        cổng không hỏi lại (Project Lead chốt 25/09/2026).
        """
        payload = state["step_proposal"]["payload"]
        update: dict[str, Any] = {
            "last_outcome": payload["action"],
            "approved_corpora": sorted({*state.get("approved_corpora", []), *payload.get("corpus_refs", [])}),
        }
        if payload["action"].get("outcome_kind") == "delegate":
            update["investigate_confirmed"] = True
        if payload.get("computer"):
            update["computer_approval"] = payload["computer"]
        return update

    def note_step_decision(state: AgentState) -> dict[str, Any]:
        """Duyệt bước chỉ mô tả bằng lời, hoặc từ chối/yêu cầu sửa: lượt model kế tiếp nhận quyết định."""
        proposal, decision = _decided_step(state)
        rejected = _rejected_update(state) if decision["choice"] != "approve" else {}
        approval = (proposal.get("payload") or {}).get("computer")
        if approval and computer is not None and decision["choice"] != "approve":
            # Spec 172 §3: từ chối / yêu cầu sửa / Bỏ qua (giao bước) → hành động không chạy, dòng trace thành `denied`.
            computer.decline(approval, run_id=state["run_id"], scope_ref=state["scope_ref"],
                             reason=decision["choice"])
        return {**rejected, "step_feedback": decision_feedback(proposal, decision), "computer_approval": None}

    # --- Kế hoạch (Spec 042, plan & execute) ---

    def superseded(plan: PlanState) -> list[PlanVersion]:
        """Spec 062 (D22): bản đã áp dụng bị bản mới thay vẫn giữ (cũ trước mới sau) — mỗi bản một mục trong dòng thời
        gian, bản sửa thêm vào chứ không ghi đè bản cũ."""
        return [*plan.history, plan.approved] if plan.approved is not None else list(plan.history)

    def plan_notice(state: AgentState, notice: str, code: str) -> dict[str, Any]:
        """Trả thông báo cho lượt model kế tiếp (outcome bị chặn không được làm); quá `MAX_PLAN_NOTICES` lần → run
        dừng với `code`."""
        used = state.get("plan_notices", 0) + 1
        if used > MAX_PLAN_NOTICES:
            return _failed(code, platform_message("plan.blocked_limit", count=str(MAX_PLAN_NOTICES), notice=notice))
        return {"plan_feedback": notice, "plan_notices": used}

    def plan_time(state: AgentState) -> datetime:
        """Giờ database (cùng đồng hồ với tin tiến độ, dòng vết), không sớm hơn câu tiến độ của lượt gọi `plan_update`
        (F6: câu lý do đứng trước thẻ kế hoạch dù đồng hồ database bị chỉnh lùi); không có port / lỗi → giờ máy."""
        if plan_store is not None:
            try:
                return plan_store.now(state["run_id"], state.get("model_steps", 0))
            except Exception as exc:  # noqa: BLE001 — giờ chỉ để xếp mục hiển thị
                _reraise_control_flow(exc)
                logger.warning("không đọc được giờ database cho kế hoạch", exc_info=True)
        return datetime.now(timezone.utc)

    def plan_applied(state: AgentState, plan: PlanState) -> dict[str, Any]:
        """Bản vừa áp dụng: lưu ngay (F5 — thẻ kế hoạch hiện liền, không đợi hết đoạn graph); lỗi chỉ log."""
        dumped = plan.model_dump(mode="json")
        if plan_store is not None:
            try:
                plan_store.applied(state["run_id"], dumped)
            except Exception as exc:  # noqa: BLE001 — orchestrator lưu lại sau đoạn graph
                _reraise_control_flow(exc)
                logger.warning("không lưu ngay được kế hoạch của run %s", state["run_id"], exc_info=True)
        return dumped

    def record_plan(state: AgentState) -> dict[str, Any]:
        """Agent đề xuất kế hoạch: kiểm agent nhận của từng bước, tạo revision mới của proposal `<run>:plan`.

        Đã có kế hoạch được duyệt: bản mới là bản sửa đổi; chỉ đổi câu chữ (không thêm/bỏ bước, không đổi thứ tự hay
        agent) thì áp dụng ngay, không chờ duyệt; còn lại phải duyệt lại. Bản áp dụng ngay được lưu ngay qua `plan_store`
        (idempotent); bản chờ duyệt không có side effect (proposal được ghi ở orchestrator khi run dừng ở
        `await_plan_decision`).
        """
        outcome = PlanProposalOutcome.model_validate(state["last_outcome"])
        if planning is None:
            return plan_notice(state, platform_message("plan.not_enabled"), "plan_not_enabled")
        allowed = planning.allowed(state["agent_id"])
        content, errors = validate_plan(outcome, agent_id=state["agent_id"], allowed=allowed)
        if errors:
            return plan_notice(state, platform_message("plan.invalid", errors="; ".join(errors)), "plan_invalid")
        plan = load_plan(state) or PlanState(plan_id=plan_id_for(state["run_id"]), status="proposed")
        revision = plan.last_revision + 1
        diff = plan_diff(plan.approved, content) if plan.approved is not None else None
        created = plan_time(state)  # Spec 062 (D22): mục của bản trong dòng thời gian đứng tại lúc gọi tool
        if plan_auto_applies(state):
            # Spec 054 §2: chế độ duyệt Tự động — kế hoạch (kể cả bản sửa đổi đổi bước/agent) áp dụng ngay, không
            # proposal/wait; luật gắn bước và trạng thái bước của Spec 042 giữ nguyên. Audit `plan.auto_applied` và event
            # `run.plan_updated` ghi ở `PgPlanStore` khi lưu kế hoạch (ngay tại đây qua `plan_store`, F5).
            version = with_removed(PlanVersion(**content.model_dump(), revision=revision, approval="auto", diff=diff,
                                               created_at=created), plan.approved)
            updated = plan.model_copy(update={"approved": version, "pending": None, "status": "approved",
                                              "last_revision": revision, "rejections": 0,
                                              "history": superseded(plan)})
            return {"plan": plan_applied(state, updated), "plan_notices": 0, "investigate_confirmed": True,
                    "plan_feedback": platform_message("plan.auto_applied", revision=str(revision))}
        if plan.approved is not None and not diff.structural:
            version = with_removed(PlanVersion(**content.model_dump(), revision=revision, approval="not_required",
                                               diff=diff, created_at=created), plan.approved)
            updated = plan.model_copy(update={"approved": version, "pending": None, "status": "approved",
                                              "last_revision": revision, "history": superseded(plan)})
            return {"plan": plan_applied(state, updated), "plan_notices": 0,
                    "plan_feedback": platform_message("plan.updated", revision=str(revision))}
        version = PlanVersion(**content.model_dump(), revision=revision, diff=diff, created_at=created)
        # revision_of (AB-20): bản sửa đổi của kế hoạch đã duyệt → bản đã duyệt; bản lập lại sau khi người duyệt yêu cầu
        # sửa bản đang chờ (chưa có bản duyệt) → bản vừa bị yêu cầu sửa.
        if plan.approved is not None:
            revision_of = plan.approved.revision
        elif plan.status == "revising" and plan.last_revision:
            revision_of = plan.last_revision
        else:
            revision_of = None
        proposal = build_plan_proposal(state, version, allowed, revision_of=revision_of, name=display_name)
        updated = plan.model_copy(update={"pending": version, "status": "proposed", "last_revision": revision})
        return {"plan": updated.model_dump(mode="json"), "plan_proposal": proposal, "plan_decision": None,
                "plan_notices": 0}

    def await_plan_decision(state: AgentState) -> dict[str, Any]:
        proposal = state["plan_proposal"]
        plan = load_plan(state)
        question = plan_question(plan.pending, state["agent_id"], revision_of=proposal["payload"].get("revision_of"),
                                 of_approved=plan.approved is not None, name=display_name)
        resumed = interrupt(plan_wait(proposal, question))
        return {"plan_decision": DecisionInput.model_validate(resumed).model_dump(mode="json")}

    def _with_comment(text: str, decision: DecisionInput) -> str:
        if decision.comment:
            return text + "\n" + platform_message("plan.comment", comment=decision.comment)
        return text

    def approve_plan(state: AgentState) -> dict[str, Any]:
        """Kế hoạch được duyệt (bản agent đề xuất, hoặc bản người duyệt sửa: bản sửa là bản được duyệt). Người duyệt là
        requester nên duyệt kế hoạch cũng là xác nhận của cổng "có điều tra không?" (như duyệt bước giao việc)."""
        plan = load_plan(state)
        decision = DecisionInput.model_validate(state["plan_decision"])
        version = plan.pending
        if decision.plan is not None:
            # Run pin snapshot nên `planning` còn nguyên khi chờ duyệt; thiếu (không xảy ra) thì theo agent của phiếu.
            allowed = (planning.allowed(state["agent_id"]) if planning is not None
                       else list(state["plan_proposal"]["payload"].get("allowed_agents", [])))
            content, errors = validate_plan(decision.plan, agent_id=state["agent_id"], allowed=allowed)
            if errors:
                return _failed("plan_edit_invalid", platform_message("plan.edit_invalid", errors="; ".join(errors)))
            diff = plan_diff(plan.approved, content) if plan.approved is not None else None
            version = PlanVersion(**content.model_dump(), revision=version.revision, edited=True, diff=diff,
                                  created_at=version.created_at)
        version = with_removed(version.model_copy(update={"approval": "human"}), plan.approved)
        updated = plan.model_copy(update={"approved": version, "pending": None, "status": "approved", "rejections": 0,
                                          "history": superseded(plan)})
        key = "plan.approved_edited" if version.edited else "plan.approved"
        return {"plan": updated.model_dump(mode="json"), "investigate_confirmed": True,
                "plan_feedback": _with_comment(platform_message(key, revision=str(version.revision)), decision)}

    def rework_plan(state: AgentState) -> dict[str, Any]:
        """Người duyệt yêu cầu lập lại (từ chối kèm lý do): agent soạn bản mới; quá `max_revisions` lần thì giữ kế hoạch
        đã duyệt (nếu có) hoặc dừng yêu cầu."""
        plan = load_plan(state)
        decision = DecisionInput.model_validate(state["plan_decision"])
        rejections = plan.rejections + 1
        limit = planning.max_revisions if planning is not None else PLAN_MAX_REVISIONS
        if rejections > limit:
            if plan.approved is not None:
                kept = plan.model_copy(update={"pending": None, "status": "approved", "rejections": rejections})
                return {"plan": kept.model_dump(mode="json"), "plan_feedback": platform_message(
                    "plan.revision_limit_keep", revision=str(plan.approved.revision))}
            stopped = plan.model_copy(update={"pending": None, "status": "not_approved", "rejections": rejections})
            return {"plan": stopped.model_dump(mode="json"), "status": "succeeded", "result": {
                "summary": platform_message("plan.not_approved", count=str(limit)), "plan": "not_approved"}}
        revising = plan.model_copy(update={"pending": None, "status": "revising", "rejections": rejections})
        notice = platform_message("plan.revise", left=str(limit - rejections))
        return {"plan": revising.model_dump(mode="json"), "plan_feedback": _with_comment(notice, decision)}

    def reject_plan(state: AgentState) -> dict[str, Any]:
        """Người duyệt từ chối (không yêu cầu lập lại): kế hoạch đầu → yêu cầu dừng, không có việc nào được giao; bản sửa
        đổi giữa chừng → giữ kế hoạch đã duyệt."""
        plan = load_plan(state)
        decision = DecisionInput.model_validate(state["plan_decision"])
        if plan.approved is not None:
            kept = plan.model_copy(update={"pending": None, "status": "approved"})
            return {"plan": kept.model_dump(mode="json"), "plan_feedback": _with_comment(platform_message(
                "plan.revision_rejected", revision=str(plan.approved.revision)), decision)}
        rejected = plan.model_copy(update={"pending": None, "status": "rejected"})
        return {"plan": rejected.model_dump(mode="json"), "status": "succeeded",
                "result": {"summary": platform_message("plan.rejected"), "plan": "rejected"}}

    def link_plan(state: AgentState) -> dict[str, Any]:
        """Việc giao khi đã có kế hoạch được áp dụng: gắn `plan_step_id` khi khớp một bước và ghi lần giao của bước đó
        (key lưu tính như `await_children`, nên giao lại sau lỗi là lần mới của cùng bước). Việc không khớp bước nào vẫn
        chạy với `plan_step_id` None (Spec 062 sửa đổi 10/10/2026: không có cổng, không có thẻ bước)."""
        plan = load_plan(state)
        outcome = DelegateOutcome.model_validate(state["last_outcome"])
        linked, _ = link_delegations(plan.approved, [item.model_dump(mode="json") for item in outcome.assignments],
                                     plan.attempts)
        relinked = DelegateOutcome.model_validate({"assignments": linked})
        keys = delegate_round(relinked, state.get("child_results", {}))
        attempts = [*plan.attempts, *(PlanAttempt(step_id=item["plan_step_id"], delegation_key=item["delegation_key"],
                                                  target_agent_id=item["target_agent_id"]) for item in keys
                                      if item.get("plan_step_id"))]
        return {"last_outcome": relinked.model_dump(mode="json"), "plan_notices": 0,
                "plan": plan.model_copy(update={"attempts": attempts}).model_dump(mode="json")}

    # --- Tin thuộc việc đang chạy của requester (Spec 062 §5) ---

    def join_running_task(state: AgentState) -> dict[str, Any]:
        """Chuyển tin mở request vào việc #n (trả lời hoặc điều hướng, dưới danh tính requester) rồi kết thúc run: kết
        quả chỉ có dòng "→ Đã gửi vào #n …" (`joined_task`), không câu trả lời riêng. Việc vừa kết thúc/đổi trạng thái →
        lượt model kế tiếp làm như việc mới."""
        number = JoinTaskOutcome.model_validate(state["last_outcome"]).task_number
        try:
            joined = task_join.join(state["run_id"], number)
        except Exception:
            logger.warning("run %s: task_join #%s không thực hiện được", state["run_id"], number, exc_info=True)
            return {"step_feedback": platform_message("join.failed", number=str(number))}
        summary = platform_message("join.sent", number=str(joined["number"]), title=str(joined.get("title") or ""))
        return {"status": "succeeded", "result": {"summary": summary.strip(), "joined_task": joined}}

    # --- Tranh luận có điều phối (Spec 019) ---

    def _debate(state: AgentState) -> DebateState:
        return DebateState.model_validate(state["debate"])

    def _round_results(state: AgentState, round_number: int) -> dict[str, ChildResult]:
        results: dict[str, ChildResult] = {}
        for result in _child_results(state).values():
            parsed = parse_round_key(result.delegation_key)
            if parsed is not None and parsed[0] == round_number:
                results[parsed[1]] = result
        return results

    def start_debate(state: AgentState) -> dict[str, Any]:
        """Moderator mở tranh luận: chỉ câu hỏi lấy từ model; cấu hình lấy từ Template (snapshot đã pin)."""
        outcome = OpenDebateOutcome.model_validate(state["last_outcome"])
        if debate is None:
            return _failed("debate_not_enabled", platform_message("debate.not_enabled"))
        if state.get("debate"):
            return _failed("debate_already_opened", platform_message("debate.already_opened"))
        return {"debate": DebateState(question=outcome.question.strip(), config=debate).model_dump(mode="json")}

    def prepare_debate_round(state: AgentState) -> dict[str, Any]:
        """Dựng delegation của vòng kế tiếp (tất định, không gọi model). Vòng n > 1 mang lập luận + citation
        của vòng n−1; nội dung nguồn chỉ kèm khi participant đọc được nguồn (D2)."""
        current = _debate(state)
        number = current.rounds_completed + 1
        previous = _round_results(state, number - 1) if number > 1 else {}
        delegations = round_delegations(current, number, previous, state["run_id"], debate_access)
        reopened = current.model_copy(update={"status": "running", "end_reason": None, "summary": None})
        return {"debate": reopened.model_dump(mode="json"),
                "debate_pending": [item.model_dump(mode="json") for item in delegations]}

    def await_debate_round(state: AgentState) -> dict[str, Any]:
        """Chờ mọi participant của vòng (child run song song, cơ chế delegate bền của Spec 015)."""
        delegations = state["debate_pending"]
        current = _debate(state)
        number = current.rounds_completed + 1
        resumed = interrupt({"wait": WAIT_CHILDREN, "delegations": delegations, "debate_round": number})
        results = {key: ChildResult.model_validate(value) for key, value in resumed.items()}
        if any(key != result.assignment_id for key, result in results.items()):
            raise ValueError("kết quả con phải keyed theo assignment_id")
        expected = {item["delegation_key"] for item in delegations}
        by_key = {result.delegation_key: result for result in results.values() if result.delegation_key in expected}
        if set(by_key) != expected:
            raise ValueError(f"thiếu kết quả cho vòng tranh luận {sorted(expected - set(by_key))}")
        merged = dict(state.get("child_results", {}))
        merged.update({key: value.model_dump(mode="json") for key, value in results.items()})
        arguments = [argument_from_result(item["target_agent_id"], by_key[item["delegation_key"]])
                     for item in delegations]
        end_reason = None
        # Spec 036: bên tranh luận hết ngân sách cây giờ trả kết quả một phần thay vì failed; vẫn dừng tranh luận.
        tree_spent = any(result.partial is not None and result.partial.budget in _TREE_KINDS
                         for result in by_key.values())
        if tree_spent or any(argument.failure_code == TREE_BUDGET_EXCEEDED for argument in arguments):
            end_reason = "tree_budget"
        elif all(argument.status == "failed" for argument in arguments):
            end_reason = "participants_failed"
        elif number >= current.config.max_rounds:
            end_reason = "max_rounds"
        updated = current.model_copy(update={
            "rounds": [*current.rounds, DebateRound(round=number, arguments=arguments)], "end_reason": end_reason})
        return {"child_results": merged, "debate": updated.model_dump(mode="json"), "debate_pending": None}

    @partial(model_node, pausable=False)
    def assess_debate(state: AgentState) -> dict[str, Any]:
        """Moderator đánh giá đồng thuận sau vòng (`stop: consensus_or_max_rounds`)."""
        update = step(state, _context(state, "debate_assess"), finalize=False)
        outcome = update["last_outcome"]
        current = _debate(state)
        number = current.rounds_completed
        changes: dict[str, Any] = {}
        if outcome["outcome_kind"] == "failure" and outcome["code"] in {TREE_BUDGET_EXCEEDED, LOOP_BUDGET_EXCEEDED}:
            changes["end_reason"] = "tree_budget" if outcome["code"] == TREE_BUDGET_EXCEEDED else "run_budget"
        elif outcome["outcome_kind"] == "debate_assessment":
            assessment = DebateAssessmentOutcome.model_validate(outcome)
            changes["assessments"] = [*current.assessments, DebateAssessment(
                round=number, consensus=assessment.consensus, agreed_points=assessment.agreed_points,
                open_points=assessment.open_points)]
            if assessment.consensus:
                changes["end_reason"] = "consensus"
        else:
            changes["assessments"] = [*current.assessments, DebateAssessment(
                round=number, consensus=False, note=platform_message("debate.assessment_invalid"))]
        return {**update, "debate": current.model_copy(update=changes).model_dump(mode="json")}

    @partial(model_node, pausable=False)
    def summarize_debate(state: AgentState) -> dict[str, Any]:
        """Bản tổng hợp khi tranh luận kết thúc. Hết budget → platform tự dựng từ phần đã có (không gọi model)."""
        current = _debate(state)
        update: dict[str, Any] = {}
        if current.end_reason in {"tree_budget", "run_budget", "participants_failed"}:
            summary = platform_summary(current, limitation_for(current))
        else:
            update = step(state, _context(state, "debate_summarize"), finalize=False)
            outcome = update["last_outcome"]
            if outcome["outcome_kind"] == "debate_summary":
                drafted = DebateSummaryOutcome.model_validate(outcome)
                summary = filter_summary_sources(DebateSummary(
                    agreed_points=drafted.agreed_points, disputed_points=drafted.disputed_points,
                    recommendation=drafted.recommendation,
                    conclusion=drafted.conclusion if current.config.judge == "moderator" else None,
                    limitations=drafted.limitations), known_source_ids(state))
            elif outcome["outcome_kind"] == "failure" and outcome["code"] in {TREE_BUDGET_EXCEEDED, LOOP_BUDGET_EXCEEDED}:
                current = current.model_copy(update={
                    "end_reason": "tree_budget" if outcome["code"] == TREE_BUDGET_EXCEEDED else "run_budget"})
                summary = platform_summary(current, limitation_for(current))
            else:
                summary = platform_summary(current, platform_message("debate.limit.no_summary"))
        stopped = current.end_reason in {"tree_budget", "run_budget"}
        status = "awaiting_judgment" if current.config.judge == "requester" and not stopped else "concluded"
        concluded = current.model_copy(update={"summary": summary, "status": status})
        return {**update, "debate": concluded.model_dump(mode="json")}

    def close_debate(state: AgentState) -> dict[str, Any]:
        """Hết budget giữa tranh luận: kết thúc run với tổng hợp có ghi hạn chế, không treo (Spec 019 §2)."""
        current = _debate(state)
        result: dict[str, Any] = {"summary": render_summary(current), "report": None, "source_refs": [],
                                  "debate": {"end_reason": current.end_reason}}
        # Spec 036: tranh luận dừng vì hết ngân sách là kết quả một phần (lý do lấy từ lượt bị chặn nếu có).
        stopped = state.get("partial") or budget_partial(
            "tree_steps" if current.end_reason == "tree_budget" else "run_steps").model_dump(mode="json")
        result["partial"] = {**stopped, "finished_by": "platform"}
        if not state.get("is_root"):
            known = known_source_ids(state)
            cited = [citation.source_id for argument in (current.rounds[-1].arguments if current.rounds else [])
                     for citation in argument.citations]
            result["citations"] = [item for item in dict.fromkeys(cited) if item in known]
        return {"status": "succeeded", "report": None, "result": result}

    def prepare_judgment(state: AgentState) -> dict[str, Any]:
        revision = state.get("judgment_revision", 0) + 1
        return {"judgment_revision": revision, "judgment_notice": None,
                "input_question": judge_question(_debate(state), state.get("judgment_notice"))}

    def await_judgment(state: AgentState) -> dict[str, Any]:
        """Requester phân xử (`judge: requester`): chọn một bên, kết luận khác hoặc thêm một vòng.

        Câu trả lời là dữ liệu cho moderator (vào `debate.judgments` và history), không phải chỉ dẫn hệ thống.
        """
        revision = state["judgment_revision"]
        reply = interrupt({"wait": WAIT_HUMAN, "wait_reason": "input",
                           "wait_id": f"{state['run_id']}{DEBATE_JUDGMENT_WAIT}{revision}",
                           "wait_revision": revision, "question": state["input_question"]})
        current = _debate(state)
        history = [*state.get("history", []), {"author_ref": state["agent_id"], "text": state["input_question"]},
                   {"author_ref": reply["actor_id"], "text": reply["text"]}]
        judgment, notice = parse_judgment(current, reply)
        if judgment is None:
            return {"judgment_notice": notice, "history": history}
        status = "running" if judgment.choice == "more_round" else "concluded"
        updated = current.model_copy(update={"judgments": [*current.judgments, judgment], "status": status})
        return {"debate": updated.model_dump(mode="json"), "history": history}

    def route_after_round(state: AgentState) -> str:
        current = _debate(state)
        if current.end_reason is not None:
            return "summarize_debate"
        if current.config.stop == "consensus_or_max_rounds":
            return "assess_debate"
        return "prepare_debate_round"

    def route_after_summary(state: AgentState) -> str:
        current = _debate(state)
        if current.end_reason in {"tree_budget", "run_budget"}:
            return "close_debate"
        return "prepare_judgment" if current.status == "awaiting_judgment" else "act"

    def route_after_judgment(state: AgentState) -> str:
        current = _debate(state)
        if current.status == "awaiting_judgment":
            return "prepare_judgment"  # phân xử không hợp lệ: hỏi lại kèm thông báo
        return "prepare_debate_round" if current.status == "running" else "act"

    # --- Kết thúc ---

    def _source_views(state: AgentState, top_refs: Sequence[Any]) -> list[dict[str, Any]]:
        """Sửa đổi Spec 050 (04/10/2026): nguồn của message kết quả cho người đọc — nguồn run tự dẫn, một báo cáo cho mỗi
        agent con, mọi nguồn với tới qua `derived_from` (`harness.runtime.source_views`). Chỉ là phần hiển thị: lỗi dựng
        không làm hỏng kết quả (message giữ lineage thô)."""
        try:
            return build_source_views(own=_own_results(state), children=list(_child_results(state).values()),
                                      top_refs=top_refs, catalog=catalog,
                                      extra_refs=list(history_source_refs(state).values()))
        except Exception:  # noqa: BLE001 — phần hiển thị, không chặn kết quả
            logger.warning("run %s: không dựng được nguồn hiển thị", state.get("run_id"), exc_info=True)
            return []

    def complete(state: AgentState) -> dict[str, Any]:
        outcome = FinalOutcome.model_validate(state["last_outcome"])
        report = normalized(state, outcome.report)
        # R-04: report cuối cite được cả nguồn của câu trả lời trước trong history (đã kiểm quyền khi dựng history).
        known = citable_source_ids(state)
        # Spec 036: kết quả của lượt cuối (hoặc do platform lập) không còn ngân sách để sửa: claim trỏ nguồn không có
        # bị bỏ kèm ghi chú, luật evidence `block` hạ thành limitation; kết quả mang lý do dừng sớm.
        stopped = PartialResult.model_validate(state["partial"]) if state.get("partial") else None
        if report is not None and (state.get("is_root") or state.get("debate_participant")):
            # Report cuối chỉ kiểm ở run gốc; mọi run gốc đều bị kiểm (Q15.11). Lập luận của một bên tranh
            # luận cũng bị kiểm như vậy (Spec 019 §2).
            violations = report_violations(report, known)
            if violations and stopped is None:
                return repair_or_fail(state, violations)
            if violations:
                report = _drop_unverified(report, known, violations)
            report, repair_update = final_rules(state, report, allow_repair=stopped is None)
            if repair_update is not None:
                return repair_update
        if stopped is not None:
            note = (platform_message("provider.partial_limitation") if stopped.reason == PROVIDER_UNAVAILABLE
                    else platform_message("budget.partial_limitation", reason=reason_text(stopped)))
            base = report or Report()
            report = base.model_copy(update={"limitations": list(dict.fromkeys([*base.limitations, note]))})
        report_json = report.model_dump(mode="json") if report else None
        sources = list(outcome.source_refs)
        declared = {source.source_id for source in sources}
        own_cited = [ref for ref in own_cited_source_refs(state, cited_source_ids(report))
                     if ref.source_id not in declared]
        if state.get("is_root"):
            sources += own_cited
        result: dict[str, Any] = {"summary": outcome.summary, "report": report_json,
                                  "source_refs": [source.model_dump(mode="json") for source in sources]}
        views = _source_views(state, [*outcome.source_refs, *own_cited])
        if views:
            result[SOURCE_VIEWS_KEY] = views
        if stopped is not None:
            result["partial"] = stopped.model_dump(mode="json")
        if not state.get("is_root"):
            # Kết quả trả cha (Q15.12): citation của con, chỉ giữ ID thật sự được trả về trong cây của con.
            result["citations"] = [item for item in cited_source_ids(report, outcome.source_refs) if item in known]
            # R-04: nguồn history con đã cite đi kèm SourceRef đầy đủ (`ChildResult.history_sources`) để cha cite lại
            # được và message giữ lineage; nguồn có trong cây run đã đi theo evidence.
            tree = known_source_ids(state)
            history = history_source_refs(state)
            cited_history = [history[item].model_dump(mode="json") for item in result["citations"]
                             if item in history and item not in tree]
            if cited_history:
                result["history_sources"] = cited_history
        return {"status": "succeeded", "report": report_json, "repair_feedback": None, "result": result}

    def fail(state: AgentState) -> dict[str, Any]:
        outcome = state["last_outcome"]
        if outcome["outcome_kind"] == "failure":
            return _failed(outcome["code"], outcome["message"])
        return _failed("outcome_not_allowed", f"graph không xử lý {outcome['outcome_kind']} ở bước này")

    # --- Route ---

    def route_outcome(state: AgentState) -> str:
        outcome = state["last_outcome"]
        kind = outcome["outcome_kind"]
        if kind == "plan_proposal":
            return "record_plan"
        if kind == "delegate" and planning is not None and (load_plan(state) or _NO_PLAN).approved is not None:
            return "link_plan"
        if kind == "human_request":
            return {"input": "prepare_input", "access": "prepare_access"}.get(outcome["wait_reason"], "record_proposal")
        if kind in {"delegate", "open_debate"} and state.get("investigate_gate") and not state.get("investigate_confirmed"):
            return "await_investigate"
        return {
            "tool_request": "run_tool",
            "tool_call": "run_tool",
            "delegate": "await_children",
            "open_debate": "start_debate",
            "step_approval": "prepare_step_approval",
            "final": "complete",
            "ask_parent": "prepare_ask_parent",
            "task_join": "task_join",
        }.get(kind, "fail")

    def route_after_tool(state: AgentState) -> str:
        if state.get("status") == "failed":
            return END
        if state.get("step_pending"):
            return "await_step_decision"
        return "prepare_access" if state.get("access_pending") else "act"

    def route_after_access(state: AgentState) -> str:
        retry = state.get("access_retry", "act")
        return {"effect": "apply_effect", "tool": "run_tool"}.get(retry, retry)

    def route_after_proposal(state: AgentState) -> str:
        if state.get("status") in {"failed", "succeeded"}:
            return END
        if state.get("repair_feedback"):
            return "repair"
        if _finish_pending(state):
            return "act"  # hết lượt sửa: lượt cuối không tool (AB-14)
        last = state["last_outcome"]
        if last["outcome_kind"] == "human_request" and last["wait_reason"] == "input":
            return "prepare_input"  # routing cần requester chọn người nhận
        return "await_decision"

    def route_after_effect(state: AgentState) -> str:
        if (state.get("receipt") or {}).get("status") == "waiting_access":
            return "prepare_access"
        if state.get("status") in {"failed", "succeeded"}:
            return END
        return "act"  # effect tool đã có kết quả: agent làm tiếp với tool_results (Spec 022)

    def route_decision(state: AgentState) -> str:
        decision = state["decision"]
        if decision["proposal_revision"] != state["proposal"]["revision"]:
            return "await_decision"  # decision cho revision cũ không áp dụng; chờ tiếp
        return {"approve": "apply_effect", "reject": "close_rejected", "revise": "revise"}[decision["choice"]]

    def route_plan_decision(state: AgentState) -> str:
        decision, proposal = state["plan_decision"], state["plan_proposal"]
        if decision["proposal_revision"] != proposal["revision"]:
            return "await_plan_decision"  # decision cho revision cũ: chờ tiếp
        return {"approve": "approve_plan", "revise": "rework_plan", "reject": "reject_plan"}[decision["choice"]]

    def route_after_plan(state: AgentState) -> str:
        """Sau khi ghi/quyết định kế hoạch: run kết thúc (dừng/lỗi), chờ duyệt bản mới, hoặc lượt model kế tiếp."""
        if state.get("status") in {"failed", "succeeded"}:
            return END
        if state.get("plan_feedback"):
            return "act"
        plan = load_plan(state)
        if plan is not None and plan.status == "proposed" and not state.get("plan_decision"):
            return "await_plan_decision"
        return "act"

    def route_after_link(state: AgentState) -> str:
        if state.get("investigate_gate") and not state.get("investigate_confirmed"):
            return "await_investigate"
        return "await_children"

    def route_step_decision(state: AgentState) -> str:
        if not _step_is_current(state):
            return "await_step_decision"  # decision cho revision cũ: chờ tiếp
        proposal, decision = _decided_step(state)
        if decision["choice"] == "approve" and proposal["payload"].get("action"):
            return "apply_step"
        return "note_step_decision"

    builder = StateGraph(AgentState)
    nodes = [
        ("act", model_node(act)), ("synthesize", model_node(synthesize)), ("revise", model_node(revise)),
        ("repair", model_node(repair)),
        ("run_tool", run_tool), ("prepare_input", prepare_input), ("await_input", await_input),
        ("prepare_access", prepare_access), ("await_access", await_access),
        ("await_children", await_children), ("await_investigate", await_investigate),
        ("close_not_investigated", close_not_investigated),
        ("record_proposal", record_proposal), ("await_decision", await_decision),
        ("apply_effect", apply_effect), ("close_rejected", close_rejected),
        ("prepare_step_approval", prepare_step_approval), ("await_step_decision", await_step_decision),
        ("apply_step", apply_step), ("note_step_decision", note_step_decision),
        ("complete", complete), ("fail", fail),
        ("start_debate", start_debate), ("prepare_debate_round", prepare_debate_round),
        ("await_debate_round", await_debate_round), ("assess_debate", assess_debate),
        ("summarize_debate", summarize_debate), ("close_debate", close_debate),
        ("prepare_judgment", prepare_judgment), ("await_judgment", await_judgment),
        ("record_plan", record_plan), ("await_plan_decision", await_plan_decision), ("approve_plan", approve_plan),
        ("rework_plan", rework_plan), ("reject_plan", reject_plan),
        ("link_plan", link_plan),
        ("prepare_ask_parent", prepare_ask_parent), ("await_parent", await_parent), ("answer_turn", answer_turn),
        ("deliver_answer", deliver_answer), ("relay_answer", relay_answer), ("task_join", join_running_task),
        ("guidance_turn", guidance_turn), ("send_task_messages", send_task_messages), ("end_guidance", end_guidance),
    ]
    if context_loader is not None:
        nodes.insert(0, ("load_context", load_context))
    for name, node in nodes:
        builder.add_node(name, node)
    if context_loader is not None:
        builder.add_edge(START, "load_context")
        builder.add_edge("load_context", "act")
    else:
        builder.add_edge(START, "act")

    model_routes = ["run_tool", "prepare_input", "prepare_access", "record_proposal", "await_investigate",
                    "await_children", "prepare_step_approval", "complete", "fail", "start_debate", "record_plan",
                    "link_plan", "prepare_ask_parent", "task_join"]
    for name in ("act", "synthesize", "revise", "repair", "apply_step"):
        builder.add_conditional_edges(name, route_outcome, model_routes)
    builder.add_conditional_edges("run_tool", route_after_tool, ["act", "prepare_access", "await_step_decision", END])
    builder.add_edge("prepare_input", "await_input")
    # Spec 055 §5: requester trả lời câu cha hỏi trong lượt trả lời → câu đó chuyển cho run con đang hỏi.
    builder.add_conditional_edges(
        "await_input", lambda state: ("relay_answer" if state.get("child_question")
                                      else "guidance_turn" if state.get("guidance_wake") is not None else "act"),
        ["relay_answer", "guidance_turn", "act"])
    builder.add_edge("prepare_access", "await_access")
    builder.add_conditional_edges("await_access", route_after_access,
                                  ["act", "synthesize", "revise", "repair", "run_tool", "apply_effect"])
    builder.add_conditional_edges(
        "await_children", lambda state: ("answer_turn" if state.get("child_question")
                                         else "guidance_turn" if state.get("guidance_wake") is not None else "synthesize"),
        ["answer_turn", "guidance_turn", "synthesize"])
    # Spec 066 §3: lượt chỉ dẫn → nhắn việc / hỏi requester / chờ tiếp, rồi chờ lại đúng các con cũ.
    builder.add_conditional_edges("guidance_turn", route_after_guidance,
                                  ["send_task_messages", "prepare_input", "end_guidance"])
    builder.add_edge("send_task_messages", "await_children")
    builder.add_edge("end_guidance", "await_children")
    builder.add_conditional_edges("answer_turn", route_after_answer, ["prepare_input", "deliver_answer"])
    builder.add_edge("deliver_answer", "await_children")
    builder.add_edge("relay_answer", "await_children")
    builder.add_edge("prepare_ask_parent", "await_parent")
    builder.add_conditional_edges("task_join", lambda state: END if state.get("status") == "succeeded" else "act",
                                  ["act", END])
    builder.add_edge("await_parent", "act")
    builder.add_conditional_edges(
        "await_investigate",
        lambda state: ("close_not_investigated" if not state.get("investigate_confirmed")
                       else "start_debate" if state["last_outcome"]["outcome_kind"] == "open_debate" else "await_children"),
        ["await_children", "start_debate", "close_not_investigated"])
    builder.add_conditional_edges("start_debate", lambda state: END if state.get("status") == "failed"
                                  else "prepare_debate_round", ["prepare_debate_round", END])
    builder.add_edge("prepare_debate_round", "await_debate_round")
    builder.add_conditional_edges("await_debate_round", route_after_round,
                                  ["summarize_debate", "assess_debate", "prepare_debate_round"])
    builder.add_conditional_edges("assess_debate", lambda state: "summarize_debate"
                                  if _debate(state).end_reason is not None else "prepare_debate_round",
                                  ["summarize_debate", "prepare_debate_round"])
    builder.add_conditional_edges("summarize_debate", route_after_summary, ["close_debate", "prepare_judgment", "act"])
    builder.add_edge("close_debate", END)
    builder.add_edge("prepare_judgment", "await_judgment")
    builder.add_conditional_edges("await_judgment", route_after_judgment,
                                  ["prepare_judgment", "prepare_debate_round", "act"])
    builder.add_conditional_edges("record_proposal", route_after_proposal,
                                  ["await_decision", "repair", "prepare_input", "act", END])
    builder.add_conditional_edges("await_decision", route_decision,
                                  ["await_decision", "apply_effect", "close_rejected", "revise"])
    builder.add_conditional_edges("apply_effect", route_after_effect, ["prepare_access", "act", END])
    builder.add_edge("prepare_step_approval", "await_step_decision")
    builder.add_conditional_edges("await_step_decision", route_step_decision,
                                  ["await_step_decision", "apply_step", "note_step_decision"])
    builder.add_edge("note_step_decision", "act")
    for name in ("record_plan", "approve_plan", "rework_plan", "reject_plan"):
        builder.add_conditional_edges(name, route_after_plan, ["await_plan_decision", "act", END])
    builder.add_conditional_edges("await_plan_decision", route_plan_decision,
                                  ["await_plan_decision", "approve_plan", "rework_plan", "reject_plan"])
    builder.add_conditional_edges("link_plan", route_after_link, ["await_investigate", "await_children"])
    builder.add_conditional_edges(
        "complete",
        lambda state: "repair" if state.get("repair_feedback") else "act" if _finish_pending(state) else END,
        ["repair", "act", END])
    for terminal in ("close_rejected", "close_not_investigated", "fail"):
        builder.add_edge(terminal, END)
    return builder.compile(checkpointer=checkpointer)
