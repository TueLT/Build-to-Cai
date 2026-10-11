"""Reasoning effort theo agent (Spec 054 §8, acceptance 17) trên PostgreSQL + HTTP + runner thật.

Trình sửa agent đặt `reasoning_effort` (version Template mới + audit `agent.configuration.applied`); run mới pin giá trị
vào snapshot, run cũ giữ giá trị đã pin. Lời gọi model gửi đúng `reasoning.effort` kiểm ở unit (`test_model_port`).
Template `_sample`, model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid

from sqlalchemy import update

from harness.coordination import runner
from harness.runtime.types import FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.run_configs import load_snapshot
from persistence.schema import turn_requests
from test_agent_lifecycle import LifecycleModel, audits, send, worker
from test_template_platform import ADMIN, ANALYST, MANAGER, ORG, _save, current_version, sample  # noqa: F401
from template.store import TemplateStore

CONFIG_URL = f"/api/v1/agents/{ANALYST}"


def _post(client, headers, body):
    return client.post(f"{CONFIG_URL}/configuration-revisions", json=body,
                       headers=headers(ADMIN) | {"Idempotency-Key": uuid.uuid4().hex})


def _pinned_effort(engine, database_url, client, headers):
    send(client, headers, ANALYST, "Đọc số liệu tổng hợp")
    with postgres_checkpointer(database_url) as cp:
        finished = worker(engine, cp).poll_once()
    with engine.connect() as conn:
        snapshot = load_snapshot(conn, finished.run_id)
    return finished.run_id, next(agent for agent in snapshot.agents if agent.agent_id == ANALYST).reasoning_effort


def test_editor_sets_effort_with_version_audit_and_runs_keep_pinned_value(sample, engine, database_url, monkeypatch):
    client, _, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.script = lambda c: FinalOutcome(summary="Xong (tổng hợp)")
    # Request còn xếp hàng của test khác không được chạy trong test này.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG, turn_requests.c.status == "queued")
                     .values(status="cancelled"))

    view = client.get(f"{CONFIG_URL}/configuration", headers=headers()).json()
    assert view["reasoning_effort"] is None and isinstance(view["model_reasoning_efforts"], dict)

    before = current_version(engine)
    saved = _post(client, headers, _save(client, headers, ANALYST, reasoning_effort="high"))
    assert saved.status_code == 201, saved.text
    assert saved.json()["reasoning_effort"] == "high" and current_version(engine) == before + 1
    assert audits(engine, "agent.configuration.applied")[-1]["resource_id"] == ANALYST
    member = next(a for a in TemplateStore(engine).current(ORG).template.agents if a.member_id == ANALYST)
    assert member.reasoning_effort == "high"
    assert client.get(f"{CONFIG_URL}/configuration", headers=headers()).json()["reasoning_effort"] == "high"

    invalid = _post(client, headers, _save(client, headers, ANALYST, reasoning_effort="extreme"))
    assert invalid.status_code == 422

    first_run, pinned = _pinned_effort(engine, database_url, client, headers)
    assert pinned == "high"

    # Không gửi field = giữ giá trị; null = theo catalog.
    kept = _post(client, headers, _save(client, headers, ANALYST, instructions="Chỉ dùng metrics_query (tổng hợp)."))
    assert kept.status_code == 201 and kept.json()["reasoning_effort"] == "high"
    cleared = _post(client, headers, _save(client, headers, ANALYST, reasoning_effort=None))
    assert cleared.status_code == 201 and cleared.json()["reasoning_effort"] is None

    _, after = _pinned_effort(engine, database_url, client, headers)
    assert after is None
    with engine.connect() as conn:  # run cũ giữ giá trị đã pin
        old = load_snapshot(conn, first_run)
    assert next(agent for agent in old.agents if agent.agent_id == ANALYST).reasoning_effort == "high"
