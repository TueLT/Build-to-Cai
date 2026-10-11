"""Truy cập DB của kho memory (F16): `memory_files` + `memory_file_revisions`.

Store không biết gì về ngữ nghĩa lệnh (view/str_replace…): nhận trạng thái content đã tính sẵn và ghi
nguyên tử trong transaction của caller. Mọi hàm nhận `conn` (pattern `persistence.agent_pins`).

Spec 063 §3 (C6): mọi hàm nhận `owner` — '' = kho chung của agent (`/memories/shared/…`), principal_id = kho riêng của
người đó (`/memories/user/…`). Caller (service) quyết định owner theo path và requester; store chỉ lọc theo cột.
"""

import hashlib

from sqlalchemy import delete as sa_delete, func, insert, select, update

from persistence.schema import memory_file_revisions, memory_files

OPERATIONS = ("create", "str_replace", "insert", "delete", "rename")


def list_files(conn, org_id: str, agent_id: str, owner: str) -> list[dict]:
    """Mọi file đang tồn tại của kho, sắp theo path: `{path, revision, size_bytes, updated_at}`."""
    rows = conn.execute(
        select(memory_files.c.path, memory_files.c.revision, memory_files.c.size_bytes, memory_files.c.updated_at)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.owner_id == owner)
        .order_by(memory_files.c.path)).all()
    return [{"path": row.path, "revision": row.revision, "size_bytes": row.size_bytes,
             "updated_at": row.updated_at} for row in rows]


def read(conn, org_id: str, agent_id: str, owner: str, path: str) -> dict | None:
    """Nội dung hiện hành của một file; None khi không tồn tại."""
    row = conn.execute(
        select(memory_files.c.revision, memory_files.c.content, memory_files.c.content_sha256,
               memory_files.c.size_bytes, memory_files.c.updated_at)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.owner_id == owner,
               memory_files.c.path == path)).first()
    if row is None:
        return None
    return {"path": path, "revision": row.revision, "content": row.content, "sha256": row.content_sha256,
            "size_bytes": row.size_bytes, "updated_at": row.updated_at}


def total_chars(conn, org_id: str, agent_id: str, owner: str) -> int:
    """Tổng ký tự đang giữ của kho (để áp trần tổng); kho nhỏ (trần ~1MB) nên quét được."""
    rows = conn.execute(
        select(memory_files.c.content)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.owner_id == owner)).all()
    return sum(len(row.content) for row in rows)


def _next_revision(conn, org_id: str, agent_id: str, owner: str, path: str) -> int:
    current = conn.execute(
        select(memory_file_revisions.c.revision)
        .where(memory_file_revisions.c.org_id == org_id, memory_file_revisions.c.agent_id == agent_id, memory_file_revisions.c.owner_id == owner,
               memory_file_revisions.c.path == path)
        .order_by(memory_file_revisions.c.revision.desc()).limit(1)).scalar()
    return (current or 0) + 1


def _digest(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _record(conn, org_id: str, agent_id: str, owner: str, path: str, *, operation: str, content: str | None,
            run_id: str | None, edited_by: str | None) -> int:
    revision = _next_revision(conn, org_id, agent_id, owner, path)
    sha256 = _digest(content) if content is not None else None
    conn.execute(insert(memory_file_revisions), [{
        "org_id": org_id, "agent_id": agent_id, "owner_id": owner, "path": path, "revision": revision, "operation": operation,
        "content": content, "content_sha256": sha256,
        "size_bytes": len(content.encode()) if content is not None else None,
        "run_id": run_id, "edited_by": edited_by,
    }])
    return revision


def _upsert_file(conn, org_id: str, agent_id: str, owner: str, path: str, content: str, revision: int) -> None:
    sha256 = _digest(content)
    values = {"revision": revision, "content": content, "content_sha256": sha256,
              "size_bytes": len(content.encode())}
    # Cập nhật trước; chưa có dòng (lần ghi đầu) thì insert. `updated_at` do server DB gán khi update;
    # insert dùng server_default.
    updated = conn.execute(
        update(memory_files)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.owner_id == owner, memory_files.c.path == path)
        .values(**values, updated_at=func.now()))
    if updated.rowcount == 0:
        conn.execute(insert(memory_files), [{"org_id": org_id, "agent_id": agent_id, "owner_id": owner, "path": path, **values}])


def write(conn, org_id: str, agent_id: str, owner: str, path: str, content: str, *, operation: str,
          run_id: str | None = None, edited_by: str | None = None) -> int:
    """Ghi đè nguyên vẹn một file (create/str_replace/insert đều quy về content mới); trả revision mới."""
    revision = _record(conn, org_id, agent_id, owner, path, operation=operation, content=content,
                       run_id=run_id, edited_by=edited_by)
    _upsert_file(conn, org_id, agent_id, owner, path, content, revision)
    return revision


def delete(conn, org_id: str, agent_id: str, owner: str, *, path: str | None = None, prefix: str | None = None,
           run_id: str | None = None, edited_by: str | None = None) -> list[str]:
    """Xóa một file (`path`) hoặc cả thư mục ảo (`prefix`, gồm chính nó nếu là file); trả các path đã xóa."""
    if (path is None) == (prefix is None):
        raise ValueError("delete cần đúng một trong path/prefix")
    if prefix is not None:
        rows = list_files(conn, org_id, agent_id, owner)
        targets = [row["path"] for row in rows
                   if row["path"] == prefix or row["path"].startswith(f"{prefix}/")]
    else:
        targets = [path] if read(conn, org_id, agent_id, owner, path or "") is not None else []  # type: ignore[arg-type]
    for target in targets:
        _record(conn, org_id, agent_id, owner, target, operation="delete", content=None, run_id=run_id, edited_by=edited_by)
    if targets:
        conn.execute(sa_delete(memory_files).where(
            memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.owner_id == owner,
            memory_files.c.path.in_(targets)))
    return targets


def rename(conn, org_id: str, agent_id: str, owner: str, old_path: str, new_path: str, *, run_id: str | None = None,
           edited_by: str | None = None) -> list[str]:
    """Di chuyển file hoặc thư mục ảo sang `new_path`; trả các path đích đã ghi (file: 1 phần tử)."""
    rows = list_files(conn, org_id, agent_id, owner)
    targets = [row["path"] for row in rows
               if row["path"] == old_path or row["path"].startswith(f"{old_path}/")]
    moved: list[str] = []
    for source in targets:
        destination = new_path if source == old_path else new_path + source[len(old_path):]
        content = read(conn, org_id, agent_id, owner, source)["content"]
        revision = _record(conn, org_id, agent_id, owner, destination, operation="rename", content=content,
                           run_id=run_id, edited_by=edited_by)
        _upsert_file(conn, org_id, agent_id, owner, destination, content, revision)
        moved.append(destination)
    delete(conn, org_id, agent_id, owner, prefix=old_path, run_id=run_id, edited_by=edited_by)
    return moved
