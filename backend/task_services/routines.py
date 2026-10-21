"""Routine daily: quyền creator hiện hành, receipt bền, missed occurrence không chạy bù.

Spec 063 §3 (C4): routine chạy theo ngày trong tuần (`weekdays`, ISO 1–7; NULL = mọi ngày) và xóa được (`delete`, xóa
mềm `deleted_at`: ẩn khỏi danh sách, không chạy, lịch sử occurrence giữ nguyên). Built-in `routine_*` của agent gọi đúng các
method này dưới danh tính requester (cùng đường authorize, có audit).
"""
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from api.schemas.configuration import (
    CreateRoutineCommand, RoutinePage, RoutineTriggerReceipt, RoutineView,
    UpdateRoutineCommand, normalize_schedule,
)
from domain.canonical import proposal_content_digest
from governance.auth.actions import Action, ResourceType
from governance.auth.repository import PolicyNotFound
from persistence.audit import append_audit
from persistence.outbox import append_event
from persistence.rate_limits import RateLimited, reserve_org_requests
from persistence.schema import (
    conversations, idempotency_keys, messages, routine_occurrences, routines, turn_requests, runs,
)
from persistence.tenancy import system_entry
from task_services.org_context import acting_in_org
from task_services.pagination import paginate_authorized
from task_services.platform import Conflict, Denied, NotFound, PlatformServices

logger = logging.getLogger("cai.routines")


def next_daily(schedule: str, timezone: str, after: datetime, weekdays=None) -> datetime:
    """Lần tiếp theo STRICTLY sau watermark; datetime luôn aware và trả UTC. `weekdays` (ISO 1–7, theo giờ địa phương của
    routine): chỉ ngày trong danh sách; None/rỗng = mọi ngày."""
    if after.tzinfo is None:
        raise ValueError("Scheduler cần aware timestamp")
    hour, minute = map(int, normalize_schedule(schedule).split(":"))
    zone = ZoneInfo(timezone)
    local = after.astimezone(zone)
    days = set(weekdays or ())
    day = local.date()
    for offset in range(8):
        candidate_day = day + timedelta(days=offset)
        if days and candidate_day.isoweekday() not in days:
            continue
        candidate = datetime(candidate_day.year, candidate_day.month, candidate_day.day, hour, minute, tzinfo=zone)
        if candidate > local:
            return candidate.astimezone(UTC)
    raise ValueError("weekdays không có ngày hợp lệ")


class RoutineServices:
    def __init__(self, platform: PlatformServices, *, clock=None):
        self.platform = platform
        self.engine = platform.engine
        self.clock = clock or (lambda: datetime.now(UTC))

    def _authorize(self, user, action, *, digest=None):
        """Qua `PlatformServices.authorize`: mỗi decision được audit; approval rule → `ApprovalRequired`
        (routine chưa có luồng duyệt nên không lưu/chạy)."""
        context = self.platform.viewer(user)
        self.platform.authorize(context, action, ResourceType.ROUTINE, user, payload_digest=digest)
        return context

    def _execution_authority(self, user, row):
        context = self.platform.viewer(user)
        digest = self._digest("routine.execute", row)
        for action, kind, resource in [
            (Action.AGENT_EXECUTE, ResourceType.AGENT, row["agent_id"]),
            (Action.CONVERSATION_READ, ResourceType.CONVERSATION, user),
            (Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, user),
        ]:
            self.platform.authorize(context, action, kind, resource, payload_digest=digest)

    @staticmethod
    def _digest(operation, payload):
        return proposal_content_digest(action=operation, recipient_ref="routine",
            canonical_payload={key: value.isoformat() if isinstance(value, datetime) else value
                               for key, value in payload.items()})

    def _owned(self, conn, context, user, routine_id, *, lock=False):
        query = select(routines).where(routines.c.org_id == context.org_id,
            routines.c.routine_id == routine_id, routines.c.creator_id == user, routines.c.deleted_at.is_(None))
        if lock:
            query = query.with_for_update()
        row = conn.execute(query).mappings().one_or_none()
        if row is None:
            exists = conn.execute(select(routines.c.routine_id).where(
                routines.c.org_id == context.org_id, routines.c.routine_id == routine_id)).first()
            if exists is not None:
                # Routine của người khác: vẫn 404 để che sự tồn tại, nhưng audit deny membership.
                self.platform.audit_membership_denial(context, "routine_not_creator", resource_type="routine",
                                                      resource_id=routine_id)
            raise NotFound(routine_id)
        return dict(row)

    def _view(self, conn, row):
        last = conn.execute(select(routine_occurrences, turn_requests.c.run_id, runs.c.status.label("run_status")).outerjoin(
            turn_requests, (turn_requests.c.org_id == routine_occurrences.c.org_id) &
            (turn_requests.c.request_id == routine_occurrences.c.request_id)).outerjoin(runs,
            (runs.c.org_id == turn_requests.c.org_id) & (runs.c.run_id == turn_requests.c.run_id)).where(
            routine_occurrences.c.org_id == row["org_id"],
            routine_occurrences.c.routine_id == row["routine_id"]
        # "Gần nhất" theo `created_seq` (đơn điệu lúc insert), không theo đồng hồ DB (0017).
        ).order_by(routine_occurrences.c.created_seq.desc()).limit(1)).mappings().first()
        return RoutineView(routine_id=row["routine_id"], creator_ref=row["creator_id"],
            agent_id=row["agent_id"], task_content=row["task_content"], schedule=row["schedule"],
            timezone=row["timezone"], weekdays=list(row["weekdays"]) if row.get("weekdays") else None,
            enabled=row["enabled"], version=row["version"],
            conversation_id=row["conversation_id"],
            next_scheduled_at=row["next_scheduled_at"] if row["enabled"] else None,
            last_occurrence_at=(last["scheduled_at"] or last["created_at"]) if last else None,
            last_occurrence_status=(last["run_status"] or last["status"]) if last else None,
            last_run_id=last["run_id"] if last else None)

    def list(self, user, *, cursor=None, limit=None):
        context = self._authorize(user, Action.ROUTINE_READ)
        with self.engine.connect() as conn:
            rows = conn.execute(select(routines).where(routines.c.org_id == context.org_id,
                routines.c.creator_id == user, routines.c.deleted_at.is_(None))
                .order_by(routines.c.routine_id)).mappings().all()
            page = paginate_authorized(rows, kind="routines", cursor=cursor, limit=limit,
                key_of=lambda row: {"routine_id": row["routine_id"]})
            return RoutinePage(items=[self._view(conn, row) for row in page.items], next_cursor=page.next_cursor)

    def get(self, user, routine_id):
        context = self._authorize(user, Action.ROUTINE_READ)
        with self.engine.connect() as conn:
            return self._view(conn, self._owned(conn, context, user, routine_id))

    @staticmethod
    def _replay(conn, context, user, operation, key, digest):
        # Serialize cùng key kể cả create chưa có row; hash collision chỉ làm chậm, không đổi kết quả.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{context.org_id}:{user}:{operation}:{key}"})
        row = conn.execute(select(idempotency_keys).where(
            idempotency_keys.c.org_id == context.org_id, idempotency_keys.c.requester_id == user,
            idempotency_keys.c.operation == operation, idempotency_keys.c.idempotency_key == key)).mappings().first()
        if row and row["payload_digest"] != digest:
            raise Conflict("Idempotency-Key đã dùng với payload khác")
        return row["result_ref"] if row else None

    @staticmethod
    def _remember(conn, context, user, operation, key, digest, result):
        conn.execute(insert(idempotency_keys).values(org_id=context.org_id, requester_id=user,
            operation=operation, idempotency_key=key, payload_digest=digest,
            result_ref=result.model_dump(mode="json")))

    def _config_event(self, conn, row):
        append_event(conn, org_id=row["org_id"], aggregate_type="routine", aggregate_id=row["routine_id"],
            aggregate_version=row["version"], event_type="routine.changed",
            payload={"routine_id": row["routine_id"], "version": row["version"]},
            audience={"user_ids": [row["creator_id"]]}, correlation_id=uuid4().hex)

    def create(self, user, body: CreateRoutineCommand, key):
        data = body.model_dump()
        digest = self._digest("routine.create", data)
        context = self._authorize(user, Action.ROUTINE_CONFIGURE, digest=digest)
        self._execution_authority(user, data)
        with self.engine.begin() as conn:
            replay = self._replay(conn, context, user, "routine.create", key, digest)
            if replay:
                return RoutineView.model_validate(replay)
            routine_id, conversation_id = f"routine_{uuid4().hex}", f"conv_{uuid4().hex}"
            conn.execute(insert(conversations).values(conversation_id=conversation_id,
                org_id=context.org_id, created_by=user, target_agent_id=data["agent_id"]))
            row = conn.execute(insert(routines).values(routine_id=routine_id, org_id=context.org_id,
                creator_id=user, conversation_id=conversation_id, **data,
                next_scheduled_at=next_daily(data["schedule"], data["timezone"], self.clock(), data.get("weekdays"))
                    if data["enabled"] else None).returning(routines)).mappings().one()
            result = self._view(conn, row)
            self._config_event(conn, row)
            self._remember(conn, context, user, "routine.create", key, digest, result)
            return result

    def update(self, user, routine_id, body: UpdateRoutineCommand, key):
        digest = self._digest("routine.update", {"routine_id": routine_id, **body.model_dump(exclude_unset=True)})
        context = self._authorize(user, Action.ROUTINE_CONFIGURE, digest=digest)
        operation = f"routine.update:{routine_id}"
        with self.engine.begin() as conn:
            replay = self._replay(conn, context, user, operation, key, digest)
            row = self._owned(conn, context, user, routine_id, lock=True)
            if replay:
                self._execution_authority(user, row)
                return RoutineView.model_validate(replay)
            if row["version"] != body.expected_version:
                raise Conflict("Routine version đã thay đổi")
            changes = body.model_dump(exclude_unset=True, exclude={"expected_version"})
            merged = row | changes
            self._execution_authority(user, merged)
            if {"schedule", "timezone", "enabled", "weekdays"} & changes.keys():
                changes["next_scheduled_at"] = next_daily(merged["schedule"], merged["timezone"], self.clock(),
                                                          merged.get("weekdays")) if merged["enabled"] else None
            row = conn.execute(update(routines).where(routines.c.routine_id == routine_id).values(
                **changes, version=row["version"] + 1, updated_at=self.clock()).returning(routines)).mappings().one()
            result = self._view(conn, row)
            self._config_event(conn, row)
            self._remember(conn, context, user, operation, key, digest, result)
            return result

    def delete(self, user, routine_id, key):
        """Spec 063 §3 (C4): xóa mềm routine của chính user (quyền như tạo: `routine.configure`, có audit). Routine sinh từ
        trigger của Template không xóa ở đây (seed lại sẽ tạo lại): tắt bằng `update`."""
        from template.store import ROUTINE_ID_PREFIX as TEMPLATE_ROUTINE_PREFIX
        digest = self._digest("routine.delete", {"routine_id": routine_id})
        context = self._authorize(user, Action.ROUTINE_CONFIGURE, digest=digest)
        operation = f"routine.delete:{routine_id}"
        with self.engine.begin() as conn:
            replay = self._replay(conn, context, user, operation, key, digest)
            if replay:
                return RoutineView.model_validate(replay)
            row = self._owned(conn, context, user, routine_id, lock=True)
            if routine_id.startswith(TEMPLATE_ROUTINE_PREFIX):
                raise Conflict("Routine sinh từ trigger của Template: tắt routine thay vì xóa.")
            row = conn.execute(update(routines).where(routines.c.routine_id == routine_id).values(
                enabled=False, next_scheduled_at=None, deleted_at=self.clock(), version=row["version"] + 1,
                updated_at=self.clock()).returning(routines)).mappings().one()
            result = self._view(conn, row)
            self._config_event(conn, row)
            append_audit(conn, org_id=context.org_id, actor_id=user, event="routine.deleted", resource_type="routine",
                         resource_id=routine_id, decision="allow", agent_id=row["agent_id"], payload_digest=digest)
            self._remember(conn, context, user, operation, key, digest, result)
            return result

    def _enqueue(self, conn, row, occurrence_id, scheduled_at):
        """Occurrence + message + request + outbox cùng transaction; worker dùng queue sẵn có. Tenant đã chạm giới hạn
        request mỗi giờ (Spec 112 §7) → `RateLimited` trước khi ghi gì; khóa tenant lấy trước khóa conversation."""
        reserve_org_requests(conn, row["org_id"], 1)
        conversation_id = row["conversation_id"]
        if conversation_id is None:  # Routine lịch sử chưa có conversation; lazy migration.
            conversation_id = f"conv_{uuid4().hex}"
            conn.execute(insert(conversations).values(conversation_id=conversation_id,
                org_id=row["org_id"], created_by=row["creator_id"], target_agent_id=row["agent_id"]))
            conn.execute(update(routines).where(routines.c.routine_id == row["routine_id"]).values(conversation_id=conversation_id))
        conn.execute(select(conversations.c.conversation_id).where(
            conversations.c.conversation_id == conversation_id).with_for_update()).one()
        message_sequence = conn.execute(select(func.coalesce(func.max(messages.c.sequence), 0) + 1)
            .where(messages.c.conversation_id == conversation_id)).scalar_one()
        request_sequence = conn.execute(select(func.coalesce(func.max(turn_requests.c.enqueue_sequence), 0) + 1)
            .where(turn_requests.c.conversation_id == conversation_id)).scalar_one()
        request_id, message_id = f"req_{uuid4().hex}", f"msg_{uuid4().hex}"
        conn.execute(insert(messages).values(message_id=message_id, org_id=row["org_id"],
            conversation_id=conversation_id, sequence=message_sequence, author_ref=row["creator_id"],
            request_id=request_id, text=row["task_content"]))
        conn.execute(insert(turn_requests).values(request_id=request_id, org_id=row["org_id"],
            conversation_id=conversation_id, requester_id=row["creator_id"], message_id=message_id,
            target_agent_id=row["agent_id"], enqueue_sequence=request_sequence,
            # Spec 054 §1 (Q4): routine không có người tương tác nên luôn chạy `auto`.
            approval_mode="auto"))
        conn.execute(insert(routine_occurrences).values(occurrence_id=occurrence_id,
            org_id=row["org_id"], routine_id=row["routine_id"], scheduled_at=scheduled_at,
            trigger_kind="scheduled" if scheduled_at is not None else "manual", routine_version=row["version"],
            status="submitted", request_id=request_id))
        for aggregate, identity, event_type, payload in [
            ("message", message_id, "message.created", {"message_id": message_id, "sequence": message_sequence}),
            ("request", request_id, "request.status_changed", {"request_id": request_id, "status": "queued"}),
        ]:
            append_event(conn, org_id=row["org_id"], aggregate_type=aggregate, aggregate_id=identity,
                event_type=event_type, payload={"conversation_id": conversation_id, **payload},
                audience={"conversation_id": conversation_id}, correlation_id=occurrence_id)
        return RoutineTriggerReceipt(routine_id=row["routine_id"], trigger_id=occurrence_id,
            request_id=request_id, conversation_id=conversation_id, correlation_id=occurrence_id)

    def trigger(self, user, routine_id, key):
        digest = self._digest("routine.trigger", {"routine_id": routine_id})
        context = self._authorize(user, Action.ROUTINE_TRIGGER, digest=digest)
        operation = f"routine.trigger:{routine_id}"
        with self.engine.begin() as conn:
            replay = self._replay(conn, context, user, operation, key, digest)
            row = self._owned(conn, context, user, routine_id, lock=True)
            self._execution_authority(user, row)
            if replay:
                return RoutineTriggerReceipt.model_validate(replay)
            if self._agent_disabled(conn, row):
                from api.errors import ApiError
                raise ApiError(409, "agent_disabled", "Agent đang bị tắt; không nhận yêu cầu mới.")
            result = self._enqueue(conn, row, f"manual_{uuid4().hex}", None)
            self._remember(conn, context, user, operation, key, digest, result)
            return result

    @system_entry("scheduler: routine đến hạn của mọi org")
    def tick(self, now=None, *, org_id=None):
        """Minute đến hạn mới submit; missed ghi skipped, không tạo request chạy bù.

        Mỗi tick xử lý tối đa 100 routine × 31 occurrence cũ. Tick sau tiếp tục watermark,
        tránh downtime lâu khiến một transaction không giới hạn. Hai scheduler row-lock nhau.
        """
        now = now or self.clock()
        if now.tzinfo is None:
            raise ValueError("Scheduler cần aware timestamp")
        receipts = []
        with self.engine.begin() as conn:
            query = select(routines).where(routines.c.enabled.is_(True),
                (routines.c.next_scheduled_at <= now) | routines.c.next_scheduled_at.is_(None))
            if org_id is not None:
                query = query.where(routines.c.org_id == org_id)
            rows = conn.execute(query
                .order_by(routines.c.next_scheduled_at.asc().nullsfirst()).limit(100)
                .with_for_update(skip_locked=True)).mappings().all()
            for raw in rows:
                # Savepoint mỗi routine: một routine lỗi (dữ liệu hỏng, lỗi tạm thời) chỉ log và thử lại
                # ở tick sau, không rollback/chặn các routine khác trong cùng tick (B5).
                savepoint = conn.begin_nested()
                try:
                    with acting_in_org(raw["org_id"]):  # Spec 087 §7: người tạo routine có thể ở nhiều org
                        receipts.extend(self._tick_routine(conn, dict(raw), now))
                except Exception:
                    savepoint.rollback()
                    logger.exception("routine %s lỗi khi tick; thử lại ở tick sau", raw["routine_id"])
                else:
                    savepoint.commit()
        return receipts

    @staticmethod
    def _agent_disabled(conn, row) -> bool:
        from template.repository import disabled_agent_ids
        return row["agent_id"] in disabled_agent_ids(conn, row["org_id"])

    def _tick_routine(self, conn, row, now):
        """Occurrence đến hạn của một routine (trong savepoint của `tick`)."""
        receipts = []
        weekdays = row.get("weekdays")
        due = row["next_scheduled_at"] or next_daily(row["schedule"], row["timezone"], row["created_at"], weekdays)
        for _ in range(31):
            if due > now:
                break
            occurrence_id = f"scheduled_{uuid4().hex}"
            exists = conn.execute(select(routine_occurrences.c.occurrence_id).where(
                routine_occurrences.c.org_id == row["org_id"],
                routine_occurrences.c.routine_id == row["routine_id"],
                routine_occurrences.c.scheduled_at == due)).first()
            if not exists:
                occurrence_status = "skipped"
                if now < due + timedelta(minutes=1) and self._agent_disabled(conn, row):
                    # Trigger nhắm agent bị tắt (Spec 014 §3): bỏ qua occurrence, ghi audit.
                    append_audit(conn, org_id=row["org_id"], actor_id=row["creator_id"], event="routine.skipped",
                                 resource_type="routine", resource_id=row["routine_id"], decision="deny",
                                 agent_id=row["agent_id"], reason_code="agent_disabled")
                elif now < due + timedelta(minutes=1):
                    try:
                        self._authorize(row["creator_id"], Action.ROUTINE_TRIGGER,
                            digest=self._digest("routine.trigger", {"routine_id": row["routine_id"]}))
                        self._execution_authority(row["creator_id"], row)
                    except (Denied, PolicyNotFound):
                        # Org không còn Template hiện hành cũng fail closed như deny.
                        occurrence_status = "failed"
                    else:
                        try:
                            receipts.append(self._enqueue(conn, row, occurrence_id, due))
                            occurrence_status = "submitted"
                        except RateLimited as limited:
                            # Spec 112 §7: không chạy bù khi tenant hết suất request của giờ này.
                            append_audit(conn, org_id=row["org_id"], actor_id=row["creator_id"],
                                         event="routine.skipped", resource_type="routine",
                                         resource_id=row["routine_id"], decision="deny", agent_id=row["agent_id"],
                                         reason_code=limited.code)
                if occurrence_status != "submitted":
                    conn.execute(pg_insert(routine_occurrences).values(occurrence_id=occurrence_id,
                        org_id=row["org_id"], routine_id=row["routine_id"], scheduled_at=due,
                        routine_version=row["version"], trigger_kind="scheduled", status=occurrence_status)
                        .on_conflict_do_nothing(index_elements=["org_id", "routine_id", "scheduled_at"]))
            due = next_daily(row["schedule"], row["timezone"], due, weekdays)
        conn.execute(update(routines).where(routines.c.routine_id == row["routine_id"])
            .values(next_scheduled_at=due))
        return receipts
