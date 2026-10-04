"""Đổi record persistence sang view của Spec 004; chỉ đọc field đã được authorize."""

from typing import Any

from api.schemas.views import (
    AgentThreadSummary,
    AgentThreadView,
    ApprovalView,
    PlanApprovalView,
    StepApprovalView,
    ConversationFileView,
    ConversationView,
    EffectView,
    HumanTaskResultView,
    Message,
    NotificationView,
    RequestView,
    RunView,
    TaskView,
)
from persistence.message_kinds import published_message_kind
from task_services.plans import approval_plan_view


CONVERSATION_TITLE_MAX = 80


def conversation_title(text: str | None) -> str | None:
    """Spec 020: gộp khoảng trắng/xuống dòng, cắt tối đa 80 ký tự (thêm `…` khi bị cắt)."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return None
    if len(normalized) <= CONVERSATION_TITLE_MAX:
        return normalized
    return normalized[: CONVERSATION_TITLE_MAX - 1].rstrip() + "…"


def conversation_view(row: dict[str, Any]) -> ConversationView:
    """`first_message_text` chỉ có khi đọc qua `list_conversations`; hội thoại vừa tạo chưa có tin nhắn."""
    return ConversationView(
        conversation_id=row["conversation_id"],
        target_agent_id=row["target_agent_id"],
        created_at=row["created_at"],
        version=row["version"],
        title=conversation_title(row.get("first_message_text")),
        thread_count=row.get("thread_count") or 0,
        paused_at=row.get("paused_at"),
        kind=row.get("kind") or "direct",
        room_id=row.get("room_id"),
    )


def message_view(row: dict[str, Any]) -> Message:
    """Message phải có text hoặc content_ref; DB đã ràng buộc bằng check constraint."""
    return Message(
        message_id=row["message_id"],
        conversation_id=row["conversation_id"],
        sequence=row["sequence"],
        author_ref=row["author_ref"],
        request_id=row["request_id"],
        run_id=row["run_id"],
        text=row["text"],
        content_ref=row["content_ref"],
        source_refs=row["source_refs"],
        created_at=row["created_at"],
        attachments=row.get("attachments") or [],
        kind=published_message_kind(row["message_id"], row["run_id"]),
        thread_id=row.get("thread_id"),
        addressed_to=row.get("addressed_to") or [],
        requester_ref=row.get("requester_ref"),
        child_source_ids=row.get("child_source_ids") or [],
        report=row.get("report"),
        decision=row.get("decision"),
        auto_approval=row.get("auto_approval"),
        source_message_id=row.get("source_message_id"),
        approver_ref=row.get("approver_ref"),
        visibility=row.get("visibility") or "room",
        withheld=bool(row.get("withheld")),
    )


def conversation_file_view(row: dict[str, Any]) -> ConversationFileView:
    """File hội thoại (Spec 026); `table_meta` bỏ preview dòng dữ liệu (chỉ để agent đọc)."""
    meta = row.get("table_meta")
    table = None
    if meta:
        table = {key: meta[key] for key in ("row_count", "column_count", "columns", "sheets") if key in meta}
    return ConversationFileView(
        file_id=row["file_id"], conversation_id=row["conversation_id"], uploader_ref=row["uploader_ref"],
        name=row["name"], mime_type=row["mime_type"], kind=row["kind"], size_bytes=row["size_bytes"],
        sha256=row["sha256"], table_meta=table, created_at=row["created_at"], deleted_at=row["deleted_at"])


def request_view(row: dict[str, Any]) -> RequestView:
    return RequestView(
        request_id=row["request_id"],
        conversation_id=row["conversation_id"],
        requester_id=row["requester_id"],
        enqueue_sequence=row["enqueue_sequence"],
        target_agent_id=row["target_agent_id"],
        status=row["status"],
        run_id=row["run_id"],
        version=row["version"],
        failure_code=row.get("failure_code"),
        next_attempt_at=row.get("next_attempt_at"),
        queue=row.get("queue"),
        pause_state=row.get("pause_state"),
        paused_at=row.get("paused_at"),
        approval_mode=row.get("approval_mode"),
        summarizing=bool(row.get("summarizing")),
    )


def run_view(row: dict[str, Any]) -> RunView:
    output = row.get("output") or {}
    return RunView(
        config_version=row.get("config_version"),
        agent_config_revision=row.get("agent_config_revision"),
        run_id=row["run_id"],
        status=row["status"],
        wait_reason=row["wait_reason"] if row["status"] == "waiting_human" else None,
        wait_id=row.get("wait_id") if row["status"] == "waiting_human" else None,
        wait_revision=row.get("wait_revision") if row["status"] == "waiting_human" else None,
        proposal_id=(row.get("proposal") or {}).get("proposal_id"),
        agent_ref=row["agent_id"],
        child_refs=row.get("child_refs", []),
        output_refs=[value for key, value in output.items() if key.endswith("_ref") and isinstance(value, str)],
        version=row["version"],
        has_debate=bool(row.get("has_debate")),
        has_plan=bool(row.get("has_plan")),
        has_sandbox=bool(row.get("has_sandbox")),
        partial=output.get("partial") if row["status"] == "succeeded" else None,
        # Spec 051: giờ chạy lại chỉ có nghĩa khi run đang chờ provider.
        resume_after=row.get("resume_after")
        if row["status"] == "waiting_human" and row.get("wait_reason") == "provider_backoff" else None,
        stop_requested=row.get("stop_requested_at") is not None,
        wait_addressee=row.get("wait_addressee")
        if row["status"] == "waiting_human" and row.get("wait_reason") == "input" else None,
    )


def task_view(row: dict[str, Any]) -> TaskView:
    human = (row.get("result_payload") or {}).get("human_result")
    return TaskView(
        task_id=row["task_id"],
        objective=row["objective"],
        status=row["status"],
        requester_ref=row["requester_id"],
        assignee_ref=row["assignee_ref"],
        # Kind lấy từ principal nhận task; thiếu principal (dữ liệu cũ) thì mặc định agent.
        assignee_kind="user" if row.get("assignee_kind") == "user" else "agent",
        source_run_id=row.get("source_run_id"),
        conversation_id=row["conversation_id"],
        source_task_id=row["source_task_id"],
        result_ref=row["result_ref"],
        human_result=HumanTaskResultView(outcome=human["outcome"], summary=human["summary"],
                                         refs=human.get("refs", []), reason=human.get("reason", "submitted"))
        if human else None,
        version=row["version"],
    )


# Action của proposal không phải effect_type của Template (có dấu chấm, xem orchestrator/types).
_APPROVAL_KINDS = {"assignment.human_task": "assignment", "step.approval": "step", "plan.approval": "plan"}


def _step_view(payload: dict[str, Any]) -> StepApprovalView:
    return StepApprovalView(description=payload["summary"], reason=payload["reason"], origin=payload["origin"],
                            agent_ref=payload["agent_id"], action=payload.get("action"),
                            corpus_refs=payload.get("corpus_refs", []))


def approval_view(row: dict[str, Any]) -> ApprovalView:
    kind = _APPROVAL_KINDS.get(row["action"], "effect")
    return ApprovalView(
        kind=kind,
        step=_step_view(row["payload"]) if kind == "step" else None,
        plan=PlanApprovalView.model_validate(approval_plan_view(row["payload"])) if kind == "plan" else None,
        proposal_id=row["proposal_id"],
        run_id=row["run_id"],
        revision=row["revision"],
        version=row["version"],
        status=row["status"],
        action=row["action"],
        recipient_ref=row["recipient_ref"],
        canonical_payload=row["payload"],
        content_digest=row["content_digest"],
        expires_at=row["expires_at"],
        # SourceRef đầy đủ cần pipeline knowledge/metrics (Spec 006); payload hiện chỉ có ID nguồn.
        source_refs=[],
        approver_ref=row["approver_ref"],
        effect_ref=row.get("effect_ref"),
        candidates=row.get("recipient_candidates") or [],
        tool_effect=row.get("tool_effect"),
        task_effect=row.get("task_effect"),
        auto_review=_auto_review(row.get("auto_review")),
    )


def _auto_review(raw: Any) -> dict[str, Any] | None:
    """`proposals.auto_review` (Spec 054 §7) → view; chỉ verdict + lý do (model/hành động không ra API)."""
    if not isinstance(raw, dict) or raw.get("verdict") not in {"approve", "block", "none", "limit"}:
        return None
    return {"verdict": raw["verdict"], "reason": str(raw.get("reason") or "")}


def effect_view(row: dict[str, Any]) -> EffectView:
    return EffectView(**row)


def notification_view(row: dict[str, Any]) -> NotificationView:
    return NotificationView(
        notification_id=row["notification_id"],
        sequence=row["sequence"],
        kind=row["kind"],
        target_ref=row["target_ref"],
        summary=row["summary"],
        read_at=row["read_at"],
    )


def agent_thread_summary(row: dict[str, Any]) -> AgentThreadSummary:
    """Trao đổi giữa agent (Spec 037); bỏ field nội bộ (`created_seq`)."""
    return AgentThreadSummary.model_validate({key: row[key] for key in AgentThreadSummary.model_fields})


def agent_thread_view(row: dict[str, Any]) -> AgentThreadView:
    return AgentThreadView.model_validate({key: row[key] for key in AgentThreadView.model_fields})
