"""Graph coordinator và specialist; mỗi run chạy trên thread riêng (thread_id = run_id).

Node chứa interrupt không có side effect trước interrupt, vì LangGraph chạy lại
node từ đầu khi resume. Model call và effect nằm ở node riêng. State chỉ giữ
dict JSON để checkpoint không phụ thuộc class Python.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from harness.runtime.checks import collect_source_ids, find_evidence_violations, report_violations
from harness.runtime.effects import EffectCatalogPort, check_effect_proposal
from harness.runtime.evidence_rules import EvidenceRuleSpec, evaluate_rules, returned_sources
from harness.runtime.messages import platform_message
from harness.runtime.ports import ContextKnowledgePort, EffectPort, KnowledgePort, MetricsPort, ModelPort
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
    ToolRequestOutcome,
)

RunStatus = Literal["running", "succeeded", "failed"]

WAIT_CHILDREN = "waiting_children"
WAIT_HUMAN = "waiting_human"
ACCESS_QUESTION = "Tác vụ đang thiếu quyền truy cập. Vui lòng nhờ người có thẩm quyền xử lý quyền, rồi trả lời để kiểm tra lại. Phản hồi này không tự cấp quyền."

# Output có claim không nguồn được trả lại model sửa đúng 1 lần (Project Lead duyệt 19/09, T08).
MAX_EVIDENCE_REPAIRS = 1


@dataclass(frozen=True)
class EvidenceGates:
    """Luật T10 hardcode trước effect, chỉ cho org legacy (chưa có Template).

    Org Template dùng evidence rule engine (`evidence_rules`, Spec 009 §7): chỉ luật khai trong
    `rules.yaml` được áp dụng, không có luật "thiếu số liệu thì đóng run" ngầm định.
    """

    require_metrics: bool = True
    knowledge_limitation: bool = True


LEGACY_EVIDENCE_GATES = EvidenceGates()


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
    # Corpus full_context nạp đầu run (org Template); được cite như kết quả con.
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
    state: CoordinatorState, phase: Literal["plan", "synthesize", "revise", "repair"], feedback: str | None = None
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
    evidence_gates: EvidenceGates = LEGACY_EVIDENCE_GATES,
    evidence_rules: Sequence[EvidenceRuleSpec] | None = None,
    context_loader: ContextKnowledgePort | None = None,
    max_model_steps: int | None = None,
):
    """Coordinator chỉ trả outcome delegate và chờ; không tự chạy specialist.

    `max_model_steps` (B4): số lượt model tối đa mỗi run; vượt thì run `failed` với
    `loop_budget_exceeded`. None = không giới hạn (test/đường legacy không cấu hình).

    `effect_catalog` None hoặc trả None cho run → org legacy: chỉ nhận alias legacy, người nhận
    do model khai. Org Template: proposal phải khớp catalog effect và ứng viên theo role.

    `evidence_rules` None → org legacy, áp luật T10 (`evidence_gates`). Có giá trị (kể cả rỗng)
    → org Template: chỉ áp evidence rule của Template. `context_loader` nạp corpus full_context
    của agent trước bước plan.
    """

    def load_context(state: CoordinatorState) -> dict[str, Any]:
        loaded = context_loader.load(state["agent_id"], state["scope_ref"]) if context_loader else []
        return {"knowledge_results": [result.model_dump(mode="json") for result in loaded]}

    def step(state: CoordinatorState, context: ModelContext) -> dict[str, Any]:
        """Một lượt model trong budget; vượt budget trả failure thay vì gọi model."""
        used = state.get("model_steps", 0)
        if max_model_steps is not None and used >= max_model_steps:
            return {"last_outcome": budget_exceeded(max_model_steps)}
        return {"last_outcome": _call_model(model, context), "model_steps": used + 1}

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

    def missing_metrics(state: CoordinatorState) -> bool:
        # T10: nguồn số liệu phải có kết quả thực, không chỉ citation do model khai.
        metrics = [
            metric
            for child in _child_results(state).values()
            if child.status == "succeeded"
            for metric in child.metrics_results
        ]
        return not metrics or any(
            metric.status != "ok" or metric.value is None or not metric.source_refs or not metric.row_refs
            for metric in metrics
        )

    def blocked_by_metrics(state: CoordinatorState) -> bool:
        # T10 chỉ cho org legacy; org Template chỉ theo rule đã khai.
        return evidence_rules is None and evidence_gates.require_metrics and missing_metrics(state)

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

    def close_missing_metrics() -> dict[str, Any]:
        return close_evidence_missing([platform_message("evidence.missing_metrics")])

    def apply_rules(state: CoordinatorState, payload, report):
        """Evidence rule engine (org Template): trả (payload, report, None) hoặc (None, None, update)."""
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
        if blocked_by_metrics(state):
            return close_missing_metrics()
        known = _known_source_ids(state)
        payload = outcome.proposal.payload
        report = outcome.report
        has_knowledge = any(
            result.status == "ok" and result.evidence
            for child in _child_results(state).values()
            if child.status == "succeeded"
            for result in child.knowledge_results
        )
        if evidence_rules is None and evidence_gates.knowledge_limitation and not has_knowledge:
            limitation = platform_message("evidence.missing_knowledge")
            payload = payload.model_copy(update={
                "limitations": list(dict.fromkeys([*payload.limitations, limitation]))
            })
            report = (report or Report()).model_copy(update={
                "limitations": list(dict.fromkeys([*(report.limitations if report else []), limitation]))
            })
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
        if evidence_rules is not None:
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
        if blocked_by_metrics(state):
            return close_missing_metrics()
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
        """Evidence rule cho report cuối/routine alert (org Template).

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
            if evidence_rules is not None:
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
    # "handoff": giá trị của checkpoint tạo trước khi đổi tên (Spec 009 §5), vẫn retry đúng effect.
    builder.add_conditional_edges("await_access", lambda state: "apply_effect" if state.get("access_retry") in {"effect", "handoff"}
        else state.get("access_retry", "plan"), ["apply_effect", "plan", "synthesize", "revise", "repair"])
    model_routes = ["await_children", "await_investigate", "record_proposal", "prepare_input", "prepare_access",
                    "complete", "fail"]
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
    history: list[dict[str, str]]
    last_outcome: dict[str, Any] | None
    status: RunStatus
    result: dict[str, Any] | None
    failure: dict[str, Any] | None
    access_pending: bool
    access_revision: int
    access_retry: str
    model_steps: int


def build_specialist_graph(
    *,
    model: ModelPort,
    checkpointer: Any,
    metrics: MetricsPort | None = None,
    knowledge: KnowledgePort | None = None,
    context_loader: ContextKnowledgePort | None = None,
    max_model_steps: int | None = None,
):
    """Builder chung cho specialist; tool khả dụng chỉ là port được inject.

    `max_model_steps` (B4) giới hạn số vòng act/tool của run; vượt thì run `failed`.

    Specialist không có đường dispatch run khác: outcome delegate được trả về
    coordinator dưới dạng support_request. `context_loader` (org Template) nạp corpus
    full_context vào `knowledge_results` trước lượt act đầu tiên.
    """

    def load_context(state: SpecialistState) -> dict[str, Any]:
        loaded = context_loader.load(state["agent_id"], state["scope_ref"]) if context_loader else []
        return {"knowledge_results": [result.model_dump(mode="json") for result in loaded]}

    def act(state: SpecialistState) -> dict[str, Any]:
        context = ModelContext(
            run_id=state["run_id"],
            agent_id=state["agent_id"],
            phase="act",
            objective=state["objective"],
            input_refs=state.get("input_refs", []),
            scope_ref=state["scope_ref"],
            history=state.get("history", []),
            metrics_results=state.get("metrics_results", []),
            knowledge_results=state.get("knowledge_results", []),
        )
        used = state.get("model_steps", 0)
        if max_model_steps is not None and used >= max_model_steps:
            return {"status": "running", "last_outcome": budget_exceeded(max_model_steps)}
        return {"status": "running", "last_outcome": _call_model(model, context), "model_steps": used + 1}

    def run_tool(state: SpecialistState) -> dict[str, Any]:
        request = ToolRequestOutcome.model_validate(state["last_outcome"])
        from task_services.platform import Denied
        try:
            if request.tool == "read_metrics":
                if metrics is None:
                    return _failed("tool_not_available", "specialist không có MetricsPort")
                result = metrics.read_metrics(request.metric_query, scope_ref=state["scope_ref"])
                field = "metrics_results"
            else:
                if knowledge is None:
                    return _failed("tool_not_available", "specialist không có KnowledgePort")
                result = knowledge.retrieve_evidence(request.knowledge_query, scope_ref=state["scope_ref"])
                field = "knowledge_results"
        except Denied:
            return {"access_pending": True, "access_retry": "tool"}
        if result.status == "denied":
            # Không lưu denied payload có thể chứa metadata nhạy cảm vào context/checkpoint.
            return {"access_pending": True, "access_retry": "tool"}
        return {"access_pending": False, field: [*state.get(field, []), result.model_dump(mode="json")]}

    def prepare_access(state: SpecialistState) -> dict[str, Any]:
        return {"access_revision": state.get("access_revision", 0) + 1,
            "access_retry": "tool" if (state.get("last_outcome") or {}).get("outcome_kind") == "tool_request" else "model"}

    def await_access(state: SpecialistState) -> dict[str, Any]:
        revision = state["access_revision"]
        interrupt({"wait": WAIT_HUMAN, "wait_reason": "access",
            "wait_id": f"{state['run_id']}:access:{revision}", "wait_revision": revision,
            "question": ACCESS_QUESTION})
        return {"access_pending": False}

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
            "final": "finish",
            "delegate": "return_to_parent",
        }.get(kind, "fail")

    def route_after_tool(state: SpecialistState) -> str:
        return END if state.get("status") == "failed" else "prepare_access" if state.get("access_pending") else "act"

    builder = StateGraph(SpecialistState)
    if context_loader is not None:
        builder.add_node("load_context", load_context)
    builder.add_node("act", act)
    builder.add_node("run_tool", run_tool)
    builder.add_node("finish", finish)
    builder.add_node("return_to_parent", return_to_parent)
    builder.add_node("fail", fail)
    builder.add_node("prepare_access", prepare_access)
    builder.add_node("await_access", await_access)
    if context_loader is not None:
        builder.add_edge(START, "load_context")
        builder.add_edge("load_context", "act")
    else:
        builder.add_edge(START, "act")
    builder.add_conditional_edges("act", route_outcome, ["run_tool", "finish", "return_to_parent", "prepare_access", "fail"])
    builder.add_conditional_edges("run_tool", route_after_tool, ["act", "prepare_access", END])
    builder.add_edge("prepare_access", "await_access")
    builder.add_conditional_edges("await_access", lambda state: "run_tool" if state.get("access_retry") == "tool" else "act", ["run_tool", "act"])
    for terminal in ("finish", "return_to_parent", "fail"):
        builder.add_edge(terminal, END)
    return builder.compile(checkpointer=checkpointer)
