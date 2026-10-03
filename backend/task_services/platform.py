"""Service cho các route platform: kiểm quyền rồi mới đọc/ghi persistence.

Mọi method nhận `verified_user_id` là danh tính ĐÃ được xác minh ở tầng API. Org lấy từ record
principal, không lấy từ client. Không có method nào trả dữ liệu trước khi authorize.

Hai tầng kiểm, cả hai đều bắt buộc (Spec 005 §2–§3):

1. **Membership/ownership** đọc từ record: conversation của ai, task giao cho ai, proposal ai duyệt.
   Resource tạo lúc chạy nên không thể có grant đặt trước cho từng ID.
2. **Policy grant** trên resource mang ID của *người*: `task.read` trên `task:<user>` nghĩa là
   "được đọc việc giao cho người này". Quy ước resource này là đề xuất, cần chốt cùng registry (T04).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, func, or_, select, update

from domain.canonical import proposal_content_digest
from domain.sources import parse_file_source_id, source_resource_id
from persistence.sandbox import has_executions
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import ApprovalRequirement, Authorization, Decision
from governance.auth.evaluator import PolicyEvaluator
from governance.ports import PolicyRepository
from governance.auth.scopes import derive_scope_entries, narrow_scope_entries
from persistence.audit import UNKNOWN_ORG_ID, PgAuditSink
from persistence.approvals import ApprovalConflict, PgApprovalStore
from persistence.effect import effect_payload_of
from persistence.identity import PgContextResolver, PgIdentityStore, UnknownPrincipal
from persistence.queue import IdempotencyConflict, TurnQueue
from persistence.replies import ReplyIdempotencyConflict, RunReplyStore, WaitAlreadyAnswered
from persistence.schema import (
    assignments,
    conversations,
    decisions,
    effects,
    messages,
    notifications,
    principals,
    proposals,
    receipts,
    runs,
    run_config_snapshots,
    run_debates,
    run_plans,
    tasks,
    turn_requests,
)
from runtime_config import positive_number
from task_services.pagination import InvalidCursor, Page, decode_cursor, encode_cursor, paginate, resolve_limit


# Notification trỏ tới task: chỉ hiện/đánh dấu đọc khi viewer vẫn đọc được task đó.
TASK_NOTIFICATION_KINDS = frozenset({"task.assigned", "task.cancelled"})


class Denied(Exception):
    """Authorization deny; API map sang 403 (hoặc 404 khi cần che sự tồn tại)."""

    def __init__(self, reason_code: str) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code


class ApprovalRequired(Denied):
    """Policy cho phép nhưng approval rule bắt action phải được con người duyệt trước.

    Caller nào có luồng duyệt cho action (ví dụ giao human task → proposal duyệt giao việc) gọi
    `authorize(..., approval_handled=True)` và tự xử lý `decision.approval`. Caller khác không có
    luồng duyệt nên fail closed: không thực hiện action, API trả 403 `approval_required`.
    Approval không mở deny và không tự cấp quyền (policy decisions).
    """

    def __init__(self) -> None:
        super().__init__("approval_required")


class NotFound(LookupError):
    pass


class Conflict(Exception):
    pass


_PREVIEW_TEXT = ("summary", "name", "link", "sheet", "target", "modified_time")
_CHANGE_TEXT = ("kind", "before_formula", "value_after")


def tool_write_preview(raw: Any) -> dict[str, Any] | None:
    """Bản xem trước lưu cùng proposal (Spec 032 §3) → dạng `ToolWritePreviewView`; dữ liệu server trả nên chỉ giữ
    field đã biết, ép kiểu, cắt độ dài. Không có → None; sai dạng → `unavailable` (`invalid_preview`)."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.get("status") not in {"ok", "unavailable"}:
        return {"status": "unavailable", "code": "invalid_preview"}

    def text(value: Any, limit: int = 2000) -> str | None:
        return None if value is None else str(value)[:limit]

    if raw["status"] == "unavailable":
        return {"status": "unavailable", "code": text(raw.get("code"), 64) or "unavailable"}
    changes = []
    for item in raw.get("changes") or []:
        if isinstance(item, dict) and item.get("cell") is not None:
            changes.append({"cell": text(item["cell"], 40), "before": text(item.get("before")) or "",
                            "after": text(item.get("after")) or "",
                            **{key: text(item.get(key)) for key in _CHANGE_TEXT if item.get(key) is not None}})
    blocked = raw.get("blocked")
    return {"status": "ok", **{key: text(raw.get(key), 500) for key in _PREVIEW_TEXT},
            "changes": changes[:200],
            "changes_total": raw["changes_total"] if isinstance(raw.get("changes_total"), int) else len(changes),
            "changes_truncated": bool(raw.get("changes_truncated")) or len(changes) > 200,
            "warnings": [text(item, 500) for item in raw.get("warnings") or [] if item is not None][:20],
            "blocked": {"code": text(blocked.get("code"), 64) or "blocked", "message": text(blocked.get("message")) or ""}
            if isinstance(blocked, dict) else None}


def reply_payload(wait_id: str, wait_revision: int, text: str, judgment: dict[str, Any] | None = None,
                  attachment_refs: list[str] | None = None) -> dict[str, Any]:
    """Nội dung canonical của reply để bind digest (Spec 005 §3); phân xử tranh luận (Spec 019) và file đính kèm
    (Spec 026) chỉ có mặt khi được gửi, nên digest của reply thường không đổi."""
    payload: dict[str, Any] = {"wait_id": wait_id, "wait_revision": wait_revision, "text": text}
    if judgment is not None:
        payload["judgment"] = judgment
    if attachment_refs:
        payload["attachment_refs"] = list(attachment_refs)
    return payload


def message_payload(text: str, target_agent_id: str, attachment_refs: list[str] | None = None) -> dict[str, Any]:
    """Nội dung canonical của tin nhắn để bind digest; `attachment_refs` (Spec 026) chỉ có mặt khi có file, nên digest
    của tin nhắn không đính kèm giữ nguyên."""
    payload: dict[str, Any] = {"text": text, "target_agent_id": target_agent_id}
    if attachment_refs:
        payload["attachment_refs"] = list(attachment_refs)
    return payload


@dataclass(frozen=True)
class Enqueued:
    request_id: str
    message_id: str
    conversation_id: str
    correlation_id: str


class PlatformServices:
    def __init__(
        self,
        engine: Engine,
        *,
        policies: PolicyRepository,
        resolver: PgContextResolver | None = None,
        queue: TurnQueue | None = None,
        approvals: PgApprovalStore | None = None,
        identities: PgIdentityStore | None = None,
        replies: RunReplyStore | None = None,
    ) -> None:
        self._engine = engine
        self._policies = policies
        self.resolver = resolver or PgContextResolver(engine)
        self.queue = queue or TurnQueue(engine)
        self.approvals = approvals or PgApprovalStore(engine)
        self.identities = identities or PgIdentityStore(engine)
        self.replies = replies or RunReplyStore(engine)

    @property
    def engine(self) -> Engine:
        """Engine dùng chung cho service khác cùng tầng (ví dụ StreamService)."""
        return self._engine

    # --- Authorization ---

    def _evaluator(self, org_id: str) -> PolicyEvaluator:
        return PolicyEvaluator(self._policies.current_policy(org_id), self.resolver)

    def viewer(self, verified_user_id: str) -> ExecutionContext:
        try:
            org_id = self.resolver.org_of_user(verified_user_id)
        except UnknownPrincipal as exc:
            self._audit_unknown_principal(verified_user_id, UNKNOWN_ORG_ID)
            raise Denied("principal_unknown") from exc
        context = self.resolver.resolve_viewer_context(org_id, verified_user_id)
        if context is None:
            self._audit_unknown_principal(verified_user_id, org_id)
            raise Denied("principal_unknown")
        return context

    def _audit_unknown_principal(self, verified_user_id: str, org_id: str) -> None:
        """Danh tính không resolve được (không có/đã disable) vẫn để lại dấu audit (bước 5)."""
        PgAuditSink(self._engine).record_denial(
            org_id=org_id, actor_id=verified_user_id, event="authorization:identity", resource_type="principal",
            resource_id=verified_user_id, reason_code="principal_unknown")

    def authorize(
        self,
        context: ExecutionContext,
        action: Action,
        resource_type: ResourceType,
        resource_id: str,
        payload_digest: str | None = None,
        *,
        approval_handled: bool = False,
    ) -> Decision:
        """Đường kiểm quyền có audit duy nhất cho API, routine và worker.

        Mọi decision (allow/deny) được ghi audit trước khi caller làm gì tiếp. Deny → `Denied`.
        Allow nhưng approval rule yêu cầu duyệt → `ApprovalRequired`, trừ khi caller khai
        `approval_handled=True` (caller có luồng duyệt và tự đọc `decision.approval`).
        """
        if resource_type is ResourceType.SOURCE:
            file_id = parse_file_source_id(resource_id)
            if file_id is not None:
                return self._authorize_file_source(context, action, resource_id, file_id)
            # Evidence tool connector có source_id theo lần gọi; quyền nằm trên nguồn của tool (Spec 012).
            resource_id = source_resource_id(resource_id)
        resource = ResourceRef(org_id=context.org_id, resource_type=resource_type, resource_id=resource_id)
        decision = self._evaluator(context.org_id).authorize(context, action, resource, payload_digest)
        PgAuditSink(self._engine).record_authorization(context, action, resource, decision, payload_digest)
        return self._enforce(decision, approval_handled=approval_handled)

    def authorize_history_source(self, context: ExecutionContext, source_id: str, *,
                                 conversation_id: str | None) -> Decision:
        """Nguồn của một message history (lượt trước của hội thoại) đưa vào context model của run (B-1, audit 01/10).

        Nguồn `file:` kiểm ở mức hội thoại: file thuộc chính hội thoại của run, chưa bị xóa, requester là chủ hội thoại
        và còn `conversation.read` (có audit). Không đòi file được đưa cho cây run hiện tại (`visible_in_tree`): file đã
        đính kèm trong hội thoại vẫn đọc được ở các lượt sau. File dùng làm input sống của run (đính kèm, `read_file`,
        sandbox, evidence tool) vẫn theo luật cây run qua `authorize`. Nguồn khác: như `authorize`."""
        file_id = parse_file_source_id(source_id)
        if file_id is None:
            return self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        return self._authorize_file_source(context, Action.SOURCE_READ, source_id, file_id,
                                           conversation_id=conversation_id or "")

    def _authorize_file_source(self, context: ExecutionContext, action: Action, source_id: str,
                               file_id: str, *, conversation_id: str | None = None) -> Decision:
        """Nguồn `file:<file_id>` (Spec 026): không qua grant của Template. Requester phải còn đọc được hội thoại chứa
        file (thành viên + `conversation.read`, có audit), file chưa bị xóa; với run, file phải được đưa cho run hoặc
        một run con của nó (đính kèm tin nhắn/reply, `input_refs`). `conversation_id` (history, B-1): thay điều kiện
        cây run bằng điều kiện file thuộc đúng hội thoại đó. Deny nào cũng được audit."""
        from persistence.conversation_files import PgConversationFiles, visible_in_tree

        def deny(reason: str) -> Denied:
            PgAuditSink(self._engine).record_denial(
                org_id=context.org_id, actor_id=context.initiator_user_id, event=f"authorization:{action.value}",
                resource_type=ResourceType.SOURCE.value, resource_id=source_id, reason_code=reason,
                run_id=context.run_id, agent_id=context.actor_agent_id)
            return Denied(reason)

        if action is not Action.SOURCE_READ:
            raise deny("action_unknown")
        files = PgConversationFiles(self._engine)
        row = files.get(context.org_id, file_id)
        if row is None or row["deleted_at"] is not None:
            raise deny("file_unavailable")
        owner = files.conversation_owner(context.org_id, row["conversation_id"])
        if owner is None or owner != context.initiator_user_id:
            raise deny("conversation_not_member")
        requester = self.viewer(context.initiator_user_id) if context.is_agent_execution else context
        if conversation_id is not None:
            if row["conversation_id"] != conversation_id:
                raise deny("file_not_in_conversation")
            return self.authorize(requester, Action.CONVERSATION_READ, ResourceType.CONVERSATION, owner)
        decision = self.authorize(requester, Action.CONVERSATION_READ, ResourceType.CONVERSATION, owner)
        if context.run_id is not None:
            with self._engine.connect() as conn:
                offered = visible_in_tree(conn, context.run_id)
            if file_id not in offered:
                raise deny("file_not_offered")
        return decision

    @staticmethod
    def _enforce(decision: Decision, *, approval_handled: bool) -> Decision:
        if decision.authorization is not Authorization.ALLOW:
            raise Denied(decision.reason_code.value)
        if decision.approval is ApprovalRequirement.REQUIRED and not approval_handled:
            raise ApprovalRequired()
        return decision

    def authorize_any(
        self,
        context: ExecutionContext,
        action: Action,
        resource_type: ResourceType,
        resource_ids: list[str],
    ) -> Decision:
        """Allow khi một trong các resource (theo thứ tự) được phép; chỉ audit decision cuối cùng.

        Dùng khi cùng một item có nhiều quy ước resource hợp lệ (ví dụ task: grant theo assignee
        hoặc owner rule của requester) để không ghi audit deny giả cho lần thử đầu. Approval rule
        áp như `authorize` (không có luồng duyệt cho đọc → `ApprovalRequired`).
        """
        evaluator = self._evaluator(context.org_id)
        for index, resource_id in enumerate(resource_ids):
            resource = ResourceRef(org_id=context.org_id, resource_type=resource_type, resource_id=resource_id)
            decision = evaluator.authorize(context, action, resource)
            if decision.authorization is Authorization.ALLOW or index == len(resource_ids) - 1:
                PgAuditSink(self._engine).record_authorization(context, action, resource, decision, None)
                return self._enforce(decision, approval_handled=False)
        raise Denied("resource_invalid")  # danh sách resource rỗng: fail closed

    def _require_member(self, context: ExecutionContext, is_member: bool, reason: str, *,
                        resource_type: str, resource_id: str, audit: bool = True) -> None:
        """Membership không thay policy: cả hai đều phải pass. Deny membership được audit (bước 5).

        `audit=False` chỉ cho bộ lọc nội bộ (stream lọc event theo conversation), nơi viewer không
        truy cập record mà chỉ không thuộc audience.
        """
        if not is_member:
            if audit:
                self.audit_membership_denial(context, reason, resource_type=resource_type, resource_id=resource_id)
            raise Denied(reason)

    def audit_membership_denial(self, context: ExecutionContext, reason: str, *, resource_type: str,
                                resource_id: str) -> None:
        """Audit deny ở tầng membership (không phải chủ/thành viên record): chỉ ID + lý do."""
        PgAuditSink(self._engine).record_denial(
            org_id=context.org_id, actor_id=context.initiator_user_id, event="authorization:membership",
            resource_type=resource_type, resource_id=resource_id, reason_code=reason,
            run_id=context.run_id, agent_id=context.actor_agent_id)

    # --- Conversations và message ---

    CONVERSATION_CURSOR = "conversations"
    MESSAGE_CURSOR = "messages"
    TASK_CURSOR = "tasks"

    def list_conversations(
        self, verified_user_id: str, *, cursor: str | None = None, limit: int | None = None
    ) -> Page:
        """Chỉ trả conversation viewer là thành viên; mới nhất trước.

        Thành viên hiện tại chỉ có người tạo (schema chưa có bảng participant), nên membership
        là `created_by`. Không lộ conversation của người khác kể cả khi viewer có grant rộng.
        """
        context = self.viewer(verified_user_id)
        self.authorize(context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, verified_user_id)
        # Spec 020: tiêu đề = tin nhắn văn bản đầu tiên của người tạo; subquery theo unique index
        # (org_id, conversation_id, sequence), không cần cột riêng nên hội thoại cũ cũng có tiêu đề.
        first_message_text = (
            select(messages.c.text)
            .where(
                messages.c.org_id == conversations.c.org_id,
                messages.c.conversation_id == conversations.c.conversation_id,
                messages.c.author_ref == conversations.c.created_by,
                messages.c.text.is_not(None),
            )
            .order_by(messages.c.sequence)
            .limit(1)
            .scalar_subquery()
            .label("first_message_text")
        )
        # Spec 037: số trao đổi giữa agent (assignment giao agent của run trong hội thoại) để sidebar biết có gì mở.
        thread_count = (
            select(func.count())
            .select_from(assignments.join(runs, (runs.c.org_id == assignments.c.org_id)
                                          & (runs.c.run_id == assignments.c.parent_run_id)))
            .where(
                assignments.c.org_id == conversations.c.org_id,
                assignments.c.assignee_kind == "agent",
                runs.c.conversation_id == conversations.c.conversation_id,
            )
            .scalar_subquery()
            .label("thread_count")
        )
        statement = select(conversations, first_message_text, thread_count).where(
            conversations.c.org_id == context.org_id, conversations.c.created_by == verified_user_id
        )
        limit = resolve_limit(limit)
        boundary = self._sequence_boundary(self.CONVERSATION_CURSOR, cursor)
        if boundary is not None:
            statement = statement.where(conversations.c.created_seq < boundary)
        # Thứ tự theo `created_seq` (đơn điệu lúc insert), không theo `created_at`: đồng hồ DB có
        # thể lùi giữa hai connection nên "mới nhất trước" theo timestamp có lúc đảo (0016).
        statement = statement.order_by(conversations.c.created_seq.desc())
        if limit is not None:
            statement = statement.limit(limit + 1)  # đọc dư 1 dòng để biết còn trang sau
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(statement).all()]
            self._attach_paused_at(conn, context.org_id, rows)
        return paginate(
            rows,
            limit=limit,
            kind=self.CONVERSATION_CURSOR,
            key_of=lambda row: {"created_seq": row["created_seq"]},
        )

    @staticmethod
    def _attach_paused_at(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 045 (02/10/2026): hội thoại có request active đã tạm dừng → `paused_at` để sidebar/Workspace hiện
        "Đã tạm dừng từ …" (request tạm dừng không hết hạn). Chỉ đọc request còn cờ tạm dừng của các hội thoại này."""
        from persistence.request_waits import pause_info

        for row in rows:
            row["paused_at"] = None
        by_id = {row["conversation_id"]: row for row in rows}
        if not by_id:
            return
        for request in conn.execute(select(turn_requests).where(
                turn_requests.c.org_id == org_id, turn_requests.c.conversation_id.in_(list(by_id)),
                turn_requests.c.status == "active", turn_requests.c.pause_requested_at.is_not(None))).all():
            state, paused_at = pause_info(conn, request)
            if state == "paused":
                by_id[request.conversation_id]["paused_at"] = paused_at

    @staticmethod
    def _sequence_boundary(kind: str, cursor: str | None) -> int | None:
        """Cursor của list theo `created_seq`; cursor cũ (theo created_at) hoặc sai kiểu → 422."""
        key = decode_cursor(kind, cursor)
        if not key:
            return None
        value = key.get("created_seq")
        if set(key) != {"created_seq"} or isinstance(value, bool) or not isinstance(value, int):
            raise InvalidCursor(kind)
        return value

    def list_messages(
        self,
        verified_user_id: str,
        *,
        conversation_id: str,
        after_sequence: int | None = None,
        cursor: str | None = None,
        limit: int | None = None,
    ) -> Page:
        """History của conversation theo quyền; `after_sequence` và cursor cùng chặn dưới sequence."""
        context = self.viewer(verified_user_id)
        self._read_conversation(context, verified_user_id, conversation_id)
        limit = resolve_limit(limit)
        key = decode_cursor(self.MESSAGE_CURSOR, cursor)
        lower_bounds = [value for value in (after_sequence, key.get("sequence")) if value is not None]
        # Spec 037: message chỉ thuộc trao đổi giữa agent (kết quả cuối của run con) không hiện ở hội thoại chính;
        # câu hỏi/duyệt của run con và câu người trả lời vẫn ở đây, kèm `thread_id` của trao đổi chứa run con đó.
        statement = select(messages, assignments.c.assignment_id.label("run_thread_id")).select_from(
            messages.outerjoin(assignments, (assignments.c.org_id == messages.c.org_id)
                               & (assignments.c.child_run_id == messages.c.run_id))
        ).where(
            messages.c.org_id == context.org_id, messages.c.conversation_id == conversation_id,
            messages.c.thread_id.is_(None),
        )
        if lower_bounds:
            statement = statement.where(messages.c.sequence > max(lower_bounds))
        statement = statement.order_by(messages.c.sequence)
        if limit is not None:
            statement = statement.limit(limit + 1)
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(statement).all()]
            self._attach_decisions(conn, context.org_id, rows)
        for row in rows:
            row["thread_id"] = row.pop("run_thread_id")
        self.redact_unreadable_sources(context, rows)
        # Spec 040: nguồn do agent con thu thập (hiện trong trao đổi) tách khỏi nguồn agent của message tự dẫn.
        from task_services.message_sources import mark_child_sources
        from persistence.auto_approvals import attach_auto_approvals
        with self._engine.connect() as conn:
            mark_child_sources(conn, context.org_id, rows)
            # Spec 054 §7: chi tiết có cấu trúc của mục "Đã tự duyệt".
            attach_auto_approvals(conn, context.org_id, rows)
        from task_services.files import FileServices, attachment_views
        attachment_views(FileServices(self).files, context.org_id, rows)
        return paginate(
            rows,
            limit=limit,
            kind=self.MESSAGE_CURSOR,
            key_of=lambda row: {"sequence": row["sequence"]},
        )

    @staticmethod
    def _attach_decisions(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 054 §6: tin chờ duyệt mang quyết định của đúng phiếu (proposal + revision trong ID của tin), để nhãn "xin
        … duyệt" đổi ngay khi có quyết định mà không phụ thuộc trạng thái run hiện tại (run có thể đã chờ phiếu khác).
        Thành viên hội thoại đã được kiểm ở `list_messages`; chỉ đọc lựa chọn, người quyết định và thời điểm."""
        from persistence.message_kinds import approval_wait_of

        waits = {}
        for row in rows:
            row["decision"] = None
            wait = approval_wait_of(row["message_id"], row.get("run_id"))
            if wait is not None:
                waits.setdefault(wait, []).append(row)
        if not waits:
            return
        condition = or_(*[(decisions.c.proposal_id == proposal_id) & (decisions.c.revision == revision)
                          for proposal_id, revision in waits])
        for decision in conn.execute(select(decisions).where(decisions.c.org_id == org_id, condition)
                                     .order_by(decisions.c.created_seq)).all():
            for row in waits.get((decision.proposal_id, decision.revision), []):
                row["decision"] = {"proposal_id": decision.proposal_id, "proposal_revision": decision.revision,
                                   "choice": decision.choice, "actor_ref": decision.actor_id,
                                   "decided_at": decision.created_at}

    def redact_unreadable_sources(self, context: ExecutionContext, rows: list[dict[str, Any]]) -> None:
        """Message dựa trên nguồn viewer không còn `source.read` (có audit) bị ẩn nội dung, giữ sequence."""
        for row in rows:
            try:
                for source in row.get("source_refs") or []:
                    self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source["source_id"])
            except Denied:
                # Giữ sequence để pagination không mất event; không lộ summary/citation cũ.
                row["text"] = "Nội dung này không còn khả dụng với quyền truy cập hiện tại."
                row["content_ref"] = None
                row["source_refs"] = []
                row["report"] = None  # Spec 054 §4: chi tiết của câu trả lời cũng dựa trên nguồn đó
                if "attachment_refs" in row:
                    row["attachment_refs"] = []

    def create_conversation(
        self, verified_user_id: str, *, target_agent_id: str, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        """Tạo conversation; Idempotency-Key cùng payload trả lại conversation cũ, khác payload → 409 (B2).

        Quyền được kiểm lại cả khi replay (Spec 004 §1): mất quyền thì không nhận lại receipt cũ.
        """
        context = self.viewer(verified_user_id)
        # Mở conversation với agent nào thì cần quyền chạy agent đó; `conversation.create` trong
        # registry gắn với resource conversation cụ thể nên chưa dùng được lúc chưa có conversation (T04).
        self.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, target_agent_id)
        self.reject_disabled_agent(context.org_id, target_agent_id)
        digest = None
        if idempotency_key is not None:
            digest = proposal_content_digest(action="conversation.create", recipient_ref=target_agent_id,
                                             canonical_payload={"target_agent_id": target_agent_id})
        try:
            conversation_id = self.queue.create_conversation(
                org_id=context.org_id, created_by=verified_user_id, target_agent_id=target_agent_id,
                idempotency_key=idempotency_key, payload_digest=digest,
            )
        except IdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        return self._row(conversations, conversations.c.conversation_id == conversation_id)

    def post_message(
        self, verified_user_id: str, *, conversation_id: str, text: str, target_agent_id: str, idempotency_key: str,
        attachment_refs: list[str] | None = None,
    ) -> Enqueued:
        context = self.viewer(verified_user_id)
        conversation = self._conversation(context.org_id, conversation_id)
        self._require_member(context, conversation["created_by"] == verified_user_id, "conversation_not_member",
                             resource_type="conversation", resource_id=conversation_id)
        self.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, target_agent_id)
        self.reject_disabled_agent(context.org_id, target_agent_id)
        # Spec 026: file đính kèm phải thuộc chính hội thoại này và chưa xóa (kiểm sau quyền).
        from task_services.files import FileServices
        attachments = FileServices(self).validate_attachments(context.org_id, conversation_id, attachment_refs or [])
        correlation_id = uuid.uuid4().hex
        digest = proposal_content_digest(
            action="conversation.message.post", recipient_ref=conversation_id,
            canonical_payload=message_payload(text, target_agent_id, attachments),
        )
        self.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION,
                       conversation["created_by"], payload_digest=digest)
        try:
            result = self.queue.enqueue(
                org_id=context.org_id,
                conversation_id=conversation["conversation_id"],
                requester_id=verified_user_id,
                idempotency_key=idempotency_key,
                payload_digest=digest,
                text_body=text,
                target_agent_id=target_agent_id or conversation["target_agent_id"],
                correlation_id=correlation_id,
                attachment_refs=attachments,
            )
        except IdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        return Enqueued(result.request_id, result.message_id, result.conversation_id, correlation_id)

    def reject_disabled_agent(self, org_id: str, agent_id: str) -> None:
        """Request mới tới agent bị tắt → 409 `agent_disabled` (Spec 014 §3); kiểm sau quyền."""
        from api.errors import ApiError
        from template.repository import disabled_agent_ids
        with self._engine.connect() as conn:
            disabled = agent_id in disabled_agent_ids(conn, org_id)
        if disabled:
            raise ApiError(409, "agent_disabled", "Agent đang bị tắt; không nhận yêu cầu mới.")

    def is_conversation_member(self, org_id: str, conversation_id: str, verified_user_id: str) -> bool:
        """Cùng điều kiện membership mà REST dùng; conversation không tồn tại → False."""
        try:
            context = self.viewer(verified_user_id)
            if context.org_id != org_id:
                return False
            self._read_conversation(context, verified_user_id, conversation_id, audit_membership=False)
        except (NotFound, Denied):
            return False
        return True

    def history_for_request(self, verified_user_id: str, *, request_id: str) -> list[dict[str, Any]]:
        """Lượt trước của cùng agent; loại message của request đang queued/phía sau.

        History là dữ liệu tham khảo, không phải quyền/instructions. Budget cấu hình riêng,
        không thay summary/compaction. Không truyền history này sang child run.

        Spec 037: message của trao đổi giữa agent (`thread_id` khác NULL, ví dụ kết quả cuối của run con) KHÔNG BAO GIỜ
        vào history; agent gốc chỉ nhận kết quả con qua kênh kết quả con (`ChildResult`) trong run đã giao việc.

        Spec 050 §8: trần ký tự tính mọi thứ gửi model của message (text + handle nguồn + dòng chú giải lần đầu do message
        đưa vào). Message không vừa phần trần còn lại được thay bằng một dòng ghi chú (không cắt giữa nội dung) và vòng
        lặp tiếp tục với message cũ hơn.
        """
        from domain.message_report import text_with_report
        from harness.runtime.messages import platform_message
        from harness.runtime.source_handles import history_message_cost
        from persistence.message_kinds import PROGRESS_MESSAGE_PATTERN
        from persistence.source_handles import conversation_handles

        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        self._read_conversation(context, verified_user_id, request["conversation_id"])
        max_messages = positive_number("CAI_CONTEXT_HISTORY_MESSAGES", integer=True, default=40)
        budget = positive_number("CAI_CONTEXT_HISTORY_CHARS", integer=True, default=40000)
        # Reply có run_id nhưng không request_id; lần theo run để xác định đúng lượt.
        prior_request = func.coalesce(messages.c.request_id, runs.c.request_id)
        statement = select(messages).select_from(
            messages.outerjoin(runs, messages.c.run_id == runs.c.run_id)
            .join(turn_requests, prior_request == turn_requests.c.request_id)
        ).where(
            messages.c.org_id == context.org_id,
            messages.c.conversation_id == request["conversation_id"],
            messages.c.thread_id.is_(None),
            # Spec 054 §3c: câu tiến độ chỉ để người dùng theo dõi, không bao giờ vào history của model.
            ~messages.c.message_id.like(PROGRESS_MESSAGE_PATTERN),
            turn_requests.c.status == "finished",
            turn_requests.c.enqueue_sequence < request["enqueue_sequence"],
            turn_requests.c.target_agent_id == request["target_agent_id"],
        ).order_by(messages.c.sequence.desc()).limit(max_messages)
        with self._engine.connect() as conn:
            rows = conn.execute(statement).all()
            handles = conversation_handles(conn, context.org_id, request["conversation_id"]) if rows else {}
        from persistence.auto_approvals import is_auto_approval_message
        selected = []
        introduced: set[str] = set()
        for row in rows:
            if is_auto_approval_message(row.message_id, row.run_id):
                continue  # Spec 054 §7: mục "Đã tự duyệt" chỉ để người xem, không vào history của model
            # Spec 054 §4: tin hiển thị chỉ còn summary; model vẫn nhận câu trả lời kèm observation/giả thuyết/giới hạn
            # như trước (report nối dòng), để lượt sau không mất số liệu và hạn chế đã nêu.
            text = text_with_report(row.text, row.report)
            if not text:
                continue
            # Không mang nội dung dựa trên nguồn đã bị thu hồi vào model.
            try:
                for source in row.source_refs:
                    self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source["source_id"])
            except Denied:
                continue
            seen = set(introduced)
            cost = history_message_cost(text, row.source_refs, handles, seen)
            if cost > budget:
                # Giữ nguyên quy tắc không cắt giữa một chỉ dẫn/câu trả lời: bỏ cả message, ghi chú để model biết có
                # khoảng trống, rồi xét tiếp message cũ hơn.
                note = platform_message("history.over_budget", author=row.author_ref, chars=str(cost))
                selected.append({"author_ref": row.author_ref, "text": note, "source_refs": []})
                budget = max(budget - len(note), 0)
                continue
            introduced = seen
            selected.append({"author_ref": row.author_ref, "text": text, "source_refs": row.source_refs})
            budget -= cost
        return list(reversed(selected))

    def list_requests(self, verified_user_id: str, *, conversation_id: str) -> list[dict[str, Any]]:
        context = self.viewer(verified_user_id)
        conversation = self._conversation(context.org_id, conversation_id)
        self._require_member(context, conversation["created_by"] == verified_user_id, "conversation_not_member",
                             resource_type="conversation", resource_id=conversation_id)
        self.authorize(context, Action.REQUEST_READ, ResourceType.REQUEST, verified_user_id)
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(turn_requests)
                .where(turn_requests.c.org_id == context.org_id, turn_requests.c.conversation_id == conversation_id)
                .order_by(turn_requests.c.enqueue_sequence)
            ).all()
            items = [dict(row._mapping) for row in rows]
            # Spec 045: request active có cờ tạm dừng → `pausing`/`paused` theo cây run, kèm lúc vào trạng thái dừng.
            from persistence.request_waits import pause_info
            for item, row in zip(items, rows):
                item["pause_state"], item["paused_at"] = pause_info(conn, row)
            queued = [item for item in items if item["status"] == "queued"]
            if queued:
                queue = self._queue_view(conn, context, verified_user_id, next(
                    (row for row in rows if row.status == "active"), None))
                for position, item in enumerate(queued, start=1):
                    item["queue"] = {**queue, "position": position}
        return items

    def _queue_view(self, conn, context: ExecutionContext, verified_user_id: str, active: Any) -> dict[str, Any]:
        """Spec 029 §2: request active đang chặn hàng chờ của hội thoại và nó đang chờ gì.

        Chi tiết (trạng thái, lý do chờ) chỉ trả khi viewer đọc được request đó (chính requester, hoặc grant
        `request.read` trên requester, có audit); ID phiếu duyệt chỉ khi viewer đọc được approval như
        `get_approval` (người duyệt hoặc requester của run, và `approval.read`); câu hỏi đang chờ trỏ tới message
        của chính hội thoại. Không có request active (chờ worker nhận, backoff) thì chỉ có vị trí.
        """
        from persistence.request_waits import blocking_state

        view: dict[str, Any] = {"ahead_active": active is not None, "ahead_request_id": None, "ahead_status": None,
                                "wait_reason": None, "waiting_on_viewer": False, "proposal_id": None,
                                "question_message_id": None}
        if active is None:
            return view
        if active.requester_id != verified_user_id:
            try:
                self.authorize(context, Action.REQUEST_READ, ResourceType.REQUEST, active.requester_id)
            except Denied:
                return view  # chỉ "đang xếp hàng": không lộ request của người khác
        state = blocking_state(conn, active)
        if state.status == "waiting_provider":
            # Spec 051: chờ provider không phải chờ người; hàng chờ hiện như request phía trước đang chạy.
            view.update(ahead_request_id=active.request_id, ahead_status="running")
            return view
        view.update(ahead_request_id=active.request_id, ahead_status=state.status)
        run = state.waiting_run
        if run is None:
            return view
        view["wait_reason"] = run.wait_reason
        if run.wait_reason == "approval":
            proposal = conn.execute(select(proposals.c.proposal_id, proposals.c.approver_ref).where(
                proposals.c.org_id == context.org_id, proposals.c.proposal_id == run.wait_id,
                proposals.c.revision == run.wait_revision)).one_or_none()
            if proposal is None:
                return view
            view["waiting_on_viewer"] = proposal.approver_ref == verified_user_id
            if verified_user_id in {proposal.approver_ref, run.initiator_id}:
                try:
                    self.authorize(context, Action.APPROVAL_READ, ResourceType.APPROVAL, proposal.approver_ref)
                    view["proposal_id"] = proposal.proposal_id
                except Denied:
                    pass
            return view
        view["waiting_on_viewer"] = run.initiator_id == verified_user_id
        # Câu hỏi của run chờ input/access là message của hội thoại (PgRunStore._publish_message).
        message_id = f"msg:{run.run_id}:wait:{run.wait_id}:{run.wait_revision}"
        if conn.execute(select(messages.c.message_id).where(
                messages.c.org_id == context.org_id, messages.c.message_id == message_id,
                messages.c.conversation_id == active.conversation_id)).first() is not None:
            view["question_message_id"] = message_id
        return view

    def cancel_request(self, verified_user_id: str, *, request_id: str, expected_version: int) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        self._require_member(context, request["requester_id"] == verified_user_id, "request_not_owner",
                             resource_type="request", resource_id=request_id)
        # Hủy là effect: bind đúng request + version được hủy (Spec 005 §3). Owner rule (S2) cho
        # requester `request.cancel` trên chính mình; người khác đã bị chặn ở membership.
        digest = proposal_content_digest(action="request.cancel", recipient_ref=request_id,
                                         canonical_payload={"expected_version": expected_version})
        self.authorize(context, Action.REQUEST_CANCEL, ResourceType.REQUEST, request["requester_id"],
                       payload_digest=digest)
        if not self.queue.cancel(
            org_id=context.org_id, request_id=request_id, expected_version=expected_version
        ):
            raise Conflict("request không còn queued hoặc version khác")
        return self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)

    def cancel_waiting_request(self, verified_user_id: str, *, request_id: str, expected_version: int) -> dict[str, Any]:
        """Hủy request active đang chờ người (Spec 030 B1): cả cây run `cancelled`, proposal đang chờ hết hạn, slot
        hội thoại được giải phóng để request `queued` sau đó chạy.

        Quyền: `request.cancel` trên requester của request (bind đúng request + version). Requester có qua owner
        rule S2; người khác chỉ khi Template cấp grant `request.cancel` trên requester đó (như hủy human task).
        Request đang có lượt xử lý hoặc cây run còn chạy → 409.
        """
        from persistence.request_waits import RequestMissing, RequestNotWaiting, cancel_waiting_request

        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        digest = proposal_content_digest(action="request.cancel_waiting", recipient_ref=request_id,
                                         canonical_payload={"expected_version": expected_version})
        self.authorize(context, Action.REQUEST_CANCEL, ResourceType.REQUEST, request["requester_id"],
                       payload_digest=digest)
        try:
            cancel_waiting_request(self._engine, org_id=context.org_id, request_id=request_id,
                                   expected_version=expected_version, actor_id=verified_user_id)
        except RequestMissing as exc:
            raise NotFound(request_id) from exc
        except RequestNotWaiting as exc:
            raise Conflict(str(exc)) from exc
        return self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)

    def pause_request(self, verified_user_id: str, *, request_id: str, expected_version: int) -> dict[str, Any]:
        """Tạm dừng request đang chạy (Spec 045): mọi run của cây dừng ở điểm an toàn kế tiếp, giữ phần đã làm.

        Quyền như hủy request đang chờ: `request.cancel` trên requester, bind đúng request + version (requester qua owner
        rule S2; người khác chỉ khi Template cấp grant). Request không chạy (queued, đang chờ người, đã kết thúc) → 409.
        """
        from persistence.request_waits import RequestMissing, RequestNotRunning, request_pause

        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        digest = proposal_content_digest(action="request.pause", recipient_ref=request_id,
                                         canonical_payload={"expected_version": expected_version})
        self.authorize(context, Action.REQUEST_CANCEL, ResourceType.REQUEST, request["requester_id"],
                       payload_digest=digest)
        try:
            request_pause(self._engine, org_id=context.org_id, request_id=request_id,
                          expected_version=expected_version, actor_id=verified_user_id)
        except RequestMissing as exc:
            raise NotFound(request_id) from exc
        except RequestNotRunning as exc:
            raise Conflict(str(exc)) from exc
        return self.request_with_pause_state(context.org_id, request_id)

    def resume_request(self, verified_user_id: str, *, request_id: str, expected_version: int, text: str | None,
                       idempotency_key: str) -> dict[str, Any]:
        """Tiếp tục request đã tạm dừng (Spec 045), kèm chỉ dẫn hoặc không; worker tiếp tục cùng run(s).

        Chỉ requester (như trả lời agent): membership `request_not_owner`, rồi `request.reply` trên requester bind
        (request, version, chỉ dẫn). Request không đang tạm dừng → 409.
        """
        from persistence.request_waits import (
            RequestMissing, RequestNotRunning, ResumeIdempotencyConflict, request_resume,
        )

        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        self._require_member(context, request["requester_id"] == verified_user_id, "request_not_owner",
                             resource_type="request", resource_id=request_id)
        guidance = (text or "").strip() or None
        digest = proposal_content_digest(action="request.resume", recipient_ref=request_id,
                                         canonical_payload={"expected_version": expected_version, "text": guidance})
        self.authorize(context, Action.REQUEST_REPLY, ResourceType.REQUEST, request["requester_id"],
                       payload_digest=digest)
        try:
            request_resume(self._engine, org_id=context.org_id, request_id=request_id,
                           expected_version=expected_version, actor_id=verified_user_id, guidance=guidance,
                           idempotency_key=idempotency_key, payload_digest=digest)
        except RequestMissing as exc:
            raise NotFound(request_id) from exc
        except (RequestNotRunning, ResumeIdempotencyConflict) as exc:
            raise Conflict(str(exc)) from exc
        return self.request_with_pause_state(context.org_id, request_id)

    def request_with_pause_state(self, org_id: str, request_id: str) -> dict[str, Any]:
        """Dòng request kèm `pause_state`/`paused_at` (Spec 045) cho response của route tạm dừng/tiếp tục."""
        from persistence.request_waits import pause_info

        with self._engine.connect() as conn:
            row = conn.execute(select(turn_requests).where(
                turn_requests.c.org_id == org_id, turn_requests.c.request_id == request_id)).one()
            item = dict(row._mapping)
            item["pause_state"], item["paused_at"] = pause_info(conn, row)
        return item

    # --- Run và task ---

    def get_run(self, verified_user_id: str, *, run_id: str) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        run = self._row(runs, runs.c.run_id == run_id, org_id=context.org_id)
        # GET run kế thừa quyền đọc conversation/task của nó (Spec 005 §3).
        if run["conversation_id"]:
            self._read_conversation(context, verified_user_id, run["conversation_id"])
        elif run["task_id"]:
            self._read_task(context, verified_user_id, run["task_id"])
        else:
            self._require_member(context, run["initiator_id"] == verified_user_id, "run_not_owner",
                                 resource_type="run", resource_id=run_id)
        with self._engine.connect() as conn:
            children = conn.execute(
                # Human task không có child run; task của người nhận đọc qua /tasks (source_run_id).
                select(assignments.c.child_run_id).where(assignments.c.parent_run_id == run_id,
                                                         assignments.c.child_run_id.is_not(None))
            ).scalars()
            run["child_refs"] = list(children)
            bundle = conn.execute(select(run_config_snapshots.c.snapshot).where(
                run_config_snapshots.c.org_id == context.org_id,
                run_config_snapshots.c.run_id == run_id)).scalar_one_or_none()
            run["agent_config_revision"] = next((a.get("config_revision", 0) for a in
                (bundle or {}).get("agents", []) if a["agent_id"] == run["agent_id"]), None)
            run["has_debate"] = conn.execute(select(run_debates.c.run_id).where(
                run_debates.c.org_id == context.org_id, run_debates.c.run_id == run_id)).first() is not None
            run["has_plan"] = conn.execute(select(run_plans.c.run_id).where(
                run_plans.c.org_id == context.org_id, run_plans.c.run_id == run_id)).first() is not None
            run["has_sandbox"] = has_executions(conn, context.org_id, run_id)
        return run

    def reply_to_run(
        self,
        verified_user_id: str,
        *,
        run_id: str,
        wait_id: str,
        wait_revision: int,
        text: str,
        idempotency_key: str,
        judgment: dict[str, Any] | None = None,
        attachment_refs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Ghi human reply cho đúng input wait đang mở; không resume run.

        Resume là việc của worker (Spec 003 §5: lưu reply trước wakeup), giống cách
        `decide` chỉ ghi decision. API không chạy execution.

        `judgment` (Spec 019): phân xử có cấu trúc, chỉ nhận cho wait phân xử tranh luận; kiểm lựa chọn
        theo tranh luận đã lưu (bên hợp lệ; thêm vòng chỉ khi chưa chạm `max_rounds`, không thì 409).

        `attachment_refs` (Spec 026): file của chính hội thoại của run; run được thấy file này từ lượt tiếp theo.
        """
        context = self.viewer(verified_user_id)
        run = self._row(runs, runs.c.run_id == run_id, org_id=context.org_id)
        # Người được hỏi là người khởi tạo run; quyền đọc conversation không kéo theo quyền trả lời.
        self._require_member(context, run["initiator_id"] == verified_user_id, "run_not_initiator",
                             resource_type="run", resource_id=run_id)
        attachments: list[str] = []
        if attachment_refs:
            if run["conversation_id"] is None:
                raise Conflict("run không thuộc conversation nào nên chưa nhận được reply")
            from task_services.files import FileServices
            attachments = FileServices(self).validate_attachments(context.org_id, run["conversation_id"],
                                                                  attachment_refs)
        # Reply là effect nên phải bind với đúng nội dung được ghi (Spec 005 §3).
        digest = proposal_content_digest(
            action="run.reply",
            recipient_ref=run_id,
            canonical_payload=reply_payload(wait_id, wait_revision, text, judgment, attachments),
        )
        self.authorize(
            context,
            Action.REQUEST_REPLY,
            ResourceType.REQUEST,
            run["initiator_id"],
            payload_digest=digest,
        )
        try:
            replay = self.replies.replay(context.org_id, verified_user_id, idempotency_key, digest)
        except ReplyIdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        if replay is not None:
            return {"run_id": run_id, "wait_id": wait_id, "wait_revision": wait_revision,
                    "message_id": replay.message_id, "correlation_id": uuid.uuid4().hex}
        # Input/access là reply để retry, không thay approval hoặc tự cấp quyền.
        if run["status"] != "waiting_human" or run["wait_reason"] not in {"input", "access"}:
            raise Conflict(
                f"run không chờ reply (status={run['status']}, wait_reason={run['wait_reason']})"
            )
        if (run["wait_id"], run["wait_revision"]) != (wait_id, wait_revision):
            raise Conflict("wait_id/wait_revision không khớp wait hiện tại của run")
        if run["conversation_id"] is None:
            raise Conflict("run không thuộc conversation nào nên chưa nhận được reply")
        from task_services.debates import check_judgment
        check_judgment(self._engine, context.org_id, run, judgment)
        correlation_id = uuid.uuid4().hex
        try:
            result = self.replies.record(
                org_id=context.org_id,
                run_id=run_id,
                conversation_id=run["conversation_id"],
                actor_id=verified_user_id,
                wait_id=wait_id,
                wait_revision=wait_revision,
                text_body=text,
                idempotency_key=idempotency_key,
                payload_digest=digest,
                correlation_id=correlation_id,
                judgment=judgment,
                attachment_refs=attachments,
            )
        except WaitAlreadyAnswered as exc:
            raise Conflict("wait này đã có reply") from exc
        except ReplyIdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        return {
            "run_id": run_id,
            "wait_id": wait_id,
            "wait_revision": wait_revision,
            "message_id": result.message_id,
            "correlation_id": correlation_id,
        }

    def get_task(self, verified_user_id: str, *, task_id: str) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        return self._read_task(context, verified_user_id, task_id)

    def list_tasks(
        self, verified_user_id: str, *, cursor: str | None = None, limit: int | None = None
    ) -> Page:
        """Chỉ trả task mà viewer được phép đọc; không lộ task bị deny.

        Membership (requester/assignee) và cursor lọc ngay trong SQL, nên số dòng phải
        thẩm định tỷ lệ với trang thay vì toàn tổ chức (ADR 007: "cần tối ưu query khi
        tăng dữ liệu"). Predicate SQL đối chiếu 1:1 với membership gate của `_read_task`
        nên không thu hẹp hay mở rộng quyền. Policy và source.read vẫn thẩm định từng
        row; row bị deny không xuất hiện trong kết quả lẫn trong giá trị cursor.
        """
        context = self.viewer(verified_user_id)
        page_limit = resolve_limit(limit)
        boundary = self._sequence_boundary(self.TASK_CURSOR, cursor)

        items: list[dict[str, Any]] = []
        has_more = False
        while len(items) < page_limit:
            requested = page_limit - len(items) + 1
            statement = select(tasks).where(
                tasks.c.org_id == context.org_id,
                or_(
                    tasks.c.requester_id == verified_user_id,
                    tasks.c.assignee_ref == verified_user_id,
                ),
            )
            if boundary is not None:
                statement = statement.where(tasks.c.created_seq < boundary)
            # Mới nhất trước theo `created_seq` (đơn điệu), không theo đồng hồ DB (0016).
            statement = statement.order_by(tasks.c.created_seq.desc()).limit(requested)
            with self._engine.connect() as conn:
                rows = conn.execute(self._with_assignee_kind(statement)).all()
            if not rows:
                break
            boundary = rows[-1].created_seq
            for row in rows:
                if len(items) >= page_limit:
                    # Row này chưa thẩm định; trang sau xét tiếp từ cursor mới.
                    has_more = True
                    break
                if self._task_visible(context, verified_user_id, row):
                    items.append(dict(row._mapping))
            # Chunk đầy nghĩa là có thể còn dòng sau; chunk thiếu là đã cạn dữ liệu.
            has_more = has_more or len(rows) == requested
        next_cursor = (
            encode_cursor(self.TASK_CURSOR, {"created_seq": items[-1]["created_seq"]})
            if has_more and items
            else None
        )
        return Page(items=items, next_cursor=next_cursor)

    @staticmethod
    def _task_read_resources(verified_user_id: str, requester_id: str, assignee_ref: str) -> list[str]:
        """Resource `task.read` hợp lệ cho viewer (quy ước resource_id = người, S2).

        Grant theo assignee (role hoặc owner rule) luôn được xét; requester của task cũng là owner để đọc
        (owner rule mở rộng Spec 009 phase E) nên xét thêm grant owner trên chính requester.
        """
        resources = [assignee_ref]
        if verified_user_id == requester_id and requester_id != assignee_ref:
            resources.append(requester_id)
        return resources

    @staticmethod
    def _with_assignee_kind(statement):
        """Thêm `assignee_kind` (kind của principal nhận task) cho task view (Spec 009 §10)."""
        return statement.add_columns(principals.c.kind.label("assignee_kind")).outerjoin(
            principals, (principals.c.org_id == tasks.c.org_id) & (principals.c.principal_id == tasks.c.assignee_ref))

    def _task_visible(self, context: ExecutionContext, verified_user_id: str, row: Any) -> bool:
        """Chuỗi kiểm tra của `_read_task` áp lên row đã fetch, dạng boolean cho list."""
        if verified_user_id not in {row.requester_id, row.assignee_ref}:
            return False
        try:
            self.authorize_any(context, Action.TASK_READ, ResourceType.TASK,
                               self._task_read_resources(verified_user_id, row.requester_id, row.assignee_ref))
        except Denied:
            return False
        payload = effect_payload_of(row.result_payload)
        if payload:
            # Title/summary cũng suy ra từ nguồn: task.read không thay thế source.read.
            source_ids = set(payload.get("source_refs", []))
            for item in [*payload.get("observations", []), *payload.get("hypotheses", [])]:
                source_ids.update(item.get("source_refs", []))
            try:
                for source_id in source_ids:
                    self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
            except Denied:
                return False
        return True

    def _read_task(self, context: ExecutionContext, verified_user_id: str, task_id: str) -> dict[str, Any]:
        with self._engine.connect() as conn:
            row = conn.execute(self._with_assignee_kind(select(tasks).where(
                tasks.c.task_id == task_id, tasks.c.org_id == context.org_id))).one_or_none()
        if row is None:
            raise NotFound(task_id)
        task = dict(row._mapping)
        self._require_member(
            context, verified_user_id in {task["requester_id"], task["assignee_ref"]}, "task_not_member",
            resource_type="task", resource_id=task_id,
        )
        self.authorize_any(context, Action.TASK_READ, ResourceType.TASK,
                           self._task_read_resources(verified_user_id, task["requester_id"], task["assignee_ref"]))
        payload = effect_payload_of(task.get("result_payload"))
        if payload:
            # Title/summary cũng suy ra từ nguồn: task.read không thay thế source.read.
            source_ids = set(payload.get("source_refs", []))
            for item in [*payload.get("observations", []), *payload.get("hypotheses", [])]:
                source_ids.update(item.get("source_refs", []))
            for source_id in source_ids:
                self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        return task

    # --- Approval và effect ---

    def get_approval(self, verified_user_id: str, *, proposal_id: str, revision: int | None = None) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        proposal = self._latest_proposal(context.org_id, proposal_id, revision)
        run = self._row(runs, runs.c.run_id == proposal["run_id"], org_id=context.org_id)
        self._require_member(
            context, verified_user_id in {proposal["approver_ref"], run["initiator_id"]}, "approval_not_member",
            resource_type="approval", resource_id=proposal_id,
        )
        self.authorize(context, Action.APPROVAL_READ, ResourceType.APPROVAL, proposal["approver_ref"])
        payload = proposal.get("payload") or {}
        source_ids = set(payload.get("source_refs", []))
        for item in [*payload.get("observations", []), *payload.get("hypotheses", [])]:
            source_ids.update(item.get("source_refs", []))
        for source_id in source_ids:
            self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        effect = self._effect_for(context.org_id, proposal_id, proposal["revision"])
        proposal["effect_ref"] = effect["effect_key"] if effect else None
        proposal["tool_effect"] = self._tool_effect(proposal["run_id"], proposal["action"])
        if proposal["tool_effect"] is not None:
            proposal["tool_effect"]["preview"] = tool_write_preview(proposal.get("preview"))
        proposal["task_effect"] = self._task_effect(proposal["run_id"], proposal["action"])
        return proposal

    def _task_effect(self, run_id: str, action: str) -> dict[str, Any] | None:
        """Spec 054 §5: effect `kind: task` theo Template version run đã pin — loại effect, mô tả trong catalog, role nhận
        (ID + tên role) — để phiếu nói rõ "Duyệt" sẽ giao việc gì cho ai. None với effect tool/duyệt bước/kế hoạch."""
        from template.effects import pinned_effect

        with self._engine.connect() as conn:
            pinned = pinned_effect(conn, run_id, action)
        if pinned is None or pinned[1].kind != "task":
            return None
        template, definition = pinned
        role = next((item for item in template.roles if item.role_id == definition.recipient_role), None)
        return {"effect_type": definition.effect_type, "description": definition.description or None,
                "recipient_role": definition.recipient_role,
                "recipient_role_title": role.title if role is not None else None}

    def _tool_effect(self, run_id: str, action: str) -> dict[str, Any] | None:
        """Effect `kind: tool` (Spec 022): connector, tool, tier theo Template version run đã pin để người duyệt
        thấy đúng tool sẽ được gọi (không URL, không credential). None với effect khác."""
        from template.effects import pinned_effect, tool_of

        with self._engine.connect() as conn:
            pinned = pinned_effect(conn, run_id, action)
        if pinned is None or pinned[1].kind != "tool":
            return None
        template, definition = pinned
        tool = tool_of(template, definition)
        if tool is None:
            return None
        params, manifest = tool
        return {"tool_id": definition.tool, "connector": "mcp", "connector_id": params.directory_id,
                "remote_tool": params.remote_tool, "risk_tier": params.risk_tier,
                "server_origin": manifest.server_origin, "input_schema": manifest.input_schema}

    def decide(
        self,
        verified_user_id: str,
        *,
        proposal_id: str,
        proposal_revision: int,
        expected_version: int,
        choice: str,
        comment: str | None,
        plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`plan` (Spec 042): kế hoạch người duyệt sửa rồi duyệt — chỉ với `approve` của phiếu `plan.approval`; kiểm sau
        khi xác nhận đúng người duyệt, lưu cùng decision (append-only) và audit `plan.edited`."""
        context = self.viewer(verified_user_id)
        proposal = self.approvals.get_proposal(context.org_id, proposal_id, proposal_revision)
        if proposal is None:
            raise NotFound(proposal_id)
        # Có grant decide vẫn chưa đủ: phải đúng approver của proposal này (Spec 005 §4).
        self._require_member(context, proposal.approver_ref == verified_user_id, "actor_not_approver",
                             resource_type="approval", resource_id=proposal_id)
        # Decision là effect: bind với đúng nội dung proposal đang duyệt (Spec 005 §3).
        self.authorize(
            context,
            Action.APPROVAL_DECIDE,
            ResourceType.APPROVAL,
            proposal.approver_ref,
            payload_digest=proposal.content_digest,
        )
        edit = None
        if plan is not None:
            from task_services.plans import validated_plan_edit

            stored = self._latest_proposal(context.org_id, proposal_id, proposal_revision)
            edit = validated_plan_edit(proposal.action, stored["payload"], plan)
        try:
            updated = self.approvals.append_decision(
                context.org_id, proposal_id, proposal_revision, verified_user_id, choice, expected_version, comment,
                payload=edit,
            )
        except ApprovalConflict as exc:
            raise Conflict(str(exc)) from exc
        return {
            "decision_id": f"dec_{uuid.uuid4().hex}",
            "proposal_id": proposal_id,
            "proposal_revision": proposal_revision,
            "choice": choice,
            # Decision đã lưu; worker mới là nơi thực hiện effect (accepted ≠ succeeded).
            "processing_status": "accepted",
            "status": updated.status.value,
        }

    def get_effect(self, verified_user_id: str, *, proposal_id: str, revision: int) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        proposal = self._latest_proposal(context.org_id, proposal_id, revision)
        run = self._row(runs, runs.c.run_id == proposal["run_id"], org_id=context.org_id)
        # Requester đọc được trạng thái effect mà không cần quyền notification của người nhận (Spec 004 §3).
        self._require_member(
            context, verified_user_id in {run["initiator_id"], proposal["approver_ref"]}, "effect_not_member",
            resource_type="effect", resource_id=proposal_id,
        )
        self.authorize(context, Action.EFFECT_READ, ResourceType.EFFECT, run["initiator_id"])
        with self._engine.connect() as conn:
            row = conn.execute(
                select(effects).where(
                    effects.c.org_id == context.org_id,
                    effects.c.proposal_id == proposal_id,
                    effects.c.proposal_revision == revision,
                )
            ).one_or_none()
            if row is None:
                raise NotFound(proposal_id)
            receipt = conn.execute(
                select(receipts).where(receipts.c.effect_key == row.effect_key)
            ).one_or_none()
        return {
            "effect_id": row.handoff_id,  # cột DB giữ tên cũ (S6)
            "effect_type": row.effect_type,
            "proposal_id": proposal_id,
            "proposal_revision": revision,
            "status": row.status,
            "version": row.version,
            "reason": row.failure_code,
            "task_ref": receipt.task_id if receipt else None,
            "receipt_ref": row.effect_key if receipt else None,
            # Receipt của effect tool (Spec 022): tool, lần gọi, status + digest kết quả, thời điểm.
            "tool_ref": receipt.tool_id if receipt else None,
            "call_id": receipt.call_id if receipt else None,
            "result_status": receipt.result_status if receipt else None,
            "result_digest": receipt.result_digest if receipt else None,
            "committed_at": receipt.committed_at if receipt else None,
        }

    # --- Notification ---

    def list_notifications(self, verified_user_id: str) -> list[dict[str, Any]]:
        context = self.viewer(verified_user_id)
        # Inbox của chính viewer (recipient resolve từ identity); grant `notification.read` trên
        # resource = viewer (owner rule S2) vẫn phải có, như conversation/request.
        self.authorize(context, Action.NOTIFICATION_READ, ResourceType.NOTIFICATION, verified_user_id)
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(notifications)
                .where(
                    notifications.c.org_id == context.org_id,
                    notifications.c.recipient_id == verified_user_id,  # recipient resolve từ identity
                )
                .order_by(notifications.c.sequence)
            ).all()
        visible = []
        for row in rows:
            if row.kind in TASK_NOTIFICATION_KINDS:
                try:
                    self._read_task(context, verified_user_id, row.target_ref)
                except (Denied, NotFound):
                    continue
            visible.append(dict(row._mapping))
        return visible

    def mark_notification_read(self, verified_user_id: str, *, notification_id: str) -> dict[str, Any]:
        context = self.viewer(verified_user_id)
        notification = self._row(notifications, notifications.c.notification_id == notification_id, org_id=context.org_id)
        if notification["recipient_id"] != verified_user_id:
            # Che sự tồn tại notification của người khác (404) nhưng vẫn audit deny membership.
            self.audit_membership_denial(context, "notification_not_recipient", resource_type="notification",
                                         resource_id=notification_id)
            raise NotFound(notification_id)
        # Đánh dấu đã đọc là effect nhỏ: bind đúng notification (Spec 005 §3).
        digest = proposal_content_digest(action="notification.mark_read", recipient_ref=notification_id,
                                         canonical_payload={"notification_id": notification_id})
        self.authorize(context, Action.NOTIFICATION_MARK_READ, ResourceType.NOTIFICATION,
                       notification["recipient_id"], payload_digest=digest)
        if notification["kind"] in TASK_NOTIFICATION_KINDS:
            self._read_task(context, verified_user_id, notification["target_ref"])
        with self._engine.begin() as conn:
            row = conn.execute(
                update(notifications)
                .where(
                    notifications.c.org_id == context.org_id,
                    notifications.c.notification_id == notification_id,
                    notifications.c.recipient_id == verified_user_id,
                    notifications.c.read_at.is_(None),
                )
                .values(read_at=func.now())
                .returning(notifications)
            ).one_or_none()
            if row is None:  # đã đọc rồi hoặc không phải của mình
                row = conn.execute(
                    select(notifications).where(
                        notifications.c.org_id == context.org_id,
                        notifications.c.notification_id == notification_id,
                        notifications.c.recipient_id == verified_user_id,
                    )
                ).one_or_none()
                if row is None:
                    raise NotFound(notification_id)
        if row.kind == "task.assigned":
            self._read_task(context, verified_user_id, row.target_ref)
        return dict(row._mapping)

    # --- Setup demo ---

    def prepare_execution_scope(self, *, org_id: str, requester_id: str, agent_id: str) -> str:
        """Scope cho run: giao grant của requester và agent (xem governance.auth.scopes)."""
        entries = derive_scope_entries(
            self._policies.current_policy(org_id), requester_id=requester_id, agent_id=agent_id
        )
        return self.identities.create_scope(
            org_id=org_id,
            initiator_user_id=requester_id,
            agent_id=agent_id,
            entries=[(entry.action.value, entry.resource_type.value, entry.resource_id) for entry in entries],
        )

    def narrow_child_scope(self, parent_run: Any, *, target_agent_id: str) -> str:
        """ChildScopeFactory: giao scope cha với grant của agent con (Spec 005 §2)."""
        parent_scope = self.resolver.resolve_scope(parent_run.org_id, parent_run.scope_ref)
        if parent_scope is None:
            raise Denied("parent_scope_unresolved")
        requester = self.viewer(parent_scope.initiator_user_id)
        if requester.org_id != parent_run.org_id:
            raise Denied("org_mismatch")
        self.authorize(requester, Action.AGENT_EXECUTE, ResourceType.AGENT, target_agent_id)
        entries = narrow_scope_entries(
            parent_scope, self._policies.current_policy(parent_run.org_id), agent_id=target_agent_id
        )
        return self.identities.create_scope(
            org_id=parent_run.org_id,
            initiator_user_id=parent_scope.initiator_user_id,
            agent_id=target_agent_id,
            parent_scope_ref=parent_scope.scope_ref,
            entries=[(entry.action.value, entry.resource_type.value, entry.resource_id) for entry in entries],
        )

    # --- Helper ---

    def _conversation(self, org_id: str, conversation_id: str) -> dict[str, Any]:
        return self._row(conversations, conversations.c.conversation_id == conversation_id, org_id=org_id)

    def _read_conversation(
        self, context: ExecutionContext, verified_user_id: str, conversation_id: str, *,
        audit_membership: bool = True,
    ) -> dict[str, Any]:
        """Hai tầng kiểm cho đọc history: thành viên của record + grant `conversation.read`."""
        conversation = self._conversation(context.org_id, conversation_id)
        self._require_member(context, conversation["created_by"] == verified_user_id, "conversation_not_member",
                             resource_type="conversation", resource_id=conversation_id, audit=audit_membership)
        self.authorize(
            context, Action.CONVERSATION_READ, ResourceType.CONVERSATION, conversation["created_by"]
        )
        return conversation

    def _row(self, table, condition, org_id: str | None = None) -> dict[str, Any]:
        with self._engine.connect() as conn:
            statement = select(table).where(condition)
            if org_id is not None:
                statement = statement.where(table.c.org_id == org_id)
            row = conn.execute(statement).one_or_none()
        if row is None:
            raise NotFound(str(condition))
        return dict(row._mapping)

    def _latest_proposal(self, org_id: str, proposal_id: str, revision: int | None) -> dict[str, Any]:
        with self._engine.connect() as conn:
            statement = select(proposals).where(
                proposals.c.org_id == org_id, proposals.c.proposal_id == proposal_id
            )
            if revision is not None:
                statement = statement.where(proposals.c.revision == revision)
            row = conn.execute(statement.order_by(proposals.c.revision.desc())).first()
        if row is None:
            raise NotFound(proposal_id)
        return dict(row._mapping)

    def _effect_for(self, org_id: str, proposal_id: str, revision: int) -> dict[str, Any] | None:
        """Effect của đúng proposal + revision (B8): effect của revision cũ không gắn sang revision mới."""
        with self._engine.connect() as conn:
            row = conn.execute(
                select(effects).where(effects.c.org_id == org_id, effects.c.proposal_id == proposal_id,
                                      effects.c.proposal_revision == revision)
            ).one_or_none()
        return dict(row._mapping) if row else None


def utcnow() -> datetime:
    return datetime.now(UTC)
