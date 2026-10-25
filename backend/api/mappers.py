"""Đổi record persistence sang view của Spec 004; chỉ đọc field đã được authorize."""

import re
from typing import Any

from pydantic import ValidationError

from api.schemas.views import (
    AgentThreadSummary,
    AgentThreadView,
    ApprovalView,
    ComputerStepView,
    ConversationFileView,
    ConversationView,
    EffectView,
    FileSearchHit,
    HumanTaskResultView,
    Message,
    MessageSearchHit,
    NotificationView,
    PlanApprovalView,
    RequestView,
    RunView,
    SearchConversationRef,
    SearchResults,
    StepApprovalView,
    TaskView,
)
from persistence.message_kinds import published_message_kind
from persistence.notification_preferences import category_of as notification_category
from task_services.plans import approval_plan_view

CONVERSATION_TITLE_MAX = 40
TITLE_SEPARATOR = " · "

# Review UX 04/10 (#17): tiêu đề dẫn bằng đối tượng + chủ đề, bỏ từ chỉ thời gian ở đầu — quy tắc chung theo tiếng Việt,
# không theo use case. Từ chỉ thời gian/xã giao đứng đầu tin (lặp lại để bỏ hết "Sáng nay 29/09, …").
_LEADING_NOISE = re.compile(
    r"^(?:"
    r"(?:sáng|trưa|chiều|tối|đêm)\s+(?:nay|qua|mai)|hôm\s+(?:nay|qua|kia)|ngày\s+(?:mai|kia)|bây\s+giờ"
    r"|hiện\s+(?:tại|giờ|nay)|(?:tuần|tháng|năm|quý|ca)\s+(?:này|trước|sau|tới)|(?:đầu|cuối|giữa)\s+ca(?:\s+(?:sáng|trưa|chiều|tối|đêm))?"
    r"|(?:vào\s+|lúc\s+)?(?:ngày\s+)?\d{1,2}/\d{1,2}(?:/\d{2,4})?|(?:vào\s+|lúc\s+)?\d{1,2}(?::|h)\d{2}"
    r"|cho\s+(?:tôi|mình|em)\s+(?:biết|hỏi|xem)|giúp\s+(?:tôi|mình|em)|làm\s+ơn|hãy|bạn\s+ơi|chào\s+bạn"
    r"|@\S+|[,;:.\-–—]"
    r")(?=\s|$|[,;:.?!])\s*",
    re.IGNORECASE,
)
# Mốc ngày/giờ giữa câu: bỏ khỏi chủ đề (tiêu đề không cần mốc).
_INNER_TIME = re.compile(r"\s*(?:(?:vào|lúc)\s+)?(?:ngày\s+)?\d{1,2}/\d{1,2}(?:/\d{2,4})?|\s*(?:(?:vào|lúc)\s+)?\d{1,2}:\d{2}",
                         re.IGNORECASE)
# Mã định danh (KV01, TX0361, D05…): chữ hoa + số.
_CODE = re.compile(r"^[A-ZĐ]{1,4}\d{1,6}[A-Z]?$")
_EDGE_PUNCT = ",;:.?!()\"'“”"
# Từ nối/hỏi bỏ ở hai đầu chủ đề; từ nối đứng ngay trước đối tượng được bỏ cùng đối tượng.
_LEADING_WORDS = ("bao nhiêu", "có", "của", "ở", "tại", "cho", "về", "thì", "là", "đã", "đang", "bị", "các", "những",
                  "và", "với")
_TRAILING_WORDS = ("như thế nào", "thế nào", "ra sao", "là gì", "bao nhiêu", "không", "chưa", "gì", "nào", "nhỉ", "vậy",
                   "à", "ạ")
_BEFORE_ENTITY = frozenset({"của", "ở", "tại", "cho", "về", "thuộc", "khu", "điểm"})


def _strip_leading_noise(text: str) -> str:
    previous = None
    while text and text != previous:
        previous = text
        text = _LEADING_NOISE.sub("", text, count=1).lstrip()
    return text


def _word(token: str) -> str:
    return token.strip(_EDGE_PUNCT)


def _entity_span(tokens: list[str]) -> tuple[int, int] | None:
    """Đối tượng của câu: cụm tên riêng (≥ 2 từ viết hoa liền nhau), không có thì mã định danh đầu tiên. Trả (đầu, cuối)
    theo chỉ số token. Một từ viết hoa lẻ không tính (persona test 18/10): đó thường là đầu câu thứ hai ("…trước? Cho
    tôi…") hoặc chữ đầu của tên vai trò viết kiểu câu ("Quản lý phụ trách đội xe", "Trưởng xưởng kỹ thuật")."""
    def capitalized(token: str) -> bool:
        word = _word(token)
        return len(word) > 1 and word[0].isupper() and not _CODE.match(word) and not word.isupper()

    index = 0
    while index < len(tokens):
        if capitalized(tokens[index]):
            end = index + 1
            while end < len(tokens) and capitalized(tokens[end]) and _word(tokens[end - 1]) == tokens[end - 1]:
                end += 1
            if end - index >= 2:
                return index, end
            index = end
            continue
        index += 1
    for position, token in enumerate(tokens):
        if _CODE.match(_word(token)):
            return position, position + 1
    return None


def _trim_words(text: str) -> str:
    changed = True
    while changed and text:
        changed = False
        lowered = text.lower()
        for word in _LEADING_WORDS:
            if lowered.startswith(word + " "):
                text, changed = text[len(word) + 1:].lstrip(), True
                break
        lowered = text.lower()
        for word in _TRAILING_WORDS:
            if lowered == word or lowered.endswith(" " + word):
                text, changed = text[: len(text) - len(word)].rstrip(), True
                break
        stripped = text.strip(" " + _EDGE_PUNCT)
        changed = changed or stripped != text
        text = stripped
    return text


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    if " " in head[limit // 2:]:
        head = head[: head.rfind(" ")]
    return head.rstrip(" " + _EDGE_PUNCT) + "…"


def conversation_title(text: str | None) -> str | None:
    """Tiêu đề hội thoại từ tin nhắn đầu tiên (Spec 020; review UX 04/10 #17): gộp khoảng trắng, bỏ từ chỉ thời gian/xã
    giao ở đầu ("Sáng nay", "29/09", "Cho tôi biết"…), dẫn bằng đối tượng + chủ đề ("Ba Đình · tỷ lệ sẵn sàng") khi tìm
    được đối tượng (tên riêng hoặc mã), tối đa 40 ký tự (thêm `…` khi bị cắt). Không có đối tượng thì giữ câu đã bỏ phần
    đầu; câu chỉ có từ chỉ thời gian thì giữ nguyên câu."""
    normalized = " ".join((text or "").split())
    if not normalized:
        return None
    body = _strip_leading_noise(normalized) or normalized
    tokens = body.split(" ")
    span = _entity_span(tokens)
    if span is None:
        if body != normalized:  # đã bỏ phần đầu: câu còn lại bắt đầu bằng chữ hoa
            body = body[:1].upper() + body[1:]
        return _cut(body, CONVERSATION_TITLE_MAX)
    start, end = span
    entity = _word(" ".join(tokens[start:end]))
    before = tokens[:start]
    if before and _word(before[-1]).lower() in _BEFORE_ENTITY:
        before = before[:-1]
    rest = [*before, *tokens[end:]]
    topic = _trim_words(" ".join(_INNER_TIME.sub("", " ".join(rest)).split()))
    if topic and start > 0 and not _CODE.match(_word(tokens[0])) and not _word(tokens[0]).isupper():
        topic = topic[:1].lower() + topic[1:]  # từ đầu câu chuyển vào giữa tiêu đề
    if not topic:
        return _cut(entity, CONVERSATION_TITLE_MAX)
    return _cut(f"{entity}{TITLE_SEPARATOR}{topic}", CONVERSATION_TITLE_MAX)


def conversation_view(row: dict[str, Any]) -> ConversationView:
    """`first_message_text` chỉ có khi đọc qua `list_conversations`; hội thoại vừa tạo chưa có tin nhắn. Tên người dùng
    đặt (`title`, Spec 140 D18) thắng tên tự động."""
    return ConversationView(
        conversation_id=row["conversation_id"],
        target_agent_id=row["target_agent_id"],
        created_at=row["created_at"],
        version=row["version"],
        title=row.get("title") or conversation_title(row.get("first_message_text")),
        thread_count=row.get("thread_count") or 0,
        paused_at=row.get("paused_at"),
        kind=row.get("kind") or "direct",
        room_id=row.get("room_id"),
        waiting_reason=row.get("waiting_reason"),
        waiting_since=row.get("waiting_since"),
        waiting_proposal_id=row.get("waiting_proposal_id"),
        working=bool(row.get("working")),
        unread=bool(row.get("unread")),
        awaiting_routine=bool(row.get("awaiting_routine")),
    )


def _search_conversation(meta: dict[str, Any]) -> SearchConversationRef:
    return SearchConversationRef(
        conversation_id=meta["conversation_id"], kind=meta["kind"], room_id=meta.get("room_id"),
        title=(meta.get("title") or conversation_title(meta.get("first_message_text")) or None),
        target_agent_id=meta.get("target_agent_id"),
    )


def search_results(result: dict[str, Any]) -> SearchResults:
    """`SearchServices.search` → contract; tên hội thoại như danh sách (tên đặt, tên tự động, tên phòng)."""
    return SearchResults(
        messages=[MessageSearchHit(message_id=hit["message_id"], author_ref=hit["author_ref"],
                                   created_at=hit["created_at"], snippet=hit["snippet"],
                                   conversation=_search_conversation(hit["conversation"]))
                  for hit in result["messages"]],
        files=[FileSearchHit(file_id=hit["file_id"], name=hit["name"], mime_type=hit["mime_type"],
                             created_at=hit["created_at"], conversation=_search_conversation(hit["conversation"]))
               for hit in result["files"]],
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
        withheld_reason=row.get("withheld_reason") if row.get("withheld") else None,
        shared_by=row.get("shared_by"),
        sources_withheld=bool(row.get("sources_withheld")),
        follow_up_assignment_id=row.get("follow_up_assignment_id"),
        choices=None if row.get("withheld") else row.get("choices"),
        choice_answers=row.get("choice_answers"),
    )


def conversation_file_view(row: dict[str, Any]) -> ConversationFileView:
    """File hội thoại (Spec 026; file agent lưu — Spec 031 §1); `table_meta` bỏ preview dòng dữ liệu (chỉ để agent
    đọc)."""
    meta = row.get("table_meta")
    table = None
    if meta:
        table = {key: meta[key] for key in ("row_count", "column_count", "columns", "sheets") if key in meta}
    return ConversationFileView(
        file_id=row["file_id"], conversation_id=row["conversation_id"], uploader_ref=row["uploader_ref"],
        name=row["name"], mime_type=row["mime_type"], kind=row["kind"], size_bytes=row["size_bytes"],
        sha256=row["sha256"], table_meta=table, text_meta=row.get("text_meta"), created_at=row["created_at"],
        deleted_at=row["deleted_at"],
        origin=row.get("origin") or "user", agent_id=row.get("agent_id"), source_run_id=row.get("source_run_id"))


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
        follow_up_assignment_id=row.get("follow_up_assignment_id"),
        task_number=row.get("task_number"),
        result_task_id=row.get("result_task_id"),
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
_APPROVAL_KINDS = {"assignment.human_task": "assignment", "step.approval": "step", "plan.approval": "plan",
                   "template.change": "template_change"}


_COMPUTER_STEP_FIELDS = ("kind", "action_id", "session_id", "tool", "member", "url", "title", "domain", "origin",
                         "target_name", "reason", "reason_detail", "handoff_kind", "description", "device_id")


def _computer_step(data: Any) -> ComputerStepView | None:
    """Thẻ máy tính của payload (executor ghi, đã bind digest); hình dạng lạ → None (thẻ vẫn duyệt được bằng mô tả)."""
    if not isinstance(data, dict):
        return None
    values = {key: data[key] for key in _COMPUTER_STEP_FIELDS if data.get(key) is not None}
    highlight = data.get("highlight")
    if isinstance(highlight, dict) and {"x", "y", "width", "height"} <= highlight.keys():
        values["highlight"] = {key: highlight[key] for key in ("x", "y", "width", "height")}
    viewport = data.get("viewport")
    if isinstance(viewport, list) and len(viewport) == 2:
        values["viewport"] = viewport
    try:
        return ComputerStepView.model_validate(values)
    except ValidationError:
        return None


def _step_view(payload: dict[str, Any]) -> StepApprovalView:
    return StepApprovalView(description=payload["summary"], reason=payload["reason"], origin=payload["origin"],
                            agent_ref=payload["agent_id"], action=payload.get("action"),
                            corpus_refs=payload.get("corpus_refs", []), computer=_computer_step(payload.get("computer")))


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
        template_update=_template_update(row),
        rule_offer=row.get("rule_offer"),
        rule_offer_blocked=row.get("rule_offer_blocked"),
        editable_fields=row.get("editable_fields") or [],
        edited=row.get("edited"),
    )


def _template_update(row: dict[str, Any]) -> dict[str, Any] | None:
    """Spec 065 §7, Spec 090 §6: preview của phiếu `template_update` (diff theo file, version gốc) → view; None với phiếu
    khác."""
    preview = row.get("preview")
    if row.get("action") != "template_update" or not isinstance(preview, dict) or preview.get("kind") != "template_update":
        return None
    keys = ("status", "base_version", "template_id", "template_name", "note", "ticket_refs", "files", "items",
            "access_warnings", "code", "message")
    return {key: preview[key] for key in keys if key in preview}


def _auto_review(raw: Any) -> dict[str, Any] | None:
    """`proposals.auto_review` (Spec 054 §7) → view; chỉ verdict + lý do (model/hành động không ra API)."""
    if not isinstance(raw, dict) or raw.get("verdict") not in {"approve", "block", "none", "limit", "ask"}:
        return None
    return {"verdict": raw["verdict"], "reason": str(raw.get("reason") or "")}


def effect_view(row: dict[str, Any]) -> EffectView:
    return EffectView(**row)


def notification_view(row: dict[str, Any]) -> NotificationView:
    return NotificationView(
        notification_id=row["notification_id"],
        sequence=row["sequence"],
        kind=row["kind"],
        category=notification_category(row["kind"]),
        target_ref=row["target_ref"],
        summary=row["summary"],
        read_at=row["read_at"],
        created_at=row["created_at"],
    )


def agent_thread_summary(row: dict[str, Any]) -> AgentThreadSummary:
    """Trao đổi giữa agent (Spec 037); bỏ field nội bộ (`created_seq`)."""
    return AgentThreadSummary.model_validate({key: row[key] for key in AgentThreadSummary.model_fields})


def agent_thread_view(row: dict[str, Any]) -> AgentThreadView:
    return AgentThreadView.model_validate({key: row[key] for key in AgentThreadView.model_fields})
