"""Governance gaps (scope §5 bước 5) trên PostgreSQL thật.

- Cancel request và notification (list, đánh dấu đọc) kiểm grant qua `PlatformServices.authorize`.
- Routine (API + scheduler) và worker ghi audit cho mọi decision, không gọi evaluator trần.
- Approval rule của policy được tôn trọng: route không có luồng duyệt trả 403 `approval_required`,
  worker không chạy; decision vẫn được audit (reason `approval_required`).

Policy viết tay trong thư mục tạm, mô phỏng owner rule (S2) của policy sinh từ Template; org/ID riêng
để chạy chung database test.
"""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from api.main import create_app
from api.schemas.configuration import CreateRoutineCommand
from governance.auth.policy import load_policy
from governance.auth.repository import FilePolicyRepository
from harness.coordination.worker import Worker
from persistence.notifications import next_notification_sequence
from persistence.schema import audit_events, notifications, turn_requests
from task_services.platform import PlatformServices
from task_services.routines import RoutineServices

OWNER_ACTIONS = [
    ("conversation.read", "conversation"), ("conversation.create", "conversation"),
    ("conversation.write", "conversation"), ("request.read", "request"), ("request.reply", "request"),
    ("request.cancel", "request"), ("notification.read", "notification"),
    ("notification.mark_read", "notification"), ("routine.read", "routine"),
    ("routine.configure", "routine"), ("routine.trigger", "routine"),
]


class ReachedModel(Exception):
    """Worker đã qua mọi kiểm quyền và bắt đầu dựng coordinator (chưa chạy model)."""


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org, owner, outsider, agent = [f"{kind}-{uuid4().hex[:12]}" for kind in ("org-gov", "user", "user", "agent")]
    grants = [dict(grant_id=f"owner:{user}:{action}", principal_type="user", principal_id=user,
                   action=action, resource_type=resource_type, resource_id=user)
              for user in (owner, outsider) for action, resource_type in OWNER_ACTIONS]
    grants.append(dict(grant_id="execute", principal_type="user", principal_id=owner,
                       action="agent.execute", resource_type="agent", resource_id=agent))
    document = {"org_id": org, "grants": grants, "approval_rules": []}
    (tmp_path / f"{org}.json").write_text(json.dumps(document), encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind in [(owner, "user"), (outsider, "user"), (agent, "agent")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    policies.current_policy(org)

    def set_policy(*, drop=(), approval=()):
        """Đổi policy hiện hành: bỏ grant theo (principal, action), thêm approval rule theo action."""
        changed = {"org_id": org, "approval_rules": [{"rule_id": f"approve-{a}", "action": a} for a in approval],
                   "grants": [g for g in grants if (g["principal_id"], g["action"]) not in set(drop)]}
        policies._cache[org] = load_policy(changed)

    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    app = create_app()
    app.state.services = platform
    with TestClient(app) as client:
        yield dict(org=org, owner=owner, outsider=outsider, agent=agent, platform=platform, policies=policies,
                   client=client, engine=engine, set_policy=set_policy)


def headers(user, key=True):
    return {"X-Dev-User": user, **({"Idempotency-Key": uuid4().hex} if key else {})}


def audit(engine, org, event, *, actor=None):
    query = select(audit_events).where(audit_events.c.org_id == org, audit_events.c.event == event)
    if actor is not None:
        query = query.where(audit_events.c.actor_id == actor)
    with engine.connect() as conn:
        return conn.execute(query.order_by(audit_events.c.created_at, audit_events.c.event_id)).mappings().all()


def queued_request(e):
    client, owner = e["client"], e["owner"]
    conversation = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]}, headers=headers(owner))
    assert conversation.status_code == 201, conversation.text
    conversation_id = conversation.json()["conversation_id"]
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(owner),
                         json={"text": "Tổng hợp tình hình (tổng hợp)", "target_agent_id": e["agent"]})
    assert posted.status_code == 202, posted.text
    (request,) = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=headers(owner, False)).json()["items"]
    return request


def request_status(engine, request_id):
    with engine.connect() as conn:
        return conn.execute(select(turn_requests.c.status).where(turn_requests.c.request_id == request_id)).scalar_one()


def notify(engine, org, recipient, kind="approval.requested"):
    notification_id = f"ntf_{uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(insert(notifications).values(
            notification_id=notification_id, org_id=org, recipient_id=recipient,
            sequence=next_notification_sequence(conn, org, recipient), kind=kind,
            target_ref=f"proposal_{uuid4().hex}", summary="Thông báo tổng hợp"))
    return notification_id


def test_cancel_request_requires_request_cancel_grant_and_is_audited(env):
    e = env
    client, engine, owner = e["client"], e["engine"], e["owner"]
    request = queued_request(e)
    url = f"/api/v1/requests/{request['request_id']}/cancel"
    body = {"expected_version": request["version"]}

    assert client.post(url, json=body, headers=headers(e["outsider"])).status_code == 403  # không phải requester
    e["set_policy"](drop=[(owner, "request.cancel")])
    denied = client.post(url, json=body, headers=headers(owner))
    assert denied.status_code == 403, denied.text
    assert request_status(engine, request["request_id"]) == "queued"
    (row,) = audit(engine, e["org"], "authorization:request.cancel", actor=owner)
    assert (row["decision"], row["reason_code"], row["resource_id"]) == ("deny", "viewer_denied", owner)

    e["set_policy"]()
    cancelled = client.post(url, json=body, headers=headers(owner))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    rows = audit(engine, e["org"], "authorization:request.cancel", actor=owner)
    assert [r["decision"] for r in rows] == ["deny", "allow"] and rows[-1]["payload_digest"]


def test_notifications_require_read_and_mark_read_grants(env):
    e = env
    client, engine, org, owner = e["client"], e["engine"], e["org"], e["owner"]
    # Thông báo thông tin: không tự đóng khi đọc danh sách (Spec 096), nên kiểm được "chưa đánh dấu" sau khi bị từ chối.
    mine, theirs = notify(engine, org, owner, "agent.message"), notify(engine, org, e["outsider"], "agent.message")

    listed = client.get("/api/v1/notifications", headers=headers(owner, False))
    assert listed.status_code == 200 and [n["notification_id"] for n in listed.json()["items"]] == [mine]
    assert audit(engine, org, "authorization:notification.read", actor=owner)[-1]["decision"] == "allow"
    # Notification của người khác: không lộ sự tồn tại.
    assert client.post(f"/api/v1/notifications/{theirs}/read", headers=headers(owner)).status_code == 404

    e["set_policy"](drop=[(owner, "notification.read"), (owner, "notification.mark_read")])
    assert client.get("/api/v1/notifications", headers=headers(owner, False)).status_code == 403
    assert client.post(f"/api/v1/notifications/{mine}/read", headers=headers(owner)).status_code == 403
    with engine.connect() as conn:
        assert conn.execute(select(notifications.c.read_at).where(
            notifications.c.notification_id == mine)).scalar_one() is None
    assert audit(engine, org, "authorization:notification.mark_read", actor=owner)[-1]["decision"] == "deny"

    e["set_policy"]()
    marked = client.post(f"/api/v1/notifications/{mine}/read", headers=headers(owner))
    assert marked.status_code == 200 and marked.json()["read_at"]
    last = audit(engine, org, "authorization:notification.mark_read", actor=owner)[-1]
    assert last["decision"] == "allow" and last["payload_digest"]


def test_routine_and_worker_decisions_go_through_audited_path(env):
    e = env
    engine, org, owner, platform = e["engine"], e["org"], e["owner"], e["platform"]
    service = RoutineServices(platform, clock=lambda: datetime(2026, 9, 20, 1, 0, tzinfo=UTC))
    routine = service.create(owner, CreateRoutineCommand(agent_id=e["agent"], task_content="Kiểm tra (tổng hợp)",
                                                         schedule="09:00", timezone="Asia/Ho_Chi_Minh", enabled=True), "c")
    for event in ("routine.configure", "agent.execute", "conversation.read", "conversation.write"):
        assert audit(engine, org, f"authorization:{event}", actor=owner), event

    reached_agents = []

    def reached(_org, agent):
        reached_agents.append(agent)
        raise ReachedModel
    worker = Worker(engine, services=platform, policies=e["policies"], coordinator_for_agent=reached, org_id=org)

    # Worker từ chối (quyền bị thu hồi sau khi xếp hàng): decision deny vẫn được audit.
    service.trigger(owner, routine.routine_id, "t1")
    before = len(audit(engine, org, "authorization:agent.execute"))
    e["set_policy"](drop=[(owner, "agent.execute")])
    assert worker.poll_once().status == "denied"
    after = audit(engine, org, "authorization:agent.execute")
    assert len(after) == before + 1 and (after[-1]["decision"], after[-1]["reason_code"]) == ("deny", "viewer_denied")

    # Worker cho chạy: agent.execute + routine.trigger + conversation.write của creator được audit.
    e["set_policy"]()
    service.trigger(owner, routine.routine_id, "t2")
    counts = {event: len(audit(engine, org, f"authorization:{event}"))
              for event in ("agent.execute", "routine.trigger", "conversation.write")}
    # Lỗi của lượt không lan ra ngoài worker (B5): request được xếp lại để thử lượt sau.
    assert worker.poll_once().status == "requeued"
    assert reached_agents == [e["agent"]]
    for event, count in counts.items():
        rows = audit(engine, org, f"authorization:{event}")
        assert len(rows) == count + 1 and rows[-1]["decision"] == "allow", event

    # Scheduler: occurrence đến hạn kiểm quyền creator qua cùng đường có audit.
    count = len(audit(engine, org, "authorization:routine.trigger"))
    receipts = service.tick(routine.next_scheduled_at, org_id=org)
    assert len(receipts) == 1
    assert len(audit(engine, org, "authorization:routine.trigger")) == count + 1


def test_approval_rule_is_honoured_where_no_approval_flow_exists(env):
    e = env
    client, engine, org, owner = e["client"], e["engine"], e["org"], e["owner"]
    request = queued_request(e)

    e["set_policy"](approval=["request.cancel", "notification.read", "agent.execute"])
    cancel = client.post(f"/api/v1/requests/{request['request_id']}/cancel",
                         json={"expected_version": request["version"]}, headers=headers(owner))
    assert (cancel.status_code, cancel.json()["code"]) == (403, "approval_required")
    assert request_status(engine, request["request_id"]) == "queued"
    row = audit(engine, org, "authorization:request.cancel", actor=owner)[-1]
    # Policy cho phép nhưng cần duyệt: audit ghi allow kèm lý do, action không được thực hiện.
    assert (row["decision"], row["reason_code"]) == ("allow", "approval_required")

    listed = client.get("/api/v1/notifications", headers=headers(owner, False))
    assert (listed.status_code, listed.json()["code"]) == (403, "approval_required")
    created = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]}, headers=headers(owner))
    assert (created.status_code, created.json()["code"]) == (403, "approval_required")

    def forbidden_model(_org, _agent):
        raise AssertionError("Worker không được chạy agent khi agent.execute cần duyệt")
    worker = Worker(engine, services=e["platform"], policies=e["policies"], coordinator_for_agent=forbidden_model,
                    org_id=org)
    processed = worker.poll_once()
    assert (processed.request_id, processed.status, processed.run_id) == (request["request_id"], "denied", None)
