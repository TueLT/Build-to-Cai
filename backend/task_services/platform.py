"""Service cho các route platform: kiểm quyền rồi mới đọc/ghi persistence.

Mọi method nhận `verified_user_id` là danh tính ĐÃ được xác minh ở tầng API. Org lấy từ record
principal, không lấy từ client. Không có method nào trả dữ liệu trước khi authorize.

Hai tầng kiểm, cả hai đều bắt buộc (Spec 005 §2–§3):

1. **Membership/ownership** đọc từ record: conversation của ai, task giao cho ai, proposal ai duyệt.
   Resource tạo lúc chạy nên không thể có grant đặt trước cho từng ID.
2. **Policy grant** trên resource mang ID của *người*: `task.read` trên `task:<user>` nghĩa là
   "được đọc việc giao cho người này". Quy ước resource này là đề xuất, cần chốt cùng registry (T04).
"""

import math
import re
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, and_, exists, func, or_, select, update

from domain.approval import TEMPLATE_CHANGE_ACTION
from domain.canonical import proposal_content_digest
from domain.choices import InvalidChoiceAnswer, answer_items, answer_text, render_choices_text
from domain.sources import evidence_refs, parse_file_source_id, source_resource_id
from persistence.sandbox import has_executions
from harness.runtime.messages import platform_message
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext, ResourceRef
from governance.auth.decision import ApprovalRequirement, Authorization, Decision
from governance.auth.evaluator import PolicyEvaluator
from governance.ports import PolicyRepository
from governance.auth.scopes import derive_scope_entries, narrow_scope_entries
from persistence.audit import UNKNOWN_ORG_ID, PgAuditSink
from persistence.approvals import ApprovalConflict, PgApprovalStore
from persistence.effect import effect_payload_of
from persistence.identity import NotOrgMember, PgContextResolver, PgIdentityStore, UnknownPrincipal
from persistence.notification_lifecycle import close_resolved_notifications
from persistence.queue import ConversationNotFound, IdempotencyConflict, TurnQueue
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
    routines,
    runs,
    run_config_snapshots,
    run_debates,
    run_plans,
    run_replies,
    tasks,
    turn_requests,
)
from runtime_config import positive_number
from task_services.org_context import requested_org
from task_services.pagination import InvalidCursor, Page, decode_cursor, encode_cursor, paginate, resolve_limit
from persistence.tenancy import system_scope


# Notification trỏ tới task: chỉ hiện/đánh dấu đọc khi viewer vẫn đọc được task đó.
TASK_NOTIFICATION_KINDS = frozenset({"task.assigned", "task.cancelled"})


class Denied(Exception):
    """Authorization deny; API map sang 403 (hoặc 404 khi cần che sự tồn tại)."""

    def __init__(self, reason_code: str, resource: str | None = None) -> None:
        super().__init__(reason_code)
        self.reason_code = reason_code
        # `<resource_type>:<resource_id>` bị từ chối (gán ở `PlatformServices.authorize`): để câu chờ quyền nêu thiếu gì
        # (review UX 04/10 #4). Không trả ra API.
        self.resource = resource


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


_PREVIEW_TEXT = ("summary", "name", "link", "sheet", "target", "modified_time", "visibility")
_CHANGE_TEXT = ("kind", "before_formula", "value_after")
_SPEND_AMOUNTS = ("daily_budget", "lifetime_budget", "monthly_max", "account_spend_cap", "amount_spent",
                  "cai_monthly_cap")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _spend(raw: Any) -> dict[str, Any] | None:
    """Khối `spend` (Spec 132 §4): số không âm hữu hạn, tiền tệ ISO 4217; sai dạng thì bỏ từng field, không đoán."""
    if not isinstance(raw, dict):
        return None

    def amount(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            return None
        return float(value)

    currency = raw.get("currency")
    spend = {key: amount(raw.get(key)) for key in _SPEND_AMOUNTS}
    if not any(value is not None for value in spend.values()):
        return None
    account = raw.get("ad_account_id")
    note = raw.get("note")
    return {"ad_account_id": str(account)[:64] if account is not None else None,
            "currency": currency if isinstance(currency, str) and _CURRENCY.match(currency) else None,
            **spend, "note": str(note)[:500] if note is not None else None}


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
            if isinstance(blocked, dict) else None,
            "spend": _spend(raw.get("spend"))}


def reply_payload(wait_id: str, wait_revision: int, text: str | None, judgment: dict[str, Any] | None = None,
                  attachment_refs: list[str] | None = None,
                  choice_answers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Nội dung canonical của reply để bind digest (Spec 005 §3); phân xử tranh luận (Spec 019) và file đính kèm
    (Spec 026) chỉ có mặt khi được gửi, nên digest của reply thường không đổi.

    Spec 086: reply trên thẻ trắc nghiệm bind `choice_answers` (đúng thứ người gửi) thay cho `text`: chữ của tin trả lời
    do server dựng từ `choice_answers` và phương án cố định của wait, nên replay tính lại được digest mà không cần đọc
    lại câu hỏi."""
    if choice_answers is not None:
        payload: dict[str, Any] = {"wait_id": wait_id, "wait_revision": wait_revision,
                                   "choice_answers": choice_answers}
    else:
        payload = {"wait_id": wait_id, "wait_revision": wait_revision, "text": text}
    if judgment is not None:
        payload["judgment"] = judgment
    if attachment_refs:
        payload["attachment_refs"] = list(attachment_refs)
    return payload


def message_payload(text: str, target_agent_ids: list[str], attachment_refs: list[str] | None = None,
                    mentions: list[str] | None = None, follow_up_assignment_id: str | None = None) -> dict[str, Any]:
    """Nội dung canonical của tin nhắn để bind digest; `attachment_refs` (Spec 026), `mentions` (Spec 055 §4) và
    `follow_up_assignment_id` (hỏi tiếp trong việc đã xong) chỉ có mặt khi có, nên digest của tin nhắn thường giữ
    nguyên. Một agent đích → `target_agent_id` như trước; không hoặc nhiều agent (sửa đổi 04/10/2026) →
    `target_agent_ids`."""
    payload: dict[str, Any] = {"text": text}
    if len(target_agent_ids) == 1:
        payload["target_agent_id"] = target_agent_ids[0]
    else:
        payload["target_agent_ids"] = list(target_agent_ids)
    if attachment_refs:
        payload["attachment_refs"] = list(attachment_refs)
    if mentions:
        payload["mentions"] = list(mentions)
    if follow_up_assignment_id:
        payload["follow_up_assignment_id"] = follow_up_assignment_id
    return payload


AGENT_REF_PREFIX = "agent:"
USER_REF_PREFIX = "user:"


def permitted(outcome: "Decision | Denied") -> bool:
    """Kết quả của `authorize_many` có cho đọc không: như `authorize` không có luồng duyệt (allow + không cần duyệt)."""
    return (isinstance(outcome, Decision) and outcome.authorization is Authorization.ALLOW
            and outcome.approval is not ApprovalRequirement.REQUIRED)


class _AuthorizationBatch:
    """Lô kiểm quyền của một request đọc (Spec 059): một principal, nhiều resource.

    Policy/evaluator lấy **một lần** (lazy) cho cả lô; mỗi resource khác nhau đánh giá một lần (decision dùng lại cho
    lần kiểm trùng trong cùng lô, không giữ qua request); mọi decision và deny ngoài evaluator được audit đúng một dòng,
    ghi trong **một** transaction khi lô đóng — trước khi route trả dữ liệu, kể cả khi lô kết thúc bằng exception.
    """

    def __init__(self, services: "PlatformServices", context: ExecutionContext,
                 step: "_AuthorizationStep | None" = None) -> None:
        self.context = context
        self.services = services
        self._step = step
        self._evaluator: PolicyEvaluator | None = None
        self._decisions: dict[tuple, Decision] = {}
        self._audited: set[tuple] = set()
        # Lô thuộc một lượt model (worker): dòng audit vào danh sách chung của lượt, ghi khi lượt đóng.
        self._rows: list[dict[str, Any]] = step.rows if step is not None else []
        self.file_outcomes: dict[tuple, Decision | Denied] = {}

    def decide(self, action: Action, resource: ResourceRef, payload_digest: str | None) -> tuple[tuple, Decision]:
        """Decision (chưa audit) của resource; đánh giá lần đầu, lần sau dùng lại."""
        key = (action, resource.resource_type, resource.resource_id, payload_digest)
        if self._step is not None:
            self._step.checks += 1
        decision = self._decisions.get(key)
        if decision is None:
            if self._evaluator is None:
                self._evaluator = (self._step.evaluator(self.context.org_id) if self._step is not None
                                   else self.services._evaluator(self.context.org_id))
            decision = self._evaluator.authorize(self.context, action, resource, payload_digest)
            self._decisions[key] = decision
        return key, decision

    def audit(self, key: tuple, action: Action, resource: ResourceRef, decision: Decision,
              payload_digest: str | None) -> None:
        if key not in self._audited:
            self._audited.add(key)
            self._rows.append(PgAuditSink.authorization_row(self.context, action, resource, decision, payload_digest))

    def deny(self, **values: Any) -> None:
        key = ("deny", values["event"], values["resource_type"], values["resource_id"], values["reason_code"])
        if key not in self._audited:
            self._audited.add(key)
            self._rows.append(PgAuditSink.denial_row(**values))

    def flush(self) -> None:
        rows, self._rows = self._rows, []
        PgAuditSink(self.services.engine).record_rows(rows)


# Lô đang mở của luồng hiện tại; `authorize`/`authorize_any`/audit deny với đúng context của lô thì gộp vào lô.
_ACTIVE_BATCH: ContextVar[_AuthorizationBatch | None] = ContextVar("authorization_batch", default=None)


class _StepScopes:
    """ScopeLookup của evaluator trong một lượt model: mỗi scope đọc DB một lần trong lượt (không giữ qua lượt)."""

    def __init__(self, resolver: PgContextResolver, step: "_AuthorizationStep") -> None:
        self._resolver = resolver
        self._step = step

    def resolve_scope(self, org_id: str, scope_ref: str):
        return self._step.memo(("scope", org_id, scope_ref), lambda: self._resolver.resolve_scope(org_id, scope_ref))


class _AuthorizationStep:
    """Phạm vi kiểm quyền của **một lượt model** ở worker: bước dựng context trước lời gọi provider (Spec 059 áp cho
    worker).

    Trong phạm vi, `authorize`/`authorize_any`/`authorize_many`/audit deny của cùng `PlatformServices` vào lô theo
    từng context (mỗi context một lô Spec 059: kiểm trùng đánh giá và audit một lần); policy/evaluator lấy một lần mỗi
    org; run context, viewer và scope chỉ đọc DB một lần mỗi lượt (`memo`). Mọi dòng audit ghi trong **một**
    transaction khi phạm vi đóng (`close`) — trước lời gọi provider, kể cả khi lượt dừng vì deny/exception. Không giữ
    gì qua lượt: lượt sau đọc lại policy, nên thu hồi quyền có hiệu lực từ lượt kế tiếp.
    """

    def __init__(self, services: "PlatformServices") -> None:
        self.services = services
        self.open = True
        self.rows: list[dict[str, Any]] = []
        # Số liệu cho span `context:build` (Spec 038): lần kiểm, lần lấy policy, dòng audit đã ghi.
        self.checks = 0
        self.policy_loads = 0
        self.audit_rows = 0
        self._batches: dict[int, _AuthorizationBatch] = {}
        self._evaluators: dict[str, PolicyEvaluator] = {}
        self._memo: dict[tuple, Any] = {}

    def batch(self, context: ExecutionContext) -> _AuthorizationBatch:
        batch = self._batches.get(id(context))
        if batch is None or batch.context is not context:
            batch = self._batches[id(context)] = _AuthorizationBatch(self.services, context, step=self)
        return batch

    def evaluator(self, org_id: str) -> PolicyEvaluator:
        evaluator = self._evaluators.get(org_id)
        if evaluator is None:
            self.policy_loads += 1
            evaluator = self._evaluators[org_id] = PolicyEvaluator(
                self.services._policies.current_policy(org_id), _StepScopes(self.services.resolver, self))
        return evaluator

    def memo(self, key: tuple, load: Any) -> Any:
        """Giá trị đọc DB dùng lại trong lượt; `load` raise thì không lưu (lần sau đọc lại, audit lại như cũ)."""
        if key not in self._memo:
            self._memo[key] = load()
        return self._memo[key]

    def close(self) -> None:
        """Ghi mọi dòng audit của lượt trong một transaction; gọi lại không làm gì."""
        if not self.open:
            return
        self.open = False
        rows, self.rows = self.rows, []
        self.audit_rows = len(rows)
        PgAuditSink(self.services.engine).record_rows(rows)


_ACTIVE_STEP: ContextVar[_AuthorizationStep | None] = ContextVar("authorization_step", default=None)


@dataclass(frozen=True)
class Enqueued:
    """`request_ids`: request của tin theo thứ tự agent được nhắc; rỗng = tin chỉ lưu (phòng, không nhắc agent)."""

    request_ids: tuple[str, ...]
    message_id: str
    conversation_id: str
    correlation_id: str

    @property
    def request_id(self) -> str | None:
        return self.request_ids[0] if self.request_ids else None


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
        self._usage_gate: Any = None

    @property
    def engine(self) -> Engine:
        """Engine dùng chung cho service khác cùng tầng (ví dụ StreamService)."""
        return self._engine

    # --- Authorization ---

    def policy_document(self, org_id: str):
        """Policy hiện hành của org (grant đã sinh từ Template): dùng để liệt kê người giữ một quyền."""
        return self._policies.current_policy(org_id)

    def _evaluator(self, org_id: str) -> PolicyEvaluator:
        return PolicyEvaluator(self._policies.current_policy(org_id), self.resolver)

    def viewer(self, verified_user_id: str, org_id: str | None = None) -> ExecutionContext:
        """Context của người dùng ở org `org_id`, hoặc org của request/lượt worker (`task_services.org_context`), hoặc
        org gốc của người đó (Spec 087 §7). Người không là thành viên active của org được chọn → `Denied`."""
        requested = org_id or requested_org()
        return self.memo_in_step(("viewer", verified_user_id, requested),
                                 lambda: self._resolve_viewer(verified_user_id, requested))

    def run_context(self, org_id: str, run_id: str) -> ExecutionContext | None:
        """`resolver.resolve_run_context`; trong lượt model đọc một lần và trả lại cùng đối tượng, nên mọi kiểm quyền
        của run trong lượt vào cùng lô."""
        return self.memo_in_step(("run_context", org_id, run_id),
                                 lambda: self.resolver.resolve_run_context(org_id, run_id))

    def memo_in_step(self, key: tuple, load: Any) -> Any:
        """Trong phạm vi kiểm quyền của một lượt model: đọc một lần, dùng lại trong lượt; ngoài phạm vi: gọi `load`."""
        step = self._step()
        return step.memo(key, load) if step is not None else load()

    def _resolve_viewer(self, verified_user_id: str, requested: str | None = None) -> ExecutionContext:
        try:
            org_id = self.resolver.org_of_user(verified_user_id, requested)
        except UnknownPrincipal as exc:
            self._audit_unknown_principal(verified_user_id, UNKNOWN_ORG_ID)
            raise Denied("principal_unknown") from exc
        except NotOrgMember as exc:
            # Spec 087 §7: header `X-CAI-Org` chỉ chọn trong org của chính người đó.
            self._audit_unknown_principal(verified_user_id, UNKNOWN_ORG_ID, reason_code="org_not_member")
            raise Denied("org_not_member") from exc
        context = self.resolver.resolve_viewer_context(org_id, verified_user_id)
        if context is None:
            self._audit_unknown_principal(verified_user_id, org_id)
            raise Denied("principal_unknown")
        return context

    def _audit_unknown_principal(self, verified_user_id: str, org_id: str, *,
                                 reason_code: str = "principal_unknown") -> None:
        """Danh tính không resolve được (không có/đã disable, chọn org không thuộc về) vẫn để lại dấu audit (bước 5).
        Dòng của org giả `_unknown` không thuộc tenant nào nên ghi ở phạm vi hệ thống (Spec 110)."""
        def record() -> None:
            PgAuditSink(self._engine).record_denial(
                org_id=org_id, actor_id=verified_user_id, event="authorization:identity", resource_type="principal",
                resource_id=verified_user_id, reason_code=reason_code)

        if org_id != UNKNOWN_ORG_ID:
            record()
            return
        with system_scope("audit: danh tính không resolve được (org _unknown)"):
            record()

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
                return self._file_source_outcome(context, action, resource_id, file_id)
        resource_id, decision = self._decide_audited(context, action, resource_type, resource_id, payload_digest)
        try:
            return self._enforce(decision, approval_handled=approval_handled)
        except Denied as exc:
            exc.resource = f"{resource_type.value}:{resource_id}"
            raise

    def _decide_audited(self, context: ExecutionContext, action: Action, resource_type: ResourceType,
                        resource_id: str, payload_digest: str | None) -> tuple[str, Decision]:
        """Decision của evaluator cho một resource (không phải nguồn file), đã audit; trả kèm resource_id đã chuẩn hóa.
        Trong lô (Spec 059) dùng chung evaluator, decision và transaction audit của lô; ngoài lô ghi audit ngay."""
        if resource_type is ResourceType.SOURCE:
            # Evidence tool connector có source_id theo lần gọi; quyền nằm trên nguồn của tool (Spec 012).
            resource_id = source_resource_id(resource_id)
        resource = ResourceRef(org_id=context.org_id, resource_type=resource_type, resource_id=resource_id)
        with self.authorization_batch(context) as batch:
            key, decision = batch.decide(action, resource, payload_digest)
            batch.audit(key, action, resource, decision, payload_digest)
        return resource_id, decision

    @contextmanager
    def authorization_batch(self, context: ExecutionContext) -> Iterator[_AuthorizationBatch]:
        """Mở lô kiểm quyền cho các route đọc (Spec 059). Trong lô, `authorize`/`authorize_any`/`authorize_many` và audit
        deny với **đúng** `context` này dùng chung một policy, mỗi resource đánh giá một lần, audit ghi một transaction khi
        lô đóng (trước khi route trả dữ liệu; cả khi deny/exception). Context khác (ví dụ requester của agent) không gộp.
        Lô lồng trong lô cùng context dùng lại lô ngoài."""
        active = self._batch_of(context)
        if active is not None:
            yield active
            return
        batch = _AuthorizationBatch(self, context)
        token = _ACTIVE_BATCH.set(batch)
        try:
            yield batch
        finally:
            _ACTIVE_BATCH.reset(token)
            batch.flush()

    def _batch_of(self, context: ExecutionContext) -> _AuthorizationBatch | None:
        active = _ACTIVE_BATCH.get()
        if active is not None and active.context is context and active.services is self:
            return active
        step = self._step()
        return step.batch(context) if step is not None else None

    def _step(self) -> _AuthorizationStep | None:
        step = _ACTIVE_STEP.get()
        return step if step is not None and step.open and step.services is self else None

    @contextmanager
    def authorization_step(self) -> Iterator[_AuthorizationStep]:
        """Phạm vi kiểm quyền của một lượt model ở worker (`_AuthorizationStep`). Caller gọi `close()` ngay trước lời
        gọi provider; thoát khối luôn đóng (ghi audit) nếu chưa đóng. Mở trong phạm vi đang mở thì dùng lại phạm vi
        ngoài."""
        active = self._step()
        if active is not None:
            yield active
            return
        step = _AuthorizationStep(self)
        token = _ACTIVE_STEP.set(step)
        try:
            yield step
        finally:
            _ACTIVE_STEP.reset(token)
            step.close()

    def authorize_many(
        self,
        context: ExecutionContext,
        action: Action,
        resource_type: ResourceType,
        resource_ids: Iterable[str],
        *,
        payload_digest: str | None = None,
    ) -> dict[str, Decision | Denied]:
        """Kiểm theo lô (Spec 059): một principal + action, nhiều resource → `resource_id` (như caller truyền) → kết quả.

        Không raise: `Decision` của evaluator (allow/deny/allow cần duyệt — caller tự xử lý, `permitted()` cho đường đọc)
        hoặc `Denied` khi bị từ chối ngoài evaluator (nguồn `file:`). Chuẩn hóa như `authorize` (`source_resource_id`,
        nguồn file); policy lấy một lần, mỗi resource khác nhau đánh giá và audit đúng một lần, audit một transaction.
        """
        outcomes: dict[str, Decision | Denied] = {}
        with self.authorization_batch(context):
            for resource_id in resource_ids:
                if resource_id in outcomes:
                    continue
                file_id = parse_file_source_id(resource_id) if resource_type is ResourceType.SOURCE else None
                if file_id is not None:
                    try:
                        outcomes[resource_id] = self._file_source_outcome(context, action, resource_id, file_id)
                    except Denied as exc:
                        outcomes[resource_id] = exc
                    continue
                outcomes[resource_id] = self._decide_audited(
                    context, action, resource_type, resource_id, payload_digest)[1]
        return outcomes

    def _file_source_outcome(self, context: ExecutionContext, action: Action, source_id: str,
                             file_id: str) -> Decision:
        """`_authorize_file_source`; trong lô mỗi nguồn file kiểm một lần, kết quả dùng lại trong lô."""
        batch = self._batch_of(context)
        if batch is None:
            return self._authorize_file_source(context, action, source_id, file_id)
        key = (action, source_id)
        outcome = batch.file_outcomes.get(key)
        if outcome is None:
            try:
                outcome = self._authorize_file_source(context, action, source_id, file_id)
            except Denied as exc:
                outcome = exc
            batch.file_outcomes[key] = outcome
        if isinstance(outcome, Denied):
            raise outcome
        return outcome

    def authorize_history_source(self, context: ExecutionContext, source_id: str, *,
                                 conversation_id: str | None) -> Decision:
        """Nguồn của một message history (lượt trước của hội thoại) đưa vào context model của run (B-1, audit 01/10).

        Nguồn `file:` kiểm ở mức hội thoại: file thuộc chính hội thoại của run, chưa bị xóa, requester là chủ hội thoại
        và còn `conversation.read` (có audit). Không đòi file được đưa cho cây run hiện tại (`visible_in_tree`): file đã
        đính kèm trong hội thoại vẫn đọc được ở các lượt sau. File dùng làm input sống của run (đính kèm, `files_read`,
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
            self._record_denial(
                context, org_id=context.org_id, actor_id=context.initiator_user_id, event=f"authorization:{action.value}",
                resource_type=ResourceType.SOURCE.value, resource_id=source_id, reason_code=reason,
                run_id=context.run_id, agent_id=context.actor_agent_id)
            return Denied(reason)

        if action is not Action.SOURCE_READ:
            raise deny("action_unknown")
        files = PgConversationFiles(self._engine)
        row = files.get(context.org_id, file_id)
        if row is None or row["deleted_at"] is not None:
            raise deny("file_unavailable")
        try:
            conversation = self._conversation(context.org_id, row["conversation_id"])
        except NotFound:
            raise deny("file_unavailable") from None
        principal = context.initiator_user_id
        if not self._is_conversation_member(context.org_id, principal, conversation):
            raise deny("conversation_not_member")
        if row.get("origin") == "agent" and not self._agent_file_visible(context.org_id, principal, row):
            raise deny("answer_not_shared")
        requester = self.viewer(principal) if context.is_agent_execution else context
        owner = self._conversation_owner(principal, conversation)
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

    def _is_conversation_member(self, org_id: str, principal_id: str, conversation: dict[str, Any]) -> bool:
        """Membership của hội thoại chứa file (Project Lead 08/10/2026 Q20): riêng → chỉ người tạo; phòng (Spec 055) →
        người đang giữ một role của phòng."""
        from task_services.rooms import is_room, room_member_ids

        if conversation.get("deleted_at") is not None:
            return False
        if not is_room(conversation):
            return conversation["created_by"] == principal_id
        with self._engine.connect() as conn:
            return principal_id in room_member_ids(conn, org_id, conversation["room_id"])

    def _agent_file_visible(self, org_id: str, principal_id: str, row: dict[str, Any]) -> bool:
        """File agent lưu (Spec 031 §1, Q20) theo độ hiển thị của câu trả lời của yêu cầu đã tạo ra nó: câu trả lời cuối
        của run gốc còn "Chỉ bạn thấy" (`visibility = private`) hoặc chưa có → chỉ requester; đã chia sẻ với nhóm
        (`room`, chia sẻ = công bố, 04/10) → mọi thành viên hội thoại."""
        from persistence.message_kinds import final_message_id
        from persistence.sandbox import _ROOT_OF

        with self._engine.connect() as conn:
            root = conn.execute(_ROOT_OF, {"run_id": row.get("source_run_id") or ""}).first()
            if root is None:
                return False
            initiator = conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == root.run_id)).scalar()
            visibility = conn.execute(select(messages.c.visibility).where(
                messages.c.org_id == org_id, messages.c.message_id == final_message_id(root.run_id))).scalar()
        return visibility == "room" or principal_id == initiator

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
        if not resource_ids:
            raise Denied("resource_invalid")  # danh sách resource rỗng: fail closed
        with self.authorization_batch(context) as batch:
            for index, resource_id in enumerate(resource_ids):
                resource = ResourceRef(org_id=context.org_id, resource_type=resource_type, resource_id=resource_id)
                key, decision = batch.decide(action, resource, None)
                if decision.authorization is Authorization.ALLOW or index == len(resource_ids) - 1:
                    batch.audit(key, action, resource, decision, None)
                    break
        return self._enforce(decision, approval_handled=False)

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
        self._record_denial(
            context, org_id=context.org_id, actor_id=context.initiator_user_id, event="authorization:membership",
            resource_type=resource_type, resource_id=resource_id, reason_code=reason,
            run_id=context.run_id, agent_id=context.actor_agent_id)

    def _record_denial(self, context: ExecutionContext, **values: Any) -> None:
        """Deny ngoài evaluator: trong lô của `context` thì vào transaction của lô, ngoài lô ghi ngay."""
        batch = self._batch_of(context)
        if batch is not None:
            batch.deny(**values)
        else:
            PgAuditSink(self._engine).record_denial(**values)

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
        # Spec 140 §1: hội thoại mở sẵn cho routine (Template, lịch chạy) mà routine chưa chạy lần nào, nên chưa có tin
        # nhắn. Routine từ Template bắt đầu tắt (Spec 165 RT-6): người được giao chưa giao việc gì, thanh bên và thẻ "Bắt
        # đầu" không tính hội thoại này; vẫn trả trong danh sách để "Mở" ở Hoạt động mở được.
        awaiting_routine = and_(
            exists().where(routines.c.org_id == conversations.c.org_id,
                           routines.c.conversation_id == conversations.c.conversation_id),
            ~exists().where(messages.c.org_id == conversations.c.org_id,
                            messages.c.conversation_id == conversations.c.conversation_id),
        ).label("awaiting_routine")
        statement = select(conversations, first_message_text, thread_count, awaiting_routine).where(
            conversations.c.org_id == context.org_id, conversations.c.created_by == verified_user_id,
            conversations.c.deleted_at.is_(None),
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
            self._attach_waiting(conn, context.org_id, verified_user_id, rows)
            self._attach_working(conn, context.org_id, rows)
            self._attach_unread(conn, context.org_id, verified_user_id, rows)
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
    def _attach_waiting(conn, org_id: str, viewer_id: str, rows: list[dict[str, Any]]) -> None:
        """Plan UI/UX 14/10 (T5): hội thoại có run đang chờ chính người xem — câu hỏi (`input`) hoặc cấp quyền (`access`) —
        để "Cần bạn xử lý" và thanh bên không phụ thuộc thông báo đã đọc hay chưa. Run hỏi người khác (`ask_member`,
        `wait_addressee` khác viewer) không tính. Spec 140 §6: run chờ duyệt mà người duyệt của đề xuất đang chờ là viewer
        thì `approval` (kèm `waiting_proposal_id` để mở thẳng phiếu duyệt); duyệt do người khác quyết thì không tính.
        Nhiều run chờ cùng hội thoại: `access` > `approval` > `input`."""
        for row in rows:
            row["waiting_reason"] = None
            row["waiting_since"] = None
            row["waiting_proposal_id"] = None
        by_id = {row["conversation_id"]: row for row in rows}
        if not by_id:
            return
        rank = {None: 0, "input": 1, "approval": 2, "access": 3}

        def mark(conversation_id, reason, since, proposal_id=None):
            row = by_id[conversation_id]
            if rank[reason] > rank[row["waiting_reason"]]:
                row["waiting_reason"] = reason
                row["waiting_proposal_id"] = proposal_id
            if row["waiting_since"] is None or since < row["waiting_since"]:
                row["waiting_since"] = since

        addressed_to_viewer = or_(runs.c.wait_addressee == viewer_id,
                                  and_(runs.c.wait_addressee.is_(None), runs.c.initiator_id == viewer_id))
        for run in conn.execute(select(runs.c.conversation_id, runs.c.wait_reason, runs.c.updated_at).where(
                runs.c.org_id == org_id, runs.c.conversation_id.in_(list(by_id)),
                runs.c.status == "waiting_human", runs.c.wait_reason.in_(["input", "access"]),
                addressed_to_viewer)).all():
            mark(run.conversation_id, run.wait_reason, run.updated_at)
        # Wait duyệt dùng `wait_id`/`wait_revision` = proposal_id/revision đang chờ.
        approval_join = runs.join(proposals, (proposals.c.org_id == runs.c.org_id)
                                  & (proposals.c.proposal_id == runs.c.wait_id)
                                  & (proposals.c.revision == runs.c.wait_revision))
        for run in conn.execute(select(runs.c.conversation_id, runs.c.updated_at, proposals.c.proposal_id)
                                .select_from(approval_join).where(
                runs.c.org_id == org_id, runs.c.conversation_id.in_(list(by_id)),
                runs.c.status == "waiting_human", runs.c.wait_reason == "approval",
                proposals.c.status == "pending", proposals.c.approver_ref == viewer_id)).all():
            mark(run.conversation_id, "approval", run.updated_at, run.proposal_id)

    @staticmethod
    def _attach_working(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 140 §6 (AC-3): hội thoại có request đang xếp hàng hoặc đang chạy mà không có yêu cầu tạm dừng → `working`
        để thanh bên hiện "đang chạy". Request đang chờ người (run `waiting_human`) vẫn tính; FE ưu tiên `waiting_reason`."""
        for row in rows:
            row["working"] = False
        by_id = {row["conversation_id"]: row for row in rows}
        if not by_id:
            return
        for conversation_id in conn.execute(select(turn_requests.c.conversation_id).distinct().where(
                turn_requests.c.org_id == org_id, turn_requests.c.conversation_id.in_(list(by_id)),
                turn_requests.c.status.in_(["queued", "active"]), turn_requests.c.pause_requested_at.is_(None))).scalars():
            by_id[conversation_id]["working"] = True

    @staticmethod
    def _attach_unread(conn, org_id: str, viewer_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 140 §6 (AC-3): `unread` khi có tin của người khác ở luồng chính sau mốc đã đọc của người xem."""
        from persistence.conversation_reads import unread_conversation_ids

        unread = unread_conversation_ids(conn, org_id, viewer_id, [row["conversation_id"] for row in rows])
        for row in rows:
            row["unread"] = row["conversation_id"] in unread

    def mark_conversation_read(self, verified_user_id: str, *, conversation_id: str,
                               through_sequence: int) -> dict[str, Any]:
        """Spec 140 §6 (AC-3): người xem đã thấy tới tin `through_sequence` (giao diện gửi khi hội thoại đang mở trên tab
        đang hiện). Quyền như đọc history (thành viên + `conversation.read`); mốc chỉ tăng, quá tin cuối thì lấy tin cuối.
        Gọi lại không đổi gì nên `Idempotency-Key` không dùng để dedupe. Không audit riêng ngoài decision đọc."""
        from persistence.conversation_reads import mark_read

        context = self.viewer(verified_user_id)
        self._read_conversation(context, verified_user_id, conversation_id)
        with self._engine.begin() as conn:
            latest = conn.execute(select(func.max(messages.c.sequence)).where(
                messages.c.org_id == context.org_id, messages.c.conversation_id == conversation_id)).scalar() or 0
            row = mark_read(conn, context.org_id, conversation_id, verified_user_id, min(through_sequence, latest))
        return {key: row[key] for key in ("conversation_id", "last_read_sequence", "read_at")}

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
        # Spec 059: một lô kiểm quyền cho cả request (conversation.read + source.read của mọi tin).
        with self.authorization_batch(context):
            return self._list_messages(context, verified_user_id, conversation_id=conversation_id,
                                       after_sequence=after_sequence, cursor=cursor, limit=limit)

    def _list_messages(self, context: ExecutionContext, verified_user_id: str, *, conversation_id: str,
                       after_sequence: int | None, cursor: str | None, limit: int | None) -> Page:
        conversation = self._read_conversation(context, verified_user_id, conversation_id)
        limit = resolve_limit(limit)
        key = decode_cursor(self.MESSAGE_CURSOR, cursor)
        lower_bounds = [value for value in (after_sequence, key.get("sequence")) if value is not None]
        # Spec 055 §2: trả cả tin giữa agent (có `thread_id` lưu sẵn: giao việc, câu tiến độ/kết quả của run con…), web
        # tự xếp vào phòng và khung việc. Câu hỏi/duyệt của run con và câu người trả lời (lưu `thread_id` NULL) mang
        # `thread_id` của việc chứa run con đó (Spec 037). `requester_ref` (chip "cho …"): `_attach_room_fields`.
        statement = select(messages, assignments.c.assignment_id.label("run_thread_id")).select_from(
            messages.outerjoin(assignments, (assignments.c.org_id == messages.c.org_id)
                               & (assignments.c.child_run_id == messages.c.run_id))
        ).where(
            messages.c.org_id == context.org_id, messages.c.conversation_id == conversation_id,
        )
        if lower_bounds:
            statement = statement.where(messages.c.sequence > max(lower_bounds))
        statement = statement.order_by(messages.c.sequence)
        if limit is not None:
            statement = statement.limit(limit + 1)
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(statement).all()]
            self._attach_decisions(conn, context.org_id, rows)
            self._attach_choice_answers(conn, context.org_id, rows)
            self._attach_room_fields(conn, context.org_id, verified_user_id, rows, room=conversation.get("kind") == "room")
        for row in rows:
            run_thread_id = row.pop("run_thread_id")
            row["thread_id"] = row["thread_id"] or run_thread_id
        self.redact_unreadable_sources(context, rows)
        # Spec 040: nguồn do agent con thu thập (hiện trong trao đổi) tách khỏi nguồn agent của message tự dẫn.
        from task_services.message_sources import mark_child_sources
        from persistence.auto_approvals import attach_auto_approvals
        with self._engine.connect() as conn:
            mark_child_sources(conn, context.org_id, rows)
            # Spec 054 §7: chi tiết có cấu trúc của mục "Đã tự duyệt".
            attach_auto_approvals(conn, context.org_id, rows)
        from task_services.files import FileServices, attachment_views, saved_file_cards
        attachment_views(FileServices(self).files, context.org_id, rows)
        # Spec 063 §3 (C3): file agent lưu trong yêu cầu → thẻ tải xuống dưới câu trả lời cuối.
        saved_file_cards(self._engine, context.org_id, rows)
        return paginate(
            rows,
            limit=limit,
            kind=self.MESSAGE_CURSOR,
            key_of=lambda row: {"sequence": row["sequence"]},
        )

    @staticmethod
    def _attach_choice_answers(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 086: tin trả lời trên thẻ trắc nghiệm mang câu hỏi + lựa chọn (`choice_answers`) dựng từ
        `run_replies.choice_answers` và phương án của đúng tin câu hỏi (`msg:<run>:wait:<wait>:<revision>`), để web hiện
        thẻ hỏi–đáp. Tin câu hỏi nằm cùng hội thoại nên quyền đọc đã kiểm ở `list_messages`; dữ liệu lưu sai dạng thì bỏ
        qua (web hiện chữ như cũ)."""
        for row in rows:
            row["choice_answers"] = None
        by_message = {row["message_id"]: row for row in rows}
        if not by_message:
            return
        replies = conn.execute(select(
            run_replies.c.message_id, run_replies.c.run_id, run_replies.c.wait_id, run_replies.c.wait_revision,
            run_replies.c.choice_answers,
        ).where(run_replies.c.org_id == org_id, run_replies.c.message_id.in_(list(by_message)),
                run_replies.c.choice_answers.is_not(None))).all()
        if not replies:
            return
        question_ids = {reply.message_id: f"msg:{reply.run_id}:wait:{reply.wait_id}:{reply.wait_revision}"
                        for reply in replies}
        questions = {row.message_id: row for row in conn.execute(
            select(messages.c.message_id, messages.c.choices).where(
                messages.c.org_id == org_id, messages.c.message_id.in_(list(question_ids.values()))))}
        for reply in replies:
            question = questions.get(question_ids[reply.message_id])
            if question is None or not question.choices:
                continue
            try:
                items = answer_items(question.choices, reply.choice_answers)
            except (InvalidChoiceAnswer, ValidationError):
                continue
            by_message[reply.message_id]["choice_answers"] = items

    @staticmethod
    def _attach_decisions(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
        """Spec 054 §6: tin chờ duyệt mang quyết định của đúng phiếu (proposal + revision trong ID của tin), để nhãn "xin
        … duyệt" đổi ngay khi có quyết định mà không phụ thuộc trạng thái run hiện tại (run có thể đã chờ phiếu khác).
        Thành viên hội thoại đã được kiểm ở `list_messages`; chỉ đọc lựa chọn, người quyết định, thời điểm và trạng thái
        effect của phiếu (`effect_status`: dòng "✓ Đã thực hiện" chỉ hiện khi effect thật sự xong, Spec 081)."""
        from persistence.effect import effect_statuses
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
        statuses = effect_statuses(conn, org_id, set(waits))
        for decision in conn.execute(select(decisions).where(decisions.c.org_id == org_id, condition)
                                     .order_by(decisions.c.created_seq)).all():
            key = (decision.proposal_id, decision.revision)
            for row in waits.get(key, []):
                row["decision"] = {"proposal_id": decision.proposal_id, "proposal_revision": decision.revision,
                                   "choice": decision.choice, "actor_ref": decision.actor_id,
                                   "decided_at": decision.created_at, "effect_status": statuses.get(key)}

    @staticmethod
    def _attach_room_fields(conn, org_id: str, viewer_id: str, rows: list[dict[str, Any]], *, room: bool) -> None:
        """Spec 055 §6: `requester_ref` (người hỏi của lượt chứa tin: requester của request, hoặc người khởi tạo run với
        tin trả lời/câu hỏi của run) cho chip "cho <Người>"; `approver_ref` của tin chờ duyệt ("Chờ <tên> duyệt"); tin
        "xem riêng" của người khác (`withheld`) chỉ còn dòng "<Agent> đã trả lời riêng cho <Người>" — không chữ, nguồn,
        report, file. Thành viên hội thoại đã được kiểm ở `list_messages`."""
        from persistence.message_kinds import approval_wait_of

        request_ids = sorted({row["request_id"] for row in rows if row.get("request_id")})
        run_ids = sorted({row["run_id"] for row in rows if row.get("run_id")})
        request_rows = conn.execute(select(turn_requests.c.request_id, turn_requests.c.requester_id,
                                           turn_requests.c.follow_up_assignment_id).where(
            turn_requests.c.org_id == org_id, turn_requests.c.request_id.in_(request_ids))).all() if request_ids else []
        requesters = {row.request_id: row.requester_id for row in request_rows}
        # Hỏi tiếp trong việc đã xong: mọi tin của request đó mang việc gốc để web xếp vào cùng thread.
        follow_ups = {row.request_id: row.follow_up_assignment_id for row in request_rows}
        initiators = dict(conn.execute(select(runs.c.run_id, runs.c.initiator_id).where(
            runs.c.org_id == org_id, runs.c.run_id.in_(run_ids))).all()) if run_ids else {}
        waits = {}
        for row in rows:
            row["requester_ref"] = requesters.get(row.get("request_id")) or initiators.get(row.get("run_id"))
            row["follow_up_assignment_id"] = follow_ups.get(row.get("request_id"))
            row["approver_ref"] = None
            row["withheld"] = False
            wait = approval_wait_of(row["message_id"], row.get("run_id"))
            if wait is not None:
                waits.setdefault(wait, []).append(row)
        if waits:
            condition = or_(*[(proposals.c.proposal_id == proposal_id) & (proposals.c.revision == revision)
                              for proposal_id, revision in waits])
            for proposal in conn.execute(select(proposals.c.proposal_id, proposals.c.revision, proposals.c.approver_ref)
                                         .where(proposals.c.org_id == org_id, condition)).all():
                for row in waits.get((proposal.proposal_id, proposal.revision), []):
                    row["approver_ref"] = proposal.approver_ref
        hidden = [row for row in rows if room and row.get("visibility") == "private"
                  and row["requester_ref"] != viewer_id]
        if not hidden:
            return
        names = dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
            principals.c.org_id == org_id,
            principals.c.principal_id.in_(sorted({ref for row in hidden
                                                  for ref in (row["author_ref"], row["requester_ref"]) if ref})))).all())
        for row in hidden:
            author = names.get(row["author_ref"]) or row["author_ref"]
            requester = names.get(row["requester_ref"]) or row["requester_ref"] or "requester"
            row.update(text=f"{author} đã trả lời riêng cho {requester}.", content_ref=None, source_refs=[],
                       report=None, withheld=True, withheld_reason="private")
            if "attachment_refs" in row:
                row["attachment_refs"] = []

    def redact_unreadable_sources(self, context: ExecutionContext, rows: list[dict[str, Any]]) -> None:
        """Message dựa trên nguồn viewer không còn `source.read` (có audit) bị ẩn nội dung, giữ sequence. Nút "báo cáo
        của agent con" (sửa đổi Spec 050) không phải nguồn: nó hiện khi mọi nguồn nó dựa trên (cùng danh sách) đọc được.

        Ngoại lệ (issue #109): tin mà requester đã chủ động chia sẻ cho cả phòng (`shared_by`, sau khi xác nhận có người
        không đọc được nguồn; có audit lúc chia sẻ) vẫn hiện chữ của câu trả lời cho người thiếu quyền; nguồn, báo cáo,
        file vẫn ẩn và tin mang `sources_withheld`."""
        from domain.sources import evidence_refs

        # Spec 059: kiểm theo lô — mỗi nguồn khác nhau một decision, một dòng audit.
        source_ids = [[source["source_id"] for source in evidence_refs(row.get("source_refs") or [])] for row in rows]
        outcomes = self.authorize_many(context, Action.SOURCE_READ, ResourceType.SOURCE,
                                       [source_id for ids in source_ids for source_id in ids])
        for row, ids in zip(rows, source_ids):
            if not all(permitted(outcomes[source_id]) for source_id in ids):
                if row.get("shared_by") and row.get("text"):
                    row["content_ref"] = None
                    row["source_refs"] = []
                    row["report"] = None
                    row["sources_withheld"] = True
                    row["files_withheld"] = True  # Spec 063 §3: không thêm thẻ file agent lưu
                    if "attachment_refs" in row:
                        row["attachment_refs"] = []
                    continue
                # Giữ sequence để pagination không mất event; không lộ summary/citation cũ.
                row["text"] = platform_message("content.withheld")
                # Plan UI/UX 14/10: tin bị ẩn vì người xem thiếu quyền nguồn — FE hiện khối riêng kèm cách xin quyền.
                row["withheld"] = True
                row["withheld_reason"] = "access"
                row["content_ref"] = None
                row["source_refs"] = []
                row["report"] = None  # Spec 054 §4: chi tiết của câu trả lời cũng dựa trên nguồn đó
                row["files_withheld"] = True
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

    def set_typing(self, verified_user_id: str, *, conversation_id: str, typing: bool) -> None:
        """Spec 060: báo cho thành viên khác của hội thoại biết người này đang nhập tin. Cùng điều kiện đọc hội thoại như
        `GET /messages` (thành viên + `conversation.read`); không ghi bảng nào, chỉ NOTIFY frame tạm. Người không đọc được
        hội thoại → 403/404 như đường đọc, nên không dò được hội thoại của người khác."""
        from persistence.answer_stream import publish_typing

        context = self.viewer(verified_user_id)
        self._read_conversation(context, verified_user_id, conversation_id)
        publish_typing(self.engine, org_id=context.org_id, conversation_id=conversation_id,
                       user_id=verified_user_id, typing=typing)

    CONVERSATION_DELETED_EVENT = "conversation.deleted"

    def delete_conversation(self, verified_user_id: str, *, conversation_id: str) -> None:
        """Xóa mềm hội thoại riêng (migration 0066): ẩn khỏi `GET /conversations`, mọi đường đọc/gửi tin theo ID trả 404;
        tin nhắn, run, duyệt, effect, task và audit giữ nguyên.

        Quyền: thành viên (hội thoại riêng → chỉ người tạo) + `conversation.write` trên người tạo (owner rule S2), bind đúng
        hội thoại. Phòng và hội thoại của routine còn hiệu lực → 409 `conversation_not_deletable`; còn request `queued` /
        `active` (kể cả đang chờ người duyệt/trả lời) → 409 `conversation_busy`. Gọi lại sau khi đã xóa: không lỗi, không
        ghi thêm audit. Audit `conversation.deleted`.
        """
        from api.errors import ApiError
        from persistence.audit import append_audit
        from task_services.rooms import is_room

        context = self.viewer(verified_user_id)
        conversation = self._conversation(context.org_id, conversation_id)
        if conversation["deleted_at"] is not None and conversation["deleted_by"] == verified_user_id:
            return
        self._read_conversation(context, verified_user_id, conversation_id)
        if is_room(conversation):
            raise ApiError(409, "conversation_not_deletable", "Phòng không xóa được.")
        digest = proposal_content_digest(action="conversation.delete", recipient_ref=conversation_id,
                                         canonical_payload={"conversation_id": conversation_id})
        self.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, conversation["created_by"],
                       payload_digest=digest)
        with self._engine.begin() as conn:
            # Khóa dòng hội thoại như `TurnQueue.enqueue`: tin gửi cùng lúc hoặc vào hàng trước (bị chặn busy dưới đây),
            # hoặc chờ khóa rồi thấy hội thoại đã xóa.
            locked = conn.execute(select(conversations.c.deleted_at).where(
                conversations.c.org_id == context.org_id, conversations.c.conversation_id == conversation_id,
            ).with_for_update()).one()
            if locked.deleted_at is not None:
                return
            if conn.execute(select(routines.c.routine_id).where(
                    routines.c.org_id == context.org_id, routines.c.conversation_id == conversation_id,
                    # Spec 165: routine Đã xong không còn lần chạy nào nên không giữ hội thoại lại.
                    routines.c.deleted_at.is_(None), routines.c.completed_at.is_(None)).limit(1)).first() is not None:
                raise ApiError(409, "conversation_not_deletable",
                               "Hội thoại của lịch chạy không xóa được; xóa lịch chạy trước.")
            if conn.execute(select(turn_requests.c.request_id).where(
                    turn_requests.c.org_id == context.org_id, turn_requests.c.conversation_id == conversation_id,
                    turn_requests.c.status.in_(("queued", "active"))).limit(1)).first() is not None:
                raise ApiError(409, "conversation_busy",
                               "Hội thoại còn việc đang chạy hoặc đang chờ; dừng hoặc chờ xong rồi mới xóa.")
            conn.execute(update(conversations).where(
                conversations.c.org_id == context.org_id, conversations.c.conversation_id == conversation_id,
            ).values(deleted_at=func.now(), deleted_by=verified_user_id))
            append_audit(conn, org_id=context.org_id, actor_id=verified_user_id, event=self.CONVERSATION_DELETED_EVENT,
                         resource_type="conversation", resource_id=conversation_id, decision="allow",
                         reason_code="soft_delete", payload_digest=digest)

    CONVERSATION_RENAMED_EVENT = "conversation.renamed"

    def rename_conversation(self, verified_user_id: str, *, conversation_id: str, title: str | None,
                            expected_version: int) -> dict[str, Any]:
        """Đặt tên hội thoại riêng (Spec 140 D18, migration 0077): `title` (gộp khoảng trắng, 1..80 ký tự) thay tên tự
        động; `None` hoặc chuỗi rỗng = quay về tên tự động (tin nhắn đầu, Spec 020). Quyền như xóa: người tạo +
        `conversation.write` trên người tạo, bind đúng hội thoại và tên mới. Phòng → 409 `conversation_not_renamable`
        (tên phòng do Template đặt); lệch `expected_version` → 409 `version_conflict`. Cùng tên → trả như cũ, không ghi.
        Audit `conversation.renamed`. Trả dòng hội thoại như `list_conversations` (có `first_message_text`)."""
        from api.errors import ApiError
        from persistence.audit import append_audit
        from task_services.rooms import is_room

        normalized = " ".join((title or "").split())[:80] or None
        context = self.viewer(verified_user_id)
        conversation = self._read_conversation(context, verified_user_id, conversation_id)
        if is_room(conversation):
            raise ApiError(409, "conversation_not_renamable", "Tên phòng do Template đặt, không đổi ở đây.")
        digest = proposal_content_digest(action="conversation.rename", recipient_ref=conversation_id,
                                         canonical_payload={"conversation_id": conversation_id, "title": normalized})
        self.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, conversation["created_by"],
                       payload_digest=digest)
        with self._engine.begin() as conn:
            locked = conn.execute(select(conversations.c.version, conversations.c.title).where(
                conversations.c.org_id == context.org_id, conversations.c.conversation_id == conversation_id,
                conversations.c.deleted_at.is_(None),
            ).with_for_update()).first()
            if locked is None:
                raise NotFound(conversation_id)
            if locked.title != normalized:
                if locked.version != expected_version:
                    raise ApiError(409, "version_conflict", "Hội thoại vừa được đổi ở nơi khác; tải lại rồi thử lại.")
                conn.execute(update(conversations).where(
                    conversations.c.org_id == context.org_id, conversations.c.conversation_id == conversation_id,
                ).values(title=normalized, version=conversations.c.version + 1))
                append_audit(conn, org_id=context.org_id, actor_id=verified_user_id,
                             event=self.CONVERSATION_RENAMED_EVENT, resource_type="conversation",
                             resource_id=conversation_id, decision="allow",
                             reason_code="title_reset" if normalized is None else "title_set", payload_digest=digest)
            first_text = conn.execute(select(messages.c.text).where(
                messages.c.org_id == context.org_id, messages.c.conversation_id == conversation_id,
                messages.c.author_ref == conversation["created_by"], messages.c.text.is_not(None),
            ).order_by(messages.c.sequence).limit(1)).scalar()
            row = dict(conn.execute(select(conversations).where(
                conversations.c.org_id == context.org_id, conversations.c.conversation_id == conversation_id,
            )).one()._mapping)
        row["first_message_text"] = first_text
        return row

    def post_message(
        self, verified_user_id: str, *, conversation_id: str, text: str, target_agent_id: str | None,
        idempotency_key: str, attachment_refs: list[str] | None = None, mentions: list[str] | None = None,
        follow_up_assignment_id: str | None = None,
    ) -> Enqueued:
        """Tin nhắn của người → một request mới (`queued`) cho **mỗi** agent đích (chạy sau request active của chính người
        gửi trong hội thoại, request của requester khác chạy song song — Spec 055 §4, Q9/Q25). Mọi request trỏ cùng một
        message.

        Agent đích (Spec 055 §4, sửa đổi 04/10/2026 — Project Lead: việc chỉ bắt đầu khi @ một agent):
        - `mentions`: ref được @ (`agent:<id>`, `user:<id>`), lưu ở `messages.addressed_to`. Mỗi `agent:<id>` (thứ tự
          nhắc, ở bất kỳ vị trí nào trong chữ) là một agent đích; cần `agent.execute` trên từng agent (403) và agent
          không bị tắt (409).
        - Phòng: agent được nhắc phải thuộc phòng (422 `agent_not_in_room`). Không nhắc agent nào và không hỏi tiếp →
          tin chỉ được lưu và hiện (người nói chuyện với nhau), không request; người gửi chỉ cần là thành viên phòng có
          `conversation.read`. `target_agent_id` chỉ dùng cùng `follow_up_assignment_id`.
        - Hội thoại riêng: `target_agent_id` bắt buộc (422 `target_agent_required`); có agent được nhắc thì các agent đó
          là đích (giao thẳng), không thì `target_agent_id`.

        `follow_up_assignment_id`: hỏi tiếp trong việc đã xong của agent (`_checked_follow_up`) — một request cho đúng
        agent của việc đó (`target_agent_id`, hoặc agent được nhắc đầu tiên), dưới quyền người gửi (requester ∩ agent ∩
        task như mọi request; hỏi tiếp không mở rộng quyền)."""
        from api.errors import ApiError
        from task_services.rooms import is_room

        context = self.viewer(verified_user_id)
        conversation = self._conversation(context.org_id, conversation_id)
        self._require_conversation_member(context, verified_user_id, conversation)
        mentions = self._checked_mentions(context.org_id, conversation, mentions or [])
        mentioned = [ref.removeprefix(AGENT_REF_PREFIX) for ref in mentions if ref.startswith(AGENT_REF_PREFIX)]
        room = is_room(conversation)
        if follow_up_assignment_id:
            agents = [target_agent_id or (mentioned[0] if mentioned else None)]
        elif room:
            agents = mentioned
        else:
            agents = mentioned or [target_agent_id]
        if any(agent is None for agent in agents) or (not room and not target_agent_id):
            raise ApiError(422, "target_agent_required", "Cần chọn agent nhận tin.")
        if room:
            self._check_room_agents(context, conversation, agents)
        # Spec 055 §1/§6: request chạy dưới quyền người gửi (chế độ duyệt pin theo người đó ở queue).
        for agent_id in agents:
            self.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, agent_id)
            self.reject_disabled_agent(context.org_id, agent_id)
        if agents:
            self.usage_gate.check(context.org_id, agents)
        if follow_up_assignment_id:
            self._checked_follow_up(context, verified_user_id, conversation, follow_up_assignment_id, agents[0])
        # Spec 026: file đính kèm phải thuộc chính hội thoại này và chưa xóa (kiểm sau quyền).
        from task_services.files import FileServices
        attachments = FileServices(self).validate_attachments(context.org_id, conversation_id, attachment_refs or [])
        correlation_id = uuid.uuid4().hex
        digest = proposal_content_digest(
            action="conversation.message.post", recipient_ref=conversation_id,
            canonical_payload=message_payload(text, agents, attachments, mentions, follow_up_assignment_id),
        )
        # Tin tạo request ghi vào hội thoại thay người gửi (`conversation.write`); tin chỉ lưu trong phòng chỉ cần quyền
        # đọc phòng như khi xem (`conversation.read`). Cả hai đều audit kèm digest của tin.
        action = Action.CONVERSATION_WRITE if agents else Action.CONVERSATION_READ
        self.authorize(context, action, ResourceType.CONVERSATION,
                       self._conversation_owner(verified_user_id, conversation), payload_digest=digest)
        try:
            result = self.queue.enqueue(
                org_id=context.org_id,
                conversation_id=conversation["conversation_id"],
                requester_id=verified_user_id,
                idempotency_key=idempotency_key,
                payload_digest=digest,
                text_body=text,
                target_agent_ids=agents,
                correlation_id=correlation_id,
                attachment_refs=attachments,
                addressed_to=mentions,
                follow_up_assignment_id=follow_up_assignment_id or None,
            )
        except IdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với payload khác") from exc
        except ConversationNotFound as exc:  # bị xóa giữa lúc kiểm quyền và lúc vào hàng chờ
            raise NotFound(conversation["conversation_id"]) from exc
        self._notify_room_mentions(context.org_id, conversation, result.message_id, verified_user_id)
        return Enqueued(result.request_ids, result.message_id, result.conversation_id, correlation_id)

    def _checked_follow_up(self, context: ExecutionContext, verified_user_id: str, conversation: dict[str, Any],
                           assignment_id: str, target_agent_id: str) -> None:
        """Hỏi tiếp trong việc đã xong của agent (thread của web): việc phải thuộc hội thoại này (404
        `follow_up_not_found`, che việc của hội thoại khác), giao cho agent (không phải người) và đúng agent đích của tin
        (422 `follow_up_agent_mismatch`), đã xong — kết quả đã giao (`completed`) hoặc run con đã kết thúc
        (succeeded/failed/cancelled; 409 `follow_up_not_finished`), và người gửi đọc được việc như khung việc: thành viên +
        `conversation.read` (audit), kết quả "xem riêng" của người khác thì không (403 `follow_up_not_readable`)."""
        from api.errors import ApiError
        from persistence.message_kinds import final_message_id

        owner = runs.alias("owner")
        child = runs.alias("child")
        with self._engine.connect() as conn:
            work = conn.execute(
                select(assignments.c.assignee_kind, assignments.c.target_agent_id, assignments.c.status,
                       assignments.c.child_run_id, owner.c.conversation_id, child.c.status.label("child_status"))
                .select_from(assignments
                             .join(owner, (owner.c.org_id == assignments.c.org_id)
                                   & (owner.c.run_id == assignments.c.parent_run_id))
                             .outerjoin(child, (child.c.org_id == assignments.c.org_id)
                                        & (child.c.run_id == assignments.c.child_run_id)))
                .where(assignments.c.org_id == context.org_id, assignments.c.assignment_id == assignment_id)
            ).one_or_none()
            final = None
            if work is not None and work.child_run_id:
                final = conn.execute(
                    select(messages.c.visibility, turn_requests.c.requester_id)
                    .select_from(messages.outerjoin(turn_requests, (turn_requests.c.org_id == messages.c.org_id)
                                                    & (turn_requests.c.request_id == messages.c.request_id)))
                    .where(messages.c.org_id == context.org_id,
                           messages.c.message_id == final_message_id(work.child_run_id))).one_or_none()
        if work is None or work.conversation_id != conversation["conversation_id"]:
            raise ApiError(404, "follow_up_not_found", "Việc này không thuộc hội thoại.")
        if work.assignee_kind != "agent" or work.target_agent_id != target_agent_id:
            raise ApiError(422, "follow_up_agent_mismatch", "Chỉ hỏi tiếp được đúng agent đã làm việc này.")
        if work.status != "completed" and work.child_status not in {"succeeded", "failed", "cancelled"}:
            raise ApiError(409, "follow_up_not_finished", "Việc này chưa xong; dùng Điều hướng khi agent đang làm.")
        self._read_conversation(context, verified_user_id, conversation["conversation_id"])
        if final is not None and final.visibility == "private" and final.requester_id != verified_user_id:
            raise ApiError(403, "follow_up_not_readable", "Kết quả của việc này đang ở chế độ xem riêng.")

    def _checked_mentions(self, org_id: str, conversation: dict[str, Any], mentions: list[str]) -> list[str]:
        """Ref được @ hợp lệ (bỏ trùng, giữ thứ tự): agent của hội thoại hoặc thành viên hội thoại (phòng: người giữ role
        của phòng, Spec 055 §6). Sai dạng/không thuộc hội thoại → 422 `invalid_mention`; agent không thuộc phòng → 422
        `agent_not_in_room`. Nhắc nhiều agent hợp lệ (sửa đổi 04/10/2026: mỗi agent một request)."""
        from api.errors import ApiError
        from task_services.rooms import is_room

        refs = list(dict.fromkeys(ref.strip() for ref in mentions if ref and ref.strip()))
        agents = [ref for ref in refs if ref.startswith(AGENT_REF_PREFIX)]
        allowed_agents = self.conversation_agents(org_id, conversation) if agents else set()
        users = [ref for ref in refs if ref.startswith(USER_REF_PREFIX)]
        members = self.conversation_member_ids(org_id, conversation) if users else set()
        for ref in refs:
            if ref.startswith(AGENT_REF_PREFIX) and ref.removeprefix(AGENT_REF_PREFIX) in allowed_agents:
                continue
            if ref.startswith(USER_REF_PREFIX) and ref.removeprefix(USER_REF_PREFIX) in members:
                continue
            if ref.startswith(AGENT_REF_PREFIX) and len(ref) > len(AGENT_REF_PREFIX) and is_room(conversation):
                raise ApiError(422, "agent_not_in_room", "Agent này không thuộc phòng.")
            raise ApiError(422, "invalid_mention", "Chỉ nhắc được agent hoặc thành viên của hội thoại này.")
        return refs

    def conversation_agents(self, org_id: str, conversation: dict[str, Any]) -> set[str]:
        """Agent của hội thoại (Spec 055 §4): agent chính và các agent nó giao việc được (`delegates` trong Template
        hiện hành). Phòng (§1): `agents` của phòng theo Template hiện hành."""
        from task_services.rooms import current_room, is_room
        from template.repository import current_pin, load_template

        lead = conversation["target_agent_id"]
        agents = {lead}
        with self._engine.connect() as conn:
            if is_room(conversation):
                _, room = current_room(conn, org_id, conversation["room_id"])
                return set(room.agents) if room is not None else agents
            pin = current_pin(conn, org_id)
            if pin is None:
                return agents
            template = load_template(conn, org_id, pin.version)
        member = next((agent for agent in template.agents if agent.member_id == lead), None)
        if member is not None:
            agents.update(member.delegates)
        return agents
    def _check_room_agents(self, context: ExecutionContext, conversation: dict[str, Any], agent_ids: list[str]) -> None:
        """Agent đích của tin trong phòng: phải là agent của phòng theo Template hiện hành (khác → 422
        `agent_not_in_room`). Không còn mặc định về lead khi không nhắc agent (sửa đổi 04/10/2026 của Spec 055 Q7)."""
        from api.errors import ApiError
        from task_services.rooms import current_room

        with self._engine.connect() as conn:
            _, room = current_room(conn, context.org_id, conversation["room_id"])
        if room is None:
            raise NotFound(conversation["conversation_id"])  # phòng đã bị bỏ khỏi Template
        if any(agent_id not in room.agents for agent_id in agent_ids):
            raise ApiError(422, "agent_not_in_room", "Agent này không thuộc phòng.")

    def _notify_room_mentions(self, org_id: str, conversation: dict[str, Any], message_id: str, author_id: str) -> None:
        """Spec 055 §6: người được @ trong tin của phòng (`messages.addressed_to`, `user:<id>`, do composer ghi) nhận thông
        báo. Hội thoại riêng hoặc tin không nhắc ai → không làm gì."""
        from task_services.rooms import is_room, notify_mentions

        if not is_room(conversation):
            return
        with self._engine.begin() as conn:
            addressed = conn.execute(select(messages.c.addressed_to).where(
                messages.c.org_id == org_id, messages.c.message_id == message_id)).scalar_one_or_none()
            if addressed:
                notify_mentions(conn, org_id=org_id, conversation_id=conversation["conversation_id"],
                                message_id=message_id, author_id=author_id, addressed_to=list(addressed))

    def conversation_member_ids(self, org_id: str, conversation: dict[str, Any]) -> set[str]:
        """Người nhắc được bằng `@` (Spec 055 §4/§6): hội thoại riêng → người tạo; phòng → người đang giữ role của phòng."""
        from task_services.rooms import is_room, room_member_ids

        if not is_room(conversation):
            return {conversation["created_by"]}
        with self._engine.connect() as conn:
            return set(room_member_ids(conn, org_id, conversation["room_id"]))

    @property
    def usage_gate(self):
        """Cổng hạn mức chi tiêu tháng (Spec 122 §4): request mới khi tenant đã dùng hết hạn mức → 402
        `usage_cap_reached`, kiểm sau quyền."""
        if self._usage_gate is None:
            from task_services.usage import UsageAlerts, UsageGate
            self._usage_gate = UsageGate(self._engine, notify=UsageAlerts(self))
        return self._usage_gate

    def reject_disabled_agent(self, org_id: str, agent_id: str) -> None:
        """Request mới tới agent bị tắt → 409 `agent_disabled` (Spec 014 §3); kiểm sau quyền."""
        from api.errors import ApiError
        from template.repository import disabled_agent_ids
        with self._engine.connect() as conn:
            disabled = agent_id in disabled_agent_ids(conn, org_id)
        if disabled:
            raise ApiError(409, "agent_disabled", "Agent đang bị tắt; không nhận yêu cầu mới.")

    def is_conversation_member(self, org_id: str, conversation_id: str, verified_user_id: str, *,
                               context: ExecutionContext | None = None) -> bool:
        """Cùng điều kiện membership mà REST dùng; conversation không tồn tại → False. `context`: viewer vừa resolve trong
        cùng lượt (lô event của stream), dùng lại thay vì resolve lần nữa."""
        try:
            context = context if context is not None else self.viewer(verified_user_id)
            if context.org_id != org_id:
                return False
            self._read_conversation(context, verified_user_id, conversation_id, audit_membership=False)
        except (NotFound, Denied):
            return False
        return True

    def history_for_request(self, verified_user_id: str, *, request_id: str,
                            budget: Any = None) -> list[dict[str, Any]]:
        """Lượt trước của cùng agent; loại message của request đang queued/phía sau.

        History là dữ liệu tham khảo, không phải quyền/instructions. Budget cấu hình riêng,
        không thay summary/compaction. Không truyền history này sang child run.

        Spec 037: message của trao đổi giữa agent (`thread_id` khác NULL, ví dụ kết quả cuối của run con) KHÔNG BAO GIỜ
        vào history; agent gốc chỉ nhận kết quả con qua kênh kết quả con (`ChildResult`) trong run đã giao việc.

        Spec 050 §8: trần ký tự tính mọi thứ gửi model của message (text + handle nguồn + dòng chú giải lần đầu do message
        đưa vào). Message không vừa phần trần còn lại được thay bằng một dòng ghi chú (không cắt giữa nội dung) và vòng
        lặp tiếp tục với message cũ hơn.

        Spec 055 §7: `budget` (`HistoryBudget`, worker bật tóm tắt hội thoại) → `_budgeted_history`: bản tóm tắt + các lượt
        sau nó, không trần message/ký tự (không cắt lượt cũ); None → trần cũ như trên.
        """
        from domain.message_report import text_with_report
        from harness.runtime.messages import platform_message
        from harness.runtime.source_handles import history_message_cost
        from persistence.message_kinds import PROGRESS_MESSAGE_PATTERN
        from persistence.source_handles import conversation_handles

        context = self.viewer(verified_user_id)
        request = self._row(turn_requests, turn_requests.c.request_id == request_id, org_id=context.org_id)
        self._read_conversation(context, verified_user_id, request["conversation_id"])
        # Hỏi tiếp trong việc đã xong: trao đổi của việc đó đứng trước các lượt trước của agent.
        follow_up = self._follow_up_history(context, verified_user_id, request)
        # Spec 085: lượt do kết quả việc đã giao mở — khối kết quả đứng cuối history, sát objective.
        task_result = self._task_result_history(context, request)
        if budget is not None:
            return follow_up + self._budgeted_history(context, verified_user_id, request) + task_result
        max_messages = positive_number("CAI_CONTEXT_HISTORY_MESSAGES", integer=True, default=40)
        budget = positive_number("CAI_CONTEXT_HISTORY_CHARS", integer=True, default=40000)
        # Reply có run_id nhưng không request_id; lần theo run để xác định đúng lượt. Tin người nhắc nhiều agent (sửa đổi
        # 04/10/2026 của Spec 055 §4) là tin mở đầu của nhiều request (`turn_requests.message_id`) nên vào history của
        # từng agent đó đúng một lần.
        prior_request = func.coalesce(messages.c.request_id, runs.c.request_id)
        statement = select(messages).select_from(
            messages.outerjoin(runs, messages.c.run_id == runs.c.run_id)
            .join(turn_requests, or_(prior_request == turn_requests.c.request_id,
                                     turn_requests.c.message_id == messages.c.message_id))
        ).where(
            messages.c.org_id == context.org_id,
            messages.c.conversation_id == request["conversation_id"],
            messages.c.thread_id.is_(None),
            # Spec 054 §3c: câu tiến độ chỉ để người dùng theo dõi, không bao giờ vào history của model.
            ~messages.c.message_id.like(PROGRESS_MESSAGE_PATTERN),
            turn_requests.c.status == "finished",
            turn_requests.c.enqueue_sequence < request["enqueue_sequence"],
            turn_requests.c.target_agent_id == request["target_agent_id"],
            # Spec 055 §6 (Q10.5): phòng lấy lượt trước của mọi requester (nguồn kiểm lại theo requester hiện tại bên
            # dưới), trừ tin "xem riêng" của người khác.
            or_(messages.c.visibility == "room", turn_requests.c.requester_id == request["requester_id"]),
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
            # như trước (report nối dòng), để lượt sau không mất số liệu và hạn chế đã nêu. Spec 086: câu hỏi trắc
            # nghiệm kèm phương án đánh số.
            text = text_with_report(render_choices_text(row.text, row.choices) if row.choices else row.text,
                                    row.report)
            if not text:
                continue
            # SourceRef thuần (bỏ nút báo cáo của agent con và field hiển thị — sửa đổi Spec 050, 04/10/2026).
            refs = evidence_refs(row.source_refs)
            # Không mang nội dung dựa trên nguồn đã bị thu hồi vào model.
            try:
                for source in refs:
                    self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source["source_id"])
            except Denied:
                continue
            seen = set(introduced)
            cost = history_message_cost(text, refs, handles, seen)
            if cost > budget:
                # Giữ nguyên quy tắc không cắt giữa một chỉ dẫn/câu trả lời: bỏ cả message, ghi chú để model biết có
                # khoảng trống, rồi xét tiếp message cũ hơn.
                note = platform_message("history.over_budget", author=row.author_ref, chars=str(cost))
                selected.append({"author_ref": row.author_ref, "text": note, "source_refs": []})
                budget = max(budget - len(note), 0)
                continue
            introduced = seen
            selected.append({"author_ref": row.author_ref, "text": text, "source_refs": refs})
            budget -= cost
        return follow_up + list(reversed(selected)) + task_result

    def _task_result_history(self, context: ExecutionContext, request: dict[str, Any]) -> list[dict[str, Any]]:
        """Spec 085: request do kết quả của người nhận cho task effect mở (`result_task_id`) → một mục history của
        `system:<org>` mang việc đã giao (payload effect đã duyệt), agent đã đề xuất, người nhận và kết quả, ghi rõ là dữ
        liệu do người gửi, không phải chỉ dẫn. Request thường → []."""
        task_id = request.get("result_task_id")
        if not task_id:
            return []
        import json

        from persistence.effect import EFFECT_PAYLOAD_KEY
        from persistence.human_tasks import human_result_of
        from task_services.rooms import system_principal_id

        with self._engine.connect() as conn:
            row = conn.execute(
                select(tasks.c.task_id, tasks.c.assignee_ref, tasks.c.result_payload,
                       runs.c.agent_id.label("proposed_by"), principals.c.display_name)
                .select_from(tasks.outerjoin(runs, (runs.c.org_id == tasks.c.org_id)
                                             & (runs.c.run_id == tasks.c.source_run_id))
                             .outerjoin(principals, (principals.c.org_id == tasks.c.org_id)
                                        & (principals.c.principal_id == tasks.c.assignee_ref)))
                .where(tasks.c.org_id == context.org_id, tasks.c.task_id == task_id)
            ).one_or_none()
        if row is None:
            return []
        result = human_result_of(row.result_payload) or {}
        data = {
            "task_id": row.task_id,
            "proposed_by": row.proposed_by,
            "assigned": (row.result_payload or {}).get(EFFECT_PAYLOAD_KEY),
            "assignee": {"principal_id": row.assignee_ref, "display_name": row.display_name or row.assignee_ref},
            "outcome": result.get("outcome"),
            "summary": result.get("summary"),
            "refs": result.get("refs") or [],
        }
        text_block = platform_message("task_result.context", data=json.dumps(data, ensure_ascii=False))
        return [{"author_ref": system_principal_id(context.org_id), "text": text_block, "source_refs": []}]

    def history_for_child(self, verified_user_id: str, *, conversation_id: str, agent_id: str,
                          assignment_id: str, legacy: bool = False) -> list[dict[str, Any]]:
        """Trí nhớ của run con. Spec 066 §1–2 (sửa Spec 055 Q6/Q19): việc giao mới không tiếp nối việc nào → rỗng (agent
        nhận chỉ có brief + `input_refs`); việc tiếp nối (`continue_task`, assignment có `thread_root_id`) → trao đổi của
        **chuỗi việc tiếp nối đó** (các việc đã xong trong chuỗi, trước việc hiện tại), không có việc khác của agent. Mỗi
        việc trong chuỗi kiểm lại: cùng agent đích, cùng hội thoại, requester gốc = requester hiện tại (phòng).
        `legacy` (run pin snapshot trước Spec 066): hành vi cũ của Spec 055 dưới đây.

        Spec 055 §5 (cũ): trao đổi của các việc **đã xong** trước đó của chính agent này trong hội thoại — không phải
        history của cha, không có việc của agent khác hay cả phòng. `history_for_request` (run gốc) không đổi.

        - Việc = assignment giao cho `agent_id` trong hội thoại, đã `completed`, khác việc hiện tại (`assignment_id`).
        - Tin của việc (`thread_id` = assignment): chỉ tin gửi @agent (`addressed_to`) hoặc do agent viết (giao việc, hỏi/
          trả lời với cha, kết quả). Câu agent hỏi requester / chờ duyệt ở hội thoại chính và câu người trả lời (theo run
          con của việc đó) cũng thuộc việc. Câu tiến độ và mục "Đã tự duyệt" không vào.
        - Như `history_for_request`: dữ liệu tham khảo, kiểm lại quyền nguồn theo requester hiện tại (thiếu thì bỏ tin),
          cùng trần `CAI_CONTEXT_HISTORY_MESSAGES`/`_CHARS` (tin vượt phần trần còn lại thành một dòng ghi chú).
        """
        context = self.viewer(verified_user_id)
        self._read_conversation(context, verified_user_id, conversation_id)
        if not legacy:
            return self._work_history(context, verified_user_id, conversation_id, agent_id,
                                      self._continuation_chain(context, verified_user_id, conversation_id, agent_id,
                                                               assignment_id))
        owner = runs.alias("owner")
        finished = (select(assignments.c.assignment_id, assignments.c.child_run_id)
                    .select_from(assignments.join(owner, (owner.c.org_id == assignments.c.org_id)
                                                  & (owner.c.run_id == assignments.c.parent_run_id)))
                    .where(assignments.c.org_id == context.org_id, assignments.c.assignee_kind == "agent",
                           assignments.c.target_agent_id == agent_id, assignments.c.status == "completed",
                           assignments.c.assignment_id != assignment_id, owner.c.conversation_id == conversation_id))
        with self._engine.connect() as conn:
            done = [(row.assignment_id, row.child_run_id) for row in conn.execute(finished).all()]
        return self._work_history(context, verified_user_id, conversation_id, agent_id, done)

    def _continuation_chain(self, context: ExecutionContext, verified_user_id: str, conversation_id: str,
                            agent_id: str, assignment_id: str) -> list[tuple[str, str | None]]:
        """Spec 066 §2: (assignment_id, child_run_id) của các việc đã xong cùng chuỗi tiếp nối với việc hiện tại (cùng
        `thread_root_id`, hoặc chính việc đầu chuỗi), giao trước nó, cho cùng agent trong cùng hội thoại, requester gốc =
        requester hiện tại. Việc không tiếp nối → []."""
        owner = runs.alias("owner")
        with self._engine.connect() as conn:
            current = conn.execute(select(assignments.c.thread_root_id, assignments.c.created_seq).where(
                assignments.c.org_id == context.org_id,
                assignments.c.assignment_id == assignment_id)).one_or_none()
            if current is None or not current.thread_root_id:
                return []
            root = current.thread_root_id
            rows = conn.execute(
                select(assignments.c.assignment_id, assignments.c.child_run_id)
                .select_from(assignments.join(owner, (owner.c.org_id == assignments.c.org_id)
                                              & (owner.c.run_id == assignments.c.parent_run_id)))
                .where(assignments.c.org_id == context.org_id, assignments.c.assignee_kind == "agent",
                       assignments.c.target_agent_id == agent_id, assignments.c.status == "completed",
                       or_(assignments.c.assignment_id == root, assignments.c.thread_root_id == root),
                       assignments.c.assignment_id != assignment_id,
                       assignments.c.created_seq < current.created_seq,
                       owner.c.conversation_id == conversation_id, owner.c.initiator_id == verified_user_id)
                .order_by(assignments.c.created_seq)).all()
        return [(row.assignment_id, row.child_run_id) for row in rows]

    def _work_history(self, context: ExecutionContext, verified_user_id: str, conversation_id: str, agent_id: str,
                      works: list[tuple[str, str | None]]) -> list[dict[str, Any]]:
        """Tin của các việc `works` (assignment_id, child_run_id) của `agent_id` theo luật trí nhớ của run con (xem
        `history_for_child`), theo thứ tự hội thoại; dùng chung cho hỏi tiếp trong việc đã xong (`_follow_up_history`)."""
        from domain.message_report import text_with_report
        from harness.runtime.messages import platform_message
        from harness.runtime.source_handles import history_message_cost
        from persistence.auto_approvals import is_auto_approval_message
        from persistence.message_kinds import PROGRESS_MESSAGE_PATTERN
        from persistence.source_handles import conversation_handles

        if not works:
            return []
        max_messages = positive_number("CAI_CONTEXT_HISTORY_MESSAGES", integer=True, default=40)
        budget = positive_number("CAI_CONTEXT_HISTORY_CHARS", integer=True, default=40000)
        with self._engine.connect() as conn:
            own = or_(messages.c.author_ref == agent_id, messages.c.addressed_to.contains([f"agent:{agent_id}"]))
            child_runs = [child_run_id for _, child_run_id in works if child_run_id]
            rows = conn.execute(select(messages).where(
                messages.c.org_id == context.org_id,
                messages.c.conversation_id == conversation_id,
                or_(messages.c.thread_id.in_([assignment_id for assignment_id, _ in works]) & own,
                    messages.c.thread_id.is_(None) & messages.c.run_id.in_(child_runs)),
                ~messages.c.message_id.like(PROGRESS_MESSAGE_PATTERN),
                # Spec 055 §6 (Q10.4): tin "xem riêng" chỉ vào trí nhớ khi requester hiện tại là người hỏi của lượt đó.
                or_(messages.c.visibility == "room", messages.c.request_id.in_(
                    select(turn_requests.c.request_id).where(turn_requests.c.org_id == context.org_id,
                                                             turn_requests.c.requester_id == verified_user_id))),
            ).order_by(messages.c.sequence.desc()).limit(max_messages)).all()
            handles = conversation_handles(conn, context.org_id, conversation_id) if rows else {}
        selected = []
        introduced: set[str] = set()
        for row in rows:
            if is_auto_approval_message(row.message_id, row.run_id):
                continue
            text = text_with_report(render_choices_text(row.text, row.choices) if row.choices else row.text,
                                    row.report)
            if not text:
                continue
            refs = evidence_refs(row.source_refs)  # SourceRef thuần (sửa đổi Spec 050, 04/10/2026)
            try:
                for source in refs:
                    self.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source["source_id"])
            except Denied:
                continue
            seen = set(introduced)
            cost = history_message_cost(text, refs, handles, seen)
            if cost > budget:
                note = platform_message("history.over_budget", author=row.author_ref, chars=str(cost))
                selected.append({"author_ref": row.author_ref, "text": note, "source_refs": []})
                budget = max(budget - len(note), 0)
                continue
            introduced = seen
            selected.append({"author_ref": row.author_ref, "text": text, "source_refs": refs})
            budget -= cost
        return list(reversed(selected))

    def _follow_up_history(self, context: ExecutionContext, verified_user_id: str,
                           request: dict[str, Any]) -> list[dict[str, Any]]:
        """Hỏi tiếp trong việc đã xong của agent: history của run gốc mở đầu bằng trao đổi của việc đó (brief + kết quả,
        hỏi/đáp; luật như trí nhớ của run con: tin của agent, kiểm quyền nguồn theo requester hiện tại, bỏ tin "xem riêng"
        của người khác). Dữ liệu tham khảo, không phải quyền/chỉ dẫn; request không hỏi tiếp → []."""
        assignment_id = request.get("follow_up_assignment_id")
        if not assignment_id:
            return []
        from persistence.message_kinds import delegation_message_id

        with self._engine.connect() as conn:
            work = conn.execute(select(assignments.c.child_run_id, assignments.c.parent_run_id,
                                       assignments.c.objective, runs.c.agent_id.label("parent_agent_id"))
                                .select_from(assignments.join(runs, (runs.c.org_id == assignments.c.org_id)
                                                              & (runs.c.run_id == assignments.c.parent_run_id)))
                                .where(assignments.c.org_id == context.org_id,
                                       assignments.c.assignment_id == assignment_id)).one_or_none()
            if work is None:
                return []
            brief = conn.execute(select(messages.c.message_id).where(
                messages.c.org_id == context.org_id,
                messages.c.message_id == delegation_message_id(work.parent_run_id, assignment_id))).first()
        items = self._work_history(context, verified_user_id, request["conversation_id"], request["target_agent_id"],
                                   [(assignment_id, work.child_run_id)])
        if brief is None:  # việc giao trước Spec 055 (chưa có tin giao việc): brief lấy từ assignment
            items.insert(0, {"author_ref": work.parent_agent_id, "text": work.objective, "source_refs": []})
        return items

    def _budgeted_history(self, context: ExecutionContext, verified_user_id: str,
                          request: dict[str, Any]) -> list[dict[str, Any]]:
        """Spec 055 §7 (slice 5): history khi bật tóm tắt hội thoại — bản tóm tắt mới nhất (dòng đã lọc theo quyền của
        requester hiện tại) + mọi message của các lượt sau nó, theo thứ tự hội thoại. Không trần message/ký tự: worker đã
        quyết định gửi (≤ ngưỡng cứng, hoặc tóm tắt lỗi mà vẫn vừa trần input của model) trước khi gọi. Message có nguồn
        requester không còn đọc được bị bỏ như đường cũ; tin "xem riêng" của người khác không vào (slice 4)."""
        from persistence.conversation_summaries import history_turns, latest_summary, private_message_ids
        from task_services.history_compaction import (
            readable_for, summary_history_items, uncovered_turns, visible_lines,
        )

        org, conversation, agent = context.org_id, request["conversation_id"], request["target_agent_id"]
        with self._engine.connect() as conn:
            turns = history_turns(conn, org, conversation, agent, before_enqueue_sequence=request["enqueue_sequence"],
                                  requester_id=verified_user_id)
            summary = latest_summary(conn, org, conversation, agent)
            private = private_message_ids(conn, org, {message_id for line in (summary.lines if summary else ())
                                                      for message_id in line.get("message_ids") or []})
        readable = readable_for(self, context)
        selected = summary_history_items(visible_lines(summary.lines, readable=readable, requester_id=verified_user_id,
                                                       private_ids=private)) if summary is not None else []
        items = sorted((item for turn in uncovered_turns(turns, summary) for item in turn.items),
                       key=lambda item: item.sequence)
        for item in items:
            if all(readable(str(source.get("source_id", ""))) for source in item.source_refs):
                selected.append({"author_ref": item.author_ref, "text": item.text,
                                 "source_refs": list(item.source_refs)})
        return selected

    def list_requests(self, verified_user_id: str, *, conversation_id: str) -> list[dict[str, Any]]:
        context = self.viewer(verified_user_id)
        conversation = self._conversation(context.org_id, conversation_id)
        # Phòng (Spec 055 §6): thành viên thấy request của mọi người trong phòng (requester của từng request cho chip "cho
        # <Người>"); chi tiết hàng chờ của request người khác vẫn theo `request.read` (`_queue_view`).
        self._require_conversation_member(context, verified_user_id, conversation)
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
            # Spec 055 §7: request active chưa có run trong khi job tóm tắt của agent đích đang chạy = lượt chờ tóm tắt.
            from persistence.conversation_summaries import summarizing_pairs
            summarizing = summarizing_pairs(conn, context.org_id, conversation_id)
            for item in items:
                item["summarizing"] = (item["status"] == "active" and item["run_id"] is None
                                       and item["target_agent_id"] in summarizing)
            # Spec 055 §4 (Q9/Q25): hàng chờ theo requester — request queued chờ request active của chính requester đó;
            # vị trí đếm trong hàng của requester đó. Spec 062 §4: requester có nhiều request active (tới trần) → hàng
            # chờ nói theo request active cũ nhất.
            active: dict[str, Any] = {}
            for row in rows:
                if row.status == "active":
                    active.setdefault(row.requester_id, row)
            views: dict[str, dict[str, Any]] = {}
            positions: dict[str, int] = {}
            for item in items:
                if item["status"] != "queued":
                    continue
                requester = item["requester_id"]
                if requester not in views:
                    views[requester] = self._queue_view(conn, context, verified_user_id, active.get(requester))
                positions[requester] = positions.get(requester, 0) + 1
                item["queue"] = {**views[requester], "position": positions[requester]}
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

    def guide_run(self, verified_user_id: str, *, run_id: str, text: str, expected_version: int, idempotency_key: str,
                  source_message_id: str | None = None) -> dict[str, Any]:
        """Điều hướng riêng một run đang chạy (Spec 055 §4, Q3/Q21): chỉ dẫn thành tin `msg:<run>:guidance:<n>` và vào
        context của run ở lượt model kế tiếp; run khác trong cây không nhận.

        Chỉ requester của request chứa run (membership `request_not_owner`, có audit), rồi `request.reply` trên requester
        bind (run, version, chỉ dẫn, tin gốc). `source_message_id` ("Áp dụng" tin của người khác, Q10.3): tin gốc trong
        cùng hội thoại. Request không `active`/version khác/run đã kết thúc → 409. Idempotent theo Idempotency-Key."""
        from api.errors import ApiError
        from persistence.run_steering import (
            GuidanceIdempotencyConflict, RunMissing, RunNotActive, SourceMessageMissing, record_guidance,
        )

        context = self.viewer(verified_user_id)
        target = self._run_target(context.org_id, run_id)
        requester = target.request.requester_id if target.request is not None else target.root.initiator_id
        self._require_member(context, requester == verified_user_id, "request_not_owner",
                             resource_type="run", resource_id=run_id)
        guidance = (text or "").strip()
        if not guidance:
            raise ApiError(422, "empty_guidance", "Chỉ dẫn không được để trống.")
        digest = proposal_content_digest(action="run.guidance", recipient_ref=run_id, canonical_payload={
            "expected_version": expected_version, "text": guidance, "source_message_id": source_message_id})
        self.authorize(context, Action.REQUEST_REPLY, ResourceType.REQUEST, requester, payload_digest=digest)
        try:
            message_id = record_guidance(
                self._engine, org_id=context.org_id, run_id=run_id, actor_id=verified_user_id, guidance=guidance,
                expected_version=expected_version, source_message_id=source_message_id,
                idempotency_key=idempotency_key, payload_digest=digest)
        except (RunMissing, SourceMessageMissing) as exc:
            raise NotFound(str(exc)) from exc
        except (RunNotActive, GuidanceIdempotencyConflict) as exc:
            raise Conflict(str(exc)) from exc
        return {"run_id": run_id, "message_id": message_id, "correlation_id": uuid.uuid4().hex}

    def stop_run(self, verified_user_id: str, *, run_id: str) -> dict[str, Any]:
        """Dừng riêng một run (Spec 055 §4, Q18): run con dừng ở điểm an toàn kế tiếp (đang chờ người/provider/tạm dừng
        thì worker đóng), kết thúc với kết quả một phần `stopped_by_user`; run cha nhận như kết quả con và làm tiếp. Run
        gốc: cây đang chờ người → như hủy request đang chờ (Spec 030 B1); đang chạy → cả cây dừng ở điểm an toàn.

        Chỉ requester (membership `request_not_owner`, có audit), rồi `request.cancel` trên requester bind run. Request
        không `active` hoặc run đã kết thúc → 409. Đã có cờ Dừng → trả như cũ."""
        from persistence.request_waits import RequestNotWaiting, blocking_state, cancel_waiting_request
        from persistence.run_steering import RunMissing, RunNotActive, request_stop

        context = self.viewer(verified_user_id)
        target = self._run_target(context.org_id, run_id)
        requester = target.request.requester_id if target.request is not None else target.root.initiator_id
        self._require_member(context, requester == verified_user_id, "request_not_owner",
                             resource_type="run", resource_id=run_id)
        digest = proposal_content_digest(action="run.stop", recipient_ref=run_id, canonical_payload={"run_id": run_id})
        self.authorize(context, Action.REQUEST_CANCEL, ResourceType.REQUEST, requester, payload_digest=digest)
        request = target.request
        if request is None or request.status != "active":
            raise Conflict("request của run không còn active")
        if target.run.parent_run_id is None:
            with self._engine.connect() as conn:
                waiting = blocking_state(conn, request).status in {"waiting_human", "waiting_provider"}
            if waiting:
                try:
                    cancel_waiting_request(self._engine, org_id=context.org_id, request_id=request.request_id,
                                           expected_version=request.version, actor_id=verified_user_id)
                    return self.get_run(verified_user_id, run_id=run_id)
                except RequestNotWaiting:
                    pass  # cây vừa chạy tiếp: dừng ở điểm an toàn như run đang chạy
        try:
            request_stop(self._engine, org_id=context.org_id, run_id=run_id, actor_id=verified_user_id,
                         payload_digest=digest)
        except RunMissing as exc:
            raise NotFound(run_id) from exc
        except RunNotActive as exc:
            raise Conflict(str(exc)) from exc
        return self.get_run(verified_user_id, run_id=run_id)

    def _run_target(self, org_id: str, run_id: str):
        from persistence.run_steering import RunMissing, run_target

        with self._engine.connect() as conn:
            try:
                return run_target(conn, org_id, run_id)
            except RunMissing as exc:
                raise NotFound(run_id) from exc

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
        text: str | None,
        idempotency_key: str,
        judgment: dict[str, Any] | None = None,
        attachment_refs: list[str] | None = None,
        choice_answers: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Ghi human reply cho đúng input wait đang mở; không resume run.

        Resume là việc của worker (Spec 003 §5: lưu reply trước wakeup), giống cách
        `decide` chỉ ghi decision. API không chạy execution.

        `judgment` (Spec 019): phân xử có cấu trúc, chỉ nhận cho wait phân xử tranh luận; kiểm lựa chọn
        theo tranh luận đã lưu (bên hợp lệ; thêm vòng chỉ khi chưa chạm `max_rounds`, không thì 409).

        `attachment_refs` (Spec 026): file của chính hội thoại của run; run được thấy file này từ lượt tiếp theo.

        `choice_answers` (Spec 086): lựa chọn trên thẻ trắc nghiệm thay cho `text`; kiểm theo `runs.output.choices` của
        đúng wait (sai → `InvalidChoiceAnswer`, API 422), rồi server dựng chữ của tin trả lời.
        """
        if (text is None) == (choice_answers is None):
            raise InvalidChoiceAnswer("gửi text hoặc choice_answers (đúng một trong hai)")
        context = self.viewer(verified_user_id)
        run = self._row(runs, runs.c.run_id == run_id, org_id=context.org_id)
        # Người được hỏi là người khởi tạo run; quyền đọc conversation không kéo theo quyền trả lời. Spec 055 §6: câu hỏi
        # `ask_member` còn nhận người được hỏi (`wait_addressee`), khi người đó vẫn là thành viên phòng; requester vẫn trả
        # lời thay được. Câu trả lời của người được hỏi chỉ là input dữ liệu: grant `request.reply` trên chính họ.
        addressee = (run.get("wait_addressee") is not None and run["wait_addressee"] == verified_user_id
                     and run["initiator_id"] != verified_user_id and run["status"] == "waiting_human"
                     and run["wait_reason"] == "input" and (run["wait_id"], run["wait_revision"]) == (wait_id, wait_revision))
        self._require_member(context, run["initiator_id"] == verified_user_id or addressee, "run_not_initiator",
                             resource_type="run", resource_id=run_id)
        if addressee:
            self._read_conversation(context, verified_user_id, run["conversation_id"])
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
            canonical_payload=reply_payload(wait_id, wait_revision, text, judgment, attachments, choice_answers),
        )
        self.authorize(
            context,
            Action.REQUEST_REPLY,
            ResourceType.REQUEST,
            verified_user_id if addressee else run["initiator_id"],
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
        if choice_answers is not None:
            choices = (run.get("output") or {}).get("choices") if run["wait_reason"] == "input" else None
            if not choices:
                raise InvalidChoiceAnswer("câu hỏi này không có phương án để chọn")
            text = answer_text(choices, choice_answers)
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
                choice_answers=choice_answers,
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
        # Spec 059: một lô kiểm quyền cho cả trang (task.read + source.read của mọi task).
        with self.authorization_batch(context):
            return self._list_tasks(context, verified_user_id, cursor=cursor, limit=limit)

    def _list_tasks(self, context: ExecutionContext, verified_user_id: str, *, cursor: str | None,
                    limit: int | None) -> Page:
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
            outcomes = self.authorize_many(context, Action.SOURCE_READ, ResourceType.SOURCE, sorted(source_ids))
            if not all(permitted(outcome) for outcome in outcomes.values()):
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
        if proposal["action"] == TEMPLATE_CHANGE_ACTION:
            # Spec 058 §1: phiếu sửa Template — người gửi hoặc người giữ gate của thao tác (người duyệt là nhóm admin).
            from task_services.template_changes import TemplateChangeServices

            TemplateChangeServices(self).authorize_view(context, verified_user_id, proposal, run["initiator_id"])
            proposal["effect_ref"] = proposal["tool_effect"] = proposal["task_effect"] = None
            return proposal
        # Spec 055 §6 (Q10.6): thành viên phòng đọc được phiếu của phòng (để thấy "Chờ <tên> duyệt"); chỉ người duyệt thao
        # tác (`decide`). Tầng grant là `conversation.read` của phòng (đã kiểm, có audit), nguồn vẫn kiểm theo người xem.
        room_reader = (verified_user_id not in {proposal["approver_ref"], run["initiator_id"]}
                       and self._room_reader(context, verified_user_id, run))
        if not room_reader:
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
        proposal["tool_effect"] = self._tool_effect(proposal["run_id"], proposal["action"], payload)
        if proposal["tool_effect"] is not None:
            proposal["tool_effect"]["preview"] = tool_write_preview(proposal.get("preview"))
        proposal["task_effect"] = self._task_effect(proposal["run_id"], proposal["action"])
        if proposal["tool_effect"] is not None or proposal["task_effect"] is not None:
            # Spec 167 §5–§6: "Luôn cho phép", trường sửa được (người duyệt của phiếu đang chờ), bản đã sửa đã duyệt.
            from task_services.approval_rules import ApprovalRuleServices

            proposal.update(ApprovalRuleServices(self).card_extras(context.org_id, verified_user_id, proposal, run))
        return proposal

    def _room_reader(self, context: ExecutionContext, verified_user_id: str, run: dict[str, Any]) -> bool:
        """Run thuộc hội thoại phòng và viewer đọc được phòng đó (thành viên + `conversation.read`). Hội thoại riêng → False
        (giữ luật cũ). Không phải thành viên phòng → False, để caller trả `approval_not_member` như trước."""
        if not run.get("conversation_id"):
            return False
        conversation = self._conversation(context.org_id, run["conversation_id"])
        if conversation.get("kind") != "room":
            return False
        try:
            self._read_conversation(context, verified_user_id, run["conversation_id"])
        except (NotFound, Denied):
            return False
        return True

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

    def _tool_effect(self, run_id: str, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Effect `kind: tool` (Spec 022): connector, tool, tier theo Template version run đã pin để người duyệt
        thấy đúng tool sẽ được gọi (không URL, không credential). None với effect khác.

        Spec 057 §5: effect mời người (`attendee_field`) có thêm `meeting` — người được mời theo tên (email → người
        trong org, `null` khi email không thuộc ai), múi giờ hiển thị của org, có tạo link Meet không."""
        from harness.runtime.effects import attendee_emails
        from persistence.google_identities import invitees
        from runtime_config import ConfigurationError, meeting_settings
        from template.effects import pinned_effect, tool_of

        with self._engine.connect() as conn:
            pinned = pinned_effect(conn, run_id, action)
            if pinned is None or pinned[1].kind != "tool":
                return None
            known = invitees(conn, pinned[0].org_id) if pinned[1].attendee_field else {}
        template, definition = pinned
        tool = tool_of(template, definition)
        if tool is None:
            return None
        params, manifest = tool
        view = {"tool_id": definition.tool, "connector": "mcp", "connector_id": params.directory_id,
                "remote_tool": params.remote_tool, "risk_tier": params.risk_tier,
                "input_schema": manifest.input_schema}
        if definition.attendee_field:
            fields = (payload or {}).get("fields") or {}
            try:
                timezone = meeting_settings().timezone
            except ConfigurationError:
                timezone = None
            view["meeting"] = {
                "timezone": timezone,
                "add_meet_link": fields.get("add_meet_link") is not False,
                "invitees": [{"email": email, "principal_id": known[email].principal_id if email in known else None,
                              "display_name": known[email].display_name if email in known else None}
                             for email in attendee_emails(fields.get(definition.attendee_field)) or []],
            }
        return view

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
        edits: dict[str, str] | None = None,
        always_allow: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """`plan` (Spec 042): kế hoạch người duyệt sửa rồi duyệt — chỉ với `approve` của phiếu `plan.approval`; kiểm sau
        khi xác nhận đúng người duyệt, lưu cùng decision (append-only) và audit `plan.edited`.

        Spec 167: `edits` (§6) — bản nháp đã sửa của phiếu effect, kiểm lại như lúc đề xuất rồi lưu cùng decision (audit
        `approval.edited`); `always_allow` (§5) — kiểm điều kiện trước khi ghi decision, tạo quy tắc sau khi ghi."""
        context = self.viewer(verified_user_id)
        proposal = self.approvals.get_proposal(context.org_id, proposal_id, proposal_revision)
        if proposal is None:
            raise NotFound(proposal_id)
        if proposal.action == TEMPLATE_CHANGE_ACTION:
            # Spec 058 §1: người duyệt là người giữ quyền ghi của thao tác (admin), không phải một approver_ref; cùng
            # route, cùng decision append-only như mọi phiếu.
            from task_services.template_changes import TemplateChangeServices

            TemplateChangeServices(self).authorize_decision(context, verified_user_id, proposal, plan)
        else:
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
        offer = None
        if edits is not None or always_allow is not None:
            from api.errors import ApiError
            from task_services.approval_rules import ApprovalRuleServices

            rules = ApprovalRuleServices(self)
            if proposal.action == TEMPLATE_CHANGE_ACTION:
                raise ApiError(422, "approval_not_editable", "Phiếu này không sửa được.")
            stored = self._latest_proposal(context.org_id, proposal_id, proposal_revision)
            if edits is not None:
                edit = rules.prepare_edit(context.org_id, stored, edits)
            if always_allow is not None:
                offer = rules.check_offer(context.org_id, verified_user_id, stored)
        try:
            updated = self.approvals.append_decision(
                context.org_id, proposal_id, proposal_revision, verified_user_id, choice, expected_version, comment,
                payload=edit,
            )
        except ApprovalConflict as exc:
            raise Conflict(str(exc)) from exc
        if offer is not None:
            rules.remember_from_card(context.org_id, verified_user_id, offer, always_allow.get("text"))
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

    def list_notifications(self, verified_user_id: str, *, unread: bool = False) -> list[dict[str, Any]]:
        context = self.viewer(verified_user_id)
        # Spec 059: một lô kiểm quyền cho cả inbox (notification.read + task/source của notification trỏ tới task).
        with self.authorization_batch(context):
            return self._list_notifications(context, verified_user_id, unread=unread)

    def count_unread_notifications(self, verified_user_id: str) -> int:
        """Spec 096 §2: số chưa đọc khớp danh sách `unread=true` (cùng bước dọn, cùng lọc task không đọc được)."""
        return len(self.list_notifications(verified_user_id, unread=True))

    def _list_notifications(self, context: ExecutionContext, verified_user_id: str, *,
                            unread: bool = False) -> list[dict[str, Any]]:
        # Inbox của chính viewer (recipient resolve từ identity); grant `notification.read` trên
        # resource = viewer (owner rule S2) vẫn phải có, như conversation/request.
        self.authorize(context, Action.NOTIFICATION_READ, ResourceType.NOTIFICATION, verified_user_id)
        statement = select(notifications).where(
            notifications.c.org_id == context.org_id,
            notifications.c.recipient_id == verified_user_id,  # recipient resolve từ identity
        ).order_by(notifications.c.sequence)
        if unread:
            statement = statement.where(notifications.c.read_at.is_(None))
        with self._engine.begin() as conn:
            # Spec 096: thông báo có việc đi kèm mà việc đã đóng thành đã đọc trước khi đọc (dọn lúc đọc).
            close_resolved_notifications(conn, context.org_id, verified_user_id)
            rows = conn.execute(statement).all()
        readable = self._readable_tasks(context, verified_user_id,
                                        {row.target_ref for row in rows if row.kind in TASK_NOTIFICATION_KINDS})
        return [dict(row._mapping) for row in rows
                if row.kind not in TASK_NOTIFICATION_KINDS or row.target_ref in readable]

    def _readable_tasks(self, context: ExecutionContext, verified_user_id: str, task_ids: set[str]) -> set[str]:
        """Task trong `task_ids` viewer đọc được theo đúng chuỗi kiểm của `_read_task` (không có → bỏ, không audit;
        không phải requester/assignee → audit `task_not_member`; rồi `task.read` và `source.read`), một truy vấn cho
        mọi task (Spec 059)."""
        if not task_ids:
            return set()
        with self._engine.connect() as conn:
            rows = conn.execute(self._with_assignee_kind(select(tasks).where(
                tasks.c.org_id == context.org_id, tasks.c.task_id.in_(sorted(task_ids))))).all()
        readable = set()
        for row in rows:
            if verified_user_id not in {row.requester_id, row.assignee_ref}:
                self.audit_membership_denial(context, "task_not_member", resource_type="task", resource_id=row.task_id)
                continue
            if self._task_visible(context, verified_user_id, row):
                readable.add(row.task_id)
        return readable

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

    def mark_all_notifications_read(self, verified_user_id: str) -> int:
        """Spec 096 §2: "Đọc tất cả" một request — đánh dấu đọc đúng các thông báo chưa đọc viewer thấy trong danh sách
        (thông báo task không đọc được vẫn ẩn và giữ nguyên); trả số đã đánh dấu."""
        context = self.viewer(verified_user_id)
        with self.authorization_batch(context):
            ids = [row["notification_id"] for row in self._list_notifications(context, verified_user_id, unread=True)]
        # Effect nhỏ như đánh dấu một thông báo: bind đúng tập thông báo (Spec 005 §3).
        digest = proposal_content_digest(action="notification.mark_read", recipient_ref=verified_user_id,
                                         canonical_payload={"notification_ids": ids})
        self.authorize(context, Action.NOTIFICATION_MARK_READ, ResourceType.NOTIFICATION, verified_user_id,
                       payload_digest=digest)
        if not ids:
            return 0
        with self._engine.begin() as conn:
            return conn.execute(update(notifications).where(
                notifications.c.org_id == context.org_id,
                notifications.c.recipient_id == verified_user_id,
                notifications.c.notification_id.in_(ids),
                notifications.c.read_at.is_(None),
            ).values(read_at=func.now())).rowcount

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
        self._require_conversation_member(context, verified_user_id, conversation, audit=audit_membership)
        self.authorize(
            context, Action.CONVERSATION_READ, ResourceType.CONVERSATION,
            self._conversation_owner(verified_user_id, conversation)
        )
        return conversation

    def _require_conversation_member(self, context: ExecutionContext, verified_user_id: str,
                                     conversation: dict[str, Any], *, audit: bool = True) -> None:
        """Tầng membership của hội thoại. Riêng (`direct`): người tạo, như trước (403 `conversation_not_member`). Phòng
        (Spec 055 §1): người đang giữ một role của phòng theo Template hiện hành; không phải → 404 che sự tồn tại phòng,
        deny vẫn audit (`room_not_member`). Hội thoại đã xóa (migration 0066) → 404 với mọi người, kể cả người tạo."""
        from task_services.rooms import is_room, room_member_ids

        if conversation.get("deleted_at") is not None:
            raise NotFound(conversation["conversation_id"])
        if not is_room(conversation):
            self._require_member(context, conversation["created_by"] == verified_user_id, "conversation_not_member",
                                 resource_type="conversation", resource_id=conversation["conversation_id"],
                                 audit=audit)
            return
        with self._engine.connect() as conn:
            member = verified_user_id in room_member_ids(conn, context.org_id, conversation["room_id"])
        if not member:
            if audit:
                self.audit_membership_denial(context, "room_not_member", resource_type="conversation",
                                             resource_id=conversation["conversation_id"])
            raise NotFound(conversation["conversation_id"])

    @staticmethod
    def _conversation_owner(verified_user_id: str, conversation: dict[str, Any]) -> str:
        """Resource của grant `conversation.read/write` (resource_id = người): hội thoại riêng → người tạo; phòng → chính
        thành viên (owner rule S2), vì phòng không thuộc riêng ai (`created_by` là principal hệ thống)."""
        from task_services.rooms import is_room

        return verified_user_id if is_room(conversation) else conversation["created_by"]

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
