"""Tái dùng kết quả tool đọc trong một request (Spec 052 B2): bảng `tool_call_memos` trên PostgreSQL.

Phạm vi = một cây run (`root_run_id`, một request) của một org: run con chạy ở worker khác vẫn thấy memo của anh em. Khóa
(`memo_key`) do gateway tính (tool, manifest đã pin, origin server, args đã chuẩn hóa, phạm vi tài nguyên hiệu lực,
subject); chỉ lưu khi connector khai `data_version` và kết quả gốc `ok`, không bị cắt. Hai lời gọi song song cùng khóa có
thể cùng gọi server (không single-flight); dòng đầu tiên thắng (`ON CONFLICT DO NOTHING`). Dọn khi cây run kết thúc
(`purge_finished_memos`, job của worker leader). Quyền không lưu ở đây: gateway kiểm lại trước khi tra memo.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine, delete, select, text
from sqlalchemy.dialects.postgresql import insert

from persistence.schema import run_files, runs, tool_call_memos
from persistence.tenancy import system_entry

TERMINAL_RUN_STATUSES = ("succeeded", "failed", "cancelled")
_ROOT_OF = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT run_id, org_id FROM chain WHERE parent_run_id IS NULL
    """
)


@dataclass(frozen=True)
class Memo:
    call_id: str
    data_version: str
    result: dict[str, Any]
    file_id: str | None
    # R-03 (`candidates`): khóa memo và file gốc (cột, meta) để gateway xét file có phủ lời gọi mới không.
    memo_key: str = ""
    columns: tuple[str, ...] = ()
    meta: dict[str, Any] | None = field(default=None, compare=False)


class PgToolMemos:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _root(self, conn, run_id: str):
        return conn.execute(_ROOT_OF, {"run_id": run_id}).first()

    def lookup(self, run_id: str, memo_key: str) -> Memo | None:
        with self._engine.connect() as conn:
            root = self._root(conn, run_id)
            if root is None:
                return None
            row = conn.execute(select(tool_call_memos).where(
                tool_call_memos.c.org_id == root.org_id, tool_call_memos.c.root_run_id == root.run_id,
                tool_call_memos.c.memo_key == memo_key)).first()
        if row is None:
            return None
        return Memo(call_id=row.call_id, data_version=row.data_version, result=dict(row.result), file_id=row.file_id)

    def candidates(self, run_id: str, tool_id: str) -> list[Memo]:
        """R-03: memo `result: file` của cùng tool trong cây run (request) — gateway xét file nào phủ lời gọi mới."""
        with self._engine.connect() as conn:
            root = self._root(conn, run_id)
            if root is None:
                return []
            rows = conn.execute(select(tool_call_memos, run_files.c.columns, run_files.c.meta).join(
                run_files, run_files.c.file_id == tool_call_memos.c.file_id).where(
                tool_call_memos.c.org_id == root.org_id, tool_call_memos.c.root_run_id == root.run_id,
                tool_call_memos.c.tool_id == tool_id).order_by(tool_call_memos.c.created_at)).all()
        return [Memo(call_id=row.call_id, data_version=row.data_version, result=dict(row.result), file_id=row.file_id,
                     memo_key=row.memo_key, columns=tuple(row.columns or ()), meta=row.meta) for row in rows]

    def store(self, run_id: str, memo_key: str, *, tool_id: str, call_id: str, data_version: str,
              result: dict[str, Any], file_id: str | None) -> None:
        with self._engine.begin() as conn:
            root = self._root(conn, run_id)
            if root is None:
                return
            conn.execute(insert(tool_call_memos).values(
                org_id=root.org_id, root_run_id=root.run_id, memo_key=memo_key, tool_id=tool_id, call_id=call_id,
                data_version=data_version, result=result, file_id=file_id).on_conflict_do_nothing())


@system_entry("dọn memo tool của run đã xong ở mọi org")
def purge_finished_memos(engine: Engine, batch: int = 500) -> int:
    """Xóa memo của cây run đã kết thúc (memo chỉ có nghĩa trong một request). Trả số dòng đã xóa."""
    finished = select(runs.c.run_id).where(runs.c.org_id == tool_call_memos.c.org_id,
                                           runs.c.run_id == tool_call_memos.c.root_run_id,
                                           runs.c.status.in_(TERMINAL_RUN_STATUSES)).exists()
    with engine.begin() as conn:
        keys = conn.execute(select(tool_call_memos.c.org_id, tool_call_memos.c.root_run_id,
                                   tool_call_memos.c.memo_key).where(finished).limit(batch)).all()
        for org_id, root_run_id, memo_key in keys:
            conn.execute(delete(tool_call_memos).where(
                tool_call_memos.c.org_id == org_id, tool_call_memos.c.root_run_id == root_run_id,
                tool_call_memos.c.memo_key == memo_key))
    return len(keys)
