"""Artifact, bố cục và trạng thái artifact của workspace theo người (Spec 068 §1, tên theo Spec 084): đọc/ghi các bảng
`artifacts`, `artifact_versions`, `artifact_states`, `artifact_data` và `workspace_layouts`.

Repository thuần (không kiểm quyền): caller (`task_services.workspace`) đã authorize và giữ transaction. Version của thẻ
bất biến (trigger DB); bố cục và state dùng `version` + `expected_version` (caller khóa dòng bằng `lock=True` rồi so).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, and_, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from persistence.schema import (
    artifact_data, artifact_states, artifact_versions, artifacts, workspace_layouts,
)

_W, _V = artifacts, artifact_versions
ARTIFACT_COLUMNS = (
    _W.c.artifact_id, _W.c.owner_principal_id, _W.c.current_version, _W.c.title.label("custom_title"), _W.c.archived_at,
    _W.c.created_at, _W.c.updated_at, _V.c.title.label("version_title"), _V.c.html_sha256, _V.c.size_bytes,
    _V.c.source_kind, _V.c.source_file_id, _V.c.source_conversation_id, _V.c.source_run_id, _V.c.agent_id, _V.c.prompt,
    _V.c.data_sources, _V.c.created_at.label("version_created_at"),
)


def new_artifact_id() -> str:
    # Tiền tố `wg_` giữ từ trước Spec 084: id nằm trong ref bố cục đã lưu (`user:wg_…`), là chuỗi mờ.
    return f"wg_{uuid.uuid4().hex}"


def lock_owner(conn: Connection, org_id: str, owner_id: str) -> None:
    """Serialize thao tác tạo/khôi phục artifact của một người (trần số artifact) trong transaction hiện tại."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"workspace:{org_id}:{owner_id}"})


def artifact_rows(conn: Connection, org_id: str, owner_id: str, *, artifact_id: str | None = None,
                include_archived: bool = False, lock: bool = False) -> list[dict[str, Any]]:
    """Artifact của chính `owner_id` kèm version hiện hành, mới cập nhật trước."""
    query = select(*ARTIFACT_COLUMNS).join(_V, and_(_V.c.org_id == _W.c.org_id, _V.c.artifact_id == _W.c.artifact_id,
                                                  _V.c.version == _W.c.current_version)).where(
        _W.c.org_id == org_id, _W.c.owner_principal_id == owner_id)
    if artifact_id is not None:
        query = query.where(_W.c.artifact_id == artifact_id)
    if not include_archived:
        query = query.where(_W.c.archived_at.is_(None))
    query = query.order_by(_W.c.updated_at.desc(), _W.c.artifact_id)
    if lock:
        query = query.with_for_update(of=_W)
    return [dict(row) for row in conn.execute(query).mappings()]


def count_active(conn: Connection, org_id: str, owner_id: str) -> int:
    return conn.execute(select(func.count()).select_from(_W).where(
        _W.c.org_id == org_id, _W.c.owner_principal_id == owner_id, _W.c.archived_at.is_(None))).scalar_one()


def find_by_source_file(conn: Connection, org_id: str, owner_id: str, file_id: str) -> str | None:
    """Artifact chưa lưu trữ có version hiện hành dựng từ đúng file này (ghim lại cùng file không tạo artifact mới)."""
    return conn.execute(select(_W.c.artifact_id).join(_V, and_(
        _V.c.org_id == _W.c.org_id, _V.c.artifact_id == _W.c.artifact_id, _V.c.version == _W.c.current_version)).where(
        _W.c.org_id == org_id, _W.c.owner_principal_id == owner_id, _W.c.archived_at.is_(None),
        _V.c.source_file_id == file_id).limit(1)).scalar_one_or_none()


@dataclass(frozen=True)
class VersionSource:
    """Nguồn của một version (chỉ để truy nguồn, không foreign key)."""

    kind: str
    file_id: str | None
    conversation_id: str | None
    run_id: str | None
    agent_id: str | None
    prompt: str | None


def insert_artifact(conn: Connection, *, org_id: str, owner_id: str, artifact_id: str) -> None:
    conn.execute(insert(_W).values(org_id=org_id, artifact_id=artifact_id, owner_principal_id=owner_id, current_version=1))


def insert_version(conn: Connection, *, org_id: str, artifact_id: str, version: int, title: str, sha256: str,
                   size_bytes: int, source: VersionSource, created_by: str,
                   data_sources: list[dict[str, Any]] | None = None) -> None:
    """`data_sources` (Spec 068 §7): công thức lấy số `[{key, agent_id, tool_id, args}]` của version; bất biến như cả dòng."""
    conn.execute(insert(_V).values(
        org_id=org_id, artifact_id=artifact_id, version=version, title=title, html_sha256=sha256, size_bytes=size_bytes,
        source_kind=source.kind, source_file_id=source.file_id, source_conversation_id=source.conversation_id,
        source_run_id=source.run_id, agent_id=source.agent_id, prompt=source.prompt, created_by=created_by,
        data_sources=data_sources or None))


def version_count(conn: Connection, org_id: str, artifact_id: str) -> int:
    return conn.execute(select(func.count()).select_from(_V).where(
        _V.c.org_id == org_id, _V.c.artifact_id == artifact_id)).scalar_one()


def update_artifact(conn: Connection, org_id: str, artifact_id: str, **values: Any) -> None:
    conn.execute(update(_W).where(_W.c.org_id == org_id, _W.c.artifact_id == artifact_id).values(
        **values, updated_at=func.now()))


# --- Bố cục ---


@dataclass(frozen=True)
class StoredLayout:
    items: list[dict[str, Any]]
    version: int  # 0 = chưa lưu lần nào (bố cục mặc định)
    updated_at: datetime | None = None


def load_layout(conn: Connection, org_id: str, principal_id: str, *, lock: bool = False) -> StoredLayout | None:
    query = select(workspace_layouts).where(workspace_layouts.c.org_id == org_id,
                                            workspace_layouts.c.principal_id == principal_id)
    row = conn.execute(query.with_for_update() if lock else query).mappings().one_or_none()
    return None if row is None else StoredLayout(list(row["items"]), row["version"], row["updated_at"])


def save_layout(conn: Connection, org_id: str, principal_id: str, items: list[dict[str, Any]],
                current_version: int) -> int | None:
    """Ghi bố cục nếu dòng vẫn ở `current_version` (0 = chưa có dòng); trả version mới, None nếu đã bị ghi trước."""
    if current_version == 0:
        row = conn.execute(pg_insert(workspace_layouts).values(
            org_id=org_id, principal_id=principal_id, items=items, version=1,
        ).on_conflict_do_nothing(index_elements=["org_id", "principal_id"]).returning(workspace_layouts.c.version)).first()
        return None if row is None else row.version
    row = conn.execute(update(workspace_layouts).where(
        workspace_layouts.c.org_id == org_id, workspace_layouts.c.principal_id == principal_id,
        workspace_layouts.c.version == current_version,
    ).values(items=items, version=current_version + 1, updated_at=func.now()).returning(
        workspace_layouts.c.version)).first()
    return None if row is None else row.version


# --- Trạng thái thẻ ---


def load_states(conn: Connection, org_id: str, principal_id: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(select(artifact_states).where(
        artifact_states.c.org_id == org_id, artifact_states.c.principal_id == principal_id)).mappings()]


def load_state(conn: Connection, org_id: str, principal_id: str, ref: str, *, lock: bool = False) -> dict[str, Any] | None:
    query = select(artifact_states).where(
        artifact_states.c.org_id == org_id, artifact_states.c.principal_id == principal_id,
        artifact_states.c.ref == ref)
    row = conn.execute(query.with_for_update() if lock else query).mappings().one_or_none()
    return None if row is None else dict(row)


def save_state(conn: Connection, org_id: str, principal_id: str, ref: str, *, state: Any, artifact_version: str,
               current_version: int) -> int | None:
    """Ghi state nếu dòng vẫn ở `current_version` (0 = chưa có dòng); trả version mới, None nếu đã bị ghi trước."""
    table = artifact_states
    if current_version == 0:
        row = conn.execute(pg_insert(table).values(
            org_id=org_id, principal_id=principal_id, ref=ref, artifact_version=artifact_version, state=state, version=1,
        ).on_conflict_do_nothing(index_elements=["org_id", "principal_id", "ref"]).returning(table.c.version)).first()
        return None if row is None else row.version
    row = conn.execute(update(table).where(
        table.c.org_id == org_id, table.c.principal_id == principal_id, table.c.ref == ref,
        table.c.version == current_version,
    ).values(state=state, artifact_version=artifact_version, version=current_version + 1, updated_at=func.now()).returning(
        table.c.version)).first()
    return None if row is None else row.version


# --- Số liệu làm mới được của thẻ (Spec 068 §7) ---


def load_data(conn: Connection, org_id: str, principal_id: str, ref: str) -> dict[str, Any] | None:
    """Snapshot số liệu của người xem cho một thẻ, kèm `age_seconds` (tuổi của `fetched_at` theo đồng hồ database)."""
    table = artifact_data
    row = conn.execute(select(table, func.extract("epoch", func.now() - table.c.fetched_at).label("age_seconds")).where(
        table.c.org_id == org_id, table.c.principal_id == principal_id, table.c.ref == ref)).mappings().one_or_none()
    return None if row is None else dict(row)


def save_data(conn: Connection, org_id: str, principal_id: str, ref: str, *, artifact_version: str,
              data: dict[str, Any], errors: list[dict[str, Any]], fetched_at: datetime | None = None) -> datetime:
    """Ghi đè snapshot (không giữ lịch sử); trả `fetched_at`. `fetched_at` None = bây giờ (có số mới); caller truyền mốc
    cũ khi mọi nguồn lỗi (số vẫn là số của lần lấy trước, chỉ `errors` đổi)."""
    table = artifact_data
    values = {"artifact_version": artifact_version, "data": data, "errors": errors,
              "fetched_at": fetched_at if fetched_at is not None else func.now()}
    return conn.execute(pg_insert(table).values(org_id=org_id, principal_id=principal_id, ref=ref, **values)
                        .on_conflict_do_update(index_elements=["org_id", "principal_id", "ref"], set_=values)
                        .returning(table.c.fetched_at)).scalar_one()
