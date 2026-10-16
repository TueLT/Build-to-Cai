"""Cây org: org gốc và org con (space) của nó (Spec 087 §1, §6–§7). Chỉ hai cấp.

Org không có dòng trong `orgs` (dữ liệu cũ chưa migrate, test dựng tay) coi là org gốc của chính nó.
"""

from sqlalchemy import Connection, select

from persistence.schema import orgs


def root_org(conn: Connection, org_id: str) -> str:
    parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == org_id)).scalar_one_or_none()
    return parent or org_id


def org_tree(conn: Connection, org_id: str) -> set[str]:
    """Org gốc của `org_id` và mọi org con của org gốc đó."""
    root = root_org(conn, org_id)
    children = conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id == root)).scalars().all()
    return {root, *children}
