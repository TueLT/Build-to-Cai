"""Corpus nguồn Google Drive qua kết nối Google của org (Spec 032 §1, connector `workspace_drive`).

- **Nạp** (`WorkspaceDriveLoader`): gọi MCP server Google của deployment (mục danh mục `server_ref`, bearer `auth_ref`
  của mục, header org — token OAuth của org nằm phía server, Spec 018) bằng `drive_list` + `drive_export_text`;
  không dùng refresh token ingestion riêng (`CAI_GOOGLE_INGESTION_*`, cách cũ của connector `google_drive`). Thư mục/
  file của corpus đi trong header thư mục được phép (Spec 032 §2) nên server chỉ trả file trong đó. File loại không
  hỗ trợ (PDF, ảnh…) bị bỏ qua kèm ghi chú; `file_types` (Spec 034) lọc danh sách theo loại trước khi đọc (thư mục phòng
  ban để Docs cạnh Sheets → corpus chỉ lấy Docs); lỗi khác làm lần nạp thất bại trọn vẹn (không lưu nửa chừng).
- **Snapshot** (`CorpusSnapshotStore`, bảng `corpus_snapshots` + `corpus_states`): nội dung đã nạp lưu bất biến theo
  `snapshot_id` (băm nguồn + nội dung: nạp lại không đổi gì thì cùng snapshot). Trạng thái `pending` khi chưa có
  snapshot dùng được (org chưa kết nối Google, thiếu biến thư mục, thư mục trống…) — seed vẫn thành công, agent chạy
  được, context ghi rõ corpus chưa nạp; `ready` trỏ snapshot hiện hành. Làm mới lỗi khi đã có snapshot: giữ snapshot
  cũ, ghi lỗi gần nhất để màn quản trị hiện.
- **Ghim**: request mới ghim `snapshot_id` hiện hành của từng corpus Drive vào snapshot cấu hình của run
  (`RuntimeSnapshot.corpus_snapshots`); run đọc đúng snapshot đó tới khi kết thúc, làm mới không đổi run cũ. Snapshot
  của nguồn cũ (Template đổi `folder_id`…) không được ghim cho run mới.
- **Làm mới** (`refresh_corpus`): route `POST /corpora/{corpus_id}/refresh` (`task_services.corpora`), lệnh seed
  (`template.cli`), vòng tự nạp của worker (`knowledge.corpus_autoload`, Spec 093 §3), hoặc gọi trực tiếp. Corpus `indexed` còn được ingest vào pgvector ngay sau khi lưu snapshot (cần
  embedder); retrieval dùng generation hiện hành như corpus indexed khác (không ghim theo run).
"""

import dataclasses
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Connection, Engine, and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from domain.canonical import canonical_json
from integrations.mcp_client import (
    McpCallError, McpSettings, call_tool, check_egress, connector_settings, remote_error_code, resolve_drive_refs,
    resolve_server, result_text,
)
from integrations.mcp_directory import DirectoryError, load_directory
from knowledge.chunking import Document, clean_heading, corpus_content_hash, document_title
from knowledge.documents import SourceUnavailable
from persistence.orgs import root_org
from persistence.schema import corpus_snapshots, corpus_states
from template.connectors import McpParams, WorkspaceDriveParams
from template.model import Corpus, Template

WORKSPACE_DRIVE = "workspace_drive"
LIST_TOOL = "drive_list"
EXPORT_TOOL = "drive_export_text"
FOLDER_MIME = "application/vnd.google-apps.folder"
DOC_MIME = "application/vnd.google-apps.document"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
TEXT_MIME_PREFIX = "text/"
# Trần (hằng số, đề xuất khởi điểm): số file mỗi corpus, byte response mỗi lời gọi export (toàn văn một file).
MAX_CORPUS_FILES = 100
CORPUS_MAX_RESPONSE_BYTES = 6_000_000
# Lỗi "chưa sẵn sàng" phổ biến → câu hướng dẫn cho màn quản trị.
HINTS = {
    "google_not_connected": "Org chưa kết nối Google: admin vào trang Kết nối, kết nối tài khoản Google rồi làm mới.",
    "google_reauth_required": "Kết nối Google của org hết hạn: admin kết nối lại ở trang Kết nối rồi làm mới.",
    "config_error": "Thiếu cấu hình (biến id thư mục/file hoặc danh mục connector).",
    "empty": ("Thư mục/file của corpus chưa có tài liệu đọc được (Google Docs, Google Sheets, file text; chỉ các loại "
              "trong file_types nếu corpus khai)."),
    "folder_not_allowed": "File không nằm trong thư mục của corpus.",
    "not_found": "Không thấy thư mục/file, hoặc tài khoản Google của org chưa được chia sẻ.",
    "unavailable": "Không kết nối được MCP server Google.",
}
# Spec 131: server Google trên connector kit báo mã chung của kit (Spec 130 §4); trạng thái corpus giữ mã cũ để bản ghi
# đã lưu, gợi ý `HINTS` và màn quản trị không đổi.
ACCOUNT_CODE_ALIASES = {"account_not_connected": "google_not_connected",
                        "account_reauth_required": "google_reauth_required"}


class CorpusSourceError(Exception):
    """Nạp corpus Drive thất bại; `code` ổn định để màn quản trị hiện hướng dẫn."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class LoadedCorpus:
    documents: list[Document]
    entries: list[dict[str, Any]]  # theo documents: name, mime_type, source_id, link, truncated
    skipped: list[dict[str, Any]]


def file_type(mime: Any) -> str | None:
    """Loại file đọc được (`document` | `spreadsheet` | `text`) theo mime; None = loại không hỗ trợ."""
    if mime == DOC_MIME:
        return "document"
    if mime == SHEET_MIME:
        return "spreadsheet"
    if str(mime).startswith(TEXT_MIME_PREFIX):
        return "text"
    return None


def pending_message(corpus_id: str, *, space: bool = False) -> str:
    """Câu cho agent khi corpus chưa nạp; chỉ đúng chỗ sửa (Spec 093 §4): space → Quản trị › Spaces của org gốc."""
    if space:
        return (f"Tài liệu {corpus_id} của space chưa nạp (pending); admin của tổ chức xem ở Quản trị › Spaces (tài liệu "
                "tự nạp khi kết nối Google ổn). Không có nội dung corpus này trong run.")
    return (f"Corpus {corpus_id} chưa nạp (pending): nguồn Drive chưa đọc được hoặc chưa làm mới; admin kết nối Google "
            "và làm mới corpus ở trang Kết nối. Không có nội dung corpus này trong run.")


class WorkspaceDriveLoader:
    """Đọc tài liệu của corpus `workspace_drive` qua MCP server Google (token của org nằm ở server)."""

    def __init__(self, *, environment: str | None = None, settings: McpSettings | None = None) -> None:
        self._environment = environment
        self._settings = settings

    def load(self, org_id: str, params: WorkspaceDriveParams) -> LoadedCorpus:
        try:
            entry = load_directory().get(params.directory_id)
        except DirectoryError as error:
            raise CorpusSourceError("config_error", str(error)) from None
        if entry is None:
            raise CorpusSourceError("not_allowed", f"connector '{params.directory_id}' không có trong danh mục")
        mcp = McpParams(server_ref=params.server_ref, remote_tool=EXPORT_TOOL, auth_ref=entry.auth_ref, risk_tier="R")
        try:
            if params.folder_id is not None:
                folder, files = resolve_drive_refs((params.folder_id,), field="folder_id")[0], None
                allowed: tuple[str, ...] = (folder,)
            else:
                folder, files = None, resolve_drive_refs(params.file_ids or (), field="file_ids")
                allowed = files
            target = resolve_server(mcp, environment=self._environment, org_id=org_id, allowed_folders=allowed)
            check_egress(target, environment=self._environment)
            settings = connector_settings(mcp, self._settings)
        except McpCallError as error:
            raise CorpusSourceError(error.code, error.message) from None
        settings = dataclasses.replace(settings, max_response_bytes=max(settings.max_response_bytes,
                                                                          CORPUS_MAX_RESPONSE_BYTES))

        def call(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            try:
                result = call_tool(target, settings, tool, args)
            except McpCallError as error:
                raise CorpusSourceError(error.code, error.message) from None
            if result.is_error:
                code = remote_error_code(result) or "tool_error"
                code = ACCOUNT_CODE_ALIASES.get(code, code)
                raise CorpusSourceError(code, f"MCP server Google báo lỗi {code} khi chạy {tool}")
            text, _ = result_text(result)
            try:
                body = json.loads(text)
            except ValueError:
                raise CorpusSourceError("protocol_error", f"{tool} không trả JSON") from None
            if not isinstance(body, dict):
                raise CorpusSourceError("protocol_error", f"{tool} không trả JSON object")
            return body

        skipped: list[dict[str, Any]] = []
        if folder is not None:
            listing = call(LIST_TOOL, {"folder_id": folder, "recursive": params.recursive})
            items = [item for item in listing.get("files", []) if item.get("mime_type") != FOLDER_MIME]
            if params.file_types is not None:
                # Spec 034: chỉ giữ loại đã khai (ví dụ Docs, bỏ Sheets cạnh bên). Loại file không đọc được vẫn đi
                # tiếp để được ghi là bị bỏ qua như trước; bị lọc theo file_types thì không phải lỗi, không ghi chú.
                items = [item for item in items if file_type(item.get("mime_type")) in (*params.file_types, None)]
            if listing.get("truncated"):
                skipped.append({"file_id": None, "name": None, "mime_type": None, "reason": "listing_truncated"})
        else:
            items = [{"file_id": file_id} for file_id in files or ()]
        documents, entries = [], []
        for item in items:
            mime = item.get("mime_type")
            if mime is not None and file_type(mime) is None:
                skipped.append({"file_id": item["file_id"], "name": item.get("name"), "mime_type": mime,
                                "reason": "unsupported_file_type"})
                continue
            if len(documents) >= MAX_CORPUS_FILES:
                skipped.append({"file_id": item["file_id"], "name": item.get("name"), "mime_type": mime,
                                "reason": "too_many_files"})
                continue
            try:
                body = call(EXPORT_TOOL, {"file_id": item["file_id"]})
            except CorpusSourceError as error:
                if error.code != "unsupported_file_type":
                    raise
                skipped.append({"file_id": item["file_id"], "name": item.get("name"), "mime_type": mime,
                                "reason": "unsupported_file_type"})
                continue
            name = str(body.get("name") or body.get("file_id"))
            text = str(body.get("content", ""))
            documents.append(Document(document_id=str(body["file_id"]), title=document_title(text, name), text=text,
                                      version=str(body.get("modified_time", ""))))
            entries.append({"document_id": str(body["file_id"]), "name": name, "mime_type": body.get("mime_type"),
                            "source_id": body.get("source_id"), "link": body.get("link"),
                            "truncated": bool(body.get("truncated"))})
        if not documents:
            raise CorpusSourceError("empty", HINTS["empty"])
        return LoadedCorpus(documents, entries, skipped)


@dataclass(frozen=True)
class DriveCorpusStatus:
    """Trạng thái một corpus Drive của Template (Spec 093 §1): chỉ cấu hình, số đếm và lỗi, không nội dung tài liệu.

    `attempted`: đã thử nạp từ lúc có version Template hiện hành (corpus mới, hoặc nguồn đổi ở version mới, coi như
    chưa thử)."""

    corpus: Corpus
    ready: bool
    documents: int | None
    snapshot_id: str | None
    refreshed_at: datetime | None
    error_code: str | None
    error_message: str | None
    last_attempt_at: datetime | None
    attempted: bool


@dataclass(frozen=True)
class CorpusSnapshot:
    snapshot_id: str
    source: dict[str, Any]
    content_hash: str
    documents: list[Document]
    entries: list[dict[str, Any]]
    skipped: list[dict[str, Any]]
    created_at: datetime


def snapshot_id_for(source: dict[str, Any], content_hash: str) -> str:
    return "cs_" + hashlib.sha256(f"{canonical_json(source)}\0{content_hash}".encode("utf-8")).hexdigest()[:24]


def drive_corpora(template: Template) -> list[Corpus]:
    return [corpus for corpus in template.corpora if corpus.source.connector == WORKSPACE_DRIVE]


def _snapshot(row: Any) -> CorpusSnapshot:
    docs = row["documents"]
    return CorpusSnapshot(
        snapshot_id=row["snapshot_id"], source=row["source"], content_hash=row["content_hash"],
        # Snapshot cũ lưu tiêu đề còn markup Markdown (trước AB-41): làm sạch lúc đọc để nạp lại không cần làm mới Drive.
        documents=[Document(document_id=item["document_id"], title=clean_heading(item["title"]), text=item["text"],
                            version=item["version"]) for item in docs],
        entries=[{key: item.get(key) for key in ("document_id", "name", "mime_type", "source_id", "link", "truncated")}
                 for item in docs],
        skipped=list(row["skipped"] or []), created_at=row["created_at"])


class CorpusSnapshotStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @staticmethod
    def ensure_states(conn: Connection, template: Template) -> None:
        """Corpus Drive của Template có dòng trạng thái (`pending` nếu mới); gọi trong transaction tạo version."""
        for corpus in drive_corpora(template):
            conn.execute(pg_insert(corpus_states).values(org_id=template.org_id, corpus_id=corpus.corpus_id)
                         .on_conflict_do_nothing(index_elements=["org_id", "corpus_id"]))

    def save(self, org_id: str, corpus_id: str, source: dict[str, Any], loaded: LoadedCorpus, *,
             actor: str) -> tuple[str, bool]:
        """Lưu snapshot (trùng nội dung + nguồn → dùng lại) và trỏ trạng thái `ready`; (snapshot_id, có tạo mới)."""
        content_hash = corpus_content_hash(loaded.documents)
        snapshot_id = snapshot_id_for(source, content_hash)
        documents = [{"document_id": doc.document_id, "title": doc.title, "text": doc.text, "version": doc.version,
                      **{key: entry.get(key) for key in ("name", "mime_type", "source_id", "link", "truncated")}}
                     for doc, entry in zip(loaded.documents, loaded.entries)]
        now = datetime.now(UTC)
        with self._engine.begin() as conn:
            created = conn.execute(pg_insert(corpus_snapshots).values(
                org_id=org_id, corpus_id=corpus_id, snapshot_id=snapshot_id, source=source, content_hash=content_hash,
                documents=documents, skipped=loaded.skipped, created_by=actor,
            ).on_conflict_do_nothing(index_elements=["org_id", "corpus_id", "snapshot_id"])
                .returning(corpus_snapshots.c.snapshot_id)).first() is not None
            values = {"status": "ready", "snapshot_id": snapshot_id, "last_error_code": None,
                      "last_error_message": None, "last_attempt_at": now, "refreshed_at": now}
            conn.execute(pg_insert(corpus_states).values(org_id=org_id, corpus_id=corpus_id, **values)
                         .on_conflict_do_update(index_elements=["org_id", "corpus_id"],
                                                set_={**values, "version": corpus_states.c.version + 1}))
        return snapshot_id, created

    def record_failure(self, org_id: str, corpus_id: str, code: str, message: str) -> None:
        """Lần nạp lỗi: giữ snapshot hiện hành (nếu có), ghi lỗi gần nhất."""
        now = datetime.now(UTC)
        values = {"last_error_code": code[:64], "last_error_message": message[:1000], "last_attempt_at": now}
        with self._engine.begin() as conn:
            conn.execute(pg_insert(corpus_states).values(org_id=org_id, corpus_id=corpus_id, **values)
                         .on_conflict_do_update(index_elements=["org_id", "corpus_id"],
                                                set_={**values, "version": corpus_states.c.version + 1}))

    def states(self, org_id: str) -> dict[str, dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(select(corpus_states).where(corpus_states.c.org_id == org_id)).mappings().all()
        return {row["corpus_id"]: dict(row) for row in rows}

    def snapshot(self, org_id: str, corpus_id: str, snapshot_id: str) -> CorpusSnapshot | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(corpus_snapshots).where(
                corpus_snapshots.c.org_id == org_id, corpus_snapshots.c.corpus_id == corpus_id,
                corpus_snapshots.c.snapshot_id == snapshot_id)).mappings().one_or_none()
        return None if row is None else _snapshot(row)

    def snapshot_by_hash(self, org_id: str, corpus_id: str, content_hash: str) -> CorpusSnapshot | None:
        """Snapshot có đúng nội dung đã được trích dẫn (source viewer của citation cũ)."""
        with self._engine.connect() as conn:
            row = conn.execute(select(corpus_snapshots).where(
                corpus_snapshots.c.org_id == org_id, corpus_snapshots.c.corpus_id == corpus_id,
                corpus_snapshots.c.content_hash == content_hash)
                .order_by(corpus_snapshots.c.created_at.desc()).limit(1)).mappings().one_or_none()
        return None if row is None else _snapshot(row)

    def current(self, template: Template, corpus: Corpus) -> CorpusSnapshot | None:
        """Snapshot hiện hành còn khớp nguồn đang khai trong Template (nguồn đổi → None, cần làm mới)."""
        state = self.states(template.org_id).get(corpus.corpus_id)
        if state is None or state["status"] != "ready":
            return None
        found = self.snapshot(template.org_id, corpus.corpus_id, state["snapshot_id"])
        if found is None or canonical_json(found.source) != canonical_json(corpus.source.model_dump(mode="json")):
            return None
        return found

    def statuses(self, template: Template, *, since: datetime | None = None) -> list[DriveCorpusStatus]:
        """Trạng thái mọi corpus Drive của Template trong một truy vấn (đếm tài liệu, không đọc nội dung snapshot).

        Sẵn sàng như `current` (snapshot hiện hành khớp nguồn). `since`: lúc tạo version Template hiện hành; lần thử
        trước đó không tính là đã thử (nguồn có thể đã đổi)."""
        corpora = drive_corpora(template)
        if not corpora:
            return []
        s, c = corpus_states.c, corpus_snapshots.c
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(s.corpus_id, s.status, s.snapshot_id, s.last_error_code, s.last_error_message,
                       s.last_attempt_at, s.refreshed_at, c.source, func.jsonb_array_length(c.documents).label("count"))
                .select_from(corpus_states.outerjoin(corpus_snapshots, and_(
                    c.org_id == s.org_id, c.corpus_id == s.corpus_id, c.snapshot_id == s.snapshot_id)))
                .where(s.org_id == template.org_id)).mappings().all()
        found = {row["corpus_id"]: row for row in rows}
        items = []
        for corpus in corpora:
            row = found.get(corpus.corpus_id) or {}
            ready = (row.get("status") == "ready" and row.get("source") is not None
                     and canonical_json(row["source"]) == canonical_json(corpus.source.model_dump(mode="json")))
            attempt = row.get("last_attempt_at")
            items.append(DriveCorpusStatus(
                corpus=corpus, ready=ready, documents=row["count"] if ready else None,
                snapshot_id=row["snapshot_id"] if ready else None, refreshed_at=row.get("refreshed_at"),
                error_code=row.get("last_error_code"), error_message=row.get("last_error_message"),
                last_attempt_at=attempt, attempted=attempt is not None and (since is None or attempt >= since)))
        return items

    def is_space(self, org_id: str) -> bool:
        with self._engine.connect() as conn:
            return root_org(conn, org_id) != org_id

    def current_pins(self, template: Template) -> dict[str, str]:
        """corpus_id → snapshot_id hiện hành (khớp nguồn) của mọi corpus Drive; request mới ghim bộ này."""
        pins = {}
        for corpus in drive_corpora(template):
            found = self.current(template, corpus)
            if found is not None:
                pins[corpus.corpus_id] = found.snapshot_id
        return pins


def pinned_documents(store: CorpusSnapshotStore, template: Template, corpus: Corpus,
                     pins: dict[str, str] | None) -> list[Document]:
    """Tài liệu corpus Drive: theo snapshot run đã ghim (`pins` của run), không thì snapshot hiện hành (viewer).

    Chưa có snapshot → `SourceUnavailable` với thông điệp pending (context ghi rõ corpus chưa nạp)."""
    if pins is not None:
        snapshot_id = pins.get(corpus.corpus_id)
        found = store.snapshot(template.org_id, corpus.corpus_id, snapshot_id) if snapshot_id else None
    else:
        found = store.current(template, corpus)
    if found is None:
        raise SourceUnavailable(pending_message(corpus.corpus_id, space=store.is_space(template.org_id)))
    return found.documents


EmbedderFactory = Callable[[], Any]


def refresh_corpus(engine: Engine, template: Template, corpus: Corpus, *, actor: str,
                   loader: WorkspaceDriveLoader, embedder: EmbedderFactory | None = None) -> dict[str, Any]:
    """Nạp lại corpus Drive → snapshot (+ ingest nếu `indexed`). Lỗi được ghi vào trạng thái, không raise."""
    if corpus.source.connector != WORKSPACE_DRIVE:
        raise ValueError(f"corpus {corpus.corpus_id} không phải nguồn {WORKSPACE_DRIVE}")
    store = CorpusSnapshotStore(engine)
    source = corpus.source.model_dump(mode="json")
    try:
        params = WorkspaceDriveParams.model_validate(corpus.source.params)
        with engine.connect() as conn:
            connection = root_org(conn, template.org_id)  # Spec 087 §8: space đọc Drive bằng tài khoản org gốc
        loaded = loader.load(connection, params)
    except CorpusSourceError as error:
        store.record_failure(template.org_id, corpus.corpus_id, error.code, error.message)
        return {"corpus_id": corpus.corpus_id, "ok": False, "error_code": error.code, "message": error.message}
    snapshot_id, created = store.save(template.org_id, corpus.corpus_id, source, loaded, actor=actor)
    summary: dict[str, Any] = {"corpus_id": corpus.corpus_id, "ok": True, "snapshot_id": snapshot_id,
                               "created": created, "documents": len(loaded.documents), "skipped": len(loaded.skipped)}
    if corpus.strategy == "indexed":
        from knowledge.ingest import IngestError, ingest_documents

        try:
            if embedder is None:
                raise IngestError("chưa có embedder (OPENAI_API_KEY) để ingest corpus indexed")
            summary["index"] = ingest_documents(engine, org_id=template.org_id, corpus_id=corpus.corpus_id,
                                                connector=WORKSPACE_DRIVE, documents=loaded.documents,
                                                embedder=embedder())
        except Exception as error:  # noqa: BLE001 — snapshot đã lưu; ghi lỗi ingest để màn quản trị hiện
            message = f"Đã lưu snapshot nhưng ingest lỗi: {type(error).__name__}: {error}"
            store.record_failure(template.org_id, corpus.corpus_id, "ingest_failed", message)
            summary |= {"ok": False, "error_code": "ingest_failed", "message": message}
    return summary


def refresh_all(engine: Engine, template: Template, *, actor: str, loader: WorkspaceDriveLoader | None = None,
                embedder: EmbedderFactory | None = None) -> list[dict[str, Any]]:
    """Làm mới mọi corpus Drive của Template (lệnh seed); lỗi từng corpus không chặn corpus khác."""
    loader = loader or WorkspaceDriveLoader()
    return [refresh_corpus(engine, template, corpus, actor=actor, loader=loader, embedder=embedder)
            for corpus in drive_corpora(template)]
