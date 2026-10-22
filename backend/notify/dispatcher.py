"""Điều phối thông báo ra kênh ngoài app (Spec 168 §3): web push và email là dự phòng cho chuông trong app.

`run_once` (thread riêng của worker, chỉ khi giữ leader, mỗi 15 giây) xét từng kênh: thông báo chưa đọc tạo trong
`WINDOW`, chưa có dòng `notification_deliveries` của kênh đó, đã tới hạn:

- push: người nhận không có thiết bị nào còn hiện diện (không đang dùng cAI), hoặc thông báo đã tạo `push_delay` giây;
- email: thông báo đã tạo `email_delay` giây.

Trước khi quyết định, thông báo mà việc đi kèm đã đóng được đánh dấu đọc (Spec 096, gồm "đã xem hội thoại" của
`request.finished`); thông báo đã đọc không đi đâu nữa. Rồi theo thứ tự: người nhận bị khóa/rời org → `skipped/inactive`;
preference kênh × nhóm tắt → `skipped/preference`; agent nguồn bị tắt → `skipped/agent_muted`; push không có thiết bị →
`skipped/no_device`; email không có địa chỉ → `skipped/no_email`. Email vào outbox (Spec 102) cùng transaction với dòng
`sent`, nên mỗi thông báo một email. Push gửi ngoài transaction rồi mới ghi kết quả: worker chết giữa hai bước thì lượt sau
gửi lại (cùng `tag` nên thiết bị thay thông báo cũ, không hiện hai cái).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import Engine, exists, func, not_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from mailer.outbox import enqueue_for_principal
from notify import push as webpush
from notify.texts import title
from persistence.notification_channels import (
    muted_agent_ids,
    present_clause,
    push_devices,
    record_push_result,
)
from persistence.notification_lifecycle import close_resolved_notifications
from persistence.notification_preferences import category_of, decide
from persistence.schema import (
    notification_deliveries,
    notifications,
    principal_presence,
    principals,
    user_preferences,
)
from persistence.tenancy import system_entry
from runtime_config import WebPushSettings

logger = logging.getLogger("cai.notify")

# Thông báo cũ hơn chừng này không ra ngoài app nữa (worker dừng lâu, hoặc vừa bật kênh): chuông vẫn có.
WINDOW = timedelta(hours=6)
BATCH_RECIPIENTS = 50
DELIVERY_RETENTION = timedelta(days=30)
PRESENCE_RETENTION = timedelta(days=1)
URGENT_CATEGORIES = frozenset({"approvals", "questions"})
SETTINGS_PATH = "/settings/notifications"


def open_path(notification_id: str) -> str:
    """Đường dẫn web mở một thông báo: web đánh dấu đọc rồi mở đúng chỗ như bấm trong chuông."""
    return f"/notifications/{quote(notification_id, safe='')}"


class NotificationDispatcher:
    def __init__(self, engine: Engine, *, push: WebPushSettings | None, base_url: str, push_delay: int,
                 email_delay: int, opener: webpush.Opener = webpush.default_opener,
                 batch_size: int = BATCH_RECIPIENTS) -> None:
        self._engine = engine
        self._push = push
        self._base_url = base_url.rstrip("/")
        self._delay = {"push": push_delay, "email": email_delay}
        self._opener = opener
        self._batch = batch_size

    @system_entry("notify: thông báo chưa đọc tới hạn gửi ra ngoài app của mọi org")
    def run_once(self) -> int:
        """Xét các thông báo tới hạn; trả số thông báo đã có kết quả (gửi, bỏ qua, lỗi)."""
        handled = 0
        for channel in (("push", "email") if self._push is not None else ("email",)):
            for org_id, recipient_id in self._recipients(channel):
                handled += self._recipient_round(channel, org_id, recipient_id)
        return handled

    @system_entry("notify: dọn kết quả gửi và hiện diện cũ của mọi org")
    def purge_once(self) -> int:
        with self._engine.begin() as conn:
            removed = conn.execute(notification_deliveries.delete().where(
                notification_deliveries.c.created_at < func.now() - DELIVERY_RETENTION)).rowcount
            removed += conn.execute(principal_presence.delete().where(
                principal_presence.c.seen_at < func.now() - PRESENCE_RETENTION)).rowcount
        return removed

    # --- chọn việc ---

    def _due(self, channel: str):
        delivered = exists().where(notification_deliveries.c.org_id == notifications.c.org_id,
                                   notification_deliveries.c.notification_id == notifications.c.notification_id,
                                   notification_deliveries.c.channel == channel)
        due = notifications.c.created_at <= func.now() - timedelta(seconds=self._delay[channel])
        if channel == "push":
            due = or_(due, not_(present_clause(notifications.c.org_id, notifications.c.recipient_id)))
        return (notifications.c.read_at.is_(None), notifications.c.created_at > func.now() - WINDOW,
                not_(notifications.c.kind.like("template\\_change.%")), not_(delivered), due)

    def _recipients(self, channel: str) -> list[tuple[str, str]]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(notifications.c.org_id, notifications.c.recipient_id).where(*self._due(channel))
                                .group_by(notifications.c.org_id, notifications.c.recipient_id)
                                .order_by(func.min(notifications.c.created_at)).limit(self._batch)).all()
        return [(row.org_id, row.recipient_id) for row in rows]

    # --- một người nhận ---

    def _recipient_round(self, channel: str, org_id: str, recipient_id: str) -> int:
        outgoing: list[dict] = []
        handled = 0
        with self._engine.begin() as conn:
            close_resolved_notifications(conn, org_id, recipient_id)
            rows = conn.execute(select(notifications).where(
                notifications.c.org_id == org_id, notifications.c.recipient_id == recipient_id, *self._due(channel),
            ).order_by(notifications.c.sequence)).all()
            if not rows:
                return 0
            person = conn.execute(select(principals.c.status, user_preferences.c.notification_preferences,
                                         user_preferences.c.locale)
                                  .select_from(principals.outerjoin(user_preferences, (
                                      user_preferences.c.org_id == principals.c.org_id) & (
                                      user_preferences.c.principal_id == principals.c.principal_id)))
                                  .where(principals.c.org_id == org_id, principals.c.principal_id == recipient_id)
                                  ).first()
            muted = set(muted_agent_ids(conn, org_id, recipient_id))
            devices = push_devices(conn, org_id, recipient_id) if channel == "push" else []
            for row in rows:
                reason = self._skip_reason(channel, row, person, muted, devices)
                if reason is None and channel == "email":
                    reason = None if self._email(conn, row, person) else "no_email"
                    if reason is None:
                        self._record(conn, row, channel, "sent")
                        handled += 1
                        continue
                if reason is not None:
                    self._record(conn, row, channel, "skipped", reason)
                    handled += 1
                    continue
                outgoing.append({"row": row, "locale": person.locale if person else None})
        for item in outgoing:
            self._push_one(item["row"], item["locale"], devices)
            handled += 1
        return handled

    @staticmethod
    def _skip_reason(channel: str, row, person, muted: set[str], devices: list[dict]) -> str | None:
        if person is None or person.status != "active":
            return "inactive"
        if not decide(person.notification_preferences, row.kind, "browser" if channel == "push" else "email"):
            return "preference"
        if row.source_agent_id and row.source_agent_id in muted:
            return "agent_muted"
        if channel == "push" and not devices:
            return "no_device"
        return None

    @staticmethod
    def _record(conn, row, channel: str, status: str, reason: str | None = None) -> None:
        conn.execute(pg_insert(notification_deliveries).values(
            org_id=row.org_id, notification_id=row.notification_id, channel=channel, status=status, reason=reason,
        ).on_conflict_do_nothing(index_elements=["org_id", "notification_id", "channel"]))

    def _email(self, conn, row, person) -> bool:
        context = {"title": title(row.kind, person.locale), "summary": row.summary,
                   "open_url": self._base_url + open_path(row.notification_id),
                   "settings_url": self._base_url + SETTINGS_PATH}
        return enqueue_for_principal(conn, org_id=row.org_id, principal_id=row.recipient_id, template="notification",
                                     context=context, kind=row.kind,
                                     dedupe_key=f"notification:{row.notification_id}") is not None

    def _push_one(self, row, locale: str | None, devices: list[dict]) -> None:
        payload = webpush.payload_bytes(title=title(row.kind, locale), body=row.summary,
                                        url=open_path(row.notification_id), tag=row.notification_id)
        urgency = "high" if category_of(row.kind) in URGENT_CATEGORIES else "normal"
        results = []
        for device in devices:
            result = webpush.send(self._push, endpoint=device["endpoint"], p256dh=device["p256dh"],
                                  auth=device["auth"], payload=payload, urgency=urgency, opener=self._opener)
            results.append((device["subscription_id"], result))
        sent = any(result.status == "sent" for _, result in results)
        failure = next((result.code for _, result in results if result.status != "sent"), None)
        with self._engine.begin() as conn:
            for subscription_id, result in results:
                record_push_result(conn, row.org_id, subscription_id, status=result.status, code=result.code)
            self._record(conn, row, "push", "sent" if sent else "failed", None if sent else failure)
        if not sent:
            logger.warning("push thông báo %s không tới thiết bị nào (%s)", row.notification_id, failure)


def dispatcher_from_env(engine: Engine, *, opener: Callable | None = None) -> NotificationDispatcher:
    from runtime_config import (
        notify_email_delay_seconds,
        notify_push_delay_seconds,
        app_base_url,
        web_push_settings,
    )

    return NotificationDispatcher(engine, push=web_push_settings(), base_url=app_base_url(),
                                  push_delay=notify_push_delay_seconds(), email_delay=notify_email_delay_seconds(),
                                  opener=opener or webpush.default_opener)

