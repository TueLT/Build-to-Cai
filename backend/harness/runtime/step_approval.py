"""Duyệt một bước của run (Phase H, ADR 009 bổ sung 25/09/2026).

Hai nguồn yêu cầu duyệt, cùng một proposal `step.approval`:

- **agent_request**: agent trả outcome `step_approval` cho bước nó thấy rủi ro (lớp thêm, agent không
  bỏ được điểm duyệt bắt buộc). Xin duyệt gọi tool (chỉ đọc) không thành phiếu: graph trả lại model sửa
  (AB-04, `build_agent_graph.action_problem`);
- **approval_rule**: luật duyệt của Template (corpus `requires_approval`) hoặc của platform (hành động hệ quả, đăng
  nhập, giao bước của máy tính agent — Spec 171–172, `payload.computer`), harness tự dừng trước bước dù model không xin
  (lớp sàn).

Hàm thuần trên state dict của graph; không đọc DB, không có side effect. Người duyệt là requester
(`PgProposalRecorder`). Duyệt không cấp quyền: hành động được duyệt vẫn qua kiểm quyền như thường.
"""

from collections.abc import Iterable
from typing import Any, Literal

from domain.canonical import content_digest
from harness.runtime.messages import platform_message
from harness.runtime.types import STEP_APPROVAL_ACTION, DecisionInput, Proposal, StepApprovalPayload

Origin = Literal["agent_request", "approval_rule"]


def step_proposal_id(run_id: str, seq: int) -> str:
    # Dấu ':' giữ ID dùng được trong path URL như proposal effect (`<run>:proposal`).
    return f"{run_id}:step:{seq}"


def build_step_proposal(
    state: dict[str, Any],
    *,
    description: str,
    reason: str,
    origin: Origin,
    action: dict[str, Any] | None,
    corpus_refs: Iterable[str] = (),
    computer: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """State update tạo proposal duyệt bước mới.

    Bước trước bị `revise` → revision kế tiếp của cùng proposal (người duyệt thấy chuỗi sửa);
    còn lại → proposal mới. ID/revision do harness gán, không do model khai.
    """
    previous = state.get("step_proposal")
    decision = state.get("step_decision") or {}
    seq = state.get("step_seq", 0)
    if previous and decision.get("choice") == "revise":
        proposal_id, revision = previous["proposal_id"], previous["revision"] + 1
    else:
        seq += 1
        proposal_id, revision = step_proposal_id(state["run_id"], seq), 1
    payload = StepApprovalPayload(
        title=platform_message("step.approval_title", agent=state["agent_id"]),
        summary=description, reason=reason, origin=origin, agent_id=state["agent_id"],
        action=action, corpus_refs=sorted(set(corpus_refs)), computer=computer,
    )
    proposal = Proposal(
        proposal_id=proposal_id, run_id=state["run_id"], revision=revision, action=STEP_APPROVAL_ACTION,
        recipient_ref=state["agent_id"], payload=payload,
    )
    return {"step_proposal": proposal.model_dump(mode="json"), "step_decision": None, "step_seq": seq,
            "step_pending": True}


def step_question(proposal: dict[str, Any]) -> str:
    payload = proposal["payload"]
    return platform_message("step.approval_question", agent=payload["agent_id"], description=payload["summary"],
                            reason=payload["reason"])


def step_wait(proposal: dict[str, Any]) -> dict[str, Any]:
    """Giá trị interrupt: wait approval như proposal effect, kèm câu hiển thị trong conversation."""
    return {"wait": "waiting_human", "wait_reason": "approval", "proposal": proposal,
            "question": step_question(proposal)}


def decision_feedback(proposal: dict[str, Any], decision: dict[str, Any]) -> str:
    """Quyết định của người duyệt thành feedback cho lượt model kế tiếp (comment là dữ liệu)."""
    parsed = DecisionInput.model_validate(decision)
    key = {"approve": "step.approved", "reject": "step.rejected", "revise": "step.revise"}[parsed.choice]
    text = platform_message(key, description=proposal["payload"]["summary"])
    if parsed.comment:
        text = f"{text}\n{platform_message('step.comment', comment=parsed.comment)}"
    return text


def action_key(outcome: dict[str, Any]) -> str | None:
    """Khóa so khớp hành động (tool/giao việc) để chặn làm lại đúng hành động đã bị từ chối.

    Bỏ các trường model tự đặt không đổi bản chất hành động (delegation_key, allowed_scope_ref).
    Chỉ so khớp đúng hành động, không suy luận ngữ nghĩa. None với outcome khác.
    """
    kind = outcome.get("outcome_kind")
    if kind == "tool_request":
        knowledge = dict(outcome.get("knowledge_query") or {})
        if knowledge:
            knowledge["corpus_refs"] = sorted(set(knowledge.get("corpus_refs", [])))
        body: Any = {"tool": outcome.get("tool"), "metric_query": outcome.get("metric_query"),
                     "knowledge_query": knowledge or None}
        if outcome.get("conversation_files_query"):  # Spec 063: tool file, khóa theo file/op
            body["conversation_files_query"] = outcome["conversation_files_query"]
        if outcome.get("computer_query"):  # Spec 172: hành động máy tính, khóa theo member + đối số
            body["computer_query"] = outcome["computer_query"]
    elif kind == "tool_call":
        body = {"tool_id": outcome.get("tool_id"), "args": outcome.get("args") or {}}
    elif kind == "delegate":
        body = sorted(
            [item["target_agent_id"], item["objective"].strip(), sorted(item.get("input_refs", []))]
            for item in outcome.get("assignments", [])
        )
    else:
        return None
    return content_digest({"kind": kind, "body": body})


def is_rejected(outcome: dict[str, Any], rejected: Iterable[str]) -> bool:
    if outcome.get("outcome_kind") == "tool_batch":  # Spec 043: lô có một lời gọi đã bị từ chối là bị chặn
        rejected = set(rejected)
        return any(is_rejected(call, rejected) for call in outcome.get("calls", []))
    key = action_key(outcome)
    return key is not None and key in set(rejected)
