"""Integration test Telegram gateway trên PostgreSQL thật (Spec 027, ADR 012).

Chạy bằng `npm run test:db` (cần `npm run db:up` + seed người mẫu). Phủ:

- Link flow trọn vẹn qua API thật: tạo code (self, owner rule S2), xác nhận bởi gateway principal
  (authorize dưới context của chủ code), binding hiển thị, code dùng lại → 404, telegram id bị
  account khác chiếm → 409 mà code vẫn còn (không bị tiêu thụ khi vấp xung đột), gỡ liên kết →
  resolve 404.
- Resolve binding: gateway principal (org-admin) tra được; member thường → 403; chưa liên kết → 404.
- DM message qua gateway (transport giả + PlatformClient qua ASGI) → conversation + message như
  chính user; worker xử lý run scripted → wait input relay → reply qua gateway → resume → câu trả
  lời agent relay về Telegram theo watermark (poll fallback).
- Group mention: hai user cùng group → hai conversation riêng; gửi trùng update → idempotency
  replay, không nhân bản request.
- `/agent` agent user không có `agent.execute` → platform 403, gateway báo lỗi; không tạo gì.
- org-green-sm (Template `green_sm_fleet`): gateway principal riêng của org (D9 một bot một org) —
  link + DM + relay chạy như org-sample; bot của org khác không tra được binding; user không role bị chặn;
  `/unlink` qua bot org này vẫn gỡ được binding do org-sample giữ (sở hữu Telegram là bằng chứng).

Approval notify-only và draft delta đã phủ ở unit test (cần graph có effect — quá nặng cho scripted
chat); relay wait ở đây chạy đúng RunView/message thật của platform.
"""

import asyncio
import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from api.main import create_app
from gateways.telegram.gateway import TelegramGateway
from gateways.telegram.platform_client import PlatformClient, PlatformError, StreamFrame
from gateways.telegram.transport import ScriptedTelegramTransport
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.coordination.worker import Worker
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.harness_stores import PgAssignmentStore, PgRunStore
from persistence.schema import template_current
from task_services.platform import PlatformServices
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.fleet_support import FLEET_TEMPLATE, fleet_db_session
from tests.integration.test_template_platform import (
    CONFIG, MANAGER, NO_ROLE, ORCH, ORG, PEOPLE, REVIEWER, seed)

GATEWAY_PRINCIPAL = "user-telegram-gateway"
# user-sample-admin (org-admin) có agent.execute trên mọi agent mẫu — dùng thay reviewer cho luồng chạy được.
ADMIN = "user-sample-admin"
TELEGRAM_ID_MANAGER, TELEGRAM_ID_ADMIN, TELEGRAM_ID_NO_ROLE = 700001, 700002, 700003
CHAT_GROUP = -100900
BOT = {"id": 9001, "username": "cai_demo_bot", "is_bot": True}

# org-green-sm (Template green_sm_fleet): bot riêng một org (ADR 012 D9) — principal gateway, agent
# mặc định và user thuộc org này, cấu hình qua cùng bộ env của gateway.
GSM_ORG, GSM, FLEET_GATEWAY_PRINCIPAL = "org-green-sm", "gsm-quan-ly-doi-xe", "user-telegram-gateway-fleet"
FLEET_MANAGER, FLEET_NO_ROLE = "user-fleet-manager", "user-fleet-no-role"
TELEGRAM_ID_FLEET_MANAGER, TELEGRAM_ID_FLEET_NO_ROLE = 700004, 700005


class ScriptedChatModel:
    """Model scripted: lần gọi thứ n trả outcome thứ n (outcome cuối dùng lại khi gọi thêm)."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def decide(self, context):
        return self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]


class NoEffect:
    def apply(self, request):
        raise AssertionError("kịch bản telegram không tạo handoff")


@pytest.fixture
def telegram(engine, database_url, monkeypatch):
    """Org mẫu đã seed + app thật; gateway gọi API qua ASGI transport (cùng code path production)."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    seed(engine)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    settings = SimpleNamespace(
        bot_token="test-token", default_agent_id=ORCH, api_base_url="http://asgi",
        service_principal=GATEWAY_PRINCIPAL, web_base_url="http://web.test",
        poll_timeout_seconds=0.05, edit_interval_seconds=1.5)
    with TestClient(app) as test_client:
        yield SimpleNamespace(
            app=app, test_client=test_client, engine=engine, database_url=database_url,
            services=services, settings=settings,
            api=lambda user=MANAGER: {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})


def _seed_green_sm(engine):
    """Seed green_sm_fleet vào org-green-sm với people file local (gồm gateway principal gsm).

    DB test dùng chung cả phiên (engine session-scoped): org đã có Template thì tạo version mới."""
    template = load_template_dir(FLEET_TEMPLATE)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == GSM_ORG)).scalar_one_or_none()
    profiles = bind_people(load_people_file(PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test",
                                      force_new_version=seeded is not None).version


@pytest.fixture(scope="module")
def fleet_mcp(tmp_path_factory):
    """MCP server fleet-db thật (không cần DB: chỉ tools/list) + danh mục connector có mục `fleet-db`: loader kết nối
    server để pin manifest khi load Template (bật sandbox vì Template bind code_sandbox). Test telegram không gọi tool."""
    with fleet_db_session(tmp_path_factory.mktemp("gsm-telegram")) as server:
        yield server


@pytest.fixture
def telegram_green_sm(engine, database_url, monkeypatch, fleet_mcp):
    """Cả org-sample và org-green-sm đều seed; gateway chạy bằng principal của org-green-sm (D9)."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    seed(engine)
    _seed_green_sm(engine)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    settings = SimpleNamespace(
        bot_token="test-token", default_agent_id=GSM, api_base_url="http://asgi",
        service_principal=FLEET_GATEWAY_PRINCIPAL, web_base_url="http://web.test",
        poll_timeout_seconds=0.05, edit_interval_seconds=1.5)
    with TestClient(app) as test_client:
        yield SimpleNamespace(
            app=app, test_client=test_client, engine=engine, database_url=database_url,
            services=services, settings=settings,
            api=lambda user=FLEET_MANAGER: {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})


def _call_platform(test, fn):
    """Chạy coroutine với một PlatformClient mới trên loop riêng (ASGI không giữ connection)."""

    def go():
        async def scenario():
            client = PlatformClient("http://asgi", transport=httpx.ASGITransport(app=test.app))
            try:
                return await fn(client)
            finally:
                await client.aclose()

        return asyncio.run(scenario())

    return go()


def _run_gateway(test, steps):
    """Chạy chuỗi thao tác gateway trong MỘT event loop (registry/pending_wait sống xuyên suốt),
    trả gateway để inspect trạng thái và transport để inspect tin đã gửi."""

    def go():
        async def scenario():
            transport = ScriptedTelegramTransport()
            client = PlatformClient("http://asgi", transport=httpx.ASGITransport(app=test.app))
            gateway = TelegramGateway(test.settings, transport, client)
            gateway._me = BOT
            try:
                for step in steps:
                    await step(gateway, transport)
            finally:
                await gateway.relay.stop()
                await client.aclose()
            return transport, gateway

        return asyncio.run(scenario())

    return go()


def _dm(update_id, message_id, user_id, text, chat_id=600, chat_type="private"):
    return {"update_id": update_id, "message": {"message_id": message_id,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": user_id, "is_bot": False, "first_name": "Người dùng"},
            "text": text, "date": 0}}


def _group(update_id, message_id, user_id, text, chat_id=CHAT_GROUP):
    return {"update_id": update_id, "message": {"message_id": message_id,
            "chat": {"id": chat_id, "type": "supergroup"},
            "from": {"id": user_id, "is_bot": False, "first_name": "Người dùng"},
            "text": text, "date": 0,
            "entities": [{"type": "mention", "offset": 0, "length": 13}]}}


def _new_code(test, user):
    """Tạo code liên kết cho chính `user` (self-service) mà chưa xác nhận."""
    return test.test_client.post("/api/v1/telegram/link-codes", headers=test.api(user)).json()["code"]


def _link(test, user, telegram_id, *, principal=GATEWAY_PRINCIPAL, expect_conflict=False):
    """Tạo code bằng tài khoản `user`, xác nhận bằng gateway principal; trả mã xác nhận."""
    code = _new_code(test, user)

    def confirm(client):
        return client.confirm_link(principal, code=code, external_id=telegram_id,
                                   display_name=f"TG {user}")

    if expect_conflict:
        with pytest.raises(PlatformError) as excinfo:
            _call_platform(test, confirm)
        assert excinfo.value.status_code == 409, excinfo.value
        return code
    confirmed = _call_platform(test, confirm)
    assert confirmed["principal_id"] == user, confirmed
    return code


def test_link_flow_and_conflicts(telegram):
    """Owner rule cho self-service; code một lần; external_id bị chiếm → 409; unlink chấm dứt quyền."""
    test = telegram
    code = _link(test, MANAGER, TELEGRAM_ID_MANAGER)

    # Code đã tiêu thụ: dùng lại (external_id khác) → 404 che tồn tại.
    def reuse(client):
        return client.confirm_link(GATEWAY_PRINCIPAL, code=code, external_id=999999, display_name="")

    with pytest.raises(PlatformError) as excinfo:
        _call_platform(test, reuse)
    assert excinfo.value.status_code == 404
    # Resolve qua gateway principal: tìm thấy MANAGER trong đúng org; danh tính lạ → None.
    resolved = _call_platform(test, lambda c: c.resolve_identity(GATEWAY_PRINCIPAL, str(TELEGRAM_ID_MANAGER)))
    assert resolved["principal_id"] == MANAGER and resolved["org_id"] == ORG
    assert _call_platform(test, lambda c: c.resolve_identity(GATEWAY_PRINCIPAL, "888888")) is None
    # Member thường (không admin.view) gọi resolve → 403.
    denied = test.test_client.get(f"/api/v1/telegram/identities/{TELEGRAM_ID_MANAGER}",
                                  params={"channel": "telegram"}, headers=test.api(REVIEWER))
    assert denied.status_code == 403, denied.text
    # Telegram id đã liên kết: code của user khác xác nhận cùng id → 409.
    _link(test, REVIEWER, TELEGRAM_ID_MANAGER, expect_conflict=True)
    # Status của MANAGER hiển thị binding; unlink → rỗng và resolve về 404.
    linked = test.test_client.get("/api/v1/telegram/links", headers=test.api(MANAGER)).json()["items"]
    assert [item["external_id"] for item in linked] == [str(TELEGRAM_ID_MANAGER)]
    assert test.test_client.delete("/api/v1/telegram/links", params={"channel": "telegram"},
                                   headers=test.api(MANAGER)).status_code == 200
    assert test.test_client.get("/api/v1/telegram/links", headers=test.api(MANAGER)).json()["items"] == []
    assert _call_platform(test, lambda c: c.resolve_identity(GATEWAY_PRINCIPAL, str(TELEGRAM_ID_MANAGER))) is None


def test_unlinked_user_gets_instructions_not_a_conversation(telegram):
    """User chưa liên kết: gateway trả lời hướng dẫn, không tạo conversation/request nào."""
    test = telegram
    update = _dm(10, 1, 444444, "xin chào", chat_id=500)

    async def steps(gateway, transport):
        await gateway.handle_update(update)

    transport, _ = _run_gateway(test, [steps])
    assert any("chưa liên kết" in item["text"] for item in transport.sent)
    with test.engine.connect() as conn:
        conversations = conn.execute(
            text("SELECT count(*) FROM conversations WHERE created_by = '444444'")).scalar()
    assert conversations == 0


def test_dm_message_runs_and_replies_relayed(telegram):
    """DM → conversation + message như chính user → worker xử lý → wait input relay → reply resume →
    câu trả lời cuối relay về Telegram theo watermark."""
    test = telegram
    _link(test, MANAGER, TELEGRAM_ID_MANAGER)
    first = _dm(20, 11, TELEGRAM_ID_MANAGER, "Phân tích giúp tôi")
    reply = _dm(21, 12, TELEGRAM_ID_MANAGER, "Hà Nội")
    model = ScriptedChatModel([HumanRequestOutcome(wait_reason="input", question="Khu vực nào?"),
                               FinalOutcome(summary="Đã phân tích khu vực Hà Nội")])
    artifacts = {}

    async def step_message(gateway, transport):
        await gateway.handle_update(first)

    async def step_wait(gateway, transport):
        with postgres_checkpointer(test.database_url) as checkpointer:
            coordinator = Coordinator(coordinator_agent_id=ORCH,
                                      graphs={ORCH: build_agent_graph(model=model, effect=NoEffect(),
                                                                      checkpointer=checkpointer)},
                                      runs=PgRunStore(test.engine),
                                      assignments=PgAssignmentStore(test.engine))
            worker = Worker(test.engine, services=test.services,
                            policies=policy_repository(test.engine),
                            coordinator_for_agent=lambda _: coordinator, org_id=ORG)
            processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        run_view = test.test_client.get(f"/api/v1/runs/{processed.run_id}", headers=test.api()).json()
        thread = gateway.registry.thread_of_conversation(MANAGER, _conversation_of(test, MANAGER))
        relay = gateway.relay
        # Thứ tự event như SSE thật: request.status_changed gắn run_id vào conversation trước, rồi run.status_changed.
        request_frame = StreamFrame("event", "request.status_changed", {"payload": {
            "request_id": "req-1", "version": 1, "conversation_id": thread.conversation_id,
            "run_id": processed.run_id}}, cursor="x0")
        await relay._handle_event(MANAGER, request_frame)
        frame = StreamFrame("event", "run.status_changed", {"payload": {
            "run_id": processed.run_id, "status": "waiting_human", "wait_reason": "input"}}, cursor="x1")
        await relay._handle_event(MANAGER, frame)
        assert thread.pending_wait is not None
        assert (thread.pending_wait.run_id, thread.pending_wait.wait_id,
                thread.pending_wait.wait_revision) == (processed.run_id, run_view["wait_id"],
                                                       run_view["wait_revision"])
        await relay.relay_new_messages(thread)
        artifacts["question_relayed"] = any("Khu vực nào?" in item["text"] for item in transport.sent)

    async def step_reply(gateway, transport):
        await gateway.handle_update(reply)
        with postgres_checkpointer(test.database_url) as checkpointer:
            coordinator = Coordinator(coordinator_agent_id=ORCH,
                                      graphs={ORCH: build_agent_graph(model=model, effect=NoEffect(),
                                                                      checkpointer=checkpointer)},
                                      runs=PgRunStore(test.engine),
                                      assignments=PgAssignmentStore(test.engine))
            worker = Worker(test.engine, services=test.services,
                            policies=policy_repository(test.engine),
                            coordinator_for_agent=lambda _: coordinator, org_id=ORG)
            # Reply của user được gateway ghi qua API; worker resume run từ bảng run_replies.
            resumed = worker.resume_replied_runs()
        assert resumed and resumed[0].status == "succeeded", resumed
        thread = gateway.registry.thread_of_conversation(MANAGER, _conversation_of(test, MANAGER))
        await gateway.relay.relay_new_messages(thread)
        artifacts["answer_relayed"] = any("Đã phân tích khu vực Hà Nội" in item["text"]
                                          for item in transport.sent)

    transport, _ = _run_gateway(test, [step_message, step_wait, step_reply])
    assert artifacts["question_relayed"] and artifacts["answer_relayed"], transport.sent
    # Tin nhắn user không bị relay lại (chỉ tin của agent).
    assert not any(item["text"] == "Phân tích giúp tôi" for item in transport.sent)
    # Dòng conversation: user + câu hỏi wait + reply của user (message_id trong ReplyReceipt) + kết quả cuối.
    conversation_id = _conversation_of(test, MANAGER)
    items = test.test_client.get(f"/api/v1/conversations/{conversation_id}/messages",
                                 headers=test.api()).json()["items"]
    authors = [m["author_ref"] for m in items]
    assert authors == [MANAGER, ORCH, MANAGER, ORCH], authors


def test_group_mention_creates_separate_threads_and_dedupes(telegram):
    """Hai user cùng group mention bot → hai conversation riêng; gửi trùng update → replay không nhân bản."""
    test = telegram
    _link(test, MANAGER, TELEGRAM_ID_MANAGER)
    _link(test, ADMIN, TELEGRAM_ID_ADMIN)
    manager_update = _group(30, 100 + TELEGRAM_ID_MANAGER, TELEGRAM_ID_MANAGER, "@cai_demo_bot điểm danh")
    admin_update = _group(31, 100 + TELEGRAM_ID_ADMIN, TELEGRAM_ID_ADMIN, "@cai_demo_bot có mặt")

    async def steps(gateway, transport):
        await gateway.handle_update(manager_update)
        await gateway.handle_update(admin_update)
        await gateway.handle_update(manager_update)  # trùng update_id

    transport, gateway = _run_gateway(test, [steps])
    manager_thread = gateway.registry.thread_of_conversation(MANAGER, _conversation_of(test, MANAGER))
    admin_thread = gateway.registry.thread_of_conversation(ADMIN, _conversation_of(test, ADMIN))
    assert manager_thread and admin_thread
    assert manager_thread.conversation_id != admin_thread.conversation_id
    # Mỗi conversation chỉ có một tin user (idempotency replay).
    for user in (MANAGER, ADMIN):
        items = test.test_client.get(f"/api/v1/conversations/{_conversation_of(test, user)}/messages",
                                     headers=test.api(user)).json()["items"]
        assert [m["author_ref"] for m in items].count(user) == 1, (user, items)
    # Trùng update không gửi thêm tin nhắn Telegram nào.
    assert len([item for item in transport.sent if "điểm danh" in item["text"]]) == 0  # echo không relay
    # Dọn hàng đợi: hủy request chưa xử lý để không làm lệch FIFO của test khác trong cùng session.
    for user in (MANAGER, ADMIN):
        requests = test.test_client.get(f"/api/v1/conversations/{_conversation_of(test, user)}/requests",
                                        headers=test.api(user)).json()["items"]
        for request in requests:
            if request["status"] == "queued":
                cancelled = test.test_client.post(f"/api/v1/requests/{request['request_id']}/cancel",
                                                  json={"expected_version": request["version"]},
                                                  headers=test.api(user))
                assert cancelled.status_code == 200, cancelled.text


def test_agent_without_permission_is_surfaced(telegram):
    """User không role chọn agent mặc định → platform từ chối conversation.create, gateway báo lỗi rõ."""
    test = telegram
    _link(test, NO_ROLE, TELEGRAM_ID_NO_ROLE)
    update = _dm(40, 55, TELEGRAM_ID_NO_ROLE, "xin chào agent", chat_id=600)

    async def steps(gateway, transport):
        await gateway.handle_update(update)

    transport, _ = _run_gateway(test, [steps])
    assert any("không có quyền" in item["text"] for item in transport.sent)
    conversations = test.test_client.get("/api/v1/conversations", headers=test.api(NO_ROLE)).json()["items"]
    assert conversations == []


def test_green_sm_link_message_and_relay(telegram_green_sm):
    """Green SM (org-green-sm): link qua principal gateway của org, DM chạy agent của Template,
    câu trả lời relay về Telegram. Cùng luồng production, chỉ đổi org/principal/agent qua env."""
    test = telegram_green_sm
    code = _link(test, FLEET_MANAGER, TELEGRAM_ID_FLEET_MANAGER, principal=FLEET_GATEWAY_PRINCIPAL)
    # Resolve trả đúng org-green-sm; bot mẫu của org-sample không tra được binding này (một bot một org).
    resolved = _call_platform(test, lambda c: c.resolve_identity(FLEET_GATEWAY_PRINCIPAL,
                                                                 str(TELEGRAM_ID_FLEET_MANAGER)))
    assert resolved["principal_id"] == FLEET_MANAGER and resolved["org_id"] == GSM_ORG, resolved
    assert _call_platform(test, lambda c: c.resolve_identity(GATEWAY_PRINCIPAL,
                                                             str(TELEGRAM_ID_FLEET_MANAGER))) is None
    update = _dm(50, 41, TELEGRAM_ID_FLEET_MANAGER, "Đội xe tuần này thế nào?", chat_id=700)
    model = ScriptedChatModel([FinalOutcome(summary="Đội xe đang vận hành ổn định")])

    async def steps(gateway, transport):
        await gateway.handle_update(update)
        with postgres_checkpointer(test.database_url) as checkpointer:
            coordinator = Coordinator(coordinator_agent_id=GSM,
                                      graphs={GSM: build_agent_graph(model=model, effect=NoEffect(),
                                                                     checkpointer=checkpointer)},
                                      runs=PgRunStore(test.engine),
                                      assignments=PgAssignmentStore(test.engine))
            worker = Worker(test.engine, services=test.services,
                            policies=policy_repository(test.engine),
                            coordinator_for_agent=lambda _: coordinator, org_id=GSM_ORG)
            processed = worker.poll_once()
        assert processed.status == "succeeded", processed
        thread = gateway.registry.thread_of_conversation(FLEET_MANAGER, _conversation_of(test, FLEET_MANAGER))
        await gateway.relay.relay_new_messages(thread)

    transport, _ = _run_gateway(test, [steps])
    assert any("Đội xe đang vận hành ổn định" in item["text"] for item in transport.sent), transport.sent
    # Tin nhắn user không bị relay lại.
    assert not any(item["text"] == "Đội xe tuần này thế nào?" for item in transport.sent)


def test_green_sm_no_role_user_is_surfaced(telegram_green_sm):
    """Tài khoản Green SM không role: link được (owner rule) nhưng platform từ chối chat; gateway báo lỗi."""
    test = telegram_green_sm
    _link(test, FLEET_NO_ROLE, TELEGRAM_ID_FLEET_NO_ROLE, principal=FLEET_GATEWAY_PRINCIPAL)
    update = _dm(60, 51, TELEGRAM_ID_FLEET_NO_ROLE, "xin chào fleet", chat_id=800)

    async def steps(gateway, transport):
        await gateway.handle_update(update)

    transport, _ = _run_gateway(test, [steps])
    assert any("không có quyền" in item["text"] for item in transport.sent)
    conversations = test.test_client.get("/api/v1/conversations",
                                         headers=test.api(FLEET_NO_ROLE)).json()["items"]
    assert conversations == []


def test_confirm_conflict_keeps_code_redeemable(telegram):
    """Xác nhận vấp external_id đã có chủ → 409 mà code KHÔNG bị tiêu thụ (tiêu thụ và ghi binding
    cùng một transaction, rollback khi xung đột): code vẫn dùng được cho liên kết hợp lệ."""
    test = telegram
    _link(test, MANAGER, TELEGRAM_ID_MANAGER)
    code = _link(test, REVIEWER, TELEGRAM_ID_MANAGER, expect_conflict=True)
    confirmed = _call_platform(test, lambda c: c.confirm_link(
        GATEWAY_PRINCIPAL, code=code, external_id=700100, display_name="TG REVIEWER"))
    assert confirmed["principal_id"] == REVIEWER, confirmed


def test_gateway_unlink_frees_binding_held_by_another_org(telegram_green_sm):
    """Binding unique toàn cục (D9): bot org-green-sm không resolve được binding do org-sample giữ
    (→ /start 409, /unlink theo org thì báo "chưa liên kết" — vòng lặp chết). `/unlink` đi qua route
    theo external id: sở hữu tài khoản Telegram là bằng chứng kiểm soát, gỡ được ở org khác; chưa
    liên kết ở đâu thì nhận hướng dẫn; sau gỡ, id liên kết lại được với tài khoản org khác."""
    test = telegram_green_sm
    _link(test, MANAGER, 700106)  # binding do gateway của org-sample xác nhận: MANAGER @ org-sample
    stale = _dm(70, 61, 700106, "/unlink", chat_id=900)
    unknown = _dm(71, 62, 700107, "/unlink", chat_id=901)

    async def steps(gateway, transport):
        await gateway.handle_update(stale)
        await gateway.handle_update(unknown)

    transport, _ = _run_gateway(test, [steps])
    assert any("Đã gỡ liên kết" in item["text"] and "org-sample" in item["text"]
               for item in transport.sent), transport.sent
    assert any("chưa liên kết" in item["text"] for item in transport.sent), transport.sent
    assert _call_platform(test, lambda c: c.resolve_identity(GATEWAY_PRINCIPAL, "700106")) is None
    confirmed = _call_platform(test, lambda c: c.confirm_link(
        FLEET_GATEWAY_PRINCIPAL, code=_new_code(test, FLEET_MANAGER), external_id="700106",
        display_name="TG fleet"))
    assert (confirmed["principal_id"], confirmed["org_id"]) == (FLEET_MANAGER, GSM_ORG), confirmed


def _conversation_of(test, user):
    items = test.test_client.get("/api/v1/conversations", headers=test.api(user)).json()["items"]
    return items[0]["conversation_id"]
