"""Coordination trong-process: start run, ghi assignment, dispatch child, resume parent.

Store là Protocol; bản PostgreSQL, queue FIFO, authorization, SSE và
timeout/retry/budget thuộc task khác (T08 còn mở).
"""

import uuid
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from langgraph.types import Command
from pydantic import BaseModel, ConfigDict

from harness.coordination.graphs import ACCESS_QUESTION, WAIT_CHILDREN, WAIT_HUMAN, thread_config
from harness.runtime.types import ChildResult, DecisionInput, DelegationRequest, FailureInfo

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
    child_run_id: str
    delegation_key: str
    target_agent_id: str
    objective: str
    input_refs: list[str]
    allowed_scope_ref: str
    status: Literal["pending_dispatch", "dispatched", "completed"] = "pending_dispatch"
    result: dict[str, Any] | None = None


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
        if run.agent_id in self._specialists and run.agent_id != self._agent_id:
            assignment = next(item for item in self._assignments.list_for_parent(run.parent_run_id)
                              if item.child_run_id == run.run_id)
            return self._advance_specialist(assignment, graph_input, fail_on_error=True)
        return self._advance(run_id, graph_input, fail_on_error=True)

    def retry_from_checkpoint(self, run_id: str) -> RunRecord:
        """Chạy tiếp run đang dở từ checkpoint cuối (ví dụ sau crash giữa node)."""
        run = self._runs.get(run_id)
        if run.status != "running":
            raise InvalidRunState(f"run {run_id} không ở running (status={run.status})")
        return self._advance(run_id, None)

    # --- Child runs ---

    def dispatch_pending(self, parent_run_id: str) -> None:
        if self._runs.get(parent_run_id).status != "waiting_children":
            return  # Admission thiếu quyền: chưa dispatch các assignment ghi một phần.
        for assignment in self._assignments.list_for_parent(parent_run_id):
            if assignment.status == "pending_dispatch":
                self.dispatch(assignment.assignment_id)

    def dispatch(self, assignment_id: str) -> None:
        assignment = self._assignments.get(assignment_id)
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
        config = thread_config(assignment.child_run_id)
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
            if wait.get("wait") != WAIT_HUMAN or wait.get("wait_reason") != "access":
                raise InvalidRunState("Specialist interrupt không được hỗ trợ")
            wait_id, revision = self._wait_identity(assignment.child_run_id, wait)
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
                support_request=[DelegationRequest(**item) for item in body.get("support_request", [])],
            )
        self.deliver_child_result(result)
        return run

    def deliver_child_result(self, result: ChildResult) -> bool:
        """Ghi kết quả theo assignment_id; chỉ resume parent khi đủ mọi assignment."""
        if not self._assignments.record_result(result.assignment_id, result.model_dump(mode="json")):
            return False
        parent_run_id = self._assignments.get(result.assignment_id).parent_run_id
        siblings = self._assignments.list_for_parent(parent_run_id)
        if any(item.result is None for item in siblings):
            return True
        if self._runs.update(parent_run_id, expected_status={"waiting_children"}, status="running") is None:
            return True  # parent đã được resume
        self._advance(parent_run_id, Command(resume={item.assignment_id: item.result for item in siblings}), fail_on_error=True)
        self.dispatch_pending(parent_run_id)
        return True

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
        config = thread_config(run_id)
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
                return self._runs.update(run_id, status="waiting_children", output=None)
            if wait["wait"] == WAIT_HUMAN:
                # Lưu wait/proposal trước mọi notify (Spec 003 §5).
                if self._proposals is not None and wait.get("proposal"):
                    self._proposals.record_proposal(self._runs.get(run_id), wait["proposal"])
                wait_id, wait_revision = self._wait_identity(run_id, wait)
                output = {"question": wait["question"]} if wait.get("question") else {}
                if snapshot.values.get("report"):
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
