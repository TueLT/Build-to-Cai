"""Thiết lập của tổ chức (Spec 177 §3): múi giờ, giờ làm việc, ngày làm việc, hạn duyệt ở Cài đặt › Tổ chức.

- Quyền: chỉ ở org gốc (gọi từ space → 403 `org_settings_root_only`, space dùng giá trị của org gốc), rồi như thiết lập
  duyệt của tổ chức (`agent.configure` trên mọi agent, `ApprovalRuleServices._org_admin`).
- Đọc: giá trị hiệu lực, mặc định trong code, trường nào đang theo mặc định, `version` (0 = chưa có dòng).
- Lưu: `expected_version` (lệch → 409); trường không gửi = giữ, gửi `null` = về mặc định; giá trị sai → 422
  `invalid_org_setting` kèm tên trường. Audit `org_settings.updated` ghi tên trường đổi, không ghi giá trị cũ.
"""
from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, insert, select, update

from api.errors import ApiError
from domain.canonical import content_digest
from persistence import org_settings as store
from persistence.audit import append_audit
from persistence.orgs import root_org
from persistence.schema import org_settings
from runtime_config import (
    APPROVAL_TTL_HOURS_MAX, DEFAULT_APPROVAL_TTL_HOURS, DEFAULT_ORG_TIMEZONE, DEFAULT_WORKDAY_END, DEFAULT_WORKDAY_START,
    DEFAULT_WORKDAYS, ConfigurationError, clock_minutes,
)
from task_services.platform import Conflict, Denied, PlatformServices

DEFAULTS: dict[str, Any] = {"timezone": DEFAULT_ORG_TIMEZONE, "workday_start": DEFAULT_WORKDAY_START,
                            "workday_end": DEFAULT_WORKDAY_END, "workdays": list(DEFAULT_WORKDAYS),
                            "approval_ttl_hours": DEFAULT_APPROVAL_TTL_HOURS}
ROOT_ONLY = "org_settings_root_only"


def _invalid(field: str, message: str) -> ApiError:
    return ApiError(422, "invalid_org_setting", f"{field}: {message}")


def _clean(field: str, value: Any) -> Any:
    """Giá trị đã chuẩn hóa để lưu; None = về mặc định."""
    if value is None:
        return None
    if field == "timezone":
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise _invalid(field, "phải là múi giờ IANA (vd Asia/Ho_Chi_Minh)") from None
        return value
    if field in ("workday_start", "workday_end"):
        try:
            clock_minutes(field, value)
        except ConfigurationError:
            raise _invalid(field, "phải có dạng HH:MM (24 giờ)") from None
        return value
    if field == "workdays":
        days = sorted(set(value))
        if not days or not set(days) <= set(range(1, 8)):
            raise _invalid(field, "phải là ít nhất một ngày trong 1..7 (1 = thứ Hai)")
        return days
    if not 1 <= value <= APPROVAL_TTL_HOURS_MAX:
        raise _invalid(field, f"phải trong khoảng 1..{APPROVAL_TTL_HOURS_MAX} giờ")
    return value


def _view(values: Mapping[str, Any], version: int) -> dict[str, Any]:
    stored = {key: list(value) if key == "workdays" else value for key, value in values.items()}
    return {**DEFAULTS, **stored, "defaults": DEFAULTS, "using_defaults": [key for key in DEFAULTS if key not in values],
            "version": version}


class OrgSettingsServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def _admin(self, caller: str, digest: dict[str, Any]):
        """Org gốc trước (space → `org_settings_root_only`), rồi quyền như `ApprovalRuleServices._org_admin`."""
        from task_services.model_settings import ModelSettingsServices

        context = self.services.viewer(caller)
        with self.engine.connect() as conn:
            if root_org(conn, context.org_id) != context.org_id:
                raise Denied(ROOT_ONLY)
        ModelSettingsServices(self.services)._authorize_all(context, content_digest({**digest, "requester": caller}))
        return context

    def can_manage(self, caller: str) -> bool:
        """Probe có audit cho `GET /me/access` (cờ `org_settings`)."""
        try:
            self._admin(caller, {"operation": "org_settings.read"})
        except Denied:
            return False
        return True

    def get(self, caller: str) -> dict[str, Any]:
        context = self._admin(caller, {"operation": "org_settings.read"})
        with self.engine.connect() as conn:
            _, values, version = store.read(conn, context.org_id)
        return _view(values, version)

    def save(self, caller: str, *, expected_version: int, changes: Mapping[str, Any]) -> dict[str, Any]:
        context = self._admin(caller, {"operation": "org_settings.update", "expected_version": expected_version,
                                       **changes})
        cleaned = {field: _clean(field, value) for field, value in changes.items()}
        org = context.org_id
        with self.engine.begin() as conn:
            current = conn.execute(select(org_settings).where(org_settings.c.org_id == org)
                                   .with_for_update()).one_or_none()
            version = current.version if current is not None else 0
            if version != expected_version:
                raise Conflict("Thiết lập đã được sửa ở nơi khác. Tải lại trước khi lưu.")
            before = {field: getattr(current, field) if current is not None else None for field in DEFAULTS}
            if before["workdays"] is not None:
                before["workdays"] = sorted(before["workdays"])
            after = {**before, **cleaned}
            start = after["workday_start"] or DEFAULT_WORKDAY_START
            end = after["workday_end"] or DEFAULT_WORKDAY_END
            if clock_minutes("workday_start", start) >= clock_minutes("workday_end", end):
                raise _invalid("workday_start", "giờ bắt đầu phải trước giờ kết thúc")
            changed = [field for field in DEFAULTS if after[field] != before[field]]
            if changed:
                if current is None:
                    conn.execute(insert(org_settings).values(org_id=org, updated_by=caller, **after))
                else:
                    conn.execute(update(org_settings).where(org_settings.c.org_id == org).values(
                        **after, version=version + 1, updated_by=caller, updated_at=func.now()))
                version += 1
                append_audit(conn, org_id=org, actor_id=caller, event="org_settings.updated",
                             resource_type="org_settings", resource_id=org, decision="allow",
                             reason_code=",".join(changed))
            _, values, _ = store.read(conn, org)
        store.forget()
        return _view(values, version)
