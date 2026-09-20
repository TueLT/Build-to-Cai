import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, insert, select

from domain.canonical import content_digest, proposal_content_digest
from governance.approvals.handoff_gates import binding_gate
from governance.approvals.records import DispatchIntent, ProposalStatus
from harness.runtime.types import HandoffPayload, HandoffRequest
from persistence.approvals import ApprovalConflict, PgApprovalStore
from persistence.handoff import GateVerdict, PgHandoffPort
from persistence.schema import notifications, outbox_events, receipts, runs, tasks

NOW = datetime.now(UTC)
PAYLOAD = HandoffPayload(
    title="Chuyển việc nhân lực", summary="tóm tắt", requested_followup="xem xét", assignee_user_id="user-hr"
)


@pytest.fixture
def org():
    return f"org-ap-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def run_id(engine, org):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(
            insert(runs).values(
                run_id=run_id,
                org_id=org,
                initiator_id="user-ops",
                agent_id="agent-coord",
                execution_scope_ref="scope-1",
                objective="o",
                status="waiting_human",
                wait_reason="approval",
            )
        )
    return run_id


def make_proposal(store, org, run_id, revision=1, payload=None):
    body = (payload or PAYLOAD).model_dump(mode="json")
    digest = proposal_content_digest(action="create_hr_handoff", recipient_ref="user-hr", canonical_payload=body)
    return store.create_proposal(
        org_id=org,
        proposal_id=f"{run_id}/proposal",
        revision=revision,
        run_id=run_id,
        action="create_hr_handoff",
        recipient_ref="user-hr",
        approver_ref="user-ops",
        payload=body,
        content_digest=digest,
        expires_at=NOW + timedelta(hours=1),
    )


def test_decision_uses_expected_version_and_binding_gate_passes(engine, org, run_id):
    store = PgApprovalStore(engine)
    proposal = make_proposal(store, org, run_id)
    with pytest.raises(ApprovalConflict):
        store.append_decision(org, proposal.proposal_id, 1, "user-ops", "approve", proposal.version + 1)

    approved = store.append_decision(org, proposal.proposal_id, 1, "user-ops", "approve", proposal.version)
    assert approved.status is ProposalStatus.APPROVED
    with pytest.raises(ApprovalConflict):  # decision thứ hai cho cùng revision
        store.append_decision(org, proposal.proposal_id, 1, "user-ops", "reject", approved.version)

    payload = store.load_approved_payload(org, approved.payload_ref)
    intent = DispatchIntent(
        org_id=org,
        proposal_id=approved.proposal_id,
        revision=1,
        payload_digest=approved.content_digest,
        recipient_ref="user-hr",
    )
    result = binding_gate(approved, intent, payload, digest=content_digest, now=datetime.now(UTC))
    assert result.reason.value == "ok"


def test_new_revision_supersedes_pending_one(engine, org, run_id):
    store = PgApprovalStore(engine)
    first = make_proposal(store, org, run_id)
    make_proposal(store, org, run_id, revision=2, payload=PAYLOAD.model_copy(update={"title": "Sửa tiêu đề"}))
    assert store.get_proposal(org, first.proposal_id, 1).status is ProposalStatus.SUPERSEDED
    with pytest.raises(LookupError):
        store.load_approved_payload(org, first.payload_ref)


def handoff_request(run_id):
    return HandoffRequest(
        effect_key=f"{run_id}/proposal/r1/create_hr_handoff",
        proposal_id=f"{run_id}/proposal",
        proposal_revision=1,
        run_id=run_id,
        source_task_id=None,
        recipient_ref="user-hr",
        payload=PAYLOAD,
    )


def counts(engine, org):
    with engine.connect() as conn:
        return tuple(
            conn.execute(select(func.count()).select_from(t).where(t.c.org_id == org)).scalar()
            for t in (tasks, notifications, receipts)
        )


def always(conn, ctx):
    return GateVerdict(passed=True)


def test_handoff_commits_everything_once(engine, org, run_id):
    make_proposal(PgApprovalStore(engine), org, run_id)
    port = PgHandoffPort(engine, gates=always)
    first = port.create_hr_handoff(handoff_request(run_id))
    again = port.create_hr_handoff(handoff_request(run_id))

    assert first.status == "succeeded" and again == first
    assert counts(engine, org) == (1, 1, 1)
    with engine.connect() as conn:
        types = sorted(
            conn.execute(select(outbox_events.c.event_type).where(outbox_events.c.org_id == org)).scalars()
        )
        task = conn.execute(select(tasks).where(tasks.c.task_id == first.task_ref)).one()
    assert types == ["handoff.status_changed", "notification.created", "task.created"]
    assert task.status == "open" and task.assignee_ref == "user-hr"  # task HR giữ open (P01.4)


def test_concurrent_handoffs_create_one_task(engine, org, run_id):
    make_proposal(PgApprovalStore(engine), org, run_id)
    port = PgHandoffPort(engine, gates=always)
    results, barrier = [], threading.Barrier(6)

    def call():
        barrier.wait()
        results.append(port.create_hr_handoff(handoff_request(run_id)))

    threads = [threading.Thread(target=call) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 6
    assert len({r.task_ref for r in results}) == 1
    assert counts(engine, org) == (1, 1, 1)


def test_gate_failure_creates_nothing_then_succeeds_after_access_granted(engine, org, run_id):
    make_proposal(PgApprovalStore(engine), org, run_id)
    access = {"granted": False}

    def gates(conn, ctx):
        return GateVerdict(passed=access["granted"], reason="recipient_access_missing")

    port = PgHandoffPort(engine, gates=gates)
    blocked = port.create_hr_handoff(handoff_request(run_id))
    assert blocked.status == "waiting_access" and blocked.task_ref is None
    assert counts(engine, org) == (0, 0, 0)

    access["granted"] = True
    done = port.create_hr_handoff(handoff_request(run_id))
    assert done.status == "succeeded" and done.handoff_id == blocked.handoff_id
    assert counts(engine, org) == (1, 1, 1)


def test_handoff_rolls_back_when_gate_raises(engine, org, run_id):
    make_proposal(PgApprovalStore(engine), org, run_id)

    def exploding(conn, ctx):
        raise RuntimeError("policy repository down")

    port = PgHandoffPort(engine, gates=exploding)
    with pytest.raises(RuntimeError):
        port.create_hr_handoff(handoff_request(run_id))
    assert counts(engine, org) == (0, 0, 0)
