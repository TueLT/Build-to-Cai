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
from persistence.schema import execution_scopes, notifications, outbox_events, principals, receipts, runs, tasks

NOW = datetime.now(UTC)
PAYLOAD = HandoffPayload(
    title="Chuyển việc nhân lực", summary="tóm tắt", requested_followup="xem xét", assignee_user_id="user-hr"
)


@pytest.fixture
def org():
    return f"org-ap-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def people(org):
    """ID principal là opaque toàn cục nên mỗi org dùng ID riêng."""
    return {"ops": f"{org}-ops", "hr": f"{org}-hr", "agent": f"{org}-coord"}


@pytest.fixture
def run_id(engine, org, people):
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        for principal_id, kind in ((people["ops"], "user"), (people["hr"], "user"), (people["agent"], "agent")):
            conn.execute(
                insert(principals).values(
                    principal_id=principal_id,
                    org_id=org,
                    kind=kind,
                    display_name=principal_id,
                )
            )
        conn.execute(
            insert(execution_scopes).values(
                scope_ref=f"scope-{run_id}", org_id=org, initiator_user_id=people["ops"]
            )
        )
        conn.execute(
            insert(runs).values(
                run_id=run_id,
                org_id=org,
                initiator_id=people["ops"],
                agent_id=people["agent"],
                execution_scope_ref=f"scope-{run_id}",
                objective="o",
                status="waiting_human",
                wait_reason="approval",
            )
        )
    return run_id


def make_proposal(store, org, run_id, people, revision=1, payload=None):
    body = (payload or PAYLOAD).model_dump(mode="json")
    digest = proposal_content_digest(
        action="create_hr_handoff", recipient_ref=people["hr"], canonical_payload=body
    )
    return store.create_proposal(
        org_id=org,
        proposal_id=f"{run_id}:proposal",
        revision=revision,
        run_id=run_id,
        action="create_hr_handoff",
        recipient_ref=people["hr"],
        approver_ref=people["ops"],
        payload=body,
        content_digest=digest,
        expires_at=NOW + timedelta(hours=1),
    )


def test_decision_uses_expected_version_and_binding_gate_passes(engine, org, run_id, people):
    store = PgApprovalStore(engine)
    proposal = make_proposal(store, org, run_id, people)
    with pytest.raises(ApprovalConflict):
        store.append_decision(org, proposal.proposal_id, 1, people["ops"], "approve", proposal.version + 1)

    approved = store.append_decision(org, proposal.proposal_id, 1, people["ops"], "approve", proposal.version)
    assert approved.status is ProposalStatus.APPROVED
    with pytest.raises(ApprovalConflict):  # decision thứ hai cho cùng revision
        store.append_decision(org, proposal.proposal_id, 1, people["ops"], "reject", approved.version)

    payload = store.load_approved_payload(org, approved.payload_ref)
    intent = DispatchIntent(
        org_id=org,
        proposal_id=approved.proposal_id,
        revision=1,
        payload_digest=approved.content_digest,
        recipient_ref=people["hr"],
    )
    result = binding_gate(approved, intent, payload, digest=content_digest, now=datetime.now(UTC))
    assert result.reason.value == "ok"


def test_new_revision_supersedes_pending_one(engine, org, run_id, people):
    store = PgApprovalStore(engine)
    first = make_proposal(store, org, run_id, people)
    make_proposal(store, org, run_id, people, revision=2, payload=PAYLOAD.model_copy(update={"title": "Sửa tiêu đề"}))
    assert store.get_proposal(org, first.proposal_id, 1).status is ProposalStatus.SUPERSEDED
    with pytest.raises(LookupError):
        store.load_approved_payload(org, first.payload_ref)


def handoff_request(run_id, people):
    return HandoffRequest(
        effect_key=f"{run_id}:proposal:r1:create_hr_handoff",
        proposal_id=f"{run_id}:proposal",
        proposal_revision=1,
        run_id=run_id,
        source_task_id=None,
        recipient_ref=people["hr"],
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


def test_handoff_commits_everything_once(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    port = PgHandoffPort(engine, gates=always)
    first = port.create_hr_handoff(handoff_request(run_id, people))
    again = port.create_hr_handoff(handoff_request(run_id, people))

    assert first.status == "succeeded" and again == first
    assert counts(engine, org) == (1, 1, 1)
    with engine.connect() as conn:
        types = sorted(
            conn.execute(select(outbox_events.c.event_type).where(outbox_events.c.org_id == org)).scalars()
        )
        task = conn.execute(select(tasks).where(tasks.c.task_id == first.task_ref)).one()
    assert types == ["handoff.status_changed", "notification.created", "task.created"]
    assert task.status == "open" and task.assignee_ref == people["hr"]  # task HR giữ open (P01.4)


def test_concurrent_handoffs_create_one_task(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    port = PgHandoffPort(engine, gates=always)
    results, barrier = [], threading.Barrier(6)

    def call():
        barrier.wait()
        results.append(port.create_hr_handoff(handoff_request(run_id, people)))

    threads = [threading.Thread(target=call) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 6
    assert len({r.task_ref for r in results}) == 1
    assert counts(engine, org) == (1, 1, 1)


def test_gate_failure_creates_nothing_then_succeeds_after_access_granted(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    access = {"granted": False}

    def gates(conn, ctx):
        return GateVerdict(passed=access["granted"], reason="recipient_access_missing")

    port = PgHandoffPort(engine, gates=gates)
    blocked = port.create_hr_handoff(handoff_request(run_id, people))
    assert blocked.status == "waiting_access" and blocked.task_ref is None
    assert counts(engine, org) == (0, 0, 0)

    access["granted"] = True
    done = port.create_hr_handoff(handoff_request(run_id, people))
    assert done.status == "succeeded" and done.handoff_id == blocked.handoff_id
    assert counts(engine, org) == (1, 1, 1)


def test_handoff_rolls_back_when_gate_raises(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)

    def exploding(conn, ctx):
        raise RuntimeError("policy repository down")

    port = PgHandoffPort(engine, gates=exploding)
    with pytest.raises(RuntimeError):
        port.create_hr_handoff(handoff_request(run_id, people))
    assert counts(engine, org) == (0, 0, 0)
