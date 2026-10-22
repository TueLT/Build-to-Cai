"""Bộ duyệt tự động trên PostgreSQL (Spec 054 §7, ADR 014): `AutoApprovalPort` của `Coordinator`.

Gọi khi graph dừng chờ duyệt một proposal effect, trước khi run thành `waiting_human`:

1. Proposal (proposal_id, revision) đã ghi → lần gọi lại sau crash: bộ duyệt đã duyệt thì hoàn tất decision (nếu thiếu)
   và trả `approve`; còn lại None (đường người như cũ, không gọi model lần hai).
2. Không xét (None): không phải effect của Template, request không ở `auto` (`turn_requests.approval_mode`, pin theo
   request gốc của cây run), đường duyệt của effect là `human` (Spec 091 §3), run không có request/effect đã pin.
3. Request đã chạm ngưỡng chặn (3 liên tiếp / 20 tổng) → proposal về requester, `auto_review.verdict = limit`.
4. Gọi model (span `approval.classifier` trong LangSmith, token tính vào cây run của request). `approve` → ghi proposal
   không thông báo + decision của bộ duyệt thay requester (`on_behalf_of`, audit `approved_by_classifier`) + message
   `auto_approval` "Đã tự duyệt: … — lý do: …" + đặt lại bộ đếm liên tiếp, cùng một transaction với decision. `block` →
   tăng bộ đếm, audit `approval.classifier_blocked`, proposal về requester kèm lý do. Không kết luận → proposal về
   requester kèm lý do (không tính là lần chặn).

Đầu vào model chỉ gồm tin nhắn của requester và thẻ effect (`approval_classifier.effect_card`), không đọc kết quả tool,
nội dung tài liệu hay state của graph. Bộ đếm tăng ngoài transaction ghi proposal: crash giữa hai bước có thể đếm dư một
lần (không đếm thiếu).

Spec 167 §2: ở chế độ Tự động, quy tắc duyệt của tổ chức + requester (`persistence.approval_rules`) đổi đường gốc
(`template.approval_rules.rule_route`): Hỏi trước có phạm vi khớp → proposal về requester với `auto_review.verdict = ask`
(không gọi model); quy tắc Tự cho phép hạ đường `human` xuống bộ duyệt "chỉ theo quy tắc" khi effect không bị chặn hạ
(`rule_limit`). Quy tắc liên quan đi vào đầu vào model. Kết luận `ask` của model không tính là lần chặn.
"""

import logging
from typing import Any

from sqlalchemy import Engine, func, insert, or_, select, text, update

from harness.coordination.approval_classifier import (
    CLASSIFIER_ACTOR, AutoReview, ClassifierPort, RuleInput, action_label, classifier_input, effect_card,
    input_document, is_effect_proposal, limit_reason, review_route,
)
from harness.coordination.approval_mode import approval_mode_for_request
from harness.runtime.metering import metering_scope
from persistence.approval_rules import applicable_rules
from persistence.approvals import PgApprovalStore, PgProposalRecorder
from persistence.audit import append_audit
from persistence.effect import effect_statuses
from persistence.lease_fence import check_in
from persistence.outbox import append_event
from persistence.schema import conversations, messages, principals, proposals, turn_requests
from template.approval_rules import RuleDecision, effect_key, rule_limit, rule_route
from template.effects import approval_route, pinned_effect

logger = logging.getLogger("cai.approval_classifier")

AUTO_APPROVAL_KEY = "auto_approval"

# Spec 111 §6: số tin requester gần nhất tra khi xét URL đã thấy chưa.
REQUESTER_TEXTS_LIMIT = 200
_ROOT_OBJECTIVE_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, objective, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.objective, u.depth + 1 FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT objective FROM up WHERE parent_run_id IS NULL
    """
)
_ROOT_REQUEST_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, request_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.request_id, u.depth + 1 FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT t.request_id, t.org_id, t.requester_id, t.conversation_id, t.enqueue_sequence, t.auto_review_blocks,
           t.auto_review_consecutive_blocks
    FROM up JOIN turn_requests t ON t.request_id = up.request_id
    WHERE up.parent_run_id IS NULL
    """
)


def auto_approval_message_id(run_id: str, proposal_id: str, revision: int) -> str:
    """ID message "Đã tự duyệt" (loại `auto_approval`, `persistence.message_kinds`)."""
    return f"msg:{run_id}:{AUTO_APPROVAL_KEY}:{proposal_id}:{revision}"


def auto_approval_text(action: str, reason: str) -> str:
    return f"Đã tự duyệt: {action} — lý do: {reason}"


def is_auto_approval_message(message_id: str, run_id: str | None) -> bool:
    return bool(run_id) and message_id.startswith(f"msg:{run_id}:{AUTO_APPROVAL_KEY}:")


def attach_auto_approvals(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
    """Message `auto_approval` của trang → `row["auto_approval"]` (proposal, revision, hành động, lý do) đọc từ
    `proposals.auto_review` của đúng revision, kèm trạng thái effect của phiếu (`effect_status`, Spec 081); message
    khác không đổi."""
    keys: dict[str, tuple[str, int]] = {}
    for row in rows:
        if not is_auto_approval_message(row["message_id"], row.get("run_id")):
            continue
        tail = row["message_id"].removeprefix(f"msg:{row['run_id']}:{AUTO_APPROVAL_KEY}:")
        proposal_id, _, revision = tail.rpartition(":")
        if proposal_id and revision.isdigit():
            keys[row["message_id"]] = (proposal_id, int(revision))
    if not keys:
        return
    found = {(item.proposal_id, item.revision): item.auto_review or {} for item in conn.execute(
        select(proposals.c.proposal_id, proposals.c.revision, proposals.c.auto_review).where(
            proposals.c.org_id == org_id, proposals.c.proposal_id.in_({key[0] for key in keys.values()})))}
    statuses = effect_statuses(conn, org_id, set(keys.values()))
    for row in rows:
        key = keys.get(row["message_id"])
        record = found.get(key) if key else None
        if record is not None and record.get("verdict") == "approve":
            row["auto_approval"] = {"proposal_id": key[0], "proposal_revision": key[1],
                                    "action": str(record.get("action") or ""), "reason": str(record.get("reason") or ""),
                                    "effect_status": statuses.get(key)}


def requester_messages(conn, request: Any, *, limit: int = 40) -> list[str]:
    """Tin requester đã gửi trong hội thoại chính, tới request này (kể cả trả lời trong lúc chạy); không lấy tin
    của request xếp sau, không lấy tin agent/kết quả tool."""
    later = turn_requests.c.enqueue_sequence > request.enqueue_sequence
    rows = conn.execute(
        select(messages.c.text).select_from(messages.outerjoin(
            turn_requests, (turn_requests.c.org_id == messages.c.org_id)
            & (turn_requests.c.request_id == messages.c.request_id)))
        .where(messages.c.org_id == request.org_id, messages.c.conversation_id == request.conversation_id,
               messages.c.author_ref == request.requester_id, messages.c.thread_id.is_(None),
               messages.c.text.is_not(None), or_(turn_requests.c.request_id.is_(None), ~later))
        .order_by(messages.c.sequence.desc()).limit(limit)
    ).scalars().all()
    return list(reversed(rows))


def requester_texts(conn, run_id: str) -> list[str]:
    """Spec 111 §6: chữ do người viết của cây run: objective của run gốc (tin nhắn, routine, việc giao) và tin requester
    trong hội thoại tới request gốc. Không có chữ agent viết (objective của run con, câu trả lời)."""
    root = conn.execute(_ROOT_OBJECTIVE_SQL, {"run_id": run_id}).scalar()
    request = conn.execute(_ROOT_REQUEST_SQL, {"run_id": run_id}).one_or_none()
    said = requester_messages(conn, request, limit=REQUESTER_TEXTS_LIMIT) if request is not None else []
    return [*([root] if root else []), *said]


class PgAutoApprover:
    """`budget`: `TreeBudgetPort` có `record_tokens` (usage của lời gọi vào cây run của request); None = không ghi.
    `tracer`: span `approval.classifier` (`run_step`); mặc định không trace."""

    def __init__(self, engine: Engine, *, classifier: ClassifierPort, recorder: PgProposalRecorder,
                 store: PgApprovalStore | None = None, budget: Any = None, tracer: Any = None) -> None:
        self._engine = engine
        self._classifier = classifier
        self._recorder = recorder
        self._store = store or PgApprovalStore(engine)
        self._budget = budget
        self._tracer = tracer

    # --- Port ---

    def review(self, run: Any, proposal: dict[str, Any]) -> AutoReview | None:
        if not is_effect_proposal(proposal):
            return None
        proposal_id, revision = str(proposal["proposal_id"]), int(proposal["revision"])
        with self._engine.connect() as conn:
            existing = conn.execute(select(proposals.c.status, proposals.c.auto_review).where(
                proposals.c.org_id == run.org_id, proposals.c.proposal_id == proposal_id,
                proposals.c.revision == revision)).one_or_none()
            if existing is not None:
                return self._replayed(run, proposal, existing)
            request = conn.execute(_ROOT_REQUEST_SQL, {"run_id": run.run_id}).one_or_none()
            if request is None:
                return None  # run không gắn request (không biết chế độ): người duyệt
            mode = approval_mode_for_request(conn, run.org_id, request.request_id)
            pinned = pinned_effect(conn, run.run_id, str(proposal["action"]))
            # Spec 091 §3: đường duyệt suy ra (annotation tool / người nhận) hoặc `approval` của Template.
            approval = approval_route(pinned[0], pinned[1], recipient_ref=str(proposal.get("recipient_ref") or ""),
                                      requester_id=run.initiator_id) if pinned else None
            rules = None
            if pinned and approval is not None and mode == "auto":
                # Spec 167 §2: quy tắc của tổ chức + requester đổi đường gốc.
                rules = rule_route(approval, limited=rule_limit(*pinned) is not None,
                                   rules=applicable_rules(conn, run.org_id, request.requester_id),
                                   key=effect_key(pinned[0], pinned[1], run.agent_id))
                approval = "human" if rules.route == "human" else "auto"
            route = review_route(proposal, mode=mode, approval=approval,
                                 consecutive_blocks=request.auto_review_consecutive_blocks,
                                 total_blocks=request.auto_review_blocks)
            if route == "human":
                if rules is not None and rules.ask_rule is not None:
                    return self._ask_first(run, proposal, rules)
                return None
            if route == "classify" and getattr(self._classifier, "rules_only", False) and not (rules and rules.rules):
                return None  # bộ duyệt giả chỉ xét theo quy tắc (model scripted): không quy tắc thì đường người như cũ
            if route == "classify":
                said = self._requester_messages(conn, request)
                label = self._recipient_label(conn, run.org_id, pinned[1], str(proposal["recipient_ref"]))
        if route == "limit":
            limited = limit_reason(request.auto_review_consecutive_blocks, request.auto_review_blocks) or ""
            record = {"verdict": "limit", "reason": limited}
            self._recorder.record_proposal(run, proposal, auto_review=record)
            return AutoReview(approved=False, verdict="limit", reason=limited)

        effect = pinned[1]
        preview = self._recorder.preview_for(run, proposal) if effect.kind == "tool" else None
        from task_services.platform import tool_write_preview

        card = effect_card(action=effect.effect_type, kind=effect.kind, description=effect.description,
                           recipient_ref=str(proposal["recipient_ref"]), recipient_label=label,
                           payload=proposal.get("payload") or {}, preview=tool_write_preview(preview))
        request_input = classifier_input(said, card, rules=_rule_inputs(rules), mode=(
            "rules_only" if rules is not None and rules.route == "rules_only" else "normal"))
        tracer = self._tracer
        # Spec 122 §1: usage của bộ duyệt tính cho run/agent đề xuất effect.
        with metering_scope(org_id=run.org_id, run_id=run.run_id, agent_id=run.agent_id, purpose="approval"):
            if tracer is None:
                result = self._classifier.classify(request_input)
            else:
                with tracer.run_step(run.run_id, "approval.classifier", input_document(request_input)) as outputs:
                    result = self._classifier.classify(request_input)
                    outputs.update(verdict=result.verdict, reason=result.reason, model=result.model)
        self._record_usage(run, result)
        record = {"verdict": result.verdict, "reason": result.reason, "model": result.model,
                  "action": action_label(card)}
        if result.verdict == "approve":
            self._recorder.record_proposal(run, proposal, preview=preview, auto_review=record, notify=False)
            self._approve(run, proposal, record, request.request_id)
            return AutoReview(approved=True, verdict="approve", reason=result.reason)
        if result.verdict == "block":
            self._count_block(run, proposal, request.request_id)
        self._recorder.record_proposal(run, proposal, preview=preview, auto_review=record)
        return AutoReview(approved=False, verdict=result.verdict, reason=result.reason)

    # --- Internal ---

    def _ask_first(self, run: Any, proposal: dict[str, Any], rules: RuleDecision) -> AutoReview:
        """Spec 167 §2: quy tắc Hỏi trước có phạm vi khớp → phiếu cho requester, lý do là câu của quy tắc."""
        rule = rules.ask_rule
        reason = f"Quy tắc Hỏi trước: {rule.text}"
        self._recorder.record_proposal(run, proposal, auto_review={"verdict": "ask", "reason": reason,
                                                                   "rule_id": rule.rule_id})
        return AutoReview(approved=False, verdict="ask", reason=reason)

    def _replayed(self, run: Any, proposal: dict[str, Any], existing: Any) -> AutoReview | None:
        record = existing.auto_review or {}
        if record.get("verdict") != "approve":
            return None  # proposal đã về người (hoặc không qua bộ duyệt): đường người như cũ
        if existing.status == "pending":  # crash giữa ghi proposal và ghi decision: hoàn tất decision
            with self._engine.connect() as conn:
                request = conn.execute(_ROOT_REQUEST_SQL, {"run_id": run.run_id}).one_or_none()
            self._approve(run, proposal, record, request.request_id if request is not None else None)
        elif existing.status != "approved":
            return None
        return AutoReview(approved=True, verdict="approve", reason=str(record.get("reason") or ""))

    def _approve(self, run: Any, proposal: dict[str, Any], record: dict[str, Any], request_id: str | None) -> None:
        proposal_id, revision = str(proposal["proposal_id"]), int(proposal["revision"])
        current = self._store.get_proposal(run.org_id, proposal_id, revision)
        reason = str(record.get("reason") or "")

        def also(conn, row) -> None:
            if request_id is not None:
                conn.execute(update(turn_requests).where(
                    turn_requests.c.org_id == run.org_id, turn_requests.c.request_id == request_id,
                ).values(auto_review_consecutive_blocks=0))
            self._post_message(conn, run, request_id, proposal_id, revision,
                               auto_approval_text(str(record.get("action") or proposal.get("action")), reason))

        self._store.append_decision(run.org_id, proposal_id, revision, CLASSIFIER_ACTOR, "approve", current.version,
                                    f"Bộ duyệt tự động: {reason}", on_behalf_of=run.initiator_id, also=also)

    def _count_block(self, run: Any, proposal: dict[str, Any], request_id: str) -> None:
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease
            conn.execute(update(turn_requests).where(
                turn_requests.c.org_id == run.org_id, turn_requests.c.request_id == request_id,
            ).values(auto_review_blocks=turn_requests.c.auto_review_blocks + 1,
                     auto_review_consecutive_blocks=turn_requests.c.auto_review_consecutive_blocks + 1))
            append_audit(conn, org_id=run.org_id, actor_id=CLASSIFIER_ACTOR, event="approval.classifier_blocked",
                         resource_type="approval", resource_id=str(proposal["proposal_id"]), decision="block",
                         run_id=run.run_id, agent_id=run.agent_id, subject_id=run.initiator_id,
                         reason_code=f"r{proposal['revision']}")

    def _record_usage(self, run: Any, result: Any) -> None:
        if self._budget is None or not (result.input_tokens or result.output_tokens):
            return
        try:
            self._budget.record_tokens(run.run_id, agent_id=run.agent_id, input_tokens=result.input_tokens,
                                       output_tokens=result.output_tokens,
                                       cached_input_tokens=result.cached_input_tokens)
        except Exception:  # sổ usage không được làm hỏng run
            logger.warning("run %s: không ghi được token của bộ duyệt tự động", run.run_id, exc_info=True)

    @staticmethod
    def _requester_messages(conn, request: Any) -> list[str]:
        return requester_messages(conn, request)

    @staticmethod
    def _recipient_label(conn, org_id: str, effect: Any, recipient_ref: str) -> str:
        if effect.kind == "tool":
            return f"tool {effect.tool}"
        name = conn.execute(select(principals.c.display_name).where(
            principals.c.org_id == org_id, principals.c.principal_id == recipient_ref)).scalar_one_or_none()
        return name or recipient_ref

    @staticmethod
    def _post_message(conn, run: Any, request_id: str | None, proposal_id: str, revision: int, body: str) -> None:
        """Mục "Đã tự duyệt" theo thứ tự thời gian của hội thoại (không nút). Không vào history của model."""
        if not run.conversation_id:
            return
        message_id = auto_approval_message_id(run.run_id, proposal_id, revision)
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.org_id == run.org_id, conversations.c.conversation_id == run.conversation_id,
        ).with_for_update()).one()
        if conn.execute(select(messages.c.message_id).where(messages.c.message_id == message_id)).first():
            return
        sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
            messages.c.org_id == run.org_id, messages.c.conversation_id == run.conversation_id,
        )).scalar() or 0) + 1
        conn.execute(insert(messages).values(
            message_id=message_id, org_id=run.org_id, conversation_id=run.conversation_id, sequence=sequence,
            author_ref=run.agent_id, request_id=request_id, run_id=run.run_id, text=body, source_refs=[]))
        append_event(conn, org_id=run.org_id, aggregate_type="message", aggregate_id=message_id,
                     event_type="message.created",
                     payload={"conversation_id": run.conversation_id, "message_id": message_id, "sequence": sequence},
                     audience={"conversation_id": run.conversation_id}, correlation_id=run.run_id)


def _rule_inputs(rules: RuleDecision | None) -> list[RuleInput]:
    if rules is None:
        return []
    return [RuleInput(behavior=rule.behavior, text=rule.text, owner=rule.owner, matches_scope=rule.scoped)
            for rule in rules.rules]
