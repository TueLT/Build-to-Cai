"""Org dùng Template trên PostgreSQL + HTTP + runner thật (Spec 009 phase B).

Model scripted; nguồn là file tổng hợp của chính Template qua source registry (Spec 009 §6:
`metrics_query` từ `fixtures/stock-metrics.json`, corpus full_context `stock-policy`). Không gọi
model/network thật.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, update

from agents.effective import effective_registry
from api.main import create_app
from harness.coordination import runner
from harness.runtime.types import (
    DelegateOutcome, DelegationRequest, FinalOutcome, EffectPayload, HumanRequestOutcome, MetricQuery,
    Observation, ProposalDraft, Report, ToolRequestOutcome,
)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import (
    member_profiles, messages, notifications, principals, role_memberships, routines, run_config_snapshots,
    template_current, template_versions, turn_requests, user_preferences,
)
from task_services.platform import PlatformServices
from tests.db_support import set_approval_mode
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.errors import TemplateNotConfigured
from template.policy import TemplatePolicyDocument
from template.repository import policy_repository
from template.runtime import TemplateAgentRegistry
from template.store import TemplateStore, routine_id_for
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / "configs"
PEOPLE = FIXTURE_PEOPLE
ORG = "org-sample"
MANAGER, DIRECTOR, ADMIN = "user-sample-manager", "user-sample-director", "user-sample-admin"
REVIEWER, NO_ROLE = "user-sample-reviewer-1", "user-sample-no-role"
ORCH, ANALYST, READER = "sample-orchestrator", "stock-analyst", "policy-reader"
ROUTINE = routine_id_for(ORG, "daily-stock-review")


def seed(engine, template: Template | None = None):
    """Seed version mới của _sample (force nếu org đã có); trả version."""
    template = template or load_template_dir(FIXTURE_TEMPLATES / "_sample")
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG)).scalar_one_or_none()
    profiles = bind_people(load_people_file(PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None).version


def current_version(engine):
    with engine.connect() as conn:
        return conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG)).scalar_one()


@pytest.fixture
def sample(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    seed(engine)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        def headers(user=MANAGER):
            return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}
        yield client, services, headers


def test_seed_syncs_agent_principals_and_routines(engine):
    base = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    seed(engine, base)
    with engine.connect() as conn:
        routine = conn.execute(select(routines).where(routines.c.routine_id == ROUTINE)).mappings().one()
        statuses = dict(conn.execute(select(principals.c.principal_id, principals.c.status).where(principals.c.org_id == ORG)).all())
    # Creator là người giám sát của agent đích (quyết định 24/09), không phải scheduler.
    assert (routine["creator_id"], routine["agent_id"], routine["schedule"], routine["timezone"]) == (
        MANAGER, ORCH, "07:30", "Asia/Ho_Chi_Minh")
    # Spec 165 (RT-6): routine từ Template bắt đầu tắt; người dùng xem rồi bật.
    assert not routine["enabled"] and routine["next_scheduled_at"] is None and routine["conversation_id"]
    assert all(statuses[agent] == "active" for agent in (ORCH, ANALYST, READER))

    with engine.begin() as conn:
        routine = conn.execute(update(routines).where(routines.c.routine_id == ROUTINE).values(
            enabled=True, next_scheduled_at=datetime.now(UTC) + timedelta(hours=1), version=routine["version"] + 1,
        ).returning(routines)).mappings().one()

    # Version mới bỏ policy-reader và trigger: agent bị disable, routine tắt (không xóa).
    content = base.model_dump(mode="json")
    content["agents"] = [a for a in content["agents"] if a["member_id"] != READER]
    next(a for a in content["agents"] if a["member_id"] == ORCH)["delegates"] = [ANALYST]
    content["triggers"] = []
    seed(engine, Template.model_validate(content))
    with engine.connect() as conn:
        assert conn.execute(select(principals.c.status).where(principals.c.org_id == ORG, principals.c.principal_id == READER)).scalar_one() == "disabled"
        dropped = conn.execute(select(routines).where(routines.c.routine_id == ROUTINE)).mappings().one()
    assert not dropped["enabled"] and dropped["next_scheduled_at"] is None and dropped["version"] == routine["version"] + 1
    assert READER not in effective_registry(engine, CONFIG, ORG).agents()

    seed(engine, base)
    with engine.connect() as conn:
        assert conn.execute(select(principals.c.status).where(principals.c.org_id == ORG, principals.c.principal_id == READER)).scalar_one() == "active"
        restored = conn.execute(select(routines).where(routines.c.routine_id == ROUTINE)).mappings().one()
    # Trigger trở lại: routine giữ nguyên, nhưng đồng bộ không tự bật lại (RT-6).
    assert not restored["enabled"] and restored["creator_id"] == MANAGER
    assert restored["conversation_id"] == routine["conversation_id"]


def test_template_routine_conversation_is_awaiting_until_first_run(sample, engine):
    """Spec 140 §1: routine từ Template mở sẵn hội thoại cho người giám sát; tới lần chạy đầu (tin đầu tiên vào hội
    thoại), danh sách đánh dấu `awaiting_routine` để web không tính là hội thoại người đó đã giao việc."""
    client, _services, headers = sample
    own = client.post("/api/v1/conversations", headers=headers(), json={"target_agent_id": ORCH})
    assert own.status_code == 201, own.text

    def listed():
        response = client.get("/api/v1/conversations", headers=headers())
        assert response.status_code == 200, response.text
        return {item["conversation_id"]: item["awaiting_routine"] for item in response.json()["items"]}

    routine = client.get(f"/api/v1/routines/{ROUTINE}", headers=headers()).json()
    # DB dùng chung trong một worker: chỉ xét hai hội thoại của test này.
    flags = listed()
    assert (flags[routine["conversation_id"]], flags[own.json()["conversation_id"]]) == (True, False)
    # Lần chạy đầu ghi tin của routine vào hội thoại (RoutineServices._enqueue); không xếp request để test sau không thấy.
    with engine.begin() as conn:
        conn.execute(insert(messages).values(message_id=f"msg_{uuid.uuid4().hex}", org_id=ORG,
                                             conversation_id=routine["conversation_id"], sequence=1, author_ref=MANAGER,
                                             text="Rà soát tồn kho"))
    assert listed()[routine["conversation_id"]] is False


def test_policy_and_registry_come_only_from_template(engine):
    seed(engine)
    repository = policy_repository(engine)
    template_policy = repository.current_policy(ORG)
    assert isinstance(template_policy, TemplatePolicyDocument)
    assert repository.get_policy(ORG, template_policy.policy_version) is template_policy
    assert isinstance(effective_registry(engine, CONFIG, ORG), TemplateAgentRegistry)
    # Org chưa có Template: fail closed, không có fallback file policy/agent (Phase F).
    with pytest.raises(TemplateNotConfigured):
        repository.current_policy("org-without-template")
    with pytest.raises(TemplateNotConfigured):
        effective_registry(engine, CONFIG, "org-without-template")
    # Cùng nội dung + cùng member → cùng policy_version dù là version Template khác.
    seed(engine)
    assert repository.current_policy(ORG).policy_version == template_policy.policy_version
    # Member đổi (role gán thêm) → policy đổi ngay, không cần restart.
    with engine.begin() as conn:
        conn.execute(role_memberships.insert().values(org_id=ORG, template_version=current_version(engine),
                                                      principal_id=NO_ROLE, role_id="ops-manager"))
    changed = repository.current_policy(ORG)
    assert changed.policy_version != template_policy.policy_version
    assert any(g.principal_id == NO_ROLE and g.action.value == "agent.execute" for g in changed.grants)
    seed(engine)


def test_org_without_template_gets_clear_error_from_api_and_worker(engine, database_url, monkeypatch):
    """Principal của org chưa có Template: API trả 409 `template_not_configured`, worker kết thúc
    request với lý do rõ ràng thay vì chạy theo cấu hình file."""
    org, user, agent = (f"{kind}-{uuid.uuid4().hex[:12]}" for kind in ("org-none", "user", "agent"))
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    services = PlatformServices(engine, policies=policy_repository(engine))
    for principal, kind in ((user, "user"), (agent, "agent")):
        services.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        headers = {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}
        for response in (client.post("/api/v1/conversations", json={"target_agent_id": agent}, headers=headers),
                         client.get("/api/v1/members", headers=headers),
                         client.get("/api/v1/templates/current", headers=headers),
                         client.get("/api/v1/agents", headers=headers)):
            assert response.status_code == 409, response.text
            assert response.json()["code"] == "template_not_configured"
            assert org in response.json()["message"]
    # Request đã xếp hàng (ví dụ tạo trước khi bỏ đường file) không chạy; slot được giải phóng.
    conversation = services.queue.create_conversation(org_id=org, created_by=user, target_agent_id=agent)
    services.queue.enqueue(org_id=org, conversation_id=conversation, requester_id=user, text_body="Chào",
                           target_agent_id=agent, idempotency_key=uuid.uuid4().hex, payload_digest="d",
                           correlation_id=uuid.uuid4().hex)
    settings = runner.RunnerSettings(CONFIG, org, .1, 10, 1000, timedelta(hours=1), 100)
    with postgres_checkpointer(database_url) as cp:
        processed = runner.build_worker(engine, cp, settings).poll_once()
    assert (processed.status, processed.run_id, processed.reason) == ("failed", None, "template_not_configured")
    with engine.connect() as conn:
        assert conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == processed.request_id)).scalar_one() == "finished"


def _save(client, headers, agent_id, **changes):
    view = client.get(f"/api/v1/agents/{agent_id}/configuration", headers=headers(MANAGER)).json()
    body = {key: view[key] for key in ("name", "description", "role", "instructions", "model_ref", "skill_ids",
                                       "tool_ids", "delegate_agent_ids")}
    return body | {"expected_version": view["version"]} | changes


def test_config_editor_creates_template_version_for_supervisor_only(sample, engine):
    client, services, headers = sample
    listed = client.get("/api/v1/agents", headers=headers(REVIEWER))
    # Danh bạ agent đọc được với mọi member; cấu hình đầy đủ cần agent.read.
    assert listed.status_code == 200 and {a["agent_id"] for a in listed.json()["items"]} == {ORCH, ANALYST, READER}
    # Sửa đổi 12/10/2026 (F9): `can_execute` = viewer có `agent.execute` (thanh bên, mặc định "Giao cho").
    runnable = {a["agent_id"]: a["can_execute"]
                for a in client.get("/api/v1/agents", headers=headers(MANAGER)).json()["items"]}
    assert runnable[ORCH] is True
    # Sửa đổi 13/10/2026: `administers_template` = agent bind `template_update` (trợ lý quản trị); Template mẫu không có agent nào.
    assert not any(a["administers_template"] for a in client.get("/api/v1/agents", headers=headers(MANAGER)).json()["items"])
    # Spec 140 §1 (ON-8): việc gợi ý khai trong Template và skill đang bind (gợi ý dự phòng), mọi member đều đọc được.
    hints = {a["agent_id"]: (a["starters"], a["skills"]) for a in listed.json()["items"]}
    assert hints[ORCH] == (["Rà soát tồn kho kho A tuần này", "Mặt hàng nào sắp hết hàng?"], [])
    assert hints[ANALYST][0] == [] and [skill["skill_id"] for skill in hints[ANALYST][1]] == ["stock-review"]
    assert hints[ANALYST][1][0]["name"] and hints[READER] == ([], [])
    assert not any(a["can_execute"] for a in client.get("/api/v1/agents", headers=headers(NO_ROLE)).json()["items"])
    assert client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers(REVIEWER)).status_code == 403
    assert client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers(DIRECTOR)).status_code == 200
    assert client.get(f"/api/v1/agents/{ANALYST}/configuration", headers=headers(DIRECTOR)).status_code == 403
    view = client.get(f"/api/v1/agents/{ANALYST}/configuration", headers=headers()).json()
    assert view["tool_catalog"] == ["metrics_query", "memory", "template_request_change", "plan_update",
                                  "routine_list", "routine_create", "routine_update", "routine_delete", "files_save"]
    assert view["skill_catalog"] == ["stock-review"]
    assert (view["role"], view["tool_ids"]) == ("Specialist số liệu tồn kho", ["metrics_query"])

    before = current_version(engine)
    body = _save(client, headers, ANALYST, instructions="Chỉ dùng metrics_query; ghi rõ kho và ngày.",
                 role="Specialist số liệu kho (đã sửa)")
    for user in (DIRECTOR, REVIEWER, NO_ROLE):
        denied = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=body, headers=headers(user))
        assert denied.status_code == 403, (user, denied.text)
    assert current_version(engine) == before

    key = uuid.uuid4().hex
    saved = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=body,
                        headers=headers(ADMIN) | {"Idempotency-Key": key})
    assert saved.status_code == 201, saved.text
    assert saved.json()["revision"] == body["expected_version"] + 1
    replay = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=body,
                         headers=headers(ADMIN) | {"Idempotency-Key": key})
    assert replay.json() == saved.json() and current_version(engine) == before + 1
    stale = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=body, headers=headers(ADMIN))
    assert stale.status_code == 409

    stored = TemplateStore(engine).current(ORG)
    edited = next(a for a in stored.template.agents if a.member_id == ANALYST)
    assert edited.instructions.startswith("Chỉ dùng metrics_query") and edited.position == "Specialist số liệu kho (đã sửa)"
    # Sửa cấu hình một agent không làm mất `starters` của agent khác (và của chính nó: lệnh sửa không mang field này).
    assert next(a for a in stored.template.agents if a.member_id == ORCH).starters == (
        "Rà soát tồn kho kho A tuần này", "Mặt hàng nào sắp hết hàng?")
    with engine.connect() as conn:
        created_by = conn.execute(select(template_versions.c.created_by).where(
            template_versions.c.org_id == ORG, template_versions.c.version == before + 1)).scalar_one()
        copied = conn.execute(select(func.count()).select_from(member_profiles).where(
            member_profiles.c.org_id == ORG, member_profiles.c.template_version == before + 1)).scalar_one()
        profile = conn.execute(select(member_profiles.c.position, member_profiles.c.supervisor_principal_id).where(
            member_profiles.c.org_id == ORG, member_profiles.c.template_version == before + 1,
            member_profiles.c.principal_id == ANALYST)).one()
        roles = conn.execute(select(func.count()).select_from(role_memberships).where(
            role_memberships.c.org_id == ORG, role_memberships.c.template_version == before + 1)).scalar_one()
    # 10 profile = 7 người (6 có role, gồm principal hệ thống `user-telegram-gateway` của Telegram
    # gateway — Spec 027) + 3 agent của Template; 6 role membership tương ứng.
    assert created_by == ADMIN and copied == 10 and roles == 6  # lưu bởi admin; người giám sát vẫn là MANAGER
    assert tuple(profile) == ("Specialist số liệu kho (đã sửa)", MANAGER)
    assert client.get(f"/api/v1/agents/{ANALYST}/configuration", headers=headers()).json()["instructions"] == edited.instructions

    # Validator của Template chặn cấu hình sai; version hiện hành không đổi.
    # Graph hợp nhất (Spec 015): agent có tool vẫn delegate được; vòng delegate thì bị chặn.
    for changes in [{"model_ref": "unknown"}, {"skill_ids": ["x"]}, {"delegate_agent_ids": ["ghost"], "tool_ids": []},
                    {"tool_ids": ["knowledge_search"]}, {"delegate_agent_ids": [ORCH]}]:
        response = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions",
                               json=_save(client, headers, ANALYST, **changes), headers=headers(ADMIN))
        assert response.status_code == 422, (changes, response.text)
    assert current_version(engine) == before + 1


def test_config_editor_sets_and_clears_template_skills(sample, engine):
    client, services, headers = sample
    view = client.get(f"/api/v1/agents/{ANALYST}/configuration", headers=headers()).json()
    assert view["skill_ids"] == ["stock-review"] and view["skill_catalog"] == ["stock-review"]
    (option,) = view["skill_options"]
    assert option["skill_id"] == "stock-review" and option["name"] == "Rà soát tồn kho theo kho"
    assert option["description"].startswith("Dùng khi") and "instructions" not in option
    assert client.get(f"/api/v1/agents/{ORCH}/configuration", headers=headers()).json()["skill_ids"] == []

    # Chỉ người có agent.configure (người giám sát) lưu được.
    before = current_version(engine)
    cleared = _save(client, headers, ANALYST, skill_ids=[])
    for user in (DIRECTOR, REVIEWER, NO_ROLE):
        denied = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=cleared, headers=headers(user))
        assert denied.status_code == 403, (user, denied.text)
    assert current_version(engine) == before

    saved = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions", json=cleared, headers=headers(ADMIN))
    assert saved.status_code == 201, saved.text
    assert saved.json()["skill_ids"] == [] and current_version(engine) == before + 1
    assert next(a for a in TemplateStore(engine).current(ORG).template.agents if a.member_id == ANALYST).skills == ()
    assert client.get(f"/api/v1/agents/{ANALYST}/configuration", headers=headers()).json()["skill_ids"] == []
    # Registry hiệu lực (run mới) không còn skill cho agent.
    assert effective_registry(engine, CONFIG, ORG).skill_instructions() == {}

    restored = client.post(f"/api/v1/agents/{ANALYST}/configuration-revisions",
                           json=_save(client, headers, ANALYST, skill_ids=["stock-review"]), headers=headers(ADMIN))
    assert restored.status_code == 201, restored.text
    assert current_version(engine) == before + 2
    stored = TemplateStore(engine).current(ORG).template
    assert next(a for a in stored.agents if a.member_id == ANALYST).skills == ("stock-review",)
    assert set(effective_registry(engine, CONFIG, ORG).skill_instructions()) == {"stock-review"}

    # Cùng luật validate như khi load: skill lạ, chọn trùng, agent thiếu tool skill cần.
    for agent_id, changes in [(ANALYST, {"skill_ids": ["ghost"]}),
                              (ANALYST, {"skill_ids": ["stock-review", "stock-review"]}),
                              (ANALYST, {"tool_ids": []}),
                              (READER, {"skill_ids": ["stock-review"]})]:
        response = client.post(f"/api/v1/agents/{agent_id}/configuration-revisions",
                               json=_save(client, headers, agent_id, **changes), headers=headers(ADMIN))
        assert response.status_code == 422, (agent_id, changes, response.text)
        assert "skill" in response.json()["message"], response.text
    assert current_version(engine) == before + 2


class TemplateFlowModel:
    """Model scripted cho _sample; ghi lại instructions thấy được và context đã nhận."""

    contexts: list = []
    instructions: list = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, c):
        type(self).contexts.append(c)
        type(self).instructions.append((c.agent_id, self.registry.get(c.agent_id).instructions))

        def delegate(agent_id, key):
            return DelegationRequest(delegation_key=key, target_agent_id=agent_id,
                                     objective="Phân tích tổng hợp cho test", allowed_scope_ref="ignored")
        if c.agent_id == ORCH and c.phase == "act":
            return DelegateOutcome(assignments=[delegate(ANALYST, "metrics"), delegate(READER, "policy")])
        if c.agent_id == ANALYST:
            if c.metrics_results:
                return FinalOutcome(summary="Đã đọc số liệu tổng hợp")
            return ToolRequestOutcome(tool="metrics_query", metric_query=MetricQuery(
                metric_id="don-xuat-tre", window_start="2026-09-08", window_end="2026-09-10", dimensions={"kho": ["kho-a"]}))
        if c.agent_id == READER:
            # Corpus full_context được nạp đầu run, không qua tool.
            assert [r.strategy for r in c.knowledge_results] == ["full_context"]
            return FinalOutcome(summary="Đã đối chiếu quy định kho trong context")
        source_ids = sorted({s.source_id for child in c.child_results.values()
                             for metric in child.metrics_results for s in metric.source_refs})
        # Claim số liệu (metric_id) phải cite metrics_query status ok trả về trong run (rules.yaml).
        observation = Observation(statement="Đơn xuất trễ ở kho-a tăng trong dữ liệu tổng hợp.", source_refs=source_ids,
                                  metric_id="don-xuat-tre")
        report = Report(observations=[observation], source_refs=source_ids, limitations=["Dữ liệu tổng hợp."])
        # recipient_ref chọn trong ứng viên platform đưa vào context, không chép từ prompt.
        # Effect của Template (tool ghi như routine_create cũng là effect, kind "tool").
        (effect,) = [item for item in c.effects if item.kind != "tool"]
        recipient = effect.candidates[0].principal_id
        return HumanRequestOutcome(wait_reason="approval", report=report, proposal=ProposalDraft(
            action=effect.effect_type, recipient_ref=recipient, payload=EffectPayload(
                title="Rà soát kho-a", summary="Kiểm tra đơn xuất trễ", observations=[observation],
                requested_followup="Kiểm tra thực tế", source_refs=source_ids, fields={"due_date": "2026-09-30"})))


def test_template_org_end_to_end_with_pinned_version_and_member_context(sample, engine, database_url, tmp_path, monkeypatch,
                                                                       request):
    client, services, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
    settings = runner.RunnerSettings(CONFIG, ORG, .1, 10, 1000, timedelta(hours=1), 100)
    pinned = current_version(engine)
    original = TemplateStore(engine).current(ORG).template
    original_instructions = next(a.instructions for a in original.agents if a.member_id == ORCH)

    # Spec 140 §8c: múi giờ requester đã chọn tới agent trong message của yêu cầu.
    set_approval_mode(engine, ORG, MANAGER, "auto")
    with engine.begin() as conn:
        conn.execute(update(user_preferences).where(user_preferences.c.org_id == ORG,
                                                    user_preferences.c.principal_id == MANAGER).values(timezone="Asia/Tokyo"))
    request.addfinalizer(lambda: set_approval_mode(engine, ORG, MANAGER, None))

    # Không có role → không mở được conversation với agent.
    assert client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(NO_ROLE)).status_code == 403
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert conversation.status_code == 201, conversation.text
    cid = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                         json={"target_agent_id": ORCH, "text": "Phân tích đơn xuất trễ ở kho-a."})
    assert posted.status_code == 202, posted.text

    with postgres_checkpointer(database_url) as cp:
        worker = runner.build_worker(engine, cp, settings)
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers()).json()
        assert len(run["child_refs"]) == 2 and run["proposal_id"]
        with engine.connect() as conn:
            snapshot = conn.execute(select(run_config_snapshots.c.snapshot).where(
                run_config_snapshots.c.run_id == processed.run_id)).scalar_one()
        assert snapshot["template"]["version"] == pinned and snapshot["template"]["org_id"] == ORG
        # Skill bind cho agent pin cùng snapshot của run (văn bản của Template version đã pin).
        assert set(snapshot["skills"]) == {"stock-review"} and "metrics_query" in snapshot["skills"]["stock-review"]

        # Context Builder: requester (cũng là người duyệt) + delegate, chỉ trường danh bạ.
        plan = next(c for c in TemplateFlowModel.contexts if c.agent_id == ORCH)
        members = {m.principal_id: m for m in plan.members}
        assert set(members) == {MANAGER, ANALYST, READER}
        assert members[MANAGER].relations == ["requester", "approver"] and members[MANAGER].role_ids == ["ops-manager"]
        assert plan.requester_timezone == "Asia/Tokyo"
        assert members[ANALYST].relations == ["delegate"] and members[ANALYST].kind == "agent"
        dumped = json.dumps(plan.model_dump(mode="json")["members"], ensure_ascii=False)
        assert "instructions" not in dumped and "model_ref" not in dumped
        specialist = next(c for c in TemplateFlowModel.contexts if c.agent_id == ANALYST)
        assert {m.principal_id for m in specialist.members} == {MANAGER}

        # Sửa agent giữa chừng: Template version mới, run đang chờ vẫn dùng version đã pin.
        body = _save(client, headers, ORCH, instructions="Instructions mới sau khi sửa.")
        assert client.post(f"/api/v1/agents/{ORCH}/configuration-revisions", json=body, headers=headers(ADMIN)).status_code == 201
        assert current_version(engine) == pinned + 1

        proposal = client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers()).json()
        assert client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(REVIEWER), json={
            "proposal_revision": proposal["revision"], "expected_version": proposal["version"],
            "choice": "approve"}).status_code == 403
        decided = client.post(f"/api/v1/approvals/{run['proposal_id']}/decisions", headers=headers(), json={
            "proposal_revision": proposal["revision"], "expected_version": proposal["version"], "choice": "approve"})
        assert decided.status_code == 202, decided.text
        resumed = worker.resume_decided_runs()
        assert resumed[0].status == "succeeded", resumed
        orchestrator_seen = {text for agent, text in TemplateFlowModel.instructions if agent == ORCH}
        assert orchestrator_seen == {original_instructions}

        # Effect tổng quát: proposal ghi ứng viên theo role (reviewer-2 không khả dụng bị loại),
        # task + notification cho người được chọn.
        assert proposal["action"] == "assign_task" and proposal["recipient_ref"] == REVIEWER
        assert proposal["candidates"] == [REVIEWER]
        effect = client.get(f"/api/v1/approvals/{run['proposal_id']}/effect",
                             params={"revision": proposal["revision"]}, headers=headers()).json()
        assert effect["status"] == "succeeded" and effect["task_ref"]
        task = client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=headers(REVIEWER))
        assert task.status_code == 200, task.text
        assert client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=headers(DIRECTOR)).status_code in {403, 404}
        inbox = client.get("/api/v1/notifications", headers=headers(REVIEWER)).json()["items"]
        assert any(n["kind"] == "task.assigned" and n["target_ref"] == effect["task_ref"] for n in inbox)

        # Evidence của task và source viewer đi qua source registry của Template (không đọc file cố định).
        detail = client.get(f"/api/v1/tasks/{effect['task_ref']}/detail", headers=headers(REVIEWER))
        assert detail.status_code == 200, detail.text
        (source,) = detail.json()["source_refs"]
        assert (source["source_id"], source["locator"], source["synthetic"]) == ("metrics_query", "fixture://metrics_query", True)
        viewer = client.get("/api/v1/sources/metrics_query", params={"expected_hash": source["content_hash"]},
                            headers=headers(REVIEWER))
        assert viewer.status_code == 200, viewer.text
        # Message mang thêm phần hiển thị (sửa đổi Spec 050); SourceRef của viewer khớp phần nguồn.
        from domain.sources import evidence_refs
        assert viewer.json()["kind"] == "metrics" and len(viewer.json()["rows"]) == 40
        assert evidence_refs([viewer.json()["source_ref"]]) == evidence_refs([source])
        assert client.get("/api/v1/sources/metrics_query", params={"expected_hash": "old"},
                          headers=headers(REVIEWER)).status_code == 409
        # Spec 058: area-director chạy được sample-orchestrator (dùng được tool của delegate) nên ví dụ người không có
        # quyền nguồn là member không role.
        assert client.get("/api/v1/sources/metrics_query", params={"expected_hash": source["content_hash"]},
                          headers=headers(NO_ROLE)).status_code == 403
        # Corpus có trong binding nhưng hash sai → không trình bày bản khác với citation.
        assert client.get("/api/v1/sources/stock-policy", params={"expected_hash": "x"},
                          headers=headers(REVIEWER)).status_code == 409

        # Run mới pin version mới và thấy instructions mới.
        second = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                             json={"target_agent_id": ORCH, "text": "Phân tích lại."})
        assert second.status_code == 202
        TemplateFlowModel.instructions = []
        again = worker.poll_once()
        assert again.status == "waiting_human"
        assert {text for agent, text in TemplateFlowModel.instructions if agent == ORCH} == {"Instructions mới sau khi sửa."}
        with engine.connect() as conn:
            assert conn.execute(select(run_config_snapshots.c.snapshot).where(
                run_config_snapshots.c.run_id == again.run_id)).scalar_one()["template"]["version"] == pinned + 1
        again_run = client.get(f"/api/v1/runs/{again.run_id}", headers=headers()).json()
        latest = client.get(f"/api/v1/approvals/{again_run['proposal_id']}", headers=headers()).json()
        client.post(f"/api/v1/approvals/{again_run['proposal_id']}/decisions", headers=headers(), json={
            "proposal_revision": latest["revision"], "expected_version": latest["version"], "choice": "reject"})
        assert worker.resume_decided_runs()[0].status == "succeeded"

        # Trigger từ triggers.yaml: routine do seed tạo, creator là người giám sát, chạy bằng quyền creator.
        page = client.get("/api/v1/routines", headers=headers()).json()["items"]
        # Spec 165 (RT-6): routine từ Template bắt đầu tắt; "Chạy ngay" vẫn chạy được một lần.
        assert [r["enabled"] for r in page if r["routine_id"] == ROUTINE] == [False]
        assert client.post(f"/api/v1/routines/{ROUTINE}/trigger", headers=headers(DIRECTOR)).status_code in {403, 404}
        triggered = client.post(f"/api/v1/routines/{ROUTINE}/trigger", headers=headers())
        assert triggered.status_code == 202, triggered.text
        routine_run = worker.poll_once()
        assert routine_run.status == "waiting_human", routine_run
        routine_view = client.get(f"/api/v1/runs/{routine_run.run_id}", headers=headers()).json()
        latest = client.get(f"/api/v1/approvals/{routine_view['proposal_id']}", headers=headers()).json()
        client.post(f"/api/v1/approvals/{routine_view['proposal_id']}/decisions", headers=headers(), json={
            "proposal_revision": latest["revision"], "expected_version": latest["version"], "choice": "reject"})
        assert worker.resume_decided_runs()[0].status == "succeeded"
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(turn_requests).where(
            turn_requests.c.org_id == ORG, turn_requests.c.status.in_(["queued", "running"]))).scalar_one() == 0
