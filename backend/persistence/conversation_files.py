"""Lưu trữ cho file tải lên hội thoại (Spec 026): metadata trong PostgreSQL, nội dung trong kho blob (Spec 064).

- `ConversationFileContent`: nội dung file theo (org, `sha256`) trong kho blob (`persistence.blobs`); blob ghi **trước**
  dòng metadata. PDF/DOCX (Spec 169) có thêm blob chữ đã rút (`text_sha256`); `read_text` trả chữ đó, file văn bản
  khác trả nội dung decode UTF-8. Dòng cũ còn byte trong cột `conversation_files.content` (trước migration 0059, chưa chạy
  `npm run storage:migrate-blobs`) vẫn đọc từ PostgreSQL. Ghi mới luôn để `content` NULL.
- `PgConversationFiles`: tạo (idempotent theo Idempotency-Key, audit `file.uploaded`), đọc metadata/nội dung, xóa mềm
  (audit `file.deleted`), kiểm `attachment_refs` thuộc đúng hội thoại, và **file một run được thấy**
  (`visible_file_ids`): run gốc thấy file đính kèm tin nhắn tạo request của nó; mọi run thấy file đính kèm reply gửi
  cho chính nó; run con chỉ thấy file cha truyền qua `input_refs` (`file:<file_id>`) mà cha cũng thấy. Spec 031 §1
  (bổ sung 08/10/2026): run còn thấy file hội thoại nó đã **chủ động lấy** bằng tool `conversation_files` (dòng
  `run_files` `origin = attachment` của chính run — platform chỉ chép sau khi kiểm quyền mức hội thoại và nguồn của
  file). File đã xóa không còn được thấy.
- File agent lưu (`origin = agent`, migration 0057) nằm cùng bảng với file người tải lên; quyền đọc thêm điều kiện mọi
  nguồn trong `sources` (kiểm ở `PlatformServices._authorize_file_source`).

Audit không chứa nội dung: `resource_id` = `file_id`, `payload_digest` = `sha256:<hex>`, `reason_code` = loại file; tên
và kích thước nằm ở dòng `conversation_files` cùng `file_id` (xóa mềm không xóa dòng).
"""

import uuid
from typing import Any

from sqlalchemy import Connection, Engine, insert, select, text, update

from domain.sources import parse_file_source_id
from domain.uploads import InspectedFile
from persistence.audit import append_audit
from persistence.blobs import BlobStore, default_blob_store
from persistence.schema import (
    assignments, conversation_files, conversations, idempotency_keys, messages, run_files, runs, turn_requests,
)

UPLOAD_OPERATION = "conversation.file.upload"
FILE_UPLOADED_EVENT = "file.uploaded"
FILE_DELETED_EVENT = "file.deleted"
# Chuỗi run cha tối đa khi tính file run thấy (giới hạn như `_ROOT_OF` của sandbox).
MAX_RUN_DEPTH = 64

# Cột metadata (không có `content`): mọi đọc danh sách/metadata không kéo nội dung file.
META_COLUMNS = tuple(column for column in conversation_files.c if column.name != "content")


class ConversationFileContent:
    """Nội dung file hội thoại: blob (org, `sha256`) trong kho; dòng cũ còn `content` thì đọc từ PostgreSQL."""

    def __init__(self, blobs: BlobStore | None = None) -> None:
        self._blobs = blobs

    @property
    def blobs(self) -> BlobStore:
        return self._blobs or default_blob_store()

    def write(self, org_id: str, content: bytes) -> str:
        """Ghi blob (trước khi chèn dòng metadata); trả sha256 hex."""
        return self.blobs.put(org_id, content)

    def _row(self, conn: Connection, file_id: str) -> Any:
        row = conn.execute(select(conversation_files.c.org_id, conversation_files.c.sha256,
                                  conversation_files.c.content).where(
            conversation_files.c.file_id == file_id)).one_or_none()
        if row is None:
            raise LookupError(file_id)
        return row

    def read(self, conn: Connection, *, file_id: str) -> bytes:
        """Byte của file; blob mất (volume bị xóa) → `BlobNotFound`."""
        row = self._row(conn, file_id)
        if row.content is not None:
            return bytes(row.content)
        return self.blobs.get(row.org_id, row.sha256)

    def read_text(self, conn: Connection, *, file_id: str) -> str:
        """Chữ để agent đọc: chữ rút từ PDF/DOCX (Spec 169) nếu có, không thì nội dung decode UTF-8."""
        row = conn.execute(select(conversation_files.c.org_id, conversation_files.c.text_sha256,
                                  conversation_files.c.text_meta).where(
            conversation_files.c.file_id == file_id)).one_or_none()
        if row is not None and row.text_sha256:
            return self.blobs.get(row.org_id, row.text_sha256).decode("utf-8")
        if row is not None and row.text_meta is not None:
            return ""  # tài liệu không có lớp chữ: không decode byte PDF/DOCX thành "chữ"
        return self.read(conn, file_id=file_id).decode("utf-8-sig", errors="replace")

    def ensure_blob(self, conn: Connection, *, file_id: str) -> tuple[str, str]:
        """Blob của file có trong kho (dòng cũ còn byte trong DB thì chép sang; đã có thì làm mới mtime cho GC) — trước
        khi một dòng khác (vd `run_files` đính kèm) trỏ tới cùng digest. Trả (org_id, sha256)."""
        row = self._row(conn, file_id)
        if not self.blobs.touch(row.org_id, row.sha256):
            if row.content is None:
                self.blobs.get(row.org_id, row.sha256)  # raise BlobNotFound
            self.blobs.put(row.org_id, bytes(row.content))
        return row.org_id, row.sha256


class UploadIdempotencyConflict(Exception):
    """Cùng Idempotency-Key nhưng file khác (HTTP 409)."""


def new_file_id() -> str:
    return f"cf_{uuid.uuid4().hex}"


class PgConversationFiles:
    def __init__(self, engine: Engine, content: ConversationFileContent | None = None) -> None:
        self._engine = engine
        self._content = content or ConversationFileContent()

    # --- Ghi ---

    def create(self, *, org_id: str, conversation_id: str, uploader: str, inspected: InspectedFile, content: bytes,
               sha256: str, idempotency_key: str, payload_digest: str, document_text: str | None = None,
               text_meta: dict[str, Any] | None = None) -> dict[str, Any]:
        """Blob trước (Spec 064), rồi metadata + idempotency key + audit `file.uploaded` trong một transaction. Lần gọi
        lặp cùng Idempotency-Key ghi lại cùng blob (cùng digest, không tốn chỗ). `document_text` (Spec 169): chữ rút từ
        PDF/DOCX, ghi thành blob riêng (rỗng → không ghi, `text_meta.chars = 0`)."""
        if self._content.write(org_id, content) != sha256:
            raise ValueError("sha256 không khớp nội dung file")
        text_sha256 = self._content.write(org_id, document_text.encode("utf-8")) if document_text else None
        with self._engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                         {"key": f"{org_id}:{uploader}:{UPLOAD_OPERATION}:{idempotency_key}"})
            previous = conn.execute(select(idempotency_keys).where(
                idempotency_keys.c.org_id == org_id, idempotency_keys.c.requester_id == uploader,
                idempotency_keys.c.operation == UPLOAD_OPERATION,
                idempotency_keys.c.idempotency_key == idempotency_key)).one_or_none()
            if previous is not None:
                if previous.payload_digest != payload_digest:
                    raise UploadIdempotencyConflict(idempotency_key)
                return self._meta(conn, org_id, previous.result_ref["file_id"])
            file_id = new_file_id()
            conn.execute(insert(conversation_files).values(
                file_id=file_id, org_id=org_id, conversation_id=conversation_id, uploader_ref=uploader,
                name=inspected.name, mime_type=inspected.mime_type, kind=inspected.kind, size_bytes=len(content),
                sha256=sha256, table_meta=inspected.table_meta, text_sha256=text_sha256, text_meta=text_meta))
            conn.execute(insert(idempotency_keys).values(
                org_id=org_id, requester_id=uploader, operation=UPLOAD_OPERATION, idempotency_key=idempotency_key,
                payload_digest=payload_digest, result_ref={"file_id": file_id, "conversation_id": conversation_id}))
            append_audit(conn, org_id=org_id, actor_id=uploader, event=FILE_UPLOADED_EVENT, resource_type="file",
                         resource_id=file_id, decision="allow", reason_code=inspected.kind,
                         payload_digest=f"sha256:{sha256}")
            return self._meta(conn, org_id, file_id)

    def soft_delete(self, *, org_id: str, file_id: str, actor_id: str) -> dict[str, Any]:
        """Xóa mềm + audit `file.deleted`; đã xóa rồi thì trả dòng hiện tại, không ghi thêm audit."""
        with self._engine.begin() as conn:
            row = conn.execute(update(conversation_files).where(
                conversation_files.c.org_id == org_id, conversation_files.c.file_id == file_id,
                conversation_files.c.deleted_at.is_(None)).values(
                deleted_at=text("now()"), deleted_by=actor_id).returning(*META_COLUMNS)).one_or_none()
            if row is not None:
                append_audit(conn, org_id=org_id, actor_id=actor_id, event=FILE_DELETED_EVENT, resource_type="file",
                             resource_id=file_id, decision="allow", reason_code=row.kind,
                             payload_digest=f"sha256:{row.sha256}")
                return dict(row._mapping)
            return self._meta(conn, org_id, file_id)

    # --- Đọc ---

    def _meta(self, conn: Connection, org_id: str, file_id: str) -> dict[str, Any]:
        row = conn.execute(select(*META_COLUMNS).where(
            conversation_files.c.org_id == org_id, conversation_files.c.file_id == file_id)).one_or_none()
        if row is None:
            raise LookupError(file_id)
        return dict(row._mapping)

    def get(self, org_id: str, file_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            try:
                return self._meta(conn, org_id, file_id)
            except LookupError:
                return None

    def content(self, org_id: str, file_id: str) -> bytes:
        with self._engine.connect() as conn:
            self._meta(conn, org_id, file_id)
            return self._content.read(conn, file_id=file_id)

    def text(self, org_id: str, file_id: str) -> str:
        """Chữ để đọc (Spec 169: chữ rút từ PDF/DOCX nếu có, không thì nội dung decode UTF-8)."""
        with self._engine.connect() as conn:
            self._meta(conn, org_id, file_id)
            return self._content.read_text(conn, file_id=file_id)

    def list_files(self, org_id: str, conversation_id: str) -> list[dict[str, Any]]:
        """File chưa xóa của hội thoại, mới nhất trước."""
        with self._engine.connect() as conn:
            rows = conn.execute(select(*META_COLUMNS).where(
                conversation_files.c.org_id == org_id, conversation_files.c.conversation_id == conversation_id,
                conversation_files.c.deleted_at.is_(None)).order_by(conversation_files.c.created_seq.desc())).all()
        return [dict(row._mapping) for row in rows]

    def describe(self, org_id: str, file_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Metadata theo `file_id` (kể cả file đã xóa) để hiển thị file đính kèm của tin nhắn."""
        if not file_ids:
            return {}
        with self._engine.connect() as conn:
            rows = conn.execute(select(*META_COLUMNS).where(
                conversation_files.c.org_id == org_id, conversation_files.c.file_id.in_(sorted(set(file_ids))))).all()
        return {row.file_id: dict(row._mapping) for row in rows}

    def attachable(self, org_id: str, conversation_id: str, file_ids: list[str]) -> list[str]:
        """`file_id` trong danh sách thuộc đúng hội thoại và chưa xóa (thứ tự giữ nguyên)."""
        if not file_ids:
            return []
        with self._engine.connect() as conn:
            found = set(conn.execute(select(conversation_files.c.file_id).where(
                conversation_files.c.org_id == org_id, conversation_files.c.conversation_id == conversation_id,
                conversation_files.c.file_id.in_(sorted(set(file_ids))),
                conversation_files.c.deleted_at.is_(None))).scalars())
        return [item for item in file_ids if item in found]

    def conversation_owner(self, org_id: str, conversation_id: str) -> str | None:
        with self._engine.connect() as conn:
            return conn.execute(select(conversations.c.created_by).where(
                conversations.c.org_id == org_id, conversations.c.conversation_id == conversation_id)).scalar()

    # --- File run được thấy ---

    def visible_file_ids(self, run_id: str) -> list[str]:
        """File (chưa xóa) mà run được thấy, theo thứ tự đính kèm. Xem docstring của module."""
        with self._engine.connect() as conn:
            return visible_file_ids(conn, run_id)


class PgRunAttachments:
    """`AttachmentStore` của harness (`harness.runtime.attachments`): file được đưa cho run + nội dung."""

    def __init__(self, engine: Engine, content: ConversationFileContent | None = None) -> None:
        self._engine = engine
        self._content = content or ConversationFileContent()

    def visible_files(self, run_id: str) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            ids = visible_file_ids(conn, run_id)
            if not ids:
                return []
            org_id = conn.execute(select(runs.c.org_id).where(runs.c.run_id == run_id)).scalar_one()
            return file_rows(conn, org_id, ids)

    def content(self, file_id: str) -> bytes:
        with self._engine.connect() as conn:
            return self._content.read(conn, file_id=file_id)

    def text(self, file_id: str) -> str:
        with self._engine.connect() as conn:
            return self._content.read_text(conn, file_id=file_id)


def _refs(values) -> list[str]:
    out: list[str] = []
    for value in values:
        for item in value or []:
            if isinstance(item, str) and item not in out:
                out.append(item)
    return out


def _input_file_ids(input_refs) -> list[str]:
    ids = []
    for ref in input_refs or []:
        file_id = parse_file_source_id(ref) if isinstance(ref, str) else None
        if file_id is None and isinstance(ref, str) and ref.startswith("cf_"):
            file_id = parse_file_source_id(f"file:{ref}")  # model có thể truyền `file_id` trần
        if file_id is not None and file_id not in ids:
            ids.append(file_id)
    return ids


def _offered(conn: Connection, run_id: str, depth: int = 0) -> tuple[list[str], str | None, str | None]:
    """(file được đưa cho run — chưa lọc đã xóa, org, conversation của run gốc)."""
    run = conn.execute(select(runs.c.run_id, runs.c.org_id, runs.c.parent_run_id, runs.c.request_id,
                              runs.c.conversation_id).where(runs.c.run_id == run_id)).one_or_none()
    if run is None or depth > MAX_RUN_DEPTH:
        return [], None, None
    replies = conn.execute(select(messages.c.attachment_refs).where(
        messages.c.org_id == run.org_id, messages.c.run_id == run_id).order_by(messages.c.sequence)).scalars().all()
    # Spec 031 §1: file hội thoại run đã lấy bằng `conversation_files` (chép thành file của run sau khi kiểm quyền).
    pulled = list(conn.execute(select(run_files.c.call_id).where(
        run_files.c.run_id == run_id, run_files.c.origin == "attachment").order_by(
        run_files.c.created_at, run_files.c.file_id)).scalars())
    if run.parent_run_id is None:
        request = []
        if run.request_id is not None:
            request = conn.execute(select(messages.c.attachment_refs).select_from(
                turn_requests.join(messages, turn_requests.c.message_id == messages.c.message_id)).where(
                turn_requests.c.org_id == run.org_id, turn_requests.c.request_id == run.request_id)).scalars().all()
        return _refs([*request, *replies, pulled]), run.org_id, run.conversation_id
    parent, org_id, conversation_id = _offered(conn, run.parent_run_id, depth + 1)
    passed = conn.execute(select(assignments.c.input_refs).where(
        assignments.c.child_run_id == run_id)).scalar()
    delegated = [item for item in _input_file_ids(passed) if item in parent]
    return _refs([delegated, *replies, pulled]), org_id, conversation_id


def visible_file_ids(conn: Connection, run_id: str) -> list[str]:
    offered, org_id, conversation_id = _offered(conn, run_id)
    if not offered or org_id is None or conversation_id is None:
        return []
    alive = set(conn.execute(select(conversation_files.c.file_id).where(
        conversation_files.c.org_id == org_id, conversation_files.c.conversation_id == conversation_id,
        conversation_files.c.file_id.in_(offered), conversation_files.c.deleted_at.is_(None))).scalars())
    return [item for item in offered if item in alive]


_DESCENDANTS = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.org_id, t.depth + 1
        FROM runs r JOIN tree t ON r.parent_run_id = t.run_id AND r.org_id = t.org_id
        WHERE t.depth < 64
    )
    SELECT run_id FROM tree WHERE depth > 0
    """
)


def visible_in_tree(conn: Connection, run_id: str) -> set[str]:
    """File run thấy **hoặc** một run con/cháu của nó thấy: kết quả con (evidence, file sandbox) trả về cha hợp lệ,
    nên kiểm quyền nguồn `file:` trong context/sandbox của cha chấp nhận file của cây con."""
    visible = set(visible_file_ids(conn, run_id))
    for child in conn.execute(_DESCENDANTS, {"run_id": run_id}).scalars():
        visible.update(visible_file_ids(conn, child))
    return visible


def file_rows(conn: Connection, org_id: str, file_ids: list[str]) -> list[dict[str, Any]]:
    """Metadata theo thứ tự `file_ids` (bỏ id không có)."""
    if not file_ids:
        return []
    rows = {row.file_id: dict(row._mapping) for row in conn.execute(select(*META_COLUMNS).where(
        conversation_files.c.org_id == org_id, conversation_files.c.file_id.in_(file_ids))).all()}
    return [rows[item] for item in file_ids if item in rows]
