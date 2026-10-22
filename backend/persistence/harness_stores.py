"""RunStore và AssignmentStore của harness trên PostgreSQL (Spec 003 §2)."""

import re
from typing import Any

from sqlalchemy import Engine, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.message_report import message_report
from domain.sources import SOURCE_VIEWS_KEY
from harness.coordination.orchestrator import AssignmentRecord, RunRecord
from harness.runtime.messages import platform_message
from harness.runtime.source_views import fill_view_defaults
from harness.runtime.types import PLAN_APPROVAL_ACTION, STEP_APPROVAL_ACTION
from persistence.app_links import sanitize_message_links
from persistence.lease_fence import check_in
from persistence.message_kinds import agent_ref
from persistence.schema import (
    assignments, conversations, messages, notifications, principals, routine_occurrences, routines, runs,
)
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.human_tasks import close_for_ended_parent
from persistence.tasks import transition_task_for_run

# RunRecord.scope_ref ↔ cột execution_scope_ref; các field khác trùng tên cột.
_RUN_FIELD_TO_COLUMN = {"scope_ref": "execution_scope_ref"}
_RUN_COLUMN_TO_FIELD = {v: k for k, v in _RUN_FIELD_TO_COLUMN.items()}


def _run_values(fields: dict[str, Any]) -> dict[str, Any]:
    return {_RUN_FIELD_TO_COLUMN.get(k, k): v for k, v in fields.items()}


def _run_record(row: Any) -> RunRecord:
    data = {_RUN_COLUMN_TO_FIELD.get(k, k): v for k, v in row._mapping.items()}
    return RunRecord.model_validate({k: data[k] for k in RunRecord.model_fields if k in data})


def _has_effect_card(conn, row) -> bool:
    """Run đã có thẻ cho effect trong hội thoại: tin chờ duyệt (`msg:<run>:proposal:…`, phiếu hiện quyết định) hoặc mục
    "Đã tự duyệt" (`msg:<run>:auto_approval:…`, Spec 054 §7)."""
    prefixes = (f"msg:{row.run_id}:proposal:", f"msg:{row.run_id}:auto_approval:")
    return conn.execute(select(messages.c.message_id).where(
        messages.c.org_id == row.org_id, messages.c.run_id == row.run_id,
        or_(*[messages.c.message_id.startswith(prefix, autoescape=True) for prefix in prefixes])
    ).limit(1)).first() is not None


def _repeated_access_wait(conn, row, request_id: str, body: str) -> bool:
    """Request đã có tin chờ quyền (`msg:<run>:wait:<run>:access:<n>` hoặc `…:delegation-access:<n>`) cùng chữ."""
    return conn.execute(select(messages.c.message_id).where(
        messages.c.org_id == row.org_id, messages.c.conversation_id == row.conversation_id,
        messages.c.request_id == request_id, messages.c.text == body,
        messages.c.message_id.contains(":wait:", autoescape=True),
        messages.c.message_id.contains("access:", autoescape=True)).limit(1)).first() is not None


def _assignment_record(row: Any) -> AssignmentRecord:
    data = dict(row._mapping)
    return AssignmentRecord.model_validate({k: data[k] for k in AssignmentRecord.model_fields})


_MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
PREVIEW_CHARS = 160


def _plain_preview(text: str) -> str:
    """Đoạn đầu của tin agent cho thông báo: bỏ cú pháp markdown thường gặp, gộp khoảng trắng, cắt `PREVIEW_CHARS`."""
    plain = _MARKDOWN_LINK.sub(r"\1", text)
    plain = re.sub(r"(^|\n)\s*(#{1,6}|>|[-*+]|\d+\.)\s+", r"\1", plain)
    plain = " ".join(re.sub(r"[*_`~|]", "", plain).split())
    return plain if len(plain) <= PREVIEW_CHARS else plain[:PREVIEW_CHARS - 1].rstrip() + "…"


class PgRunStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(self, run: RunRecord) -> RunRecord:
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            row = conn.execute(insert(runs).values(**_run_values(run.model_dump())).returning(runs)).one()
        return _run_record(row)

    def get(self, run_id: str) -> RunRecord:
        with self._engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.run_id == run_id)).one_or_none()
        if row is None:
            raise KeyError(run_id)
        return _run_record(row)

    def update(self, run_id: str, *, expected_status: set[str] | None = None, expected_wait: tuple[str, int] | None = None, **changes: Any) -> RunRecord | None:
        """Compare-and-set trong một câu UPDATE; trả None nếu status không nằm trong expected_status."""
        with self._engine.begin() as conn:
            row = self.update_in(conn, run_id, expected_status=expected_status, expected_wait=expected_wait, **changes)
        if row is None:
            if expected_status is None:
                raise KeyError(run_id)
            return None
        return _run_record(row)

    @classmethod
    def update_in(cls, conn, run_id: str, *, expected_status: set[str] | None = None,
                  expected_wait: tuple[str, int] | None = None, **changes: Any) -> Any:
        """CAS như `update` trong transaction của caller (ví dụ hủy request giữ khóa request, Spec 030 B1); trả dòng
        run đã cập nhật hoặc None. Message/event/task/human task đi cùng transaction đó.

        Trong lượt worker (Spec 044), câu lệnh đầu tiên kiểm lượt còn giữ lease: worker đã mất lease không đổi được
        trạng thái run (kể cả message đăng kèm), raise `LeaseLost`."""
        check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
        if "wait_reason" in changes and changes["wait_reason"] != "provider_backoff":
            changes = {"resume_after": None, **changes}  # Spec 051: giờ chạy lại chỉ có nghĩa khi đang chờ provider
        if "status" in changes or "wait_reason" in changes:
            changes = {"wait_addressee": None, **changes}  # Spec 055 §6: người được hỏi chỉ của đúng wait `ask_member`
        statement = (
            update(runs)
            .where(runs.c.run_id == run_id)
            .values(**_run_values(changes), version=runs.c.version + 1, updated_at=func.now())
        )
        if expected_status is not None:
            statement = statement.where(runs.c.status.in_(sorted(expected_status)))
        if expected_wait is not None:
            statement = statement.where(runs.c.wait_id == expected_wait[0], runs.c.wait_revision == expected_wait[1])
        row = conn.execute(statement.returning(runs)).one_or_none()
        if row is not None and row.conversation_id and (row.parent_run_id is None or (row.output or {}).get("publish_to_conversation") is True or (row.status == "waiting_human" and row.wait_reason == "access")):
            cls._publish_message(conn, row)
            append_event(
                conn, org_id=row.org_id, aggregate_type="run", aggregate_id=row.run_id,
                aggregate_version=row.version, event_type="run.status_changed",
                payload={"run_id": row.run_id, "version": row.version, "status": row.status,
                         "wait_reason": row.wait_reason if row.status == "waiting_human" else None},
                audience={"conversation_id": row.conversation_id}, correlation_id=row.run_id,
            )
        if row is not None:
            # Spec 063 §3 (C5): routine chạy thất bại → thông báo người tạo (thành công chỉ báo khi agent gọi `notify`).
            cls._routine_alert(conn, row)
            # Root workflow owner tổng hợp task; no-op với run không gắn task/child run.
            transition_task_for_run(conn, row)
            # Run dừng (failed/cancelled): human task nó giao không còn ai chờ kết quả.
            close_for_ended_parent(conn, row)
        return row

    @classmethod
    def _publish_message(cls, conn, row) -> None:
        """Message hiển thị và trạng thái run commit cùng transaction; replay không ghi trùng.

        Chỉ root hoặc coordinator con được harness đánh dấu; leaf specialist giữ nội bộ.
        """
        output = row.output or {}
        if output.get("suppress_conversation_message") is True and row.wait_reason != "access":
            return
        # Spec 054 §4: chữ của tin là câu trả lời (`summary`, render markdown); observation/giả thuyết/giới hạn là dữ
        # liệu cấu trúc `messages.report` (web hiện trong "Chi tiết & nguồn"), không nối vào chữ.
        report = None
        choices = None
        if row.status == "succeeded":
            body = output.get("summary")
            report = message_report(output.get("report"))
            # Kết quả effect là key trung tính; văn bản lấy từ catalog thông báo (Spec 009 §5).
            if output.get("effect") == "applied":
                # Review UX 04/10 (#12): phiếu duyệt / mục "Đã tự duyệt" của chính run này đã hiện kết quả effect →
                # không thêm câu "Đã chuyển việc…" lặp lại; chỉ còn câu này khi run không có thẻ nào cho effect.
                if _has_effect_card(conn, row):
                    return
                body = platform_message("effect.applied")
            elif output.get("effect") == "not_applied" and output.get("reason") == "rejected":
                body = platform_message("effect.rejected")
            elif output.get("effect") == "not_applied":
                # Lý do (vd thiếu evidence) nằm trong limitation của report.
                body = platform_message("effect.not_applied") if report else None
            # Spec 062 §5: tin đã chuyển vào việc #n (`task_join`) — dòng "→ Đã gửi vào #n …", không phải câu trả lời.
            key = "joined" if output.get("joined_task") else "final"
        elif row.status == "waiting_human" and row.wait_reason == "approval":
            proposal = row.proposal or {}
            payload = proposal.get("payload") or {}
            effect = proposal.get("action") not in {STEP_APPROVAL_ACTION, PLAN_APPROVAL_ACTION}
            # Chờ duyệt effect: tin là câu trả lời của agent (summary của đề xuất) + report như tin kết quả; phiếu duyệt
            # chỉ mô tả hành động (§5). Duyệt một bước (Phase H) / kế hoạch (Spec 042): câu mô tả bước/kế hoạch.
            # Không có câu "đang chờ" cố định: trạng thái chờ do web hiện theo run/quyết định.
            parts = [payload.get("summary") if effect else None, output.get("question")]
            body = "\n\n".join(part.strip() for part in parts if isinstance(part, str) and part.strip()) or (
                payload.get("title") if effect else None)
            report = message_report(output.get("report"), payload if effect else None)
            key = f"proposal:{row.wait_id}:{row.wait_revision}"
        elif row.status == "waiting_human" and row.wait_reason in {"input", "access"}:
            body = output.get("question")
            key = f"wait:{row.wait_id}:{row.wait_revision}"
            # Spec 086: thẻ trắc nghiệm của câu hỏi (orchestrator đã ghi từ outcome đã kiểm).
            if row.wait_reason == "input" and output.get("choices"):
                choices = output["choices"]
        elif (row.status == "failed" and row.parent_run_id is None
              and (row.failure or {}).get("code") == "provider_unavailable"):
            # Spec 051 §4: run gốc chưa thu được gì khi hết lịch chờ provider → message của platform trong hội thoại.
            body = (row.failure or {}).get("message")
            key = "failure"
        elif row.status == "waiting_parent" and row.parent_run_id is not None:
            # Spec 055 §5: run con hỏi cha — tin trong việc của agent (thread = assignment), gửi @cha.
            body = output.get("question")
            key = f"ask_parent:{row.wait_revision}"
        elif (row.status == "running" and row.parent_run_id is not None
              and isinstance(output.get("parent_answer"), dict)):
            # Spec 055 §5: câu trả lời của cha giao cho run con (cùng transaction với CAS chạy tiếp run con); tác giả là
            # agent cha, ID theo run cha.
            body = output["parent_answer"].get("text")
            key = "answer_child"
        else:
            return
        if not body:
            return
        dialogue = key.startswith("ask_parent:") or key == "answer_child"
        message_id = f"msg:{row.run_id}:{key}"
        author_ref, message_run_id, addressed_to = row.agent_id, row.run_id, []
        if dialogue:
            parent = conn.execute(select(runs.c.agent_id).where(
                runs.c.org_id == row.org_id, runs.c.run_id == row.parent_run_id)).scalar_one()
            addressed_to = [agent_ref(parent)]
            if key == "answer_child":
                answer = output["parent_answer"]
                message_run_id, author_ref = row.parent_run_id, parent
                message_id = (f"msg:{row.parent_run_id}:answer_child:{answer.get('assignment_id')}:"
                              f"{answer.get('revision')}")
                addressed_to = [agent_ref(row.agent_id)]
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.org_id == row.org_id,
            conversations.c.conversation_id == row.conversation_id,
        ).with_for_update()).one()
        if conn.execute(select(messages.c.message_id).where(messages.c.message_id == message_id)).first():
            return
        # Spec 083: link `cai:` sai dạng hoặc tới ticket/hội thoại không có trong org chỉ còn nhãn trước khi lưu tin.
        body = sanitize_message_links(conn, row.org_id, body)
        sequence = (conn.execute(select(func.max(messages.c.sequence)).where(
            messages.c.org_id == row.org_id, messages.c.conversation_id == row.conversation_id,
        )).scalar() or 0) + 1
        # Mang lineage của kết quả con để lần đọc context sau có thể kiểm lại source access.
        source_refs = {}
        def collect(value):
            if isinstance(value, dict):
                if {"source_id", "provider", "connection_ref", "access_ref"} <= value.keys():
                    source_refs[value["source_id"]] = value
                else:
                    for key, child in value.items():
                        if key != SOURCE_VIEWS_KEY:
                            collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)
        if row.wait_reason != "access" and not dialogue:
            collect(output)
        for result in conn.execute(select(assignments.c.result).where(
            assignments.c.org_id == row.org_id, assignments.c.parent_run_id == row.run_id,
        )).scalars():
            if row.wait_reason != "access" and not dialogue:
                collect(result)
        # Sửa đổi Spec 050 (04/10/2026): nguồn cho người đọc (tiêu đề, loại, `derived_from`, báo cáo của agent con) do
        # `complete` dựng trong `output.source_views`; lineage còn lại (nếu có) giữ nguyên để kiểm quyền, thêm loại mặc
        # định. Message không có `source_views` (đề xuất, output cũ) chỉ có loại mặc định.
        views = output.get(SOURCE_VIEWS_KEY) if row.wait_reason != "access" and not dialogue else None
        if isinstance(views, list) and views:
            merged = {item["source_id"]: item for item in views if isinstance(item, dict) and "source_id" in item}
            for source_id, ref in source_refs.items():
                merged.setdefault(source_id, ref)
            source_refs = merged
        source_refs = {ref["source_id"]: ref for ref in fill_view_defaults(list(source_refs.values()))}
        # Child coordinator công bố trong lượt của root, để history lượt sau giữ report.
        request_id = row.request_id
        parent_id = row.parent_run_id
        visited = set()
        while request_id is None and parent_id and parent_id not in visited:
            visited.add(parent_id)
            parent = conn.execute(select(runs.c.request_id, runs.c.parent_run_id).where(
                runs.c.org_id == row.org_id, runs.c.run_id == parent_id)).one()
            request_id, parent_id = parent.request_id, parent.parent_run_id
        if (row.status == "waiting_human" and row.wait_reason == "access" and request_id is not None
                and _repeated_access_wait(conn, row, request_id, body)):
            # Review UX 04/10 (#4): cùng request đã có đúng câu chờ quyền này (run con giao lại, chờ lại sau khi trả lời
            # mà quyền chưa đổi) → không đăng tin/thông báo thứ hai; run vẫn chờ như cũ.
            return
        # Spec 037: kết quả cuối của run con thuộc việc của nó (assignment); câu hỏi/duyệt của run con vẫn ở hội thoại
        # chính để người trả lời. Message vẫn trong dãy của hội thoại này; history của model lọc bỏ. Spec 055 §2: kết quả
        # là tin "con → @cha" (`addressed_to` = agent cha); hỏi/đáp con ↔ cha (§5) giữ người nhận đã tính ở trên.
        thread_id = None
        if row.parent_run_id is not None and (key == "final" or dialogue):
            thread_id = conn.execute(select(assignments.c.assignment_id).where(
                assignments.c.org_id == row.org_id, assignments.c.child_run_id == row.run_id)).scalar_one_or_none()
        if row.parent_run_id is not None and key == "final":
            parent_agent = conn.execute(select(runs.c.agent_id).where(
                runs.c.org_id == row.org_id, runs.c.run_id == row.parent_run_id)).scalar_one_or_none()
            addressed_to = [agent_ref(parent_agent)] if parent_agent else []
        # Spec 055 §6: câu hỏi `ask_member` nhắc người được hỏi; câu trả lời/kết quả trong phòng trích nguồn mà có thành
        # viên không đọc được → "xem riêng" (chỉ requester thấy tới khi chia sẻ).
        from task_services.rooms import notify, unreadable_members

        addressee = row.wait_addressee if key.startswith("wait:") else None
        if addressee:
            addressed_to = [f"user:{addressee}"]
        private = key == "final" or key.startswith("proposal:")
        visibility = "private" if private and unreadable_members(
            conn, org_id=row.org_id, conversation_id=row.conversation_id, requester_id=row.initiator_id,
            source_ids=list(source_refs)) else "room"
        conn.execute(insert(messages).values(
            message_id=message_id, org_id=row.org_id, conversation_id=row.conversation_id,
            sequence=sequence, author_ref=author_ref, request_id=request_id,
            run_id=message_run_id, text=body, source_refs=list(source_refs.values()), thread_id=thread_id,
            report=report, addressed_to=addressed_to, visibility=visibility, choices=choices,
        ))
        if addressee:
            notify(conn, org_id=row.org_id, recipient_id=addressee, kind="room.question",
                   notification_id=f"ntf:member:{row.run_id}:{row.wait_id}:{row.wait_revision}",
                   conversation_id=row.conversation_id, correlation_id=row.run_id,
                   summary="Agent đang hỏi bạn trong phòng. Mở phòng để trả lời.")
        append_event(conn, org_id=row.org_id, aggregate_type="message", aggregate_id=message_id,
            event_type="message.created",
            payload={"conversation_id": row.conversation_id, "message_id": message_id, "sequence": sequence},
            audience={"conversation_id": row.conversation_id}, correlation_id=row.run_id)
        if row.status == "waiting_human" and row.wait_reason == "access":
            notification_id = f"ntf:access:{row.run_id}:{row.wait_id}:{row.wait_revision}"
            sequence = next_notification_sequence(conn, row.org_id, row.initiator_id)
            conn.execute(insert(notifications).values(notification_id=notification_id,
                org_id=row.org_id, recipient_id=row.initiator_id, sequence=sequence,
                kind="access.requested", target_ref=row.conversation_id, source_agent_id=row.agent_id,
                summary="Agent đang chờ xử lý quyền truy cập. Mở hội thoại để tiếp tục."))
            append_event(conn, org_id=row.org_id, aggregate_type="notification",
                aggregate_id=notification_id, event_type="notification.created",
                payload={"notification_id": notification_id, "sequence": sequence},
                audience={"user_ids": [row.initiator_id]}, correlation_id=row.run_id)
        # Spec 168 §1 (AC-5): run gốc trả lời xong, hoặc hỏi chính requester → thông báo cho requester (chuông, rồi push/
        # email nếu họ không xem kịp). Tự đóng khi họ mở hội thoại (xong) hoặc trả lời (hỏi).
        if row.parent_run_id is None and (
                key == "final" or (key.startswith("wait:") and row.wait_reason == "input" and not addressee)):
            cls._attention_notice(conn, row, finished=key == "final", body=body)

    @staticmethod
    def _attention_notice(conn, row, *, finished: bool, body: str) -> None:
        """`request.finished` / `request.question` cho requester, cùng transaction với tin của agent. Lần chạy routine xong
        không báo (Spec 063 §3: chạy thành công chỉ báo khi agent gọi `notify`); routine hỏi người tạo thì vẫn báo."""
        if finished and row.request_id is not None and conn.execute(select(routine_occurrences.c.routine_id).where(
                routine_occurrences.c.org_id == row.org_id,
                routine_occurrences.c.request_id == row.request_id)).first() is not None:
            return
        notification_id = (f"ntf:finished:{row.run_id}" if finished
                           else f"ntf:question:{row.run_id}:{row.wait_id}:{row.wait_revision}")
        name = conn.execute(select(principals.c.display_name).where(
            principals.c.org_id == row.org_id, principals.c.principal_id == row.agent_id)).scalar_one_or_none()
        preview = _plain_preview(body)
        summary = f"{name or row.agent_id}: {preview}" if finished else f"{name or row.agent_id} hỏi bạn: {preview}"
        sequence = next_notification_sequence(conn, row.org_id, row.initiator_id)
        conn.execute(insert(notifications).values(notification_id=notification_id, org_id=row.org_id,
            recipient_id=row.initiator_id, sequence=sequence,
            kind="request.finished" if finished else "request.question", target_ref=row.conversation_id,
            summary=summary, source_agent_id=row.agent_id))
        append_event(conn, org_id=row.org_id, aggregate_type="notification", aggregate_id=notification_id,
            event_type="notification.created", payload={"notification_id": notification_id, "sequence": sequence},
            audience={"user_ids": [row.initiator_id]}, correlation_id=row.run_id)

    @staticmethod
    def _routine_alert(conn, row) -> None:
        """Spec 063 §3 (C5): run gốc của một lần chạy routine **thất bại** → thông báo `routine.failed` cho người tạo routine
        (cùng transaction với trạng thái run). Chạy thành công không tự thông báo nữa: agent gọi built-in `notify` khi có điều
        cần báo. Request đã có thông báo `request.failed` của worker (hết lượt thử…) thì không báo trùng."""
        if row.status != "failed" or row.parent_run_id is not None or row.request_id is None:
            return
        occurrence = conn.execute(select(routines.c.creator_id).join(routine_occurrences,
            (routine_occurrences.c.org_id == routines.c.org_id) &
            (routine_occurrences.c.routine_id == routines.c.routine_id)).where(
            routine_occurrences.c.org_id == row.org_id,
            routine_occurrences.c.request_id == row.request_id)).first()
        if occurrence is None:
            return
        notification_id = f"ntf:routine:{row.run_id}"
        existing = conn.execute(select(notifications.c.notification_id).where(
            notifications.c.notification_id.in_([notification_id, f"ntf:request-failed:{row.request_id}"]))).first()
        if existing is not None:
            return
        sequence = next_notification_sequence(conn, row.org_id, occurrence.creator_id)
        conn.execute(insert(notifications).values(notification_id=notification_id,
            org_id=row.org_id, recipient_id=occurrence.creator_id, sequence=sequence,
            kind="routine.failed", target_ref=row.conversation_id or row.run_id, source_agent_id=row.agent_id,
            summary="Routine chạy không thành công. Mở hội thoại để xem lý do."))
        append_event(conn, org_id=row.org_id, aggregate_type="notification",
            aggregate_id=notification_id, event_type="notification.created",
            payload={"notification_id": notification_id, "sequence": sequence},
            audience={"user_ids": [occurrence.creator_id]}, correlation_id=row.run_id)


class PgAssignmentStore:
    def __init__(self, engine: Engine, *, legacy_references: bool = False) -> None:
        self._engine = engine
        # Spec 066 §1: run pin snapshot trước spec (không có `task_context`) giữ hành vi cũ của Spec 055 Q19 — tự điền việc
        # trước của cùng agent. Run mới chỉ có liên kết khi model đặt `continue_task` (orchestrator điền).
        self._legacy_references = legacy_references

    def create(self, assignment: AssignmentRecord) -> AssignmentRecord:
        """Idempotent theo (org_id, parent_run_id, delegation_key): trả bản đã có.

        `reference_assignment_ids`/`thread_root_id` do orchestrator điền từ `continue_task` (Spec 066 §2). Run cũ
        (`legacy_references`): việc giao cho agent đã từng làm xong một việc trong cùng hội thoại → trỏ việc gần nhất của
        agent đó (Spec 055 §5 Q19, web hiện "tiếp nối việc trước")."""
        values = assignment.model_dump()
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            if self._legacy_references and assignment.assignee_kind == "agent" and not values["reference_assignment_ids"]:
                values["reference_assignment_ids"] = self._previous_work(conn, assignment)
            row = conn.execute(
                pg_insert(assignments)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["org_id", "parent_run_id", "delegation_key"])
                .returning(assignments)
            ).one_or_none()
            if row is None:
                row = conn.execute(
                    select(assignments).where(
                        assignments.c.org_id == assignment.org_id,
                        assignments.c.parent_run_id == assignment.parent_run_id,
                        assignments.c.delegation_key == assignment.delegation_key,
                    )
                ).one()
        return _assignment_record(row)

    @staticmethod
    def _previous_work(conn, assignment: AssignmentRecord) -> list[str]:
        """Việc đã xong gần nhất của cùng agent đích trong hội thoại của run cha (rỗng nếu chưa có). Chỉ run cũ (Spec 066
        §1: run mới không tự liên kết)."""
        parent, owner = runs.alias("parent"), runs.alias("owner")
        conversation_id = select(parent.c.conversation_id).where(
            parent.c.org_id == assignment.org_id, parent.c.run_id == assignment.parent_run_id).scalar_subquery()
        previous = conn.execute(
            select(assignments.c.assignment_id)
            .select_from(assignments.join(owner, (owner.c.org_id == assignments.c.org_id)
                                          & (owner.c.run_id == assignments.c.parent_run_id)))
            .where(assignments.c.org_id == assignment.org_id, assignments.c.assignee_kind == "agent",
                   assignments.c.target_agent_id == assignment.target_agent_id,
                   assignments.c.status == "completed", owner.c.conversation_id == conversation_id)
            .order_by(assignments.c.created_seq.desc()).limit(1)
        ).scalar_one_or_none()
        return [previous] if previous else []

    def get(self, assignment_id: str) -> AssignmentRecord:
        with self._engine.connect() as conn:
            row = conn.execute(select(assignments).where(assignments.c.assignment_id == assignment_id)).one_or_none()
        if row is None:
            raise KeyError(assignment_id)
        return _assignment_record(row)

    def list_for_parent(self, parent_run_id: str) -> list[AssignmentRecord]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(assignments)
                .where(assignments.c.parent_run_id == parent_run_id)
                # Thứ tự tạo theo `created_seq` (đơn điệu lúc insert, 0017), không theo đồng hồ DB.
                .order_by(assignments.c.created_seq)
            ).all()
        return [_assignment_record(row) for row in rows]

    def mark_dispatched(self, assignment_id: str) -> bool:
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            row = conn.execute(
                update(assignments)
                .where(assignments.c.assignment_id == assignment_id, assignments.c.status == "pending_dispatch")
                .values(status="dispatched", updated_at=func.now())
                .returning(assignments.c.assignment_id)
            ).one_or_none()
        return row is not None

    def record_result(self, assignment_id: str, result: dict[str, Any]) -> bool:
        """Chỉ ghi lần đầu; kết quả trùng không ghi đè.

        Phát `assignment.completed` cùng transaction (Spec 009 §10) cho thành viên conversation
        của run cha; run cha không thuộc conversation (ví dụ routine chưa gắn) thì không phát.
        """
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            row = conn.execute(
                update(assignments)
                .where(assignments.c.assignment_id == assignment_id, assignments.c.result.is_(None))
                .values(result=result, status="completed", updated_at=func.now())
                .returning(assignments)
            ).one_or_none()
            if row is not None:
                conversation_id = conn.execute(select(runs.c.conversation_id).where(
                    runs.c.org_id == row.org_id, runs.c.run_id == row.parent_run_id)).scalar_one_or_none()
                if conversation_id:
                    append_event(
                        conn, org_id=row.org_id, aggregate_type="assignment", aggregate_id=row.assignment_id,
                        aggregate_version=1, event_type="assignment.completed",
                        payload={"assignment_id": row.assignment_id, "parent_run_id": row.parent_run_id,
                                 "child_run_id": row.child_run_id, "task_id": row.task_id,
                                 "assignee_kind": row.assignee_kind},
                        audience={"conversation_id": conversation_id}, correlation_id=row.parent_run_id,
                    )
        return row is not None

    def approve(self, assignment_id: str) -> bool:
        """pending_approval → pending_dispatch sau khi người duyệt đồng ý giao việc (S5)."""
        with self._engine.begin() as conn:
            check_in(conn)  # Spec 044: lượt còn giữ lease (no-op ngoài lượt worker)
            row = conn.execute(
                update(assignments)
                .where(assignments.c.assignment_id == assignment_id, assignments.c.status == "pending_approval")
                .values(status="pending_dispatch", updated_at=func.now())
                .returning(assignments.c.assignment_id)
            ).one_or_none()
        return row is not None
