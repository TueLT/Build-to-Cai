"""Coordination trong-process: start run, ghi assignment, dispatch child, resume parent.

Store là Protocol; bản PostgreSQL, queue FIFO, authorization, SSE và
timeout/retry thuộc task khác (T08 còn mở).

Graph hợp nhất (Spec 015): mọi agent chạy cùng một graph, nên mọi run (gốc hay con) được đẩy bằng
cùng `_advance` trên graph của agent của run đó. Không còn đường riêng cho specialist hay relay.

Assignment (Spec 009 §3) là một cơ chế cho hai loại người nhận:

- agent: child run + graph của agent nhận;
- con người (human task): port `HumanAssignmentPort` kiểm quyền/rule và tạo task cho người nhận;
  run cha chờ như chờ child, kết quả người nhận gửi đi qua `deliver_child_result`. Giao việc
  ngoài chuỗi requester (S5) hoặc theo interaction rule cần duyệt thì assignment ở
  `pending_approval` và run cha chờ approval trước khi task được tạo.

Assignment `pending_dispatch` của cùng run cha được dispatch song song, giới hạn bởi
`dispatch_concurrency` (Spec 009 §6).

Tranh luận có điều phối (Spec 019) dùng lại đúng cơ chế này: mỗi vòng là một lượt delegate tới mọi
participant (delegation_key `debate:r<n>:<agent>`); run moderator chờ vòng được đánh dấu
`output.debate_round` để hết budget cây chỉ dừng vòng đang chạy (moderator kết thúc với phần đã có) thay
vì dừng cả cây; trạng thái tranh luận được lưu bền qua `DebateRecorder` sau mỗi lượt.
"""

import logging
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict

from harness.coordination.graphs import (
    ACCESS_QUESTION, CHILD_QUESTION_KEY, GUIDANCE_WAKE_KEY, STOPPED_BY_USER, TREE_BUDGET_EXCEEDED, WAIT_CHILDREN, WAIT_HUMAN, WAIT_PARENT,
    WAIT_PAUSED, WAIT_PROVIDER, platform_final, thread_config,
)
from harness.runtime.budget import reason_text
from harness.runtime.activity import ActivityPort, safely
from harness.runtime.context_window import scoped_report
from harness.runtime.messages import platform_message, requester_guidance
from harness.runtime.metering import metering_scope
from harness.runtime.types import (
    DEBATE_KEY_PREFIX, PLAN_APPROVAL_ACTION, STEP_APPROVAL_ACTION, ChildFileRef, ChildResult, DecisionInput,
    DelegationRequest, EffectPayload, FailureInfo, HumanTaskResult, PartialResult, Proposal, Report,
)

# Action của proposal duyệt giao việc cho người (không trùng effect_type của Template: có dấu chấm).
HUMAN_TASK_ACTION = "assignment.human_task"
_APPROVAL_SUFFIX = ":approval"

logger = logging.getLogger("cai.coordination")

# `cancelled`: cả cây run bị hủy từ ngoài harness khi request đang chờ người (Spec 030 B1); graph không tự đặt.
# `waiting_parent` (Spec 055 §5): run con đã hỏi agent cha (`ask_parent`), chờ câu trả lời (`wait_reason = parent`).
RunState = Literal["running", "waiting_children", "waiting_human", "waiting_parent", "succeeded", "failed", "cancelled"]
TERMINAL: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})
# Trạng thái chưa kết thúc mà `_stop_tree` dừng được.
_OPEN_STATES = {"running", "waiting_children", "waiting_human", "waiting_parent"}
# Lượt resume (reply/kết quả con/tạm dừng) lỗi: run `failed` ngay (Q5, 02/10/2026). R-02: run con chạy trong lượt của cha
# raise → `child_crashed`, cha nhận kết quả con lỗi và làm tiếp.
EXECUTION_FAILED = "execution_failed"
CHILD_CRASHED = "child_crashed"


class RunRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    org_id: str
    initiator_id: str
    agent_id: str
    objective: str
    scope_ref: str
    parent_run_id: str | None = None
    task_id: str | None = None
    conversation_id: str | None = None
    request_id: str | None = None
    config_version: str | None = None
    status: RunState = "running"
    wait_reason: str | None = None
    # Danh tính lần chờ human hiện tại; API dùng để đối chiếu reply/decision đúng wait.
    wait_id: str | None = None
    wait_revision: int | None = None
    proposal: dict[str, Any] | None = None
    last_decision: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    failure: dict[str, Any] | None = None
    # Spec 051: run chờ provider (`wait_reason = provider_backoff`) được worker chạy tiếp từ thời điểm này.
    resume_after: datetime | None = None
    # Spec 055 §4 / Spec 066 §3: số chỉ dẫn đã gửi cho riêng run và số chỉ dẫn run đang chờ con đã thấy (lớn hơn khi
    # `waiting_children` → đánh thức một lượt `guidance_waiting`).
    guidance_revision: int = 0
    guidance_seen_revision: int = 0


class AssignmentRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    assignment_id: str
    org_id: str
    parent_run_id: str
    # Human task không có child run.
    child_run_id: str | None
    delegation_key: str
    # Agent nhận việc, hoặc principal con người khi assignee_kind = user.
    target_agent_id: str
    objective: str
    input_refs: list[str]
    allowed_scope_ref: str
    status: Literal["pending_approval", "pending_dispatch", "dispatched", "completed"] = "pending_dispatch"
    result: dict[str, Any] | None = None
    assignee_kind: Literal["agent", "user"] = "agent"
    task_id: str | None = None
    # Spec 066 §2: việc đã xong mà việc này tiếp nối (`continue_task` của model, đã kiểm) — dữ liệu cũ của Spec 055 (Q19)
    # do store tự điền. `thread_root_id`: việc đầu của chuỗi tiếp nối (luồng chung trên web); None = không tiếp nối.
    reference_assignment_ids: list[str] = []
    thread_root_id: str | None = None


class RunStore(Protocol):
    def create(self, run: RunRecord) -> RunRecord: ...

    def get(self, run_id: str) -> RunRecord: ...

    def update(self, run_id: str, *, expected_status: set[str] | None = None, expected_wait: tuple[str, int] | None = None, **changes: Any) -> RunRecord | None:
        """Compare-and-set: trả None nếu status hiện tại không nằm trong expected_status."""
        ...


class AssignmentStore(Protocol):
    def create(self, assignment: AssignmentRecord) -> AssignmentRecord:
        """Idempotent theo (org_id, parent_run_id, delegation_key): trả bản đã có."""
        ...

    def get(self, assignment_id: str) -> AssignmentRecord: ...

    def list_for_parent(self, parent_run_id: str) -> list[AssignmentRecord]: ...

    def mark_dispatched(self, assignment_id: str) -> bool:
        """True nếu chuyển pending_dispatch → dispatched; False nếu đã dispatch."""
        ...

    def record_result(self, assignment_id: str, result: dict[str, Any]) -> bool:
        """True nếu ghi lần đầu; kết quả trùng không ghi đè và trả False."""
        ...

    def approve(self, assignment_id: str) -> bool:
        """True nếu chuyển pending_approval → pending_dispatch."""
        ...


@dataclass(frozen=True)
class HumanAdmission:
    """Kết quả admission cho assignment tới con người (Spec 009 §3 bước 2)."""

    requires_approval: bool
    reason: str = ""


class HumanAssignmentPort(Protocol):
    """Adapter human task: admission + tạo task cho người nhận.

    `admit` trả None khi người nhận không phải member con người của org (đi đường agent). Thiếu
    quyền `task.create` trên người nhận trong requester ∩ agent raise `Denied` (run chờ access);
    vi phạm interaction rule/người nhận không khả dụng raise `InvalidRunState`.
    `dispatch` tạo task + notification và chuyển assignment sang `dispatched` trong một
    transaction, idempotent theo assignment; trả task_id hoặc None nếu lượt khác đã dispatch.
    """

    def admit(self, parent: "RunRecord", request: DelegationRequest) -> HumanAdmission | None: ...

    def dispatch(self, assignment: "AssignmentRecord") -> str | None: ...


class ChildScopeFactory(Protocol):
    """Dẫn xuất scope cho child run; scope KHÔNG được lấy theo giá trị model khai (Spec 005 §2)."""

    def narrow(self, parent: RunRecord, *, target_agent_id: str) -> str:
        """Trả scope_ref mới, bằng hoặc hẹp hơn scope của parent."""
        ...


class ProposalRecorder(Protocol):
    """Ghi proposal bền cho governance trước khi run chờ approval (Spec 003 §5).

    Idempotent theo (proposal_id, revision). Decision của human do tầng API ghi cùng identity
    đã xác thực rồi mới gọi Coordinator.decide; orchestrator không tự nhận ai là approver.
    """

    def record_proposal(self, run: RunRecord, proposal: dict[str, Any]) -> None: ...


class InvestigationTaskSink(Protocol):
    """Tạo task điều tra cho agent top-level trả outcome `delegate` (P01.2, P01.6).

    Gọi sau khi delegation được admit; idempotent theo run. Trả task_id (hoặc None khi
    run không phải root). Việc đọc/hiển thị task vẫn qua authorization của task services.
    """

    def ensure_for_run(self, run_id: str) -> str | None: ...


class DebateRecorder(Protocol):
    """Lưu bền trạng thái tranh luận của run moderator (Spec 019 §2) để hiển thị và audit.

    Gọi sau mỗi lượt graph của run có tranh luận; idempotent: lập luận của một vòng đã ghi không bị ghi
    đè, phần trạng thái (đánh giá, tổng hợp, phân xử) cập nhật theo bản mới nhất.
    """

    def save(self, run: "RunRecord", debate: dict[str, Any]) -> None: ...


class PlanRecorder(Protocol):
    """Lưu bền kế hoạch của run (Spec 042) để hiển thị tiến độ và thẻ kế hoạch; gọi sau mỗi lượt graph của run có kế
    hoạch, ghi đè bằng bản mới nhất (nguồn sự thật là checkpoint)."""

    def save(self, run: "RunRecord", plan: dict[str, Any]) -> None: ...


class InvalidRunState(Exception):
    pass


class StaleProposalRevision(Exception):
    pass


class DelegationKeyConflict(InvalidRunState):
    """Assignment cùng `delegation_key` trong run cha đã có nhưng khác nội dung (người/agent nhận, objective, input):
    conflict theo Spec 003 §2, không dùng lại assignment/kết quả cũ. Graph dựng key riêng cho mỗi lượt delegate
    (`graphs.round_delegations`) nên lỗi này chỉ còn là chốt chặn."""


class ChildResultConflict(Exception):
    """Assignment đã có kết quả khác nội dung; kết quả mới bị từ chối, không ghi đè (Spec 017 mục 4).

    Mang ID để worker ghi audit `worker.child_result_conflict`; không mang nội dung kết quả. Không kế
    thừa `InvalidRunState` để các đường resume bắt `InvalidRunState` ("đã resume ở vòng khác") không
    nuốt mất xung đột.
    """

    def __init__(self, assignment: "AssignmentRecord") -> None:
        super().__init__(f"assignment {assignment.assignment_id} đã có kết quả khác; không ghi đè")
        self.org_id = assignment.org_id
        self.assignment_id = assignment.assignment_id
        self.parent_run_id = assignment.parent_run_id


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class Coordinator:
    """Điều phối run của một family agent (cùng snapshot) trên graph hợp nhất.

    `graphs`: agent_id → graph đã compile (cùng builder, port theo binding của agent); mọi graph dùng
    chung checkpointer được inject, mỗi run là một thread riêng. `coordinator_agent_id` là agent mà
    `start_run` tạo run gốc. `delegates`: agent_id → agent được phép giao việc (None = không giới
    hạn, chỉ dùng trong test); `disabled_agent_ids`: agent bị tắt, không nhận run mới (Spec 014).
    """

    def __init__(
        self,
        *,
        coordinator_agent_id: str,
        graphs: Mapping[str, Any],
        runs: RunStore,
        assignments: AssignmentStore,
        proposals: ProposalRecorder | None = None,
        child_scopes: ChildScopeFactory | None = None,
        new_id: Callable[[str], str] = _new_id,
        delegates: Mapping[str, tuple[str, ...]] | None = None,
        task_sink: InvestigationTaskSink | None = None,
        human_tasks: HumanAssignmentPort | None = None,
        dispatch_concurrency: int = 1,
        recursion_limit: int | None = None,
        investigate_gate: bool = False,
        disabled_agent_ids: frozenset[str] = frozenset(),
        debates: DebateRecorder | None = None,
        activity: ActivityPort | None = None,
        budget: Any = None,
        plans: PlanRecorder | None = None,
        child_files: Callable[[str], list[dict[str, Any]]] | None = None,
        approval_modes: Callable[[str], str] | None = None,
        auto_approver: Any = None,
        child_history: Callable[["RunRecord", "AssignmentRecord"], list[dict[str, Any]]] | None = None,
        access_question: Callable[[list[str]], str | None] | None = None,
    ) -> None:
        self._agent_id = coordinator_agent_id
        self._graphs = graphs
        self._runs = runs
        self._assignments = assignments
        self._proposals = proposals
        self._child_scopes = child_scopes
        self._new_id = new_id
        self._delegates = delegates
        self._task_sink = task_sink
        self._human_tasks = human_tasks
        self._dispatch_concurrency = max(1, dispatch_concurrency)
        self._recursion_limit = recursion_limit
        # Cổng điều tra chỉ áp cho run gốc (start_run), không cho run con được dispatch.
        self._investigate_gate = investigate_gate
        self._disabled = frozenset(disabled_agent_ids)
        self._debates = debates
        # Spec 025: dòng hoạt động (`assignment.dispatched` khi child run được tạo); None = không ghi.
        self._activity = activity
        # Spec 036: `TreeBudgetPort` để tính thời gian chạy của cây (mỗi lượt `_advance` là một khoảng chạy; lúc chờ
        # người hay nằm trong hàng chờ không tính). None = không đo.
        self._budget = budget
        # Spec 042: lưu kế hoạch của run sau mỗi lượt graph; None = không lưu (test không cần).
        self._plans = plans
        # Spec 052 B3: run con → file của cây con (`persistence.sandbox.run_tree_files`); None = không có file.
        self._child_files_of = child_files
        # Spec 054 §1: run_id → chế độ duyệt của request gốc (`auto` | `plan_first`), đặt vào state đầu vào của run gốc
        # và run con. None = không đặt (graph giữ hành vi trước Spec 054: kế hoạch chờ duyệt).
        self._approval_modes = approval_modes
        # Spec 054 §7 (ADR 014): bộ duyệt tự động (`approval_classifier.AutoApprovalPort`) xét proposal effect khi graph
        # dừng chờ duyệt, trước khi run chờ người; None = mọi proposal chờ người như cũ.
        self._auto_approver = auto_approver
        # Spec 066 §1–2 (sửa Spec 055 Q6/Q19): history của run con = trao đổi của chuỗi việc nó tiếp nối
        # (`PlatformServices.history_for_child`, đã kiểm quyền nguồn theo requester; việc không tiếp nối → rỗng); None = run
        # con không có history.
        self._child_history = child_history
        # Review UX 04/10 (#4): câu chờ quyền nêu nguồn/agent thiếu và ai cấp được (theo Template của run); None = câu chung.
        self._access_question = access_question

    @property
    def agent_id(self) -> str:
        return self._agent_id

    def _graph(self, agent_id: str) -> Any:
        try:
            return self._graphs[agent_id]
        except KeyError as exc:
            raise InvalidRunState(f"agent {agent_id} không có graph trong family") from exc

    def _graph_of_run(self, run_id: str) -> Any:
        return self._graph(self._runs.get(run_id).agent_id)

    # --- Parent run ---

    def start_run(
        self,
        *,
        org_id: str,
        initiator_id: str,
        objective: str,
        scope_ref: str,
        input_refs: list[str] | None = None,
        task_id: str | None = None,
        conversation_id: str | None = None,
        request_id: str | None = None,
        history: list[dict[str, str]] | None = None,
        on_created: Callable[[RunRecord], None] | None = None,
    ) -> RunRecord:
        """Tạo run gốc rồi chạy tới điểm chờ/kết thúc. `on_created` (Spec 025): gọi ngay sau khi run được tạo, trước
        lượt model đầu, để request gắn run sớm và người xem thấy dòng hoạt động từ bước đầu."""
        run = self._runs.create(
            RunRecord(
                run_id=self._new_id("run"),
                org_id=org_id,
                initiator_id=initiator_id,
                agent_id=self._agent_id,
                objective=objective,
                scope_ref=scope_ref,
                task_id=task_id,
                conversation_id=conversation_id,
                request_id=request_id,
            )
        )
        if on_created is not None:
            on_created(run)
        return self._advance(run.run_id, self._root_state(run, history=history or [], input_refs=input_refs or []))

    def _root_state(self, run: RunRecord, *, history: list[dict[str, str]], input_refs: list[str]) -> dict[str, Any]:
        """State đầu vào của run gốc (dùng lại khi run gốc bị gián đoạn trước checkpoint đầu tiên)."""
        state = {
            "run_id": run.run_id,
            "agent_id": run.agent_id,
            "task_id": run.task_id,
            "objective": run.objective,
            "input_refs": input_refs,
            "scope_ref": run.scope_ref,
            "history": history,
            "is_root": True,
            "investigate_gate": self._investigate_gate,
        }
        mode = self._approval_mode(run.run_id)
        if mode is not None:
            state["approval_mode"] = mode
            # Spec 054 §1 (Q3): cổng "có điều tra không?" bỏ qua ở chế độ `auto`.
            if mode == "auto":
                state["investigate_gate"] = False
        return state

    def _approval_mode(self, run_id: str) -> str | None:
        return self._approval_modes(run_id) if self._approval_modes is not None else None

    def _history_of_child(self, child: RunRecord, assignment: "AssignmentRecord") -> list[dict[str, Any]]:
        if self._child_history is None or not child.conversation_id:
            return []
        try:
            return list(self._child_history(child, assignment))
        except Exception:  # history là dữ liệu tham khảo: đọc lỗi thì run con chạy không history, không hỏng việc giao
            logger.warning("run %s: không đọc được history của run con", child.run_id, exc_info=True)
            return []

    def _child_state(self, child: RunRecord, assignment: "AssignmentRecord") -> dict[str, Any]:
        """State đầu vào của run con: chỉ task do cha viết + requester + scope thu hẹp; không nhận history của cha
        (Q15.3). Bên tranh luận (Spec 019) cũng vậy: objective của vòng chỉ mang lập luận của các bên khác.

        Spec 055 §5: history của run con là trao đổi của các việc trước của chính agent đó trong hội thoại (không phải
        history của cha); bên tranh luận không có."""
        debate = assignment.delegation_key.startswith(DEBATE_KEY_PREFIX)
        state = {
            "run_id": child.run_id, "agent_id": child.agent_id, "task_id": child.task_id,
            "objective": child.objective, "input_refs": assignment.input_refs,
            "scope_ref": child.scope_ref, "history": [] if debate else self._history_of_child(child, assignment),
            "is_root": False,
        }
        if debate:
            state["debate_participant"] = True
        mode = self._approval_mode(child.run_id)  # cả cây dùng chế độ của request gốc
        if mode is not None:
            state["approval_mode"] = mode
        return state

    def decide(self, run_id: str, decision: DecisionInput) -> RunRecord:
        run = self._runs.get(run_id)
        payload = decision.model_dump(mode="json")
        if run.status in TERMINAL and run.last_decision == payload:
            return run  # decision lặp: không resume, không effect mới
        if run.status != "waiting_human" or run.wait_reason != "approval":
            raise InvalidRunState(f"run {run_id} không chờ approval (status={run.status})")
        if decision.proposal_revision != run.proposal["revision"]:
            raise StaleProposalRevision(
                f"decision cho revision {decision.proposal_revision}, hiện tại {run.proposal['revision']}"
            )
        if run.proposal.get("action") == HUMAN_TASK_ACTION:
            return self._decide_assignment(run, decision)
        claimed = self._runs.update(
            run_id,
            expected_status={"waiting_human"},
            status="running",
            wait_reason=None,
            wait_id=None,
            wait_revision=None,
            last_decision=payload,
        )
        if claimed is None:
            raise InvalidRunState(f"run {run_id} đã được resume bởi decision khác")
        return self._advance(run_id, Command(resume=payload))

    def reply(self, run_id: str, *, wait_id: str, wait_revision: int, actor_id: str, text: str,
              judgment: dict[str, Any] | None = None,
              choice_answers: list[dict[str, Any]] | None = None) -> RunRecord:
        """Worker gọi sau khi reply đã commit và kiểm lại quyền hiện hành.

        `judgment` (Spec 019): phân xử có cấu trúc của requester cho wait phân xử tranh luận; là dữ liệu
        cho moderator, graph kiểm lại lựa chọn (bên hợp lệ, còn được thêm vòng).
        `choice_answers` (Spec 086): lựa chọn trên thẻ trắc nghiệm (API đã kiểm theo câu đã hỏi); `text` là chữ server dựng.
        """
        run = self._runs.get(run_id)
        if run.status != "waiting_human" or run.wait_reason not in {"input", "access"} or (
            run.wait_id, run.wait_revision
        ) != (wait_id, wait_revision):
            raise InvalidRunState("run không còn chờ reply này")
        retry_delegation = (run.output or {}).get("access_retry") == "delegation"
        claimed = self._runs.update(run_id, expected_status={"waiting_human"},
            expected_wait=(wait_id, wait_revision), status="running", wait_reason=None,
            wait_id=None, wait_revision=None, output=run.output if retry_delegation else None)
        if claimed is None:
            raise InvalidRunState("input wait đã được worker khác resume")
        if retry_delegation:
            # Checkpoint đang ở await_children; retry admission, không giả child result.
            return self._advance(run_id, None, fail_on_error=True)
        resume: dict[str, Any] = {"actor_id": actor_id, "text": text}
        if judgment is not None:
            resume["judgment"] = judgment
        if choice_answers:
            resume["choice_answers"] = choice_answers
        return self._advance(run_id, Command(resume=resume), fail_on_error=True)

    def resume_paused(self, run_id: str, *, wait_id: str, wait_revision: int, actor_id: str,
                      guidance: str | None = None) -> RunRecord:
        """Tiếp tục run đã dừng ở điểm an toàn (Spec 045), cùng run_id và thread; worker gọi sau khi cờ tạm dừng của
        request đã xóa và quyền hiện hành đã kiểm lại. `guidance`: chỉ dẫn của requester (None = chạy tiếp như cũ).

        Node đã dừng chạy lại và nhận giá trị resume qua `interrupt()` (`configurable.pause_resume` = lần dừng).
        """
        run = self._runs.get(run_id)
        if run.status != "waiting_human" or run.wait_reason != WAIT_PAUSED or (
                run.wait_id, run.wait_revision) != (wait_id, wait_revision):
            raise InvalidRunState("run không còn dừng ở lần tạm dừng này")
        pending = self._pending_interrupt(run)
        claimed = self._runs.update(run_id, expected_status={"waiting_human"}, expected_wait=(wait_id, wait_revision),
                                    status="running", wait_reason=None, wait_id=None, wait_revision=None, output=None)
        if claimed is None:
            raise InvalidRunState("lần tạm dừng này đã được worker khác tiếp tục")
        resume = {"pause_resume": wait_revision, "actor_id": actor_id, "guidance": guidance or None}
        if pending is not None and pending.value.get("node_seq"):
            # Spec 051: node có lượt model phát lại interrupt theo vị trí. Run đang chờ provider bị chuyển sang dừng
            # (request_waits): interrupt đang chờ là lần chờ provider, giá trị resume mang cả hai.
            if pending.value.get("wait_reason") == WAIT_PROVIDER:
                resume["provider_resume"] = pending.value.get("wait_revision")
            return self._advance(run_id, Command(resume=resume), fail_on_error=True,
                                 node_replay=int(pending.value["node_seq"]), node_pending=pending.value,
                                 node_interrupt=pending.id)
        return self._advance(run_id, Command(resume=resume), fail_on_error=True, pause_resume=wait_revision)

    def resume_backoff(self, run_id: str, *, wait_id: str, wait_revision: int,
                       waited_ms: int | None = None) -> RunRecord:
        """Chạy tiếp run đã chờ provider (Spec 051 §3), cùng run_id và thread; worker gọi dưới lease mới sau
        `resume_after`, khi request không có cờ tạm dừng và `agent.execute` của requester đã kiểm lại.

        CAS `waiting_human/provider_backoff → running`; node đã dừng chạy lại lượt model, checkpoint giữ mọi kết quả
        tool/con đã có (không gọi lại tool đã xong, không giao lại). `waited_ms`: thời gian chờ ngoài lượt
        (`run_usage.provider_wait_ms`; không tính vào thời gian chạy của cây).
        """
        run = self._runs.get(run_id)
        if run.status != "waiting_human" or run.wait_reason != WAIT_PROVIDER or (
                run.wait_id, run.wait_revision) != (wait_id, wait_revision):
            raise InvalidRunState("run không còn chờ provider ở lần chờ này")
        pending = self._pending_interrupt(run)
        if pending is None:
            raise InvalidRunState(f"run {run_id} không có interrupt chờ provider trong checkpoint")
        claimed = self._runs.update(run_id, expected_status={"waiting_human"}, expected_wait=(wait_id, wait_revision),
                                    status="running", wait_reason=None, wait_id=None, wait_revision=None, output=None,
                                    resume_after=None)
        if claimed is None:
            raise InvalidRunState("lần chờ provider này đã được worker khác tiếp tục")
        if waited_ms and self._budget is not None and hasattr(self._budget, "record_provider_wait"):
            try:
                self._budget.record_provider_wait(run_id, agent_id=run.agent_id, retries=0, wait_ms=int(waited_ms))
            except Exception:  # sổ usage lỗi không chặn resume
                logger.warning("run %s: không ghi được thời gian chờ provider", run_id, exc_info=True)
        return self._advance(run_id, Command(resume={"provider_resume": wait_revision}), fail_on_error=True,
                             node_replay=int(pending.value.get("node_seq") or 1), node_pending=pending.value,
                             node_interrupt=pending.id)

    def stop_waiting(self, run_id: str, *, wait_id: str | None, wait_revision: int | None) -> RunRecord:
        """Dừng run đang chờ người/chờ provider/tạm dừng (Spec 055 §4): không có điểm an toàn nào tới nên run kết thúc
        ngay `succeeded` với kết quả một phần `stopped_by_user` do platform lập từ checkpoint (kết quả tool/con đã có giữ
        nguyên); run con giao kết quả cho cha và cha làm tiếp. Worker gọi dưới lease, sau khi phiếu đang chờ của run đã
        hết hạn. CAS theo đúng lần chờ."""
        run = self._runs.get(run_id)
        if run.status != "waiting_human" or (run.wait_id, run.wait_revision) != (wait_id, wait_revision):
            raise InvalidRunState("run không còn chờ ở lần chờ này")
        values = self._graph(run.agent_id).get_state(thread_config(run_id)).values or {}
        stopped = PartialResult(reason=STOPPED_BY_USER, finished_by="platform")
        note = platform_message("budget.partial_limitation", reason=reason_text(stopped))
        output: dict[str, Any] = {"summary": platform_final(values, stopped)["summary"],
                                  "report": Report(limitations=[note]).model_dump(mode="json"),
                                  "partial": stopped.model_dump(mode="json"), "citations": []}
        if run.parent_run_id:
            output["publish_to_conversation"] = True
        updated = self._runs.update(run_id, expected_status={"waiting_human"}, expected_wait=(wait_id, wait_revision),
                                    status="succeeded", wait_reason=None, wait_id=None, wait_revision=None,
                                    output=output)
        if updated is None:
            raise InvalidRunState("lần chờ này đã được xử lý ở lượt khác")
        if updated.parent_run_id:
            self._deliver_to_parent(updated, values)
        return self._runs.get(run_id)

    def partial_answer(self, run_id: str, note: str) -> dict[str, Any] | None:
        """Output kết quả một phần cho run gốc sắp bị dead letter (R-02, review 03/10/2026): request lỗi lặp lại hết số
        lượt thử mà cây đã có kết quả con xong (hoặc report của chính run) → platform lập câu trả lời từ phần đã có, như
        kết thúc mềm của Spec 036 (`budget.platform_child`): `note` (lý do), summary của từng nhánh xong, nhánh chưa xong.
        None = chưa có gì dùng được (worker giữ dead letter như cũ). Chỉ đọc assignment + checkpoint, không ghi; nguồn của
        kết quả con đi vào message qua assignment của run (`PgRunStore._publish_message`)."""
        run = self._runs.get(run_id)
        if run.status in TERMINAL:
            return None
        values = self._checkpoint_values(self._graph(run.agent_id), thread_config(run_id))
        done: list[str] = []
        unfinished: list[str] = []
        for item in self._assignments.list_for_parent(run_id):
            try:
                result = ChildResult.model_validate(item.result) if item.result is not None else None
            except ValueError:
                result = None
            summary = ((result.summary or (result.human_result.summary if result.human_result else "") or "").strip()
                       if result is not None and result.status == "succeeded" else "")
            if summary:
                done.append(platform_message("budget.platform_child", agent=item.target_agent_id, summary=summary))
            else:
                unfinished.append(item.target_agent_id)
        own = Report.model_validate(values["report"]) if values.get("report") else None
        if not done and own is None:
            return None
        lines = [note, *done]
        if unfinished:
            lines.append(platform_message("request.partial_unfinished", agent=", ".join(dict.fromkeys(unfinished))))
        report = own or Report()
        report = report.model_copy(update={"limitations": list(dict.fromkeys([*report.limitations, note]))})
        return {"summary": "\n".join(lines), "report": report.model_dump(mode="json"), "citations": []}

    def _checkpoint_values(self, graph: Any, config: dict[str, Any]) -> dict[str, Any]:
        """State trong checkpoint cuối của run (kết quả tool/con đã có); đọc lỗi → rỗng (chỉ là phần kèm theo)."""
        try:
            return dict(graph.get_state(config).values or {})
        except Exception:  # noqa: BLE001 — checkpoint đọc lỗi: kết quả đi tiếp không kèm phần đã có
            logger.warning("không đọc được checkpoint của run %s", config["configurable"].get("thread_id"),
                           exc_info=True)
            return {}

    def _pending_interrupt(self, run: RunRecord) -> Any:
        """Interrupt đang chờ trong checkpoint của run (nguồn sự thật cho `node_seq` và ID của task đã dừng)."""
        snapshot = self._graph(run.agent_id).get_state(thread_config(run.run_id))
        return next((item for item in snapshot.interrupts or () if isinstance(item.value, dict)), None)

    def retry_from_checkpoint(self, run_id: str, *,
                              history: Callable[[], list[dict[str, str]]] | None = None) -> RunRecord:
        """Chạy tiếp run `running` bị gián đoạn (worker chết hoặc lượt lỗi giữa chừng) từ checkpoint cuối, cùng run_id
        và cùng thread (Spec 003 §3; durable execution của LangGraph). Worker gọi qua `Worker.resume_interrupted_runs`.

        - Checkpoint dừng giữa hai node: node dở chạy lại từ đầu. Effect dùng lại `effect_key` theo proposal/revision nên
          không ghi hai lần: effect tool còn `executing` thành `unconfirmed` (`effect_outcome_unconfirmed`, Spec 017),
          effect task đã commit trả receipt cũ. Lượt model dở được gọi lại (không có side effect ngoài).
        - Resume value (reply/decision/kết quả con) đã giao cho graph được LangGraph lưu cùng checkpoint nên không mất;
          chưa kịp giao thì graph dừng lại đúng wait cũ (cùng wait_id/proposal) và reply/decision đã ghi resume lại.
        - Chưa có checkpoint nào (lượt chết trước bước đầu của graph): chạy từ state đầu vào — run gốc lấy objective
          của run + `history()` (lịch sử hội thoại, worker cung cấp), run con lấy từ assignment.
        - Run con lỗi khi chạy lại (R-02): run con `failed` với `child_crashed`, cha nhận kết quả con lỗi (như
          `_start_child`); run gốc lỗi thì exception lan ra worker (retry, dead letter).
        """
        run = self._runs.get(run_id)
        if run.status != "running":
            raise InvalidRunState(f"run {run_id} không ở running (status={run.status})")
        graph = self._graph(run.agent_id)
        snapshot = graph.get_state(thread_config(run_id))
        isolate: dict[str, Any] = (
            {"fail_on_error": True, "failure_code": CHILD_CRASHED} if run.parent_run_id is not None else {})
        if snapshot.created_at is None:
            if run.parent_run_id is None:
                state = self._root_state(run, history=history() if history is not None else [], input_refs=[])
            else:
                state = self._child_state(run, next(item for item in self._assignments.list_for_parent(
                    run.parent_run_id) if item.child_run_id == run.run_id))
            return self._advance(run_id, state, **isolate)
        # Spec 051: node có lượt model đánh số interrupt; phát lại đúng chừng đó (giá trị chưa lưu → dừng lại ở payload gốc).
        pending = next((item for item in snapshot.interrupts or ()
                        if isinstance(item.value, dict) and item.value.get("node_seq")), None)
        if pending is not None:
            return self._advance(run_id, None, node_replay=int(pending.value["node_seq"]), node_pending=pending.value,
                                 node_interrupt=pending.id, **isolate)
        # Spec 045: lượt tiếp tục sau tạm dừng bị cắt giữa chừng → node dở chạy lại đúng nhánh interrupt (giá trị resume
        # đã lưu thì nhận lại chỉ dẫn; chưa lưu thì run dừng lại ở đúng lần dừng đó).
        paused = next((item.value.get("wait_revision") for item in snapshot.interrupts or ()
                       if isinstance(item.value, dict) and item.value.get("wait_reason") == WAIT_PAUSED), None)
        return self._advance(run_id, None, pause_resume=paused, **isolate)

    def resume_dispatch(self, assignment_id: str) -> None:
        """Assignment agent đã `dispatched` nhưng run con chưa được tạo (lượt chết giữa hai bước của `dispatch`): tạo
        đúng run con đã định sẵn (`child_run_id` của assignment) rồi chạy như `dispatch`. Worker gọi dưới lease."""
        assignment = self._assignments.get(assignment_id)
        if assignment.assignee_kind != "agent" or assignment.status != "dispatched" or assignment.result is not None:
            return
        try:
            self._runs.get(assignment.child_run_id)
            return  # run con đã có: đi đường `retry_from_checkpoint`
        except KeyError:
            pass
        self._start_child(assignment)

    # --- Child runs ---

    def dispatch_pending(self, parent_run_id: str) -> None:
        """Dispatch mọi assignment `pending_dispatch` của run cha trong một vòng (Spec 009 §6).

        Chạy song song tối đa `dispatch_concurrency` luồng; mỗi assignment claim bằng CAS
        (`mark_dispatched`/port human task) nên không dispatch trùng. Resume run cha chỉ xảy ra
        một lần nhờ CAS `waiting_children → running` trong `deliver_child_result`. Lỗi của một
        nhánh không hủy nhánh khác; lỗi đầu tiên được raise lại sau khi mọi nhánh kết thúc.
        """
        if self._runs.get(parent_run_id).status != "waiting_children":
            return  # Admission thiếu quyền/chờ duyệt giao việc: chưa dispatch.
        pending = [item.assignment_id for item in self._assignments.list_for_parent(parent_run_id)
                   if item.status == "pending_dispatch"]
        if self._dispatch_concurrency <= 1 or len(pending) <= 1:
            for assignment_id in pending:
                self.dispatch(assignment_id)
            return
        with ThreadPoolExecutor(max_workers=min(len(pending), self._dispatch_concurrency),
                                thread_name_prefix="cai-dispatch") as pool:
            # Mỗi nhánh chạy trên bản sao contextvar của lượt (fence của worker, Spec 044).
            futures = [pool.submit(copy_context().run, self.dispatch, assignment_id) for assignment_id in pending]
        errors = [future.exception() for future in futures if future.exception() is not None]
        if errors:
            raise errors[0]

    def dispatch(self, assignment_id: str) -> None:
        assignment = self._assignments.get(assignment_id)
        if assignment.assignee_kind == "user":
            if self._human_tasks is not None:
                self._human_tasks.dispatch(assignment)
            elif self._assignments.mark_dispatched(assignment_id):
                self.deliver_child_result(self._child_result(assignment, status="failed", failure=FailureInfo(
                    code="human_task_not_supported", message="Coordinator không có adapter human task")))
            return
        if not self._assignments.mark_dispatched(assignment_id):
            return
        self._start_child(assignment)

    def _start_child(self, assignment: AssignmentRecord) -> None:
        """Tạo và chạy run con của assignment agent đã được claim (`dispatched`).

        Run con chạy ngay trong lượt của run cha (R-02, review 03/10/2026): graph của run con raise (lỗi ngoài tool — tool
        đã có ranh giới riêng trong graph) thì run con `failed` với `child_crashed` và cha nhận kết quả con lỗi, làm tiếp
        với các con khác; exception không làm sập lượt của cha (trước đây cả request bị thử lại rồi dead letter, mất phần
        đã xong). Mất lease vẫn lan ra để bỏ lượt; chờ provider (Spec 051) là interrupt nên không đi qua đây."""
        if assignment.target_agent_id not in self._graphs:
            self.deliver_child_result(self._child_result(assignment, status="failed", failure=FailureInfo(
                code="unknown_target_agent", message=assignment.target_agent_id)))
            return
        parent = self._runs.get(assignment.parent_run_id)
        child = self._runs.create(
            RunRecord(
                run_id=assignment.child_run_id,
                org_id=assignment.org_id,
                initiator_id=parent.initiator_id,  # child không đổi initiator (Spec 005 §2)
                agent_id=assignment.target_agent_id,
                objective=assignment.objective,
                scope_ref=assignment.allowed_scope_ref,
                parent_run_id=assignment.parent_run_id,
                task_id=parent.task_id,
                conversation_id=parent.conversation_id,
            )
        )
        if self._activity is not None:
            safely(lambda: self._activity.delegation_dispatched(
                parent_run_id=parent.run_id, agent_id=parent.agent_id, assignment_id=assignment.assignment_id,
                child_run_id=child.run_id, target_agent_id=child.agent_id, objective=assignment.objective),
                "delegation_dispatched")
        self._advance(child.run_id, self._child_state(child, assignment), fail_on_error=True,
                      failure_code=CHILD_CRASHED)
        self.dispatch_pending(child.run_id)

    def deliver_child_result(self, result: ChildResult) -> bool:
        """Ghi kết quả theo assignment_id; chỉ resume parent khi đủ mọi assignment.

        Dùng chung cho child run của agent và kết quả human task (worker gọi sau khi người nhận
        gửi kết quả hoặc requester hủy, S4).
        """
        payload = result.model_dump(mode="json")
        if not self._assignments.record_result(result.assignment_id, payload):
            # Assignment đã có kết quả: bản trùng giống hệt là idempotent; bản khác nội dung bị từ
            # chối, kết quả đầu giữ nguyên (Spec 017 mục 4).
            self._require_same_committed_result(self._assignments.get(result.assignment_id), payload)
            return False
        self._resume_if_complete(self._assignments.get(result.assignment_id).parent_run_id)
        return True

    @staticmethod
    def _require_same_committed_result(assignment: AssignmentRecord, payload: dict[str, Any]) -> None:
        committed = assignment.result
        try:
            committed = ChildResult.model_validate(committed).model_dump(mode="json")
        except Exception:
            pass  # kết quả đã ghi không đọc được theo contract: so nguyên dạng, khác thì từ chối
        if committed != payload:
            logger.warning("từ chối kết quả con xung đột cho assignment %s (run cha %s); giữ kết quả đầu",
                           assignment.assignment_id, assignment.parent_run_id)
            raise ChildResultConflict(assignment)

    def resume_completed_assignments(self, parent_run_id: str) -> RunRecord | None:
        """Khôi phục wake-up bị mất: mọi kết quả con đã bền nhưng run cha vẫn `waiting_children`.

        Worker gọi từ vòng quét (`Worker.resume_completed_assignments`). CAS `waiting_children →
        running` trong `_resume_if_complete` bảo đảm nhiều worker quét cùng lúc chỉ resume một lần.
        None khi run cha không có assignment, còn kết quả chưa về hoặc đã được resume.
        """
        if not self._assignments.list_for_parent(parent_run_id):
            return None
        return self._resume_if_complete(parent_run_id)

    def _resume_if_complete(self, parent_run_id: str) -> RunRecord | None:
        """Resume run cha khi mọi sibling đã có kết quả; CAS bảo đảm chỉ một luồng resume."""
        siblings = self._assignments.list_for_parent(parent_run_id)
        if any(item.result is None for item in siblings):
            return None
        if self._runs.update(parent_run_id, expected_status={"waiting_children"}, status="running") is None:
            return None  # parent đã được resume hoặc đang chờ duyệt giao việc
        self._advance(parent_run_id, Command(resume={item.assignment_id: item.result for item in siblings}), fail_on_error=True)
        self.dispatch_pending(parent_run_id)
        return self._runs.get(parent_run_id)

    # --- Human task (Spec 009 §3) ---

    def _open_assignment_approval(self, run_id: str) -> RunRecord | None:
        """Run cha chờ duyệt assignment `pending_approval` đầu tiên (mỗi assignment một proposal).

        Người duyệt là initiator của run như mọi proposal (`PgProposalRecorder`). None khi không
        còn assignment chờ duyệt.
        """
        pending = next((item for item in self._assignments.list_for_parent(run_id)
                        if item.status == "pending_approval"), None)
        if pending is None:
            return None
        proposal = Proposal(
            proposal_id=f"{pending.assignment_id}{_APPROVAL_SUFFIX}",
            run_id=run_id,
            revision=1,
            action=HUMAN_TASK_ACTION,
            recipient_ref=pending.target_agent_id,
            payload=EffectPayload(
                title=platform_message("human_task.approval_title", assignee=pending.target_agent_id),
                summary=pending.objective,
                requested_followup=pending.objective,
            ),
        ).model_dump(mode="json")
        run = self._runs.get(run_id)
        self._proposals.record_proposal(run, proposal)
        return self._runs.update(
            run_id, expected_status={"waiting_children"}, status="waiting_human", wait_reason="approval",
            wait_id=proposal["proposal_id"], wait_revision=1, proposal=proposal,
            output={"publish_to_conversation": True} if run.parent_run_id else None,
        )

    def _decide_assignment(self, run: RunRecord, decision: DecisionInput) -> RunRecord:
        """Áp decision cho proposal giao việc: approve → assignment chờ dispatch (worker gọi
        dispatch_pending); reject/revise → không tạo task, run cha nhận `cannot_do` cho assignment đó."""
        payload = decision.model_dump(mode="json")
        assignment_id = run.proposal["proposal_id"].removesuffix(_APPROVAL_SUFFIX)
        claimed = self._runs.update(
            run.run_id, expected_status={"waiting_human"}, expected_wait=(run.wait_id, run.wait_revision),
            status="waiting_children", wait_reason=None, wait_id=None, wait_revision=None,
            proposal=None, last_decision=payload, output=None,
        )
        if claimed is None:
            raise InvalidRunState(f"run {run.run_id} đã được resume bởi decision khác")
        assignment = self._assignments.get(assignment_id)
        if decision.choice == "approve":
            self._assignments.approve(assignment_id)
        else:
            summary = platform_message("human_task.not_approved")
            if decision.comment:
                summary = f"{summary} Ghi chú của người duyệt: {decision.comment}"
            self._assignments.record_result(assignment_id, self._child_result(
                assignment, status="succeeded", assignee_kind="user",
                human_result=HumanTaskResult(assignee_ref=assignment.target_agent_id, outcome="cannot_do",
                                             summary=summary, reason="not_approved"),
            ).model_dump(mode="json"))
        return (self._open_assignment_approval(run.run_id) or self._resume_if_complete(run.run_id)
                or self._runs.get(run.run_id))

    # --- Trao đổi con ↔ cha (Spec 055 §5) ---

    def resume_parent_questions(self, parent_run_id: str) -> RunRecord:
        """Worker: khôi phục câu hỏi của run con chưa được trả lời (lượt chết giữa lúc con hỏi và lúc cha trả lời/giao câu
        trả lời). CAS `waiting_children → running` của run cha bảo đảm mỗi câu hỏi chỉ có một lượt trả lời."""
        self._wake_parent(parent_run_id)
        return self._runs.get(parent_run_id)

    def _ask_parent(self, run_id: str, wait: dict[str, Any]) -> RunRecord:
        """Run con hỏi cha: `waiting_parent` (tin `msg:<run con>:ask_parent:<n>` gửi @cha ghi cùng transaction), rồi đánh
        thức cha một lượt trả lời. Cha đang bận (lượt trả lời khác, chờ requester) thì câu hỏi chờ tới khi cha về
        `waiting_children` (`_rewait_children` quét lại)."""
        run = self._runs.update(run_id, status="waiting_parent", wait_reason="parent", wait_id=str(wait["wait_id"]),
                                wait_revision=int(wait["wait_revision"]), proposal=None,
                                output={"question": wait["question"], "publish_to_conversation": True})
        self._wake_parent(run.parent_run_id)
        return self._runs.get(run_id)

    def _waiting_children(self, parent_run_id: str) -> list[tuple[AssignmentRecord, RunRecord]]:
        """Run con `waiting_parent` của run cha, theo thứ tự giao việc."""
        waiting = []
        for item in self._assignments.list_for_parent(parent_run_id):
            if item.child_run_id is None or item.result is not None:
                continue
            try:
                child = self._runs.get(item.child_run_id)
            except KeyError:
                continue  # assignment đã ghi nhưng run con chưa được tạo
            if child.status == "waiting_parent":
                waiting.append((item, child))
        return waiting

    def _wake_parent(self, parent_run_id: str) -> None:
        """Xử lý câu hỏi đang chờ của các run con, mỗi lần một câu (nhiều con hỏi cùng lúc: câu sau chờ câu trước).

        Câu đã được cha trả lời mà chưa giao (lượt chết sau khi cha chờ lại) → giao lại từ checkpoint của cha, không gọi
        lượt trả lời lần nữa. Còn lại → CAS cha `waiting_children → running` và resume `await_children` với câu hỏi; cha
        chờ lại thì `_rewait_children` giao câu trả lời và quét tiếp. Cha đã kết thúc → run con đang hỏi dừng `failed`
        (`parent_ended`), không treo.
        """
        while True:
            waiting = self._waiting_children(parent_run_id)
            if not waiting:
                return
            parent = self._runs.get(parent_run_id)
            if parent.status in TERMINAL:
                self._end_waiting_children(parent_run_id, waiting)
                return
            if parent.status != "waiting_children":
                return  # cha đang chạy hoặc chờ requester: quét lại khi cha chờ con lại
            assignment, child = waiting[0]
            answered = self._pending_answer(parent, child)
            if answered is not None:
                self._deliver_answer(parent_run_id, answered)
                continue
            if self._runs.update(parent_run_id, expected_status={"waiting_children"}, status="running") is None:
                return  # luồng khác vừa đánh thức cha
            question = {"assignment_id": assignment.assignment_id, "child_run_id": child.run_id,
                        "agent_id": child.agent_id, "question": str((child.output or {}).get("question") or ""),
                        "wait_id": child.wait_id, "wait_revision": child.wait_revision}
            self._advance(parent_run_id, Command(resume={CHILD_QUESTION_KEY: question}), fail_on_error=True)
            if self._runs.get(parent_run_id).status in TERMINAL:
                self._end_waiting_children(parent_run_id, self._waiting_children(parent_run_id))
            return

    def _pending_answer(self, parent: RunRecord, child: RunRecord) -> dict[str, Any] | None:
        """Câu trả lời cho đúng lần hỏi của `child` đang nằm trong lần chờ con của cha (chưa giao), nếu có."""
        pending = self._pending_interrupt(parent)
        value = pending.value if pending is not None else {}
        answer = value.get("child_answer") if value.get("wait") == WAIT_CHILDREN else None
        if not answer or answer.get("child_run_id") != child.run_id:
            return None
        if (answer.get("wait_id"), answer.get("wait_revision")) != (child.wait_id, child.wait_revision):
            return None
        return answer

    def _rewait_children(self, run_id: str, wait: dict[str, Any], values: Mapping[str, Any] | None = None) -> RunRecord:
        """Cha chờ lại con sau lượt trả lời / lượt chỉ dẫn: assignment đã ghi và dispatch nên không ghi lại; giao câu trả
        lời cho run con đang hỏi, rồi xử lý câu hỏi khác đang chờ, kết quả con đã đủ và chỉ dẫn mới đến trong lúc cha bận
        (CAS như đường thường)."""
        self._runs.update(run_id, status="waiting_children", output=None, **self._seen_guidance(run_id, values or {}))
        if wait.get("child_answer"):
            self._deliver_answer(run_id, wait["child_answer"])
        self._wake_parent(run_id)
        resumed = self._resume_if_complete(run_id)
        if resumed is not None:
            return resumed
        self.wake_for_guidance(run_id)
        return self._runs.get(run_id)

    # --- Chỉ dẫn mới khi đang chờ con (Spec 066 §3) ---

    def _seen_guidance(self, run_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        """Run vào `waiting_children` hoặc kết thúc: chỉ dẫn graph đã đưa vào history (`guidance_revision` của state) là
        đã thấy."""
        state_seen = int(values.get("guidance_revision", 0) or 0)
        if state_seen <= self._runs.get(run_id).guidance_seen_revision:
            return {}
        return {"guidance_seen_revision": state_seen}

    def wake_for_guidance(self, run_id: str) -> bool:
        """Run đang chờ con có chỉ dẫn chưa thấy → CAS `waiting_children → running` (ghi số đã thấy) và một lượt
        `guidance_waiting` (resume `await_children` với `GUIDANCE_WAKE_KEY`); lượt đó nhắn việc / hỏi requester / chờ tiếp
        rồi chờ lại đúng các con cũ (`_rewait_children`). Vòng tranh luận không có lượt chỉ dẫn (chỉ đánh dấu đã thấy; chỉ
        dẫn vào history ở lượt model kế tiếp). True khi đã chạy một lượt."""
        run = self._runs.get(run_id)
        if run.status != "waiting_children" or run.guidance_revision <= run.guidance_seen_revision:
            return False
        pending = self._pending_interrupt(run)
        value = pending.value if pending is not None else {}
        if value.get("wait") != WAIT_CHILDREN or value.get("debate_round"):
            self._runs.update(run_id, expected_status={"waiting_children"}, guidance_seen_revision=run.guidance_revision)
            return False
        claimed = self._runs.update(run_id, expected_status={"waiting_children"}, status="running",
                                    guidance_seen_revision=run.guidance_revision)
        if claimed is None:
            return False  # luồng khác vừa đánh thức / resume run này
        self._advance(run_id, Command(resume={GUIDANCE_WAKE_KEY: run.guidance_revision}), fail_on_error=True)
        if self._runs.get(run_id).status in TERMINAL:
            self._end_waiting_children(run_id, self._waiting_children(run_id))
        return True

    def resume_guidance(self, run_id: str) -> RunRecord:
        """Worker: run đang chờ con có chỉ dẫn mới mà cây đã ổn định (con chờ người/provider) — chạy lượt chỉ dẫn."""
        self.wake_for_guidance(run_id)
        return self._runs.get(run_id)

    def _deliver_answer(self, parent_run_id: str, answer: dict[str, Any]) -> None:
        """Câu trả lời cho run con đang hỏi: CAS `waiting_parent → running` theo đúng lần hỏi (tin
        `msg:<run cha>:answer_child:<assignment>:<n>` gửi @con ghi cùng transaction), rồi chạy tiếp run con như sau reply.
        Đã giao (luồng khác) hoặc run con đã dừng → bỏ qua."""
        parent = self._runs.get(parent_run_id)
        child_id = answer["child_run_id"]
        claimed = self._runs.update(
            child_id, expected_status={"waiting_parent"},
            expected_wait=(str(answer["wait_id"]), int(answer["wait_revision"])), status="running", wait_reason=None,
            wait_id=None, wait_revision=None,
            output={"parent_answer": {"parent_run_id": parent.run_id, "parent_agent_id": parent.agent_id,
                                      "assignment_id": answer["assignment_id"],
                                      "revision": int(answer["wait_revision"]), "text": answer["text"],
                                      "via": answer.get("via")},
                    "publish_to_conversation": True})
        if claimed is None:
            return
        resume = {"author_ref": answer.get("author_ref") or parent.agent_id, "text": answer["text"],
                  "via": answer.get("via")}
        self._advance(child_id, Command(resume=resume), fail_on_error=True)
        self.dispatch_pending(child_id)

    def _end_waiting_children(self, parent_run_id: str, waiting: list[tuple[AssignmentRecord, RunRecord]]) -> None:
        for _, child in waiting:
            stopped = self._runs.update(child.run_id, expected_status={"waiting_parent"}, status="failed",
                                        wait_reason=None, wait_id=None, wait_revision=None, output=None,
                                        failure={"code": "parent_ended",
                                                 "message": "Run giao việc đã kết thúc trước khi trả lời câu hỏi."})
            if stopped is not None:
                self._deliver_to_parent(stopped, {})

    # --- Internal ---

    def _child_result(self, assignment: AssignmentRecord, **fields: Any) -> ChildResult:
        return ChildResult(
            assignment_id=assignment.assignment_id,
            delegation_key=assignment.delegation_key,
            child_run_id=assignment.child_run_id,
            agent_id=assignment.target_agent_id,
            **fields,
        )

    def _advance(self, run_id: str, graph_input: Any, *, fail_on_error: bool = False,
                 failure_code: str = EXECUTION_FAILED, pause_resume: int | None = None, node_replay: int | None = None,
                 node_pending: dict[str, Any] | None = None, node_interrupt: str | None = None) -> RunRecord:
        config = thread_config(run_id, self._recursion_limit, pause_resume=pause_resume, node_replay=node_replay,
                               node_pending=node_pending, node_interrupt=node_interrupt)
        record = self._runs.get(run_id)
        graph = self._graph(record.agent_id)
        try:
            # Spec 122 §1: mọi lời gọi provider trong đoạn (lượt model, rerank của tool, embedding) tính cho run này.
            with self._segment(record), metering_scope(org_id=record.org_id, run_id=record.run_id,
                                                       agent_id=record.agent_id):
                graph.invoke(graph_input, config, durability="sync")
                snapshot = graph.get_state(config)
        except Exception as exc:
            from persistence.lease_fence import LeaseLost, current as current_fence
            # Resume sau reply/kết quả con/tạm dừng (`fail_on_error`): lỗi model/tool → run `execution_failed` ngay, kể cả
            # trong lượt worker (Project Lead 02/10/2026, Q5: bỏ retry + dead letter của Spec 044 §3 mục 8 cho trường hợp
            # này). Mất lease không phải lỗi của run: `LeaseLost` (hoặc fence đã mất) luôn lan ra worker để bỏ lượt.
            # Run con chạy trong lượt của cha (`failure_code = child_crashed`, R-02) đi cùng đường này: cha làm tiếp.
            fence = current_fence()
            if not fail_on_error or isinstance(exc, LeaseLost) or (fence is not None and fence.lost):
                raise
            logger.error("run %s: lượt chạy lỗi (%s) → run failed (%s)", run_id, type(exc).__name__, failure_code,
                         exc_info=exc)
            message = (platform_message("run.child_crashed") if failure_code == CHILD_CRASHED
                       else "Lượt thực thi thất bại. Không tự chạy lại thao tác chưa rõ kết quả.")
            run = self._runs.update(run_id, status="failed", wait_reason=None,
                wait_id=None, wait_revision=None, output=None, failure={"code": failure_code, "message": message})
            if run.parent_run_id:
                # Kết quả tool/con đã có trong checkpoint đi theo kết quả lỗi về cha (không mất phần đã làm).
                self._deliver_to_parent(run, self._checkpoint_values(graph, config))
            return run
        if self._debates is not None and snapshot.values.get("debate"):
            # Lưu vòng/đánh giá/tổng hợp/phân xử trước khi đổi trạng thái run (API đọc bản bền).
            self._debates.save(self._runs.get(run_id), snapshot.values["debate"])
        if self._plans is not None and snapshot.values.get("plan"):
            # Kế hoạch + lần giao việc của từng bước, trước khi đổi trạng thái run (API đọc bản bền).
            self._plans.save(self._runs.get(run_id), snapshot.values["plan"])
        if snapshot.interrupts:
            wait = snapshot.interrupts[0].value
            if wait["wait"] == WAIT_PARENT:
                return self._ask_parent(run_id, wait)
            if wait["wait"] == WAIT_CHILDREN and wait.get("rewait"):
                return self._rewait_children(run_id, wait, snapshot.values)
            if wait["wait"] == WAIT_CHILDREN:
                from task_services.platform import Denied
                try:
                    self._record_assignments(run_id, wait["delegations"])
                except Denied as denied:
                    previous = self._runs.get(run_id)
                    revision = (previous.output or {}).get("access_revision", 0) + 1
                    question = None
                    if self._access_question is not None and getattr(denied, "resource", None):
                        try:
                            question = self._access_question([denied.resource])
                        except Exception:  # câu chờ quyền là phần hiển thị: lỗi thì dùng câu chung
                            logger.warning("run %s: không dựng được câu chờ quyền", run_id, exc_info=True)
                    return self._runs.update(run_id, status="waiting_human", wait_reason="access",
                        wait_id=f"{run_id}:delegation-access:{revision}", wait_revision=revision,
                        output={"question": question or ACCESS_QUESTION, "access_retry": "delegation",
                            "access_revision": revision, "publish_to_conversation": True})
                except InvalidRunState as exc:
                    failure = ({"code": "delegation_key_conflict", "message": str(exc)}
                               if isinstance(exc, DelegationKeyConflict) else
                               {"code": "delegation_not_allowed", "message": "Agent không được giao việc theo tuyến này"})
                    run = self._runs.update(run_id, status="failed", failure=failure)
                    if run.parent_run_id:
                        self._deliver_to_parent(run, snapshot.values)
                    return run
                # P01.6: task điều tra chỉ sinh khi delegation được admit cho agent top-level;
                # chat thường và run bị deny vẫn là run không task.
                if self._task_sink is not None:
                    self._task_sink.ensure_for_run(run_id)
                # Vòng tranh luận (Spec 019): đánh dấu để hết budget cây chỉ dừng vòng này (`_stop_tree`).
                marker = {"debate_round": wait["debate_round"]} if wait.get("debate_round") else None
                run = self._runs.update(run_id, status="waiting_children", output=marker,
                                        **self._seen_guidance(run_id, snapshot.values))
                # Giao việc cho người cần duyệt trước (S5/interaction rule): chưa dispatch gì.
                return self._open_assignment_approval(run_id) or run
            if wait["wait"] == WAIT_HUMAN and wait.get("wait_reason") == WAIT_PROVIDER:
                return self._park_for_provider(run_id, wait)
            if wait["wait"] == WAIT_HUMAN:
                if wait.get("proposal") and self._proposals is None and self._runs.get(run_id).parent_run_id:
                    # Run con chờ duyệt mà không ghi được proposal: không có đường duyệt (fail closed).
                    raise InvalidRunState("coordinator không ghi được proposal của run con")
                if (self._auto_approver is not None and wait.get("wait_reason") == "approval"
                        and wait.get("proposal")):
                    # Spec 054 §7, Spec 091 §3: request `auto` + đường duyệt `auto` → bộ duyệt tự động xét trước. Duyệt
                    # → resume như requester duyệt (cùng decision/effect), không có phiếu; chặn/không kết luận → phiếu
                    # cho requester kèm lý do (bộ duyệt đã ghi proposal, bước ghi dưới đây không ghi lại).
                    review = self._auto_approver.review(self._runs.get(run_id), wait["proposal"])
                    if review is not None and review.approved:
                        return self._resume_auto_approved(run_id, wait["proposal"], review.reason)
                # Lưu wait/proposal trước mọi notify (Spec 003 §5).
                if self._proposals is not None and wait.get("proposal"):
                    self._proposals.record_proposal(self._runs.get(run_id), wait["proposal"])
                wait_id, wait_revision = self._wait_identity(run_id, wait)
                output = {"question": wait["question"]} if wait.get("question") else {}
                if wait.get("question") and wait.get("choices"):
                    # Spec 086: phương án của câu hỏi; API kiểm `choice_answers` của reply theo đúng bản này.
                    output["choices"] = wait["choices"]
                # Proposal duyệt một bước (Phase H) / duyệt kế hoạch (Spec 042) không kèm report của proposal effect.
                is_step = (wait.get("proposal") or {}).get("action") in {STEP_APPROVAL_ACTION, PLAN_APPROVAL_ACTION}
                if snapshot.values.get("report") and not is_step:
                    output["report"] = snapshot.values["report"]
                if self._runs.get(run_id).parent_run_id:
                    output["publish_to_conversation"] = True
                return self._runs.update(
                    run_id,
                    status="waiting_human",
                    wait_reason=wait["wait_reason"],
                    wait_id=wait_id,
                    wait_revision=wait_revision,
                    proposal=wait.get("proposal"),
                    output=output or None,
                    # Spec 055 §6: câu hỏi `ask_member` — người được hỏi trả lời được (cùng requester).
                    **({"wait_addressee": wait["addressee"]} if wait.get("addressee") else {}),
                )
            raise InvalidRunState(f"wait không rõ: {wait['wait']}")
        values = snapshot.values
        output = dict(values.get("result") or {})
        if self._runs.get(run_id).parent_run_id:
            output["publish_to_conversation"] = True
            if values.get("report"):
                output["report"] = values["report"]
        # Spec 049: ghi số chỉ dẫn graph đã đưa vào history; chỉ dẫn tới sau lượt model cuối thành việc tiếp nối khi
        # request xong (`TurnQueue.finish`).
        run = self._runs.update(
            run_id, status=values["status"], output=output or None, failure=values.get("failure"),
            **self._seen_guidance(run_id, values),
        )
        if run.status == "failed" and (run.failure or {}).get("code") == TREE_BUDGET_EXCEEDED:
            # Hết budget của cả cây: dừng mọi run còn mở trong cây (Spec 015 §2, Q15.13).
            self._stop_tree(run, run.failure)
        if run.parent_run_id and run.status in TERMINAL:
            self._deliver_to_parent(run, values)
        return run

    def _resume_auto_approved(self, run_id: str, proposal: dict[str, Any], reason: str) -> RunRecord:
        """Bộ duyệt tự động đã ghi decision approve thay requester (Spec 054 §7): resume graph đúng như `decide`, không qua
        `waiting_human` (không có phiếu/thông báo). Run giữ proposal để API đọc được phiếu đã tự duyệt."""
        payload = DecisionInput(choice="approve", proposal_revision=int(proposal["revision"]),
                                comment=reason or None).model_dump(mode="json")
        self._runs.update(run_id, proposal=proposal, last_decision=payload)
        return self._advance(run_id, Command(resume=payload))

    def _park_for_provider(self, run_id: str, wait: dict[str, Any]) -> RunRecord:
        """Run chờ provider (Spec 051 §3): `waiting_human/provider_backoff` + `resume_after`; không message, không thông
        báo, không vào "Cần xử lý". Run cha giữ `waiting_children`; cây ở điểm ổn định → worker nhả lease, request giữ
        slot hội thoại. `output.provider_backoff.pause_revision`: lần dừng dùng khi requester tạm dừng lúc run đang chờ."""
        delay = float(wait.get("retry_after_seconds") or 0)
        try:
            resume_after = datetime.fromisoformat(str(wait["retry_at"]))
        except (KeyError, TypeError, ValueError):
            resume_after = datetime.now(timezone.utc) + timedelta(seconds=delay)
        output: dict[str, Any] = {"provider_backoff": {"pause_revision": wait.get("pause_revision"),
                                                       "node_seq": wait.get("node_seq")}}
        if self._runs.get(run_id).parent_run_id:
            output["publish_to_conversation"] = True  # event `run.status_changed` cho web (không có message)
        logger.warning("run %s chờ provider tới %s (%s)", run_id, resume_after.isoformat(), wait.get("error"))
        return self._runs.update(run_id, status="waiting_human", wait_reason=WAIT_PROVIDER, wait_id=wait["wait_id"],
                                 wait_revision=int(wait["wait_revision"]), proposal=None, output=output,
                                 resume_after=resume_after)

    def _segment(self, run: RunRecord):
        if self._budget is None:
            return nullcontext()
        return self._budget.segment(run.run_id, agent_id=run.agent_id)

    def _deliver_to_parent(self, run: RunRecord, values: dict[str, Any]) -> None:
        """Kết quả con cho cha (Q15.12): summary + citation của con + evidence thô của cả nhánh con.

        Evidence gồm kết quả tool của chính run con (kể cả corpus full_context nạp đầu run) và của
        mọi nhánh bên dưới, để cha cite được đúng lineage; ID không được trả về trong cây bị từ chối.
        """
        parent = self._runs.get(run.parent_run_id)
        assignment = next(item for item in self._assignments.list_for_parent(parent.run_id)
                          if item.child_run_id == run.run_id)
        descendants = [ChildResult.model_validate(item) for item in values.get("child_results", {}).values()]
        self.deliver_child_result(self._child_result(
            assignment, status=run.status,
            summary=(run.output or {}).get("summary"),
            citations=list((run.output or {}).get("citations", [])),
            metrics_results=[*values.get("metrics_results", []),
                             *(result for child in descendants for result in child.metrics_results)],
            knowledge_results=[*values.get("knowledge_results", []),
                               *(result for child in descendants for result in child.knowledge_results)],
            tool_results=[*values.get("tool_results", []),
                          *(result for child in descendants for result in child.tool_results)],
            failure=FailureInfo.model_validate(run.failure) if run.failure else None,
            # Spec 036: nhánh con dừng sớm vẫn trả phần đã có như kết quả thường, kèm lý do; cha làm tiếp.
            partial=(run.output or {}).get("partial") if run.status == "succeeded" else None,
            # Spec 041: report của con là phần cô đọng run cha thấy (evidence thô vẫn đi kèm để kiểm nguồn).
            report=scoped_report((run.output or {}).get("report"), (run.output or {}).get("citations", []))
            if run.status == "succeeded" else None,
            # Spec 052 B3: file của cây con kèm lời gọi + mốc, do platform dựng từ `run_files`.
            files=self._child_files(run.run_id),
            requester_guidance=requester_guidance(values.get("history", [])),
            # R-04: nguồn history con đã cite (SourceRef đầy đủ, do `complete` của con lọc theo citation).
            history_sources=list((run.output or {}).get("history_sources", [])),
        ))

    def _child_files(self, run_id: str) -> list[ChildFileRef]:
        if self._child_files_of is None:
            return []
        try:
            return [ChildFileRef.model_validate(item) for item in self._child_files_of(run_id)]
        except Exception:  # noqa: BLE001 — file của con là phần view; lỗi đọc không chặn kết quả con
            logger.warning("run %s: không đọc được file của cây con", run_id, exc_info=True)
            return []

    def _debate_moderator_above(self, run: RunRecord) -> RunRecord | None:
        """Run moderator gần nhất phía trên `run` đang chờ một vòng tranh luận (Spec 019), nếu có."""
        seen = {run.run_id}
        current = run
        while current.parent_run_id and current.parent_run_id not in seen:
            seen.add(current.parent_run_id)
            current = self._runs.get(current.parent_run_id)
            if current.status == "waiting_children" and (current.output or {}).get("debate_round"):
                return current
        return None

    def _stop_debate_round(self, moderator: RunRecord, run: RunRecord, failure: dict[str, Any]) -> None:
        """Hết budget cây trong một vòng tranh luận: dừng các nhánh của vòng, giữ moderator để nó kết thúc
        tranh luận với phần đã có và ghi hạn chế (Spec 019 §2), không treo.

        Participant đang chờ (human/children) bị đánh dấu `failed` và kết quả lỗi được giao cho moderator
        ngay; participant đang chạy tự dừng ở lượt model kế tiếp (budget đã hết) và tự giao kết quả, nên
        mỗi assignment chỉ nhận đúng một kết quả. Run sâu hơn bị đánh dấu `failed` như `_stop_tree`.
        """
        pending = [item.child_run_id for item in self._assignments.list_for_parent(moderator.run_id) if item.child_run_id]
        visited: set[str] = set()
        while pending:
            current_id = pending.pop()
            if current_id in visited:
                continue
            visited.add(current_id)
            try:
                current = self._runs.get(current_id)
            except KeyError:
                continue  # assignment đã ghi nhưng child run chưa được tạo
            pending.extend(item.child_run_id for item in self._assignments.list_for_parent(current_id)
                           if item.child_run_id)
            if current_id == run.run_id or current.status in TERMINAL:
                continue
            direct = current.parent_run_id == moderator.run_id
            if direct and current.status == "running":
                continue
            stopped = self._runs.update(current_id, expected_status=_OPEN_STATES,
                                        status="failed", wait_reason=None, wait_id=None, wait_revision=None,
                                        failure=failure)
            if stopped is not None and direct:
                self._deliver_to_parent(stopped, {})

    def _stop_tree(self, run: RunRecord, failure: dict[str, Any]) -> None:
        """Đánh dấu `failed` mọi run chưa kết thúc trong cây chứa `run` (từ run gốc xuống).

        Duyệt bằng store hiện có: lên run gốc theo `parent_run_id`, xuống con theo assignment. CAS
        theo status nên run vừa kết thúc ở luồng khác không bị ghi đè; human task do các run đó giao
        bị hủy khi run đổi sang `failed` (store). Run cha dừng trước nên kết quả con giao sau đó không
        resume ai. Run nằm trong một vòng tranh luận: chỉ dừng vòng đó (`_stop_debate_round`).
        """
        moderator = self._debate_moderator_above(run)
        if moderator is not None:
            self._stop_debate_round(moderator, run, failure)
            return
        root = run
        seen = {root.run_id}
        while root.parent_run_id and root.parent_run_id not in seen:
            seen.add(root.parent_run_id)
            root = self._runs.get(root.parent_run_id)
        pending = [root.run_id]
        visited: set[str] = set()
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            if current != run.run_id:
                self._runs.update(current, expected_status=_OPEN_STATES,
                                  status="failed", wait_reason=None, wait_id=None, wait_revision=None,
                                  failure=failure)
            pending.extend(item.child_run_id for item in self._assignments.list_for_parent(current)
                           if item.child_run_id)

    def _wait_identity(self, run_id: str, wait: dict[str, Any]) -> tuple[str, int]:
        """(wait_id, wait_revision) bền cho lần chờ human này.

        Wait approval trùng với proposal đang chờ nên dùng luôn proposal_id/revision; wait khác
        (ví dụ input) lấy ID từ interrupt nếu graph có khai, nếu không thì sinh mới. Giá trị này
        chỉ để đối chiếu, không phải quyền: API vẫn kiểm membership + policy trước khi ghi.
        """
        proposal = wait.get("proposal")
        if wait.get("wait_id"):
            return str(wait["wait_id"]), int(wait.get("wait_revision", 1))
        if proposal:
            return str(proposal["proposal_id"]), int(proposal["revision"])
        return self._new_id("wait"), 1

    def _record_assignments(self, parent_run_id: str, delegations: list[dict[str, Any]]) -> None:
        parent = self._runs.get(parent_run_id)
        for raw in delegations:
            item = DelegationRequest.model_validate(raw)
            admission = self._human_tasks.admit(parent, item) if self._human_tasks is not None else None
            if admission is not None:
                if admission.requires_approval and self._proposals is None:
                    raise InvalidRunState("coordinator không ghi được proposal duyệt giao việc")
                # Human task: không có child run/scope con; quyền của người nhận là của chính họ.
                self._create_assignment(
                    AssignmentRecord(
                        assignment_id=self._new_id("asg"),
                        org_id=parent.org_id,
                        parent_run_id=parent_run_id,
                        child_run_id=None,
                        delegation_key=item.delegation_key,
                        target_agent_id=item.target_agent_id,
                        objective=item.objective,
                        input_refs=item.input_refs,
                        allowed_scope_ref=parent.scope_ref,
                        assignee_kind="user",
                        status="pending_approval" if admission.requires_approval else "pending_dispatch",
                    )
                )
                continue
            allowed = self._delegates.get(parent.agent_id, ()) if self._delegates is not None else None
            if allowed is not None and item.target_agent_id not in allowed:
                raise InvalidRunState(f"delegation target không được cấu hình: {item.target_agent_id}")
            if item.target_agent_id in self._disabled:
                # Agent bị tắt bị ẩn khỏi danh sách delegate lúc chạy (Spec 014 §3).
                raise InvalidRunState(f"delegation target đang bị tắt: {item.target_agent_id}")
            ancestor = parent
            while True:
                if ancestor.agent_id == item.target_agent_id:
                    raise InvalidRunState("delegation cycle không được phép")
                if not ancestor.parent_run_id:
                    break
                ancestor = self._runs.get(ancestor.parent_run_id)
            # Scope do Coordination dẫn xuất; fallback giữ scope cha, không tin scope do model đề xuất.
            allowed_scope_ref = (
                self._child_scopes.narrow(parent, target_agent_id=item.target_agent_id)
                if self._child_scopes is not None
                else parent.scope_ref
            )
            reference, thread_root = self._continuation(parent, item)
            self._create_assignment(
                AssignmentRecord(
                    assignment_id=self._new_id("asg"),
                    org_id=parent.org_id,
                    parent_run_id=parent_run_id,
                    child_run_id=self._new_id("run"),
                    delegation_key=item.delegation_key,
                    target_agent_id=item.target_agent_id,
                    objective=item.objective,
                    input_refs=item.input_refs,
                    allowed_scope_ref=allowed_scope_ref,
                    reference_assignment_ids=reference,
                    thread_root_id=thread_root,
                )
            )

    def _continuation(self, parent: RunRecord, item: DelegationRequest) -> tuple[list[str], str | None]:
        """Spec 066 §2: `continue_task` đã được graph kiểm trước khi giao (sai → model sửa); ở đây kiểm lại phần cứng
        (việc đã xong của cùng agent đích, cùng agent giao, cùng hội thoại, cùng requester) và lỗi thì giao như việc mới —
        ngữ cảnh sạch, không mang nội dung việc kia. Trả (`reference_assignment_ids`, `thread_root_id`)."""
        if not item.continue_task:
            return [], None
        try:
            old = self._assignments.get(item.continue_task)
            owner = self._runs.get(old.parent_run_id)
        except KeyError:
            old = owner = None
        if (old is None or owner is None or old.org_id != parent.org_id or old.assignee_kind != "agent"
                or old.target_agent_id != item.target_agent_id or old.status != "completed"
                or owner.agent_id != parent.agent_id or not parent.conversation_id
                or owner.conversation_id != parent.conversation_id or owner.initiator_id != parent.initiator_id):
            logger.warning("run %s: continue_task %s không hợp lệ lúc ghi assignment; giao như việc mới",
                           parent.run_id, item.continue_task)
            return [], None
        return [old.assignment_id], old.thread_root_id or old.assignment_id

    def _create_assignment(self, record: AssignmentRecord) -> AssignmentRecord:
        """Ghi assignment, idempotent theo (org, run cha, delegation_key) chỉ khi cùng nội dung: ghi lại đúng lượt delegate
        (retry sau wait access, chạy lại sau crash) trả bản đã có; cùng key khác người nhận/objective/input là
        `DelegationKeyConflict` (Spec 003 §2), không âm thầm dùng assignment hay kết quả cũ (D-1, audit 01/10)."""
        stored = self._assignments.create(record)
        if (stored.assignee_kind, stored.target_agent_id, stored.objective, list(stored.input_refs)) != (
                record.assignee_kind, record.target_agent_id, record.objective, list(record.input_refs)):
            raise DelegationKeyConflict(
                f"delegation_key {record.delegation_key} đã dùng cho việc khác trong run {record.parent_run_id}")
        return stored
