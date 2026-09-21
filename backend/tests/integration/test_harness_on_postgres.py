"""Hero flow của harness chạy trên PostgreSQL: store thật + PostgresSaver + HandoffPort thật.

Model/metrics/knowledge vẫn là fake (FIXTURE) của test unit; chỉ persistence là thật.
Binding gate là gate thật của governance, đọc proposal/payload từ PostgreSQL.
"""

import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
import test_harness_topology as topo  # noqa: E402

from domain.canonical import content_digest, proposal_content_digest  # noqa: E402
from governance.approvals.handoff_gates import GateOutcome, binding_gate  # noqa: E402
from governance.approvals.records import DispatchIntent  # noqa: E402
from harness.runtime.types import DecisionInput  # noqa: E402
from persistence.approvals import PgApprovalStore, PgProposalRecorder  # noqa: E402
from persistence.checkpoint import postgres_checkpointer  # noqa: E402
from persistence.handoff import GateVerdict, PgHandoffPort  # noqa: E402
from persistence.harness_stores import PgAssignmentStore, PgRunStore  # noqa: E402
from persistence.schema import (  # noqa: E402
    conversations,
    effects,
    execution_scopes,
    principals,
    receipts,
    tasks,
)

# Giá trị chỉ dùng trong test; approval TTL thật là cấu hình T08 chưa chốt.
TEST_APPROVAL_TTL = timedelta(hours=1)


@pytest.fixture
def checkpointer(database_url):
    with postgres_checkpointer(database_url) as saver:
        yield saver


@pytest.fixture(autouse=True)
def fixture_task(engine):
    # Run của test unit trỏ task_id="FIXTURE_task" và các scope FIXTURE_*; FK yêu cầu chúng tồn tại.
    with engine.begin() as conn:
        if conn.execute(select(tasks.c.task_id).where(tasks.c.task_id == "FIXTURE_task")).first():
            return
        for principal_id, kind in (
            (topo.FIXTURE_INITIATOR, "user"),
            (topo.COORDINATOR, "agent"),
            (topo.SHAREPOINT, "agent"),
            (topo.KB, "agent"),
            ("user-hr", "user"),
        ):
            # ID principal là opaque toàn cục; module test khác có thể đã tạo cùng agent.
            conn.execute(
                pg_insert(principals)
                .values(principal_id=principal_id, org_id=topo.ORG, kind=kind, display_name=principal_id)
                .on_conflict_do_nothing(index_elements=["principal_id"])
            )
        for scope_ref in ("FIXTURE_scope", "FIXTURE_scope_metrics", "FIXTURE_scope_kb"):
            conn.execute(
                insert(execution_scopes).values(
                    scope_ref=scope_ref, org_id=topo.ORG, initiator_user_id=topo.FIXTURE_INITIATOR
                )
            )
        conn.execute(
            insert(conversations).values(
                conversation_id="FIXTURE_conv", org_id=topo.ORG, created_by="u", target_agent_id=topo.COORDINATOR
            )
        )
        conn.execute(
            insert(tasks).values(
                task_id="FIXTURE_task",
                org_id=topo.ORG,
                requester_id=topo.FIXTURE_INITIATOR,
                assignee_ref=topo.COORDINATOR,
                objective="FIXTURE điều tra",
            )
        )


def binding_only_gates(approvals: PgApprovalStore):
    """Chỉ gate binding (caller/recipient gate cần context resolver, thuộc task worker)."""

    def gates(conn, ctx):
        request = ctx.request
        proposal = approvals.get_proposal(ctx.org_id, request.proposal_id, request.proposal_revision)
        if proposal is None:
            return GateVerdict(passed=False, status="failed", reason="proposal_missing")
        try:
            approved_payload = approvals.load_approved_payload(ctx.org_id, proposal.payload_ref)
        except LookupError:
            return GateVerdict(passed=False, status="failed", reason="proposal_not_approved")
        intent = DispatchIntent(
            org_id=ctx.org_id,
            proposal_id=request.proposal_id,
            revision=request.proposal_revision,
            payload_digest=proposal_content_digest(
                action=proposal.action,
                recipient_ref=request.recipient_ref,
                canonical_payload=request.payload.model_dump(mode="json"),
            ),
            recipient_ref=request.recipient_ref,
        )
        result = binding_gate(proposal, intent, approved_payload, digest=content_digest, now=datetime.now(UTC))
        if result.outcome is not GateOutcome.PASS:
            return GateVerdict(passed=False, status="failed", reason=result.reason.value)
        return GateVerdict(passed=True)

    return gates


def pg_harness(engine, checkpointer):
    approvals = PgApprovalStore(engine)
    return topo.make_harness(
        handoff=PgHandoffPort(engine, gates=binding_only_gates(approvals)),
        runs=PgRunStore(engine),
        assignments=PgAssignmentStore(engine),
        proposals=PgProposalRecorder(approvals, approval_ttl=TEST_APPROVAL_TTL),
        checkpointer=checkpointer,
        new_id=lambda prefix: f"{prefix}_{uuid.uuid4().hex}",
    )


def approve_in_governance(engine, run):
    """Việc của tầng API: ghi decision với identity approver đã xác thực."""
    store = PgApprovalStore(engine)
    proposal = store.get_proposal(run.org_id, run.proposal["proposal_id"], run.proposal["revision"])
    store.append_decision(
        run.org_id, proposal.proposal_id, proposal.revision, run.initiator_id, "approve", proposal.version
    )


def test_hero_flow_persists_and_resumes_in_a_fresh_process(engine, checkpointer):
    h = pg_harness(engine, checkpointer)
    parent = topo.run_to_approval(h)
    assert parent.status == "waiting_human" and parent.initiator_id == topo.FIXTURE_INITIATOR
    children = h.assignments.list_for_parent(parent.run_id)
    assert len(children) == 2 and all(a.status == "completed" for a in children)
    for child in children:
        assert h.runs.get(child.child_run_id).initiator_id == topo.FIXTURE_INITIATOR
    stored = PgApprovalStore(engine).get_proposal(parent.org_id, parent.proposal["proposal_id"], 1)
    assert stored is not None and stored.status.value == "pending"

    approve_in_governance(engine, parent)
    # "Process mới": graph, coordinator, store dựng lại; state chỉ lấy từ PostgreSQL.
    fresh = pg_harness(engine, checkpointer)
    approve = DecisionInput(choice="approve", proposal_revision=1)
    done = fresh.coordinator.decide(parent.run_id, approve)
    again = fresh.coordinator.decide(parent.run_id, approve)

    assert done.status == "succeeded" and done.output["handoff"] == "transferred"
    assert again == done
    with engine.connect() as conn:
        hr_tasks = conn.execute(
            select(func.count()).where(tasks.c.task_id == done.output["task_ref"], tasks.c.status == "open")
        ).scalar()
    assert hr_tasks == 1


def test_resume_without_governance_decision_creates_no_hr_task(engine, checkpointer):
    h = pg_harness(engine, checkpointer)
    parent = topo.run_to_approval(h)

    done = h.coordinator.decide(parent.run_id, DecisionInput(choice="approve", proposal_revision=1))

    assert done.status == "failed" and done.failure["code"] == "handoff_not_succeeded"
    with engine.connect() as conn:
        effect = conn.execute(select(effects).where(effects.c.run_id == parent.run_id)).one()
        receipt_count = conn.execute(
            select(func.count()).select_from(receipts).where(receipts.c.effect_key == effect.effect_key)
        ).scalar()
    assert effect.status == "failed" and effect.failure_code == "proposal_not_approved"
    assert receipt_count == 0  # không có task/notification HR nào được commit


def test_reject_persists_without_handoff(engine, checkpointer):
    h = pg_harness(engine, checkpointer)
    parent = topo.run_to_approval(h)
    store = PgApprovalStore(engine)
    proposal = store.get_proposal(parent.org_id, parent.proposal['proposal_id'], 1)
    store.append_decision(parent.org_id, proposal.proposal_id, 1, parent.initiator_id,
                          'reject', proposal.version)
    done = h.coordinator.decide(parent.run_id, DecisionInput(choice='reject', proposal_revision=1))
    assert done.status == 'succeeded' and done.output['handoff'] == 'not_transferred'
    with engine.connect() as conn:
        assert conn.execute(select(effects).where(effects.c.run_id == parent.run_id)).first() is None


def test_revise_requires_new_approval_before_handoff(engine, checkpointer):
    from persistence.schema import notifications
    h = pg_harness(engine, checkpointer)
    parent = topo.run_to_approval(h)
    store = PgApprovalStore(engine)
    proposal = store.get_proposal(parent.org_id, parent.proposal['proposal_id'], 1)
    comment = 'FIXTURE sửa tiêu đề'
    store.append_decision(parent.org_id, proposal.proposal_id, 1, parent.initiator_id,
                          'revise', proposal.version, comment)
    revised = h.coordinator.decide(parent.run_id,
        DecisionInput(choice='revise', proposal_revision=1, comment=comment))
    assert revised.status == 'waiting_human' and revised.proposal['revision'] == 2
    with engine.connect() as conn:
        assert conn.execute(select(effects).where(effects.c.run_id == parent.run_id)).first() is None
        pending = conn.execute(select(notifications).where(
            notifications.c.target_ref == proposal.proposal_id)).all()
        assert len(pending) == 2
    approve_in_governance(engine, revised)
    fresh = pg_harness(engine, checkpointer)
    done = fresh.coordinator.decide(parent.run_id, DecisionInput(choice='approve', proposal_revision=2))
    assert done.status == 'succeeded' and done.output['handoff'] == 'transferred'
    with engine.connect() as conn:
        effect = conn.execute(select(effects).where(effects.c.run_id == parent.run_id)).one()
        assert effect.proposal_revision == 2
