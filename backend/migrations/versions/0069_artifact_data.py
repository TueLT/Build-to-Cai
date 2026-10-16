"""Chuyển dữ liệu đã lưu sang tên artifact (Spec 084 Q6: chuyển hết sang tên mới, không giữ hai tên song song).

Nâng (chỉ dòng mang tên cũ; dòng khác giữ nguyên, kể cả digest):
- `template_versions` (mọi version, để rollback/export version cũ vẫn chạy): key `widgets` → `artifacts`; trong mọi key và
  chuỗi, định danh đổi theo `_TOKENS` (tool `widget_render`, `widget_key`, mã lỗi, skill `rendering-widgets`, đuôi
  `.widget.html`, dòng đầu `<!--cai-widget`) và đường dẫn `widgets/<key>.artifact.html` → `artifacts/…`. Chữ thường ("thẻ
  widget") không đổi. `digest` tính lại như `template.loader.template_digest`.
- `run_config_snapshots` (cấu hình run đã pin): đổi như trên, `template.digest` theo digest mới của version đã pin;
  `config_version` (digest của snapshot, `RuntimeSnapshot.version`) tính lại ở cả `run_config_snapshots` và `runs`, để run
  đang chờ (duyệt, trả lời) chạy tiếp được.
- `artifact_versions.source_kind` `widget_render` → `artifact_render`; CHECK chỉ còn `artifact_render`.
- `conversation_files.name` `*.widget.html` → `*.artifact.html`.
- `assignments.result` (kết quả nhánh con, `ChildResult`): key `artifacts` → `files` (Spec 084 Q3); trong `tool_results`,
  `tool_id` và mã lỗi theo tên mới.

Trigger bất biến của `template_versions`, `run_config_snapshots`, `artifact_versions` tắt trong lúc đổi (đổi tên, không đổi
nghĩa) rồi bật lại.

Giữ nguyên văn:
- Byte file (kho blob theo sha256; citation kiểm sha256): file cũ vẫn mang dòng đầu `<!--cai-widget`, nên
  `parse_artifact_header` và web đọc cả hai dòng đầu.
- Lịch sử ghi lại điều đã xảy ra: audit, decisions, run_steps, tin nhắn và output run, evidence, lần chạy sandbox, `run_files`.
- Nội dung người hay agent tự viết: memory, routine, ticket, tóm tắt hội thoại.
- State checkpoint LangGraph của run đang dở (PostgresSaver tự quản lý, nhị phân): `ChildResult` vẫn đọc key `artifacts`.

Hạ cấp đổi ngược đúng các chỗ trên (CHECK `source_kind` về như 0068: nhận cả hai). File dựng sau khi nâng mang dòng đầu
`<!--cai-artifact` mà code cũ không đọc được tiêu đề.
"""
import json
import re
from typing import Any

from alembic import op
from sqlalchemy import text

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None

# (tên cũ, tên mới): định danh trong cấu hình đã lưu, không phải chữ thường.
_TOKENS = (
    ("widget_render", "artifact_render"),
    ("widget_key", "artifact_key"),
    ("widget_data_invalid", "artifact_data_invalid"),
    ("widget_not_found", "artifact_not_found"),
    ("rendering-widgets", "rendering-artifacts"),
    (".widget.html", ".artifact.html"),
    ("<!--cai-widget ", "<!--cai-artifact "),
)
_KEY = r"[a-z0-9][a-z0-9-]{0,62}"


class _Rename:
    """Một chiều đổi tên: `forward` = cũ → mới (nâng), ngược lại khi hạ cấp."""

    def __init__(self, forward: bool) -> None:
        self.tokens = _TOKENS if forward else tuple((new, old) for old, new in _TOKENS)
        self.ids = dict(self.tokens)
        self.folder = ("widgets", "artifacts") if forward else ("artifacts", "widgets")
        self.child_files = ("artifacts", "files") if forward else ("files", "artifacts")
        self.marker = "%widget%" if forward else "%artifact%"
        suffix = ".artifact.html" if forward else ".widget.html"  # đuôi sau khi đã đổi
        self._path = re.compile(rf"(?<![\w-]){self.folder[0]}/(?={_KEY}{re.escape(suffix)})")

    def text(self, value: str) -> str:
        for old, new in self.tokens:
            value = value.replace(old, new)
        return self._path.sub(f"{self.folder[1]}/", value)

    def json(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {self.text(key): self.json(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.json(item) for item in value]
        return self.text(value) if isinstance(value, str) else value


def _digest(value: Any) -> str:
    from domain.canonical import content_digest  # cùng hàm với `template_digest` / `RuntimeSnapshot.version`

    return content_digest(value)


def _templates(conn, rename: _Rename) -> dict[tuple[str, int], tuple[str, str]]:
    """Đổi nội dung mọi Template version mang tên cũ; trả (org, version) → (digest cũ, digest mới)."""
    changed: dict[tuple[str, int], tuple[str, str]] = {}
    rows = conn.execute(text("SELECT org_id, version, digest, content FROM template_versions "
                             "WHERE content::text LIKE :marker"), {"marker": rename.marker}).all()
    for row in rows:
        content = rename.json(row.content)
        old, new = rename.folder
        if isinstance(content, dict) and old in content:
            content[new] = content.pop(old)
        if content == row.content:
            continue
        digest = _digest(content)
        conn.execute(text("UPDATE template_versions SET content = CAST(:content AS jsonb), digest = :digest "
                          "WHERE org_id = :org AND version = :version"),
                     {"content": json.dumps(content, ensure_ascii=False), "digest": digest, "org": row.org_id,
                      "version": row.version})
        changed[(row.org_id, row.version)] = (row.digest, digest)
    return changed


def _snapshots(conn, rename: _Rename, templates: dict[tuple[str, int], tuple[str, str]]) -> None:
    """Cấu hình run đã pin: đổi tên, trỏ digest mới của Template version đã pin, tính lại `config_version`."""
    rows = conn.execute(text("SELECT run_id, org_id, config_version, snapshot FROM run_config_snapshots "
                             "WHERE snapshot::text LIKE :marker OR snapshot -> 'template' ->> 'digest' = ANY(CAST(:digests AS text[]))"),
                        {"marker": rename.marker, "digests": [old for old, _ in templates.values()]}).all()
    for row in rows:
        snapshot = rename.json(row.snapshot)
        pin = snapshot.get("template") if isinstance(snapshot, dict) else None
        if isinstance(pin, dict):
            old, new = templates.get((pin.get("org_id"), pin.get("version")), (None, None))
            if pin.get("digest") == old:
                pin["digest"] = new
        if snapshot == row.snapshot:
            continue
        version = _digest(snapshot)
        values = {"snapshot": json.dumps(snapshot, ensure_ascii=False), "version": version, "previous": row.config_version,
                  "run": row.run_id, "org": row.org_id}
        conn.execute(text("UPDATE run_config_snapshots SET snapshot = CAST(:snapshot AS jsonb), config_version = :version "
                          "WHERE run_id = :run AND org_id = :org"), values)
        conn.execute(text("UPDATE runs SET config_version = :version "
                          "WHERE run_id = :run AND org_id = :org AND config_version = :previous"), values)


def _child_results(conn, rename: _Rename) -> None:
    """Kết quả nhánh con: key danh sách file của cây con, `tool_id` và mã lỗi của `tool_results`."""
    old, new = rename.child_files
    conn.execute(text(f"UPDATE assignments SET result = (result - '{old}') || jsonb_build_object('{new}', result -> '{old}') "
                      f"WHERE jsonb_typeof(result) = 'object' AND result ? '{old}'"))
    rows = conn.execute(text("SELECT assignment_id, org_id, result FROM assignments "
                             "WHERE jsonb_typeof(result) = 'object' AND result -> 'tool_results' IS NOT NULL "
                             "AND (result -> 'tool_results')::text LIKE :marker"), {"marker": rename.marker}).all()
    for row in rows:
        result = row.result
        changed = False
        for item in result.get("tool_results") or []:
            if not isinstance(item, dict):
                continue
            if item.get("tool_id") in rename.ids:
                item["tool_id"] = rename.ids[item["tool_id"]]
                changed = True
            error = item.get("error")
            if isinstance(error, dict) and error.get("code") in rename.ids:
                error["code"] = rename.ids[error["code"]]
                changed = True
        if changed:
            conn.execute(text("UPDATE assignments SET result = CAST(:result AS jsonb) "
                              "WHERE assignment_id = :id AND org_id = :org"),
                         {"result": json.dumps(result, ensure_ascii=False), "id": row.assignment_id, "org": row.org_id})


def _file_names(rename: _Rename) -> None:
    old, new = (".widget.html", ".artifact.html") if rename.folder[0] == "widgets" else (".artifact.html", ".widget.html")
    op.execute(f"UPDATE conversation_files SET name = left(name, -{len(old)}) || '{new}' WHERE name LIKE '%{old}'")


def _migrate(rename: _Rename) -> None:
    conn = op.get_bind()
    op.execute("ALTER TABLE template_versions DISABLE TRIGGER template_versions_immutable")
    op.execute("ALTER TABLE run_config_snapshots DISABLE TRIGGER run_config_immutable")
    templates = _templates(conn, rename)
    _snapshots(conn, rename, templates)
    op.execute("ALTER TABLE run_config_snapshots ENABLE TRIGGER run_config_immutable")
    op.execute("ALTER TABLE template_versions ENABLE TRIGGER template_versions_immutable")
    _file_names(rename)
    _child_results(conn, rename)


def upgrade():
    _migrate(_Rename(forward=True))
    op.execute("ALTER TABLE artifact_versions DISABLE TRIGGER artifact_versions_immutable")
    op.execute("UPDATE artifact_versions SET source_kind = 'artifact_render' WHERE source_kind = 'widget_render'")
    op.execute("ALTER TABLE artifact_versions ENABLE TRIGGER artifact_versions_immutable")
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT ck_artifact_versions_source_kind")
    op.execute("ALTER TABLE artifact_versions ADD CONSTRAINT ck_artifact_versions_source_kind "
               "CHECK (source_kind IN ('artifact_render'))")


def downgrade():
    op.execute("ALTER TABLE artifact_versions DROP CONSTRAINT ck_artifact_versions_source_kind")
    op.execute("ALTER TABLE artifact_versions ADD CONSTRAINT ck_artifact_versions_source_kind "
               "CHECK (source_kind IN ('artifact_render', 'widget_render'))")
    _migrate(_Rename(forward=False))
