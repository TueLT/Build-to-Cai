"""Phòng nhiều người (Spec 055 slice 4) trên PostgreSQL + HTTP thật: thành viên theo role của Template hiện hành, route
`/rooms`, request dưới quyền người gửi, "xem riêng" và chia sẻ, câu hỏi `ask_member`, phiếu duyệt đọc được trong phòng.

Org riêng `org-rooms` dựng từ `_sample` (đổi ID org/agent để không đụng principal của org-sample) + một phòng; người mẫu
tổng hợp. Run/tin của agent dựng thẳng qua `PgRunStore` (cùng đường ghi tin với worker), không gọi model.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text, update

from api.main import create_app
from domain.canonical import content_digest
from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.approvals import PgApprovalStore
from persistence.harness_stores import PgRunStore
from persistence.schema import (
    audit_events, messages, notifications, runs, template_current, turn_requests,
)
from task_services.platform import PlatformServices
from task_services.rooms import PgMemberQuestions, room_conversation_id
from template.loader import check_template
from tests.template_fixtures import load_template_dir
from template.model import Template
from template.people import MemberProfile
from template.repository import policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
CONFIG = REPO / "configs"
ORG = "org-rooms"
MANAGER, ADMIN, REVIEWER, DIRECTOR = ("user-rooms-manager", "user-rooms-admin", "user-rooms-reviewer",
                                      "user-rooms-director")
LEAD, ANALYST, READER = "rooms-orchestrator", "rooms-analyst", "rooms-reader"
ROOM = "phong-van-hanh"
CONVERSATION = room_conversation_id(ORG, ROOM)
POLICY_SOURCE = {"source_id": "stock-policy", "connection_ref": "fixture", "provider": "fixture",
                 "locator": "fixture://stock-policy", "source_version": "v1", "content_hash": "sha256:x",
                 "citation_ref": "stock-policy#1", "synthetic": True, "access_ref": "corpus:stock-policy"}


def room_template() -> Template:
    """`_sample` đổi sang org/agent riêng + một phòng (quản lý, quản trị, chuyên viên rà soát). Corpus `stock-policy`
    chỉ quản lý và quản trị đọc được: chuyên viên rà soát là thành viên phòng không đọc được nguồn đó."""
    raw = json.dumps(load_template_dir(FIXTURE_TEMPLATES / "_sample").model_dump(mode="json"), ensure_ascii=False)
    for old, new in (("org-sample", ORG), ("sample-orchestrator", LEAD), ("stock-analyst", ANALYST),
                     ("policy-reader", READER)):
        raw = raw.replace(old, new)
    content = json.loads(raw) | {"template_id": "_sample_rooms"}
    content["corpora"][0]["readers"] = ["ops-manager", "org-admin"]
    content["rooms"] = [{"id": ROOM, "name": "Phòng vận hành kho", "roles": ["ops-manager", "org-admin", "reviewer"],
                         "agents": [LEAD, ANALYST, READER], "lead": LEAD}]
    return check_template(Template.model_validate(content))


def profiles(template: Template, *, reviewer_roles=("reviewer",)) -> tuple[MemberProfile, ...]:
    def user(principal_id, name, roles):
        return MemberProfile(principal_id=principal_id, kind="user", display_name=name, position="Người mẫu",
                             responsibilities="", reports_to_principal_id=None, supervisor_principal_id=None,
                             availability="available", role_ids=tuple(roles))

    people = (user(MANAGER, "Quản lý kho mẫu", ["ops-manager"]), user(ADMIN, "Quản trị mẫu", ["org-admin"]),
              user(REVIEWER, "Rà soát mẫu", reviewer_roles), user(DIRECTOR, "Giám đốc mẫu", ["area-director"]))
    agents = tuple(MemberProfile(principal_id=a.member_id, kind="agent", display_name=a.display_name,
                                 position=a.position, responsibilities="", reports_to_principal_id=None,
                                 supervisor_principal_id=MANAGER, availability="available", role_ids=())
                   for a in template.agents)
    return people + agents


def seed(engine, **kwargs) -> None:
    template = room_template()
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(
            template_current.c.org_id == ORG)).scalar_one_or_none()
    TemplateStore(engine).seed(template, profiles(template, **kwargs), created_by="test",
                               force_new_version=seeded is not None)


@pytest.fixture
def room(engine, monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    seed(engine)
    services = PlatformServices(engine, policies=policy_repository(engine))
    app = create_app()
    app.state.services = services
    with TestClient(app) as client:
        yield client, services


def h(user):
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


def open_room(client, user=MANAGER) -> str:
    response = client.post(f"/api/v1/rooms/{ROOM}/open", headers=h(user))
    assert response.status_code == 200, response.text
    return response.json()["conversation_id"]


def post(client, user, text_body, target=LEAD):
    """Tin phòng giao việc cho `target` bằng @ (sửa đổi Spec 055 Q7, 04/10/2026: việc chỉ bắt đầu khi @ một agent)."""
    return client.post(f"/api/v1/conversations/{CONVERSATION}/messages", headers=h(user),
                       json={"text": f"@{target} {text_body}", "mentions": [f"agent:{target}"]})


def root_run(engine, services, request_id: str, requester: str) -> str:
    """Run gốc của request trong phòng (như worker tạo), chưa chạy."""
    scope_ref = services.prepare_execution_scope(org_id=ORG, requester_id=requester, agent_id=LEAD)
    run_id = f"run_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(insert(runs).values(run_id=run_id, org_id=ORG, request_id=request_id, conversation_id=CONVERSATION,
                                         initiator_id=requester, agent_id=LEAD, execution_scope_ref=scope_ref,
                                         objective="FIXTURE", status="running"))
    return run_id


def finish(engine, request_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id).values(status="finished"))


def messages_of(client, user):
    response = client.get(f"/api/v1/conversations/{CONVERSATION}/messages", headers=h(user))
    assert response.status_code == 200, response.text
    return {item["message_id"]: item for item in response.json()["items"]}


# --- Acceptance 14: thành viên theo role ---


def test_room_membership_follows_current_roles(room, engine):
    client, _ = room
    rooms = client.get("/api/v1/rooms", headers=h(MANAGER)).json()["items"]
    (item,) = [entry for entry in rooms if entry["room_id"] == ROOM]
    assert (item["name"], item["lead_agent_id"], item["agent_ids"]) == ("Phòng vận hành kho", LEAD,
                                                                        [LEAD, ANALYST, READER])
    assert [m["principal_id"] for m in item["members"]] == sorted([ADMIN, MANAGER, REVIEWER])
    assert {m["principal_id"]: m["display_name"] for m in item["members"]}[REVIEWER] == "Rà soát mẫu"
    assert all(0 <= m["color_index"] <= 7 for m in item["members"])

    # Người không giữ role của phòng: không thấy phòng, mở/đọc → 404 có audit.
    assert client.get("/api/v1/rooms", headers=h(DIRECTOR)).json()["items"] == []
    assert client.post(f"/api/v1/rooms/{ROOM}/open", headers=h(DIRECTOR)).status_code == 404
    assert open_room(client, MANAGER) == CONVERSATION == open_room(client, ADMIN)  # tạo lười, ID xác định
    assert client.get(f"/api/v1/conversations/{CONVERSATION}/messages", headers=h(DIRECTOR)).status_code == 404
    with engine.connect() as conn:
        denials = conn.execute(select(audit_events.c.resource_id).where(
            audit_events.c.org_id == ORG, audit_events.c.actor_id == DIRECTOR,
            audit_events.c.reason_code == "room_not_member")).scalars().all()
    assert ROOM in denials and CONVERSATION in denials
    # Phòng không nằm trong danh sách hội thoại riêng.
    assert CONVERSATION not in [c["conversation_id"] for c in
                                client.get("/api/v1/conversations", headers=h(MANAGER)).json()["items"]]
    assert client.get(f"/api/v1/conversations/{CONVERSATION}/messages", headers=h(REVIEWER)).status_code == 200

    # Mất role → mất phòng ở lần đọc sau (không có bảng participant).
    seed(engine, reviewer_roles=())
    assert client.get(f"/api/v1/conversations/{CONVERSATION}/messages", headers=h(REVIEWER)).status_code == 404
    assert client.get("/api/v1/rooms", headers=h(REVIEWER)).json()["items"] == []


# --- Acceptance 15: request dưới quyền người gửi ---


def test_each_sender_runs_under_their_own_identity_and_approval_mode(room, engine):
    client, _ = room
    open_room(client)
    current = client.get("/api/v1/me/preferences", headers=h(ADMIN)).json()
    assert client.put("/api/v1/me/preferences", headers=h(ADMIN), json={
        "approval_mode": "plan_first", "expected_version": current["version"]}).status_code == 200
    first = post(client, MANAGER, "FIXTURE tồn kho kho-a?")
    second = post(client, ADMIN, "FIXTURE tồn kho kho-b?")
    assert first.status_code == second.status_code == 202, (first.text, second.text)
    requests = {item["request_id"]: item for item in client.get(
        f"/api/v1/conversations/{CONVERSATION}/requests", headers=h(REVIEWER)).json()["items"]}
    mine, theirs = requests[first.json()["request_id"]], requests[second.json()["request_id"]]
    assert (mine["requester_id"], theirs["requester_id"]) == (MANAGER, ADMIN)
    assert mine["target_agent_id"] == theirs["target_agent_id"] == LEAD
    assert theirs["approval_mode"] == "plan_first"
    items = messages_of(client, REVIEWER)
    assert items[first.json()["message_id"]]["requester_ref"] == MANAGER
    assert items[second.json()["message_id"]]["requester_ref"] == ADMIN
    # Agent ngoài phòng → 422; người không có agent.execute trên lead → 403 (phòng không cấp quyền).
    assert post(client, MANAGER, "FIXTURE", target="ghost-agent").json()["code"] == "agent_not_in_room"
    assert post(client, REVIEWER, "FIXTURE").status_code == 403
    for request_id in requests:
        with engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == request_id)
                         .values(status="cancelled"))


def test_room_message_starts_work_only_for_mentioned_agents(room, engine):
    """Sửa đổi Spec 055 Q7 (Project Lead 04/10/2026): tin không @ agent nào chỉ được lưu (người nói chuyện, không giao
    lead); @người vẫn thông báo; @hai agent → hai request cùng trỏ một tin; gửi lại cùng Idempotency-Key → đúng bộ đó."""
    client, services = room
    open_room(client)
    url = f"/api/v1/conversations/{CONVERSATION}/messages"

    chat = client.post(url, headers=h(REVIEWER), json={"text": "FIXTURE mọi người xem giúp số kho-a"})
    assert chat.status_code == 202, chat.text
    body = chat.json()
    assert (body["status"], body["request_id"], body["request_ids"]) == ("posted", None, [])
    # Người không có agent.execute trên agent nào (rà soát) vẫn nói chuyện được trong phòng.
    assert messages_of(client, MANAGER)[body["message_id"]]["text"] == "FIXTURE mọi người xem giúp số kho-a"

    mention = client.post(url, headers=h(MANAGER), json={"text": "FIXTURE @Quản trị mẫu kiểm lại giúp",
                                                         "mentions": [f"user:{ADMIN}"]})
    assert mention.status_code == 202 and mention.json()["status"] == "posted"
    inbox = [n for n in client.get("/api/v1/notifications", headers=h(ADMIN)).json()["items"]
             if n["kind"] == "room.mention"]
    assert CONVERSATION in [n["target_ref"] for n in inbox]
    with engine.connect() as conn:
        assert conn.execute(select(turn_requests.c.request_id).where(
            turn_requests.c.message_id.in_([body["message_id"], mention.json()["message_id"]]))).first() is None

    headers = h(MANAGER)
    both = {"text": f"FIXTURE @{LEAD} @{ANALYST} cùng xem tồn kho kho-a",
            "mentions": [f"agent:{ANALYST}", f"agent:{LEAD}"]}
    first = client.post(url, headers=headers, json=both)
    assert first.status_code == 202, first.text
    accepted = first.json()
    assert accepted["status"] == "queued" and len(accepted["request_ids"]) == 2
    assert accepted["request_id"] == accepted["request_ids"][0]
    again = client.post(url, headers=headers, json=both)
    assert again.status_code == 202 and again.json()["request_ids"] == accepted["request_ids"]
    assert again.json()["message_id"] == accepted["message_id"]
    with engine.connect() as conn:
        rows = {row.request_id: row for row in conn.execute(select(turn_requests).where(
            turn_requests.c.request_id.in_(accepted["request_ids"]))).all()}
        stored = conn.execute(select(messages).where(messages.c.message_id == accepted["message_id"])).one()
    assert [rows[item].target_agent_id for item in accepted["request_ids"]] == [ANALYST, LEAD]  # thứ tự nhắc
    assert {row.message_id for row in rows.values()} == {accepted["message_id"]}
    assert {row.requester_id for row in rows.values()} == {MANAGER}
    assert stored.request_id == accepted["request_ids"][0]
    assert stored.addressed_to == [f"agent:{ANALYST}", f"agent:{LEAD}"]
    assert len([m for m in messages_of(client, MANAGER).values()
                if m["text"] == both["text"]]) == 1  # một tin, không nhân bản theo request

    # History của request sau cho từng agent có tin đó đúng một lần.
    for request_id in accepted["request_ids"]:
        finish(engine, request_id)
    for agent in (ANALYST, LEAD):
        later = post(client, MANAGER, "FIXTURE tiếp", target=agent).json()["request_id"]
        texts = [item["text"] for item in services.history_for_request(MANAGER, request_id=later)]
        assert texts.count(both["text"]) == 1, (agent, texts)
        with engine.begin() as conn:
            conn.execute(update(turn_requests).where(turn_requests.c.request_id == later).values(status="cancelled"))

    # Agent ngoài phòng → 422; target_agent_id không đi cùng hỏi tiếp thì không giao việc (không còn mặc định lead).
    outside = client.post(url, headers=h(MANAGER), json={"text": "FIXTURE", "mentions": ["agent:ghost-agent"]})
    assert (outside.status_code, outside.json()["code"]) == (422, "agent_not_in_room")
    legacy = client.post(url, headers=h(MANAGER), json={"text": "FIXTURE không @", "target_agent_id": LEAD})
    assert legacy.status_code == 202 and legacy.json()["status"] == "posted"
    # Người không có agent.execute trên agent được @ → 403 (phòng không cấp quyền).
    denied = client.post(url, headers=h(REVIEWER), json={"text": "FIXTURE", "mentions": [f"agent:{LEAD}"]})
    assert denied.status_code == 403


def test_two_requesters_can_be_active_in_parallel(room, engine):
    """Q9/Q22: nhiều requester song song trong phòng; Spec 062 §4 (migration 0058): một requester cũng có nhiều việc active
    (trần `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` kiểm ở claim, không còn unique index ở DB)."""
    with engine.connect() as conn:
        definition = conn.execute(text("SELECT indexdef FROM pg_indexes WHERE indexname = "
                                       "'ix_turn_requests_active_per_requester'")).scalar_one_or_none() or ""
    assert "requester_id" in definition and "UNIQUE" not in definition
    client, _ = room
    open_room(client)
    ids = [post(client, user, "FIXTURE song song").json()["request_id"] for user in (MANAGER, ADMIN, MANAGER)]
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id.in_(ids)).values(status="active"))
        numbers = dict(conn.execute(select(turn_requests.c.request_id, turn_requests.c.task_number).where(
            turn_requests.c.request_id.in_(ids))).all())
    assert sorted(numbers.values()) == sorted(set(numbers.values())) and None not in numbers.values()
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.conversation_id == CONVERSATION,
                                                 turn_requests.c.status.in_(["active", "queued"]))
                     .values(status="cancelled"))


def test_parallel_task_history_excludes_unfinished_task(room, engine):
    """Spec 062 (D11, AC 7): việc B chạy song song với việc A của cùng requester — history của B không có tin của A khi A
    chưa kết thúc; A kết thúc thì tin của A vào history của lượt sau."""
    client, services = room
    open_room(client)
    first = post(client, MANAGER, "FIXTURE việc A lập lịch ca sáng").json()["request_id"]
    second = post(client, MANAGER, "FIXTURE việc B xem trạm sạc").json()["request_id"]
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id.in_([first, second])).values(status="active"))
    texts = [item["text"] for item in services.history_for_request(MANAGER, request_id=second)]
    assert not any("việc A" in text for text in texts), texts
    finish(engine, first)
    later = post(client, MANAGER, "FIXTURE việc C").json()["request_id"]
    texts = [item["text"] for item in services.history_for_request(MANAGER, request_id=later)]
    assert any("việc A" in text for text in texts) and not any("việc B" in text for text in texts), texts
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.conversation_id == CONVERSATION,
                                                 turn_requests.c.status.in_(["active", "queued"]))
                     .values(status="cancelled"))


# --- Acceptance 16: xem riêng trước, chia sẻ ---


def test_answer_citing_a_source_a_member_cannot_read_is_private_until_shared(room, engine):
    client, services = room
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE quy định kho?").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    PgRunStore(engine).update(run_id, status="succeeded", output={
        "summary": "FIXTURE theo quy định kho", "source_refs": [POLICY_SOURCE]})
    message_id = f"msg:{run_id}:final"

    own = messages_of(client, MANAGER)[message_id]
    assert (own["visibility"], own["withheld"], own["text"]) == ("private", False, "FIXTURE theo quy định kho")
    for other in (ADMIN, REVIEWER):  # đọc được nguồn hay không, người khác chỉ thấy dòng "đã trả lời riêng"
        hidden = messages_of(client, other)[message_id]
        assert hidden["withheld"] and hidden["source_refs"] == [] and hidden["report"] is None
        assert hidden["text"] == "Điều phối rà soát kho đã trả lời riêng cho Quản lý kho mẫu."

    # History của request người khác không chứa tin "xem riêng"; của chính requester thì có.
    finish(engine, accepted["request_id"])
    later_admin = post(client, ADMIN, "FIXTURE tiếp").json()["request_id"]
    assert all("FIXTURE theo quy định kho" not in item["text"]
               for item in services.history_for_request(ADMIN, request_id=later_admin))
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == later_admin).values(status="cancelled"))
    later_own = post(client, MANAGER, "FIXTURE tiếp").json()["request_id"]
    assert any("FIXTURE theo quy định kho" in item["text"]
               for item in services.history_for_request(MANAGER, request_id=later_own))
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == later_own).values(status="cancelled"))

    # Chỉ requester chia sẻ. Có thành viên không đọc được nguồn → phải xác nhận tiết lộ (issue #109), chưa xác nhận thì
    # tin vẫn "xem riêng".
    assert client.post(f"/api/v1/messages/{message_id}/share", headers=h(ADMIN)).status_code == 403
    unconfirmed = client.post(f"/api/v1/messages/{message_id}/share", headers=h(MANAGER))
    assert unconfirmed.status_code == 409
    assert messages_of(client, MANAGER)[message_id]["visibility"] == "private"
    shared = client.post(f"/api/v1/messages/{message_id}/share", headers=h(MANAGER),
                         json={"acknowledge_disclosure": True})
    assert shared.status_code == 200 and shared.json()["visibility"] == "room"
    # Người không đọc được nguồn (REVIEWER) được liệt kê; người đọc được nguồn không cần.
    assert shared.json()["disclosed_to"] == [REVIEWER]
    # Sau chia sẻ mọi thành viên đọc được chữ của câu trả lời; ai thiếu quyền nguồn không thấy nguồn/báo cáo/file.
    admin_view = messages_of(client, ADMIN)[message_id]
    assert admin_view["text"] == "FIXTURE theo quy định kho"
    reviewer_view = messages_of(client, REVIEWER)[message_id]
    assert not reviewer_view["withheld"] and reviewer_view["text"] == "FIXTURE theo quy định kho"
    assert reviewer_view["shared_by"] == MANAGER and reviewer_view["sources_withheld"]
    assert reviewer_view["source_refs"] == [] and reviewer_view["report"] is None
    assert not admin_view["sources_withheld"] and admin_view["source_refs"]
    # Có audit "ai chia sẻ, tiết lộ cho ai".
    with engine.connect() as conn:
        audit = conn.execute(select(audit_events.c.actor_id, audit_events.c.reason_code).where(
            audit_events.c.org_id == ORG, audit_events.c.event == "message.share",
            audit_events.c.resource_id == message_id)).one()
    assert audit.actor_id == MANAGER and REVIEWER in audit.reason_code
    # Chia sẻ lại là idempotent, không ghi thêm audit.
    again = client.post(f"/api/v1/messages/{message_id}/share", headers=h(MANAGER), json={"acknowledge_disclosure": True})
    assert again.status_code == 200 and again.json()["disclosed_to"] == []


def test_answer_everyone_can_read_stays_in_the_room(room, engine):
    client, services = room
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE không nguồn").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    PgRunStore(engine).update(run_id, status="succeeded", output={"summary": "FIXTURE không trích nguồn"})
    assert messages_of(client, REVIEWER)[f"msg:{run_id}:final"]["visibility"] == "room"
    finish(engine, accepted["request_id"])


# --- Acceptance 17: ask_member ---


def test_member_question_notifies_the_member_who_or_the_requester_can_answer(room, engine):
    client, services = room
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE cần hỏi rà soát").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    port = PgMemberQuestions(services)
    assert port.problem(run_id, REVIEWER) is None
    assert "là requester" in port.problem(run_id, MANAGER)
    assert "không phải thành viên" in port.problem(run_id, DIRECTOR)
    assert port.display_name(run_id, REVIEWER) == "Rà soát mẫu"

    wait_id = f"{run_id}:member:1"
    PgRunStore(engine).update(run_id, status="waiting_human", wait_reason="input", wait_id=wait_id, wait_revision=1,
                              output={"question": "FIXTURE kho-a đã kiểm chưa?"}, wait_addressee=REVIEWER)
    question = messages_of(client, MANAGER)[f"msg:{run_id}:wait:{wait_id}:1"]
    assert question["kind"] == "question"
    with engine.connect() as conn:
        assert conn.execute(select(messages.c.addressed_to).where(
            messages.c.message_id == question["message_id"])).scalar_one() == [f"user:{REVIEWER}"]
    inbox = client.get("/api/v1/notifications", headers=h(REVIEWER)).json()["items"]
    assert any(n["kind"] == "room.question" and n["target_ref"] == CONVERSATION for n in inbox)
    assert client.get(f"/api/v1/runs/{run_id}", headers=h(REVIEWER)).json()["wait_addressee"] == REVIEWER

    body = {"wait_id": wait_id, "wait_revision": 1, "text": "FIXTURE đã kiểm"}
    # Thành viên khác (không được hỏi) và người ngoài phòng không trả lời được.
    assert client.post(f"/api/v1/runs/{run_id}/replies", headers=h(ADMIN), json=body).status_code == 403
    assert client.post(f"/api/v1/runs/{run_id}/replies", headers=h(DIRECTOR), json=body).status_code == 403
    answered = client.post(f"/api/v1/runs/{run_id}/replies", headers=h(REVIEWER), json=body)
    assert answered.status_code == 202, answered.text
    assert messages_of(client, MANAGER)[answered.json()["message_id"]]["author_ref"] == REVIEWER

    # Requester trả lời thay (hoặc bỏ chờ) một câu hỏi khác.
    other = root_run(engine, services, accepted["request_id"], MANAGER)
    PgRunStore(engine).update(other, status="waiting_human", wait_reason="input", wait_id=f"{other}:member:1",
                              wait_revision=1, output={"question": "FIXTURE?"}, wait_addressee=REVIEWER)
    assert client.post(f"/api/v1/runs/{other}/replies", headers=h(MANAGER), json={
        "wait_id": f"{other}:member:1", "wait_revision": 1, "text": "FIXTURE bỏ chờ"}).status_code == 202

    # Trần số câu mỗi request (mặc định 3): hai câu đã hỏi + một câu nữa → câu thứ 4 bị từ chối.
    PgRunStore(engine).update(other, status="running", wait_reason=None, wait_id=None, wait_revision=None)
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.wait_addressee).where(runs.c.run_id == other)).scalar_one() is None
    third = root_run(engine, services, accepted["request_id"], MANAGER)
    PgRunStore(engine).update(third, status="waiting_human", wait_reason="input", wait_id=f"{third}:member:1",
                              wait_revision=1, output={"question": "FIXTURE ba?"}, wait_addressee=REVIEWER)
    assert port.problem(run_id, REVIEWER) == "Đã hỏi đủ 3 người trong yêu cầu này; hỏi requester bằng ask_requester."
    finish(engine, accepted["request_id"])


class AskMemberModel:
    """Model scripted: lead hỏi chuyên viên rà soát bằng `ask_member`, có câu trả lời thì trả kết quả."""

    contexts: list = []

    def __init__(self, client, registry, **settings):
        self.registry = registry

    def decide(self, context):
        type(self).contexts.append(context)
        if any((item.text or "").startswith("[Trả lời của") for item in context.history):
            return FinalOutcome(summary="FIXTURE đã có câu trả lời của rà soát")
        return HumanRequestOutcome(wait_reason="input", question="FIXTURE kho-a đã kiểm chưa?", addressee=REVIEWER)


def test_ask_member_end_to_end_with_worker(room, engine, database_url, monkeypatch):
    """Acceptance 17 qua runner thật: model thấy thành viên phòng (`room_member`), run chờ người được hỏi; người đó (không
    có `agent.execute` trên lead) trả lời, worker chạy tiếp và model nhận câu trả lời có nhãn "Trả lời của <Người>"."""
    from harness.coordination import runner
    from persistence.checkpoint import postgres_checkpointer
    from test_effect_routing import worker_for

    client, _ = room
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", AskMemberModel)
    AskMemberModel.contexts = []
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE nhờ hỏi rà soát").json()
    with postgres_checkpointer(database_url) as checkpointer:
        worker = worker_for(engine, checkpointer, ORG)
        processed = worker.poll_once()
        assert processed.status == "waiting_human", processed
        first = AskMemberModel.contexts[0]
        assert {m.principal_id: m.relations for m in first.members}[REVIEWER] == ["room_member"]
        waiting = client.get(f"/api/v1/runs/{processed.run_id}", headers=h(REVIEWER)).json()
        assert (waiting["wait_reason"], waiting["wait_addressee"]) == ("input", REVIEWER)
        assert waiting["wait_id"] == f"{processed.run_id}:member:1"
        replied = client.post(f"/api/v1/runs/{processed.run_id}/replies", headers=h(REVIEWER), json={
            "wait_id": waiting["wait_id"], "wait_revision": waiting["wait_revision"], "text": "FIXTURE đã kiểm sáng nay"})
        assert replied.status_code == 202, replied.text
        (resumed,) = worker.resume_replied_runs()
    assert resumed.status == "succeeded", resumed
    answer = AskMemberModel.contexts[-1].history[-1]
    assert answer.author_ref == REVIEWER
    assert answer.text.startswith("[Trả lời của Rà soát mẫu") and answer.text.endswith("FIXTURE đã kiểm sáng nay")
    with engine.connect() as conn:
        assert conn.execute(select(turn_requests.c.status).where(
            turn_requests.c.request_id == accepted["request_id"])).scalar_one() == "finished"


def test_people_mentioned_in_a_room_are_notified(room, engine):
    """§6 Thông báo: người (`user:<id>`) được @ trong tin của phòng nhận `room.mention`; chỉ thành viên phòng, không tự
    thông báo cho người gửi, ref agent không sinh thông báo. Composer ghi `addressed_to` ở slice 1/2."""
    from task_services.rooms import notify_mentions

    client, _ = room
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE @rà soát xem giúp").json()
    refs = [f"user:{REVIEWER}", f"user:{DIRECTOR}", f"user:{MANAGER}", f"agent:{ANALYST}"]
    with engine.begin() as conn:
        notified = notify_mentions(conn, org_id=ORG, conversation_id=CONVERSATION, message_id=accepted["message_id"],
                                   author_id=MANAGER, addressed_to=refs)
        again = notify_mentions(conn, org_id=ORG, conversation_id=CONVERSATION, message_id=accepted["message_id"],
                                author_id=MANAGER, addressed_to=refs)
    assert notified == again == [REVIEWER]
    inbox = [n for n in client.get("/api/v1/notifications", headers=h(REVIEWER)).json()["items"]
             if n["kind"] == "room.mention"]
    assert len(inbox) == 1 and inbox[0]["target_ref"] == CONVERSATION  # idempotent theo tin
    assert not [n for n in client.get("/api/v1/notifications", headers=h(DIRECTOR)).json()["items"]
                if n["kind"] == "room.mention"]
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == accepted["request_id"])
                     .values(status="cancelled"))


# --- Acceptance 18: phiếu duyệt trong phòng ---


def test_room_members_read_the_approval_but_only_the_approver_decides(room, engine):
    client, services = room
    open_room(client)
    accepted = post(client, MANAGER, "FIXTURE đề xuất rà soát").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    proposal_id = f"prop_{uuid.uuid4().hex}"
    payload = {"title": "FIXTURE rà soát", "summary": "FIXTURE", "observations": [], "hypotheses": [],
               "limitations": [], "source_refs": [], "fields": {}}
    PgApprovalStore(engine).create_proposal(
        org_id=ORG, proposal_id=proposal_id, revision=1, run_id=run_id, action="assign_task",
        recipient_ref=REVIEWER, approver_ref=MANAGER, payload=payload, content_digest=content_digest(payload),
        expires_at=datetime.now(UTC) + timedelta(hours=1))
    PgRunStore(engine).update(run_id, status="waiting_human", wait_reason="approval", wait_id=proposal_id,
                              wait_revision=1, proposal={"proposal_id": proposal_id, "revision": 1, "payload": payload},
                              output={})
    card = messages_of(client, REVIEWER)[f"msg:{run_id}:proposal:{proposal_id}:1"]
    assert card["kind"] == "approval" and card["approver_ref"] == MANAGER  # "Chờ Quản lý kho mẫu duyệt"
    assert client.get(f"/api/v1/approvals/{proposal_id}", headers=h(REVIEWER)).status_code == 200
    assert client.get(f"/api/v1/approvals/{proposal_id}", headers=h(DIRECTOR)).status_code == 403
    decided = client.post(f"/api/v1/approvals/{proposal_id}/decisions", headers=h(REVIEWER), json={
        "proposal_revision": 1, "expected_version": 0, "choice": "approve"})
    assert decided.status_code == 403 and decided.json()["code"] == "forbidden"
    with engine.connect() as conn:
        assert conn.execute(select(notifications.c.kind).where(
            notifications.c.recipient_id == MANAGER, notifications.c.target_ref == proposal_id)).scalars().all() == [
            "approval.requested"]
    finish(engine, accepted["request_id"])


# --- Spec 060: chỉ báo "đang nhập" ---


def typing_frames(subscription, expected: int, timeout: float = 3.0) -> list[dict]:
    """Frame tạm tới hub LISTEN của process cho subscriber, chờ tối đa `timeout` giây tới khi đủ `expected`."""
    import time as _time

    deadline = _time.monotonic() + timeout
    items: list[dict] = []
    while len(items) < expected and _time.monotonic() < deadline:
        try:
            items.append(subscription.queue.get_nowait())
        except Exception:
            _time.sleep(0.02)
    return items


def test_typing_reaches_hub_only_for_room_members_and_never_to_the_typer(room):
    import asyncio

    from persistence.answer_stream import answer_delta_hub
    from task_services.stream import StreamService

    client, services = room
    open_room(client)
    hub = answer_delta_hub(services.engine)
    assert hub.ensure_started()
    loop = asyncio.new_event_loop()
    try:
        subscription = hub.subscribe(ORG, loop)
        response = client.post(f"/api/v1/conversations/{CONVERSATION}/typing", headers=h(MANAGER), json={"typing": True})
        assert response.status_code == 204, response.text
        # call_soon_threadsafe cần vòng lặp chạy để đẩy vào queue.
        loop.run_until_complete(asyncio.sleep(0.5))
        (frame,) = typing_frames(subscription, 1)
        assert frame["frame"] == "conversation.typing" and frame["typing"] is True
        assert frame["user_id"] == MANAGER and frame["conversation_id"] == CONVERSATION
        # Người khác trong phòng thấy; chính người nhập không nhận lại frame của mình.
        stream = StreamService(services, retention=timedelta(hours=1))
        assert stream.delta_visible(ADMIN, frame) is True
        assert stream.delta_visible(MANAGER, frame) is False
        # Giám đốc không thuộc phòng: không thấy.
        assert stream.delta_visible(DIRECTOR, frame) is False
        subscription.close()
    finally:
        loop.close()


def test_typing_requires_room_membership_and_a_valid_body(room):
    client, _ = room
    open_room(client)
    # Không thuộc phòng → 404 che sự tồn tại phòng, như đường đọc.
    assert client.post(f"/api/v1/conversations/{CONVERSATION}/typing", headers=h(DIRECTOR),
                       json={"typing": True}).status_code == 404
    assert client.post(f"/api/v1/conversations/{CONVERSATION}/typing", headers=h(MANAGER), json={}).status_code == 422
    assert client.post(f"/api/v1/conversations/{CONVERSATION}/typing", headers=h(MANAGER),
                       json={"typing": False}).status_code == 204


# --- Spec 140 D4: tìm tin nhắn trong phòng theo đúng quyền đọc ---


def search_ids(client, user, query):
    response = client.get("/api/v1/search", params={"q": query}, headers={"X-Dev-User": user})
    assert response.status_code == 200, response.text
    return {hit["message_id"]: hit for hit in response.json()["messages"]}


def test_room_search_respects_membership_and_private_answers(room, engine):
    client, services = room
    open_room(client)
    marker = uuid.uuid4().hex[:8]
    accepted = post(client, MANAGER, f"FIXTURE tồn kho {marker}?").json()
    run_id = root_run(engine, services, accepted["request_id"], MANAGER)
    PgRunStore(engine).update(run_id, status="succeeded", output={
        "summary": f"FIXTURE tồn kho {marker} theo quy định", "source_refs": [POLICY_SOURCE]})
    answer = f"msg:{run_id}:final"
    question = accepted["message_id"]

    mine = search_ids(client, MANAGER, f"ton kho {marker}")
    assert {question, answer} <= set(mine)
    assert mine[answer]["conversation"] == {"conversation_id": CONVERSATION, "kind": "room", "room_id": ROOM,
                                            "title": "Phòng vận hành kho", "target_agent_id": None}
    # Thành viên khác thấy câu hỏi trong phòng, không thấy câu trả lời "xem riêng" (kể cả đoạn trích).
    for other in (ADMIN, REVIEWER):
        found = search_ids(client, other, f"ton kho {marker}")
        assert question in found and answer not in found
    # Không phải thành viên phòng: không thấy gì của phòng.
    assert search_ids(client, DIRECTOR, marker) == {}
    finish(engine, accepted["request_id"])
