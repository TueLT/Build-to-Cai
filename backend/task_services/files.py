"""File tải lên hội thoại (Spec 026 §1): tải lên, liệt kê, tải về, xóa mềm, kiểm file đính kèm tin nhắn.

Quyền (mọi quyết định qua `PlatformServices.authorize`, có audit):

- Tải lên: thành viên hội thoại (phòng: thành viên phòng) + `conversation.read` **trước khi đọc body** (`check_upload`),
  rồi `conversation.write` bind digest (tên + sha256) sau khi kiểm nội dung (như gửi tin nhắn). PDF/DOCX (Spec 169):
  chữ được rút trong process con có trần (`task_services.document_text`) trước khi lưu.
- Liệt kê, tải về: như đọc hội thoại (thành viên + `conversation.read`; phòng: thành viên phòng). File đã xóa → 410
  `file_deleted`; nội dung không còn trong kho blob (volume mất/xóa tay, Spec 064) → 410 `file_content_missing`. File
  agent lưu (`origin = agent`, Spec 031 §1, Q20): theo câu trả lời đã tạo ra nó — còn "Chỉ bạn thấy"
  thì chỉ requester; đã chia sẻ với nhóm thì mọi thành viên. Không xem được thì không có trong danh sách, tải về 403.
- Xóa: người tải lên (còn đọc được hội thoại) hoặc quản trị org (`admin.view` trên org). Xóa mềm, idempotent.
- Đính kèm (`attachment_refs` của tin nhắn/reply): mỗi `file_id` phải thuộc **chính** hội thoại đó và chưa xóa; không
  thì 422 `attachment_invalid` (không phân biệt "không tồn tại" với "của hội thoại khác", để không lộ file người khác).
"""

import hashlib
from dataclasses import dataclass
from typing import Any

from api.errors import ApiError
from domain.canonical import proposal_content_digest
from domain.uploads import InspectedFile, UploadRejected, inspect_upload
from governance.auth.actions import Action, ResourceType
from persistence.blobs import BlobNotFound
from persistence.conversation_files import PgConversationFiles, UploadIdempotencyConflict
from runtime_config import upload_max_bytes, upload_max_files_per_message
from task_services import document_text
from task_services.platform import Conflict, Denied, NotFound

UPLOAD_ACTION = "conversation.file.upload"

# Mã lỗi → HTTP status (Spec 026 acceptance 1: từ chối có mã lỗi rõ).
_STATUS = {"file_type_not_allowed": 415, "file_content_mismatch": 422, "file_empty": 422, "file_too_large": 413,
           "file_encrypted": 422, "file_unreadable": 422}


def upload_error(rejected: UploadRejected) -> ApiError:
    return ApiError(_STATUS.get(rejected.code, 422), rejected.code, rejected.message)


def too_large(limit: int) -> ApiError:
    return ApiError(413, "file_too_large", f"File vượt giới hạn {limit} byte (CAI_UPLOAD_MAX_BYTES).")


@dataclass(frozen=True)
class UploadTicket:
    """Kết quả kiểm quyền trước khi đọc body: ai tải lên hội thoại nào, trần byte hiện hành."""

    user_id: str
    org_id: str
    conversation_id: str
    owner: str
    max_bytes: int


class FileServices:
    def __init__(self, services: Any) -> None:
        self._services = services
        self._files = PgConversationFiles(services.engine)

    @property
    def files(self) -> PgConversationFiles:
        return self._files

    def _conversation(self, verified_user_id: str, conversation_id: str):
        context = self._services.viewer(verified_user_id)
        conversation = self._services._read_conversation(context, verified_user_id, conversation_id)
        return context, conversation

    # --- Tải lên ---

    def check_upload(self, verified_user_id: str, conversation_id: str) -> UploadTicket:
        """Thành viên + `conversation.read`; gọi trước khi đọc body để người ngoài không đẩy được dữ liệu vào."""
        context, conversation = self._conversation(verified_user_id, conversation_id)
        # Resource của `conversation.write`: hội thoại riêng → người tạo; phòng → chính thành viên (như gửi tin trong phòng,
        # Spec 055) — trước Q20 (08/10/2026) phòng dùng `created_by` là principal hệ thống nên không ai tải lên được.
        owner = self._services._conversation_owner(verified_user_id, conversation)
        return UploadTicket(user_id=verified_user_id, org_id=context.org_id, conversation_id=conversation_id,
                            owner=owner, max_bytes=upload_max_bytes())

    def upload(self, ticket: UploadTicket, *, filename: str | None, content: bytes,
               idempotency_key: str) -> dict[str, Any]:
        if len(content) > ticket.max_bytes:
            raise too_large(ticket.max_bytes)
        try:
            inspected: InspectedFile = inspect_upload(filename, content)
            document = document_text.extract(inspected.extension, content) if inspected.document else None
        except UploadRejected as rejected:
            raise upload_error(rejected) from None
        sha256 = hashlib.sha256(content).hexdigest()
        digest = proposal_content_digest(action=UPLOAD_ACTION, recipient_ref=ticket.conversation_id,
                                         canonical_payload={"name": inspected.name, "sha256": sha256})
        context = self._services.viewer(ticket.user_id)
        self._services.authorize(context, Action.CONVERSATION_WRITE, ResourceType.CONVERSATION, ticket.owner,
                                 payload_digest=digest)
        try:
            return self._files.create(org_id=ticket.org_id, conversation_id=ticket.conversation_id,
                                      uploader=ticket.user_id, inspected=inspected, content=content, sha256=sha256,
                                      idempotency_key=idempotency_key, payload_digest=digest,
                                      document_text=document.text if document else None,
                                      text_meta=document.meta(inspected.extension) if document else None)
        except UploadIdempotencyConflict as exc:
            raise Conflict("idempotency_key đã dùng với file khác") from exc

    # --- Đọc ---

    def list_files(self, verified_user_id: str, conversation_id: str) -> list[dict[str, Any]]:
        context, _ = self._conversation(verified_user_id, conversation_id)
        return [row for row in self._files.list_files(context.org_id, conversation_id)
                if row.get("origin") != "agent" or self._agent_file_readable(context, row)]

    def _agent_file_readable(self, context, row: dict[str, Any]) -> bool:
        """File agent lưu: người xem được dùng theo membership + câu trả lời đã chia sẻ (có audit qua
        `authorize_history_source`)."""
        try:
            self._services.authorize_history_source(context, f"file:{row['file_id']}",
                                                    conversation_id=row["conversation_id"])
        except Denied:
            return False
        return True

    def _file(self, verified_user_id: str, file_id: str) -> tuple[Any, dict[str, Any]]:
        context = self._services.viewer(verified_user_id)
        row = self._files.get(context.org_id, file_id)
        if row is None:
            raise NotFound(file_id)
        return context, row

    def content(self, verified_user_id: str, file_id: str) -> tuple[dict[str, Any], bytes]:
        context, row = self._file(verified_user_id, file_id)
        self._services._read_conversation(context, verified_user_id, row["conversation_id"])
        if row["deleted_at"] is not None:
            raise ApiError(410, "file_deleted", "File đã bị xóa.")
        if row.get("origin") == "agent":
            self._services.authorize_history_source(context, f"file:{file_id}", conversation_id=row["conversation_id"])
        try:
            return row, self._files.content(context.org_id, file_id)
        except BlobNotFound:
            raise ApiError(410, "file_content_missing", "Nội dung file không còn trong kho.") from None

    # --- Xóa ---

    def delete(self, verified_user_id: str, file_id: str) -> dict[str, Any]:
        context, row = self._file(verified_user_id, file_id)
        if row["uploader_ref"] == verified_user_id:
            self._services._read_conversation(context, verified_user_id, row["conversation_id"])
        else:
            # Không phải người tải lên: chỉ quản trị org được xóa (admin.view trên org của viewer).
            self._services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        return self._files.soft_delete(org_id=context.org_id, file_id=file_id, actor_id=verified_user_id)

    # --- Đính kèm tin nhắn/reply ---

    def validate_attachments(self, org_id: str, conversation_id: str, refs: list[str]) -> list[str]:
        """`attachment_refs` đã bỏ trùng, đúng hội thoại, chưa xóa, không quá `CAI_UPLOAD_MAX_FILES_PER_MESSAGE`."""
        unique = list(dict.fromkeys(refs))
        if not unique:
            return []
        limit = upload_max_files_per_message()
        if len(unique) > limit:
            raise ApiError(422, "too_many_attachments", f"Mỗi tin nhắn đính kèm tối đa {limit} file.")
        valid = self._files.attachable(org_id, conversation_id, unique)
        if len(valid) != len(unique):
            raise ApiError(422, "attachment_invalid",
                           "File đính kèm không thuộc hội thoại này hoặc đã bị xóa.")
        return valid


def attachment_views(files: PgConversationFiles, org_id: str, rows: list[dict[str, Any]]) -> None:
    """Gắn metadata file đính kèm (`attachments`) vào từng tin nhắn để hiển thị; file đã xóa có `deleted=True`."""
    ids = [item for row in rows for item in row.get("attachment_refs") or []]
    described = files.describe(org_id, ids)
    for row in rows:
        row["attachments"] = [
            {"file_id": item, "name": described[item]["name"], "mime_type": described[item]["mime_type"],
             "kind": described[item]["kind"], "size_bytes": described[item]["size_bytes"],
             "deleted": described[item]["deleted_at"] is not None}
            for item in row.get("attachment_refs") or [] if item in described]


def saved_file_cards(engine, org_id: str, rows: list[dict[str, Any]]) -> None:
    """Spec 063 §3 (C3): mọi file agent lưu bằng `files_save` trong một yêu cầu (cả agent con) hiện thành thẻ tải xuống dưới
    **câu trả lời cuối** của yêu cầu đó (tin `msg:<run gốc>:final`), nối sau file đính kèm sẵn có của tin. Quyền đọc file
    vẫn kiểm ở `GET /files/{file_id}/content`; tin riêng tư trong phòng đã bị ẩn trước bước này."""
    from sqlalchemy import select

    from persistence.conversation_files import META_COLUMNS
    from persistence.schema import conversation_files, runs

    finals = {row["run_id"]: row for row in rows
              if row.get("run_id") and row.get("message_id") == f"msg:{row['run_id']}:final"
              and not row.get("files_withheld")}
    if not finals:
        return
    with engine.connect() as conn:
        roots = set(conn.execute(select(runs.c.run_id).where(
            runs.c.org_id == org_id, runs.c.run_id.in_(sorted(finals)), runs.c.parent_run_id.is_(None))).scalars())
        if not roots:
            return
        tree = select(runs.c.run_id.label("run_id"), runs.c.run_id.label("root_id")).where(
            runs.c.org_id == org_id, runs.c.run_id.in_(sorted(roots))).cte("tree", recursive=True)
        tree = tree.union_all(select(runs.c.run_id, tree.c.root_id).where(
            runs.c.org_id == org_id, runs.c.parent_run_id == tree.c.run_id))
        found = conn.execute(select(*META_COLUMNS, tree.c.root_id).join(
            tree, conversation_files.c.source_run_id == tree.c.run_id).where(
            conversation_files.c.org_id == org_id, conversation_files.c.origin == "agent")
            .order_by(conversation_files.c.created_seq)).mappings().all()
    for item in found:
        row = finals[item["root_id"]]
        cards = list(row.get("attachments") or [])
        if any(card["file_id"] == item["file_id"] for card in cards):
            continue
        cards.append({"file_id": item["file_id"], "name": item["name"], "mime_type": item["mime_type"],
                      "kind": item["kind"], "size_bytes": item["size_bytes"], "deleted": item["deleted_at"] is not None})
        row["attachments"] = cards


__all__ = ["Denied", "FileServices", "UploadTicket", "attachment_views", "saved_file_cards", "too_large",
           "upload_error"]
