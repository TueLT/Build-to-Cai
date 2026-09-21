"""Audit metadata không lưu content; lỗi sink rollback handoff."""
import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError

from persistence.audit import append_audit
from persistence.schema import audit_events, tasks
from persistence.handoff import PgHandoffPort, GateVerdict
from harness.runtime.types import HandoffRequest
from test_approvals_and_handoff import org, people, run_id, make_proposal, PAYLOAD
from persistence.approvals import PgApprovalStore


def test_audit_is_append_only(engine):
    with engine.begin() as conn:
        append_audit(conn, org_id="audit-org", actor_id="audit-human", event="read",
            resource_type="source", resource_id="source-1", decision="deny")
    for statement in ("UPDATE audit_events SET decision='allow' WHERE org_id='audit-org'",
                      "DELETE FROM audit_events WHERE org_id='audit-org'"):
        with pytest.raises(DBAPIError, match="append-only"):
            with engine.begin() as conn:
                conn.execute(text(statement))


def test_approval_and_handoff_audit_transaction(engine, org, people, run_id, monkeypatch):
    store = PgApprovalStore(engine)
    proposal = make_proposal(store, org, run_id, people)
    store.append_decision(org, proposal.proposal_id, 1, people["ops"], "approve", proposal.version)
    request = HandoffRequest(run_id=run_id, effect_key=f"{run_id}:effect",
        proposal_id=proposal.proposal_id, proposal_revision=1,
        recipient_ref=people["hr"], payload=PAYLOAD, source_task_id=None)
    port = PgHandoffPort(engine, gates=lambda conn, ctx: GateVerdict(passed=True))
    def fail(*args, **kwargs):
        raise RuntimeError("audit unavailable")
    with monkeypatch.context() as patch:
        patch.setattr("persistence.handoff.append_audit", fail)
        with pytest.raises(RuntimeError, match="audit unavailable"):
            port.create_hr_handoff(request)
    with engine.connect() as conn:
        assert not conn.execute(select(tasks).where(tasks.c.org_id == org)).first()
    first = port.create_hr_handoff(request)
    assert port.create_hr_handoff(request).task_ref == first.task_ref
    with engine.connect() as conn:
        events = conn.execute(select(audit_events).where(audit_events.c.org_id == org)).mappings().all()
    # SELECT không ORDER BY không bảo đảm thứ tự; kiểm đủ đúng hai event, không trùng.
    assert sorted(e["event"] for e in events) == ["approval.decided", "handoff.intent"]
    assert all(e["payload_digest"] for e in events)
    assert PAYLOAD.summary not in str(events)


from test_basic_chat import chat
from governance.auth.actions import Action, ResourceType
from task_services.platform import Denied


def test_denied_authorization_is_recorded_without_content(chat):
    context = chat.services.viewer(chat.owner)
    with pytest.raises(Denied):
        chat.services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, "ungranted-source")
    with chat.engine.connect() as conn:
        row = conn.execute(select(audit_events).where(audit_events.c.org_id == chat.org,
            audit_events.c.resource_id == "ungranted-source")).mappings().one()
    assert row["decision"] == "deny" and row["policy_version"]
    assert row["actor_id"] == chat.owner
    assert row["payload_digest"] is None
