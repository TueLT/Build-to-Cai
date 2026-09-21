"""Alert/citation là durable output, không fixture hiển thị sẵn trên frontend."""
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from governance.auth.policy import load_policy
from harness.coordination.orchestrator import RunRecord
from integrations.headlines import HEADLINE_SOURCE, load_headline
from persistence import harness_stores
from persistence.harness_stores import PgRunStore
from persistence.schema import messages, notifications, outbox_events
from test_routines import routine_env  # pytest thêm integration directory vào import path


def prepare_run(e):
    routine = e["service"].create(e["owner"], e["body"], "create")
    receipt = e["service"].trigger(e["owner"], routine.routine_id, "run")
    scope = e["platform"].prepare_execution_scope(org_id=e["org"], requester_id=e["owner"], agent_id=e["agent"])
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
        agent_id=e["agent"], objective=e["body"].task_content, scope_ref=scope,
        conversation_id=routine.conversation_id, request_id=receipt.request_id))
    return store, run


def count(e, table):
    with e["engine"].connect() as conn:
        return conn.execute(select(func.count()).select_from(table).where(table.c.org_id == e["org"])).scalar_one()


def test_alert_only_after_success_and_exactly_one_logical_publication(routine_env):
    e = routine_env
    store, run = prepare_run(e)
    assert count(e, notifications) == 0
    store.update(run.run_id, status="running")
    assert count(e, notifications) == 0
    fixture = Path(__file__).resolve().parents[3] / "configs/fixtures/headline.json"
    data, source = load_headline(fixture)
    output = {"summary": f"[Mô phỏng] {data['title']}", "source_refs": [source.model_dump(mode="json")]}
    store.update(run.run_id, status="succeeded", output=output)
    store.update(run.run_id, status="succeeded", output=output)
    assert count(e, notifications) == 1
    assert count(e, messages) == 2  # routine command + agent alert
    with e["engine"].connect() as conn:
        notification = conn.execute(select(notifications).where(notifications.c.org_id == e["org"])).mappings().one()
        alert = conn.execute(select(messages).where(messages.c.run_id == run.run_id)).mappings().one()
        event_count = conn.execute(select(func.count()).select_from(outbox_events).where(
            outbox_events.c.org_id == e["org"], outbox_events.c.event_type == "notification.created")).scalar_one()
    assert notification["recipient_id"] == e["owner"]
    assert notification["kind"] == "routine.alert" and notification["target_ref"] == run.conversation_id
    assert alert["source_refs"][0]["synthetic"] is True and event_count == 1


def test_failed_routine_does_not_publish_alert(routine_env):
    e = routine_env
    store, run = prepare_run(e)
    store.update(run.run_id, status="failed", failure={"code": "denied", "message": "Access denied"})
    assert count(e, notifications) == 0 and count(e, messages) == 1


def test_notification_failure_rolls_back_message_and_run(routine_env, monkeypatch):
    e = routine_env
    store, run = prepare_run(e)
    original = harness_stores.append_event
    def broken(conn, **kwargs):
        if kwargs["event_type"] == "notification.created":
            raise RuntimeError("simulated outbox failure")
        return original(conn, **kwargs)
    monkeypatch.setattr(harness_stores, "append_event", broken)
    with pytest.raises(RuntimeError):
        store.update(run.run_id, status="succeeded", output={"summary": "[Mô phỏng] Alert"})
    assert store.get(run.run_id).status == "running"
    assert count(e, notifications) == 0 and count(e, messages) == 1


def test_headline_citation_requires_access_and_exact_hash(routine_env, monkeypatch):
    e = routine_env
    configs = Path(__file__).resolve().parents[3] / "configs"
    monkeypatch.setenv("CAI_CONFIG_DIR", str(configs))
    headers = {"X-Dev-User": e["owner"]}
    assert e["client"].get("/api/v1/demo/headline", headers=headers).status_code == 403
    e["document"]["grants"].append(dict(grant_id="headline-source", principal_type="user",
        principal_id=e["owner"], action="source.read", resource_type="source", resource_id=HEADLINE_SOURCE))
    e["platform"]._policies._cache[e["org"]] = load_policy(e["document"])
    response = e["client"].get("/api/v1/demo/headline", headers=headers)
    assert response.status_code == 200 and response.json()["synthetic"] is True
    source_hash = response.json()["content_hash"]
    assert e["client"].get(f"/api/v1/demo/headline?expected_hash={source_hash}", headers=headers).status_code == 200
    assert e["client"].get("/api/v1/demo/headline?expected_hash=oldhash", headers=headers).status_code == 409
    assert e["client"].get("/api/v1/demo/headline", headers={"X-Dev-User": e["outsider"]}).status_code == 403
