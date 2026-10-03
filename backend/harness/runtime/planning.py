"""Kế hoạch của run — plan & execute (Spec 042).

Agent bật `planning` (Template) chia yêu cầu nhiều bước thành kế hoạch có thứ tự (bước, agent nhận, kết quả mong đợi,
giả định, câu hỏi mở); con người duyệt / sửa / yêu cầu lập lại TRƯỚC khi có việc được giao hay effect được đề xuất;
sau đó agent làm theo kế hoạch, mỗi việc giao gắn một bước, trạng thái từng bước suy ra từ việc giao + kết quả con.

Hàm thuần trên state dict của graph và dữ liệu đã lưu; không đọc DB, không side effect. Graph (`graphs.py`) dùng cho
cổng kế hoạch và context; Task Services dùng `step_statuses` để hiển thị tiến độ (cùng một luật).
"""

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from harness.runtime.messages import platform_message
from harness.runtime.types import (
    PLAN_APPROVAL_ACTION, ChildResult, DelegateOutcome, PlanApprovalPayload, PlanAttempt, PlanContent, PlanContext,
    PlanDiff, PlanningConfig, PlanningOption, PlanState, PlanStep, PlanStepProgress, PlanStepStatus, PlanVersion,
    Proposal,
)

# Số lần platform nhắc (chặn một outcome vì cần kế hoạch / kế hoạch không hợp lệ) trước khi run dừng với
# `plan_required`/`plan_invalid`: tránh vòng lặp vô hạn khi model không theo yêu cầu.
MAX_PLAN_NOTICES = 2

# Kết quả một lần giao việc của một bước: `running` (chưa có kết quả), hoặc trạng thái kết quả.
AttemptOutcome = Literal["running", "succeeded", "partial", "failed"]
TERMINAL_STEP = frozenset({"done", "partial", "failed"})


@dataclass(frozen=True)
class PlanPolicy:
    """Chế độ kế hoạch của một agent trong graph: cấu hình Template + delegate của agent (agent nhận hợp lệ của bước)."""

    config: PlanningConfig
    delegates: tuple[str, ...] = ()

    def allowed(self, agent_id: str) -> list[str]:
        return [agent_id, *(item for item in self.delegates if item != agent_id)]


def plan_id_for(run_id: str) -> str:
    # Dấu ':' giữ ID dùng được trong path URL như proposal effect/duyệt bước.
    return f"{run_id}:plan"


def load_plan(state: Mapping[str, Any]) -> PlanState | None:
    raw = state.get("plan")
    return PlanState.model_validate(raw) if raw else None


# --- Kiểm và so sánh kế hoạch ---


def validate_plan(content: PlanContent, *, agent_id: str, allowed: Collection[str]) -> tuple[PlanContent, list[str]]:
    """Agent nhận của từng bước phải là chính agent hoặc delegate được phép; `agent_ref` = chính agent chuẩn hóa thành
    None (tự làm). Trả (nội dung đã chuẩn hóa, lỗi đọc được)."""
    errors: list[str] = []
    steps: list[PlanStep] = []
    names = ", ".join(item for item in allowed if item != agent_id) or "không có"
    for step in content.steps:
        ref = (step.agent_ref or "").strip() or None
        if ref == agent_id:
            ref = None
        if ref is not None and ref not in allowed:
            errors.append(platform_message("plan.unknown_agent", step=step.step_id, agent=ref, allowed=names))
        steps.append(step.model_copy(update={"agent_ref": ref, "title": step.title.strip(),
                                             "expected_output": step.expected_output.strip()}))
    cleaned = PlanContent(title=content.title.strip(), scope=content.scope.strip(), steps=steps,
                          assumptions=[item.strip() for item in content.assumptions],
                          open_questions=[item.strip() for item in content.open_questions])
    return cleaned, errors


def content_of(plan: PlanContent) -> PlanContent:
    return PlanContent(title=plan.title, scope=plan.scope, steps=list(plan.steps), assumptions=list(plan.assumptions),
                       open_questions=list(plan.open_questions))


def plan_diff(old: PlanContent, new: PlanContent) -> PlanDiff:
    before = {step.step_id: step for step in old.steps}
    after = {step.step_id: step for step in new.steps}
    kept_old = [step_id for step_id in before if step_id in after]
    kept_new = [step_id for step_id in after if step_id in before]
    return PlanDiff(
        added=[step_id for step_id in after if step_id not in before],
        removed=[step_id for step_id in before if step_id not in after],
        reassigned=[step_id for step_id in kept_new if before[step_id].agent_ref != after[step_id].agent_ref],
        changed=[step_id for step_id in kept_new
                 if (before[step_id].title, before[step_id].expected_output)
                 != (after[step_id].title, after[step_id].expected_output)],
        reordered=kept_old != kept_new,
    )


# --- Proposal và wait ---


def plan_question(version: PlanVersion, agent_id: str, *, revision_of: int | None = None,
                  of_approved: bool = True, name: Callable[[str], str] | None = None) -> str:
    """Câu hiển thị ở hội thoại (và kênh chỉ có chữ, ví dụ Telegram): tiêu đề + các bước đánh số + giả định/câu hỏi mở.
    `of_approved=False`: bản lập lại theo yêu cầu sửa của bản `revision_of` chưa được duyệt. `name` (Spec 054 §6): tên
    hiển thị của agent theo registry — câu không chứa `agent_id`; thiếu thì dùng ID."""
    label = name or (lambda ref: ref)
    agent = label(agent_id)
    if revision_of is None:
        head = platform_message("plan.question", agent=agent, title=version.title)
    elif of_approved:
        head = platform_message("plan.question_revision", agent=agent, revision=str(version.revision),
                                title=version.title)
    else:
        head = platform_message("plan.question_rework", agent=agent, revision_of=str(revision_of),
                                revision=str(version.revision), title=version.title)
    lines = [head]
    if version.scope:
        lines.append(platform_message("plan.question_scope", scope=version.scope))
    for number, step in enumerate(version.steps, start=1):
        lines.append(platform_message("plan.question_step", number=str(number), title=step.title,
                                     agent=label(step.agent_ref) if step.agent_ref else platform_message("plan.self")))
    if version.assumptions:
        lines.append(platform_message("plan.question_assumptions", items="; ".join(version.assumptions)))
    if version.open_questions:
        lines.append(platform_message("plan.question_open", items="; ".join(version.open_questions)))
    lines.append(platform_message("plan.question_hint"))
    return "\n".join(lines)


def build_plan_proposal(state: Mapping[str, Any], version: PlanVersion, allowed: Iterable[str], *,
                        revision_of: int | None = None, name: Callable[[str], str] | None = None) -> dict[str, Any]:
    """Proposal `plan.approval`: một proposal mỗi run (`<run>:plan`), mỗi bản đề xuất là một revision. Người duyệt là
    requester (`PgProposalRecorder`, như mọi proposal); duyệt không cấp quyền: việc giao theo kế hoạch vẫn qua kiểm quyền
    của orchestrator."""
    payload = PlanApprovalPayload(
        title=platform_message("plan.approval_title", agent=(name or str)(state["agent_id"]), title=version.title),
        summary=version.scope or version.title, agent_id=state["agent_id"], plan=content_of(version),
        allowed_agents=list(allowed), revision_of=revision_of, diff=version.diff)
    return Proposal(proposal_id=plan_id_for(state["run_id"]), run_id=state["run_id"], revision=version.revision,
                    action=PLAN_APPROVAL_ACTION, recipient_ref=state["agent_id"], payload=payload).model_dump(mode="json")


def plan_wait(proposal: dict[str, Any], question: str) -> dict[str, Any]:
    """Giá trị interrupt: wait `approval` như proposal effect/duyệt bước, kèm câu hiển thị ở hội thoại."""
    return {"wait": "waiting_human", "wait_reason": "approval", "proposal": proposal, "question": question}


# --- Cổng kế hoạch ---


def units_used(state: Mapping[str, Any]) -> int:
    """Đơn vị việc đã dùng trong run: mỗi assignment đã có kết quả + proposal effect (nếu đã đề xuất)."""
    return len(state.get("child_results") or {}) + (1 if state.get("proposal") else 0)


def _delegations(outcome: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    kind = outcome.get("outcome_kind")
    if kind == "delegate":
        return list(outcome.get("assignments") or [])
    if kind == "step_approval" and (outcome.get("action") or {}).get("outcome_kind") == "delegate":
        return list(outcome["action"].get("assignments") or [])
    return None


def _explores(outcome: Mapping[str, Any]) -> bool:
    kind = outcome.get("outcome_kind")
    if kind in {"tool_request", "tool_call"}:
        return True
    return kind == "step_approval" and (outcome.get("action") or {}).get("outcome_kind") in {"tool_request", "tool_call"}


def gate_notice(policy: PlanPolicy | None, state: Mapping[str, Any], outcome: Mapping[str, Any]) -> str | None:
    """Thông báo chặn outcome vì luật kế hoạch (None = được làm). Sàn của platform, agent không bỏ qua được:

    - đã có kế hoạch được duyệt: mỗi việc giao phải khớp một bước (theo `plan_step_id`, hoặc agent nhận khớp đúng một
      bước) — giao ngoài kế hoạch phải qua kế hoạch sửa đổi;
    - `required` chưa có kế hoạch được duyệt: không mở tranh luận; việc giao + effect không vượt `min_steps - 1` đơn vị;
      `explore_before_plan: false` thì không gọi tool.
    """
    if policy is None:
        return None
    plan = load_plan(state)
    approved = plan.approved if plan is not None else None
    delegations = _delegations(outcome)
    if approved is not None:
        if delegations is not None:
            _, unmatched = link_delegations(approved, delegations, plan.attempts)
            if unmatched:
                return platform_message("plan.off_plan", agent=unmatched[0])
        return None
    config = policy.config
    if config.mode != "required":
        return None
    kind = outcome.get("outcome_kind")
    if kind == "open_debate":
        return platform_message("plan.required_debate")
    needed = len(delegations) if delegations is not None else (
        1 if kind == "human_request" and outcome.get("wait_reason") == "approval" else 0)
    if needed and units_used(state) + needed >= config.min_steps:
        return platform_message("plan.required", min_steps=str(config.min_steps))
    if not config.explore_before_plan and _explores(outcome):
        return platform_message("plan.explore_not_allowed")
    return None


def link_delegations(plan: PlanContent, delegations: list[dict[str, Any]],
                     attempts: Iterable[PlanAttempt] = ()) -> tuple[list[dict[str, Any]], list[str]]:
    """Gắn mỗi việc giao với một bước: `plan_step_id` do model ghi (bước phải tồn tại và giao cho đúng agent), hoặc —
    khi model không ghi — bước duy nhất của agent nhận chưa xong (ưu tiên bước chưa giao lần nào). Trả (delegation đã
    gắn bước, agent nhận của các việc không gắn được)."""
    by_id = {step.step_id: step for step in plan.steps}
    tried = {item.step_id for item in attempts}
    linked: list[dict[str, Any]] = []
    unmatched: list[str] = []
    taken: set[str] = set()
    for item in delegations:
        target = item.get("target_agent_id")
        step_id = item.get("plan_step_id")
        if step_id is not None:
            step = by_id.get(step_id)
            if step is None or step.agent_ref != target:
                unmatched.append(str(target))
                continue
        else:
            candidates = [step.step_id for step in plan.steps if step.agent_ref == target and step.step_id not in taken]
            fresh = [step_id for step_id in candidates if step_id not in tried]
            pick = fresh if fresh else candidates
            if len(pick) != 1:
                unmatched.append(str(target))
                continue
            step_id = pick[0]
        taken.add(step_id)
        linked.append({**item, "plan_step_id": step_id})
    return linked, unmatched


# --- Trạng thái từng bước ---


def child_outcome(result: ChildResult | Mapping[str, Any] | None) -> AttemptOutcome:
    """Kết quả một lần giao việc (ChildResult) → trạng thái lần đó; None = chưa có kết quả."""
    if result is None:
        return "running"
    parsed = result if isinstance(result, ChildResult) else ChildResult.model_validate(result)
    if parsed.status == "failed":
        return "failed"
    if parsed.human_result is not None and parsed.human_result.outcome == "cannot_do":
        return "failed"
    return "partial" if parsed.partial is not None else "succeeded"


_FROM_ATTEMPT: dict[str, PlanStepStatus] = {
    "running": "in_progress", "succeeded": "done", "partial": "partial", "failed": "failed"}


def step_statuses(plan: PlanContent, attempts: Iterable[PlanAttempt], outcome_of: Callable[[str], AttemptOutcome],
                  *, run_status: str, partial: bool = False) -> list[PlanStepProgress]:
    """Trạng thái từng bước của kế hoạch đã duyệt (cùng luật ở graph và ở API):

    - bước có việc giao: theo lần giao gần nhất (đang chạy → in_progress; xong → done; kết quả một phần → partial; lỗi
      → failed). Giao lại sau lỗi là lần mới của cùng bước;
    - bước agent tự làm (`agent_ref` None): done khi agent đã chuyển sang bước sau (bước sau đã có việc giao) hoặc khi
      run kết thúc với kết quả (partial nếu kết quả một phần); in_progress khi là bước đầu chưa xong, các bước trước đã
      xong và không có việc giao nào đang chạy;
    - run lỗi/bị hủy: bước đang làm thành failed.
    """
    attempts = list(attempts)
    terminal = run_status in {"succeeded", "failed", "cancelled"}
    latest: dict[str, PlanAttempt] = {}
    counts: dict[str, int] = {}
    for item in attempts:
        latest[item.step_id] = item
        counts[item.step_id] = counts.get(item.step_id, 0) + 1
    statuses: list[PlanStepStatus | None] = [
        _FROM_ATTEMPT[outcome_of(latest[step.step_id].delegation_key)] if step.step_id in latest else None
        for step in plan.steps]
    started_after = [any(step.step_id in latest for step in plan.steps[index + 1:]) for index in range(len(plan.steps))]
    for index, step in enumerate(plan.steps):
        if statuses[index] is not None:
            continue
        if step.agent_ref is None and run_status == "succeeded":
            statuses[index] = "partial" if partial else "done"
        elif step.agent_ref is None and started_after[index]:
            statuses[index] = "done"
        else:
            statuses[index] = "pending"
    if not terminal and "in_progress" not in statuses:
        current = next((index for index, status in enumerate(statuses) if status not in TERMINAL_STEP), None)
        if current is not None and plan.steps[current].agent_ref is None:
            statuses[current] = "in_progress"
    if run_status in {"failed", "cancelled"}:
        statuses = ["failed" if status == "in_progress" else status for status in statuses]
    return [PlanStepProgress(**step.model_dump(), status=status, attempts=counts.get(step.step_id, 0))
            for step, status in zip(plan.steps, statuses)]


def graph_outcomes(state: Mapping[str, Any]) -> Callable[[str], AttemptOutcome]:
    """Trạng thái lần giao việc theo delegation_key từ kết quả con trong state của graph."""
    by_key = {value.get("delegation_key"): value for value in (state.get("child_results") or {}).values()}
    return lambda key: child_outcome(by_key.get(key))


def plan_context(state: Mapping[str, Any]) -> PlanContext | None:
    """Kế hoạch trong context lượt model: bản đã duyệt kèm trạng thái từng bước (run đang chạy), hoặc bản đang chờ."""
    plan = load_plan(state)
    if plan is None:
        return None
    version = plan.approved or plan.pending
    if version is None:
        return None
    if plan.approved is not None:
        steps = step_statuses(plan.approved, plan.attempts, graph_outcomes(state), run_status="running")
    else:
        steps = [PlanStepProgress(**step.model_dump()) for step in version.steps]
    return PlanContext(status=plan.status, revision=version.revision, title=version.title, scope=version.scope,
                       steps=steps, assumptions=version.assumptions, open_questions=version.open_questions,
                       edited=version.edited)


def planning_option(policy: PlanPolicy | None, state: Mapping[str, Any]) -> PlanningOption | None:
    if policy is None:
        return None
    plan = load_plan(state)
    used = plan.rejections if plan is not None else 0
    return PlanningOption(mode=policy.config.mode, min_steps=policy.config.min_steps,
                          explore_before_plan=policy.config.explore_before_plan,
                          revisions_left=max(0, policy.config.max_revisions - used),
                          approval="auto" if plan_auto_applies(state) else "required")


def plan_auto_applies(state: Mapping[str, Any]) -> bool:
    """Spec 054 §2: request ở chế độ duyệt `auto` → kế hoạch (và bản sửa đổi) tự áp dụng, không proposal/wait.
    State thiếu `approval_mode` (checkpoint cũ, test dựng graph trực tiếp) giữ hành vi chờ duyệt."""
    return state.get("approval_mode") == "auto"


# Spec 054 §1 (ADR 014 quyết định 10): chỉ dẫn chung của platform ở chế độ duyệt Tự động — không theo use case.
AUTO_MODE_RULE = (
    "\n\napproval_mode=auto: người giao việc chọn chế độ Tự động — họ không duyệt từng bước và muốn kết quả mà không bị "
    "hỏi lại. Thiếu chi tiết thì chọn cách hiểu hợp lý nhất, nêu rõ giả định trong kết quả (assumptions/limitations) và "
    "làm tiếp; chỉ hỏi requester khi yêu cầu thực sự mơ hồ giữa các lựa chọn cho kết quả khác nhau đáng kể. Effect và "
    "bước rủi ro vẫn qua duyệt như bình thường."
)


def approval_mode_rule(context: Any) -> str:
    """Chỉ dẫn theo chế độ duyệt của request (ổn định trong run nên không phá prompt cache)."""
    return AUTO_MODE_RULE if getattr(context, "approval_mode", None) == "auto" else ""


def plan_approval_text(option: Any) -> tuple[str, str, str]:
    """Câu chữ theo cách kế hoạch được áp dụng (Spec 054 §2): (trước khi có kế hoạch, sau khi đề xuất, bản sửa đổi)."""
    if getattr(option, "approval", "required") == "auto":
        return ("kế hoạch được áp dụng", "Kế hoạch được áp dụng ngay (chế độ Tự động: không chờ duyệt, người dùng xem như "
                "checklist); thiếu thông tin thì nêu giả định trong assumptions thay vì hỏi lại.",
                "cũng được áp dụng ngay")
    return ("kế hoạch được duyệt", "Thiếu thông tin làm đổi kế hoạch thì hỏi requester trước. Run dừng chờ người duyệt; "
            "người duyệt có thể sửa (bản sửa là bản được duyệt) hoặc yêu cầu lập lại (xem feedback).", "phải duyệt lại")
