"""Outbox email trên PostgreSQL thật (Spec 102 §4): transaction, dedupe, thử lại, lease, fencing, preference, metric."""

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, insert, select, update

from mailer.backends import EmailError
from mailer.outbox import (MAX_ATTEMPTS, EmailDispatcher, InvalidAddress, enqueue_email, enqueue_for_principal,
                           outbox_metrics, requeue_dead)
from persistence.schema import email_outbox, google_identities, principals, user_preferences

CONTEXT = {"environment": "test"}


class FakeBackend:
    name = "fake"
    sender = "cAI <no-reply@example.com>"

    def __init__(self, error: EmailError | None = None):
        self.error = error
        self.sent = []
        self.lock = threading.Lock()

    def send(self, email):
        with self.lock:
            self.sent.append(email)
        if self.error is not None:
            raise self.error
        return f"provider-{email.email_id}"


@pytest.fixture
def org():
    return f"org-mail-{uuid.uuid4().hex[:8]}"


def enqueue(engine, org, **kwargs):
    with engine.begin() as conn:
        return enqueue_email(conn, org_id=org, to_address=kwargs.pop("to", "lan@example.com"),
                             template=kwargs.pop("template", "test_message"), locale=kwargs.pop("locale", "en"),
                             context=kwargs.pop("context", CONTEXT), **kwargs)


def row(engine, email_id):
    with engine.connect() as conn:
        return conn.execute(select(email_outbox).where(email_outbox.c.email_id == email_id)).mappings().one()


def make_due(engine, email_id):
    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == email_id)
                     .values(next_attempt_at=func.now() - timedelta(seconds=1)))


def dispatch_org(engine, backend, org, **kwargs):
    """Dispatcher chỉ thấy email của org này (DB test dùng chung trong phiên)."""
    dispatcher = EmailDispatcher(engine, backend, **kwargs)
    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.org_id != org, email_outbox.c.status == "pending",
                                                email_outbox.c.org_id.like("org-mail-%"))
                     .values(next_attempt_at=func.now() + timedelta(days=1)))
    return dispatcher.dispatch_once()


def test_rendered_email_is_sent_once_and_body_is_cleared(engine, org):
    email_id = enqueue(engine, org)
    backend = FakeBackend()
    assert dispatch_org(engine, backend, org) >= 1
    mine = [email for email in backend.sent if email.email_id == email_id]
    assert len(mine) == 1 and mine[0].subject == "cAI test email (test)" and mine[0].to == "lan@example.com"
    done = row(engine, email_id)
    assert done["status"] == "sent" and done["attempts"] == 1 and done["provider_message_id"] == f"provider-{email_id}"
    assert done["body_text"] is None and done["body_html"] is None and done["finished_at"] is not None
    assert dispatch_org(engine, FakeBackend(), org) == 0


def test_rolled_back_transaction_leaves_no_email(engine, org):
    with pytest.raises(RuntimeError):
        with engine.begin() as conn:
            enqueue_email(conn, org_id=org, to_address="lan@example.com", template="test_message", locale="vi",
                          context=CONTEXT)
            raise RuntimeError("thay đổi nghiệp vụ lỗi")
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(email_outbox)
                            .where(email_outbox.c.org_id == org)).scalar_one() == 0


def test_dedupe_key_is_unique_per_org(engine, org):
    first = enqueue(engine, org, dedupe_key="invite:abc")
    assert first is not None
    assert enqueue(engine, org, dedupe_key="invite:abc") is None
    assert enqueue(engine, f"{org}-other", dedupe_key="invite:abc") is not None


def test_bad_address_is_rejected_at_enqueue(engine, org):
    with pytest.raises(InvalidAddress):
        enqueue(engine, org, to="lan@example.com\r\nBcc: x@y.z")


def test_retryable_error_waits_then_succeeds(engine, org):
    email_id = enqueue(engine, org)
    dispatch_org(engine, FakeBackend(EmailError("TooManyRequestsException", retryable=True)), org,
                 jitter=lambda: 0.5)
    waiting = row(engine, email_id)
    assert waiting["status"] == "pending" and waiting["attempts"] == 1
    assert waiting["last_error"] == "TooManyRequestsException" and waiting["locked_until"] is None
    with engine.connect() as conn:
        delay = conn.execute(select(email_outbox.c.next_attempt_at - func.now())
                             .where(email_outbox.c.email_id == email_id)).scalar_one()
    assert timedelta(seconds=50) < delay <= timedelta(seconds=61)
    assert dispatch_org(engine, FakeBackend(), org) == 0  # chưa tới hạn
    make_due(engine, email_id)
    dispatch_org(engine, FakeBackend(), org)
    assert row(engine, email_id)["status"] == "sent" and row(engine, email_id)["attempts"] == 2


def test_permanent_error_is_dead_at_once_and_counted(engine, org):
    email_id = enqueue(engine, org)
    dispatch_org(engine, FakeBackend(EmailError("MessageRejected", retryable=False)), org)
    dead = row(engine, email_id)
    assert dead["status"] == "dead" and dead["attempts"] == 1 and dead["last_error"] == "MessageRejected"
    assert dead["body_text"]  # giữ thân để gửi lại sau khi sửa
    with engine.connect() as conn:
        assert outbox_metrics(conn)["EmailOutboxDead"] >= 1


def test_retryable_error_becomes_dead_after_max_attempts_and_requeue_brings_it_back(engine, org):
    email_id = enqueue(engine, org)
    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == email_id)
                     .values(attempts=MAX_ATTEMPTS - 1))
    dispatch_org(engine, FakeBackend(EmailError("SendingPausedException", retryable=True)), org)
    assert row(engine, email_id)["status"] == "dead" and row(engine, email_id)["attempts"] == MAX_ATTEMPTS
    with engine.begin() as conn:
        assert requeue_dead(conn, org_id=org) == 1
    again = row(engine, email_id)
    assert again["status"] == "pending" and again["attempts"] == 0 and again["finished_at"] is None
    dispatch_org(engine, FakeBackend(), org)
    assert row(engine, email_id)["status"] == "sent"


def test_disabled_backend_skips(engine, org):
    email_id = enqueue(engine, org)
    dispatch_org(engine, FakeBackend(EmailError("email_disabled", retryable=False)), org)
    skipped = row(engine, email_id)
    assert skipped["status"] == "skipped" and skipped["body_text"] is None


def test_two_dispatchers_never_send_the_same_email(engine, org):
    ids = {enqueue(engine, org, context={"environment": f"n{index}"}) for index in range(12)}
    backend = FakeBackend()
    barrier = threading.Barrier(3)

    def run():
        barrier.wait()
        EmailDispatcher(engine, backend, batch_size=5).dispatch_once()

    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.org_id != org, email_outbox.c.status == "pending",
                                                email_outbox.c.org_id.like("org-mail-%"))
                     .values(next_attempt_at=func.now() + timedelta(days=1)))
    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    mine = [email.email_id for email in backend.sent if email.email_id in ids]
    assert len(mine) == len(set(mine)) == 12


def test_expired_lease_is_claimed_again_and_stale_result_is_ignored(engine, org):
    email_id = enqueue(engine, org)
    with engine.begin() as conn:
        # Worker cũ đã claim (attempts=1) rồi chết: lease hết hạn.
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == email_id)
                     .values(attempts=1, locked_until=func.now() - timedelta(seconds=1)))
    dispatch_org(engine, FakeBackend(), org)
    sent = row(engine, email_id)
    assert sent["status"] == "sent" and sent["attempts"] == 2
    # Kết quả muộn của worker cũ (attempts=1) không ghi đè.
    stale = type("Row", (), {"email_id": email_id, "attempts": 1})()
    EmailDispatcher(engine, FakeBackend())._finish(stale, status="dead", last_error="late")
    assert row(engine, email_id)["status"] == "sent"


def test_locked_email_is_not_claimed_twice(engine, org):
    email_id = enqueue(engine, org)
    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == email_id)
                     .values(attempts=1, locked_until=func.now() + timedelta(minutes=5)))
    backend = FakeBackend()
    dispatch_org(engine, backend, org)
    assert email_id not in {email.email_id for email in backend.sent}


def _person(engine, org, principal, *, email=None, locale=None, prefs=None, status="active"):
    with engine.begin() as conn:
        conn.execute(insert(principals).values(principal_id=principal, org_id=org, kind="user", display_name=principal,
                                               status=status))
        if email:
            conn.execute(insert(google_identities).values(org_id=org, principal_id=principal, email=email,
                                                          updated_by="test"))
        if locale or prefs is not None:
            conn.execute(insert(user_preferences).values(org_id=org, principal_id=principal, approval_mode="auto",
                                                         locale=locale, notification_preferences=prefs or {}))


NOTIFY = {"title": "Cần bạn duyệt", "summary": "Agent muốn đăng bài", "open_url": "https://app.example/a",
          "settings_url": "https://app.example/settings/notifications"}


def test_enqueue_for_principal_uses_address_locale_and_email_preferences(engine, org):
    tag = uuid.uuid4().hex[:8]
    _person(engine, org, "user-en", email=f"en-{tag}@example.com", locale="en")
    _person(engine, org, "user-vi", email=f"vi-{tag}@example.com")
    _person(engine, org, "user-off", email=f"off-{tag}@example.com", prefs={"channels": {"email": False}})
    _person(engine, org, "user-noemail")
    _person(engine, org, "user-disabled", email=f"dis-{tag}@example.com", status="disabled")
    with engine.begin() as conn:
        english = enqueue_for_principal(conn, org_id=org, principal_id="user-en", template="notification",
                                        context=NOTIFY, kind="approval.requested")
        vietnamese = enqueue_for_principal(conn, org_id=org, principal_id="user-vi", template="notification",
                                           context=NOTIFY, kind="approval.requested")
        # Mặc định của platform: task_results tắt email.
        muted_kind = enqueue_for_principal(conn, org_id=org, principal_id="user-vi", template="notification",
                                           context=NOTIFY, kind="task.completed")
        turned_off = enqueue_for_principal(conn, org_id=org, principal_id="user-off", template="notification",
                                           context=NOTIFY, kind="approval.requested")
        no_email = enqueue_for_principal(conn, org_id=org, principal_id="user-noemail", template="notification",
                                         context=NOTIFY)
        disabled = enqueue_for_principal(conn, org_id=org, principal_id="user-disabled", template="notification",
                                         context=NOTIFY)
        # Không có kind (vd lời mời): không xét preference thông báo.
        invite_like = enqueue_for_principal(conn, org_id=org, principal_id="user-off", template="test_message",
                                            context=CONTEXT)
    assert muted_kind is None and turned_off is None and no_email is None and disabled is None
    assert invite_like is not None
    en_row, vi_row = row(engine, english), row(engine, vietnamese)
    assert en_row["locale"] == "en" and en_row["to_address"] == f"en-{tag}@example.com"
    assert en_row["principal_id"] == "user-en" and "Open in cAI" in en_row["body_html"]
    assert vi_row["locale"] == "vi" and "Mở trong cAI" in vi_row["body_html"]


def test_purge_removes_only_old_finished_rows(engine, org):
    old_sent, fresh_sent, pending = enqueue(engine, org), enqueue(engine, org), enqueue(engine, org)
    with engine.begin() as conn:
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == old_sent)
                     .values(status="sent", finished_at=func.now() - timedelta(days=31)))
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == fresh_sent)
                     .values(status="sent", finished_at=func.now() - timedelta(days=1)))
        conn.execute(update(email_outbox).where(email_outbox.c.email_id == pending)
                     .values(created_at=func.now() - timedelta(days=60)))
    assert EmailDispatcher(engine, FakeBackend()).purge_once() >= 1
    with engine.connect() as conn:
        left = set(conn.execute(select(email_outbox.c.email_id).where(email_outbox.c.org_id == org)).scalars())
    assert left == {fresh_sent, pending}


def test_metrics_count_pending(engine, org):
    with engine.connect() as conn:
        before = outbox_metrics(conn)["EmailOutboxPending"]
    enqueue(engine, org)
    with engine.connect() as conn:
        assert outbox_metrics(conn)["EmailOutboxPending"] >= before + 1
