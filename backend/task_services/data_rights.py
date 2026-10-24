"""Quyền dữ liệu của tổ chức (Spec 113): xuất dữ liệu cả tenant.

- Quyền: `role.manage` trên org gốc (người có quyền này tự cấp được mọi quyền khác, nên là quyền "chủ tổ chức"), kiểm qua
  `PlatformServices.authorize` (bind digest của thao tác, có audit). Gọi từ ngữ cảnh một space → 403 `root_org_only`.
- Phạm vi là cả tenant: org gốc và mọi space (Spec 113 §1). Dựng archive ở worker (`persistence.org_export`).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, BlobStore, default_blob_store
from persistence.org_export import ExportInProgress, export_row, list_exports, request_export, tenant_orgs
from persistence.schema import orgs
from task_services import template_writes as writes
from task_services.platform import Denied

_STREAM_BLOCK = 1024 * 1024


@dataclass(frozen=True)
class ExportDownload:
    filename: str
    size: int | None
    chunks: Iterator[bytes]


class DataRightsServices:
    def __init__(self, services, *, store: BlobStore | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._store = store

    @property
    def store(self) -> BlobStore:
        return self._store or default_blob_store()

    def _owner(self, caller: str, payload: dict[str, Any]):
        context = self.services.viewer(caller)
        with self.engine.connect() as conn:
            parent = conn.execute(select(orgs.c.parent_org_id).where(orgs.c.org_id == context.org_id)).scalar_one_or_none()
        if parent is not None:
            raise ApiError(403, "root_org_only", "Chỉ làm được ở tổ chức gốc, không làm trong một space.")
        digest = writes.digest_of(payload)
        self.services.authorize(context, Action.ROLE_MANAGE, ResourceType.ROLE, context.org_id, payload_digest=digest)
        return context, digest

    # --- Xuất dữ liệu (§2) ---

    def request_export(self, caller: str) -> dict[str, Any]:
        context, digest = self._owner(caller, {"operation": "org.export"})
        root = context.org_id
        with self.engine.begin() as conn:
            try:
                receipt = request_export(conn, root=root, requested_by=caller)
            except ExportInProgress:
                raise ApiError(409, "export_in_progress", "Đang có một bản xuất chưa xong; đợi bản đó xong rồi thử lại.") \
                    from None
            scope = [row["org_id"] for row in tenant_orgs(conn, root)]
            append_audit(conn, org_id=root, actor_id=caller, event="org.export_requested", resource_type="org",
                         resource_id=receipt["export_id"], decision="allow", payload_digest=digest,
                         reason_code="orgs=" + ",".join(scope))
        return receipt

    def can_export(self, caller: str) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với `exports` (mục Dữ liệu của Cài đặt)."""
        try:
            self._owner(caller, {"operation": "org.export.list"})
        except Denied:
            return False
        except ApiError as error:
            if error.status_code == 403:
                return False
            raise
        return True

    def exports(self, caller: str) -> dict[str, Any]:
        context, _ = self._owner(caller, {"operation": "org.export.list"})
        with self.engine.connect() as conn:
            return {"items": list_exports(conn, context.org_id)}

    def download(self, caller: str, export_id: str) -> ExportDownload:
        context, digest = self._owner(caller, {"operation": "org.export.download", "export_id": export_id})
        root = context.org_id
        with self.engine.begin() as conn:
            row = export_row(conn, root, export_id)
            if row is None:
                raise ApiError(404, "export_not_found", "Không tìm thấy bản xuất này.")
            if row["status"] == "expired":
                raise ApiError(410, "export_expired", "Bản xuất đã hết hạn tải và đã bị xóa; hãy tạo bản mới.")
            if row["status"] != "ready" or not row["archive_digest"]:
                raise ApiError(409, "export_not_ready", "Bản xuất chưa sẵn sàng.")
            append_audit(conn, org_id=root, actor_id=caller, event="org.export_downloaded", resource_type="org",
                         resource_id=export_id, decision="allow", payload_digest=digest)
        try:
            source = self.store.open(root, row["archive_digest"])
        except BlobNotFound:
            raise ApiError(410, "export_expired", "Bản xuất đã hết hạn tải và đã bị xóa; hãy tạo bản mới.") from None

        def chunks() -> Iterator[bytes]:
            with source:
                while block := source.read(_STREAM_BLOCK):
                    yield block

        filename = f"cai-export-{root}-{row['created_at']:%Y%m%d}.zip"
        return ExportDownload(filename=filename, size=row["size_bytes"], chunks=chunks())
