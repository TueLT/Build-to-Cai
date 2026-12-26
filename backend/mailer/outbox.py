"""Outbox email (Spec 102 §4): ghi cùng transaction với thay đổi nghiệp vụ, worker gửi và thử lại.

- `enqueue_email(conn, ...)` render template ngay (thiếu biến = lỗi của caller) rồi chèn một dòng `pending` trong
  transaction của caller: thay đổi nghiệp vụ rollback thì email cũng không đi. `dedupe_key` trùng trong org → bỏ qua.
- `enqueue_for_principal` lấy địa chỉ (`google_identities`), ngôn ngữ (`user_preferences.locale`, null → vi) và, khi có
  `kind`, preference thông báo kênh email (Spec 140 §5) của người nhận.
- `EmailDispatcher.dispatch_once` (mọi worker, mỗi lượt): claim tối đa `batch_size` dòng tới hạn bằng
  `FOR UPDATE SKIP LOCKED` + lease, gửi ngoài transaction, ghi kết quả có fencing theo `attempts`. Ít nhất một lần: worker
  chết giữa lúc SES nhận email và lúc ghi kết quả thì lần claim sau gửi lại (hiếm, chấp nhận như mọi outbox).
- Lỗi thử lại được: chờ `RETRY_DELAYS` (±20 %), hết `MAX_ATTEMPTS` lần → `dead` (cảnh báo `email-dead-letters`). Lỗi
  vĩnh viễn → `dead` ngay. Backend `disabled` → `skipped`.
- `purge_once` (leader): xóa dòng đã xong quá `RETENTION`. `outbox_metrics` cho EMF của worker leader.
"""

from __future__ import annotations

import logging
import random
import re
import uuid
from collections.abc import Callable, Mapping
from datetime import timedelta

from sqlalchemy import Engine, and_, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from mailer.backends import EmailBackend, EmailError, OutgoingEmail, backend_from_env
from mailer.templates import normalize_locale, render
from persistence.schema import email_outbox, google_identities, principals, user_preferences
from persistence.tenancy import system_entry
from runtime_config import public_preview_demo_enabled

logger = logging.getLogger("cai.email")

RETRY_DELAYS = (60, 300, 900, 1800, 3600, 7200, 14400)
MAX_ATTEMPTS = 8
LEASE_SECONDS = 300
RETENTION = timedelta(days=30)
DEAD_WINDOW = timedelta(hours=24)
_ADDRESS = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")


class InvalidAddress(ValueError):
    pass


def check_address(address: str) -> str:
    value = (address or "").strip()
    if len(value) > 254 or not _ADDRESS.match(value):
        raise InvalidAddress("địa chỉ email không hợp lệ")
    return value


def enqueue_email(conn, *, org_id: str, to_address: str, template: str, locale: str | None,
                  context: Mapping[str, object], principal_id: str | None = None,
                  dedupe_key: str | None = None) -> str | None:
    """Thêm email vào outbox trong transaction của `conn`; trả `email_id`, hoặc None khi `dedupe_key` đã có trong org."""
    locale = normalize_locale(locale)
    rendered = render(template, locale, context)
    email_id = f"eml_{uuid.uuid4().hex}"
    statement = pg_insert(email_outbox).values(
        email_id=email_id, org_id=org_id, principal_id=principal_id, template=template, locale=locale,
        to_address=check_address(to_address), subject=rendered.subject, body_text=rendered.text,
        body_html=rendered.html, dedupe_key=dedupe_key,
    )
    if dedupe_key is not None:
        statement = statement.on_conflict_do_nothing(index_elements=["org_id", "dedupe_key"])
    return conn.execute(statement.returning(email_outbox.c.email_id)).scalar_one_or_none()


def recipient(conn, org_id: str, principal_id: str) -> tuple[str, str] | None:
    """(địa chỉ, ngôn ngữ) của một người đang hoạt động trong org; None khi người đó không có email."""
    if public_preview_demo_enabled():
        return None
    row = conn.execute(
        select(google_identities.c.email, user_preferences.c.locale)
        .select_from(google_identities.join(principals, and_(
            principals.c.org_id == google_identities.c.org_id,
            principals.c.principal_id == google_identities.c.principal_id)).outerjoin(user_preferences, and_(
                user_preferences.c.org_id == google_identities.c.org_id,
                user_preferences.c.principal_id == google_identities.c.principal_id)))
        .where(google_identities.c.org_id == org_id, google_identities.c.principal_id == principal_id,
               principals.c.status == "active")
    ).first()
    if row is None:
        return None
    return row.email, normalize_locale(row.locale)


def enqueue_for_principal(conn, *, org_id: str, principal_id: str, template: str, context: Mapping[str, object],
                          kind: str | None = None, dedupe_key: str | None = None) -> str | None:
    """Email tới một người trong org theo địa chỉ và ngôn ngữ của họ. `kind` = kind thông báo: chỉ gửi khi người đó bật
    email cho nhóm của kind. None khi không gửi (không có email, đã tắt, người bị khóa, hoặc trùng `dedupe_key`)."""
    target = recipient(conn, org_id, principal_id)
    if target is None:
        return None
    if kind is not None:
        from persistence.notification_preferences import allows

        if not allows(conn, org_id, principal_id, kind, "email"):
            return None
    address, locale = target
    return enqueue_email(conn, org_id=org_id, to_address=address, template=template, locale=locale, context=context,
                         principal_id=principal_id, dedupe_key=dedupe_key)


def retry_delay(attempts: int, *, jitter: Callable[[], float] = random.random) -> float:
    base = RETRY_DELAYS[min(max(attempts, 1), len(RETRY_DELAYS)) - 1]
    return base * (0.8 + 0.4 * jitter())


_CLAIM = text(
    """
    WITH picked AS (
        SELECT email_id FROM email_outbox
        WHERE status = 'pending' AND next_attempt_at <= now()
          AND (locked_until IS NULL OR locked_until <= now())
        ORDER BY next_attempt_at
        LIMIT :batch
        FOR UPDATE SKIP LOCKED
    )
    UPDATE email_outbox e
    SET locked_until = now() + make_interval(secs => :lease), attempts = e.attempts + 1, updated_at = now()
    FROM picked WHERE e.email_id = picked.email_id
    RETURNING e.email_id, e.org_id, e.template, e.to_address, e.subject, e.body_text, e.body_html, e.attempts
    """
)


class EmailDispatcher:
    def __init__(self, engine: Engine, backend: EmailBackend | None = None, *, batch_size: int = 20,
                 lease_seconds: int = LEASE_SECONDS, jitter: Callable[[], float] = random.random) -> None:
        self._engine = engine
        self._backend = backend
        self._batch = batch_size
        self._lease = lease_seconds
        self._jitter = jitter

    @property
    def backend(self) -> EmailBackend:
        if self._backend is None:
            self._backend = backend_from_env()
        return self._backend

    def _finish(self, row, **values) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(email_outbox).where(email_outbox.c.email_id == row.email_id,
                                                    email_outbox.c.attempts == row.attempts,
                                                    email_outbox.c.status == "pending")
                         .values(locked_until=None, updated_at=func.now(), **values))

    @system_entry("email: nhận email tới hạn của mọi org")
    def dispatch_once(self) -> int:
        """Gửi các email tới hạn; trả số email đã xử lý (gửi, hẹn lại hoặc bỏ)."""
        backend = self.backend
        with self._engine.begin() as conn:
            rows = conn.execute(_CLAIM, {"batch": self._batch, "lease": self._lease}).all()
        for row in rows:
            email = OutgoingEmail(email_id=row.email_id, to=row.to_address, subject=row.subject,
                                  text=row.body_text or "", html=row.body_html or "", template=row.template)
            try:
                provider_id = backend.send(email)
            except EmailError as error:
                self._failed(row, error)
                continue
            except Exception as error:  # lỗi lạ của backend: thử lại như lỗi tạm
                logger.exception("gửi email %s lỗi", row.email_id)
                self._failed(row, EmailError(type(error).__name__, retryable=True))
                continue
            self._finish(row, status="sent", provider_message_id=provider_id, finished_at=func.now(),
                         last_error=None, body_text=None, body_html=None)
            logger.info("đã gửi email %s (%s, lần %s)", row.email_id, row.template, row.attempts)
        return len(rows)

    def _failed(self, row, error: EmailError) -> None:
        if error.code == "email_disabled":
            self._finish(row, status="skipped", last_error=error.code, finished_at=func.now(), body_text=None,
                         body_html=None)
            return
        if not error.retryable or row.attempts >= MAX_ATTEMPTS:
            self._finish(row, status="dead", last_error=error.code, finished_at=func.now())
            logger.error("email %s (%s) hỏng sau %s lần: %s", row.email_id, row.template, row.attempts, error.code)
            return
        delay = retry_delay(row.attempts, jitter=self._jitter)
        self._finish(row, last_error=error.code, next_attempt_at=func.now() + timedelta(seconds=delay))
        logger.warning("email %s (%s) lỗi %s, thử lại sau %ss", row.email_id, row.template, error.code, int(delay))

    @system_entry("email: xóa email đã xong quá hạn giữ của mọi org")
    def purge_once(self, *, retention: timedelta = RETENTION) -> int:
        with self._engine.begin() as conn:
            return conn.execute(delete(email_outbox).where(
                email_outbox.c.status != "pending", email_outbox.c.finished_at < func.now() - retention)).rowcount


def outbox_metrics(conn) -> dict[str, float]:
    """`EmailOutboxPending` (chưa gửi, kể cả đang chờ thử lại) và `EmailOutboxDead` (hỏng trong 24 giờ qua)."""
    row = conn.execute(select(
        select(func.count()).select_from(email_outbox).where(email_outbox.c.status == "pending").scalar_subquery()
        .label("pending"),
        select(func.count()).select_from(email_outbox).where(
            email_outbox.c.status == "dead", email_outbox.c.finished_at >= func.now() - DEAD_WINDOW)
        .scalar_subquery().label("dead"),
    )).one()
    return {"EmailOutboxPending": float(row.pending), "EmailOutboxDead": float(row.dead)}


def requeue_dead(conn, *, org_id: str | None = None, since: timedelta | None = None) -> int:
    """Đưa email `dead` về `pending` (sau khi sửa nguyên nhân, vd SES); tính lại từ lần thử đầu."""
    condition = [email_outbox.c.status == "dead", email_outbox.c.body_text.is_not(None)]
    if org_id is not None:
        condition.append(email_outbox.c.org_id == org_id)
    if since is not None:
        condition.append(email_outbox.c.finished_at >= func.now() - since)
    return conn.execute(update(email_outbox).where(*condition).values(
        status="pending", attempts=0, next_attempt_at=func.now(), locked_until=None, finished_at=None,
        updated_at=func.now())).rowcount


def status_counts(conn) -> dict[str, int]:
    rows = conn.execute(select(email_outbox.c.status, func.count()).group_by(email_outbox.c.status)).all()
    return {status: count for status, count in rows}


__all__ = ["EmailDispatcher", "InvalidAddress", "enqueue_email", "enqueue_for_principal", "outbox_metrics",
           "recipient", "requeue_dead", "retry_delay", "status_counts"]
