"""Graph coordinator và specialist; mỗi run chạy trên thread riêng (thread_id = run_id).

Node chứa interrupt không có side effect trước interrupt, vì LangGraph chạy lại
node từ đầu khi resume. Model call và effect nằm ở node riêng. State chỉ giữ
dict JSON để checkpoint không phụ thuộc class Python.
"""

from collections.abc import Sequence
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from harness.runtime.checks import collect_source_ids, find_evidence_violations, report_violations
from harness.runtime.effects import EffectCatalogPort, check_effect_proposal
from harness.runtime.evidence_rules import EvidenceRuleSpec, evaluate_rules, returned_sources
from harness.runtime.messages import platform_message
from harness.runtime.ports import (
    ConnectorToolPort, ContextKnowledgePort, EffectPort, KnowledgePort, MetricsPort, ModelPort,
    RetrievalApprovalPort, ToolDrift,
)
from harness.runtime.step_approval import (
    action_key, build_step_proposal, decision_feedback, is_rejected, step_wait,
)
from harness.runtime.types import (
    OUTCOME_ADAPTER,
    ChildResult,
    DecisionInput,
    DelegateOutcome,
    EffectRequest,
    FailureOutcome,
    FinalOutcome,
    HumanRequestOutcome,
    KnowledgeResult,
    ModelContext,
    Proposal,
    Report,
    StepApprovalOutcome,
    ToolCallOutcome,
    ToolRequestOutcome,
)

RunStatus = Literal["running", "succeeded", "failed"]

WAIT_CHILDREN = "waiting_children"
WAIT_HUMAN = "waiting_human"
ACCESS_QUESTION = "Tác vụ đang thiếu quyền truy cập. Vui lòng nhờ người có thẩm quyền xử lý quyền, rồi trả lời để kiểm tra lại. Phản hồi này không tự cấp quyền."

# Output có claim không nguồn được trả lại model sửa đúng 1 lần (Project Lead duyệt 19/09, T08).
MAX_EVIDENCE_REPAIRS = 1


def thread_config(run_id: str, recursion_limit: int | None = None) -> dict[str, Any]:
    """Mỗi run là một LangGraph thread riêng: thread_id = run_id (P03.1).

    `recursion_limit` (số superstep mỗi lượt invoke) đặt theo loop budget, xem `recursion_limit_for`.
    """
    config: dict[str, Any] = {"configurable": {"thread_id": run_id}}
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
    """Outcome thay cho lượt model vượt budget; route sang node `fail` như failure của model."""
    return FailureOutcome(code="loop_budget_exceeded",
                          message=platform_message("run.loop_budget_exceeded", limit=str(limit))).model_dump(mode="json")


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


def _call_model(model: ModelPort, context: ModelContext) -> dict[str, Any]:
    outcome = OUTCOME_ADAPTER.validate_python(model.decide(context))
    return outcome.model_dump(mode="json")


def _model_step(model: ModelPort, state: dict[str, Any], context: ModelContext,
                max_model_steps: int | None) -> dict[str, Any]:
    """Một lượt model trong budget (B4), chặn làm lại hành động đã bị từ chối (Phase H).

    Model trả đúng tool/giao việc mà người duyệt đã từ chối (hoặc yêu cầu sửa) trong run → gọi lại
    một lần kèm feedback; vẫn lặp lại thì outcome thành failure `step_rejected`, hành động không
    chạy. Xin duyệt lại (`step_approval`) không bị chặn.
    """
    used = state.get("model_steps", 0)
    if max_model_steps is not None and used >= max_model_steps:
        return {"last_outcome": budget_exceeded(max_model_steps)}
    outcome, used = _call_model(model, context), used + 1
    rejected = state.get("rejected_actions", [])
    if rejected and is_rejected(outcome, rejected):
        if max_model_steps is not None and used >= max_model_steps:
            return {"last_outcome": budget_exceeded(max_model_steps), "model_steps": used}
        notice = platform_message("step.rejected_retry")
        feedback = f"{context.feedback}\n{notice}" if context.feedback else notice
        outcome, used = _call_model(model, context.model_copy(update={"feedback": feedback})), used + 1
        if is_rejected(outcome, rejected):
            outcome = FailureOutcome(code="step_rejected", message=notice).model_dump(mode="json")
    return {"last_outcome": outcome, "model_steps": used}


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


# --- Coordinator ---


class CoordinatorState(TypedDict, total=False):
    run_id: str
    agent_id: str
    task_id: str | None
    objective: str
    input_refs: list[str]
    scope_ref: str
    history: list[dict[str, str]]
    last_outcome: dict[str, Any] | None
    child_results: dict[str, dict[str, Any]]
    # Corpus full_context nạp đầu run; được cite như kết quả con.
    knowledge_results: list[dict[str, Any]]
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
    repair_feedback: str | None
    access_revision: int
    access_retry: str
    # Cổng điều tra (Spec 009 §6): chỉ run gốc được Coordinator bật khi Template khai.
    investigate_gate: bool
    investigate_confirmed: bool
    # Loop budget (B4): số lượt gọi model đã dùng trong run.
    model_steps: int
    # Duyệt một bước (Phase H): proposal `step.approval` đang/đã chờ, decision, hành động bị từ chối.
    step_proposal: dict[str, Any] | None
    step_decision: dict[str, Any] | None
    step_pending: bool
    step_seq: int
    rejected_actions: list[str]


def _repair_or_fail(state: CoordinatorState, violations: list[str], code: str = "unsupported_claim") -> dict[str, Any]:
    message = "; ".join(violations)
    used = state.get("evidence_repairs", 0)
    if used < MAX_EVIDENCE_REPAIRS:
        return {"repair_feedback": message, "evidence_repairs": used + 1}
    return _failed(code, message)


def _child_results(state: CoordinatorState) -> dict[str, ChildResult]:
    return {
        key: ChildResult.model_validate(value)
        for key, value in state.get("child_results", {}).items()
    }


def _own_knowledge(state: dict[str, Any]) -> list[KnowledgeResult]:
    return [KnowledgeResult.model_validate(item) for item in state.get("knowledge_results", [])]


def _known_source_ids(state: CoordinatorState) -> set[str]:
    """Source trả về trong run: kết quả con + context nạp đầu run của chính coordinator."""
    own = {item.source_ref.source_id for result in _own_knowledge(state) for item in result.evidence}
    return collect_source_ids(_child_results(state).values()) | own


def _unique(items: Sequence[Any]) -> list[Any]:
    seen: dict[str, Any] = {}
    for item in items:
        seen.setdefault(item.model_dump_json(), item)
    return list(seen.values())


def _coordinator_context(
    state: CoordinatorState, phase: Literal["plan", "synthesize", "revise", "repair", "step_decided"],
    feedback: str | None = None,
) -> ModelContext:
    proposal = state.get("proposal")
    return ModelContext(
        run_id=state["run_id"],
        agent_id=state["agent_id"],
        phase=phase,
        objective=state["objective"],
        input_refs=state.get("input_refs", []),
        scope_ref=state["scope_ref"],
        child_results=_child_results(state),
        knowledge_results=state.get("knowledge_results", []),
        history=state.get("history", []),
        proposal=Proposal.model_validate(proposal) if proposal else None,
        feedback=feedback,
    )


def build_coordinator_graph(
    *,
    model: ModelPort,
    effect: EffectPort,
    checkpointer: Any,
    relay_child_result: bool = False,
    effect_catalog: EffectCatalogPort | None = None,
    evidence_rules: Sequence[EvidenceRuleSpec] = (),
    context_loader: ContextKnowledgePort | None = None,
    max_model_steps: int | None = None,
):
    """Coordinator chỉ trả outcome delegate và chờ; không tự chạy specialist.

    `max_model_steps` (B4): số lượt model tối đa mỗi run; vượt thì run `failed` với
    `loop_budget_exceeded`. None = không giới hạn (test không cấu hình).

    `effect_catalog`: proposal phải khớp catalog effect của Template version run đã pin và ứng
    viên theo role; không có catalog (None) thì mọi proposal bị trả model sửa (fail closed).

    `evidence_rules`: evidence rule của Template (Spec 009 §7); chỉ luật đã khai được áp dụng.
    `context_loader` nạp corpus full_context của agent trước bước plan.
    """

    def load_context(state: CoordinatorState) -> dict[str, Any]:
        loaded = context_loader.load(state["agent_id"], state["scope_ref"]) if context_loader else []
        return {"knowledge_results": [result.model_dump(mode="json") for result in loaded]}

    def step(state: CoordinatorState, context: ModelContext) -> dict[str, Any]:
        """Một lượt model trong budget; vượt budget trả failure thay vì gọi model."""
        return _model_step(model, state, context, max_model_steps)

    def plan(state: CoordinatorState) -> dict[str, Any]:
        return {"status": "running", "access_retry": "plan", **step(state, _coordinator_context(state, "plan"))}

    def await_children(state: CoordinatorState) -> dict[str, Any]:
        outcome = DelegateOutcome.model_validate(state["last_outcome"])
        expected = {item.delegation_key for item in outcome.assignments}
        resumed = interrupt(
            {
                "wait": WAIT_CHILDREN,
                "delegations": [item.model_dump(mode="json") for item in outcome.assignments],
            }
        )
        results = {key: ChildResult.model_validate(value) for key, value in resumed.items()}
        if any(key != result.assignment_id for key, result in results.items()):
            raise ValueError("kết quả con phải keyed theo assignment_id")
        received = {result.delegation_key for result in results.values()}
        if not expected <= received:
            raise ValueError(f"thiếu kết quả cho delegation {sorted(expected - received)}")
        merged = dict(state.get("child_results", {}))
        merged.update({key: value.model_dump(mode="json") for key, value in results.items()})
        return {"child_results": merged}

    def relay_complete(state: CoordinatorState) -> dict[str, Any]:
        # Root specialist chuyển coordinator xử lý; không gọi model viết lại report đã công bố.
        children = list(_child_results(state).values())
        failed = next((child for child in children if child.status == "failed"), None)
        if failed:
            return _failed("delegated_run_failed", "Coordinator được giao việc chưa hoàn tất yêu cầu")
        return {"status": "succeeded", "result": {
            "delegated_child_run_ids": [child.child_run_id for child in children if child.child_run_id],
            "suppress_conversation_message": True,
        }}

    def synthesize(state: CoordinatorState) -> dict[str, Any]:
        return {"access_retry": "synthesize", **step(state, _coordinator_context(state, "synthesize"))}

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

    def apply_rules(state: CoordinatorState, payload, report):
        """Evidence rule engine: trả (payload, report, None) hoặc (None, None, update)."""
        returned = returned_sources(_child_results(state).values(), _own_knowledge(state))
        outcome = evaluate_rules(
            evidence_rules,
            observations=_unique([*payload.observations, *(report.observations if report else [])]),
            hypotheses=_unique([*payload.hypotheses, *(report.hypotheses if report else [])]),
            returned=returned,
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

    def record_proposal(state: CoordinatorState) -> dict[str, Any]:
        outcome = HumanRequestOutcome.model_validate(state["last_outcome"])
        if outcome.wait_reason != "approval" or outcome.proposal is None:
            return _failed("wait_reason_not_supported", f"harness chưa hỗ trợ wait_reason={outcome.wait_reason}")
        known = _known_source_ids(state)
        payload = outcome.proposal.payload
        report = outcome.report
        violations = find_evidence_violations(
            observations=payload.observations,
            hypotheses=payload.hypotheses,
            source_refs=payload.source_refs,
            known_source_ids=known,
        )
        if report is not None:
            violations += report_violations(report, known)
        if violations:
            return _repair_or_fail(state, violations)
        payload, report, stop = apply_rules(state, payload, report)
        if stop is not None:
            return stop
        # Catalog effect + routing theo role (Spec 009 §4, §5): kiểm ở server, không tin model.
        view = effect_catalog.view(state["run_id"], state["agent_id"]) if effect_catalog is not None else None
        check = check_effect_proposal(outcome.proposal, view, state.get("history", []))
        if check.kind == "repair":
            return _repair_or_fail(state, [check.message], code="invalid_effect_proposal")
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
            recipient_ref=outcome.proposal.recipient_ref,
            candidates=list(check.candidates),
            payload=payload,
        )
        report = report.model_dump(mode="json") if report else state.get("report")
        return {
            "proposal": proposal.model_dump(mode="json"),
            "report": report,
            "decision": None,
            "evidence_repairs": 0,
        }

    def prepare_input(state: CoordinatorState) -> dict[str, Any]:
        outcome = HumanRequestOutcome.model_validate(state["last_outcome"])
        return {"input_revision": state.get("input_revision", 0) + 1,
                "input_question": outcome.question}

    def await_input(state: CoordinatorState) -> dict[str, Any]:
        revision = state["input_revision"]
        reply = interrupt({"wait": WAIT_HUMAN, "wait_reason": "input",
                           "wait_id": f"{state['run_id']}:input:{revision}",
                           "wait_revision": revision, "question": state["input_question"]})
        return {"history": [*state.get("history", []),
                {"author_ref": state["agent_id"], "text": state["input_question"]},
                {"author_ref": reply["actor_id"], "text": reply["text"]}]}

    def prepare_access(state: CoordinatorState) -> dict[str, Any]:
        return {"access_revision": state.get("access_revision", 0) + 1}

    def await_access(state: CoordinatorState) -> dict[str, Any]:
        revision = state["access_revision"]
        interrupt({"wait": WAIT_HUMAN, "wait_reason": "access",
            "wait_id": f"{state['run_id']}:access:{revision}", "wait_revision": revision,
            "question": ACCESS_QUESTION})
        return {}  # Human chỉ yêu cầu retry; không trở thành grant hoặc tool payload.

    def await_decision(state: CoordinatorState) -> dict[str, Any]:
        resumed = interrupt({"wait": WAIT_HUMAN, "wait_reason": "approval", "proposal": state["proposal"]})
        return {"decision": DecisionInput.model_validate(resumed).model_dump(mode="json")}

    def apply_effect(state: CoordinatorState) -> dict[str, Any]:
        proposal = Proposal.model_validate(state["proposal"])
        receipt = effect.apply(
            EffectRequest(
                effect_key=effect_key_for(proposal),
                effect_type=proposal.action,
                proposal_id=proposal.proposal_id,
                proposal_revision=proposal.revision,
                run_id=state["run_id"],
                source_task_id=state.get("task_id"),
                recipient_ref=proposal.recipient_ref,
                payload=proposal.payload,
            )
        )
        update: dict[str, Any] = {"receipt": receipt.model_dump(mode="json")}
        if receipt.status != "succeeded":
            if receipt.status == "waiting_access":
                return update | {"access_retry": "effect"}
            return update | _failed("effect_not_succeeded", f"effect status={receipt.status}")
        return update | {
            "status": "succeeded",
            "result": {
                "effect": "applied",
                "proposal_revision": proposal.revision,
                "effect_key": receipt.effect_key,
                "task_ref": receipt.task_ref,
            },
        }

    def close_rejected(state: CoordinatorState) -> dict[str, Any]:
        return {
            "status": "succeeded",
            "result": {"effect": "not_applied", "reason": "rejected",
                       "proposal_revision": state["proposal"]["revision"]},
        }

    def revise(state: CoordinatorState) -> dict[str, Any]:
        feedback = state["decision"]["comment"]
        return {
            **step(state, _coordinator_context(state, "revise", feedback)),
            "access_retry": "revise",
            "evidence_repairs": 0,
        }

    def repair(state: CoordinatorState) -> dict[str, Any]:
        """Trả vi phạm evidence cho model sửa; harness không tự sửa nội dung."""
        context = _coordinator_context(state, "repair", state["repair_feedback"])
        update = step(state, context)
        outcome = update["last_outcome"]
        access_wait = outcome["outcome_kind"] == "human_request" and outcome["wait_reason"] == "access"
        return {**update, "access_retry": "repair",
                "repair_feedback": state["repair_feedback"] if access_wait else None}

    def final_rules(state: CoordinatorState, report: Report) -> tuple[Report, dict[str, Any] | None]:
        """Evidence rule cho report cuối/routine alert.

        Không có bước duyệt để chặn: claim vi phạm rule `block` được trả model sửa một lần; còn vi
        phạm thì hạ thành limitation (message của rule) để người đọc thấy claim chưa được xác minh.
        """
        returned = returned_sources(_child_results(state).values(), _own_knowledge(state))
        kwargs = {"observations": report.observations, "hypotheses": report.hypotheses, "returned": returned}
        outcome = evaluate_rules(evidence_rules, **kwargs)
        if outcome.blocked:
            used = state.get("evidence_repairs", 0)
            if used < MAX_EVIDENCE_REPAIRS:
                return report, {"repair_feedback": "; ".join(outcome.blocked), "evidence_repairs": used + 1}
        degraded = evaluate_rules(evidence_rules, degrade_block=True, **kwargs)
        if degraded.limitations:
            report = report.model_copy(update={
                "limitations": list(dict.fromkeys([*report.limitations, *degraded.limitations]))})
        return report, None

    def complete(state: CoordinatorState) -> dict[str, Any]:
        outcome = FinalOutcome.model_validate(state["last_outcome"])
        report = outcome.report
        if report is not None:
            violations = report_violations(report, _known_source_ids(state))
            if violations:
                return _repair_or_fail(state, violations)
            report, repair = final_rules(state, report)
            if repair is not None:
                return repair
        report_json = report.model_dump(mode="json") if report else None
        return {
            "status": "succeeded",
            "report": report_json,
            "repair_feedback": None,
            "result": {"summary": outcome.summary, "report": report_json,
                       "source_refs": [source.model_dump(mode="json") for source in outcome.source_refs]},
        }

    def await_investigate(state: CoordinatorState) -> dict[str, Any]:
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

    def close_not_investigated(state: CoordinatorState) -> dict[str, Any]:
        return {"status": "succeeded", "result": {"summary": platform_message("investigate.declined"),
                                                  "investigation": "declined"}}

    # --- Duyệt một bước do agent xin (Phase H) ---

    def prepare_step_approval(state: CoordinatorState) -> dict[str, Any]:
        outcome = StepApprovalOutcome.model_validate(state["last_outcome"])
        return build_step_proposal(
            state, description=outcome.description, reason=outcome.reason, origin="agent_request",
            action=outcome.action.model_dump(mode="json") if outcome.action else None)

    def await_step_decision(state: CoordinatorState) -> dict[str, Any]:
        resumed = interrupt(step_wait(state["step_proposal"]))
        return {"step_decision": DecisionInput.model_validate(resumed).model_dump(mode="json"), "step_pending": False}

    def apply_step(state: CoordinatorState) -> dict[str, Any]:
        """Được duyệt: chạy đúng hành động trong proposal, không gọi lại model.

        Người duyệt bước là requester (initiator của run): duyệt một bước giao việc (`delegate`) cũng là
        xác nhận của cổng "có điều tra không?" nên cổng không hỏi lại (Project Lead chốt 25/09/2026).
        """
        action = state["step_proposal"]["payload"]["action"]
        update: dict[str, Any] = {"last_outcome": action}
        if action.get("outcome_kind") == "delegate":
            update["investigate_confirmed"] = True
        return update

    def step_decided(state: CoordinatorState) -> dict[str, Any]:
        """Duyệt bước chỉ mô tả bằng lời, hoặc từ chối/yêu cầu sửa: model nhận quyết định làm feedback."""
        proposal, decision = _decided_step(state)
        rejected = _rejected_update(state) if decision["choice"] != "approve" else {}
        merged = {**state, **rejected}
        update = step(merged, _coordinator_context(merged, "step_decided", decision_feedback(proposal, decision)))
        return {**rejected, **update, "access_retry": "step_decided"}

    def route_step_decision(state: CoordinatorState) -> str:
        if not _step_is_current(state):
            return "await_step_decision"  # decision cho revision cũ: chờ tiếp
        proposal, decision = _decided_step(state)
        if decision["choice"] == "approve" and proposal["payload"].get("action"):
            return "apply_step"
        return "step_decided"

    def fail(state: CoordinatorState) -> dict[str, Any]:
        outcome = state["last_outcome"]
        if outcome["outcome_kind"] == "failure":
            return _failed(outcome["code"], outcome["message"])
        return _failed("outcome_not_allowed", f"coordinator không xử lý {outcome['outcome_kind']} ở bước này")

    def route_outcome(state: CoordinatorState) -> str:
        kind = state["last_outcome"]["outcome_kind"]
        if kind == "human_request" and state["last_outcome"]["wait_reason"] == "input":
            return "prepare_input"
        if kind == "human_request" and state["last_outcome"]["wait_reason"] == "access":
            return "prepare_access"
        if kind == "delegate" and state.get("investigate_gate") and not state.get("investigate_confirmed"):
            return "await_investigate"
        return {
            "delegate": "await_children",
            "human_request": "record_proposal",
            "step_approval": "prepare_step_approval",
            "final": "complete",
        }.get(kind, "fail")

    def route_after_proposal(state: CoordinatorState) -> str:
        if state.get("status") in {"failed", "succeeded"}:
            return END
        if state.get("repair_feedback"):
            return "repair"
        last = state["last_outcome"]
        if last["outcome_kind"] == "human_request" and last["wait_reason"] == "input":
            return "prepare_input"  # routing cần requester chọn người nhận
        return "await_decision"

    def route_after_complete(state: CoordinatorState) -> str:
        return "repair" if state.get("repair_feedback") else END

    def route_decision(state: CoordinatorState) -> str:
        decision = state["decision"]
        if decision["proposal_revision"] != state["proposal"]["revision"]:
            # Approval/decision cho revision cũ không áp dụng; chờ tiếp.
            return "await_decision"
        return {"approve": "apply_effect", "reject": "close_rejected", "revise": "revise"}[decision["choice"]]

    builder = StateGraph(CoordinatorState)
    for name, node in [
        *([("load_context", load_context)] if context_loader is not None else []),
        ("plan", plan),
        ("await_children", await_children),
        ("synthesize", synthesize),
        ("record_proposal", record_proposal),
        ("prepare_input", prepare_input),
        ("await_input", await_input),
        ("prepare_access", prepare_access),
        ("await_access", await_access),
        ("await_decision", await_decision),
        ("apply_effect", apply_effect),
        ("close_rejected", close_rejected),
        ("revise", revise),
        ("repair", repair),
        ("complete", complete),
        ("await_investigate", await_investigate),
        ("close_not_investigated", close_not_investigated),
        ("prepare_step_approval", prepare_step_approval),
        ("await_step_decision", await_step_decision),
        ("apply_step", apply_step),
        ("step_decided", step_decided),
        ("fail", fail),
    ]:
        builder.add_node(name, node)
    if context_loader is not None:
        builder.add_edge(START, "load_context")
        builder.add_edge("load_context", "plan")
    else:
        builder.add_edge(START, "plan")
    builder.add_edge("prepare_input", "await_input")
    builder.add_edge("await_input", "plan")
    builder.add_edge("prepare_access", "await_access")
    builder.add_conditional_edges("await_access", lambda state: "apply_effect" if state.get("access_retry") == "effect"
        else state.get("access_retry", "plan"), ["apply_effect", "plan", "synthesize", "revise", "repair", "step_decided"])
    model_routes = ["await_children", "await_investigate", "record_proposal", "prepare_input", "prepare_access",
                    "prepare_step_approval", "complete", "fail"]
    builder.add_conditional_edges("plan", route_outcome, model_routes)
    if relay_child_result:
        builder.add_node("relay_complete", relay_complete)
        builder.add_edge("await_children", "relay_complete")
        builder.add_edge("relay_complete", END)
    else:
        builder.add_edge("await_children", "synthesize")
    builder.add_conditional_edges("synthesize", route_outcome, model_routes)
    builder.add_conditional_edges("revise", route_outcome, model_routes)
    builder.add_conditional_edges("repair", route_outcome, model_routes)
    builder.add_edge("prepare_step_approval", "await_step_decision")
    builder.add_conditional_edges("await_step_decision", route_step_decision,
                                  ["await_step_decision", "apply_step", "step_decided"])
    builder.add_conditional_edges("apply_step", route_outcome, model_routes)
    builder.add_conditional_edges("step_decided", route_outcome, model_routes)
    builder.add_conditional_edges("record_proposal", route_after_proposal, ["await_decision", "repair", "prepare_input", END])
    builder.add_conditional_edges("complete", route_after_complete, ["repair", END])
    builder.add_conditional_edges(
        "await_decision", route_decision, ["await_decision", "apply_effect", "close_rejected", "revise"]
    )
    builder.add_conditional_edges("apply_effect", lambda state: "prepare_access" if (state.get("receipt") or {}).get("status") == "waiting_access" else END, ["prepare_access", END])
    builder.add_conditional_edges("await_investigate", lambda state: "await_children" if state.get("investigate_confirmed")
        else "close_not_investigated", ["await_children", "close_not_investigated"])
    for terminal in ("close_rejected", "close_not_investigated", "fail"):
        builder.add_edge(terminal, END)
    return builder.compile(checkpointer=checkpointer)


# --- Specialist ---


class SpecialistState(TypedDict, total=False):
    run_id: str
    agent_id: str
    objective: str
    input_refs: list[str]
    scope_ref: str
    metrics_results: list[dict[str, Any]]
    knowledge_results: list[dict[str, Any]]
    # Kết quả tool connector (Spec 012) và tool đã kiểm drift trong run (kiểm một lần mỗi run).
    tool_results: list[dict[str, Any]]
    tool_manifest_verified: list[str]
    history: list[dict[str, str]]
    last_outcome: dict[str, Any] | None
    status: RunStatus
    result: dict[str, Any] | None
    failure: dict[str, Any] | None
    access_pending: bool
    access_revision: int
    access_retry: str
    model_steps: int
    # Duyệt một bước (Phase H): proposal `step.approval`, decision, feedback cho lượt model kế tiếp.
    step_proposal: dict[str, Any] | None
    step_decision: dict[str, Any] | None
    step_pending: bool
    step_seq: int
    step_feedback: str | None
    rejected_actions: list[str]
    # Corpus cần duyệt (Template `requires_approval`) đã được duyệt / bị từ chối truy xuất trong run.
    approved_corpora: list[str]
    rejected_corpora: list[str]


def build_specialist_graph(
    *,
    model: ModelPort,
    checkpointer: Any,
    metrics: MetricsPort | None = None,
    knowledge: KnowledgePort | None = None,
    context_loader: ContextKnowledgePort | None = None,
    max_model_steps: int | None = None,
    retrieval_approvals: RetrievalApprovalPort | None = None,
    tools: ConnectorToolPort | None = None,
):
    """Builder chung cho specialist; tool khả dụng chỉ là port được inject.

    `tools` (Spec 012): gate `tool.execute` cho tool connector; outcome `tool_call` đi qua port này.
    Deny → chờ quyền như tool built-in; drift → run `failed` với `tool_drift`; lỗi khác là kết quả
    có cấu trúc trong `tool_results`, model tự xử lý ở lượt sau.

    `max_model_steps` (B4) giới hạn số vòng act/tool của run; vượt thì run `failed`.

    Specialist không có đường dispatch run khác: outcome delegate được trả về
    coordinator dưới dạng support_request. `context_loader` nạp corpus
    full_context vào `knowledge_results` trước lượt act đầu tiên.

    Duyệt một bước (Phase H): model xin duyệt bằng outcome `step_approval`; `retrieval_approvals`
    (luật Template, lớp sàn) bắt truy xuất corpus cần duyệt dừng chờ requester trước khi chạy, dù
    model không xin. Corpus đã duyệt giữ hiệu lực tới hết run; bị từ chối thì không truy xuất lại.
    """

    def load_context(state: SpecialistState) -> dict[str, Any]:
        loaded = context_loader.load(state["agent_id"], state["scope_ref"]) if context_loader else []
        return {"knowledge_results": [result.model_dump(mode="json") for result in loaded]}

    def act(state: SpecialistState) -> dict[str, Any]:
        feedback = state.get("step_feedback")
        context = ModelContext(
            run_id=state["run_id"],
            agent_id=state["agent_id"],
            phase="step_decided" if feedback else "act",
            objective=state["objective"],
            input_refs=state.get("input_refs", []),
            scope_ref=state["scope_ref"],
            history=state.get("history", []),
            metrics_results=state.get("metrics_results", []),
            knowledge_results=state.get("knowledge_results", []),
            tool_results=state.get("tool_results", []),
            feedback=feedback,
        )
        return {"status": "running", "step_feedback": None,
                **_model_step(model, state, context, max_model_steps)}

    def request_retrieval_approval(state: SpecialistState, request: ToolRequestOutcome) -> dict[str, Any] | None:
        """Luật Template: corpus cần duyệt mà truy vấn chạm tới. None = không cần dừng."""
        if retrieval_approvals is None or request.tool != "retrieve_evidence":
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

    def run_connector_tool(state: SpecialistState) -> dict[str, Any]:
        request = ToolCallOutcome.model_validate(state["last_outcome"])
        if tools is None:
            return _failed("tool_not_available", "specialist không có tool connector")
        verified = state.get("tool_manifest_verified", [])
        try:
            result = tools.call_tool(request, run_id=state["run_id"], agent_id=state["agent_id"],
                                     scope_ref=state["scope_ref"], verify_manifest=request.tool_id not in verified)
        except ToolDrift as drift:
            return _failed("tool_drift", str(drift))
        if result.status == "denied":
            # Không lưu kết quả bị từ chối vào context/checkpoint; run chờ quyền rồi gọi lại.
            return {"access_pending": True, "access_retry": "tool"}
        update: dict[str, Any] = {"access_pending": False,
                                  "tool_results": [*state.get("tool_results", []), result.model_dump(mode="json")]}
        if result.status == "ok" and request.tool_id not in verified:
            update["tool_manifest_verified"] = [*verified, request.tool_id]
        return update

    def run_tool(state: SpecialistState) -> dict[str, Any]:
        if state["last_outcome"]["outcome_kind"] == "tool_call":
            return run_connector_tool(state)
        request = ToolRequestOutcome.model_validate(state["last_outcome"])
        from task_services.platform import Denied
        try:
            gated = request_retrieval_approval(state, request)
            if gated is not None:
                return gated
            if request.tool == "read_metrics":
                if metrics is None:
                    return _failed("tool_not_available", "specialist không có MetricsPort")
                result = metrics.read_metrics(request.metric_query, scope_ref=state["scope_ref"])
                field = "metrics_results"
            else:
                if knowledge is None:
                    return _failed("tool_not_available", "specialist không có KnowledgePort")
                result = knowledge.retrieve_evidence(request.knowledge_query, scope_ref=state["scope_ref"],
                                                     approved_corpora=frozenset(state.get("approved_corpora", [])))
                field = "knowledge_results"
        except Denied:
            return {"access_pending": True, "access_retry": "tool"}
        if result.status == "denied":
            # Không lưu denied payload có thể chứa metadata nhạy cảm vào context/checkpoint.
            return {"access_pending": True, "access_retry": "tool"}
        return {"access_pending": False, field: [*state.get(field, []), result.model_dump(mode="json")]}

    def prepare_access(state: SpecialistState) -> dict[str, Any]:
        return {"access_revision": state.get("access_revision", 0) + 1,
            "access_retry": "tool" if (state.get("last_outcome") or {}).get("outcome_kind") in {"tool_request", "tool_call"}
            else "model"}

    def await_access(state: SpecialistState) -> dict[str, Any]:
        revision = state["access_revision"]
        interrupt({"wait": WAIT_HUMAN, "wait_reason": "access",
            "wait_id": f"{state['run_id']}:access:{revision}", "wait_revision": revision,
            "question": ACCESS_QUESTION})
        return {"access_pending": False}

    def prepare_step_approval(state: SpecialistState) -> dict[str, Any]:
        outcome = StepApprovalOutcome.model_validate(state["last_outcome"])
        corpora: list[str] = []
        if (retrieval_approvals is not None and isinstance(outcome.action, ToolRequestOutcome)
                and outcome.action.tool == "retrieve_evidence"):
            # Bước xin duyệt có truy xuất corpus cần duyệt: ghi rõ corpus để người duyệt thấy;
            # duyệt bước này cũng là duyệt truy xuất các corpus đó trong run.
            corpora = [corpus for corpus in retrieval_approvals.approval_targets(
                outcome.action.knowledge_query, scope_ref=state["scope_ref"])
                if corpus not in state.get("approved_corpora", [])]
        return build_step_proposal(
            state, description=outcome.description, reason=outcome.reason, origin="agent_request",
            action=outcome.action.model_dump(mode="json") if outcome.action else None, corpus_refs=corpora)

    def await_step_decision(state: SpecialistState) -> dict[str, Any]:
        resumed = interrupt(step_wait(state["step_proposal"]))
        return {"step_decision": DecisionInput.model_validate(resumed).model_dump(mode="json"), "step_pending": False}

    def apply_step(state: SpecialistState) -> dict[str, Any]:
        """Được duyệt: chạy đúng hành động trong proposal; corpus trong proposal được duyệt cho run."""
        payload = state["step_proposal"]["payload"]
        return {"last_outcome": payload["action"],
                "approved_corpora": sorted({*state.get("approved_corpora", []), *payload.get("corpus_refs", [])})}

    def note_step_decision(state: SpecialistState) -> dict[str, Any]:
        """Duyệt bước chỉ mô tả bằng lời, hoặc từ chối/yêu cầu sửa: lượt act kế tiếp nhận quyết định."""
        proposal, decision = _decided_step(state)
        rejected = _rejected_update(state) if decision["choice"] != "approve" else {}
        return {**rejected, "step_feedback": decision_feedback(proposal, decision)}

    def finish(state: SpecialistState) -> dict[str, Any]:
        outcome = FinalOutcome.model_validate(state["last_outcome"])
        return {"status": "succeeded", "result": {"status": "succeeded", "summary": outcome.summary}}

    def return_to_parent(state: SpecialistState) -> dict[str, Any]:
        outcome = DelegateOutcome.model_validate(state["last_outcome"])
        return {
            "status": "succeeded",
            "result": {
                "status": "support_requested",
                "support_request": [item.model_dump(mode="json") for item in outcome.assignments],
            },
        }

    def fail(state: SpecialistState) -> dict[str, Any]:
        outcome = state["last_outcome"]
        if outcome["outcome_kind"] == "failure":
            return _failed(outcome["code"], outcome["message"])
        return _failed("outcome_not_allowed", f"specialist không xử lý {outcome['outcome_kind']}")

    def route_outcome(state: SpecialistState) -> str:
        kind = state["last_outcome"]["outcome_kind"]
        if kind == "human_request" and state["last_outcome"]["wait_reason"] == "access":
            return "prepare_access"
        return {
            "tool_request": "run_tool",
            "tool_call": "run_tool",
            "final": "finish",
            "delegate": "return_to_parent",
            "step_approval": "prepare_step_approval",
        }.get(kind, "fail")

    def route_after_tool(state: SpecialistState) -> str:
        if state.get("status") == "failed":
            return END
        if state.get("step_pending"):
            return "await_step_decision"
        return "prepare_access" if state.get("access_pending") else "act"

    def route_step_decision(state: SpecialistState) -> str:
        if not _step_is_current(state):
            return "await_step_decision"
        proposal, decision = _decided_step(state)
        if decision["choice"] == "approve" and proposal["payload"].get("action"):
            return "apply_step"
        return "note_step_decision"

    builder = StateGraph(SpecialistState)
    if context_loader is not None:
        builder.add_node("load_context", load_context)
    for name, node in [("act", act), ("run_tool", run_tool), ("finish", finish),
                       ("return_to_parent", return_to_parent), ("fail", fail), ("prepare_access", prepare_access),
                       ("await_access", await_access), ("prepare_step_approval", prepare_step_approval),
                       ("await_step_decision", await_step_decision), ("apply_step", apply_step),
                       ("note_step_decision", note_step_decision)]:
        builder.add_node(name, node)
    if context_loader is not None:
        builder.add_edge(START, "load_context")
        builder.add_edge("load_context", "act")
    else:
        builder.add_edge(START, "act")
    outcome_routes = ["run_tool", "finish", "return_to_parent", "prepare_access", "prepare_step_approval", "fail"]
    builder.add_conditional_edges("act", route_outcome, outcome_routes)
    builder.add_conditional_edges("run_tool", route_after_tool, ["act", "prepare_access", "await_step_decision", END])
    builder.add_edge("prepare_access", "await_access")
    builder.add_conditional_edges("await_access", lambda state: "run_tool" if state.get("access_retry") == "tool" else "act", ["run_tool", "act"])
    builder.add_edge("prepare_step_approval", "await_step_decision")
    builder.add_conditional_edges("await_step_decision", route_step_decision,
                                  ["await_step_decision", "apply_step", "note_step_decision"])
    builder.add_conditional_edges("apply_step", route_outcome, outcome_routes)
    builder.add_edge("note_step_decision", "act")
    for terminal in ("finish", "return_to_parent", "fail"):
        builder.add_edge(terminal, END)
    return builder.compile(checkpointer=checkpointer)
