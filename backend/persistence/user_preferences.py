"""Preference chung của người dùng (Spec 054 §1): đọc/ghi bảng `user_preferences` theo `(org_id, principal_id)`.

Không có dòng = mặc định (`approval_mode = auto`, `calendar_freebusy_shared = true` — Spec 057 Q14, version 0). Chế độ hiệu lực của một request mới = `plan_first` khi
admin org tắt `auto` (`org_model_settings.auto_mode_disabled`, Spec 033), ngược lại là chế độ của người dùng.
"""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, insert, select, update

from harness.coordination.approval_mode import DEFAULT_APPROVAL_MODE, ApprovalMode
from persistence.model_settings import current_model_settings
from persistence.notification_preferences import normalize as normalize_notification_preferences
from persistence.schema import user_preferences


@dataclass(frozen=True)
class UserPreferences:
    approval_mode: ApprovalMode = DEFAULT_APPROVAL_MODE
    # Spec 057 Q14: cho đồng nghiệp xem lúc rảnh/bận (chỉ khối bận) khi tìm giờ họp; mặc định bật.
    calendar_freebusy_shared: bool = True
    # Spec 140 §5: ngôn ngữ (None = theo trình duyệt) và preference thông báo đã chuẩn hóa (mặc định khi chưa lưu).
    locale: str | None = None
    # Spec 140 §8c (ST-3): múi giờ IANA của người dùng; None = theo trình duyệt (web) / múi giờ của org (agent).
    timezone: str | None = None
    notification_preferences: dict = field(default_factory=lambda: normalize_notification_preferences({}))
    version: int = 0
    updated_at: datetime | None = None


def load_preferences(conn, org_id: str, principal_id: str, *, lock: bool = False) -> UserPreferences:
    query = select(user_preferences).where(user_preferences.c.org_id == org_id,
                                           user_preferences.c.principal_id == principal_id)
    row = conn.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        return UserPreferences()
    return UserPreferences(approval_mode=row.approval_mode, calendar_freebusy_shared=row.calendar_freebusy_shared,
                           locale=row.locale, timezone=row.timezone,
                           notification_preferences=normalize_notification_preferences(row.notification_preferences),
                           version=row.version, updated_at=row.updated_at)


def save_preferences(conn, org_id: str, principal_id: str, *, current: UserPreferences,
                     approval_mode: ApprovalMode | None = None, calendar_freebusy_shared: bool | None = None,
                     locale: str | None = None, timezone: str | None = None,
                     notification_preferences: dict | None = None) -> UserPreferences:
    """Ghi bản mới (caller đã khóa/kiểm `expected_version` với `current`); trường None = giữ giá trị hiện tại;
    `timezone=""` = bỏ múi giờ riêng (NULL)."""
    values = {
        "approval_mode": current.approval_mode if approval_mode is None else approval_mode,
        "calendar_freebusy_shared": current.calendar_freebusy_shared if calendar_freebusy_shared is None
        else calendar_freebusy_shared,
        "locale": current.locale if locale is None else locale,
        "timezone": current.timezone if timezone is None else (timezone or None),
        "notification_preferences": normalize_notification_preferences(
            current.notification_preferences if notification_preferences is None else notification_preferences),
    }
    if current.version == 0:
        conn.execute(insert(user_preferences).values(org_id=org_id, principal_id=principal_id, version=1, **values))
    else:
        conn.execute(update(user_preferences).where(
            user_preferences.c.org_id == org_id, user_preferences.c.principal_id == principal_id,
            user_preferences.c.version == current.version,
        ).values(version=current.version + 1, updated_at=func.now(), **values))
    return load_preferences(conn, org_id, principal_id)


def freebusy_sharing(conn, org_id: str, principal_ids: list[str]) -> dict[str, bool]:
    """Spec 057 Q14: người nào cho đồng nghiệp xem lúc rảnh/bận; không có dòng = mặc định bật."""
    rows = conn.execute(select(user_preferences.c.principal_id, user_preferences.c.calendar_freebusy_shared).where(
        user_preferences.c.org_id == org_id, user_preferences.c.principal_id.in_(principal_ids))).all()
    shared = {row.principal_id: bool(row.calendar_freebusy_shared) for row in rows}
    return {principal_id: shared.get(principal_id, True) for principal_id in principal_ids}


def user_timezone(conn, org_id: str, principal_id: str) -> str | None:
    """Spec 140 §8c (ST-3): múi giờ riêng của người dùng, None khi chưa chọn."""
    return conn.execute(select(user_preferences.c.timezone).where(
        user_preferences.c.org_id == org_id, user_preferences.c.principal_id == principal_id)).scalar_one_or_none()


def user_locale(conn, org_id: str, principal_id: str) -> str | None:
    """Spec 140 §8e (E2): ngôn ngữ đã lưu ở tài khoản (`vi`/`en`), None khi chưa chọn (= tiếng Việt)."""
    return conn.execute(select(user_preferences.c.locale).where(
        user_preferences.c.org_id == org_id, user_preferences.c.principal_id == principal_id)).scalar_one_or_none()


def org_auto_mode_disabled(conn, org_id: str) -> bool:
    return bool(current_model_settings(conn, org_id).auto_mode_disabled)


def effective_approval_mode(conn, org_id: str, principal_id: str) -> ApprovalMode:
    """Chế độ pin cho request mới của người này."""
    if org_auto_mode_disabled(conn, org_id):
        return "plan_first"
    return load_preferences(conn, org_id, principal_id).approval_mode
