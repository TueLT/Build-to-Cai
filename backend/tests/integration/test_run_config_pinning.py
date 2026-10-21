"""Restart worker giữ prompt/model/settings cũ; request mới nhận config mới (Template `_sample`)."""
import json
import uuid
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from agents.effective import effective_registry
from agents.registry import AgentRegistry
from agents.snapshot import RuntimeSnapshot
from harness.coordination import runner
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator, RunRecord
from harness.coordination.worker import Worker
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.run_configs import PgPinnedRunStore, MissingRunConfiguration, load_snapshot
from persistence.schema import notifications, run_config_snapshots, turn_requests
from test_basic_chat import NoEffect, ScriptedModel, chat  # noqa: F401
from test_template_platform import ADMIN, CONFIG, MANAGER, ORCH, ORG, _save, sample  # noqa: F401


def models_dir(tmp_path, *, model):
    """Catalog model riêng của test (cùng model_ref với Template, khác tên model)."""
    catalog = json.loads((CONFIG / "models.json").read_text(encoding="utf-8"))
    for binding in catalog["models"].values():
        binding["model"] = model
    (tmp_path / "models.json").write_text(json.dumps(catalog), encoding="utf-8")
    return tmp_path


def send(client, headers, text):
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    posted = client.post(f"/api/v1/conversations/{conversation.json()['conversation_id']}/messages",
                         headers=headers(), json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text


def reply(client, headers, services, run_id):
    waiting = services.get_run(MANAGER, run_id=run_id)
    response = client.post(f"/api/v1/runs/{run_id}/replies", headers=headers(), json={
        "wait_id": waiting["wait_id"], "wait_revision": waiting["wait_revision"], "text": "Tiếp tục"})
    assert response.status_code == 202, response.text


def test_restart_pins_original_config_and_model_settings(sample, engine, database_url, tmp_path, monkeypatch):
    client, services, headers = sample
    config_dir = models_dir(tmp_path, model="old-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-never-sent")
    observed = []

    class Model:
        def __init__(self, client, registry, **settings):
            # Spec 026: đọc ảnh đính kèm là adapter của worker, không pin theo run.
            assert callable(settings.pop("attachment_content"))
            # Spec 051: retry trong lượt, bucket TPM và span lần thử là adapter của worker, không pin theo run.
            assert settings.pop("transient").max_attempts == 3 and settings.pop("rate_limiter") is not None
            assert callable(settings.pop("trace"))
            # Spec 120: router provider (khóa, circuit breaker) là adapter của worker, không pin theo run.
            assert settings.pop("router") is not None
            self.registry, self.settings = registry, settings

        def decide(self, context):
            observed.append((self.registry.get(context.agent_id).instructions,
                self.registry.binding_for_agent(context.agent_id).model, self.settings))
            if len(observed) == 1:
                return HumanRequestOutcome(wait_reason="input", question="Tiếp tục?")
            return FinalOutcome(summary="Done")

    monkeypatch.setattr(runner, "OpenAIModelPort", Model)
    settings = runner.RunnerSettings(config_dir, ORG, .1, 10, 100, timedelta(hours=1), 100)
    old_instructions = effective_registry(engine, config_dir, ORG).get(ORCH).instructions
    send(client, headers, "Bắt đầu")
    with postgres_checkpointer(database_url) as cp:
        first = runner.build_worker(engine, cp, settings).poll_once()
    reply(client, headers, services, first.run_id)
    # Sửa agent (Template version mới) và catalog model sau khi run đã pin.
    assert client.post(f"/api/v1/agents/{ORCH}/configuration-revisions", headers=headers(ADMIN),
                       json=_save(client, headers, ORCH, instructions="Instructions mới.")).status_code == 201
    models_dir(tmp_path, model="new-model")
    with postgres_checkpointer(database_url) as cp:
        restarted = runner.build_worker(engine, cp, replace(settings, max_output_tokens=200, model_timeout_seconds=20))
        assert restarted.resume_replied_runs()[0].status == "succeeded"
        send(client, headers, "Request mới")
        second = restarted.poll_once()
    assert observed[0] == observed[1]
    # `reasoning_summary` (Spec 025): mặc định `auto` ở CAI_ENV=test, cấu hình worker chứ không pin theo run.
    # `protocol` (Spec 043): pin trong snapshot của run (mặc định `native`).
    assert observed[1] == (old_instructions, "old-model", {"max_output_tokens": 100, "request_timeout_seconds": 10,
                                                           "reasoning_summary": "auto", "protocol": "native"})
    assert observed[2] == ("Instructions mới.", "new-model", {"max_output_tokens": 200, "request_timeout_seconds": 20,
                                                              "reasoning_summary": "auto", "protocol": "native"})
    with engine.connect() as conn:
        old = load_snapshot(conn, first.run_id)
        new = load_snapshot(conn, second.run_id)
    assert old.version != new.version and old.template.version + 1 == new.template.version
    parent = PgRunStore(engine).get(first.run_id)
    child = PgPinnedRunStore(engine, old).create(RunRecord(run_id=f"child-{uuid.uuid4().hex}",
        org_id=ORG, initiator_id=MANAGER, agent_id=ORCH, objective="child",
        scope_ref=parent.scope_ref, parent_run_id=parent.run_id))
    assert child.config_version == old.version
    with pytest.raises(MissingRunConfiguration):
        PgPinnedRunStore(engine, new).create(child.model_copy(update={"run_id": f"bad-{uuid.uuid4().hex}"}))
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(update(run_config_snapshots).where(run_config_snapshots.c.run_id == first.run_id)
            .values(snapshot=new.model_dump(mode="json")))


def test_legacy_run_has_no_silent_current_config_fallback(chat):
    scope = chat.services.prepare_execution_scope(org_id=chat.org, requester_id=chat.owner, agent_id=chat.agent)
    legacy = PgRunStore(chat.engine).create(RunRecord(run_id=f"legacy-{uuid.uuid4().hex}", org_id=chat.org,
        initiator_id=chat.owner, agent_id=chat.agent, objective="legacy", scope_ref=scope))
    with chat.engine.connect() as conn, pytest.raises(MissingRunConfiguration, match="thiếu config snapshot"):
        load_snapshot(conn, legacy.run_id)


def old_graph_runs(engine):
    """Run pin phiên bản graph trước Spec 015 (graph_version=1), còn lại như snapshot hiện hành."""
    current = RuntimeSnapshot.capture(effective_registry(engine, CONFIG, ORG), max_output_tokens=100,
                                      model_timeout_seconds=10)
    return PgPinnedRunStore(engine, current.model_copy(update={"graph_version": 1}))


def start_waiting_run(client, headers, services, engine, database_url, runs):
    @contextmanager
    def old_worker(model):
        with postgres_checkpointer(database_url) as saver:
            coordinator = Coordinator(coordinator_agent_id=ORCH,
                graphs={ORCH: build_agent_graph(model=model, effect=NoEffect(), checkpointer=saver)},
                runs=runs, assignments=PgAssignmentStore(engine))
            yield Worker(engine, services=services, policies=services._policies,
                         coordinator_for_agent=lambda _org, _agent: coordinator, org_id=ORG)

    send(client, headers, "Input cũ")
    with old_worker(ScriptedModel([HumanRequestOutcome(wait_reason="input", question="Tiếp tục?")])) as worker:
        pending = worker.poll_once()
    assert pending.status == "waiting_human"
    return pending


@pytest.mark.parametrize("pinning", ["no_snapshot", "snapshot_without_template", "old_graph_version"])
def test_worker_fails_unpinned_wait_without_invoking_new_model(sample, engine, database_url, monkeypatch, pinning):
    """Run tạo khi chưa pin Template version hoặc pin phiên bản graph cũ (Spec 015 §3): resume không
    dùng Template/model/graph hiện hành."""
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-never-sent")
    if pinning == "no_snapshot":
        runs = PgRunStore(engine)
    elif pinning == "old_graph_version":
        runs = old_graph_runs(engine)
    else:
        # Snapshot kiểu cũ: không pin Template, không có skill.
        agents = {key: agent.model_copy(update={"skill_ids": ()})
                  for key, agent in effective_registry(engine, CONFIG, ORG).agents().items()}
        unpinned = AgentRegistry(CONFIG / "models.json", agents)  # không có template_pin
        runs = PgPinnedRunStore(engine, RuntimeSnapshot.capture(unpinned, max_output_tokens=100, model_timeout_seconds=10))

    pending = start_waiting_run(client, headers, services, engine, database_url, runs)
    reply(client, headers, services, pending.run_id)

    def unexpected_model(*args, **kwargs):
        raise AssertionError("Run chưa pin Template không được dùng config/model mới")
    monkeypatch.setattr(runner, "OpenAIModelPort", unexpected_model)
    settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 100, timedelta(hours=1), 100)
    with postgres_checkpointer(database_url) as cp:
        result = runner.build_worker(engine, cp, settings).resume_replied_runs()
    assert [item.status for item in result if item.run_id == pending.run_id] == ["failed"]
    expected = "graph_version_retired" if pinning == "old_graph_version" else "missing_run_configuration"
    assert PgRunStore(engine).get(pending.run_id).failure["code"] == expected


def test_worker_retires_open_runs_pinned_to_old_graph_version(sample, engine, database_url, monkeypatch):
    """Run đang mở lúc đổi phiên bản graph (không cần ai trả lời) bị kết thúc với mã rõ ràng (Spec 015 §3)."""
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-never-sent")
    pending = start_waiting_run(client, headers, services, engine, database_url, old_graph_runs(engine))

    def unexpected_model(*args, **kwargs):
        raise AssertionError("Run pin graph cũ không được chạy tiếp")
    monkeypatch.setattr(runner, "OpenAIModelPort", unexpected_model)
    settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 100, timedelta(hours=1), 100)
    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings)
        retired = worker.retire_graph_versions()
        assert worker.retire_graph_versions() == []  # lượt sau không còn gì
    assert [(item.run_id, item.status, item.reason) for item in retired] == [
        (pending.run_id, "failed", "graph_version_retired")]
    run = PgRunStore(engine).get(pending.run_id)
    assert run.status == "failed" and run.failure["code"] == "graph_version_retired"
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(turn_requests.c.run_id == pending.run_id)).one()
        notice = conn.execute(select(notifications).where(
            notifications.c.notification_id == f"ntf:graph-retired:{pending.run_id}")).one()
    assert (request.status, request.failure_code) == ("failed", "graph_version_retired")
    assert notice.recipient_id == MANAGER and notice.kind == "request.failed"
