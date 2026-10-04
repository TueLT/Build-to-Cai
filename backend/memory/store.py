"""Truy cập DB của memory agent (F16): `memory_files` + `memory_file_revisions`.

Mỗi agent có đúng một file (path hằng `MEMORY_PATH`) nhưng bảng vẫn giữ cột `path` (khóa cũ của
migration 0051, revision citable theo path). Store không biết gì về ngữ nghĩa lệnh (view/append…):
nhận trạng thái content đã tính sẵn và ghi nguyên tử trong transaction của caller. Mọi hàm nhận
`conn` (pattern `persistence.agent_pins`).
"""

import hashlib

from sqlalchemy import delete as sa_delete, func, insert, select, update

from persistence.schema import memory_file_revisions, memory_files

# Tên operation bị CHECK constraint của migration 0051 giới hạn; `append` ghi sổ là `insert`
# (nối vào cuối), `replace` ghi sổ là `str_replace`.
OPERATIONS = ("create", "str_replace", "insert", "delete", "rename")


def read(conn, org_id: str, agent_id: str, path: str) -> dict | None:
    """Nội dung hiện hành của memory; None khi chưa từng được tạo."""
    row = conn.execute(
        select(memory_files.c.revision, memory_files.c.content, memory_files.c.content_sha256,
               memory_files.c.size_bytes, memory_files.c.updated_at)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id,
               memory_files.c.path == path)).first()
    if row is None:
        return None
    return {"path": path, "revision": row.revision, "content": row.content, "sha256": row.content_sha256,
            "size_bytes": row.size_bytes, "updated_at": row.updated_at}


def _next_revision(conn, org_id: str, agent_id: str, path: str) -> int:
    current = conn.execute(
        select(memory_file_revisions.c.revision)
        .where(memory_file_revisions.c.org_id == org_id, memory_file_revisions.c.agent_id == agent_id,
               memory_file_revisions.c.path == path)
        .order_by(memory_file_revisions.c.revision.desc()).limit(1)).scalar()
    return (current or 0) + 1


def _digest(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _record(conn, org_id: str, agent_id: str, path: str, *, operation: str, content: str | None,
            run_id: str | None, edited_by: str | None) -> int:
    revision = _next_revision(conn, org_id, agent_id, path)
    sha256 = _digest(content) if content is not None else None
    conn.execute(insert(memory_file_revisions), [{
        "org_id": org_id, "agent_id": agent_id, "path": path, "revision": revision, "operation": operation,
        "content": content, "content_sha256": sha256,
        "size_bytes": len(content.encode()) if content is not None else None,
        "run_id": run_id, "edited_by": edited_by,
    }])
    return revision


def _upsert_file(conn, org_id: str, agent_id: str, path: str, content: str, revision: int) -> None:
    sha256 = _digest(content)
    values = {"revision": revision, "content": content, "content_sha256": sha256,
              "size_bytes": len(content.encode())}
    # Cập nhật trước; chưa có dòng (lần ghi đầu) thì insert. `updated_at` do server DB gán khi update;
    # insert dùng server_default.
    updated = conn.execute(
        update(memory_files)
        .where(memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id, memory_files.c.path == path)
        .values(**values, updated_at=func.now()))
    if updated.rowcount == 0:
        conn.execute(insert(memory_files), [{"org_id": org_id, "agent_id": agent_id, "path": path, **values}])


def write(conn, org_id: str, agent_id: str, path: str, content: str, *, operation: str,
          run_id: str | None = None, edited_by: str | None = None) -> int:
    """Ghi đè nguyên vẹn memory (create/str_replace/insert đều quy về content mới); trả revision mới."""
    revision = _record(conn, org_id, agent_id, path, operation=operation, content=content,
                       run_id=run_id, edited_by=edited_by)
    _upsert_file(conn, org_id, agent_id, path, content, revision)
    return revision


def delete(conn, org_id: str, agent_id: str, *, path: str,
           run_id: str | None = None, edited_by: str | None = None) -> bool:
    """Xóa memory (chỉ dùng cho reset của người qua API: file được `ensure_memory` tạo lại ngay);
    True khi có file bị xóa."""
    if read(conn, org_id, agent_id, path) is None:
        return False
    _record(conn, org_id, agent_id, path, operation="delete", content=None, run_id=run_id, edited_by=edited_by)
    conn.execute(sa_delete(memory_files).where(
        memory_files.c.org_id == org_id, memory_files.c.agent_id == agent_id,
        memory_files.c.path == path))
    return True
