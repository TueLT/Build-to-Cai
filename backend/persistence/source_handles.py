"""Handle nguồn theo hội thoại trên PostgreSQL (Spec 050 §2–§3, bảng `conversation_source_handles`).

- `PgSourceHandleStore.assign`: gán theo lô **một transaction** mỗi lượt model — đọc handle đã có của các nguồn trong
  context; còn thiếu thì khóa dòng `conversations` (như `_publish_message`), đọc lại, đánh số tiếp `max + 1` theo thứ tự
  xuất hiện, `INSERT … ON CONFLICT DO NOTHING`. Gán lặp là idempotent; không đánh số lại, không xóa. Run con song song cùng
  hội thoại xếp hàng ở khóa dòng nên không sinh trùng số.
- `conversation_handles`: handle đã gán của hội thoại (trần history đếm theo handle thật, Spec 050 §8).
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Engine, func, select, tuple_
from sqlalchemy.dialects.postgresql import insert

from harness.runtime.source_handles import HANDLE_PREFIX, source_key
from persistence.schema import conversation_source_handles as handles_table
from persistence.schema import conversations, runs


def _handles(conn, org_id: str, conversation_id: str, keys: list[tuple[str, str]] | None = None) -> dict[str, str]:
    statement = select(handles_table.c.source_id, handles_table.c.source_version, handles_table.c.handle_no).where(
        handles_table.c.org_id == org_id, handles_table.c.conversation_id == conversation_id)
    if keys is not None:
        if not keys:
            return {}
        statement = statement.where(tuple_(handles_table.c.source_id, handles_table.c.source_version).in_(keys))
    return {source_key(row.source_id, row.source_version): f"{HANDLE_PREFIX}{row.handle_no}"
            for row in conn.execute(statement)}


def conversation_handles(conn, org_id: str, conversation_id: str) -> dict[str, str]:
    """`source_key` → handle đã gán trong hội thoại."""
    return _handles(conn, org_id, conversation_id)


class PgSourceHandleStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def assign(self, run_id: str, sources: Mapping[str, Mapping[str, Any]]) -> dict[str, str] | None:
        """Handle của mọi nguồn trong `sources` (key → SourceRef JSON, theo thứ tự xuất hiện). None = run không thuộc
        hội thoại nào (port đánh số local trong transcript)."""
        with self._engine.begin() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.conversation_id).where(runs.c.run_id == run_id)).first()
            if run is None or run.conversation_id is None:
                return None
            pairs = {key: (str(ref["source_id"]), str(ref.get("source_version", ""))) for key, ref in sources.items()}
            found = _handles(conn, run.org_id, run.conversation_id, list(set(pairs.values())))
            missing = [key for key in pairs if key not in found]
            if missing:
                conn.execute(select(conversations.c.conversation_id).where(
                    conversations.c.org_id == run.org_id, conversations.c.conversation_id == run.conversation_id,
                ).with_for_update()).one()
                found = _handles(conn, run.org_id, run.conversation_id, list(set(pairs.values())))
                missing = [key for key in pairs if key not in found]
            if missing:
                number = (conn.execute(select(func.max(handles_table.c.handle_no)).where(
                    handles_table.c.org_id == run.org_id,
                    handles_table.c.conversation_id == run.conversation_id)).scalar() or 0) + 1
                rows = []
                for offset, key in enumerate(missing):
                    source_id, version = pairs[key]
                    rows.append({"org_id": run.org_id, "conversation_id": run.conversation_id,
                                 "handle_no": number + offset, "source_id": source_id, "source_version": version,
                                 "source_ref": dict(sources[key])})
                conn.execute(insert(handles_table).values(rows).on_conflict_do_nothing())
                found = _handles(conn, run.org_id, run.conversation_id, list(set(pairs.values())))
            return {key: found[key] for key in pairs if key in found}
