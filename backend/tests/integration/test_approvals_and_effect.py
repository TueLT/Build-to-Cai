import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, insert, select

from domain.canonical import content_digest, proposal_content_digest
from governance.approvals.effect_gates import binding_gate
from governance.approvals.records import DispatchIntent, ProposalStatus
from harness.runtime.types import EffectPayload, EffectRequest
from persistence.approvals import ApprovalConflict, PgApprovalStore
from persistence.effect import GateVerdict, PgEffectPort
from persistence.schema import execution_scopes, notifications, outbox_events, principals, proposals, receipts, runs, tasks
from persistence.tenancy import in_current_scope

NOW = datetime.now(UTC)
PAYLOAD = EffectPayload(
    title="Chuyển việc nhân lực", summary="tóm tắt", requested_followup="xem xét"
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
        action="assign_task", recipient_ref=people["hr"], canonical_payload=body
    )
    return store.create_proposal(
        org_id=org,
        proposal_id=f"{run_id}:proposal",
        revision=revision,
        run_id=run_id,
        action="assign_task",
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


def test_decision_marks_its_approval_notification_read(engine, org, run_id, people):
    """Plan UI/UX 14/10 (T5): yêu cầu đã có quyết định thì thông báo "Cần duyệt" của nó không còn là việc cần làm."""
    store = PgApprovalStore(engine)
    proposal = make_proposal(store, org, run_id, people)

    def unread():
        with engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(notifications).where(
                notifications.c.org_id == org, notifications.c.target_ref == proposal.proposal_id,
                notifications.c.read_at.is_(None))).scalar_one()

    assert unread() == 1
    store.append_decision(org, proposal.proposal_id, 1, people["ops"], "approve", proposal.version)
    assert unread() == 0
    with engine.connect() as conn:
        summary = conn.execute(select(notifications.c.summary).where(
            notifications.c.org_id == org, notifications.c.target_ref == proposal.proposal_id)).scalar_one()
    assert summary.startswith("Đã quyết định: ") and "Cần duyệt" not in summary


def test_new_revision_supersedes_pending_one(engine, org, run_id, people):
    store = PgApprovalStore(engine)
    first = make_proposal(store, org, run_id, people)
    make_proposal(store, org, run_id, people, revision=2, payload=PAYLOAD.model_copy(update={"title": "Sửa tiêu đề"}))
    assert store.get_proposal(org, first.proposal_id, 1).status is ProposalStatus.SUPERSEDED
    with pytest.raises(LookupError):
        store.load_approved_payload(org, first.payload_ref)


def effect_request(run_id, people):
    return EffectRequest(
        effect_key=f"{run_id}:proposal:r1:assign_task",
        effect_type="assign_task",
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


def test_effect_commits_everything_once(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    port = PgEffectPort(engine, gates=always)
    first = port.apply(effect_request(run_id, people))
    again = port.apply(effect_request(run_id, people))

    assert first.status == "succeeded" and again == first
    assert counts(engine, org) == (1, 2, 1)  # một approval notification + một HR notification
    with engine.connect() as conn:
        types = sorted(
            conn.execute(select(outbox_events.c.event_type).where(outbox_events.c.org_id == org)).scalars()
        )
        task = conn.execute(select(tasks).where(tasks.c.task_id == first.task_ref)).one()
    assert types == ["approval.requested", "effect.status_changed", "notification.created", "notification.created", "task.created"]
    assert task.status == "open" and task.assignee_ref == people["hr"]  # task HR giữ open (P01.4)


def test_concurrent_effects_create_one_task(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    port = PgEffectPort(engine, gates=always)
    results, barrier = [], threading.Barrier(6)

    def call():
        barrier.wait()
        results.append(port.apply(effect_request(run_id, people)))

    threads = [threading.Thread(target=in_current_scope(call)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 6
    assert len({r.task_ref for r in results}) == 1
    assert counts(engine, org) == (1, 2, 1)


def test_concurrent_effect_inserts_all_get_the_committed_receipt(engine, org, run_id, people):
    """Spec 017 mục 5: `effect_key` nằm trong cả PK lẫn unique `(org_id, effect_key)`. Conflict qua
    arbiter composite không được lọt ra thành IntegrityError; mọi caller nhận cùng receipt.

    Race giữa hai arbiter rất hẹp nên không tái hiện chắc chắn bằng thread; test khóa thêm dạng SQL:
    insert effect phải là `ON CONFLICT DO NOTHING` không chỉ định target (mọi unique conflict).
    """
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    port = PgEffectPort(engine, gates=always)
    statements: list[str] = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("INSERT INTO EFFECTS"):
            statements.append(" ".join(statement.split()).upper())

    event.listen(engine, "before_cursor_execute", capture)
    try:
        port.apply(effect_request(run_id, people))
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(statements) == 1 and statements[0].endswith("ON CONFLICT DO NOTHING")

    rounds, callers = 8, 12
    for round_no in range(rounds):
        request = effect_request(run_id, people).model_copy(
            update={"effect_key": f"{run_id}:proposal:r1:assign_task:{round_no}"})
        results, errors, barrier = [], [], threading.Barrier(callers)

        def call():
            try:
                barrier.wait()
                results.append(port.apply(request))
            except Exception as exc:  # báo ở assert bên dưới
                errors.append(exc)

        threads = [threading.Thread(target=in_current_scope(call)) for _ in range(callers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []
        assert len(results) == callers and len({(r.effect_id, r.task_ref) for r in results}) == 1
    assert counts(engine, org) == (rounds + 1, rounds + 2, rounds + 1)


def test_gate_failure_creates_nothing_then_succeeds_after_access_granted(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)
    access = {"granted": False}

    def gates(conn, ctx):
        return GateVerdict(passed=access["granted"], reason="recipient_access_missing")

    port = PgEffectPort(engine, gates=gates)
    blocked = port.apply(effect_request(run_id, people))
    assert blocked.status == "waiting_access" and blocked.task_ref is None
    assert counts(engine, org) == (0, 1, 0)  # chỉ notification cho approver, chưa có HR effect

    access["granted"] = True
    done = port.apply(effect_request(run_id, people))
    assert done.status == "succeeded" and done.effect_id == blocked.effect_id
    assert counts(engine, org) == (1, 2, 1)


def test_effect_rolls_back_when_gate_raises(engine, org, run_id, people):
    make_proposal(PgApprovalStore(engine), org, run_id, people)

    def exploding(conn, ctx):
        raise RuntimeError("policy repository down")

    port = PgEffectPort(engine, gates=exploding)
    with pytest.raises(RuntimeError):
        port.apply(effect_request(run_id, people))
    assert counts(engine, org) == (0, 1, 0)


def test_proposal_replay_and_revision_notify_only_approver(engine, org, run_id, people):
    store = PgApprovalStore(engine)
    first = make_proposal(store, org, run_id, people)
    make_proposal(store, org, run_id, people)
    make_proposal(store, org, run_id, people, revision=2)
    with engine.connect() as conn:
        rows = conn.execute(select(notifications).where(notifications.c.org_id == org)
                            .order_by(notifications.c.sequence)).all()
    assert len(rows) == 2
    assert [row.sequence for row in rows] == [1, 2]
    assert all(row.recipient_id == people['ops'] and row.target_ref == first.proposal_id for row in rows)
    assert all(row.kind == 'approval.requested' for row in rows)
    assert '2' in rows[1].summary


def test_notification_failure_rolls_back_proposal(engine, org, run_id, people, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError('outbox unavailable')
    monkeypatch.setattr('persistence.approvals.append_event', fail)
    with pytest.raises(RuntimeError):
        make_proposal(PgApprovalStore(engine), org, run_id, people)
    with engine.connect() as conn:
        assert conn.execute(select(proposals).where(proposals.c.run_id == run_id)).first() is None
        assert conn.execute(select(notifications).where(notifications.c.org_id == org)).first() is None


def test_expired_proposal_cannot_be_decided(engine, org, run_id, people):
    from sqlalchemy import update
    store = PgApprovalStore(engine)
    proposal = make_proposal(store, org, run_id, people)
    with engine.begin() as conn:
        conn.execute(update(proposals).where(proposals.c.proposal_id == proposal.proposal_id)
                     .values(expires_at=NOW - timedelta(hours=1)))
    with pytest.raises(ApprovalConflict):
        store.append_decision(org, proposal.proposal_id, 1, people['ops'], 'approve', proposal.version)
