"""Routine transaction, permission, replay và schedule qua PostgreSQL thật."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from api.main import create_app
from api.schemas.configuration import CreateRoutineCommand, UpdateRoutineCommand
from governance.auth.repository import FilePolicyRepository
from governance.auth.policy import load_policy
from harness.coordination.worker import Worker
from persistence.schema import conversations, idempotency_keys, messages, routine_occurrences, turn_requests
from task_services.platform import ApprovalRequired, Conflict, Denied, PlatformServices
from task_services.routines import RoutineServices
from persistence.tenancy import in_current_scope


@pytest.fixture
def routine_env(engine, tmp_path, monkeypatch):
    org, owner, outsider, agent = [f"{kind}-{uuid4().hex}" for kind in ("org", "user", "user", "agent")]
    grants = []
    for action, resource in [("routine.read", "routine"), ("routine.configure", "routine"),
            ("routine.trigger", "routine"), ("conversation.read", "conversation"),
            ("conversation.write", "conversation")]:
        grants.append(dict(grant_id=action, principal_type="user", principal_id=owner,
            action=action, resource_type=resource, resource_id=owner))
    grants.append(dict(grant_id="execute", principal_type="user", principal_id=owner,
        action="agent.execute", resource_type="agent", resource_id=agent))
    document = {"org_id": org, "grants": grants, "approval_rules": []}
    path = tmp_path / f"{org}.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    platform = PlatformServices(engine, policies=FilePolicyRepository(tmp_path))
    for principal, kind in [(owner, "user"), (outsider, "user"), (agent, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    now = datetime(2026, 9, 20, 1, 0, tzinfo=UTC)
    service = RoutineServices(platform, clock=lambda: now)
    body = CreateRoutineCommand(agent_id=agent, task_content="Kiểm tra headline mô phỏng",
        schedule="09:00", timezone="Asia/Ho_Chi_Minh", enabled=True)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    app = create_app()
    app.state.services = platform
    with TestClient(app) as client:
        yield dict(locals())


def test_routine_create_update_replay_and_ownership(routine_env):
    e = routine_env
    s, owner, body = e["service"], e["owner"], e["body"]
    first = s.create(owner, body, "create")
    assert s.create(owner, body, "create") == first
    assert s.get(owner, first.routine_id).conversation_id == first.conversation_id
    assert len(s.list(owner).items) == 1
    changed = s.update(owner, first.routine_id, UpdateRoutineCommand(expected_version=0, enabled=False), "update")
    assert not changed.enabled and changed.next_scheduled_at is None
    assert s.update(owner, first.routine_id, UpdateRoutineCommand(expected_version=0, enabled=False), "update") == changed
    with pytest.raises(Conflict):
        s.update(owner, first.routine_id, UpdateRoutineCommand(expected_version=0, enabled=True), "another")
    with pytest.raises(Conflict):
        s.create(owner, body.model_copy(update={"task_content": "Khác"}), "create")
    with pytest.raises(Denied):
        s.get(e["outsider"], first.routine_id)


def test_manual_trigger_concurrent_replay_one_request_and_separate_schedule(routine_env):
    e = routine_env
    s, owner = e["service"], e["owner"]
    routine = s.create(owner, e["body"], "create")
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(in_current_scope(lambda _: s.trigger(owner, routine.routine_id, "trigger")), range(2)))
    assert receipts[0] == receipts[1]
    assert receipts[0].conversation_id == routine.conversation_id
    with e["engine"].connect() as conn:
        rows = conn.execute(select(routine_occurrences).where(routine_occurrences.c.routine_id == routine.routine_id)).mappings().all()
        assert len(rows) == 1 and rows[0]["trigger_kind"] == "manual" and rows[0]["scheduled_at"] is None
    due = routine.next_scheduled_at
    results = s.tick(due + timedelta(seconds=10), org_id=e["org"])
    assert len(results) == 1 and results[0].request_id != receipts[0].request_id
    assert results[0].conversation_id == routine.conversation_id
    assert s.tick(due + timedelta(seconds=20), org_id=e["org"]) == []


def test_missed_schedule_skipped_and_creator_revocation_denied(routine_env):
    e = routine_env
    s, owner = e["service"], e["owner"]
    routine = s.create(owner, e["body"], "create")
    due = routine.next_scheduled_at
    assert s.tick(due + timedelta(days=2, minutes=2), org_id=e["org"]) == []
    with e["engine"].connect() as conn:
        rows = conn.execute(select(routine_occurrences).where(routine_occurrences.c.routine_id == routine.routine_id)).mappings().all()
        assert len(rows) == 3 and all(row["status"] == "skipped" and row["request_id"] is None for row in rows)
    e["document"]["grants"] = [g for g in e["document"]["grants"] if g["action"] != "agent.execute"]
    e["path"].write_text(json.dumps(e["document"]), encoding="utf-8")
    e["platform"]._policies.current_policy(e["org"])
    e["platform"]._policies._cache[e["org"]] = load_policy(e["document"])
    with pytest.raises(Denied):
        s.trigger(owner, routine.routine_id, "denied")
    assert s.tick(due + timedelta(days=3, seconds=10), org_id=e["org"]) == []
    with e["engine"].connect() as conn:
        failed = conn.execute(select(routine_occurrences).where(routine_occurrences.c.routine_id == routine.routine_id,
            routine_occurrences.c.status == "failed")).mappings().one()
        assert failed["request_id"] is None


def test_occurrence_request_and_receipt_rollback_together(routine_env, monkeypatch):
    e = routine_env
    s = e["service"]
    routine = s.create(e["owner"], e["body"], "create")
    def broken(*args, **kwargs):
        raise RuntimeError("simulate persistence error before commit")
    monkeypatch.setattr(s, "_remember", broken)
    with pytest.raises(RuntimeError):
        s.trigger(e["owner"], routine.routine_id, "atomic")
    with e["engine"].connect() as conn:
        for table, predicate in [(routine_occurrences, routine_occurrences.c.routine_id == routine.routine_id),
            (messages, messages.c.conversation_id == routine.conversation_id),
            (turn_requests, turn_requests.c.conversation_id == routine.conversation_id)]:
            assert conn.execute(select(func.count()).select_from(table).where(predicate)).scalar_one() == 0


def test_routine_http_contract_and_disabled_rehearsal(routine_env):
    e = routine_env
    client = e["client"]
    headers = {"X-Dev-User": e["owner"], "Idempotency-Key": "http-create"}
    response = client.post("/api/v1/routines", json=e["body"].model_dump() | {"enabled": False}, headers=headers)
    assert response.status_code == 201, response.text
    routine = response.json()
    assert client.get("/api/v1/routines", headers=headers).json()["items"][0]["routine_id"] == routine["routine_id"]
    trigger = client.post(f"/api/v1/routines/{routine['routine_id']}/trigger", headers=headers | {"Idempotency-Key": "http-trigger"})
    assert trigger.status_code == 202, trigger.text
    assert trigger.json()["conversation_id"] == routine["conversation_id"]
    assert client.get("/api/v1/routines", headers={"X-Dev-User": e["outsider"]}).status_code == 403


def test_two_scheduler_ticks_submit_only_one_occurrence(routine_env):
    e = routine_env
    s = e["service"]
    routine = s.create(e["owner"], e["body"], "create")
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipts = list(pool.map(in_current_scope(lambda _: s.tick(routine.next_scheduled_at, org_id=e["org"])), range(2)))
    assert sum(len(batch) for batch in receipts) == 1


def test_routine_approval_policy_cannot_be_bypassed(routine_env):
    e = routine_env
    e["document"]["approval_rules"] = [{"rule_id": "approval-config", "action": "routine.configure"}]
    e["platform"]._policies.current_policy(e["org"])
    e["platform"]._policies._cache[e["org"]] = load_policy(e["document"])
    with pytest.raises(ApprovalRequired, match="approval_required"):
        e["service"].create(e["owner"], e["body"], "create")


@pytest.mark.parametrize("revoked_action", ["routine.trigger", "conversation.write", "agent.execute"])
def test_worker_rechecks_routine_creator_before_model(routine_env, revoked_action):
    e = routine_env
    routine = e["service"].create(e["owner"], e["body"], "create")
    receipt = e["service"].trigger(e["owner"], routine.routine_id, "accepted")
    e["document"]["grants"] = [g for g in e["document"]["grants"] if g["action"] != revoked_action]
    e["platform"]._policies.current_policy(e["org"])
    e["platform"]._policies._cache[e["org"]] = load_policy(e["document"])
    def forbidden_model(_org, agent):
        raise AssertionError("Worker không được chạy model sau khi quyền bị thu hồi")
    worker = Worker(e["engine"], services=e["platform"], policies=e["platform"]._policies,
        coordinator_for_agent=forbidden_model, org_id=e["org"])
    result = worker.poll_once()
    assert result.request_id == receipt.request_id and result.status == "denied" and result.run_id is None
    with e["engine"].connect() as conn:
        assert conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == receipt.request_id)).scalar_one() == "finished"
        assert conn.execute(select(routine_occurrences.c.status).where(
            routine_occurrences.c.request_id == receipt.request_id)).scalar_one() == "failed"
