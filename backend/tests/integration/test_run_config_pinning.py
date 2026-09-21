"""Restart worker giữ prompt/model/settings cũ; request mới nhận config mới."""
import json
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError

from harness.coordination import runner
from harness.coordination.orchestrator import RunRecord
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgRunStore
from persistence.run_configs import PgPinnedRunStore, MissingRunConfiguration, load_snapshot
from persistence.schema import run_config_snapshots
from test_basic_chat import chat, ScriptedModel


def configure(path, agent, *, instructions, model):
    (path / "agents").mkdir(exist_ok=True)
    (path / "agents" / "agent.json").write_text(json.dumps(dict(agent_id=agent, display_name="Agent",
        role="chat", delegation_role="coordinator", model_ref="main", instructions=instructions)), encoding="utf-8")
    (path / "models.json").write_text(json.dumps({"models": {"main": {"provider": "openai", "model": model}}}), encoding="utf-8")


def test_restart_pins_original_config_and_model_settings(chat, monkeypatch):
    configure(chat.tmp_path, chat.agent, instructions="old prompt", model="old-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-never-sent")
    observed = []

    class Model:
        def __init__(self, client, registry, **settings):
            self.registry, self.settings = registry, settings

        def decide(self, context):
            observed.append((self.registry.get(context.agent_id).instructions,
                self.registry.binding_for_agent(context.agent_id).model, self.settings))
            if len(observed) == 1:
                return HumanRequestOutcome(wait_reason="input", question="Tiếp tục?")
            return FinalOutcome(summary="Done")

    monkeypatch.setattr(runner, "OpenAIModelPort", Model)
    settings = runner.RunnerSettings(chat.tmp_path, chat.tmp_path, chat.org, .1, 10, 100,
        timedelta(hours=1), 100)
    chat.send("Start")
    with postgres_checkpointer(chat.database_url) as cp:
        first = runner.build_worker(chat.engine, cp, settings).poll_once()
    waiting = chat.services.get_run(chat.owner, run_id=first.run_id)
    response = chat.client.post(f"/api/v1/runs/{first.run_id}/replies", headers=chat.headers | {
        "Idempotency-Key": uuid.uuid4().hex}, json={"wait_id": waiting["wait_id"],
        "wait_revision": waiting["wait_revision"], "text": "Continue"})
    assert response.status_code == 202, response.text
    configure(chat.tmp_path, chat.agent, instructions="new prompt", model="new-model")
    with postgres_checkpointer(chat.database_url) as cp:
        restarted = runner.build_worker(chat.engine, cp, replace(settings, max_output_tokens=200, model_timeout_seconds=20))
        assert restarted.resume_replied_runs()[0].status == "succeeded"
        chat.send("New request")
        second = restarted.poll_once()
    assert observed[0] == observed[1]
    assert observed[1] == ("old prompt", "old-model", {"max_output_tokens":100, "request_timeout_seconds":10})
    assert observed[2] == ("new prompt", "new-model", {"max_output_tokens":200, "request_timeout_seconds":20})
    with chat.engine.connect() as conn:
        old = load_snapshot(conn, first.run_id)
        new = load_snapshot(conn, second.run_id)
    assert old.version != new.version
    parent = PgRunStore(chat.engine).get(first.run_id)
    child = PgPinnedRunStore(chat.engine, old).create(RunRecord(run_id=f"child-{uuid.uuid4().hex}",
        org_id=chat.org, initiator_id=chat.owner, agent_id=chat.agent, objective="child",
        scope_ref=parent.scope_ref, parent_run_id=parent.run_id))
    assert child.config_version == old.version
    with pytest.raises(MissingRunConfiguration):
        PgPinnedRunStore(chat.engine, new).create(child.model_copy(update={"run_id": f"bad-{uuid.uuid4().hex}"}))
    with pytest.raises(DBAPIError), chat.engine.begin() as conn:
        conn.execute(update(run_config_snapshots).where(run_config_snapshots.c.run_id == first.run_id)
            .values(snapshot=new.model_dump(mode="json")))


def test_legacy_run_has_no_silent_current_config_fallback(chat):
    scope = chat.services.prepare_execution_scope(org_id=chat.org, requester_id=chat.owner, agent_id=chat.agent)
    legacy = PgRunStore(chat.engine).create(RunRecord(run_id=f"legacy-{uuid.uuid4().hex}", org_id=chat.org,
        initiator_id=chat.owner, agent_id=chat.agent, objective="legacy", scope_ref=scope))
    with chat.engine.connect() as conn, pytest.raises(MissingRunConfiguration, match="thiếu config snapshot"):
        load_snapshot(conn, legacy.run_id)


def test_worker_fails_legacy_wait_without_invoking_new_model(chat, monkeypatch):
    configure(chat.tmp_path, chat.agent, instructions="new prompt", model="new-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-never-sent")
    chat.send("Legacy input")
    with chat.worker(ScriptedModel([HumanRequestOutcome(wait_reason="input", question="Continue?")])) as worker:
        pending = worker.poll_once()
    waiting = chat.services.get_run(chat.owner, run_id=pending.run_id)
    response = chat.client.post(f"/api/v1/runs/{pending.run_id}/replies", headers=chat.headers | {
        "Idempotency-Key": uuid.uuid4().hex}, json={"wait_id": waiting["wait_id"],
        "wait_revision": waiting["wait_revision"], "text": "Continue"})
    assert response.status_code == 202, response.text
    def unexpected_model(*args, **kwargs):
        raise AssertionError("Legacy run không được dùng config/model mới")
    monkeypatch.setattr(runner, "OpenAIModelPort", unexpected_model)
    settings = runner.RunnerSettings(chat.tmp_path, chat.tmp_path, chat.org, .1, 10, 100, timedelta(hours=1), 100)
    with postgres_checkpointer(chat.database_url) as cp:
        result = runner.build_worker(chat.engine, cp, settings).resume_replied_runs()
    assert result[0].status == "failed"
    assert PgRunStore(chat.engine).get(pending.run_id).failure["code"] == "missing_run_configuration"
