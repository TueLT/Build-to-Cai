"""Spec 096: thông báo có việc đi kèm tự đóng khi việc đóng; đếm chưa đọc và "Đọc tất cả" một request, trên PostgreSQL thật.

Policy viết tay (owner rule S2 như policy sinh từ Template), org/ID riêng để chạy chung database test. Dữ liệu tổng hợp.
"""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, update

from api.main import create_app
from governance.auth.policy import load_policy
from governance.auth.repository import FilePolicyRepository
from persistence.notifications import next_notification_sequence
from persistence.schema import (
    audit_events, conversations, execution_scopes, notifications, proposals, runs, tasks, tickets,
)
from task_services.platform import PlatformServices

OWNER_ACTIONS = [("notification.read", "notification"), ("notification.mark_read", "notification")]


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org, owner, outsider, agent = [f"{kind}-{uuid4().hex[:12]}" for kind in ("org-ntf", "user", "user", "agent")]
    grants = [dict(grant_id=f"owner:{user}:{action}", principal_type="user", principal_id=user,
                   action=action, resource_type=resource_type, resource_id=user)
              for user in (owner, outsider) for action, resource_type in OWNER_ACTIONS]
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind in [(owner, "user"), (outsider, "user"), (agent, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    policies.current_policy(org)

    def set_policy(*, drop=()):
        policies._cache[org] = load_policy({"org_id": org, "approval_rules": [],
                                            "grants": [g for g in grants if (g["principal_id"], g["action"]) not in drop]})

    scope = f"scope-{uuid4().hex[:12]}"
    conversation = f"cnv-{uuid4().hex[:12]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=owner))
        conn.execute(insert(conversations).values(conversation_id=conversation, org_id=org, created_by=owner,
                                                  target_agent_id=agent))
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    app = create_app()
    app.state.services = platform
    with TestClient(app) as client:
        yield dict(org=org, owner=owner, outsider=outsider, agent=agent, scope=scope, conversation=conversation,
                   client=client, engine=engine, set_policy=set_policy)


def headers(user, key=True):
    return {"X-Dev-User": user, **({"Idempotency-Key": uuid4().hex} if key else {})}


def notify(e, kind, target, recipient=None):
    notification_id = f"ntf_{uuid4().hex}"
    recipient = recipient or e["owner"]
    with e["engine"].begin() as conn:
        conn.execute(insert(notifications).values(
            notification_id=notification_id, org_id=e["org"], recipient_id=recipient,
            sequence=next_notification_sequence(conn, e["org"], recipient), kind=kind, target_ref=target,
            summary=f"{kind} (tổng hợp)"))
    return notification_id


def run(e, *, status="waiting_human", wait_reason=None, addressee=None, initiator=None):
    run_id = f"run-{uuid4().hex[:12]}"
    with e["engine"].begin() as conn:
        conn.execute(insert(runs).values(
            run_id=run_id, org_id=e["org"], conversation_id=e["conversation"], initiator_id=initiator or e["owner"],
            agent_id=e["agent"], execution_scope_ref=e["scope"], objective="Việc (tổng hợp)", status=status,
            wait_reason=wait_reason, wait_addressee=addressee))
    return run_id


def set_row(e, table, where, **values):
    with e["engine"].begin() as conn:
        conn.execute(update(table).where(where).values(**values))


def unread_ids(e, user=None):
    response = e["client"].get("/api/v1/notifications", params={"unread": "true"}, headers=headers(user or e["owner"], False))
    assert response.status_code == 200, response.text
    return {item["notification_id"] for item in response.json()["items"]}


def test_approval_notification_closes_when_proposal_expires_or_run_ends(env):
    e = env
    waiting = run(e, wait_reason="approval")
    proposal_id = f"prp-{uuid4().hex[:12]}"
    with e["engine"].begin() as conn:
        conn.execute(insert(proposals).values(
            proposal_id=proposal_id, revision=1, org_id=e["org"], run_id=waiting, action="assign_task",
            recipient_ref=e["agent"], approver_ref=e["owner"], payload_ref=f"{proposal_id}/r1", payload={},
            content_digest="d", expires_at=datetime.now(UTC) + timedelta(hours=1)))
    note = notify(e, "approval.requested", proposal_id)
    assert note in unread_ids(e)
    # Run chưa tới `waiting_human` (proposal ghi trước khi run chuyển sang chờ): chưa đóng.
    set_row(e, runs, runs.c.run_id == waiting, status="running", wait_reason=None)
    assert note in unread_ids(e)
    set_row(e, runs, runs.c.run_id == waiting, status="waiting_human", wait_reason="approval")
    set_row(e, proposals, proposals.c.proposal_id == proposal_id, expires_at=datetime.now(UTC) - timedelta(minutes=1))
    assert note not in unread_ids(e)

    # Run đã dừng (hủy) mà proposal còn hạn: cũng đóng. Proposal không tồn tại: đóng.
    ended = run(e, wait_reason="approval")
    other = f"prp-{uuid4().hex[:12]}"
    with e["engine"].begin() as conn:
        conn.execute(insert(proposals).values(
            proposal_id=other, revision=1, org_id=e["org"], run_id=ended, action="assign_task",
            recipient_ref=e["agent"], approver_ref=e["owner"], payload_ref=f"{other}/r1", payload={},
            content_digest="d", expires_at=datetime.now(UTC) + timedelta(hours=1)))
    second, missing = notify(e, "approval.requested", other), notify(e, "approval.requested", "prp-missing")
    assert unread_ids(e) == {second}
    set_row(e, runs, runs.c.run_id == ended, status="cancelled", wait_reason=None)
    assert unread_ids(e) == set()
    with e["engine"].connect() as conn:
        assert conn.execute(select(notifications.c.read_at).where(
            notifications.c.notification_id == missing)).scalar_one() is not None


def test_task_notification_closes_when_task_done_or_cancelled(env):
    e = env
    ids = {}
    with e["engine"].begin() as conn:
        for name in ("open", "done", "cancelled"):
            ids[name] = f"task_{uuid4().hex}"
            conn.execute(insert(tasks).values(task_id=ids[name], org_id=e["org"], requester_id=e["agent"],
                                              assignee_ref=e["owner"], objective=f"Việc {name} (tổng hợp)"))
    notes = {name: notify(e, "task.assigned", task_id) for name, task_id in ids.items()}
    # Task chưa đọc được (thiếu `task.read`) vẫn bị ẩn khỏi danh sách như trước; kiểm trạng thái thẳng ở DB.
    set_row(e, tasks, tasks.c.task_id == ids["done"], status="completed")
    set_row(e, tasks, tasks.c.task_id == ids["cancelled"], status="cancelled")
    unread_ids(e)
    with e["engine"].connect() as conn:
        read = dict(conn.execute(select(notifications.c.notification_id, notifications.c.read_at).where(
            notifications.c.notification_id.in_(list(notes.values())))).all())
    assert read[notes["open"]] is None
    assert read[notes["done"]] is not None and read[notes["cancelled"]] is not None


def test_conversation_waits_close_when_answered(env):
    e = env
    access = run(e, wait_reason="access")
    asked = run(e, wait_reason="input", addressee=e["owner"], initiator=e["outsider"])
    access_note = notify(e, "access.requested", e["conversation"])
    question_note = notify(e, "room.question", e["conversation"])
    # Run chờ câu hỏi của người khác không giữ câu hỏi của người nhận mở.
    run(e, wait_reason="input", addressee=e["outsider"])
    info = notify(e, "agent.message", e["conversation"])
    assert unread_ids(e) == {access_note, question_note, info}

    set_row(e, runs, runs.c.run_id == access, status="running", wait_reason=None)
    assert unread_ids(e) == {question_note, info}
    set_row(e, runs, runs.c.run_id == asked, status="succeeded", wait_reason=None)
    # Thông báo thông tin không tự đóng.
    assert unread_ids(e) == {info}


def test_ticket_notification_closes_when_resolved_or_rejected(env):
    e = env
    with e["engine"].begin() as conn:
        for number in (1, 2, 3):
            conn.execute(insert(tickets).values(ticket_id=f"tkt_{uuid4().hex}", org_id=e["org"], number=number,
                                                title=f"Ticket {number} (tổng hợp)", type="other",
                                                description="Mô tả (tổng hợp)", created_by=e["outsider"]))
    notes = {number: notify(e, "ticket.created", f"T-{number}") for number in (1, 2, 3)}
    updated = notify(e, "ticket.updated", "T-2")
    set_row(e, tickets, (tickets.c.org_id == e["org"]) & (tickets.c.number == 2), status="resolved")
    set_row(e, tickets, (tickets.c.org_id == e["org"]) & (tickets.c.number == 3), status="rejected")
    assert unread_ids(e) == {notes[1], updated}


def test_unread_count_and_read_all_match_the_list(env):
    e = env
    client, owner = e["client"], e["owner"]
    mine = [notify(e, "agent.message", e["conversation"]) for _ in range(3)]
    theirs = notify(e, "agent.message", e["conversation"], recipient=e["outsider"])
    client.post(f"/api/v1/notifications/{mine[0]}/read", headers=headers(owner))

    count = client.get("/api/v1/notifications/unread-count", headers=headers(owner, False))
    assert count.status_code == 200 and count.json() == {"unread": 2}
    listed = client.get("/api/v1/notifications", headers=headers(owner, False)).json()["items"]
    assert len(listed) == 3 and all(item["created_at"] for item in listed)
    # Spec 140 §5: mỗi mục mang nhóm preference của kind (FE lọc thông báo trình duyệt theo nhóm).
    assert {item["category"] for item in listed} == {"task_results"}
    assert unread_ids(e) == set(mine[1:])

    # Cursor của danh sách chưa đọc không dùng cho danh sách đầy đủ.
    page = client.get("/api/v1/notifications", params={"unread": "true", "limit": 1}, headers=headers(owner, False))
    cursor = page.json()["next_cursor"]
    assert cursor and client.get("/api/v1/notifications", params={"cursor": cursor},
                                 headers=headers(owner, False)).status_code == 422

    marked = client.post("/api/v1/notifications/read-all", headers=headers(owner))
    assert marked.status_code == 200 and marked.json() == {"marked": 2}
    assert client.get("/api/v1/notifications/unread-count", headers=headers(owner, False)).json() == {"unread": 0}
    assert client.post("/api/v1/notifications/read-all", headers=headers(owner)).json() == {"marked": 0}
    # Inbox của người khác không đổi và không đếm vào.
    assert unread_ids(e, e["outsider"]) == {theirs}
    assert client.get("/api/v1/notifications/unread-count",
                      headers=headers(e["outsider"], False)).json() == {"unread": 1}
    (row,) = [r for r in audit(e, "authorization:notification.mark_read") if r["actor_id"] == owner][-1:]
    assert row["decision"] == "allow" and row["payload_digest"]


def test_count_and_read_all_require_grants(env):
    e = env
    client, owner = e["client"], e["owner"]
    note = notify(e, "agent.message", e["conversation"])
    e["set_policy"](drop={(owner, "notification.read")})
    assert client.get("/api/v1/notifications/unread-count", headers=headers(owner, False)).status_code == 403
    assert client.post("/api/v1/notifications/read-all", headers=headers(owner)).status_code == 403
    e["set_policy"](drop={(owner, "notification.mark_read")})
    assert client.post("/api/v1/notifications/read-all", headers=headers(owner)).status_code == 403
    with e["engine"].connect() as conn:
        assert conn.execute(select(notifications.c.read_at).where(
            notifications.c.notification_id == note)).scalar_one() is None
    assert [r["decision"] for r in audit(e, "authorization:notification.mark_read")][-1] == "deny"


def audit(e, event):
    with e["engine"].connect() as conn:
        return conn.execute(select(audit_events).where(audit_events.c.org_id == e["org"], audit_events.c.event == event)
                            .order_by(audit_events.c.created_at, audit_events.c.event_id)).mappings().all()
