"""Thiết lập của tổ chức (Spec 177 §3): đọc `org_settings` của org gốc, cache ngắn trong process.

- Chỉ org gốc có dòng; space đọc của org gốc (`root_org`). Cột NULL hoặc không có dòng = mặc định trong code
  (`runtime_config.DEFAULT_*`).
- API và worker gắn nguồn đọc lúc dựng service (`install`): `runtime_config.org_timezone`, `meeting_settings`,
  `approval_ttl` đọc qua đây. Lưu thiết lập (`task_services.org_settings`) xóa cache của process đó; process khác thấy giá
  trị mới sau tối đa `CACHE_SECONDS`.
"""

import threading
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import Connection, Engine, select

from persistence.orgs import root_org
from persistence.schema import org_settings
from persistence.tenancy import tenant_scope
from runtime_config import use_org_settings

CACHE_SECONDS = 30.0
FIELDS = ("timezone", "workday_start", "workday_end", "workdays", "approval_ttl_hours")


def read(conn: Connection, org_id: str) -> tuple[str, dict[str, Any], int]:
    """(org gốc, cột đã đặt, version; 0 = chưa có dòng)."""
    root = root_org(conn, org_id)
    row = conn.execute(select(org_settings).where(org_settings.c.org_id == root)).one_or_none()
    if row is None:
        return root, {}, 0
    values = {name: getattr(row, name) for name in FIELDS if getattr(row, name) is not None}
    if "workdays" in values:
        values["workdays"] = tuple(sorted(values["workdays"]))
    return root, values, row.version


class OrgSettingsCache:
    def __init__(self, engine: Engine, *, ttl: float = CACHE_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._engine = engine
        self._ttl = ttl
        self._clock = clock
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def get(self, org_id: str) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            cached = self._cache.get(org_id)
        if cached is not None and cached[0] > now:
            return dict(cached[1])
        # Lượt worker và request API đã ở phạm vi của org; lệnh quản trị và vòng quét vào phạm vi của org này để đọc.
        with tenant_scope(org_id), self._engine.connect() as conn:
            _, values, _ = read(conn, org_id)
        with self._lock:
            self._cache[org_id] = (now + self._ttl, values)
        return dict(values)

    def forget(self) -> None:
        with self._lock:
            self._cache.clear()


_installed: OrgSettingsCache | None = None


def install(engine: Engine) -> OrgSettingsCache:
    """Gắn nguồn đọc của process (API, worker) vào `runtime_config`; gọi lại với engine khác thì thay nguồn."""
    global _installed
    cache = OrgSettingsCache(engine)
    _installed = cache
    use_org_settings(cache.get)
    return cache


def forget() -> None:
    """Sau khi lưu thiết lập: process này đọc lại ngay ở lần sau."""
    if _installed is not None:
        _installed.forget()
