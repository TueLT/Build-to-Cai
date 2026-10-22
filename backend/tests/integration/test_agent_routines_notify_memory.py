"""Spec 063 §3 (C3–C6) trên PostgreSQL + HTTP + runner thật, model scripted, dữ liệu tổng hợp (`_sample_b`).

- C4: `routine_create` của agent thành đề xuất effect → requester duyệt → routine của requester (ngày trong tuần) →
  scheduler chỉ tạo occurrence đúng ngày; `routine_list` chỉ thấy routine của requester.
- C5: `notify` chỉ tới requester của run (không người khác), trần mỗi run.
- C6: kho memory riêng `/memories/user` — người khác và admin không đọc/ghi được (API và tool trong run).
- C3: file agent lưu bằng `files_save` hiện thành thẻ dưới câu trả lời cuối.
"""

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from api.schemas.configuration import CreateRoutineCommand
from harness.coordination import runner
from harness.runtime.routine_effects import routine_proposal
from harness.runtime.types import (
    FinalOutcome, HumanRequestOutcome, NotifyQuery, RoutineListQuery, ToolRequestOutcome,
)
from memory.model import MemoryCommand
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import messages, notifications, routine_occurrences, routines, runs, turn_requests
from task_services.platform import PlatformServices
from task_services.routines import RoutineServices
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.db_support import org_plan_first
from tests.template_fixtures import FIXTURE_TEMPLATES
from test_effect_routing import (  # noqa: F401  (fixture `api`)
    DESK_DEPUTY, DESK_HEAD, KB_RESEARCHER, OPS_LEAD, ORG_B, PEOPLE, api, approve, seed_template, start_chat, worker_for,
)

NEW_TOOLS = ("memory", "routine_list", "routine_create", "routine_update", "routine_delete", "notify")
ADMIN = "user-b-admin"


def seed_with_tools(engine) -> None:
    """`_sample_b` + built-in Spec 063 §3 bind cho kb-researcher (version mới của org)."""
    content = load_template_dir(FIXTURE_TEMPLATES / "_sample_b").model_dump(mode="json")
    content["tools"] = [*content["tools"], *({"tool_id": tool} for tool in NEW_TOOLS)]
    for agent in content["agents"]:
        if agent["member_id"] == KB_RESEARCHER:
            agent["tools"] = [*agent["tools"], *NEW_TOOLS]
    template = Template.model_validate(content)
    TemplateStore(engine).seed(template, bind_people(load_people_file(PEOPLE), template), created_by="test",
                               force_new_version=True)


class ScriptModel:
    """kb-researcher làm theo từ khóa trong objective; dữ liệu tổng hợp."""

    memory_blocks: dict[str, str] = {}
    routine_results: dict[str, object] = {}

    def __init__(self, client=None, registry=None, **settings):
        pass

    def decide(self, c):
        objective = c.objective
        results = c.tool_results
        if "PREFS" in objective:  # F15: khối memory của lượt đầu run gốc (system instructions)
            type(self).memory_blocks[c.run_id] = c.memory_block
            return FinalOutcome(summary="Đã xem.")
        if "ROUTINE" in objective:
            created = [result for result in results if result.tool_id == "routine_create"]
            if created:
                type(self).routine_results[c.run_id] = created[-1]
                return FinalOutcome(summary="Đã tạo lịch chạy.")
            if not results:
                return ToolRequestOutcome(tool="routine_list", routine_query=RoutineListQuery())
            return HumanRequestOutcome.model_validate({"wait_reason": "approval", "proposal": routine_proposal(
                "routine_create", {"task_content": "Liệt kê ticket quá hạn; gửi kết quả bằng notify",
                                   "schedule": "07:00", "timezone": "Asia/Ho_Chi_Minh", "weekdays": [1, 2, 3, 4, 5]})})
        if "FOLLOWUP" in objective:  # Spec 165 §6: việc tiếp nối một lần, chạy trong hội thoại này
            if any(result.tool_id == "routine_create" for result in results):
                return FinalOutcome(summary="Đã hẹn việc tiếp nối.")
            tomorrow = (datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")) + timedelta(days=1)).date().isoformat()
            return HumanRequestOutcome.model_validate({"wait_reason": "approval", "proposal": routine_proposal(
                "routine_create", {"task_content": "Kiểm tra ticket #12 đã đóng chưa", "frequency": "once",
                                   "schedule": "09:00", "run_on": tomorrow, "timezone": "Asia/Ho_Chi_Minh"})})
        if "NOTIFY" in objective:
            if len(results) < 4:
                return ToolRequestOutcome(tool="notify", notify_query=NotifyQuery(message=f"Ticket quá hạn: {len(results) + 2}"))
            return FinalOutcome(summary="Đã báo.")
        if "MEMORY" in objective:
            if not results:
                return ToolRequestOutcome(tool="memory", memory_query=MemoryCommand(
                    command="view", path="/memories/user/so-thich.md"))
            return FinalOutcome(summary=f"memory: {results[-1].status}")
        return FinalOutcome(summary="Không có việc.")


@pytest.fixture
def flow(api, engine, database_url, monkeypatch, mcp_fixture_server):
    client, headers = api
    seed_with_tools(engine)
    monkeypatch.setattr(runner, "OpenAIModelPort", ScriptModel)
    with engine.begin() as conn:
        before = conn.execute(select(turn_requests.c.created_seq).order_by(turn_requests.c.created_seq.desc())
                              .limit(1)).scalar() or 0
        # Request còn xếp hàng của org từ test trước (vd occurrence routine) không được chen vào lượt poll của test này.
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG_B, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
    # Duyệt bởi con người (không qua bộ duyệt tự động của chế độ Tự động — ADR 014 có test riêng).
    with org_plan_first(engine, ORG_B), postgres_checkpointer(database_url) as cp:
        yield client, headers, worker_for(engine, cp, ORG_B)
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.created_seq > before,
                                                 turn_requests.c.status == "failed").values(status="cancelled"))
    seed_template(engine, "_sample_b", ORG_B)


def notifications_of(engine, user, kind):
    with engine.connect() as conn:
        return conn.execute(select(notifications).where(notifications.c.org_id == ORG_B,
                                                        notifications.c.recipient_id == user,
                                                        notifications.c.kind == kind)).mappings().all()


def test_notify_reaches_only_the_requester_and_is_capped(flow, engine):
    client, headers, worker = flow
    before_head = len(notifications_of(engine, DESK_HEAD, "agent.message"))
    others = {user: len(notifications_of(engine, user, "agent.message")) for user in (DESK_DEPUTY, OPS_LEAD, ADMIN)}
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "NOTIFY ticket quá hạn")
    processed = worker.poll_once()
    assert processed.status == "succeeded", processed
    sent = notifications_of(engine, DESK_HEAD, "agent.message")[before_head:]
    # Trần mặc định 3 thông báo / run; lời gọi thứ 4 là lỗi có cấu trúc, không có thông báo.
    assert len(sent) == 3
    assert all(": Ticket quá hạn" in item["summary"] for item in sent)
    conversation = sent[0]["target_ref"]
    assert conversation.startswith("conv_")
    assert {user: len(notifications_of(engine, user, "agent.message")) for user in others} == others
    listed = client.get("/api/v1/notifications", headers=headers(DESK_HEAD)).json()["items"]
    assert any(item["kind"] == "agent.message" for item in listed)


def test_routine_create_needs_approval_then_runs_only_on_weekdays(flow, engine):
    client, headers, worker = flow
    with engine.connect() as conn:
        mine_before = {row.routine_id for row in conn.execute(select(routines.c.routine_id).where(
            routines.c.org_id == ORG_B, routines.c.creator_id == DESK_HEAD))}
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "ROUTINE báo ticket quá hạn 7h sáng thứ 2–6")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    assert run["wait_reason"] == "approval"
    with engine.connect() as conn:
        assert {row.routine_id for row in conn.execute(select(routines.c.routine_id).where(
            routines.c.org_id == ORG_B, routines.c.creator_id == DESK_HEAD))} == mine_before  # chưa duyệt: chưa tạo
    # Người khác không duyệt được đề xuất của requester.
    assert client.get(f"/api/v1/approvals/{run['proposal_id']}", headers=headers(OPS_LEAD)).status_code in {403, 404}
    approve(client, headers, DESK_HEAD, run["proposal_id"])
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    created = [item for item in client.get("/api/v1/routines", headers=headers(DESK_HEAD)).json()["items"]
               if item["routine_id"] not in mine_before]
    assert len(created) == 1
    routine = created[0]
    assert (routine["agent_id"], routine["schedule"], routine["weekdays"], routine["enabled"]) == (
        KB_RESEARCHER, "07:00", [1, 2, 3, 4, 5], True)
    # Không phải routine của người khác.
    assert routine["routine_id"] not in {item["routine_id"] for item in client.get(
        "/api/v1/routines", headers=headers(DESK_DEPUTY)).json()["items"]}
    services = RoutineServices(PlatformServices(engine, policies=policy_repository(engine)))
    with engine.begin() as conn:
        conn.execute(update(routines).where(routines.c.routine_id == routine["routine_id"]).values(
            next_scheduled_at=datetime(2026, 10, 10, 0, 0, tzinfo=UTC)))  # thứ Bảy 07:00 giờ VN (đã qua bộ lọc)
    # next_scheduled_at do service tính theo weekdays; mốc giả ở trên chỉ để tick chạy ngay: lần kế tiếp phải là thứ Hai.
    services.tick(now=datetime(2026, 10, 10, 0, 0, 30, tzinfo=UTC), org_id=ORG_B)
    with engine.connect() as conn:
        row = conn.execute(select(routines.c.next_scheduled_at).where(
            routines.c.routine_id == routine["routine_id"])).scalar_one()
    assert row == datetime(2026, 10, 12, 0, 0, tzinfo=UTC)
    services.tick(now=datetime(2026, 10, 12, 0, 0, 20, tzinfo=UTC), org_id=ORG_B)
    with engine.connect() as conn:
        statuses = conn.execute(select(routine_occurrences.c.scheduled_at, routine_occurrences.c.status).where(
            routine_occurrences.c.routine_id == routine["routine_id"]).order_by(
            routine_occurrences.c.scheduled_at)).all()
    assert [(item.scheduled_at.date().isoformat(), item.status) for item in statuses][-1] == ("2026-10-12", "submitted")
    # Lần chạy của routine thành công mà agent không gọi notify → không có thông báo nào cho người tạo (C5).
    with engine.connect() as conn:
        before = conn.execute(select(notifications.c.notification_id).where(
            notifications.c.org_id == ORG_B, notifications.c.recipient_id == DESK_HEAD)).scalars().all()
    ran = worker.poll_once()
    assert ran.status == "succeeded", ran
    with engine.connect() as conn:
        after = conn.execute(select(notifications.c.notification_id).where(
            notifications.c.org_id == ORG_B, notifications.c.recipient_id == DESK_HEAD)).scalars().all()
    assert sorted(after) == sorted(before)
    # Xóa (service của tool routine_delete): ẩn khỏi danh sách, không chạy nữa.
    services.delete(DESK_HEAD, routine["routine_id"], uuid.uuid4().hex)
    assert routine["routine_id"] not in {item["routine_id"] for item in client.get(
        "/api/v1/routines", headers=headers(DESK_HEAD)).json()["items"]}


def test_agent_follow_up_runs_once_in_the_same_conversation(flow, engine):
    client, headers, worker = flow
    start_chat(client, headers, DESK_HEAD, KB_RESEARCHER, "FOLLOWUP nhắc tôi kiểm tra ticket #12 sáng mai")
    processed = worker.poll_once()
    assert processed.status == "waiting_human", processed
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
    card = approve(client, headers, DESK_HEAD, run["proposal_id"])
    summary = card["canonical_payload"]["summary"]
    for text in ("một lần ngày", "Lần chạy đầu: 09:00", "trong hội thoại này", "luôn hỏi"):
        assert text in summary, (text, summary)
    (done,) = worker.resume_decided_runs()
    assert done.status == "succeeded", done
    created = [item for item in client.get("/api/v1/routines", headers=headers(DESK_HEAD)).json()["items"]
               if item["task_content"] == "Kiểm tra ticket #12 đã đóng chưa"]
    assert len(created) == 1
    routine = created[0]
    assert (routine["frequency"], routine["state"], routine["schedule"]) == ("once", "active", "09:00")
    with engine.connect() as conn:
        conversation = conn.execute(select(runs.c.conversation_id).where(runs.c.run_id == processed.run_id)).scalar_one()
    assert routine["conversation_id"] == conversation
    # Xóa hẳn (xóa qua service chỉ đánh dấu): routine một lần còn lại làm downgrade ở file khác bị 0086 từ chối.
    with engine.begin() as conn:
        conn.execute(routine_occurrences.delete().where(routine_occurrences.c.routine_id == routine["routine_id"]))
        conn.execute(routines.delete().where(routines.c.routine_id == routine["routine_id"]))


def test_a_routine_run_does_not_create_routines(flow, engine):
    """Persona test 18/10: task_content viết kiểu "Mỗi sáng, tổng hợp…" làm lần chạy routine ("Chạy ngay" hoặc theo lịch)
    đề xuất tạo routine mới. Dù đề xuất được duyệt, lần chạy của routine không tạo thêm routine (không nhân đôi lịch)."""
    client, headers, worker = flow
    services = RoutineServices(PlatformServices(engine, policies=policy_repository(engine)))
    routine = services.create(DESK_HEAD, CreateRoutineCommand(
        agent_id=KB_RESEARCHER, task_content="ROUTINE mỗi sáng 7h báo ticket quá hạn", schedule="07:00",
        timezone="Asia/Ho_Chi_Minh", enabled=False), uuid.uuid4().hex)

    def mine():
        with engine.connect() as conn:
            return set(conn.execute(select(routines.c.routine_id).where(
                routines.c.org_id == ORG_B, routines.c.creator_id == DESK_HEAD)).scalars())

    before = mine()
    try:
        services.trigger(DESK_HEAD, routine.routine_id, uuid.uuid4().hex)
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        run = client.get(f"/api/v1/runs/{processed.run_id}", headers=headers(DESK_HEAD)).json()
        approve(client, headers, DESK_HEAD, run["proposal_id"])
        (done,) = worker.resume_decided_runs()
        assert done.status == "succeeded", done
        result = ScriptModel.routine_results[processed.run_id]
        assert (result.status, result.error.code) == ("error", "not_allowed")
        assert mine() == before
    finally:
        services.delete(DESK_HEAD, routine.routine_id, uuid.uuid4().hex)


def test_user_memory_is_private_to_its_owner(flow, engine):
    client, headers, worker = flow
    path = "/memories/user/so-thich.md"
    url = f"/api/v1/agents/{KB_RESEARCHER}/memory/content"
    written = client.put(url, headers=headers(DESK_HEAD), json={"path": path, "content": "luôn gửi dạng bảng"})
    assert written.status_code == 200, written.text
    try:
        assert client.get(url, params={"path": path}, headers=headers(DESK_HEAD)).json()["content"] == \
            "luôn gửi dạng bảng"
        # Người khác dùng cùng agent và admin (có memory.read/write) đều không thấy kho riêng của người khác.
        for other in (DESK_DEPUTY, ADMIN):
            assert client.get(url, params={"path": path}, headers=headers(other)).status_code == 404
            listed = client.get(f"/api/v1/agents/{KB_RESEARCHER}/memory", headers=headers(other))
            assert listed.status_code == 200 and path not in {item["path"] for item in listed.json()["items"]}
        assert path in {item["path"] for item in client.get(
            f"/api/v1/agents/{KB_RESEARCHER}/memory", headers=headers(DESK_HEAD)).json()["items"]}
        # Không có quyền dùng agent (ops-lead): không có gì để xem.
        assert client.get(f"/api/v1/agents/{KB_RESEARCHER}/memory", headers=headers(OPS_LEAD)).status_code in {403, 404}
        # Trong run: agent làm việc cho DESK_DEPUTY không đọc được kho riêng của DESK_HEAD; cho DESK_HEAD thì đọc được.
        for user, expected in ((DESK_DEPUTY, "memory: error"), (DESK_HEAD, "memory: ok")):
            start_chat(client, headers, user, KB_RESEARCHER, "MEMORY xem sở thích")
            processed = worker.poll_once()
            assert processed.status == "succeeded", processed
            with engine.connect() as conn:
                text = conn.execute(select(messages.c.text).where(
                    messages.c.message_id == f"msg:{processed.run_id}:final")).scalar_one()
            assert text == expected
    finally:
        client.request("DELETE", url, params={"path": path}, headers=headers(DESK_HEAD))


def test_user_memory_index_reaches_a_new_root_run_of_its_owner_only(flow, engine):
    """F15 (12/10/2026): chỉ mục `/memories/user/MEMORY.md` của requester có trong khối memory của system instructions ở
    lượt đầu một run gốc MỚI (hội thoại mới) của agent đó; requester khác không thấy (Spec 063 C6)."""
    client, headers, worker = flow
    url = f"/api/v1/agents/{KB_RESEARCHER}/memory/content"
    line = "- [Sở thích trình bày](so-thich.md) — Ưu tiên bảng, ngắn gọn."
    written = client.put(url, headers=headers(DESK_HEAD), json={"path": "/memories/user/MEMORY.md", "content": line})
    assert written.status_code == 200, written.text
    ScriptModel.memory_blocks = {}
    try:
        seen = {}
        for user in (DESK_HEAD, DESK_DEPUTY):
            start_chat(client, headers, user, KB_RESEARCHER, "PREFS trả lời câu hỏi mới")
            processed = worker.poll_once()
            assert processed.status == "succeeded", processed
            seen[user] = ScriptModel.memory_blocks[processed.run_id]
        assert "<<<memory index /memories/user/MEMORY.md>>>" in seen[DESK_HEAD] and line in seen[DESK_HEAD]
        assert line not in seen[DESK_DEPUTY]
    finally:
        client.request("DELETE", url, params={"path": "/memories/user/MEMORY.md"}, headers=headers(DESK_HEAD))
