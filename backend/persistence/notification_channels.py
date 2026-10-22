"""Kênh thông báo ngoài app của một người (Spec 168): agent tắt thông báo, hiện diện theo thiết bị, thiết bị nhận web push.

Mọi hàm chạy trong transaction của caller và chỉ đụng dòng của `(org_id, principal_id)` được truyền vào; quyền do
`task_services/notification_channels.py` kiểm.
"""
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, delete, exists, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from persistence.schema import (
    agent_notification_mutes,
    principal_presence,
    principals,
    push_subscriptions,
)

# Hiện diện còn mới khi thiết bị gửi heartbeat trong chừng này giây (web gửi mỗi 60 giây khi tab hiện và đang focus).
PRESENCE_FRESH_SECONDS = 90
# Thiết bị nhận push tối đa mỗi người; thêm thiết bị thứ 11 thay thiết bị đăng ký cũ nhất.
MAX_PUSH_DEVICES = 10


def _lock_principal(conn, org_id: str, principal_id: str) -> None:
    """Hai lần ghi đồng thời của cùng người chạy nối tiếp."""
    conn.execute(select(principals.c.principal_id)
                 .where(principals.c.org_id == org_id, principals.c.principal_id == principal_id)
                 .with_for_update())


# --- Agent tắt thông báo ngoài app (§6) ---


def muted_agent_ids(conn, org_id: str, principal_id: str) -> list[str]:
    rows = conn.execute(select(agent_notification_mutes.c.agent_id).where(
        agent_notification_mutes.c.org_id == org_id, agent_notification_mutes.c.principal_id == principal_id,
    ).order_by(agent_notification_mutes.c.created_at, agent_notification_mutes.c.agent_id)).all()
    return [row.agent_id for row in rows]


def replace_muted(conn, org_id: str, principal_id: str, agent_ids: list[str]) -> None:
    """Lưu đè cả danh sách (caller đã kiểm tối đa, không trùng); agent còn trong danh sách giữ thời điểm tắt cũ."""
    _lock_principal(conn, org_id, principal_id)
    conn.execute(delete(agent_notification_mutes).where(
        agent_notification_mutes.c.org_id == org_id, agent_notification_mutes.c.principal_id == principal_id,
        agent_notification_mutes.c.agent_id.not_in(agent_ids)))
    kept = set(muted_agent_ids(conn, org_id, principal_id))
    added = [agent_id for agent_id in agent_ids if agent_id not in kept]
    if added:
        conn.execute(insert(agent_notification_mutes), [
            {"org_id": org_id, "principal_id": principal_id, "agent_id": agent_id} for agent_id in added])


# --- Hiện diện (§2) ---


def set_presence(conn, org_id: str, principal_id: str, device_id: str, *, active: bool) -> None:
    """Thiết bị đang có cAI hiện và đang focus (`active`) → ghi đè `seen_at`; không còn → xóa dòng của thiết bị đó."""
    if not active:
        conn.execute(delete(principal_presence).where(
            principal_presence.c.org_id == org_id, principal_presence.c.principal_id == principal_id,
            principal_presence.c.device_id == device_id))
        return
    statement = pg_insert(principal_presence).values(org_id=org_id, principal_id=principal_id, device_id=device_id)
    conn.execute(statement.on_conflict_do_update(
        index_elements=[principal_presence.c.org_id, principal_presence.c.principal_id, principal_presence.c.device_id],
        set_={"seen_at": func.now()}))


def present_clause(org_id, principal_id):
    """Điều kiện SQL: người này có thiết bị còn hiện diện (heartbeat trong `PRESENCE_FRESH_SECONDS`)."""
    return exists().where(
        principal_presence.c.org_id == org_id, principal_presence.c.principal_id == principal_id,
        principal_presence.c.seen_at > func.now() - timedelta(seconds=PRESENCE_FRESH_SECONDS))


def is_present(conn, org_id: str, principal_id: str) -> bool:
    return bool(conn.execute(select(present_clause(org_id, principal_id))).scalar())


# --- Thiết bị nhận web push (§4) ---


def push_devices(conn, org_id: str, principal_id: str) -> list[dict[str, Any]]:
    """Thiết bị của một người, mới nhất trước (kèm endpoint và khóa: chỉ cho bộ gửi, API không trả các cột đó)."""
    rows = conn.execute(select(push_subscriptions).where(
        push_subscriptions.c.org_id == org_id, push_subscriptions.c.principal_id == principal_id,
    ).order_by(push_subscriptions.c.created_at.desc(), push_subscriptions.c.subscription_id)).all()
    return [dict(row._mapping) for row in rows]


def save_push_device(conn, org_id: str, principal_id: str, *, endpoint: str, p256dh: str, auth: str,
                     label: str) -> dict[str, Any]:
    """Thêm hoặc cập nhật thiết bị theo endpoint (trình duyệt đăng ký lại cùng endpoint, hoặc đổi người trên cùng trình
    duyệt: endpoint thuộc người đăng ký sau cùng). Quá `MAX_PUSH_DEVICES` → bỏ thiết bị cũ nhất của người này."""
    _lock_principal(conn, org_id, principal_id)
    statement = pg_insert(push_subscriptions).values(
        subscription_id=f"psub_{uuid.uuid4().hex}", org_id=org_id, principal_id=principal_id, endpoint=endpoint,
        p256dh=p256dh, auth=auth, label=label)
    row = conn.execute(statement.on_conflict_do_update(
        index_elements=[push_subscriptions.c.org_id, push_subscriptions.c.endpoint],
        set_={"principal_id": principal_id, "p256dh": p256dh, "auth": auth, "label": label, "created_at": func.now(),
              "last_error": None},
    ).returning(push_subscriptions)).one()
    stale = [device["subscription_id"] for device in push_devices(conn, org_id, principal_id)[MAX_PUSH_DEVICES:]]
    if stale:
        conn.execute(delete(push_subscriptions).where(
            push_subscriptions.c.org_id == org_id, push_subscriptions.c.subscription_id.in_(stale)))
    return dict(row._mapping)


def delete_push_device(conn, org_id: str, principal_id: str, subscription_id: str) -> bool:
    return conn.execute(delete(push_subscriptions).where(
        push_subscriptions.c.org_id == org_id, push_subscriptions.c.principal_id == principal_id,
        push_subscriptions.c.subscription_id == subscription_id)).rowcount > 0


def record_push_result(conn, org_id: str, subscription_id: str, *, status: str, code: str | None) -> None:
    """Kết quả một lần gửi: `gone` (dịch vụ push báo thiết bị đã hủy) xóa thiết bị; còn lại ghi lần gửi/lỗi gần nhất."""
    where = and_(push_subscriptions.c.org_id == org_id, push_subscriptions.c.subscription_id == subscription_id)
    if status == "gone":
        conn.execute(delete(push_subscriptions).where(where))
    elif status == "sent":
        conn.execute(update(push_subscriptions).where(where).values(last_sent_at=func.now(), last_error=None))
    else:
        conn.execute(update(push_subscriptions).where(where).values(last_error=code))
