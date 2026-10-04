"""Nguồn của message theo agent (Spec 040): nguồn agent của message tự dẫn và nguồn do agent con thu thập.

`messages.source_refs` của run cha là lineage để kiểm lại quyền nguồn ở lần đọc sau (`PgRunStore._publish_message`):
gồm SourceRef trong output của chính run và **mọi** SourceRef trong kết quả của các agent con
(`assignments.result` có `parent_run_id` = run, kể cả `tool_results` con chưa dẫn). Hội thoại chính chỉ hiện nguồn của
agent gốc; nguồn con nằm ở trao đổi giữa agent của nó (Spec 037). Phân biệt lúc đọc, không thêm cột, không đổi lineage:

- nguồn con = source_id có trong `assignments.result` của run con trực tiếp;
- nguồn tự dẫn = source_id run tự cite trong `runs.output` (`report.source_refs`, `observations/hypotheses[].source_refs`,
  `citations`, SourceRef trong output). Nguồn con mà run cha cite lại vẫn là nguồn của run cha.

`child_source_ids` = nguồn con mà run không tự dẫn. Message của run không giao việc có danh sách rỗng.
"""

from typing import Any

from sqlalchemy import select

from domain.sources import SOURCE_VIEWS_KEY
from persistence.schema import assignments, runs

# Cùng hình dạng SourceRef mà `_publish_message` gom vào lineage.
_SOURCE_KEYS = {"source_id", "provider", "connection_ref", "access_ref"}
_CITATION_KEYS = {"source_refs", "citations"}


def source_ref_dicts(value: Any) -> dict[str, dict[str, Any]]:
    """Mọi SourceRef (dict) trong một giá trị JSON, theo `source_id`, giữ thứ tự gặp đầu tiên."""
    found: dict[str, dict[str, Any]] = {}

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            if _SOURCE_KEYS <= item.keys():
                found.setdefault(item["source_id"], item)
                return
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(value)
    return found


def cited_source_ids(output: Any) -> set[str]:
    """Source ID run tự dẫn trong output: SourceRef và danh sách ID dưới khóa `source_refs`/`citations`."""
    cited: set[str] = set()

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            if _SOURCE_KEYS <= item.keys():
                cited.add(item["source_id"])
                return
            for key, child in item.items():
                if key == SOURCE_VIEWS_KEY:
                    continue  # nguồn hiển thị (gồm cả nguồn con nằm dưới báo cáo), không phải nguồn run tự dẫn
                if key in _CITATION_KEYS and isinstance(child, list):
                    cited.update(entry for entry in child if isinstance(entry, str))
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    walk(output)
    return cited


def mark_child_sources(conn, org_id: str, rows: list[dict[str, Any]]) -> None:
    """Gắn `child_source_ids` cho từng message (đã qua kiểm quyền nguồn): nguồn con mà agent của message không tự dẫn."""
    for row in rows:
        row["child_source_ids"] = []
    run_ids = {row["run_id"] for row in rows if row.get("run_id") and row.get("source_refs")}
    if not run_ids:
        return
    child_ids: dict[str, set[str]] = {}
    for parent_run_id, result in conn.execute(select(assignments.c.parent_run_id, assignments.c.result).where(
            assignments.c.org_id == org_id, assignments.c.parent_run_id.in_(run_ids))).all():
        child_ids.setdefault(parent_run_id, set()).update(source_ref_dicts(result or {}))
    if not child_ids:
        return
    cited = {run_id: cited_source_ids(output or {}) for run_id, output in conn.execute(
        select(runs.c.run_id, runs.c.output).where(runs.c.org_id == org_id, runs.c.run_id.in_(child_ids))).all()}
    for row in rows:
        from_children = child_ids.get(row.get("run_id") or "")
        if not from_children:
            continue
        own = cited.get(row["run_id"], set())
        row["child_source_ids"] = list(dict.fromkeys(
            source["source_id"] for source in row.get("source_refs") or []
            if source["source_id"] in from_children and source["source_id"] not in own))
