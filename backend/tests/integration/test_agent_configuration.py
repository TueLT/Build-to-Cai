"""API editor → config bền → worker mới/resume; không gọi model/network thật."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import select, update, func

from agents.effective import EffectiveAgentRegistry
from agents.snapshot import RuntimeSnapshot
from api.schemas.configuration import CreateConfigurationRevisionCommand
from harness.coordination import runner
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, ToolRequestOutcome, MetricQuery
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import agent_config_bundles, agent_config_revisions, audit_events, principals
from task_services.agent_configuration import AgentConfigurationServices
from task_services.platform import Conflict
from test_basic_chat import chat
from test_run_config_pinning import configure


@pytest.fixture
def editor(chat, monkeypatch):
    configure(chat.tmp_path, chat.agent, instructions="Original", model="old-model")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(chat.tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-sent")
    chat.url = f"/api/v1/agents/{chat.agent}/configuration"
    chat.save_url = f"/api/v1/agents/{chat.agent}/configuration-revisions"
    def get():
        r = chat.client.get(chat.url, headers=chat.headers)
        assert r.status_code == 200, r.text
        return r.json()
    def body(**changes):
        view = get()
        return {key: value for key, value in view.items() if key in {
            "name", "description", "role", "instructions", "model_ref", "skill_ids", "tool_ids",
            "delegation_role", "delegate_agent_ids"}} | {"expected_version": view["version"]} | changes
    def save(payload=None, key=None):
        return chat.client.post(chat.save_url, json=payload or body(instructions="Changed"),
            headers=chat.headers | {"Idempotency-Key": key or uuid.uuid4().hex})
    chat.config_get, chat.config_body, chat.config_save = get, body, save
    return chat


def test_save_is_applied_durable_audited_and_idempotent(editor):
    payload = editor.config_body(instructions="New instructions")
    key = uuid.uuid4().hex
    first = editor.config_save(payload, key)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "applied"
    assert editor.config_save(payload, key).json() == first.json()
    assert editor.config_save(payload).status_code == 409
    assert editor.config_save(payload | {"instructions":"Other"}, key).status_code == 409
    assert editor.config_get()["instructions"] == "New instructions"
    assert editor.config_get()["version"] == 1
    other = AgentConfigurationServices(editor.services, editor.tmp_path)
    assert other.get(editor.owner, editor.agent)["version"] == 1
    with editor.engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(agent_config_revisions).where(
            agent_config_revisions.c.org_id == editor.org)).scalar_one() == 1
        event = conn.execute(select(audit_events).where(audit_events.c.org_id == editor.org,
            audit_events.c.event == "agent.configuration.applied")).one()
    assert event.actor_id == editor.owner and event.payload_digest


@pytest.mark.parametrize("changes", [
    {"instructions":"   "}, {"model_ref":"unknown"}, {"tool_ids":["shell"]},
    {"skill_ids":["unknown"]}, {"delegate_agent_ids":["foreign-agent"]},
    {"tool_ids":["read_metrics"]},
])
def test_invalid_configuration_preserves_effective_version(editor, changes):
    response = editor.config_save(editor.config_body(**changes))
    assert response.status_code == 422, response.text
    assert editor.config_get()["version"] == 0


def test_identity_org_boundary_and_no_approval_required(editor):
    assert editor.client.get(editor.url).status_code == 401
    assert editor.client.get(editor.url, headers={"X-Dev-User":"unknown"}).status_code == 403
    foreign = f"foreign-{uuid.uuid4().hex}"
    editor.services.identities.ensure_principal(org_id="foreign-org", principal_id=foreign,
        kind="user", display_name="Other")
    assert editor.client.get(editor.url, headers={"X-Dev-User":foreign}).status_code == 404
    # Active same-org human không cần grant config hoặc approval, theo quyết định demo.
    response = editor.client.post(editor.save_url, headers={"X-Dev-User":editor.outsider,
        "Idempotency-Key":uuid.uuid4().hex}, json=editor.config_body(instructions="Tester edit"))
    assert response.status_code == 201
    with editor.engine.begin() as conn:
        conn.execute(update(principals).where(principals.c.principal_id == editor.outsider).values(status="disabled"))
    assert editor.client.get(editor.url, headers={"X-Dev-User":editor.outsider}).status_code == 403


def test_two_testers_cannot_overwrite_same_version(editor):
    payload = editor.config_body()
    def save(text):
        service = AgentConfigurationServices(editor.services, editor.tmp_path)
        try:
            service.save(editor.owner, editor.agent,
                CreateConfigurationRevisionCommand(**(payload | {"instructions":text})), uuid.uuid4().hex)
            return "saved"
        except Conflict:
            return "conflict"
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, ["A", "B"])) == ["conflict", "saved"]


def test_audit_failure_rolls_back_config(editor, monkeypatch):
    import task_services.agent_configuration as module
    def fail(*args, **kwargs):
        raise RuntimeError("Audit unavailable")
    monkeypatch.setattr(module, "append_audit", fail)
    with pytest.raises(RuntimeError, match="Audit unavailable"):
        editor.config_save()
    assert editor.config_get()["version"] == 0


def test_new_request_uses_saved_config_resume_keeps_old(editor, monkeypatch):
    observed = []
    class Model:
        def __init__(self, client, registry, **settings):
            self.registry = registry
        def decide(self, context):
            config = self.registry.get(context.agent_id)
            observed.append((config.instructions, config.config_revision))
            return (HumanRequestOutcome(wait_reason="input", question="Continue?") if len(observed) == 1
                    else FinalOutcome(summary=config.instructions))
    monkeypatch.setattr(runner, "OpenAIModelPort", Model)
    settings = runner.RunnerSettings(editor.tmp_path, editor.tmp_path, editor.org, .1, 10, 100, timedelta(hours=1), 100)
    editor.send("Test")
    with postgres_checkpointer(editor.database_url) as cp:
        first = runner.build_worker(editor.engine, cp, settings).poll_once()
    assert editor.config_save().status_code == 201
    waiting = editor.services.get_run(editor.owner, run_id=first.run_id)
    editor.services.reply_to_run(editor.owner, run_id=first.run_id,
        wait_id=waiting["wait_id"], wait_revision=waiting["wait_revision"], text="Continue",
        idempotency_key=uuid.uuid4().hex)
    with postgres_checkpointer(editor.database_url) as cp:
        worker = runner.build_worker(editor.engine, cp, settings)
        assert worker.resume_replied_runs()[0].status == "succeeded"
        editor.send("New")
        assert worker.poll_once().status == "succeeded"
    assert observed == [("Original",0), ("Original",0), ("Changed",1)]


def test_skills_are_pinned_and_disabled_tool_never_executes(editor, monkeypatch):
    (editor.tmp_path / "skills").mkdir()
    skill = editor.tmp_path / "skills" / "sample.json"
    skill.write_text(json.dumps({"skill_id":"test-skill", "name":"Test", "instructions":"Skill v1"}))
    assert editor.config_save(editor.config_body(delegation_role="specialist", skill_ids=["test-skill"],
        tool_ids=[])).status_code == 201
    registry = EffectiveAgentRegistry(editor.engine, editor.tmp_path, editor.org)
    snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10)
    skill.write_text(json.dumps({"skill_id":"test-skill", "name":"Test", "instructions":"Skill v2"}))
    assert snapshot.skills == {"test-skill":"Skill v1"}
    class Model:
        def __init__(self, *args, **kwargs): pass
        def decide(self, context):
            return ToolRequestOutcome(tool="read_metrics", metric_query=MetricQuery(
                metric_id="test", window_start="2026-09-20", window_end="2026-09-21", region_ids=[]))
    monkeypatch.setattr(runner, "OpenAIModelPort", Model)
    settings = runner.RunnerSettings(editor.tmp_path, editor.tmp_path, editor.org, .1, 10, 100, timedelta(hours=1), 100)
    editor.send("Test")
    with postgres_checkpointer(editor.database_url) as cp:
        result = runner.build_worker(editor.engine, cp, settings).poll_once()
    assert result.status == "failed"  # No fixture exists: if port was called it would throw.
    run = editor.services.get_run(editor.owner, run_id=result.run_id)
    assert run["failure"]["code"] == "tool_not_available"
