"""Tạo và tắt/bật agent qua platform (Spec 014) trên PostgreSQL + HTTP + runner thật.

Template `_sample` (org-sample): `ops-manager` (user-sample-manager) có `agent.create`; tắt/bật agent và gắn agent mới dưới
agent cha cần `agent.configure` nên chỉ `org-admin` (user-sample-admin) làm được (Spec 058 §12: người giám sát không tự có).
Model scripted, dữ liệu tổng hợp; không gọi model/network thật.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from harness.coordination import runner
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, routine_occurrences, routines
from task_services.routines import RoutineServices
from tests.template_fixtures import load_template_dir
from template.model import Permission
from test_template_platform import (  # noqa: F401
    ANALYST, CONFIG, DIRECTOR, MANAGER, NO_ROLE, ORCH, ORG, READER, REPO, REVIEWER, ROUTINE, current_version, sample,
    seed,
)
from tests.template_fixtures import FIXTURE_TEMPLATES

ADMIN = "user-sample-admin"


def new_id():
    # Principal là toàn cục trong DB test dùng chung: mỗi test tạo agent với ID riêng.
    return f"kho-tro-ly-{uuid.uuid4().hex[:8]}"


def body(version, **changes):
    return {"expected_template_version": version, "member_id": new_id(), "display_name": "Trợ lý kho",
            "position": "Tra cứu số liệu kho", "responsibilities": "Đọc số liệu kho khi được giao",
            "instructions": "Dùng metrics_query; chỉ báo số có nguồn.", "supervisor_role": "ops-manager",
            "tools": ["metrics_query"], "delegates": [READER], "effects": ["assign_task"], "reports_to": None} | changes


def audits(engine, event):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == ORG, audit_events.c.event == event)
                            .order_by(audit_events.c.created_seq)).mappings().all()


def create(client, headers, user=MANAGER, key=None, **changes):
    version = current_version_of(client, headers, user)
    return client.post("/api/v1/agents", json=body(version, **changes),
                       headers=headers(user) | ({"Idempotency-Key": key} if key else {}))


def current_version_of(client, headers, user):
    response = client.get("/api/v1/templates/current", headers=headers(user))
    return response.json()["version"]


def set_status(client, headers, agent_id, disabled, user=ADMIN, version=None):
    version = version if version is not None else current_version_of(client, headers, user)
    return client.post(f"/api/v1/agents/{agent_id}/status", headers=headers(user),
                       json={"expected_template_version": version, "disabled": disabled})


def members_disabled(client, headers, user):
    """`disabled` theo member trong danh bạ (`GET /members`), chỉ cho các member test này kiểm."""
    items = client.get("/api/v1/members", headers=headers(user)).json()["items"]
    return {item["member_id"]: item["disabled"] for item in items if item["member_id"] in (ANALYST, ORCH, MANAGER)}


def open_chat(client, headers, agent_id, user=MANAGER):
    return client.post("/api/v1/conversations", json={"target_agent_id": agent_id}, headers=headers(user))


# --- Quyền và lựa chọn (acceptance 1, 2) ---


def test_only_role_with_agent_create_sees_options_limited_to_what_it_holds(sample, engine):
    client, services, headers = sample
    options = client.get("/api/v1/agents/creation-options", headers=headers(MANAGER))
    assert options.status_code == 200, options.text
    data = options.json()
    assert data["template_version"] == current_version(engine)
    assert data["supervisor_roles"] == ["ops-manager"] and data["default_model_ref"] == "model-specialist"
    # Manager có template.propose nên gắn được cả template_request_change (agent gửi yêu cầu sửa Template thay người
    # chạy).
    assert [t["tool_id"] for t in data["tool_options"]] == [
        "metrics_query", "memory", "template_request_change", "routine_list", "routine_create", "routine_update",
        "routine_delete", "files_save"]
    assert [c["corpus_id"] for c in data["corpus_options"]] == ["stock-policy"]
    assert {d["agent_id"] for d in data["delegate_options"]} == {ORCH, ANALYST, READER}
    assert [e["effect_type"] for e in data["effect_options"]] == ["assign_task"]
    # Gắn dưới cha cần agent.configure trên cha; người giám sát không tự có (Spec 058 §12) nên không có cha nào để chọn.
    assert data["parent_options"] == []
    # Spec 048: quy ước chung của Template (AGENTS.md) — agent mới cũng nhận; form chỉ hiển thị (không sửa).
    shared = load_template_dir(FIXTURE_TEMPLATES / "_sample").shared_instructions
    assert shared and data["shared_instructions"] == shared
    # org-admin mẫu có toàn quyền để kiểm thử, kể cả agent.create.
    assert client.get("/api/v1/agents/creation-options", headers=headers(ADMIN)).status_code == 200
    for user in (DIRECTOR, REVIEWER, NO_ROLE):
        denied = client.get("/api/v1/agents/creation-options", headers=headers(user))
        assert denied.status_code == 403, (user, denied.text)
        assert client.post("/api/v1/agents", json=body(data["template_version"]),
                           headers=headers(user)).status_code == 403
    # Người của org khác chỉ thấy Template của org mình.
    assert current_version(engine) == data["template_version"]


def test_create_agent_new_version_audit_idempotency_and_conflict(sample, engine):
    client, services, headers = sample
    before = current_version(engine)
    key = uuid.uuid4().hex
    payload = body(before)
    NEW = payload["member_id"]
    created = client.post("/api/v1/agents", json=payload, headers=headers(MANAGER) | {"Idempotency-Key": key})
    assert created.status_code == 201, created.text
    receipt = created.json()
    assert receipt == {"agent_id": NEW, "template_version": before + 1, "disabled": False, "revision": 0}
    replay = client.post("/api/v1/agents", json=payload, headers=headers(MANAGER) | {"Idempotency-Key": key})
    assert (replay.status_code, replay.json()) == (201, receipt)  # cùng key + payload: trả lại kết quả cũ
    other = client.post("/api/v1/agents", json=payload | {"display_name": "Khác"},
                        headers=headers(MANAGER) | {"Idempotency-Key": key})
    assert other.status_code == 409  # cùng key, khác nội dung
    assert current_version(engine) == before + 1
    stale = client.post("/api/v1/agents", json=body(before), headers=headers(MANAGER))
    assert stale.status_code == 409  # tranh chấp version
    duplicate = create(client, headers, member_id=NEW)
    assert duplicate.status_code == 409
    event = audits(engine, "agent.created")[-1]
    assert (event["actor_id"], event["resource_id"], event["reason_code"]) == (
        MANAGER, NEW, f"template_version_{before + 1}")

    # Agent mới: giám sát bởi người tạo (đọc được, không tự lưu cấu hình), role người tạo chat được; role khác không.
    config = client.get(f"/api/v1/agents/{NEW}/configuration", headers=headers(MANAGER)).json()
    assert (config["can_configure"], config["can_propose"]) == (False, True)
    # Admin (role.manage) được thêm agent.read + agent.configure trên agent mới để duyệt/lưu cấu hình của nó.
    assert client.get(f"/api/v1/agents/{NEW}/configuration", headers=headers(ADMIN)).json()["can_configure"] is True
    assert config["tool_ids"] == ["metrics_query"] and config["delegate_agent_ids"] == [READER]
    assert config["model_ref"] == "model-specialist" and config["disabled"] is False
    assert config["shared_instructions"].startswith("# Quy ước chung")  # Spec 048: chỉ đọc
    # Gắn dưới agent cha là sửa cấu hình của cha nên người giám sát không tự làm được: agent mới đứng độc lập.
    orch = client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers(MANAGER)).json()
    assert NEW not in orch["delegate_agent_ids"]
    member = client.get(f"/api/v1/members/{NEW}", headers=headers(MANAGER)).json()
    assert member["supervisor_ref"] == MANAGER and member["reports_to"] is None
    assert open_chat(client, headers, NEW).status_code == 201
    assert open_chat(client, headers, NEW, user=REVIEWER).status_code == 403


def test_create_rejects_escalation_with_clear_reason(sample, engine):
    client, services, headers = sample
    # Template biến thể: reviewer cũng có agent.create nhưng không giữ quyền của ops-manager.
    base = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    roles = tuple(role.model_copy(update={"permissions": (*role.permissions, Permission(
        action="agent.create", resource=f"org:{ORG}"))}) if role.role_id == "reviewer" else role for role in base.roles)
    seed(engine, base.model_copy(update={"roles": roles}))
    before = current_version(engine)
    minimal = dict(supervisor_role="reviewer", tools=[], delegates=[], effects=[], reports_to=None)
    cases = [
        (dict(minimal, supervisor_role="ops-manager"), "supervisor_role_not_held:ops-manager"),
        (dict(minimal, delegates=[ANALYST]), f"delegate_not_held:{ANALYST}"),
        (dict(minimal, effects=["assign_task"]), "effect_not_held:assign_task"),
        (dict(minimal, reports_to=ORCH), f"parent_not_configurable:{ORCH}"),
        (dict(minimal, tools=["knowledge_search"]), "tool_not_held:knowledge_search"),
        # Spec 016 Q9e'' (acceptance 7): reviewer không chạy được agent nào có metrics_query nên không gắn được,
        # dù role vẫn có `source.read` để đọc số liệu được trích trong task giao cho mình.
        (dict(minimal, tools=["metrics_query"]), "tool_not_held:metrics_query"),
    ]
    for changes, reason in cases:
        response = create(client, headers, user=REVIEWER, **changes)
        assert response.status_code == 403, (changes, response.text)
        assert reason in response.json()["message"], response.text
    # Chỉ gắn thứ reviewer có (corpus stock-policy qua readers): được phép.
    ok = create(client, headers, user=REVIEWER, **dict(minimal, corpora=["stock-policy"]))
    assert ok.status_code == 201, ok.text
    assert current_version(engine) == before + 1
    # Q9e'': ops-manager chạy được stock-analyst (có metrics_query) nên gắn được metrics_query.
    assert create(client, headers, user=MANAGER, tools=["metrics_query"]).status_code == 201
    # Validator Template vẫn áp nguyên: tham chiếu lạ → 422.
    invalid = create(client, headers, user=MANAGER, delegates=["khong-co"])
    assert invalid.status_code == 422, invalid.text
    # Gắn dưới agent cha là sửa cấu hình của cha: người giám sát không tự có agent.configure nên bị từ chối rõ lý do.
    under_parent = create(client, headers, user=MANAGER, reports_to=ORCH)
    assert under_parent.status_code == 403 and f"parent_not_configurable:{ORCH}" in under_parent.json()["message"]


def test_production_allows_create_and_status_by_role(sample, engine, monkeypatch):
    """Spec 112 §3.8: ở production tạo và tắt/bật agent chỉ theo quyền của role (như mọi môi trường), có audit."""
    client, services, headers = sample
    monkeypatch.setenv("CAI_ENV", "production")
    assert client.get("/api/v1/agents/creation-options", headers=headers(MANAGER)).status_code == 200
    created = create(client, headers, user=MANAGER)
    assert created.status_code == 201, created.text
    denied = set_status(client, headers, ANALYST, True, user=REVIEWER)
    assert denied.status_code == 403 and denied.json()["code"] == "forbidden"
    assert set_status(client, headers, ANALYST, True).status_code == 200
    assert set_status(client, headers, ANALYST, False).status_code == 200
    assert audits(engine, "agent.disabled")[-1]["resource_id"] == ANALYST
    assert audits(engine, "agent.enabled")[-1]["resource_id"] == ANALYST


# --- Tắt / bật (acceptance 4, 5) ---


class LifecycleModel:
    contexts: list = []
    script = None

    def __init__(self, client, registry, **settings):
        pass

    def decide(self, c):
        type(self).contexts.append(c)
        return type(self).script(c)


def worker(engine, cp):
    return runner.build_worker(engine, cp, runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100))


def send(client, headers, agent_id, text, user=MANAGER):
    conversation = open_chat(client, headers, agent_id, user)
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": agent_id, "text": text})
    assert posted.status_code == 202, posted.text
    return conversation_id


def test_disable_blocks_new_requests_keeps_running_run_hides_delegate_and_enable_restores(
        sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.contexts = []
    LifecycleModel.script = lambda c: (HumanRequestOutcome(wait_reason="input", question="Kho nào?")
                                       if not c.history else FinalOutcome(summary="Xong"))

    # Run đang chạy trước khi tắt.
    send(client, headers, ANALYST, "Đọc số liệu")
    with postgres_checkpointer(database_url) as cp:
        waiting = worker(engine, cp).poll_once()
    assert waiting.status == "waiting_human"

    before = current_version(engine)
    disabled = set_status(client, headers, ANALYST, True)
    assert disabled.status_code == 200, disabled.text
    receipt = disabled.json()
    assert (receipt["agent_id"], receipt["template_version"], receipt["disabled"]) == (ANALYST, before + 1, True)
    assert receipt["revision"] >= 1  # revision của agent tăng mỗi lần sửa/tắt/bật (DB test dùng chung)
    assert set_status(client, headers, ANALYST, False, version=before).status_code == 409  # tranh chấp version
    assert set_status(client, headers, ANALYST, True, user=REVIEWER).status_code == 403  # thiếu agent.configure
    assert audits(engine, "agent.disabled")[-1]["resource_id"] == ANALYST
    listed = {a["agent_id"]: a for a in client.get("/api/v1/agents", headers=headers(MANAGER)).json()["items"]}
    assert listed[ANALYST]["disabled"] is True and listed[ORCH]["disabled"] is False
    # Danh bạ cũng báo agent bị tắt, cho mọi member (không cần agent.read) và cả ở production.
    assert members_disabled(client, headers, NO_ROLE) == {ANALYST: True, ORCH: False, MANAGER: False}
    with monkeypatch.context() as production:
        production.setenv("CAI_ENV", "production")
        assert members_disabled(client, headers, MANAGER) == {ANALYST: True, ORCH: False, MANAGER: False}
        # Spec 112 §3.8: production cũng đọc cấu hình theo quyền (MANAGER có agent.read), không còn chặn theo môi trường.
        prod_listed = {a["agent_id"]: a for a in client.get("/api/v1/agents", headers=headers(MANAGER)).json()["items"]}
        assert prod_listed[ANALYST]["disabled"] is True and prod_listed[ORCH]["disabled"] is False
    assert client.get(f"/api/v1/members/{ANALYST}", headers=headers(NO_ROLE)).json()["disabled"] is True

    # Request mới → agent_disabled; run đang chạy vẫn xong (đã pin version).
    new_chat = open_chat(client, headers, ANALYST)
    assert (new_chat.status_code, new_chat.json()["code"]) == (409, "agent_disabled")
    run = services.get_run(MANAGER, run_id=waiting.run_id)
    replied = client.post(f"/api/v1/runs/{waiting.run_id}/replies", headers=headers(MANAGER), json={
        "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "kho-a"})
    assert replied.status_code == 202, replied.text
    with postgres_checkpointer(database_url) as cp:
        assert worker(engine, cp).resume_replied_runs()[0].status == "succeeded"

    # Cha không thấy delegate bị tắt (vẫn còn trong delegates của cha).
    LifecycleModel.script = lambda c: FinalOutcome(summary="Tổng hợp")
    send(client, headers, ORCH, "Phân tích")
    with postgres_checkpointer(database_url) as cp:
        assert worker(engine, cp).poll_once().status == "succeeded"
    orch_context = [c for c in LifecycleModel.contexts if c.agent_id == ORCH][-1]
    assert [d.agent_id for d in orch_context.delegates] == [READER]
    assert client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers(MANAGER)).json()[
        "delegate_agent_ids"] == [ANALYST, READER]

    # Bật lại: nhận request mới, cha thấy lại delegate.
    enabled = set_status(client, headers, ANALYST, False)
    assert enabled.status_code == 200 and enabled.json()["disabled"] is False
    assert members_disabled(client, headers, NO_ROLE)[ANALYST] is False
    assert audits(engine, "agent.enabled")[-1]["resource_id"] == ANALYST
    assert open_chat(client, headers, ANALYST).status_code == 201
    send(client, headers, ORCH, "Phân tích lại")
    with postgres_checkpointer(database_url) as cp:
        worker(engine, cp).poll_once()
    orch_context = [c for c in LifecycleModel.contexts if c.agent_id == ORCH][-1]
    assert [d.agent_id for d in orch_context.delegates] == [ANALYST, READER]


def test_queued_request_and_trigger_for_disabled_agent_are_skipped_with_audit(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", LifecycleModel)
    LifecycleModel.script = lambda c: pytest.fail("agent bị tắt không được chạy")

    send(client, headers, ORCH, "Xếp hàng trước khi tắt")
    assert set_status(client, headers, ORCH, True).status_code == 200
    with postgres_checkpointer(database_url) as cp:
        processed = worker(engine, cp).poll_once()
    assert (processed.status, processed.reason) == ("denied", "agent_disabled")
    assert audits(engine, "worker.request_skipped")[-1]["reason_code"] == "agent_disabled"

    # Routine (trigger của Template) nhắm agent bị tắt: occurrence bỏ qua + audit. Routine từ Template bắt đầu tắt (Spec 165
    # RT-6): người dùng đã bật nó.
    due = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=5)
    with engine.begin() as conn:
        conn.execute(update(routines).where(routines.c.routine_id == ROUTINE).values(enabled=True, next_scheduled_at=due))
    try:
        assert RoutineServices(services).tick(due + timedelta(seconds=5), org_id=ORG) == []
    finally:  # module khác cùng database worker thấy routine của Template như mới seed (tắt)
        with engine.begin() as conn:
            conn.execute(update(routines).where(routines.c.routine_id == ROUTINE).values(
                enabled=False, next_scheduled_at=None))
    with engine.connect() as conn:
        status = conn.execute(select(routine_occurrences.c.status).where(
            routine_occurrences.c.routine_id == ROUTINE, routine_occurrences.c.scheduled_at == due)).scalar_one()
    assert status == "skipped"
    assert audits(engine, "routine.skipped")[-1]["reason_code"] == "agent_disabled"
    # Tắt không lan: agent mà ORCH giao việc vẫn chat được.
    assert open_chat(client, headers, ANALYST).status_code == 201


def test_agent_forms_hide_platform_model_refs(sample):
    """Form tạo/sửa agent chỉ liệt kê model chọn được cho agent; mục của bộ duyệt tự động và bộ tóm tắt hội thoại ẩn."""
    client, _, headers = sample
    options = client.get("/api/v1/agents/creation-options", headers=headers(MANAGER)).json()
    config = client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers(MANAGER)).json()
    for catalog in (options["model_catalog"], config["model_catalog"]):
        assert "model-coordinator" in catalog and "model-specialist" in catalog
        assert "model-approval-classifier" not in catalog and "model-history-summarizer" not in catalog
    assert options["default_model_ref"] in options["model_catalog"] and set(options["model_labels"]) == set(options["model_catalog"])
