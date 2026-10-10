"""Đọc kế hoạch của một run và kiểm bản kế hoạch người duyệt sửa (Spec 042, plan & execute).

Quyền đọc theo run như `GET /runs/{id}` (kế thừa quyền đọc conversation/task của run, qua `PlatformServices.get_run` →
`authorize`). Nội dung kế hoạch do agent viết, không suy ra từ nguồn nên không kiểm `source.read`. Trạng thái từng bước
suy ra lúc đọc (`planning.step_statuses`) từ lần giao việc của bước (`run_plans`) + assignment/run con hiện tại, nên tiến
độ cập nhật ngay khi run con đổi trạng thái. Quyết định đi qua route approval hiện có (người duyệt = requester).
"""

from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from api.errors import ApiError
from harness.runtime.planning import AttemptOutcome, child_outcome, step_statuses, validate_plan
from harness.runtime.types import PLAN_APPROVAL_ACTION, PlanContent, PlanState, PlanVersion
from persistence.plans import load_plan, load_plans
from persistence.schema import assignments, decisions, proposals, runs
from task_services.platform import NotFound

_RUNNING = frozenset({"queued", "running", "waiting_children", "waiting_human", "waiting_parent"})


def validated_plan_edit(action: str, payload: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Bản kế hoạch người duyệt sửa → nội dung lưu cùng decision. Chỉ cho phiếu `plan.approval`; agent của từng bước
    phải là agent lập kế hoạch hoặc agent trong `allowed_agents` đã bind digest của phiếu. Sai → 422."""
    if action != PLAN_APPROVAL_ACTION:
        raise ApiError(422, "plan_edit_not_allowed", "Chỉ phiếu duyệt kế hoạch mới nhận kế hoạch đã sửa.")
    try:
        content = PlanContent.model_validate(plan)
    except ValidationError as exc:
        messages = "; ".join(item.get("msg", "") for item in exc.errors(include_url=False, include_input=False))
        raise ApiError(422, "invalid_plan_edit", f"Kế hoạch đã sửa không hợp lệ: {messages}") from exc
    cleaned, errors = validate_plan(content, agent_id=payload["agent_id"], allowed=payload.get("allowed_agents", []))
    if errors:
        raise ApiError(422, "invalid_plan_edit", "Kế hoạch đã sửa không hợp lệ: " + "; ".join(errors))
    return {"plan": cleaned.model_dump(mode="json")}


def _steps(version: PlanVersion, statuses=None, threads: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    items = statuses or version.steps
    return [{"step_id": step.step_id, "number": number, "title": step.title, "agent_ref": step.agent_ref,
             "expected_output": step.expected_output, "status": getattr(step, "status", "pending"),
             "attempts": getattr(step, "attempts", 0), "thread_ids": (threads or {}).get(step.step_id, [])}
            for number, step in enumerate(items, start=1)]


def _version(version: PlanVersion, steps: list[dict[str, Any]],
             removed: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"revision": version.revision, "title": version.title, "scope": version.scope, "steps": steps,
            "assumptions": version.assumptions, "open_questions": version.open_questions, "edited": version.edited,
            "approval": version.approval, "diff": version.diff.model_dump(mode="json") if version.diff else None,
            "removed_steps": removed or [], "created_at": version.created_at}


def _history(plan: PlanState, current: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Spec 062 (D22): các bản đã áp dụng trước bản hiện hành; mỗi bước lấy trạng thái/luồng của bước cùng `step_id` ở
    bản hiện hành hoặc danh sách bước đã bỏ (`current`), `number` là thứ tự trong chính bản đó."""
    live = {step["step_id"]: step for step in current}
    out = []
    for version in plan.history:
        steps = []
        for number, step in enumerate(version.steps, start=1):
            now = live.get(step.step_id, {})
            steps.append({"step_id": step.step_id, "number": number, "title": step.title, "agent_ref": step.agent_ref,
                          "expected_output": step.expected_output, "status": now.get("status", "pending"),
                          "attempts": now.get("attempts", 0), "thread_ids": now.get("thread_ids", [])})
        out.append({**_version(version, steps), "removed_steps": []})
    return out


def _removed(version: PlanVersion, attempts, outcome_of, threads: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Spec 062 (D6): bước đã bỏ — trạng thái theo lần giao gần nhất (nếu có), `number` là thứ tự trong danh sách bước
    đã bỏ (không phải số bước của kế hoạch)."""
    latest: dict[str, Any] = {}
    counts: dict[str, int] = {}
    for item in attempts:
        latest[item.step_id] = item
        counts[item.step_id] = counts.get(item.step_id, 0) + 1
    statuses = {"running": "in_progress", "succeeded": "done", "partial": "partial", "failed": "failed"}
    return [{"step_id": step.step_id, "number": number, "title": step.title, "agent_ref": step.agent_ref,
             "expected_output": step.expected_output,
             "status": statuses[outcome_of(latest[step.step_id].delegation_key)] if step.step_id in latest else "pending",
             "attempts": counts.get(step.step_id, 0), "thread_ids": threads.get(step.step_id, [])}
            for number, step in enumerate(version.removed_steps, start=1)]


def approval_plan_view(payload: dict[str, Any]) -> dict[str, Any]:
    """Phần `plan` của ApprovalView từ canonical payload `plan.approval`."""
    plan = PlanContent.model_validate(payload["plan"])
    version = PlanVersion(**plan.model_dump(), revision=1)
    return {"agent_ref": payload["agent_id"], "title": plan.title, "scope": plan.scope, "steps": _steps(version),
            "assumptions": plan.assumptions, "open_questions": plan.open_questions,
            "allowed_agents": payload.get("allowed_agents", []), "revision_of": payload.get("revision_of"),
            "diff": payload.get("diff")}


def step_refs_for(conn, org_id: str, parent_run_ids) -> dict[tuple[str, str], dict[str, Any]]:
    """(run cha, delegation_key) → bước kế hoạch đã duyệt mà việc giao đó thực hiện (thẻ giao việc, Spec 042)."""
    refs: dict[tuple[str, str], dict[str, Any]] = {}
    for run_id, plan in load_plans(conn, org_id, parent_run_ids).items():
        if plan.approved is None:
            continue
        numbers = {step.step_id: (number, step.title, False)
                   for number, step in enumerate(plan.approved.steps, start=1)}
        # Spec 062 (D6): việc giao của bước đã bỏ vẫn thuộc khối thẻ bước (thẻ gạch ngang).
        for number, step in enumerate(plan.approved.removed_steps, start=1):
            numbers.setdefault(step.step_id, (number, step.title, True))
        for attempt in plan.attempts:
            if attempt.step_id in numbers:
                number, title, removed = numbers[attempt.step_id]
                refs[(run_id, attempt.delegation_key)] = {"step_id": attempt.step_id, "number": number, "title": title,
                                                          "removed": removed}
    return refs


class PlanServices:
    def __init__(self, services: Any) -> None:
        self._services = services

    def get(self, verified_user_id: str, run_id: str) -> dict[str, Any]:
        run = self._services.get_run(verified_user_id, run_id=run_id)  # authorize theo quyền đọc run
        context = self._services.viewer(verified_user_id)
        org_id = context.org_id
        with self._services.engine.connect() as conn:
            row = load_plan(conn, org_id, run_id)
            if row is None:
                raise NotFound(run_id)
            plan = PlanState.model_validate(row["plan"])
            child = runs.alias("child")
            given = conn.execute(
                select(assignments.c.assignment_id, assignments.c.delegation_key, assignments.c.result,
                       assignments.c.assignee_kind, child.c.status.label("child_status"))
                .select_from(assignments.outerjoin(child, (child.c.org_id == assignments.c.org_id)
                                                   & (child.c.run_id == assignments.c.child_run_id)))
                .where(assignments.c.org_id == org_id, assignments.c.parent_run_id == run_id)).all()
            history = conn.execute(
                select(decisions.c.revision, decisions.c.choice, decisions.c.actor_id, decisions.c.comment,
                       decisions.c.payload, decisions.c.created_at)
                .where(decisions.c.org_id == org_id, decisions.c.proposal_id == plan.plan_id)
                .order_by(decisions.c.created_seq)).all()
            pending_row = None
            if (run["status"] == "waiting_human" and run.get("wait_reason") == "approval"
                    and run.get("wait_id") == plan.plan_id and plan.pending is not None):
                pending_row = conn.execute(select(proposals).where(
                    proposals.c.org_id == org_id, proposals.c.proposal_id == plan.plan_id,
                    proposals.c.revision == run["wait_revision"])).mappings().one_or_none()
        by_key = {item.delegation_key: item for item in given}

        def outcome_of(key: str) -> AttemptOutcome:
            item = by_key.get(key)
            if item is None or item.result is None:
                return "running"
            return child_outcome(item.result)

        view: dict[str, Any] = {"run_id": run_id, "agent_ref": row["agent_id"], "plan_id": plan.plan_id,
                                "status": plan.status, "approved": None, "pending": None, "pending_decision": None,
                                "updated_at": row["updated_at"]}
        if plan.approved is not None:
            threads: dict[str, list[str]] = {}
            for attempt in plan.attempts:
                item = by_key.get(attempt.delegation_key)
                if item is not None and item.assignee_kind == "agent":
                    threads.setdefault(attempt.step_id, []).append(item.assignment_id)
            partial = bool((run.get("output") or {}).get("partial")) and run["status"] == "succeeded"
            statuses = step_statuses(plan.approved, plan.attempts, outcome_of, run_status=run["status"],
                                     partial=partial)
            view["approved"] = _version(plan.approved, _steps(plan.approved, statuses, threads),
                                        _removed(plan.approved, plan.attempts, outcome_of, threads))
            view["history"] = _history(plan, [*view["approved"]["steps"], *view["approved"]["removed_steps"]])
        if plan.pending is not None:
            view["pending"] = _version(plan.pending, _steps(plan.pending))
        if pending_row is not None:
            view["pending_decision"] = {
                "proposal_id": plan.plan_id, "revision": pending_row["revision"], "version": pending_row["version"],
                "expires_at": pending_row["expires_at"], "approver_ref": pending_row["approver_ref"],
                "can_decide": pending_row["approver_ref"] == verified_user_id and pending_row["status"] == "pending",
                "allowed_agents": (pending_row["payload"] or {}).get("allowed_agents", [])}
        view["decisions"] = [{"revision": item.revision, "choice": item.choice, "actor_ref": item.actor_id,
                              "comment": item.comment, "edited": bool((item.payload or {}).get("plan")),
                              "decided_at": item.created_at} for item in history]
        return view
