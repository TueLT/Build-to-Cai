"""Coordination trong-process: start run, ghi assignment, dispatch child, resume parent.

Store là Protocol; bản PostgreSQL, queue FIFO, authorization, SSE và
timeout/retry thuộc task khác (T08 còn mở).

Assignment (Spec 009 §3) là một cơ chế cho hai loại người nhận:

- agent: child run + graph của agent nhận (như trước);
- con người (human task): port `HumanAssignmentPort` kiểm quyền/rule và tạo task cho người nhận;
  run cha chờ như chờ child, kết quả người nhận gửi đi qua `deliver_child_result`. Giao việc
  ngoài chuỗi requester (S5) hoặc theo interaction rule cần duyệt thì assignment ở
  `pending_approval` và run cha chờ approval trước khi task được tạo.

Assignment `pending_dispatch` của cùng run cha được dispatch song song, giới hạn bởi
`dispatch_concurrency` (Spec 009 §6).
"""

import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict

from harness.coordination.graphs import ACCESS_QUESTION, WAIT_CHILDREN, WAIT_HUMAN, thread_config
from harness.runtime.messages import platform_message
from harness.runtime.types import (
    STEP_APPROVAL_ACTION, ChildResult, DecisionInput, DelegationRequest, EffectPayload, FailureInfo, HumanTaskResult,
    Proposal,
)

# Action của proposal duyệt giao việc cho người (không trùng effect_type của Template: có dấu chấm).
HUMAN_TASK_ACTION = "assignment.human_task"
_APPROVAL_SUFFIX = ":approval"

RunState = Literal["running", "waiting_children", "waiting_human", "succeeded", "failed"]
TERMINAL: frozenset[str] = frozenset({"succeeded", "failed"})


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


class InvalidRunState(Exception):
    pass


class StaleProposalRevision(Exception):
    pass


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class Coordinator:
    """Điều phối run coordinator và child run của specialist.

    Coordinator graph và specialist graph dùng chung checkpointer được inject,
    nhưng mỗi run là một thread riêng.
    """

    def __init__(
        self,
        *,
        coordinator_agent_id: str,
        coordinator_graph: Any,
        specialist_graphs: Mapping[str, Any],
        runs: RunStore,
        assignments: AssignmentStore,
        proposals: ProposalRecorder | None = None,
        child_scopes: ChildScopeFactory | None = None,
        new_id: Callable[[str], str] = _new_id,
        nested_coordinators: Mapping[str, "Coordinator"] | None = None,
        allowed_delegate_agent_ids: tuple[str, ...] | None = None,
        task_sink: InvestigationTaskSink | None = None,
        human_tasks: HumanAssignmentPort | None = None,
        dispatch_concurrency: int = 1,
        recursion_limit: int | None = None,
        investigate_gate: bool = False,
    ) -> None:
        self._agent_id = coordinator_agent_id
        self._graph = coordinator_graph
        self._specialists = dict(specialist_graphs)
        self._runs = runs
        self._assignments = assignments
        self._proposals = proposals
        self._child_scopes = child_scopes
        self._new_id = new_id
        self._nested = nested_coordinators if nested_coordinators is not None else {}
        self._allowed_targets = allowed_delegate_agent_ids
        self._task_sink = task_sink
        self._human_tasks = human_tasks
        self._dispatch_concurrency = max(1, dispatch_concurrency)
        self._recursion_limit = recursion_limit
        # Cổng điều tra chỉ áp cho run gốc (start_run), không cho run con được dispatch.
        self._investigate_gate = investigate_gate

    # --- Parent run ---

    def owns_specialist(self, agent_id: str) -> bool:
        return agent_id in self._specialists and agent_id not in self._nested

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
    ) -> RunRecord:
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
        state = {
            "run_id": run.run_id,
            "agent_id": run.agent_id,
            "task_id": task_id,
            "objective": objective,
            "input_refs": input_refs or [],
            "scope_ref": scope_ref,
            "history": history or [],
            "investigate_gate": self._investigate_gate,
        }
        return self._advance(run.run_id, state)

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
        if self._is_child_specialist(run):
            # Specialist con chờ duyệt một bước (Phase H): resume graph specialist rồi trả kết quả cho cha.
            return self._advance_specialist(self._assignment_of(run), Command(resume=payload), fail_on_error=True)
        return self._advance(run_id, Command(resume=payload))

    def reply(self, run_id: str, *, wait_id: str, wait_revision: int, actor_id: str, text: str) -> RunRecord:
        """Worker gọi sau khi reply đã commit và kiểm lại quyền hiện hành."""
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
        graph_input = Command(resume={"actor_id": actor_id, "text": text})
        if self._is_child_specialist(run):
            return self._advance_specialist(self._assignment_of(run), graph_input, fail_on_error=True)
        return self._advance(run_id, graph_input, fail_on_error=True)

    def _is_child_specialist(self, run: RunRecord) -> bool:
        return run.agent_id in self._specialists and run.agent_id != self._agent_id and run.parent_run_id is not None

    def _assignment_of(self, run: RunRecord) -> AssignmentRecord:
        return next(item for item in self._assignments.list_for_parent(run.parent_run_id)
                    if item.child_run_id == run.run_id)

    def retry_from_checkpoint(self, run_id: str) -> RunRecord:
        """Chạy tiếp run đang dở từ checkpoint cuối (ví dụ sau crash giữa node)."""
        run = self._runs.get(run_id)
        if run.status != "running":
            raise InvalidRunState(f"run {run_id} không ở running (status={run.status})")
        return self._advance(run_id, None)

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
            futures = [pool.submit(self.dispatch, assignment_id) for assignment_id in pending]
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
        nested = self._nested.get(assignment.target_agent_id)
        graph = self._specialists.get(assignment.target_agent_id)
        if graph is None and nested is None:
            self.deliver_child_result(
                self._child_result(
                    assignment,
                    status="failed",
                    failure=FailureInfo(code="unknown_target_agent", message=assignment.target_agent_id),
                )
            )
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
        if nested is not None:
            nested._advance(child.run_id, {
                "run_id": child.run_id, "agent_id": child.agent_id, "task_id": child.task_id,
                "objective": child.objective, "input_refs": assignment.input_refs,
                "scope_ref": child.scope_ref, "history": [],
            })
            nested.dispatch_pending(child.run_id)
            return
        self._advance_specialist(assignment,
            {
                "run_id": assignment.child_run_id,
                "agent_id": assignment.target_agent_id,
                "objective": assignment.objective,
                "input_refs": assignment.input_refs,
                "scope_ref": assignment.allowed_scope_ref,
            })

    def _advance_specialist(self, assignment: AssignmentRecord, graph_input: Any, *, fail_on_error: bool = False) -> RunRecord:
        graph = self._specialists[assignment.target_agent_id]
        config = thread_config(assignment.child_run_id, self._recursion_limit)
        try:
            graph.invoke(graph_input, config, durability="sync")
            snapshot = graph.get_state(config)
        except Exception:
            if not fail_on_error:
                raise
            # Reply đã claim run và xóa wait: phải ghi trạng thái bền, không để run kẹt
            # running. Không tự replay tool có thể đã tạo effect trước khi exception.
            failure = FailureInfo(code="execution_failed",
                message="Lượt thực thi thất bại. Không tự chạy lại thao tác chưa rõ kết quả.")
            run = self._runs.update(assignment.child_run_id, status="failed", wait_reason=None,
                wait_id=None, wait_revision=None, output=None, failure=failure.model_dump(mode="json"))
            self.deliver_child_result(self._child_result(assignment, status="failed", failure=failure))
            return run
        if snapshot.interrupts:
            wait = snapshot.interrupts[0].value
            if wait.get("wait") != WAIT_HUMAN or wait.get("wait_reason") not in {"access", "approval"}:
                raise InvalidRunState("Specialist interrupt không được hỗ trợ")
            wait_id, revision = self._wait_identity(assignment.child_run_id, wait)
            if wait["wait_reason"] == "approval":
                # Duyệt một bước (Phase H): lưu proposal trước khi run chờ (Spec 003 §5). Người duyệt
                # là requester (initiator của run con = run gốc); run cha vẫn chờ children.
                if self._proposals is None:
                    raise InvalidRunState("coordinator không ghi được proposal duyệt bước của specialist")
                self._proposals.record_proposal(self._runs.get(assignment.child_run_id), wait["proposal"])
                return self._runs.update(assignment.child_run_id, status="waiting_human", wait_reason="approval",
                    wait_id=wait_id, wait_revision=revision, proposal=wait["proposal"],
                    output={"question": wait.get("question"), "publish_to_conversation": True})
            return self._runs.update(assignment.child_run_id, status="waiting_human", wait_reason="access",
                wait_id=wait_id, wait_revision=revision, output={"question": ACCESS_QUESTION,
                    "publish_to_conversation": True})
        values = snapshot.values
        run = self._runs.update(
            assignment.child_run_id, status=values["status"], output=values.get("result"), failure=values.get("failure")
        )
        if values["status"] == "failed":
            result = self._child_result(assignment, status="failed", failure=FailureInfo(**values["failure"]))
        else:
            body = values["result"]
            result = self._child_result(
                assignment,
                status=body["status"],
                summary=body.get("summary"),
                metrics_results=values.get("metrics_results", []),
                knowledge_results=values.get("knowledge_results", []),
                tool_results=values.get("tool_results", []),
                support_request=[DelegationRequest(**item) for item in body.get("support_request", [])],
            )
        self.deliver_child_result(result)
        return run

    def deliver_child_result(self, result: ChildResult) -> bool:
        """Ghi kết quả theo assignment_id; chỉ resume parent khi đủ mọi assignment.

        Dùng chung cho child run của agent và kết quả human task (worker gọi sau khi người nhận
        gửi kết quả hoặc requester hủy, S4).
        """
        if not self._assignments.record_result(result.assignment_id, result.model_dump(mode="json")):
            return False
        self._resume_if_complete(self._assignments.get(result.assignment_id).parent_run_id)
        return True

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

    # --- Internal ---

    def _child_result(self, assignment: AssignmentRecord, **fields: Any) -> ChildResult:
        return ChildResult(
            assignment_id=assignment.assignment_id,
            delegation_key=assignment.delegation_key,
            child_run_id=assignment.child_run_id,
            agent_id=assignment.target_agent_id,
            **fields,
        )

    def _advance(self, run_id: str, graph_input: Any, *, fail_on_error: bool = False) -> RunRecord:
        config = thread_config(run_id, self._recursion_limit)
        try:
            self._graph.invoke(graph_input, config, durability="sync")
            snapshot = self._graph.get_state(config)
        except Exception:
            if not fail_on_error:
                raise
            run = self._runs.update(run_id, status="failed", wait_reason=None,
                wait_id=None, wait_revision=None, output=None, failure={"code": "execution_failed",
                    "message": "Lượt thực thi thất bại. Không tự chạy lại thao tác chưa rõ kết quả."})
            if run.parent_run_id:
                self._deliver_to_parent(run, {})
            return run
        if snapshot.interrupts:
            wait = snapshot.interrupts[0].value
            if wait["wait"] == WAIT_CHILDREN:
                from task_services.platform import Denied
                try:
                    self._record_assignments(run_id, wait["delegations"])
                except Denied:
                    previous = self._runs.get(run_id)
                    revision = (previous.output or {}).get("access_revision", 0) + 1
                    return self._runs.update(run_id, status="waiting_human", wait_reason="access",
                        wait_id=f"{run_id}:delegation-access:{revision}", wait_revision=revision,
                        output={"question": ACCESS_QUESTION, "access_retry": "delegation",
                            "access_revision": revision, "publish_to_conversation": True})
                except InvalidRunState:
                    run = self._runs.update(run_id, status="failed", failure={
                        "code": "delegation_not_allowed", "message": "Agent không được giao việc theo tuyến này"})
                    if run.parent_run_id:
                        self._deliver_to_parent(run, snapshot.values)
                    return run
                # P01.6: task điều tra chỉ sinh khi delegation được admit cho agent top-level;
                # chat thường và run bị deny vẫn là run không task.
                if self._task_sink is not None:
                    self._task_sink.ensure_for_run(run_id)
                run = self._runs.update(run_id, status="waiting_children", output=None)
                # Giao việc cho người cần duyệt trước (S5/interaction rule): chưa dispatch gì.
                return self._open_assignment_approval(run_id) or run
            if wait["wait"] == WAIT_HUMAN:
                # Lưu wait/proposal trước mọi notify (Spec 003 §5).
                if self._proposals is not None and wait.get("proposal"):
                    self._proposals.record_proposal(self._runs.get(run_id), wait["proposal"])
                wait_id, wait_revision = self._wait_identity(run_id, wait)
                output = {"question": wait["question"]} if wait.get("question") else {}
                # Proposal duyệt một bước (Phase H) không kèm report của proposal effect.
                is_step = (wait.get("proposal") or {}).get("action") == STEP_APPROVAL_ACTION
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
                )
            raise InvalidRunState(f"wait không rõ: {wait['wait']}")
        values = snapshot.values
        output = dict(values.get("result") or {})
        if self._runs.get(run_id).parent_run_id:
            output["publish_to_conversation"] = True
            if values.get("report"):
                output["report"] = values["report"]
        run = self._runs.update(
            run_id, status=values["status"], output=output or None, failure=values.get("failure")
        )
        if run.parent_run_id and run.status in TERMINAL:
            self._deliver_to_parent(run, values)
        return run

    def _deliver_to_parent(self, run: RunRecord, values: dict[str, Any]) -> None:
        parent = self._runs.get(run.parent_run_id)
        owner = self._nested.get(parent.agent_id)
        if owner is None:
            raise InvalidRunState(f"không resolve được parent coordinator {parent.agent_id}")
        assignment = next(item for item in self._assignments.list_for_parent(parent.run_id)
                          if item.child_run_id == run.run_id)
        descendants = [ChildResult.model_validate(item) for item in values.get("child_results", {}).values()]
        owner.deliver_child_result(self._child_result(
            assignment, status=run.status,
            summary=(run.output or {}).get("summary"),
            metrics_results=[result for child in descendants for result in child.metrics_results],
            # Kèm corpus full_context coordinator con đã nạp đầu run để parent cite được đúng lineage.
            knowledge_results=[*values.get("knowledge_results", []),
                               *(result for child in descendants for result in child.knowledge_results)],
            tool_results=[result for child in descendants for result in child.tool_results],
            failure=FailureInfo.model_validate(run.failure) if run.failure else None,
        ))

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
                self._assignments.create(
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
            if self._allowed_targets is not None and item.target_agent_id not in self._allowed_targets:
                raise InvalidRunState(f"delegation target không được cấu hình: {item.target_agent_id}")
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
            self._assignments.create(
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
                )
            )
