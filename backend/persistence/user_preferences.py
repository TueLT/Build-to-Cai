"""Preference chung của người dùng (Spec 054 §1): đọc/ghi bảng `user_preferences` theo `(org_id, principal_id)`.

Không có dòng = mặc định (`approval_mode = auto`, version 0). Chế độ hiệu lực của một request mới = `plan_first` khi
admin org tắt `auto` (`org_model_settings.auto_mode_disabled`, Spec 033), ngược lại là chế độ của người dùng.
"""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, insert, select, update

from harness.coordination.approval_mode import DEFAULT_APPROVAL_MODE, ApprovalMode
from persistence.model_settings import current_model_settings
from persistence.schema import user_preferences


@dataclass(frozen=True)
class UserPreferences:
    approval_mode: ApprovalMode = DEFAULT_APPROVAL_MODE
    version: int = 0
    updated_at: datetime | None = None


def load_preferences(conn, org_id: str, principal_id: str, *, lock: bool = False) -> UserPreferences:
    query = select(user_preferences).where(user_preferences.c.org_id == org_id,
                                           user_preferences.c.principal_id == principal_id)
    row = conn.execute(query.with_for_update() if lock else query).one_or_none()
    if row is None:
        return UserPreferences()
    return UserPreferences(approval_mode=row.approval_mode, version=row.version, updated_at=row.updated_at)


def save_preferences(conn, org_id: str, principal_id: str, *, approval_mode: ApprovalMode,
                     current: UserPreferences) -> UserPreferences:
    """Ghi bản mới (caller đã khóa/kiểm `expected_version` với `current`)."""
    if current.version == 0:
        conn.execute(insert(user_preferences).values(org_id=org_id, principal_id=principal_id,
                                                     approval_mode=approval_mode, version=1))
    else:
        conn.execute(update(user_preferences).where(
            user_preferences.c.org_id == org_id, user_preferences.c.principal_id == principal_id,
            user_preferences.c.version == current.version,
        ).values(approval_mode=approval_mode, version=current.version + 1, updated_at=func.now()))
    return load_preferences(conn, org_id, principal_id)


def org_auto_mode_disabled(conn, org_id: str) -> bool:
    return bool(current_model_settings(conn, org_id).auto_mode_disabled)


def effective_approval_mode(conn, org_id: str, principal_id: str) -> ApprovalMode:
    """Chế độ pin cho request mới của người này."""
    if org_auto_mode_disabled(conn, org_id):
        return "plan_first"
    return load_preferences(conn, org_id, principal_id).approval_mode
