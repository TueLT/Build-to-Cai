"""Spec 085: agent nhận lại kết quả việc đã giao qua effect.

Effect `kind: task` bật `wake_agent_on_result` tạo task với `wake_state = 'pending'` (`persistence.effect`). Khi người nhận
gửi kết quả, bước worker này mở **một** lượt mới cho agent của request gốc trong hội thoại gốc:

- Tin mở lượt do `system:<org>` viết (câu cố định, không chép lời người nhận). Bộ duyệt tự động và bước xác nhận người nhận
  effect chỉ đọc tin có `author_ref == requester_id`, nên lời người nhận không mượn được tiếng requester.
- Request: requester gốc, agent của request gốc, `result_task_id` (unique: một task mở tối đa một request), số việc `#n`,
  chế độ duyệt hiện hành của requester. Kết quả vào ngữ cảnh model dưới dạng dữ liệu
  (`PlatformServices.history_for_request`).
- Requester tự hủy việc → `skipped`. Không mở được lượt (không tìm thấy request gốc, hội thoại đã xóa, requester mất quyền,
  agent tắt, org không còn Template) → `undeliverable`, requester nhận thông báo `task.result`; mọi quyết định ghi audit
  `task.result_turn`. Worker vẫn kiểm lại `agent.execute` lúc claim như mọi request.

Mỗi task một savepoint trong transaction khóa hàng (`FOR UPDATE SKIP LOCKED`), như routine tick: hai worker không xử lý
cùng task, một task lỗi chỉ log và thử lại ở vòng sau.
"""
import logging
import uuid
from typing import Any

from sqlalchemy import select, text, update

from domain.canonical import proposal_content_digest
from governance.auth.actions import Action, ResourceType
from governance.auth.repository import PolicyNotFound
from harness.runtime.messages import platform_message
from persistence.audit import append_audit
from persistence.human_tasks import TERMINAL_TASK_STATUSES, human_result_of
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.queue import ConversationNotFound, TurnQueue
from persistence.schema import notifications, principals, tasks
from persistence.tenancy import system_entry
from persistence.user_preferences import user_locale
from task_services.platform import Denied, NotFound, PlatformServices
from task_services.rooms import system_principal_id
from task_services.org_context import acting_in_org

logger = logging.getLogger("cai.task_result_turns")

AUDIT_EVENT = "task.result_turn"
NOTIFICATION_KIND = "task.result"
BATCH_SIZE = 20

# Request gốc của cây chứa run đề xuất effect (cùng đường với `_RUN_MODE_SQL` của chế độ duyệt).
_ORIGIN_SQL = text(
    """
    WITH RECURSIVE up AS (
        SELECT run_id, parent_run_id, request_id, agent_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.request_id, r.agent_id, u.depth + 1
        FROM runs r JOIN up u ON r.run_id = u.parent_run_id
        WHERE u.depth < 64
    )
    SELECT t.request_id, t.conversation_id, t.requester_id, t.target_agent_id
    FROM up JOIN turn_requests t ON t.request_id = up.request_id
    WHERE up.parent_run_id IS NULL AND t.org_id = :org_id
    """
)


class TaskResultTurns:
    def __init__(self, platform: PlatformServices) -> None:
        self.platform = platform
        self.engine = platform.engine

    @system_entry("worker: task có kết quả chờ đánh thức agent ở mọi org")
    def tick(self, *, org_id: str | None = None, limit: int = BATCH_SIZE) -> list[str]:
        """Xử lý tối đa `limit` task `pending` đã có kết quả; trả request_id đã mở."""
        opened: list[str] = []
        with self.engine.begin() as conn:
            query = (select(tasks).where(tasks.c.wake_state == "pending",
                                         tasks.c.status.in_(sorted(TERMINAL_TASK_STATUSES)))
                     .order_by(tasks.c.created_seq).limit(limit).with_for_update(skip_locked=True))
            if org_id is not None:
                query = query.where(tasks.c.org_id == org_id)
            rows = conn.execute(query).mappings().all()
            for row in rows:
                savepoint = conn.begin_nested()
                try:
                    # Kiểm quyền/đọc hội thoại (transaction riêng của PlatformServices) chạy trong cây tenant của task.
                    with acting_in_org(row["org_id"]):
                        request_id = self._handle(conn, dict(row))
                except Exception:
                    savepoint.rollback()
                    logger.exception("task %s: lỗi khi mở lượt kết quả; thử lại ở vòng sau", row["task_id"])
                else:
                    savepoint.commit()
                    if request_id is not None:
                        opened.append(request_id)
        return opened

    def _handle(self, conn, task: dict[str, Any]) -> str | None:
        org_id, task_id = task["org_id"], task["task_id"]
        result = human_result_of(task["result_payload"])
        if result is None or result.get("reason") != "submitted":
            # Spec 085 (Quyết định 2): chỉ kết quả người nhận gửi đánh thức agent; requester hủy… thì không.
            self._set_state(conn, org_id, task_id, "skipped")
            return None
        origin = conn.execute(_ORIGIN_SQL, {"run_id": task["source_run_id"], "org_id": org_id}).mappings().first()
        if origin is None:
            return self._undeliverable(conn, task, None, "origin_not_found")
        reason = self._blocked(conn, org_id, task_id, origin)
        if reason is not None:
            return self._undeliverable(conn, task, origin, reason)
        try:
            enqueued = TurnQueue.enqueue_task_result_turn(
                conn, org_id=org_id, conversation_id=origin["conversation_id"],
                requester_id=origin["requester_id"], target_agent_id=origin["target_agent_id"],
                author_ref=system_principal_id(org_id),
                text_body=self._line(conn, task, result),
                result_task_id=task_id, correlation_id=task["source_run_id"] or task_id,
            )
        except ConversationNotFound:
            return self._undeliverable(conn, task, origin, "conversation_deleted")
        self._set_state(conn, org_id, task_id, "enqueued")
        self._audit(conn, task, origin, "allow", "enqueued")
        return enqueued.request_id

    def _blocked(self, conn, org_id: str, task_id: str, origin) -> str | None:
        """Mã lý do không mở được lượt cho requester/agent của request gốc; None = mở được. Kiểm qua
        `PlatformServices.authorize` (có audit) như routine: thành viên + `conversation.read`/`write`, `agent.execute`."""
        from template.repository import disabled_agent_ids

        if origin["target_agent_id"] in disabled_agent_ids(conn, org_id):
            return "agent_disabled"
        requester = origin["requester_id"]
        # Action ghi (`conversation.write`, `agent.execute`) cần digest của nội dung: bind đúng lượt này (task → hội thoại,
        # agent), như `_execution_authority` của routine.
        digest = proposal_content_digest(action=AUDIT_EVENT, recipient_ref=task_id, canonical_payload={
            "conversation_id": origin["conversation_id"], "agent_id": origin["target_agent_id"]})
        try:
            context = self.platform.viewer(requester, org_id)
            if context.org_id != org_id:
                return "requester_not_in_org"
            conversation = self.platform._read_conversation(context, requester, origin["conversation_id"])
            owner = self.platform._conversation_owner(requester, conversation)
            self.platform.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, owner,
                                    payload_digest=digest)
            self.platform.authorize(context, Action.AGENT_EXECUTE, ResourceType.AGENT, origin["target_agent_id"],
                                    payload_digest=digest)
        except PolicyNotFound:
            return "template_not_configured"
        except NotFound:
            return "conversation_not_found"
        except Denied as exc:
            return str(exc) or "denied"
        return None

    def _undeliverable(self, conn, task: dict[str, Any], origin, reason: str) -> None:
        """Không mở lượt: requester nhận thông báo trỏ tới task; audit deny với mã lý do."""
        org_id, task_id = task["org_id"], task["task_id"]
        self._set_state(conn, org_id, task_id, "undeliverable")
        self._audit(conn, task, origin, "deny", reason)
        recipient = task["requester_id"]
        notification_id = f"ntf_{uuid.uuid4().hex}"
        sequence = next_notification_sequence(conn, org_id, recipient)
        conn.execute(notifications.insert().values(
            notification_id=notification_id, org_id=org_id, recipient_id=recipient, sequence=sequence,
            kind=NOTIFICATION_KIND, target_ref=task_id,
            summary=self._line(conn, task, human_result_of(task["result_payload"]) or {})[:500],
        ))
        append_event(conn, org_id=org_id, aggregate_type="notification", aggregate_id=notification_id,
                     event_type="notification.created",
                     payload={"notification_id": notification_id, "sequence": sequence},
                     audience={"user_ids": [recipient]}, correlation_id=task["source_run_id"] or task_id)
        logger.info("task %s: không mở được lượt kết quả (%s)", task_id, reason)
        return None

    @staticmethod
    def _set_state(conn, org_id: str, task_id: str, state: str) -> None:
        conn.execute(update(tasks).where(tasks.c.org_id == org_id, tasks.c.task_id == task_id)
                     .values(wake_state=state))

    @staticmethod
    def _audit(conn, task: dict[str, Any], origin, decision: str, reason: str) -> None:
        org_id = task["org_id"]
        append_audit(conn, org_id=org_id, actor_id=system_principal_id(org_id), event=AUDIT_EVENT,
                     resource_type="task", resource_id=task["task_id"], decision=decision,
                     run_id=task["source_run_id"], agent_id=origin["target_agent_id"] if origin else None,
                     subject_id=origin["requester_id"] if origin else task["requester_id"], reason_code=reason)

    @classmethod
    def _line(cls, conn, task: dict[str, Any], result: dict[str, Any]) -> str:
        """Câu cố định của platform (tin mở lượt, thông báo): người nhận + tiêu đề việc, không chép `summary`. Requester
        đọc câu này nên viết theo ngôn ngữ tài khoản của requester (Spec 140 §8e)."""
        key = "task_result.done" if result.get("outcome") == "done" else "task_result.cannot_do"
        return platform_message(key, locale=user_locale(conn, task["org_id"], task["requester_id"]),
                                assignee=cls._display_name(conn, task["org_id"], task["assignee_ref"]),
                                title=task["objective"])

    @staticmethod
    def _display_name(conn, org_id: str, principal_id: str) -> str:
        name = conn.execute(select(principals.c.display_name).where(
            principals.c.org_id == org_id, principals.c.principal_id == principal_id)).scalar_one_or_none()
        return name or principal_id

