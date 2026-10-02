"""Audit metadata bền; không lưu prompt, payload, credential hay nội dung nguồn."""

import uuid

from sqlalchemy import Connection, Engine, insert, select

from governance.auth.decision import ApprovalRequirement

from persistence.schema import audit_events, runs


def append_audit(conn: Connection, *, org_id: str, actor_id: str, event: str,
                 resource_type: str, resource_id: str, decision: str,
                 run_id: str | None = None, agent_id: str | None = None,
                 policy_version: str | None = None, reason_code: str | None = None,
                 payload_digest: str | None = None, decision_id: str | None = None,
                 call_id: str | None = None, connector: str | None = None,
                 target_origin: str | None = None, duration_ms: int | None = None,
                 subject_id: str | None = None) -> None:
    """Caller truyền transaction của effect; lỗi ghi audit phải rollback cả effect."""
    conn.execute(insert(audit_events).values(
        event_id=f"audit_{uuid.uuid4().hex}", org_id=org_id, actor_id=actor_id,
        event=event, resource_type=resource_type, resource_id=resource_id,
        decision=decision, run_id=run_id, agent_id=agent_id,
        policy_version=policy_version, reason_code=reason_code,
        payload_digest=payload_digest, decision_id=decision_id,
        call_id=call_id, connector=connector, target_origin=target_origin, duration_ms=duration_ms,
        subject_id=subject_id,
    ))


TOOL_CALL_EVENT = "tool_call"


class PgToolCallAudit:
    """Ghi audit `tool_call` bắt buộc cho mỗi lần qua gate tool connector (Spec 012 §4.8).

    Actor là requester của run (addendum P-A5: kể cả khi credential là của deployment). Dòng chỉ có
    ID, digest args, kết quả, thời lượng, origin server: không nội dung trả về, không credential. Lỗi
    ghi raise để kết quả tool không đi tiếp khi thiếu bằng chứng audit.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def __call__(self, record) -> None:
        with self._engine.begin() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id).where(runs.c.run_id == record.run_id)).one()
            append_audit(conn, org_id=run.org_id, actor_id=run.initiator_id, event=TOOL_CALL_EVENT,
                         resource_type="tool", resource_id=record.tool_id, decision=record.decision,
                         run_id=record.run_id, agent_id=record.agent_id, reason_code=record.result,
                         payload_digest=record.args_digest, call_id=record.call_id, connector=record.connector,
                         target_origin=record.server_origin or None, duration_ms=record.duration_ms,
                         subject_id=getattr(record, "subject_id", None))


# `principal_unknown`: danh tính không resolve được thì cũng không biết org; audit ghi org giả này.
UNKNOWN_ORG_ID = "_unknown"
# Giới hạn độ dài ID do client khai (header danh tính, ID trong path) khi ghi audit.
MAX_AUDIT_REF_CHARS = 256


class PgAuditSink:
    """Connection-bound cho effect; engine-bound cho kiểm quyền trước read/command.

    Lỗi DB không được nuốt: request dừng, không trả dữ liệu khi thiếu bằng chứng audit.
    """

    def __init__(self, database: Engine | Connection):
        self.database = database

    def record_read(self, context, action, resource, decision):
        self.record_authorization(context, action, resource, decision)

    def record_effect_intent(self, context, action, resource, decision, payload_digest):
        if not isinstance(self.database, Connection):
            raise ValueError("Effect audit phải dùng cùng transaction với effect")
        self._record(self.database, context, action, resource, decision, payload_digest, "effect.intent")

    def record_denial(self, *, org_id: str, actor_id: str, event: str, resource_type: str, resource_id: str,
                      reason_code: str, run_id: str | None = None, agent_id: str | None = None) -> None:
        """Deny ngoài evaluator (membership của record, danh tính không resolve được).

        Chỉ ghi ID + lý do; không ghi nội dung record (ai sở hữu, payload) để audit không lộ thêm gì.
        """
        values = dict(org_id=org_id, actor_id=actor_id[:MAX_AUDIT_REF_CHARS], event=event,
                      resource_type=resource_type, resource_id=resource_id[:MAX_AUDIT_REF_CHARS],
                      decision="deny", reason_code=reason_code, run_id=run_id, agent_id=agent_id)
        if isinstance(self.database, Connection):
            append_audit(self.database, **values)
        else:
            with self.database.begin() as conn:
                append_audit(conn, **values)

    def record_authorization(self, context, action, resource, decision, payload_digest=None):
        if isinstance(self.database, Connection):
            self._record(self.database, context, action, resource, decision, payload_digest, "authorization")
        else:
            with self.database.begin() as conn:
                self._record(conn, context, action, resource, decision, payload_digest, "authorization")

    @staticmethod
    def _record(conn, context, action, resource, decision, payload_digest, kind):
        # Allow kèm approval rule vẫn là allow của policy; reason ghi rõ để audit phân biệt với
        # allow thường (caller không có luồng duyệt sẽ không thực hiện action).
        reason = ("approval_required" if decision.allowed and decision.approval is ApprovalRequirement.REQUIRED
                  else decision.reason_code.value)
        append_audit(conn, org_id=context.org_id, actor_id=context.initiator_user_id,
            event=f"{kind}:{action}", resource_type=resource.resource_type.value,
            resource_id=resource.resource_id, decision=decision.authorization.value,
            run_id=context.run_id, agent_id=context.actor_agent_id,
            policy_version=decision.policy_version, reason_code=reason,
            payload_digest=payload_digest, decision_id=decision.decision_id)


class AuditedAuthorizer:
    """Giữ evaluator thuần; lưu từng decision trong transaction hiện tại."""

    def __init__(self, authorizer, conn):
        self.authorizer = authorizer
        self.sink = PgAuditSink(conn)

    def authorize(self, context, action, resource, payload_digest=None):
        decision = self.authorizer.authorize(context, action, resource, payload_digest)
        self.sink.record_authorization(context, action, resource, decision, payload_digest)
        return decision
