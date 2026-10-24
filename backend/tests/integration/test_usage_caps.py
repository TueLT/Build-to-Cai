"""Sổ usage, hạn mức tháng và báo cáo chi phí (Spec 122, C4) trên PostgreSQL + HTTP thật: chi phí theo bảng giá vào dòng
giờ và vào run; trạng thái hạn mức đổi ở 80%, 100% và hạn mức + phần du di; admin nhận mỗi ngưỡng một lần mỗi tháng; tin
nhắn mới bị từ chối 402 khi hết hạn mức, request xếp trước đó thì worker đánh dấu `failed`; khóa riêng của org được miễn;
báo cáo `/settings/usage` cho admin. Model scripted, không gọi provider."""

import json
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.metering import MeterScope, UsageEvent
from harness.runtime.pricing import UsageCounts, load_prices
from harness.runtime.types import FinalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import model_usage_hourly, notifications, orgs, run_usage, runs, turn_requests
from persistence.tenancy import tenant_scope
from persistence.usage_ledger import CAP_ENV, UsageLedger, set_cap
from persistence.user_preferences import load_preferences, save_preferences
from task_services import usage as usage_service
from task_services.platform import PlatformServices
from task_services.usage import UsageAlerts, UsageGate

pytestmark = pytest.mark.goal("C4")

CONFIG = Path(__file__).resolve().parents[3] / "configs"
URL = "/api/v1/settings/usage"
# gpt-5.6-terra: 1 000 token vào × $2 / MTok + 10 000 token ra × $12 / MTok = $0,122 mỗi lời gọi.
TERRA_OUT = 10_000
TERRA_CALL = 122_000


class ScriptedModel:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def decide(self, context):
        return self.outcomes.pop(0)


class NoEffect:
    def apply(self, request):
        raise AssertionError("không có effect")


def event(org: str, *, output_tokens: int = TERRA_OUT, billing: str = "platform", provider: str = "openai",
          model: str = "gpt-5.6-terra", run_id: str | None = None, purpose: str = "agent") -> UsageEvent:
    return UsageEvent(provider=provider, model=model, billing=billing,
                      scope=MeterScope(org_id=org, run_id=run_id, agent_id=None, purpose=purpose),
                      usage=UsageCounts(input_tokens=1_000, output_tokens=output_tokens))


@pytest.fixture
def tenant(engine, database_url, tmp_path, monkeypatch):
    org, admin, member, agent = [f"{kind}-{uuid.uuid4().hex[:10]}" for kind in ("org-usage", "user", "user", "agent")]

    def grants_for(user, *extra):
        rows = [dict(grant_id=f"{user}-{action}", principal_type="user", principal_id=user, action=action,
                     resource_type=resource, resource_id=resource_id)
                for action, resource, resource_id in [
                    ("conversation.read", "conversation", user), ("conversation.write", "conversation", user),
                    ("request.read", "request", user), ("request.reply", "request", user),
                    ("agent.execute", "agent", agent), *extra]]
        return rows

    grants = grants_for(admin, ("admin.view", "admin", org), ("connector.manage", "connector", org)) + grants_for(member)
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
    with engine.begin() as conn:  # hạn mức là dòng con của `orgs`
        conn.execute(insert(orgs).values(org_id=org, name="Org usage", created_by="test"))
    policies = FilePolicyRepository(tmp_path)
    services = PlatformServices(engine, policies=policies)
    for principal, kind in [(admin, "user"), (member, "user"), (agent, "agent")]:
        services.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv(CAP_ENV, "1")  # hạn mức $1, phần du di $0,50
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        def conversation(user):
            response = client.post("/api/v1/conversations", json={"target_agent_id": agent},
                                   headers={"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})
            assert response.status_code == 201, response.text
            return response.json()["conversation_id"]

        def send(user, conv, text="Báo cáo tuần"):
            return client.post(f"/api/v1/conversations/{conv}/messages", json={"text": text, "target_agent_id": agent},
                               headers={"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})

        @contextmanager
        def worker(outcomes, gate):
            with postgres_checkpointer(database_url) as saver:
                coordinator = Coordinator(coordinator_agent_id=agent,
                    graphs={agent: build_agent_graph(model=ScriptedModel(outcomes), effect=NoEffect(),
                                                     checkpointer=saver)},
                    runs=PgRunStore(engine), assignments=PgAssignmentStore(engine))
                yield Worker(engine, services=services, policies=policies,
                             coordinator_for_agent=lambda _org, _agent: coordinator, org_id=org, usage_gate=gate)

        ledger = UsageLedger(engine, load_prices(str(CONFIG)), notify=UsageAlerts(services), cache_seconds=0)
        yield dict(client=client, org=org, admin=admin, member=member, agent=agent, services=services, ledger=ledger,
                   conversation=conversation, send=send, worker=worker)


def notified(engine, org):
    with engine.connect() as conn:
        return conn.execute(select(notifications.c.recipient_id, notifications.c.kind, notifications.c.target_ref)
                            .where(notifications.c.org_id == org, notifications.c.kind.like("org.usage.%"))
                            .order_by(notifications.c.sequence)).all()


def test_costs_fill_the_hourly_ledger_and_cross_thresholds_once(tenant, engine):
    org, admin, ledger = tenant["org"], tenant["admin"], tenant["ledger"]
    with tenant_scope(org):  # như lượt worker: phạm vi tenant dưới RLS
        for _ in range(6):
            ledger.record(event(org))  # 6 × $0,122 = $0,732
        assert ledger.allowance(org).state == "ok"
        ledger.record(event(org))  # $0,854 ≥ 80%
        ledger.record(event(org, billing="byok", provider="anthropic", model="claude-opus-5-5",
                            output_tokens=1_000_000))  # khóa riêng: $20 chỉ đo
        warning = ledger.allowance(org)
        assert (warning.state, warning.spent_micros, warning.byok_micros) == ("warning", 7 * TERRA_CALL, 20_004_000)
        assert not warning.blocks_new_work
        ledger.record(event(org))
        ledger.record(event(org))  # $1,098 ≥ 100%
        reached = ledger.allowance(org)
        assert reached.state == "reached" and reached.blocks_new_work and not reached.blocks_platform_turns
        for _ in range(4):
            ledger.record(event(org))  # $1,586 ≥ $1 + $0,50
        assert ledger.allowance(org).blocks_platform_turns
    with engine.connect() as conn:
        rows = conn.execute(select(model_usage_hourly).where(model_usage_hourly.c.org_id == org)
                            .order_by(model_usage_hourly.c.billing)).all()
    assert [(row.billing, row.model, row.calls, row.output_tokens, row.billing_org_id) for row in rows] == [
        ("byok", "claude-opus-5-5", 1, 1_000_000, org), ("platform", "gpt-5.6-terra", 13, 13 * TERRA_OUT, org)]
    assert notified(engine, org) == [(admin, "org.usage.warning", "settings:usage"),
                                     (admin, "org.usage.cap_reached", "settings:usage")]
    # Process khác (sổ mới, không nhớ gì) vượt lại cùng ngưỡng: không báo lần hai trong tháng.
    other = UsageLedger(engine, load_prices(str(CONFIG)), notify=UsageAlerts(tenant["services"]), cache_seconds=0)
    with tenant_scope(org):
        other.record(event(org))
    assert len(notified(engine, org)) == 2


def test_cap_rejects_new_messages_fails_queued_requests_and_spares_own_keys(tenant, engine, monkeypatch):
    org, member, ledger = tenant["org"], tenant["member"], tenant["ledger"]
    conv = tenant["conversation"](member)
    queued = tenant["send"](member, conv)
    assert queued.status_code == 202
    with tenant_scope(org):
        for _ in range(9):
            ledger.record(event(org))  # $1,098: hết hạn mức
    rejected = tenant["send"](member, conv, "Thêm một việc")
    assert (rejected.status_code, rejected.json()["code"]) == (402, "usage_cap_reached")
    with tenant["worker"]([FinalOutcome(summary="không được chạy")], UsageGate(engine)) as worker:
        processed = worker.poll_once()
    assert (processed.status, processed.reason, processed.run_id) == ("failed", "usage_cap_reached", None)
    with engine.connect() as conn:
        request = conn.execute(select(turn_requests).where(
            turn_requests.c.request_id == queued.json()["request_id"])).one()
        failed = conn.execute(select(notifications.c.kind).where(
            notifications.c.org_id == org, notifications.c.recipient_id == member)).scalars().all()
    assert (request.status, request.failure_code) == ("failed", "usage_cap_reached")
    assert "request.failed" in failed

    # Agent chạy trên khóa riêng đang active của org: vẫn nhận việc.
    monkeypatch.setattr(usage_service, "own_providers", lambda _conn, _org: {"anthropic"})
    gate = UsageGate(engine, provider_of=lambda _org, _agent: "anthropic")
    assert gate.blocked(org, [tenant["agent"]]) is None
    assert UsageGate(engine, provider_of=lambda _org, _agent: "openai").blocked(org, [tenant["agent"]]) is not None

    # Owner bỏ giới hạn: nhận việc lại ngay.
    with engine.begin() as conn:
        set_cap(conn, org, actor="cli:owner", unlimited=True)
    assert tenant["send"](member, conv, "Tiếp tục").status_code == 202


def test_platform_text_follows_each_readers_account_language(tenant, engine):
    """Spec 140 §8e (E2): admin chọn tiếng Anh nhận thông báo hạn mức bằng tiếng Anh; requester chọn tiếng Anh nhận câu
    request bị dừng (lượt worker của requester) bằng tiếng Anh; người chưa chọn vẫn tiếng Việt."""
    org, admin, member, ledger = tenant["org"], tenant["admin"], tenant["member"], tenant["ledger"]
    with engine.begin() as conn:
        for user in (admin, member):
            save_preferences(conn, org, user, current=load_preferences(conn, org, user), locale="en")
    conv = tenant["conversation"](member)
    assert tenant["send"](member, conv).status_code == 202
    with tenant_scope(org):
        for _ in range(9):
            ledger.record(event(org))  # $1,098: hết hạn mức
    with tenant["worker"]([FinalOutcome(summary="không được chạy")], UsageGate(engine)) as worker:
        assert worker.poll_once().reason == "usage_cap_reached"
    with engine.connect() as conn:
        summaries = dict(conn.execute(select(notifications.c.kind, notifications.c.summary).where(
            notifications.c.org_id == org)).all())
    assert summaries["org.usage.warning"].startswith("Your organization has used 85% of this month's usage ($0.85")
    assert summaries["org.usage.cap_reached"].startswith("Your organization has used all of this month's usage")
    assert summaries["request.failed"].startswith("Your organization has used all of this month's free usage")


def test_lowered_cap_blocks_and_alerts_admins_at_the_first_rejected_request(tenant, engine):
    org, admin, member = tenant["org"], tenant["admin"], tenant["member"]
    with engine.begin() as conn:  # owner hạ hạn mức xuống dưới chi tiêu: không lời gọi nào vừa vượt ngưỡng
        set_cap(conn, org, actor="cli:owner", usd=0)
    conv = tenant["conversation"](member)
    for text in ("Báo cáo tuần", "Thêm một việc"):
        rejected = tenant["send"](member, conv, text)
        assert (rejected.status_code, rejected.json()["code"]) == (402, "usage_cap_reached")
    assert notified(engine, org) == [(admin, "org.usage.cap_reached", "settings:usage")]


def test_run_costs_roll_up_on_the_run(tenant, engine):
    org, member, ledger = tenant["org"], tenant["member"], tenant["ledger"]
    conv = tenant["conversation"](member)
    assert tenant["send"](member, conv).status_code == 202
    with tenant["worker"]([FinalOutcome(summary="Xong")], UsageGate(engine)) as worker:
        processed = worker.poll_once()
    assert processed.status == "succeeded"
    with tenant_scope(org):
        ledger.record(event(org, run_id=processed.run_id))
        ledger.record(event(org, run_id=processed.run_id, billing="byok", provider="anthropic",
                            model="claude-haiku-5-5", output_tokens=2_000))
    with engine.connect() as conn:
        row = conn.execute(select(run_usage.c.cost_micros, run_usage.c.platform_cost_micros).where(
            run_usage.c.run_id == processed.run_id)).one()
    assert (row.cost_micros, row.platform_cost_micros) == (TERRA_CALL + 1_100, TERRA_CALL)

    # Run con (agent được giao việc) ghi vào dòng của nó với run gốc; báo cáo cộng cả cây vào run gốc.
    child = f"{processed.run_id}-child"
    with engine.begin() as conn:
        parent = conn.execute(select(runs).where(runs.c.run_id == processed.run_id)).mappings().one()
        conn.execute(insert(runs).values({**{key: parent[key] for key in (
            "org_id", "initiator_id", "agent_id", "execution_scope_ref", "objective", "status")},
            "run_id": child, "parent_run_id": processed.run_id}))
    with tenant_scope(org):
        ledger.record(event(org, run_id=child))
    with engine.connect() as conn:
        assert conn.execute(select(run_usage.c.root_run_id, run_usage.c.cost_micros).where(
            run_usage.c.run_id == child)).one() == (processed.run_id, TERRA_CALL)
    response = tenant["client"].get(URL, headers={"X-Dev-User": tenant["admin"]})
    [top] = response.json()["top_runs"]
    assert (top["run_id"], top["cost_usd"], top["platform_usd"]) == (
        processed.run_id, pytest.approx((2 * TERRA_CALL + 1_100) / 1e6), pytest.approx(2 * TERRA_CALL / 1e6))


def test_usage_report_for_admins(tenant, engine):
    client, org, admin, member, ledger = (tenant[key] for key in ("client", "org", "admin", "member", "ledger"))
    with tenant_scope(org):
        ledger.record(event(org))
        ledger.record(event(org, purpose="approval"))
        ledger.record(event(org, provider="openai", model="text-embedding-3-small", output_tokens=0,
                            purpose="embedding"))
        ledger.record(event(org, provider="compatible", model="llama-fixture", purpose="agent"))
    headers = {"X-Dev-User": admin}
    response = client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    view = response.json()
    assert (view["scope"], view["state"], view["cap_usd"], view["grace_usd"], view["current"]) == (
        "tenant", "ok", 1.0, 0.5, True)
    assert view["spent_usd"] == pytest.approx(0.244 + 0.00002, abs=1e-6)
    terra = next(row for row in view["by_model"] if row["model"] == "gpt-5.6-terra")
    assert (terra["calls"], terra["output_tokens"], terra["cost_usd"]) == (2, 2 * TERRA_OUT, pytest.approx(0.244))
    unpriced = next(row for row in view["by_model"] if row["model"] == "llama-fixture")
    assert (unpriced["unpriced_calls"], unpriced["cost_usd"]) == (1, 0.0)
    assert {row["purpose"] for row in view["by_purpose"]} == {"agent", "approval", "embedding"}
    assert view["by_org"][0]["org_id"] == org and view["prices_as_of"] == "2026-10-21"
    today = datetime.now(UTC).date()
    assert [day["date"] for day in view["daily"]][-1] == today.isoformat() and len(view["daily"]) == today.day
    assert client.get(URL, headers={"X-Dev-User": member}).status_code == 403
    assert client.get(URL, params={"month": "2026-13"}, headers=headers).status_code == 422
    assert client.get(URL, params={"month": "2999-01"}, headers=headers).json()["code"] == "invalid_month"
    past = client.get(URL, params={"month": "2026-01"}, headers=headers).json()
    assert (past["current"], past["spent_usd"], past["by_model"]) == (False, 0.0, [])
