"""Config editor trên Template `_sample`: API → Template version mới bền → worker mới/resume.

Không gọi model/network thật. Luật quyền (chỉ admin lưu trực tiếp; người giám sát gửi yêu cầu, Spec 058 §12) và
config pin theo run nằm ở `test_template_platform`; file này giữ các bất biến lưu trữ của editor:
idempotency, audit, tranh chấp version, rollback khi audit lỗi, validation và tool bị tắt không chạy.
"""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from api.schemas.configuration import CreateConfigurationRevisionCommand
from harness.coordination import runner
from harness.runtime.types import MetricQuery, ToolRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import agent_config_revisions, audit_events, principals
from task_services.agent_configuration import AgentConfigurationServices
from task_services.platform import Conflict
from test_effect_routing import DESK_HEAD, ORG_B, seed_template
from test_template_platform import ADMIN, ANALYST, CONFIG, MANAGER, ORCH, ORG, current_version, sample  # noqa: F401
from persistence.tenancy import in_current_scope

FIELDS = {"name", "description", "role", "instructions", "model_ref", "skill_ids", "tool_ids",
          "delegate_agent_ids"}


@pytest.fixture
def editor(sample):
    client, services, headers = sample

    def url(agent_id=ANALYST):
        return f"/api/v1/agents/{agent_id}/configuration"

    def get(agent_id=ANALYST, user=ADMIN):
        response = client.get(url(agent_id), headers=headers(user))
        assert response.status_code == 200, response.text
        return response.json()

    def body(agent_id=ANALYST, **changes):
        view = get(agent_id)
        return {key: value for key, value in view.items() if key in FIELDS} | {"expected_version": view["version"]} | changes

    def save(payload=None, key=None, agent_id=ANALYST, user=ADMIN):
        return client.post(f"/api/v1/agents/{agent_id}/configuration-revisions",
                           json=payload or body(agent_id, instructions=f"Đã sửa {uuid.uuid4().hex[:6]}"),
                           headers=headers(user) | ({"Idempotency-Key": key} if key else {}))

    def revisions():
        with services.engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(agent_config_revisions).where(
                agent_config_revisions.c.org_id == ORG)).scalar_one()

    return client, services, headers, url, get, body, save, revisions


def test_save_is_applied_durable_audited_and_idempotent(editor, engine):
    client, services, headers, url, get, body, save, revisions = editor
    before_version, before_revisions = current_version(engine), revisions()
    payload = body(instructions="Chỉ dùng metrics_query; ghi rõ nguồn.")
    key = uuid.uuid4().hex
    first = save(payload, key)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "applied" and first.json()["revision"] == payload["expected_version"] + 1
    assert save(payload, key).json() == first.json()                                  # replay cùng key
    assert save(payload).status_code == 409                                           # version cũ
    assert save(payload | {"instructions": "Khác"}, key).status_code == 409           # cùng key, khác nội dung
    assert get()["instructions"] == "Chỉ dùng metrics_query; ghi rõ nguồn."
    assert current_version(engine) == before_version + 1 and revisions() == before_revisions + 1
    other = AgentConfigurationServices(services, CONFIG)
    assert other.get(ADMIN, ANALYST)["version"] == first.json()["revision"]
    with engine.connect() as conn:
        event = conn.execute(select(audit_events).where(
            audit_events.c.org_id == ORG, audit_events.c.event == "agent.configuration.applied",
            audit_events.c.reason_code == f"template_version_{before_version + 1}")).one()
    assert event.actor_id == ADMIN and event.resource_id == ANALYST and event.payload_digest


@pytest.mark.parametrize(("agent_id", "changes"), [
    (ANALYST, {"instructions": "   "}),
    (ANALYST, {"model_ref": "unknown"}),
    (ANALYST, {"tool_ids": ["shell"]}),
    (ANALYST, {"skill_ids": ["unknown"]}),
    (ORCH, {"delegate_agent_ids": ["foreign-agent"]}),
    # Graph hợp nhất (Spec 015): agent giao việc được bind tool; vòng delegate vẫn bị chặn.
    (ANALYST, {"delegate_agent_ids": [ORCH]}),
])
def test_invalid_configuration_preserves_effective_version(editor, engine, agent_id, changes):
    client, services, headers, url, get, body, save, revisions = editor
    before = current_version(engine), get(agent_id)["version"]
    response = save(body(agent_id, **changes), agent_id=agent_id)
    assert response.status_code == 422, response.text
    assert (current_version(engine), get(agent_id)["version"]) == before


def test_identity_org_boundary(editor, engine):
    client, services, headers, url, get, body, save, revisions = editor
    assert client.get(url()).status_code == 401
    assert client.get(url(), headers={"X-Dev-User": "unknown"}).status_code == 403
    # Member của org khác (có Template riêng) không thấy agent của org-sample.
    seed_template(engine, "_sample_b", ORG_B)
    assert client.get(url(), headers=headers(DESK_HEAD)).status_code == 404
    with engine.begin() as conn:
        conn.execute(update(principals).where(principals.c.org_id == "org-sample", principals.c.principal_id == MANAGER).values(status="disabled"))
    try:
        assert client.get(url(), headers=headers(MANAGER)).status_code == 403
    finally:
        with engine.begin() as conn:
            conn.execute(update(principals).where(principals.c.org_id == "org-sample", principals.c.principal_id == MANAGER).values(status="active"))


def test_two_testers_cannot_overwrite_same_version(editor, engine):
    client, services, headers, url, get, body, save, revisions = editor
    payload = body()

    def attempt(text):
        service = AgentConfigurationServices(services, CONFIG)
        try:
            service.save(ADMIN, ANALYST, CreateConfigurationRevisionCommand(**(payload | {"instructions": text})),
                         uuid.uuid4().hex)
            return "saved"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(in_current_scope(attempt), ["Phiên bản A", "Phiên bản B"])) == ["conflict", "saved"]


def test_audit_failure_rolls_back_config(editor, engine, monkeypatch):
    client, services, headers, url, get, body, save, revisions = editor
    import task_services.agent_configuration as module

    def fail(*args, **kwargs):
        raise RuntimeError("Audit unavailable")

    before = current_version(engine), get()["version"], revisions()
    with monkeypatch.context() as patched, pytest.raises(RuntimeError, match="Audit unavailable"):
        patched.setattr(module, "append_audit", fail)
        save()
    assert (current_version(engine), get()["version"], revisions()) == before


def test_disabled_tool_never_executes(editor, engine, database_url, monkeypatch):
    client, services, headers, url, get, body, save, revisions = editor
    # Skill stock-review cần metrics_query nên bỏ skill cùng lúc với tool.
    assert save(body(tool_ids=[], skill_ids=[])).status_code == 201

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def decide(self, context):
            return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10", dimensions={}))

    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", Model)
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ANALYST}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    posted = client.post(f"/api/v1/conversations/{conversation.json()['conversation_id']}/messages",
                         headers=headers(), json={"target_agent_id": ANALYST, "text": "Đọc số liệu"})
    assert posted.status_code == 202, posted.text
    settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 100, timedelta(hours=1), 100)
    with postgres_checkpointer(database_url) as cp:
        result = runner.build_worker(engine, cp, settings).poll_once()
    # Tool bị tắt: specialist không có MetricsPort → lời gọi bị trả lại model sửa, vẫn gọi → lượt cuối không tool
    # (AB-14/AB-21); tool không bao giờ chạy và run kết thúc mềm thay vì failed `tool_not_available`.
    assert result.status == "succeeded"
    run = services.get_run(MANAGER, run_id=result.run_id)
    assert run["output"]["partial"]["reason"] == "model_output_invalid" and run.get("failure") is None
