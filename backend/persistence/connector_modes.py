"""Chế độ tài khoản của connector theo org (Spec 175 §2): đọc và ghi `org_connector_modes` của org gốc.

Chế độ thuộc org gốc (cùng chỗ với tài khoản, Spec 087 §8); space đọc chế độ của org gốc. Không có dòng → mặc định của
danh mục (`DirectoryEntry.default_mode`). Chế độ hiệu lực của một lời gọi do `DirectoryEntry.mode_for` quyết; gateway đọc
mỗi lời gọi (không cache, như trạng thái tài khoản).
"""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, select

from persistence.orgs import root_org
from persistence.schema import org_connector_modes


@dataclass(frozen=True)
class StoredMode:
    mode: str
    version: int


def stored_modes(conn: Connection, org_id: str) -> dict[str, StoredMode]:
    """connector_id → chế độ đã chọn của org gốc của `org_id`."""
    root = root_org(conn, org_id)
    c = org_connector_modes.c
    return {row.connector_id: StoredMode(row.mode, row.version)
            for row in conn.execute(select(c.connector_id, c.mode, c.version).where(c.org_id == root))}


def stored_mode(conn: Connection, org_id: str, connector_id: str) -> StoredMode | None:
    return stored_modes(conn, org_id).get(connector_id)


def mode_reader(engine: Engine, org_id: str) -> Callable[[str], str | None]:
    """connector_id → chế độ đã chọn của org gốc (None = chưa chọn), cho gateway tool (Spec 175 §3)."""

    def mode_of(connector_id: str) -> str | None:
        with engine.connect() as conn:
            found = stored_mode(conn, org_id, connector_id)
        return found.mode if found is not None else None

    return mode_of
