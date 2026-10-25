"""Phiên máy tính trong PostgreSQL (Spec 170 §1–§4, Spec 171 §2, §4, Spec 172 §4, §7) với backend giả trong bộ nhớ."""

import base64
import os
import secrets
import uuid

import pytest
from sqlalchemy import insert, select, text, update

from computer.backends import BackendUnavailable, ComputerBackend, Handle, ProfileSnapshot
from computer.service import ComputerError, ComputerSessions, SessionKey, mask_username
from computer.settings import ComputerSettings
from persistence.blobs import LocalBlobStore
from persistence.schema import (
    audit_events, computer_profiles, computer_saved_logins, computer_sessions, execution_scopes, principals, runs,
)


class FakeBackend(ComputerBackend):
    name = "local"
    kinds = frozenset({"browser", "desktop"})

    def __init__(self) -> None:
        self.started: list = []
        self.stopped: list[str] = []
        self.rules: list = []
        self.fail_next = False
        self.counter = 0

    def start(self, request):
        if self.fail_next:
            self.fail_next = False
            raise BackendUnavailable("backend giả lỗi")
        self.started.append(request)
        return Handle(session_id=request.session_id, backend=self.name, kind=request.kind, external_id="123",
                      endpoint="http://127.0.0.1:9", token=secrets.token_urlsafe(32))

    def stop(self, handle):
        self.stopped.append(handle.session_id)

    def alive(self, handle):
        return handle.session_id not in self.stopped

    def snapshot_profile(self, handle, *, close):
        self.counter += 1
        return ProfileSnapshot(archive=f"profile-{self.counter}".encode())

    def cdp_endpoint(self, handle):
        return "ws://127.0.0.1:9/cdp", {}

    def set_rules(self, handle, rules):
        self.rules.append((handle.session_id, rules))


@pytest.fixture
def org(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path))
    org_id = f"org-cs-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        for person in ("u-an", "u-binh", "u-admin"):
            conn.execute(insert(principals).values(org_id=org_id, principal_id=person, kind="user",
                                                   display_name=person))
    return org_id


def service(engine, tmp_path, backend=None, **overrides):
    fake = backend or FakeBackend()
    settings = ComputerSettings(**{"busy_wait_seconds": 0, "lease_seconds": 60, **overrides})
    return ComputerSessions(engine, settings=settings, blobs=LocalBlobStore(tmp_path / "blobs"),
                            backends=lambda name: fake, sleep=lambda _: None), fake


@pytest.mark.goal("G3")
def test_lease_busy_and_user_control(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    lease = svc.acquire(key, run_id="run-1")
    assert lease.started and len(fake.started) == 1 and lease.handle.token
    again = svc.acquire(key, run_id="run-1")
    assert again.session_id == lease.session_id and not again.started and again.handle.token == lease.handle.token
    with pytest.raises(ComputerError) as busy:
        svc.acquire(key, run_id="run-2", wait_seconds=0)
    assert busy.value.code == "computer_busy"
    svc.release(lease.session_id, "run-1")
    assert svc.acquire(key, run_id="run-2").session_id == lease.session_id
    # Người khác cùng agent có máy riêng.
    other = svc.acquire(SessionKey(org, "agent-a", "u-binh", "browser"), run_id="run-3")
    assert other.session_id != lease.session_id
    # Tiếp quản: run chờ rồi nhận lỗi; trả quyền → ghi chú đúng một lần.
    svc.take_control(lease.session_id, principal_id="u-an")
    with pytest.raises(ComputerError) as user:
        svc.acquire(key, run_id="run-2", wait_seconds=0)
    assert user.value.code == "computer_user_control"
    with pytest.raises(ComputerError):
        svc.take_control(lease.session_id, principal_id="u-binh")  # không phải chủ phiên
    svc.return_control(lease.session_id, principal_id="u-an")
    resumed = svc.acquire(key, run_id="run-2")
    assert any("Người dùng đã điều khiển máy tính" in note for note in resumed.notes)
    assert svc.acquire(key, run_id="run-2").notes == []
    actions = svc.list_actions(org, lease.session_id)
    assert [a["member"] for a in actions] == ["take_over", "return_control"]
    assert all(a["classification"] == "control" and a["actor"] == "user" and not a["has_screenshot"] for a in actions)


@pytest.mark.goal("G3")
def test_return_control_keeps_the_hold_only_while_a_run_waits_for_the_user(engine, org, tmp_path):
    """Tiếp quản giữ phiên; trả quyền khi không run nào chờ người thì hết "Cần bạn" (`waiting_for_user`)."""
    svc, _ = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-{run_id}", org_id=org, initiator_user_id="u-an"))
        conn.execute(insert(runs).values(run_id=run_id, org_id=org, initiator_id="u-an", agent_id="agent-a",
                                         execution_scope_ref=f"scope-{run_id}", objective="mở trang", status="running"))
    lease = svc.acquire(key, run_id=run_id)
    svc.release(lease.session_id, run_id)
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(status="succeeded"))
    # Run đã xong: tiếp quản rồi trả quyền thì không còn gì chờ người.
    assert svc.take_control(lease.session_id, principal_id="u-an").to_json()["waiting_for_user"]
    assert not svc.return_control(lease.session_id, principal_id="u-an").to_json()["waiting_for_user"]
    # Run dừng ở thẻ đăng nhập của phiên: trả quyền vẫn giữ (người còn phải bấm "Xong, tiếp tục").
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == run_id).values(status="waiting_human"))
    svc.hold(lease.session_id)
    svc.take_control(lease.session_id, principal_id="u-an")
    assert svc.return_control(lease.session_id, principal_id="u-an").to_json()["waiting_for_user"]


def test_capacity_and_start_failure(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path, max_sessions_per_org=1)
    svc.acquire(SessionKey(org, "agent-a", "u-an", "browser"), run_id="r1")
    with pytest.raises(ComputerError) as capacity:
        svc.acquire(SessionKey(org, "agent-b", "u-an", "browser"), run_id="r2")
    assert capacity.value.code == "computer_capacity"
    svc2, fake2 = service(engine, tmp_path)
    fake2.fail_next = True
    key = SessionKey(org, "agent-c", "u-binh", "desktop")
    with pytest.raises(ComputerError) as failed:
        svc2.acquire(key, run_id="r3")
    assert failed.value.code == "computer_unavailable"
    with engine.connect() as conn:
        statuses = conn.execute(select(computer_sessions.c.status).where(
            computer_sessions.c.org_id == org, computer_sessions.c.agent_id == "agent-c")).scalars().all()
    assert statuses == ["failed"]
    assert svc2.acquire(key, run_id="r3").started  # thử lại mở được


def test_profile_is_sealed_and_restored(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    first = svc.acquire(key, run_id="run-1")
    assert fake.started[0].profile_archive is None
    assert svc.end(first.session_id, reason="user", actor_id="u-an")
    assert not svc.end(first.session_id, reason="user")  # đã kết thúc
    with engine.connect() as conn:
        profile = conn.execute(select(computer_profiles).where(computer_profiles.c.org_id == org)).one()
    stored = (tmp_path / "blobs").rglob(profile.digest)
    raw = next(stored).read_bytes()
    assert b"profile-1" not in raw  # mã hoá
    second = svc.acquire(key, run_id="run-2")
    assert second.started and fake.started[-1].profile_archive == b"profile-1"
    assert fake.started[-1].profile_key == key.profile_key


def test_sweeper_ends_idle_and_old_sessions_but_keeps_held(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path, idle_seconds=60)
    idle = svc.acquire(SessionKey(org, "agent-a", "u-an", "browser"), run_id="r1")
    held = svc.acquire(SessionKey(org, "agent-b", "u-an", "browser"), run_id="r2")
    old = svc.acquire(SessionKey(org, "agent-c", "u-an", "browser"), run_id="r3")
    svc.hold(held.session_id)
    with engine.begin() as conn:
        conn.execute(update(computer_sessions).where(computer_sessions.c.session_id.in_(
            [idle.session_id, held.session_id])).values(last_active_at=text("now() - interval '10 minutes'"),
                                                        driver_lease_until=None))
        conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == old.session_id)
                     .values(expires_at=text("now() - interval '1 second'")))
    svc.sweep()
    assert svc.session(idle.session_id).end_reason == "idle"
    assert svc.session(old.session_id).end_reason == "max_age"
    assert svc.session(held.session_id).status == "ready"
    assert set(fake.stopped) == {idle.session_id, old.session_id}
    with engine.connect() as conn:
        reasons = conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.event == "computer.session_ended")).scalars().all()
    assert sorted(reasons) == ["idle:saved", "max_age:saved"]


def test_new_session_tells_the_run_its_previous_session_ended(engine, org, tmp_path):
    svc, _ = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    run_id = f"run-cs-{org}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-{run_id}", org_id=org, initiator_user_id="u-an"))
        conn.execute(insert(runs).values(run_id=run_id, org_id=org, initiator_id="u-an", agent_id="agent-a",
                                         execution_scope_ref=f"scope-{run_id}", objective="mở trang", status="running"))
    first = svc.acquire(key, run_id=run_id)
    svc.record_action(first, run_id=run_id, call_id="c1", member="navigate", args={"url": "https://a.test"},
                      classification="navigate", reason=None, decision="allowed", outcome="ok", url="https://a.test",
                      title="A", screenshot=b"\xff\xd8jpeg")
    svc.end(first.session_id, reason="idle")
    second = svc.acquire(key, run_id=run_id)
    assert second.notes and "Phiên trước đã kết thúc" in second.notes[0]
    assert svc.actions_in_run(org, run_id) == 1


def test_a_run_that_stopped_does_not_keep_the_computer_busy(engine, org, tmp_path):
    """Người nhắn tiếp ngay khi agent vừa trả lời: run mới lái được máy, không chờ lease của run cũ hết hạn."""
    svc, _ = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    first_run = f"run-a-{org}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-{first_run}", org_id=org,
                                                     initiator_user_id="u-an"))
        conn.execute(insert(runs).values(run_id=first_run, org_id=org, initiator_id="u-an", agent_id="agent-a",
                                         execution_scope_ref=f"scope-{first_run}", objective="mở trang",
                                         status="running"))
    lease = svc.acquire(key, run_id=first_run)
    with pytest.raises(ComputerError) as busy:
        svc.acquire(key, run_id="run-next", wait_seconds=0)
    assert busy.value.code == "computer_busy"  # run cũ còn chạy: vẫn bận
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == first_run).values(status="succeeded"))
    assert svc.acquire(key, run_id="run-next", wait_seconds=0).session_id == lease.session_id


@pytest.mark.goal("G1", "G3")
def test_saved_logins_are_sealed_scoped_and_deletable(engine, org, tmp_path):
    svc, _ = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    saved = svc.save_login(key, origin="https://shop.test", username="nguyenvana@example.com", password="mật-khẩu-1")
    assert saved.username_hint == "ng•••@example.com" == mask_username("nguyenvana@example.com")
    with engine.connect() as conn:
        raw = conn.execute(text("SELECT sealed::text FROM computer_saved_logins WHERE login_id = :id"),
                           {"id": saved.login_id}).scalar_one()
    assert "mật-khẩu-1" not in raw and "nguyenvana" not in raw
    assert [item.login_id for item in svc.logins(org, "u-an")] == [saved.login_id]
    assert svc.logins(org, "u-binh") == []
    with pytest.raises(LookupError):
        svc.use_login(key, login_id=saved.login_id, origin="https://attacker.test")
    with pytest.raises(LookupError):
        svc.use_login(SessionKey(org, "agent-b", "u-an", "browser"), login_id=saved.login_id,
                      origin="https://shop.test")
    assert svc.use_login(key, login_id=saved.login_id, origin="https://shop.test") == (
        "nguyenvana@example.com", "mật-khẩu-1")
    assert svc.logins(org, "u-an")[0].last_used_at is not None
    assert not svc.delete_login(org, "u-binh", saved.login_id)
    assert svc.delete_login(org, "u-an", saved.login_id)
    with engine.connect() as conn:
        events = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == org, audit_events.c.event.like("computer.saved_login%"))).scalars().all()
    assert sorted(events) == ["computer.saved_login_deleted", "computer.saved_login_saved",
                              "computer.saved_login_used"]


def test_policy_versions_and_live_push(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path)
    lease = svc.acquire(SessionKey(org, "agent-a", "u-an", "browser"), run_id="r1")
    assert svc.policy(org) == (svc.policy(org)[0], 0) and svc.policy(org)[0].mode == "allow_all"
    policy, version = svc.set_policy(org, {"mode": "allowlist", "allow": ["Shop.Test"], "deny": [], "ask": ["bank.test"]},
                                     actor_id="u-admin", expected_version=0)
    assert version == 1 and policy.allow == ("shop.test",)
    assert fake.rules and fake.rules[-1][0] == lease.session_id
    assert fake.rules[-1][1].policy.mode == "allowlist"
    with pytest.raises(ValueError):
        svc.set_policy(org, {"mode": "allow_all"}, actor_id="u-admin", expected_version=0)
    with pytest.raises(Exception):
        svc.set_policy(org, {"mode": "allowlist", "allow": ["10.0.0.1"]}, actor_id="u-admin")
    assert svc.rules_for(org).evaluate_host("bank.test").verdict == "ask"


def test_reset_ends_sessions_and_deletes_profiles_and_logins(engine, org, tmp_path):
    svc, fake = service(engine, tmp_path)
    key = SessionKey(org, "agent-a", "u-an", "browser")
    lease = svc.acquire(key, run_id="r1")
    svc.end(lease.session_id, reason="idle")
    svc.acquire(key, run_id="r2")
    svc.save_login(key, origin="https://shop.test", username="an", password="pw")
    svc.save_login(SessionKey(org, "agent-a", "u-binh", "browser"), origin="https://shop.test", username="binh",
                   password="pw")
    result = svc.reset(org, agent_id="agent-a", principal_id="u-an", actor_id="u-an")
    assert result == {"sessions": 1, "profiles": 1, "logins": 1}
    assert svc.live_session(key) is None
    with engine.connect() as conn:
        assert conn.execute(select(computer_profiles).where(computer_profiles.c.org_id == org,
                                                            computer_profiles.c.principal_id == "u-an")).first() is None
        left = conn.execute(select(computer_saved_logins.c.principal_id).where(
            computer_saved_logins.c.org_id == org)).scalars().all()
    assert left == ["u-binh"]  # máy của người khác không bị đụng
    assert svc.reset(org, agent_id="agent-a", actor_id="u-admin")["logins"] == 1


def test_trace_retention_removes_old_rows(engine, org, tmp_path):
    svc, _ = service(engine, tmp_path, trace_retention_days=1)
    lease = svc.acquire(SessionKey(org, "agent-a", "u-an", "browser"), run_id="r1")
    old = svc.record_action(lease, run_id=None, call_id=None, member="screenshot", args={}, classification="read",
                            reason=None, decision="allowed", outcome="ok", url=None, title=None, screenshot=b"img")
    fresh = svc.record_action(lease, run_id=None, call_id=None, member="screenshot", args={}, classification="read",
                              reason=None, decision="allowed", outcome="ok", url=None, title=None, screenshot=None)
    with engine.begin() as conn:
        conn.execute(text("UPDATE computer_actions SET started_at = now() - interval '2 days' WHERE action_id = :id"),
                     {"id": old})
    assert svc.sweep_trace() == 1
    assert svc.action(old) is None and svc.action(fresh) is not None
