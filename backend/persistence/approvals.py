"""ApprovalStore của governance trên PostgreSQL (Spec 005 §4).

Proposal mỗi revision immutable về nội dung; decision append-only (trigger DB) và
expected_version ngăn hai decision đua nhau trên cùng revision.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import content_digest, proposal_content_digest
from governance.approvals.records import ProposalRecord, ProposalStatus
from persistence.lease_fence import check_in
from persistence.schema import decisions, notifications, proposals, runs
from persistence.notifications import next_notification_sequence
from persistence.audit import append_audit
from persistence.outbox import append_event
from runtime_config import approval_ttl

_STATUS_AFTER = {
    "approve": ProposalStatus.APPROVED,
    "reject": ProposalStatus.REJECTED,
    "revise": ProposalStatus.SUPERSEDED,
}

NOTIFICATION_TITLE_MAX_CHARS = 160
_UNSET: Any = object()


def approval_summary(payload: Any, revision: int) -> str:
    """Dòng thông báo "cần duyệt" (danh sách Việc / hộp thư): tiêu đề phiếu để phân biệt các phiếu, kèm phiên bản khi là
    bản sửa; payload không có tiêu đề thì dùng câu chung như trước."""
    raw = payload.get("title") if isinstance(payload, dict) else getattr(payload, "title", None)
    title = " ".join(raw.split()) if isinstance(raw, str) else ""
    if not title:
        return f"Có yêu cầu cần duyệt — phiên bản {revision}."
    if len(title) > NOTIFICATION_TITLE_MAX_CHARS:
        title = title[:NOTIFICATION_TITLE_MAX_CHARS - 1] + "…"
    return f"Cần duyệt: {title}" + (f" (phiên bản {revision})" if revision > 1 else "")


def decided_summary(summary: str) -> str:
    """Dòng thông báo của yêu cầu đã có quyết định: chuông không còn ghi "Cần duyệt" cho việc đã xử lý (plan UI/UX 14/10)."""
    if summary.startswith("Cần duyệt: "):
        return "Đã quyết định: " + summary[len("Cần duyệt: "):]
    if summary.startswith("Có yêu cầu cần duyệt"):
        return "Yêu cầu duyệt đã có quyết định" + summary[len("Có yêu cầu cần duyệt"):]
    return summary


class ApprovalConflict(Exception):
    """Version lệch hoặc proposal không còn pending (HTTP 409)."""


def _record(row: Any) -> ProposalRecord:
    data = dict(row._mapping)
    return ProposalRecord.model_validate({k: data[k] for k in ProposalRecord.model_fields})


class PgApprovalStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create_proposal(
        self,
        *,
        org_id: str,
        proposal_id: str,
        revision: int,
        run_id: str,
        action: str,
        recipient_ref: str,
        approver_ref: str,
        payload: Any,
        content_digest: str,
        expires_at: datetime,
        recipient_candidates: list[str] | None = None,
        preview: dict[str, Any] | None = None,
        auto_review: dict[str, Any] | None = None,
        notify: bool = True,
        account_mode: str | None = None,
    ) -> ProposalRecord:
        """Ghi revision mới; revision trước còn pending bị superseded trong cùng transaction.

        Spec 054 slice 3: `auto_review` = kết luận của bộ duyệt tự động (ngoài digest); `notify=False` khi bộ duyệt đã duyệt
        thay requester — không có thông báo/event "cần duyệt" (requester không phải làm gì). `account_mode` (Spec 175 §3.5):
        chế độ tài khoản của effect `kind: tool` lúc đề xuất (ngoài digest)."""
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            conn.execute(
                update(proposals)
                .where(
                    proposals.c.org_id == org_id,
                    proposals.c.proposal_id == proposal_id,
                    proposals.c.revision < revision,
                    proposals.c.status == ProposalStatus.PENDING.value,
                )
                .values(status=ProposalStatus.SUPERSEDED.value, version=proposals.c.version + 1)
            )
            row = conn.execute(
                pg_insert(proposals)
                .values(
                    proposal_id=proposal_id,
                    revision=revision,
                    org_id=org_id,
                    run_id=run_id,
                    action=action,
                    recipient_ref=recipient_ref,
                    approver_ref=approver_ref,
                    payload_ref=f"{proposal_id}/r{revision}",
                    payload=payload,
                    content_digest=content_digest,
                    expires_at=expires_at,
                    recipient_candidates=list(recipient_candidates or []),
                    preview=preview,
                    auto_review=auto_review,
                    account_mode=account_mode,
                )
                .on_conflict_do_nothing(index_elements=["proposal_id", "revision"])
                .returning(proposals)
            ).one_or_none()
            if row is None:  # revision đã ghi: idempotent nếu cùng nội dung, khác nội dung là conflict
                row = conn.execute(
                    select(proposals).where(proposals.c.proposal_id == proposal_id, proposals.c.revision == revision)
                ).one()
                if row.content_digest != content_digest or row.org_id != org_id:
                    raise ApprovalConflict(f"{proposal_id} r{revision} đã có nội dung khác")
            elif notify:
                # Chỉ tạo một notification cho mỗi revision mới, cùng transaction với proposal.
                notification_id = f"ntf_{uuid.uuid4().hex}"
                sequence = next_notification_sequence(conn, org_id, approver_ref)
                # Spec 168 §6: agent của run đề xuất (công tắc thông báo theo agent).
                agent_id = conn.execute(select(runs.c.agent_id).where(
                    runs.c.org_id == org_id, runs.c.run_id == run_id)).scalar_one_or_none()
                conn.execute(insert(notifications).values(
                    notification_id=notification_id, org_id=org_id, recipient_id=approver_ref,
                    sequence=sequence, kind="approval.requested", target_ref=proposal_id,
                    summary=approval_summary(payload, revision), source_agent_id=agent_id,
                ))
                append_event(conn, org_id=org_id, aggregate_type="notification",
                    aggregate_id=notification_id, event_type="notification.created",
                    payload={"notification_id": notification_id, "sequence": sequence},
                    audience={"user_ids": [approver_ref]}, correlation_id=run_id)
                append_event(conn, org_id=org_id, aggregate_type="approval",
                    aggregate_id=proposal_id, aggregate_version=row.version,
                    event_type="approval.requested",
                    payload={"proposal_id": proposal_id, "revision": revision},
                    audience={"user_ids": [approver_ref]}, correlation_id=run_id)
        return _record(row)

    def get_proposal(self, org_id: str, proposal_id: str, revision: int) -> ProposalRecord | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(proposals).where(
                    proposals.c.org_id == org_id,
                    proposals.c.proposal_id == proposal_id,
                    proposals.c.revision == revision,
                )
            ).one_or_none()
        return None if row is None else _record(row)

    def load_approved_payload(self, org_id: str, payload_ref: str) -> Any:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(proposals.c.payload, proposals.c.status).where(
                    proposals.c.org_id == org_id, proposals.c.payload_ref == payload_ref
                )
            ).one_or_none()
        if row is None or row.status != ProposalStatus.APPROVED.value:
            raise LookupError(f"không có payload đã approve cho {payload_ref}")
        return row.payload

    def approved_content(self, org_id: str, proposal_id: str, revision: int) -> tuple[Any, str]:
        """Spec 167 §6: nội dung đã duyệt của một revision và digest của nó — bản người duyệt sửa (decision `approve`
        mang `effect_payload`) hoặc payload của proposal. LookupError khi revision chưa được duyệt."""
        with self._engine.connect() as conn:
            row = conn.execute(select(proposals.c.payload, proposals.c.status, proposals.c.content_digest).where(
                proposals.c.org_id == org_id, proposals.c.proposal_id == proposal_id,
                proposals.c.revision == revision)).one_or_none()
            if row is None or row.status != ProposalStatus.APPROVED.value:
                raise LookupError(f"{proposal_id} r{revision} chưa được duyệt")
            edit = conn.execute(select(decisions.c.payload).where(
                decisions.c.org_id == org_id, decisions.c.proposal_id == proposal_id, decisions.c.revision == revision,
                decisions.c.choice == "approve")).scalar_one_or_none()
        if isinstance(edit, dict) and isinstance(edit.get("effect_payload"), dict):
            return edit["effect_payload"], str(edit.get("edited_digest") or "")
        return row.payload, row.content_digest

    def append_decision(
        self,
        org_id: str,
        proposal_id: str,
        revision: int,
        actor_id: str,
        choice: str,
        expected_version: int,
        comment: str | None = None,
        payload: dict[str, Any] | None = None,
        on_behalf_of: str | None = None,
        also: Callable[[Any, Any], None] | None = None,
    ) -> ProposalRecord:
        """`payload` (Spec 042): nội dung người duyệt gửi kèm (kế hoạch đã sửa khi duyệt `plan.approval`); ghi cùng
        decision (append-only) và thêm audit `plan.edited` mang digest của bản sửa.

        Spec 054 slice 3: `on_behalf_of` = requester mà bộ duyệt tự động (`actor_id`) quyết định thay; audit
        `approval.decided` mang `subject_id` = requester và `reason_code = approved_by_classifier`. `also(conn, row)`: ghi
        thêm trong cùng transaction (message "Đã tự duyệt", bộ đếm của request).

        Spec 167 §6: `payload` có `effect_payload` = bản người duyệt sửa (chỉ với `approve`); audit `approval.edited` mang
        digest của bản sửa (`edited_digest`), proposal giữ bản gốc."""
        if choice not in _STATUS_AFTER:
            raise ValueError(f"choice không hợp lệ: {choice}")
        with self._engine.begin() as conn:
            row = conn.execute(
                update(proposals)
                .where(
                    proposals.c.org_id == org_id,
                    proposals.c.proposal_id == proposal_id,
                    proposals.c.revision == revision,
                    proposals.c.status == ProposalStatus.PENDING.value,
                    proposals.c.version == expected_version,
                    proposals.c.expires_at > func.now(),
                )
                .values(status=_STATUS_AFTER[choice].value, version=proposals.c.version + 1)
                .returning(proposals)
            ).one_or_none()
            if row is None:
                raise ApprovalConflict(f"{proposal_id} r{revision}: không pending, đã hết hạn hoặc version khác {expected_version}")
            decision_id = f"dec_{uuid.uuid4().hex}"
            conn.execute(
                insert(decisions).values(
                    decision_id=decision_id,
                    org_id=org_id,
                    proposal_id=proposal_id,
                    revision=revision,
                    actor_id=actor_id,
                    choice=choice,
                    comment=comment,
                    payload=payload,
                    on_behalf_of=on_behalf_of,
                )
            )
            if on_behalf_of is None:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event="approval.decided",
                    resource_type="approval", resource_id=proposal_id, decision=choice,
                    run_id=row.run_id, payload_digest=row.content_digest)
            else:  # "approved by classifier for <requester>" (ADR 014 §3)
                append_audit(conn, org_id=org_id, actor_id=actor_id, event="approval.decided",
                    resource_type="approval", resource_id=proposal_id, decision=choice,
                    run_id=row.run_id, payload_digest=row.content_digest, decision_id=decision_id,
                    subject_id=on_behalf_of, reason_code="approved_by_classifier")
            if payload is not None and "effect_payload" in payload:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event="approval.edited",
                    resource_type="approval", resource_id=proposal_id, decision=choice,
                    run_id=row.run_id, payload_digest=payload["edited_digest"], reason_code=f"r{revision}")
            elif payload is not None:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event="plan.edited",
                    resource_type="approval", resource_id=proposal_id, decision=choice,
                    run_id=row.run_id, payload_digest=content_digest(payload), reason_code=f"r{revision}")
            # Yêu cầu đã có quyết định: thông báo "Cần duyệt" của revision này không còn là việc cần làm (plan UI/UX
            # 14/10, T5) — đánh dấu đã đọc cùng transaction, để chuông/widget không báo cần duyệt cho yêu cầu đã xử lý.
            pending_notes = conn.execute(select(notifications.c.notification_id, notifications.c.summary, notifications.c.read_at)
                .where(notifications.c.org_id == org_id, notifications.c.kind == "approval.requested",
                       notifications.c.target_ref == proposal_id)).all()
            for note in pending_notes:
                conn.execute(update(notifications).where(notifications.c.notification_id == note.notification_id).values(
                    summary=decided_summary(note.summary), read_at=func.coalesce(note.read_at, func.now())))
            append_event(conn, org_id=org_id, aggregate_type="approval",
                aggregate_id=proposal_id, aggregate_version=row.version,
                event_type="approval.decided",
                payload={"proposal_id": proposal_id, "revision": revision, "choice": choice},
                audience={"user_ids": [row.approver_ref]}, correlation_id=row.run_id)
            if also is not None:
                also(conn, row)
        return _record(row)


class PgProposalRecorder:
    """ProposalRecorder của orchestrator: ghi proposal harness vào bảng proposals.

    Approver là initiator của run (approval về human trực tiếp giao việc, policy 18/09).
    Hạn duyệt (Spec 177 §3): `approval_ttl` None = theo thiết lập của tổ chức của run lúc ghi đề xuất
    (`runtime_config.approval_ttl`); đề xuất đã ghi giữ hạn cũ. Test truyền hạn cố định.
    """

    def __init__(
        self,
        store: PgApprovalStore,
        *,
        approval_ttl: timedelta | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        preview: Callable[[Any, dict[str, Any]], dict[str, Any] | None] | None = None,
        account_mode: Callable[[Any, dict[str, Any]], str | None] | None = None,
    ) -> None:
        """`preview(run, proposal)` (Spec 032 §3): bản xem trước của effect `kind: tool` lưu cùng proposal (ngoài
        digest); None với effect khác. Chỉ gọi khi revision chưa được ghi (ghi lại cùng revision không gọi lại).
        `account_mode(run, proposal)` (Spec 175 §3.5): chế độ tài khoản của effect `kind: tool` lúc đề xuất."""
        self._store = store
        self._ttl = approval_ttl
        self._clock = clock
        self._preview = preview
        self._account_mode = account_mode

    def preview_for(self, run: Any, proposal: dict[str, Any]) -> dict[str, Any] | None:
        """Bản xem trước của effect tool (None với effect khác/không có previewer). Bộ duyệt tự động (Spec 054) dùng
        cùng bản này cho đầu vào của nó và cho proposal, không dry-run hai lần."""
        return self._preview(run, proposal) if self._preview is not None else None

    def record_proposal(self, run: Any, proposal: dict[str, Any], *, preview: Any = _UNSET,
                        auto_review: dict[str, Any] | None = None, notify: bool = True) -> None:
        """`preview`: bản đã tính sẵn (bộ duyệt tự động); không truyền thì tính khi revision chưa được ghi.
        `auto_review`/`notify`: xem `PgApprovalStore.create_proposal`."""
        payload = proposal["payload"]
        recorded = None
        if preview is _UNSET or self._account_mode is not None:
            recorded = self._store.get_proposal(run.org_id, proposal["proposal_id"], proposal["revision"])
        if preview is _UNSET:
            preview = None
            if self._preview is not None and recorded is None:
                preview = self._preview(run, proposal)
        mode = self._account_mode(run, proposal) if self._account_mode is not None and recorded is None else None
        self._store.create_proposal(
            org_id=run.org_id,
            proposal_id=proposal["proposal_id"],
            revision=proposal["revision"],
            run_id=run.run_id,
            action=proposal["action"],
            recipient_ref=proposal["recipient_ref"],
            approver_ref=run.initiator_id,
            payload=payload,
            content_digest=proposal_content_digest(
                action=proposal["action"], recipient_ref=proposal["recipient_ref"], canonical_payload=payload
            ),
            expires_at=self._clock() + (self._ttl if self._ttl is not None else approval_ttl(run.org_id)),
            recipient_candidates=proposal.get("candidates", []),
            preview=preview,
            auto_review=auto_review,
            notify=notify,
            account_mode=mode,
        )
