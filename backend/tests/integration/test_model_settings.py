"""Thiết lập model của org (Spec 033) trên PostgreSQL + HTTP + runner thật.

Template `_sample` (org-sample): `org-admin` (user-sample-admin) có `agent.configure` trên mọi agent nên đọc/lưu được cài đặt
cả org (Spec 058 §12: người giám sát không tự có quyền này); reviewer thì không. Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import pytest

from harness.coordination import runner
from harness.runtime.types import FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.run_configs import load_snapshot
from test_agent_lifecycle import LifecycleModel, audits, send, worker
from test_template_platform import ADMIN, ANALYST, REVIEWER, sample  # noqa: F401

URL = "/api/v1/settings/model"
FIELDS = ("max_output_tokens", "model_ref", "max_model_steps", "tree_max_model_steps", "reasoning_summary",
          "max_tokens", "tree_max_tokens", "tree_max_seconds")
CLEARED = dict.fromkeys(FIELDS)


@pytest.fixture
def settings_api(sample, monkeypatch):
    monkeypatch.setenv("CAI_MODEL_MAX_OUTPUT_TOKENS", "4000")
    monkeypatch.setenv("CAI_RUN_MAX_MODEL_STEPS", "16")
    monkeypatch.setenv("CAI_RUN_TREE_MAX_MODEL_STEPS", "48")
    monkeypatch.setenv("CAI_REASONING_SUMMARY", "auto")
    # Spec 036: trần token một run / cả cây và thời gian chạy của cây (giá trị mặc định của runtime_config).
    monkeypatch.setenv("CAI_RUN_MAX_TOKENS", "400000")
    monkeypatch.setenv("CAI_RUN_TREE_MAX_TOKENS", "1200000")
    monkeypatch.setenv("CAI_RUN_TREE_MAX_SECONDS", "900")
    client, services, headers = sample
    yield client, services, headers
    # DB test dùng chung: trả org về trạng thái không ghi đè để test khác pin giá trị env như cũ.
    current = client.get(URL, headers=headers(ADMIN)).json()
    if any(current[field] is not None for field in FIELDS):
        client.put(URL, headers=headers(ADMIN), json={"expected_version": current["version"]} | CLEARED)


def put(client, headers, version, user=ADMIN, key=None, **fields):
    return client.put(URL, headers=headers(user) | ({"Idempotency-Key": key} if key else {}),
                      json={"expected_version": version} | CLEARED | fields)


def test_only_holder_of_configure_on_every_agent_reads_and_saves(settings_api):
    client, _, headers = settings_api
    assert client.get(URL, headers=headers(REVIEWER)).status_code == 403
    # Người giám sát chỉ đọc được agent, không có agent.configure nên không vào được cài đặt của org.
    assert client.get(URL, headers=headers("user-sample-manager")).status_code == 403
    assert client.get(f"{URL}/revisions", headers=headers(REVIEWER)).status_code == 403
    view = client.get(URL, headers=headers(ADMIN))
    assert view.status_code == 200, view.text
    data = view.json()
    assert data["max_output_tokens_ceiling"] == 4000
    assert (data["max_model_steps_ceiling"], data["tree_max_model_steps_ceiling"]) == (16, 48)
    assert (data["max_tokens_ceiling"], data["tree_max_tokens_ceiling"], data["tree_max_seconds_ceiling"]) == (
        400_000, 1_200_000, 900)
    assert data["effective_max_tokens"] == 400_000
    assert (data["default_reasoning_summary"], data["reasoning_summary_available"]) == ("auto", True)
    assert "model-coordinator" in data["model_catalog"]
    assert put(client, headers, data["version"], user=REVIEWER, max_output_tokens=100).status_code == 403


def test_save_validates_versions_idempotency_and_audit(settings_api, engine):
    client, _, headers = settings_api
    version = client.get(URL, headers=headers(ADMIN)).json()["version"]

    too_many = put(client, headers, version, max_output_tokens=4001)
    assert (too_many.status_code, too_many.json()["code"]) == (422, "invalid_configuration")
    unknown = put(client, headers, version, model_ref="model-khong-co")
    assert (unknown.status_code, unknown.json()["code"]) == (422, "invalid_configuration")

    saved = put(client, headers, version, key="model-settings-1", max_output_tokens=1500, model_ref="model-specialist")
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert (data["version"], data["max_output_tokens"], data["model_ref"]) == (version + 1, 1500, "model-specialist")
    assert data["effective_max_output_tokens"] == 1500 and data["updated_by"] == ADMIN
    assert audits(engine, "org.model_settings.applied")[-1]["reason_code"] == f"revision_{version + 1}"

    replay = put(client, headers, version, key="model-settings-1", max_output_tokens=1500, model_ref="model-specialist")
    assert (replay.status_code, replay.json()["version"]) == (200, version + 1)
    reused = put(client, headers, version, key="model-settings-1", max_output_tokens=10)
    assert reused.status_code == 409
    stale = put(client, headers, version, max_output_tokens=10)
    assert stale.status_code == 409


def test_new_run_pins_org_tokens_capped_by_env_and_model_for_every_agent(settings_api, engine, database_url,
                                                                           monkeypatch):
    client, _, headers = settings_api
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.contexts = []
    LifecycleModel.script = lambda c: FinalOutcome(summary="Xong")

    version = client.get(URL, headers=headers(ADMIN)).json()["version"]
    # API cho tới 4000; worker của test chạy với CAI_MODEL_MAX_OUTPUT_TOKENS = 1000 nên run pin 1000.
    assert put(client, headers, version, max_output_tokens=3000, model_ref="model-specialist").status_code == 200

    send(client, headers, ANALYST, "Đọc số liệu")
    with postgres_checkpointer(database_url) as cp:
        finished = worker(engine, cp).poll_once()
    with engine.connect() as conn:
        snapshot = load_snapshot(conn, finished.run_id)
    assert snapshot.max_output_tokens == 1000
    assert {agent.model_ref for agent in snapshot.agents} == {"model-specialist"}


def test_budgets_and_reasoning_are_validated_against_env(settings_api, monkeypatch):
    client, _, headers = settings_api
    version = client.get(URL, headers=headers(ADMIN)).json()["version"]
    for fields in ({"max_model_steps": 17}, {"tree_max_model_steps": 49},
                   {"max_model_steps": 10, "tree_max_model_steps": 8},  # cây nhỏ hơn một run
                   {"tree_max_model_steps": 8}):  # cây nhỏ hơn budget một run của env (16)
        response = put(client, headers, version, **fields)
        assert (response.status_code, response.json()["code"]) == (422, "invalid_configuration"), fields

    monkeypatch.setenv("CAI_REASONING_SUMMARY", "off")
    view = client.get(URL, headers=headers(ADMIN)).json()
    assert view["reasoning_summary_available"] is False and view["effective_reasoning_summary"] == "off"
    assert put(client, headers, version, reasoning_summary="detailed").status_code == 422
    assert put(client, headers, version, reasoning_summary="off").status_code == 200


def test_history_lists_revisions_newest_first(settings_api):
    client, _, headers = settings_api
    version = client.get(URL, headers=headers(ADMIN)).json()["version"]
    assert put(client, headers, version, max_output_tokens=1200).status_code == 200
    assert put(client, headers, version + 1, max_model_steps=8, reasoning_summary="detailed").status_code == 200

    history = client.get(f"{URL}/revisions", headers=headers(ADMIN))
    assert history.status_code == 200, history.text
    items = history.json()["items"]
    assert [item["version"] for item in items[:2]] == [version + 2, version + 1]
    assert (items[0]["max_model_steps"], items[0]["reasoning_summary"], items[0]["max_output_tokens"]) == (
        8, "detailed", None)
    assert items[1]["max_output_tokens"] == 1200 and items[1]["updated_by"] == ADMIN

    page = client.get(f"{URL}/revisions", headers=headers(ADMIN), params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    rest = client.get(f"{URL}/revisions", headers=headers(ADMIN),
                      params={"limit": 1, "cursor": page["next_cursor"]}).json()
    assert rest["items"][0]["version"] == version + 1


def test_new_run_pins_budgets_and_reasoning_only_when_org_overrides(settings_api, engine, database_url, monkeypatch):
    client, _, headers = settings_api
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.contexts = []
    LifecycleModel.script = lambda c: FinalOutcome(summary="Xong")

    def run_snapshot():
        send(client, headers, ANALYST, "Đọc số liệu")
        with postgres_checkpointer(database_url) as cp:
            finished = worker(engine, cp).poll_once()
        with engine.connect() as conn:
            return load_snapshot(conn, finished.run_id)

    # Không ghi đè: snapshot không có field mới (giữ digest như trước Spec 033 / 036).
    plain = run_snapshot().model_dump(mode="json")
    assert not {"max_model_steps", "tree_max_model_steps", "reasoning_summary", "max_tokens", "tree_max_tokens",
                "tree_max_seconds"} & plain.keys()

    version = client.get(URL, headers=headers(ADMIN)).json()["version"]
    assert put(client, headers, version, max_model_steps=6, tree_max_model_steps=12,
               reasoning_summary="off").status_code == 200
    snapshot = run_snapshot()
    # Worker của test chạy với budget env 16/48 (RunnerSettings mặc định) và CAI_REASONING_SUMMARY=auto.
    assert (snapshot.max_model_steps, snapshot.tree_max_model_steps, snapshot.reasoning_summary) == (6, 12, "off")


def test_token_and_time_budgets_are_validated_and_pinned_only_when_lower(settings_api, engine, database_url,
                                                                        monkeypatch):
    # Spec 036: org chỉ hạ được trần token/thời gian; token cây không nhỏ hơn token một run; run mới pin giá trị khác env.
    client, _, headers = settings_api
    version = client.get(URL, headers=headers(ADMIN)).json()["version"]
    for fields in ({"max_tokens": 400_001}, {"tree_max_tokens": 1_200_001}, {"tree_max_seconds": 901},
                   {"max_tokens": 300_000, "tree_max_tokens": 200_000}, {"tree_max_tokens": 300_000}):
        response = put(client, headers, version, **fields)
        assert (response.status_code, response.json()["code"]) == (422, "invalid_configuration"), fields
    saved = put(client, headers, version, max_tokens=100_000, tree_max_tokens=300_000, tree_max_seconds=600)
    assert saved.status_code == 200, saved.text
    view = saved.json()
    assert (view["effective_max_tokens"], view["effective_tree_max_tokens"], view["effective_tree_max_seconds"]) == (
        100_000, 300_000, 600)

    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.contexts = []
    LifecycleModel.script = lambda c: FinalOutcome(summary="Xong")
    send(client, headers, ANALYST, "Đọc số liệu")
    with postgres_checkpointer(database_url) as cp:
        finished = worker(engine, cp).poll_once()
    with engine.connect() as conn:
        snapshot = load_snapshot(conn, finished.run_id)
    assert (snapshot.max_tokens, snapshot.tree_max_tokens, snapshot.tree_max_seconds) == (100_000, 300_000, 600)
    # Lượt model của run thấy dòng ngân sách theo giá trị đã pin.
    assert "~100000/100000 token" in LifecycleModel.contexts[-1].budget
