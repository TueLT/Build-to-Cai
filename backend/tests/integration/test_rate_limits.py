"""Giới hạn tần suất (Spec 112 §7) trên PostgreSQL + HTTP thật, Google giả.

- Bộ đếm bền `rate_limit_windows` dùng chung giữa hai engine (hai instance API), ghi được khi chưa có phạm vi tenant
  (route công khai), dòng cũ bị xóa.
- Giới hạn request theo tenant (B7): đếm org gốc + các space, không đếm tenant khác, gửi lại cùng key vẫn trả kết quả cũ,
  `Retry-After` theo request cũ nhất, hai lần gửi đồng thời không cùng lấy suất cuối; HTTP 429, routine bị bỏ qua có audit.
- Bắt đầu đăng nhập Google và tạo org theo IP rút gọn; mutation theo người trong process.

Mặc định test integration tắt các giới hạn (`conftest.py`); từng test tự bật bằng monkeypatch. Org, IP và khóa dùng tiền tố
riêng của file này.
"""

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, insert, select, text, update

from api.request_guard import WriteLimiter
from persistence.queue import TurnQueue
from persistence.rate_limits import FixedWindow, RateLimited, purge_windows, reserve_org_requests
from persistence.schema import audit_events, orgs, rate_limit_windows, routine_occurrences, turn_requests
from persistence.tenancy import in_current_scope, no_scope
from tests.db_support import app_role_engine
from test_google_sign_in import START, signin  # noqa: F401 (fixture)
from test_routines import routine_env  # noqa: F401 (fixture)
from test_self_signup import CREATE, SIGNUP, signup, ticket, unique, with_ticket  # noqa: F401 (fixture)

pytestmark = pytest.mark.goal("B7")  # Spec 112 §7: giới hạn tần suất và giới hạn theo tenant


def _ip() -> str:
    """Một mạng /24 riêng cho mỗi test (bucket không trùng giữa các test)."""
    tag = uuid.uuid4().int
    return f"10.{tag % 250}.{(tag >> 8) % 250}.7"


def _org(engine, org_id, parent=None):
    with engine.begin() as conn:
        conn.execute(insert(orgs).values(org_id=org_id, parent_org_id=parent, name=org_id, created_by="test"))
    return org_id


def _post(queue, org, conversation, key=None, agents=("agent-1",)):
    key = key or uuid.uuid4().hex
    return queue.enqueue(org_id=org, conversation_id=conversation, requester_id="user-ops", idempotency_key=key,
                         payload_digest=f"digest-{key}", text_body="việc", target_agent_ids=list(agents),
                         correlation_id=f"corr-{key}")


@pytest.fixture
def tenants(engine, monkeypatch):
    monkeypatch.setenv("CAI_ORG_REQUESTS_PER_HOUR", "3")
    tag = uuid.uuid4().hex[:8]
    root = _org(engine, f"org-rl-{tag}")
    space = _org(engine, f"org-rl-{tag}-space", parent=root)
    other = _org(engine, f"org-rl-{tag}-other")
    queue = TurnQueue(engine, max_active=1)
    conv = {org: queue.create_conversation(org_id=org, created_by="user-ops", target_agent_id="agent-1")
            for org in (root, space, other)}
    return queue, root, space, other, conv


def test_fixed_window_counts_across_two_app_instances(engine, database_url):
    first, second = app_role_engine(database_url), app_role_engine(database_url)
    window, key, now = FixedWindow("rl-test-shared", 600), uuid.uuid4().hex, datetime.now(UTC)
    try:
        # Route công khai chưa có phạm vi tenant: bảng không thuộc RLS nên vẫn đếm được.
        with no_scope():
            counts = []
            for engine in (first, second, first, second):
                with engine.begin() as conn:
                    counts.append(window.hit(conn, key, now))
            assert counts == [1, 2, 3, 4]
            with second.begin() as conn:
                window.consume(conn, key, now, limit=5, code="rate_limited")
            with pytest.raises(RateLimited) as limited, first.begin() as conn:
                window.consume(conn, key, now, limit=5, code="rate_limited")
            assert limited.value.code == "rate_limited" and 1 <= limited.value.retry_after <= 600
            # Lần bị chặn rollback cùng transaction: không đếm, mốc vẫn là 5.
            with first.connect() as conn:
                assert window.hits(conn, key, now) == 5
            # Cửa sổ sau đếm lại từ đầu; bucket không chứa khóa thô.
            with first.begin() as conn:
                assert window.hit(conn, key, now + timedelta(seconds=600)) == 1
                buckets = conn.execute(select(rate_limit_windows.c.bucket)).scalars().all()
            assert key not in " ".join(buckets) and window.bucket(key) in buckets
    finally:
        first.dispose()
        second.dispose()


def test_day_window_starts_at_vietnam_midnight():
    day = FixedWindow("rl-test-day", 86400, offset=7 * 3600)
    now = datetime(2026, 10, 21, 16, 59, 30, tzinfo=UTC)  # 23:59:30 giờ Việt Nam
    assert day.start(now) == datetime(2026, 10, 20, 17, 0, tzinfo=UTC)
    assert day.retry_after(now) == 30


def test_purge_removes_windows_older_than_two_days(engine):
    window, key, now = FixedWindow("rl-test-purge", 3600), uuid.uuid4().hex, datetime.now(UTC)
    with engine.begin() as conn:
        window.hit(conn, key, now - timedelta(days=3))
        window.hit(conn, key, now)
        purge_windows(conn, now)
        starts = conn.execute(select(rate_limit_windows.c.window_start).where(
            rate_limit_windows.c.bucket == window.bucket(key))).scalars().all()
    assert starts == [window.start(now)]


def test_tenant_limit_counts_root_and_spaces_but_not_other_tenants(tenants, engine):
    queue, root, space, other, conv = tenants
    first = _post(queue, root, conv[root], key="first")
    _post(queue, root, conv[root])
    _post(queue, space, conv[space])
    with pytest.raises(RateLimited) as limited:
        _post(queue, space, conv[space])
    assert limited.value.code == "org_request_limit_reached"
    assert 3590 <= limited.value.retry_after <= 3600
    # Tenant khác không bị ảnh hưởng; gửi lại cùng key trả đúng kết quả cũ; tin không tạo request (phòng) vẫn gửi được.
    assert _post(queue, other, conv[other]).request_id
    replay = _post(queue, root, conv[root], key="first")
    assert replay.replayed and replay.request_id == first.request_id
    assert _post(queue, root, conv[root], agents=()).request_id is None
    # Request cũ nhất gần ra khỏi cửa sổ → Retry-After ngắn; ra hẳn → gửi được.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == first.request_id).values(
            created_at=func.now() - text("interval '59 minutes 50 seconds'")))
    with pytest.raises(RateLimited) as soon:
        _post(queue, root, conv[root])
    assert soon.value.retry_after <= 11
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == first.request_id).values(
            created_at=func.now() - text("interval '61 minutes'")))
    assert _post(queue, root, conv[root]).request_id


def test_message_for_more_agents_than_remaining_slots_is_refused_whole(tenants, engine):
    queue, root, _space, _other, conv = tenants
    _post(queue, root, conv[root])
    with pytest.raises(RateLimited):
        _post(queue, root, conv[root], agents=("agent-1", "agent-2", "agent-3"))
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(turn_requests).where(
            turn_requests.c.org_id == root)).scalar_one() == 1


def test_concurrent_posts_cannot_both_take_the_last_slot(tenants, engine):
    queue, root, space, _other, conv = tenants
    _post(queue, root, conv[root])
    _post(queue, root, conv[root])
    second_conv = queue.create_conversation(org_id=space, created_by="user-ops", target_agent_id="agent-1")
    barrier, outcomes = threading.Barrier(2), []

    def attempt(org, conversation):
        barrier.wait()
        try:
            _post(queue, org, conversation)
            outcomes.append("ok")
        except RateLimited:
            outcomes.append("limited")

    threads = [threading.Thread(target=in_current_scope(attempt), args=args)
               for args in ((root, conv[root]), (space, second_conv))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["limited", "ok"]


def test_disabled_limit_takes_no_lock_and_counts_nothing(tenants, engine, monkeypatch):
    queue, root, _space, _other, conv = tenants
    monkeypatch.setenv("CAI_ORG_REQUESTS_PER_HOUR", "0")
    for _ in range(5):
        _post(queue, root, conv[root])
    with engine.begin() as conn:
        reserve_org_requests(conn, root, 100)


def test_http_message_over_tenant_limit_is_429_with_retry_after(routine_env, monkeypatch):
    e = routine_env
    monkeypatch.setenv("CAI_ORG_REQUESTS_PER_HOUR", "1")
    client, headers = e["client"], {"X-Dev-User": e["owner"]}
    conv = client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]},
                       headers=headers | {"Idempotency-Key": uuid.uuid4().hex}).json()["conversation_id"]

    def send():
        return client.post(f"/api/v1/conversations/{conv}/messages", json={"text": "việc", "target_agent_id": e["agent"]},
                           headers=headers | {"Idempotency-Key": uuid.uuid4().hex})

    assert send().status_code == 202
    refused = send()
    assert refused.status_code == 429, refused.text
    body = refused.json()
    assert body["code"] == "org_request_limit_reached" and body["retryable"] is True
    assert 3590 <= int(refused.headers["Retry-After"]) <= 3600
    # Routine bấm tay cũng tạo request: cùng giới hạn.
    routine = e["service"].create(e["owner"], e["body"], "create")
    trigger = client.post(f"/api/v1/routines/{routine.routine_id}/trigger",
                          headers=headers | {"Idempotency-Key": uuid.uuid4().hex})
    assert trigger.status_code == 429 and trigger.json()["code"] == "org_request_limit_reached"
    assert "Retry-After" in trigger.headers


def test_scheduled_routine_is_skipped_with_audit_when_tenant_is_full(routine_env, monkeypatch):
    e = routine_env
    s, owner = e["service"], e["owner"]
    monkeypatch.setenv("CAI_ORG_REQUESTS_PER_HOUR", "1")
    routine = s.create(owner, e["body"], "create")
    s.trigger(owner, routine.routine_id, "uses-the-slot")
    due = routine.next_scheduled_at
    assert s.tick(due + timedelta(seconds=10), org_id=e["org"]) == []
    with e["engine"].connect() as conn:
        scheduled = conn.execute(select(routine_occurrences).where(
            routine_occurrences.c.routine_id == routine.routine_id,
            routine_occurrences.c.trigger_kind == "scheduled")).mappings().one()
        audit = conn.execute(select(audit_events).where(
            audit_events.c.org_id == e["org"], audit_events.c.event == "routine.skipped")).mappings().one()
    assert scheduled["status"] == "skipped" and scheduled["request_id"] is None
    assert (audit["decision"], audit["reason_code"], audit["resource_id"]) == (
        "deny", "org_request_limit_reached", routine.routine_id)
    # Không chạy bù: tick sau cùng mốc không tạo gì thêm.
    assert s.tick(due + timedelta(seconds=30), org_id=e["org"]) == []


def test_signin_start_is_limited_per_network_and_redirects_to_login(signin, monkeypatch, caplog):
    client, _ = signin
    monkeypatch.setenv("CAI_SIGNIN_START_PER_10_MIN", "2")
    monkeypatch.setenv("CAI_TRUSTED_PROXY_HOPS", "1")
    ip, other = _ip(), _ip()

    def start(address):
        return client.get(START, headers={"X-Forwarded-For": address}, follow_redirects=False)

    for _ in range(2):
        assert "accounts.google.com" in start(ip).headers["location"]
    with caplog.at_level(logging.WARNING, logger="cai.security"):
        refused = start(ip)
    assert refused.status_code == 302 and refused.headers["location"] == "/login?error=rate_limited"
    assert "set-cookie" not in refused.headers and refused.headers["cache-control"] == "no-store"
    record = next(r for r in caplog.records if "security.signin_rate_limited" in r.getMessage())
    assert ip.rsplit(".", 1)[0] + ".0/24" in record.getMessage() and ip not in record.getMessage()
    assert "accounts.google.com" in start(other).headers["location"]


def test_signup_per_network_counts_successful_orgs_only(signup, engine, monkeypatch):
    client, _google, _services = signup
    monkeypatch.setenv("CAI_SIGNUP_PER_IP_PER_DAY", "1")
    monkeypatch.setenv("CAI_TRUSTED_PROXY_HOPS", "1")
    ip, other = _ip(), _ip()

    def create(token, address, name):
        return client.post(CREATE, json={"org_name": name, "display_name": "Admin thử"},
                           headers=with_ticket(token) | {"X-Forwarded-For": address})

    # Lần lỗi (Template không dùng được) không tốn suất.
    bad = client.post(CREATE, json={"org_name": "Không tạo", "display_name": "A", "template": "khong-co"},
                      headers=with_ticket(ticket(*unique("rl-bad"))) | {"X-Forwarded-For": ip})
    assert bad.status_code == 422, bad.text
    assert create(ticket(*unique("rl-one")), ip, "Mạng một").status_code == 201
    second = ticket(*unique("rl-two"))
    view = client.get(SIGNUP, headers=with_ticket(second) | {"X-Forwarded-For": ip})
    assert view.status_code == 200 and view.json()["available"] is False
    refused = create(second, ip, "Mạng một lần hai")
    assert refused.status_code == 429, refused.text
    assert refused.json()["code"] == "signup_rate_limited" and refused.json()["retryable"] is True
    assert 1 <= int(refused.headers["Retry-After"]) <= 86400
    with engine.connect() as conn:
        assert conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.event == "org.self_signup", audit_events.c.decision == "deny").order_by(
            audit_events.c.created_seq.desc())).scalars().first() == "signup_rate_limited"
    assert create(second, other, "Mạng hai").status_code == 201


def test_writes_per_principal_are_limited_in_process(routine_env, monkeypatch):
    e = routine_env
    monkeypatch.setenv("CAI_WRITES_PER_MINUTE", "2")
    client = e["client"]

    def create_conversation(user):
        return client.post("/api/v1/conversations", json={"target_agent_id": e["agent"]},
                           headers={"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex})

    assert [create_conversation(e["owner"]).status_code for _ in range(2)] == [201, 201]
    refused = create_conversation(e["owner"])
    assert refused.status_code == 429 and refused.json()["code"] == "rate_limited"
    # 2 lượt mỗi phút = một lượt mỗi 30 giây.
    assert refused.json()["retryable"] is True and 1 <= int(refused.headers["Retry-After"]) <= 30
    # Đọc không bị chặn; người khác có bucket riêng (bị từ chối vì thiếu quyền, không vì giới hạn).
    assert client.get("/api/v1/routines", headers={"X-Dev-User": e["owner"]}).status_code == 200
    assert create_conversation(e["outsider"]).status_code == 403
    assert isinstance(client.app.state.write_limiter, WriteLimiter)
