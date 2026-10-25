"""Spec 168 trên PostgreSQL thật: thông báo "agent đã trả lời / đang hỏi bạn", agent tắt thông báo, hiện diện, thiết bị web
push, và bộ điều phối gửi push/email khi người nhận không xem kịp.

Dịch vụ push là opener giả: nhận request đã mã hóa, test giải mã bằng khóa của "thiết bị" để kiểm đúng nội dung. Policy viết
tay (owner rule S2), org/ID riêng; bộ điều phối của test chỉ xét org của test (database test dùng chung giữa các test).
Dữ liệu tổng hợp.
"""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from harness.coordination.orchestrator import RunRecord
from notify import push
from notify.dispatcher import NotificationDispatcher, open_path
from persistence.harness_stores import PgRunStore
from persistence.notifications import next_notification_sequence
from persistence.schema import (
    audit_events, conversation_reads, conversations, email_outbox, execution_scopes, google_identities,
    notification_deliveries, notifications, principal_presence, principals, push_subscriptions, user_preferences,
)
from runtime_config import WebPushSettings
from task_services.platform import PlatformServices

OWNER_ACTIONS = [("notification.read", "notification"), ("notification.mark_read", "notification"),
                 ("preference.read", "preference"), ("preference.write", "preference")]
PUSH_HOST = "push.example.test"


@pytest.fixture
def env(engine, tmp_path, monkeypatch):
    org, owner, other, agent, quiet = [f"{kind}-{uuid4().hex[:12]}"
                                       for kind in ("org-push", "user", "user", "agent", "agent")]
    grants = [dict(grant_id=f"owner:{user}:{action}", principal_type="user", principal_id=user,
                   action=action, resource_type=resource_type, resource_id=user)
              for user in (owner, other) for action, resource_type in OWNER_ACTIONS]
    (tmp_path / f"{org}.json").write_text(json.dumps({"org_id": org, "grants": grants, "approval_rules": []}),
                                          encoding="utf-8")
    policies = FilePolicyRepository(tmp_path)
    platform = PlatformServices(engine, policies=policies)
    for principal, kind, name in [(owner, "user", "Chủ (tổng hợp)"), (other, "user", "Khác (tổng hợp)"),
                                  (agent, "agent", "Trợ lý kho"), (quiet, "agent", "Agent ồn")]:
        platform.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=name)
    scope = f"scope-{uuid4().hex[:12]}"
    conversation = f"cnv-{uuid4().hex[:12]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=org, initiator_user_id=owner))
        conn.execute(insert(conversations).values(conversation_id=conversation, org_id=org, created_by=owner,
                                                  target_agent_id=agent))
        conn.execute(insert(google_identities).values(org_id=org, principal_id=owner,
                                                      email=f"{owner}@example.test", updated_by="test"))
    public, private = push.generate_vapid_keys()
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_VAPID_PUBLIC_KEY", public)
    monkeypatch.setenv("CAI_VAPID_PRIVATE_KEY", private)
    monkeypatch.setenv("CAI_VAPID_SUBJECT", "mailto:ops@example.test")
    monkeypatch.setenv("CAI_PUSH_ALLOWED_HOSTS", PUSH_HOST)
    app = create_app()
    app.state.services = platform
    settings = WebPushSettings(public_key=public, private_key=private, subject="mailto:ops@example.test",
                               allowed_hosts=(PUSH_HOST,))
    with TestClient(app) as client:
        yield dict(org=org, owner=owner, other=other, agent=agent, quiet=quiet, scope=scope,
                   conversation=conversation, client=client, engine=engine, platform=platform, settings=settings)


def headers(user, key=True):
    return {"X-Dev-User": user, **({"Idempotency-Key": uuid4().hex} if key else {})}


class OrgDispatcher(NotificationDispatcher):
    """Chỉ xét org của test: database test giữ thông báo của các test khác."""

    def __init__(self, *args, org: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.org = org

    def _due(self, channel):
        return (*super()._due(channel), notifications.c.org_id == self.org)


class FakePushService:
    """Opener giả: ghi request, trả status theo endpoint (mặc định 201)."""

    def __init__(self):
        self.requests = []
        self.answers: dict[str, object] = {}

    def __call__(self, request, timeout):
        self.requests.append(request)
        answer = self.answers.get(request.full_url, 201)
        if isinstance(answer, BaseException):
            raise answer

        class Response:
            status = answer

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False
        return Response()


def dispatcher(e, service, *, push_delay=180, email_delay=900, with_push=True):
    return OrgDispatcher(e["engine"], push=e["settings"] if with_push else None, base_url="https://cai.example.test",
                         push_delay=push_delay, email_delay=email_delay, opener=service, org=e["org"])


def device():
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return key, push.b64url_encode(point), push.b64url_encode(uuid4().bytes)


def subscribe(e, user=None, *, label="Laptop (tổng hợp)"):
    key, p256dh, auth = device()
    endpoint = f"https://{PUSH_HOST}/send/{uuid4().hex}"
    response = e["client"].post("/api/v1/push/subscriptions", headers=headers(user or e["owner"]),
                                json={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}, "label": label})
    assert response.status_code == 201, response.text
    return dict(key=key, auth=auth, endpoint=endpoint, subscription_id=response.json()["subscription_id"])


def decrypt(request, dev):
    return json.loads(http_ece.decrypt(request.data, private_key=dev["key"], auth_secret=push.b64url_decode(dev["auth"]),
                                       version="aes128gcm"))


def set_prefs(e, user=None, *, locale=None, **prefs):
    with e["engine"].begin() as conn:
        conn.execute(pg_insert(user_preferences).values(
            org_id=e["org"], principal_id=user or e["owner"], approval_mode="auto", locale=locale,
            notification_preferences=prefs,
        ).on_conflict_do_update(index_elements=["org_id", "principal_id"],
                                set_={"locale": locale, "notification_preferences": prefs}))


BROWSER_ON = {"channels": {"browser": True}}


def notify(e, kind, *, agent=None, recipient=None, age=timedelta(0), target=None):
    notification_id = f"ntf_{uuid4().hex}"
    recipient = recipient or e["owner"]
    with e["engine"].begin() as conn:
        conn.execute(insert(notifications).values(
            notification_id=notification_id, org_id=e["org"], recipient_id=recipient,
            sequence=next_notification_sequence(conn, e["org"], recipient), kind=kind,
            target_ref=target or f"prp-{uuid4().hex[:8]}", summary=f"{kind} (tổng hợp)", source_agent_id=agent,
            created_at=func.now() - age))
    return notification_id


def deliveries(e, notification_id):
    with e["engine"].connect() as conn:
        rows = conn.execute(select(notification_deliveries).where(
            notification_deliveries.c.org_id == e["org"],
            notification_deliveries.c.notification_id == notification_id)).all()
    return {row.channel: (row.status, row.reason) for row in rows}


def root_run(e, *, parent=None):
    store = PgRunStore(e["engine"])
    run = store.create(RunRecord(run_id=f"run_{uuid4().hex}", org_id=e["org"], initiator_id=e["owner"],
                                 agent_id=e["agent"], objective="Việc (tổng hợp)", scope_ref=e["scope"],
                                 conversation_id=e["conversation"], parent_run_id=parent))
    store.update(run.run_id, status="running")
    return store, run.run_id


def question(e, *, age=timedelta(0)):
    """Câu hỏi thật của run gốc cho requester → `request.question` (tự đóng khi run hết chờ)."""
    store, run_id = root_run(e)
    wait = f"{run_id}:input:1"
    store.update(run_id, status="waiting_human", wait_reason="input", wait_id=wait, wait_revision=1,
                 output={"question": "Lấy kho nào (tổng hợp)?"})
    notification_id = f"ntf:question:{run_id}:{wait}:1"
    if age:
        age_notification(e, notification_id, age)
    return notification_id


def age_notification(e, notification_id, age):
    with e["engine"].begin() as conn:
        conn.execute(update(notifications).where(notifications.c.org_id == e["org"],
                                                 notifications.c.notification_id == notification_id)
                     .values(created_at=func.now() - age))


def owner_notifications(e, kind):
    with e["engine"].connect() as conn:
        return conn.execute(select(notifications).where(
            notifications.c.org_id == e["org"], notifications.c.kind == kind).order_by(notifications.c.sequence)).all()


def unread_ids(e):
    response = e["client"].get("/api/v1/notifications", params={"unread": "true"}, headers=headers(e["owner"], False))
    assert response.status_code == 200, response.text
    return {item["notification_id"] for item in response.json()["items"]}


# --- §1 thông báo "agent đã trả lời / đang hỏi bạn" ---


def test_root_answer_notifies_requester_once_and_closes_when_conversation_is_seen(env):
    e = env
    store, run_id = root_run(e)
    output = {"summary": "## Tồn kho\n\n**Kho A** còn [12 thùng](cai:ticket/t1) — xem `báo cáo`.\n" + "chi tiết " * 40}
    store.update(run_id, status="succeeded", output=output)
    store.update(run_id, status="succeeded", output=output)  # replay không ghi trùng
    (note,) = owner_notifications(e, "request.finished")
    assert note.notification_id == f"ntf:finished:{run_id}" and note.recipient_id == e["owner"]
    assert note.target_ref == e["conversation"] and note.source_agent_id == e["agent"]
    assert note.summary.startswith("Trợ lý kho: Tồn kho Kho A còn 12 thùng — xem báo cáo. chi tiết")
    assert note.summary.endswith("…") and len(note.summary) <= len("Trợ lý kho: ") + 160
    assert note.notification_id in unread_ids(e)

    # Đã mở hội thoại sau khi agent trả lời → thông báo tự đóng (Spec 096).
    with e["engine"].begin() as conn:
        conn.execute(insert(conversation_reads).values(org_id=e["org"], conversation_id=e["conversation"],
                                                       principal_id=e["owner"], last_read_sequence=99))
    assert note.notification_id not in unread_ids(e)


def test_question_to_requester_notifies_and_closes_when_answered(env):
    e = env
    store, run_id = root_run(e)
    wait = f"{run_id}:input:1"
    store.update(run_id, status="waiting_human", wait_reason="input", wait_id=wait, wait_revision=1,
                 output={"question": "Lấy kho nào (tổng hợp)?"})
    (note,) = owner_notifications(e, "request.question")
    assert note.notification_id == f"ntf:question:{run_id}:{wait}:1"
    assert note.summary == "Trợ lý kho hỏi bạn: Lấy kho nào (tổng hợp)?"
    assert note.notification_id in unread_ids(e)
    store.update(run_id, status="running", wait_reason=None, wait_id=None, wait_revision=None)
    assert note.notification_id not in unread_ids(e)


def test_child_runs_and_questions_for_someone_else_do_not_notify_the_requester(env):
    e = env
    _, parent = root_run(e)
    child_store, child = root_run(e, parent=parent)
    child_store.update(child, status="succeeded", output={"summary": "Kết quả con (tổng hợp)"})
    store, asked = root_run(e)
    store.update(asked, status="waiting_human", wait_reason="input", wait_id=f"{asked}:member:1", wait_revision=1,
                 output={"question": "Đã kiểm chưa (tổng hợp)?"}, wait_addressee=e["other"])
    assert owner_notifications(e, "request.finished") == [] and owner_notifications(e, "request.question") == []


# --- §4 thiết bị push, §6 agent tắt thông báo, §2 hiện diện (API) ---


def test_push_devices_are_own_audited_and_never_return_keys(env):
    e = env
    dev = subscribe(e)
    listed = e["client"].get("/api/v1/push/subscriptions", headers=headers(e["owner"], False)).json()["items"]
    assert [item["subscription_id"] for item in listed] == [dev["subscription_id"]]
    assert set(listed[0]) == {"subscription_id", "label", "created_at", "last_sent_at", "last_error"}
    assert e["client"].get("/api/v1/push/subscriptions", headers=headers(e["other"], False)).json()["items"] == []
    config = e["client"].get("/api/v1/push/config", headers=headers(e["owner"], False)).json()
    assert config == {"enabled": True, "public_key": e["settings"].public_key}

    # Đăng ký lại cùng endpoint (trình duyệt làm mới khóa) = cùng thiết bị.
    again = e["client"].post("/api/v1/push/subscriptions", headers=headers(e["owner"]), json={
        "endpoint": dev["endpoint"], "keys": {"p256dh": device()[1], "auth": dev["auth"]}, "label": "Mới"})
    assert again.status_code == 201 and again.json()["subscription_id"] == dev["subscription_id"]

    for endpoint, code in [("https://evil.example.test/x", 422), (f"http://{PUSH_HOST}/x", 422)]:
        response = e["client"].post("/api/v1/push/subscriptions", headers=headers(e["owner"]), json={
            "endpoint": endpoint, "keys": {"p256dh": device()[1], "auth": dev["auth"]}})
        assert response.status_code == code and response.json()["code"] == "push_endpoint_invalid"
        assert endpoint not in response.text
    bad_keys = e["client"].post("/api/v1/push/subscriptions", headers=headers(e["owner"]), json={
        "endpoint": f"https://{PUSH_HOST}/send/k", "keys": {"p256dh": "AAAA", "auth": dev["auth"]}})
    assert bad_keys.status_code == 422

    # Người khác không xóa được thiết bị của mình (404 như không có).
    path = f"/api/v1/push/subscriptions/{dev['subscription_id']}"
    assert e["client"].delete(path, headers=headers(e["other"])).status_code == 404
    assert e["client"].delete(path, headers=headers(e["owner"])).status_code == 204
    assert e["client"].delete(path, headers=headers(e["owner"])).status_code == 404
    with e["engine"].connect() as conn:
        events = conn.execute(select(audit_events.c.event, audit_events.c.resource_id).where(
            audit_events.c.org_id == e["org"], audit_events.c.event.like("push.%"))).all()
    assert sorted(event for event, _ in events) == ["push.subscribed", "push.subscribed", "push.unsubscribed"]
    assert all(dev["endpoint"] not in str(row) for row in events)


def test_push_is_refused_when_the_deployment_has_no_vapid_keys(env, monkeypatch):
    e = env
    monkeypatch.delenv("CAI_VAPID_PUBLIC_KEY")
    monkeypatch.delenv("CAI_VAPID_PRIVATE_KEY")
    assert e["client"].get("/api/v1/push/config", headers=headers(e["owner"], False)).json() == {
        "enabled": False, "public_key": None}
    _, p256dh, auth = device()
    response = e["client"].post("/api/v1/push/subscriptions", headers=headers(e["owner"]), json={
        "endpoint": f"https://{PUSH_HOST}/send/x", "keys": {"p256dh": p256dh, "auth": auth}})
    assert response.status_code == 409 and response.json()["code"] == "push_disabled"


def test_device_limit_replaces_the_oldest_device(env):
    e = env
    devices = [subscribe(e, label=f"Máy {index}") for index in range(11)]
    listed = e["client"].get("/api/v1/push/subscriptions", headers=headers(e["owner"], False)).json()["items"]
    assert len(listed) == 10 and devices[0]["subscription_id"] not in {item["subscription_id"] for item in listed}


def test_muted_agents_round_trip_and_validate(env):
    e = env
    path = "/api/v1/muted-agents"
    assert e["client"].get(path, headers=headers(e["owner"], False)).json() == {"agent_ids": [], "max_muted": 200}
    saved = e["client"].put(path, headers=headers(e["owner"]), json={"agent_ids": [e["quiet"], e["agent"]]})
    assert saved.status_code == 200 and sorted(saved.json()["agent_ids"]) == sorted([e["quiet"], e["agent"]])
    assert e["client"].put(path, headers=headers(e["owner"]), json={"agent_ids": [e["agent"]]}).json()[
        "agent_ids"] == [e["agent"]]
    assert e["client"].get(path, headers=headers(e["other"], False)).json()["agent_ids"] == []
    duplicate = e["client"].put(path, headers=headers(e["owner"]), json={"agent_ids": [e["agent"], e["agent"]]})
    assert duplicate.status_code == 422


def test_presence_is_per_device_and_cleared_when_hidden(env):
    e = env

    def present():
        with e["engine"].connect() as conn:
            return {row.device_id for row in conn.execute(select(principal_presence.c.device_id).where(
                principal_presence.c.org_id == e["org"], principal_presence.c.principal_id == e["owner"]))}

    for device_id in ("laptop-0001", "phone-00001"):
        response = e["client"].put("/api/v1/presence", headers=headers(e["owner"]),
                                   json={"device_id": device_id, "active": True})
        assert response.status_code == 204, response.text
    assert present() == {"laptop-0001", "phone-00001"}
    e["client"].put("/api/v1/presence", headers=headers(e["owner"]), json={"device_id": "laptop-0001", "active": False})
    assert present() == {"phone-00001"}
    assert e["client"].put("/api/v1/presence", headers=headers(e["owner"]),
                           json={"device_id": "../bad", "active": True}).status_code == 422


# --- §3 bộ điều phối ---


def test_push_goes_at_once_when_away_and_carries_the_open_link(env):
    e = env
    set_prefs(e, locale="en", **BROWSER_ON)
    dev = subscribe(e)
    service = FakePushService()
    note = question(e)
    assert dispatcher(e, service).run_once() == 1
    (request,) = service.requests
    assert request.full_url == dev["endpoint"]
    assert request.get_header("Urgency") == "high"
    assert decrypt(request, dev) == {"title": "An agent has a question for you",
                                     "body": "Trợ lý kho hỏi bạn: Lấy kho nào (tổng hợp)?", "url": open_path(note),
                                     "tag": note}
    assert deliveries(e, note) == {"push": ("sent", None)}
    # Đã có kết quả: lượt sau không gửi lại.
    assert dispatcher(e, service).run_once() == 0 and len(service.requests) == 1
    with e["engine"].connect() as conn:
        assert conn.execute(select(push_subscriptions.c.last_sent_at).where(
            push_subscriptions.c.subscription_id == dev["subscription_id"])).scalar_one() is not None


def test_push_waits_while_the_person_is_using_cai_elsewhere(env):
    e = env
    set_prefs(e, **BROWSER_ON)
    dev = subscribe(e)
    e["client"].put("/api/v1/presence", headers=headers(e["owner"]), json={"device_id": "laptop-0001", "active": True})
    service = FakePushService()
    fresh = notify(e, "task.result", agent=e["agent"])
    assert dispatcher(e, service).run_once() == 0
    # Hết thời gian chờ mà vẫn chưa đọc → gửi; tiêu đề theo ngôn ngữ mặc định (vi), mức khẩn thường.
    age_notification(e, fresh, timedelta(seconds=200))
    assert dispatcher(e, service).run_once() == 1
    assert decrypt(service.requests[0], dev)["title"] == "Kết quả việc đã giao"
    assert service.requests[0].get_header("Urgency") == "normal"

    # Đã đọc trước khi tới hạn → không đi đâu cả.
    read = notify(e, "task.result", agent=e["agent"], age=timedelta(seconds=200))
    e["client"].post(f"/api/v1/notifications/{read}/read", headers=headers(e["owner"]))
    assert dispatcher(e, service).run_once() == 0 and deliveries(e, read) == {}


def test_push_skips_by_preference_mute_device_and_status(env):
    e = env
    service = FakePushService()
    # Kênh trình duyệt mặc định tắt.
    off = notify(e, "agent.message", agent=e["agent"])
    dispatcher(e, service).run_once()
    assert deliveries(e, off) == {"push": ("skipped", "preference")}

    set_prefs(e, **BROWSER_ON)
    nodevice = notify(e, "agent.message", agent=e["agent"])
    dispatcher(e, service).run_once()
    assert deliveries(e, nodevice) == {"push": ("skipped", "no_device")}

    subscribe(e)
    e["client"].put("/api/v1/muted-agents", headers=headers(e["owner"]), json={"agent_ids": [e["quiet"]]})
    muted, platform_note = notify(e, "agent.message", agent=e["quiet"]), notify(e, "org.usage.warning")
    dispatcher(e, service).run_once()
    assert deliveries(e, muted) == {"push": ("skipped", "agent_muted")}
    assert deliveries(e, platform_note) == {"push": ("sent", None)}  # không có agent nguồn: không tắt được theo agent

    template = notify(e, "template_change.requested")
    with e["engine"].begin() as conn:
        conn.execute(update(principals).where(principals.c.org_id == e["org"], principals.c.principal_id == e["owner"])
                     .values(status="disabled"))
    locked = notify(e, "agent.message", agent=e["agent"])
    dispatcher(e, service).run_once()
    assert deliveries(e, template) == {} and deliveries(e, locked) == {"push": ("skipped", "inactive")}


def test_gone_device_is_removed_and_failure_is_recorded(env):
    e = env
    import urllib.error

    set_prefs(e, **BROWSER_ON)
    gone, alive = subscribe(e), subscribe(e)
    service = FakePushService()
    service.answers[gone["endpoint"]] = urllib.error.HTTPError(gone["endpoint"], 410, "Gone", {}, None)
    note = notify(e, "agent.message", agent=e["agent"])
    dispatcher(e, service).run_once()
    assert deliveries(e, note) == {"push": ("sent", None)}
    listed = e["client"].get("/api/v1/push/subscriptions", headers=headers(e["owner"], False)).json()["items"]
    assert [item["subscription_id"] for item in listed] == [alive["subscription_id"]]

    service.answers[alive["endpoint"]] = urllib.error.URLError("down")
    failed = notify(e, "agent.message", agent=e["agent"])
    dispatcher(e, service).run_once()
    assert deliveries(e, failed) == {"push": ("failed", "unreachable")}
    listed = e["client"].get("/api/v1/push/subscriptions", headers=headers(e["owner"], False)).json()["items"]
    assert listed[0]["last_error"] == "unreachable"


def test_email_goes_once_after_the_delay_with_links_and_dedupe(env):
    e = env
    service = FakePushService()
    fresh = notify(e, "ticket.updated")
    assert dispatcher(e, service).run_once() == 1  # push: kênh trình duyệt tắt → skipped; email chưa tới hạn
    assert "email" not in deliveries(e, fresh)
    due = question(e, age=timedelta(seconds=901))
    results = notify(e, "routine.alert", agent=e["agent"], age=timedelta(seconds=901))  # nhóm routine: email tắt
    old = notify(e, "ticket.updated", age=timedelta(hours=7))  # quá cửa sổ 6 giờ
    nomail = notify(e, "ticket.updated", recipient=e["other"], age=timedelta(seconds=901))
    dispatcher(e, service).run_once()
    dispatcher(e, service).run_once()
    assert deliveries(e, due)["email"] == ("sent", None)
    assert deliveries(e, results)["email"] == ("skipped", "preference")
    assert deliveries(e, old) == {} and deliveries(e, nomail)["email"] == ("skipped", "no_email")
    with e["engine"].connect() as conn:
        mails = conn.execute(select(email_outbox).where(email_outbox.c.org_id == e["org"])).all()
    assert len(mails) == 1
    mail = mails[0]
    assert mail.to_address == f"{e['owner']}@example.test" and mail.subject == "Agent đang hỏi bạn"
    assert "Trợ lý kho hỏi bạn: Lấy kho nào (tổng hợp)?" in mail.body_text
    assert f"https://cai.example.test{open_path(due)}" in mail.body_text
    assert "https://cai.example.test/settings/notifications" in mail.body_text


def test_resolved_notifications_are_closed_before_sending(env):
    e = env
    set_prefs(e, **BROWSER_ON)
    subscribe(e)
    store, run_id = root_run(e)
    store.update(run_id, status="succeeded", output={"summary": "Xong (tổng hợp)"})
    with e["engine"].begin() as conn:
        conn.execute(insert(conversation_reads).values(org_id=e["org"], conversation_id=e["conversation"],
                                                       principal_id=e["owner"], last_read_sequence=99,
                                                       read_at=datetime.now(UTC) + timedelta(seconds=1)))
    service = FakePushService()
    assert dispatcher(e, service).run_once() == 0 and service.requests == []
    assert deliveries(e, f"ntf:finished:{run_id}") == {}


def test_without_vapid_only_email_runs_and_purge_drops_old_rows(env):
    e = env
    set_prefs(e, **BROWSER_ON)
    note = notify(e, "ticket.updated", age=timedelta(seconds=901))
    dispatcher(e, FakePushService(), with_push=False).run_once()
    assert deliveries(e, note) == {"email": ("sent", None)}
    with e["engine"].begin() as conn:
        conn.execute(update(notification_deliveries).where(notification_deliveries.c.notification_id == note)
                     .values(created_at=func.now() - timedelta(days=31)))
        conn.execute(insert(principal_presence).values(org_id=e["org"], principal_id=e["owner"], device_id="old-device",
                                                       seen_at=func.now() - timedelta(days=2)))
    assert dispatcher(e, FakePushService()).purge_once() >= 2
    assert deliveries(e, note) == {}
