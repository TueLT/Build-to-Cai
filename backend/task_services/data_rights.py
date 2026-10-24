"""Quyền dữ liệu của tổ chức (Spec 113): xuất dữ liệu cả tenant và xóa tổ chức có ân hạn.

- Quyền: `role.manage` trên org gốc (người có quyền này tự cấp được mọi quyền khác, nên là quyền "chủ tổ chức"), kiểm qua
  `PlatformServices.authorize` (bind digest của thao tác, có audit). Gọi từ ngữ cảnh một space → 403 `root_org_only`.
- Phạm vi là cả tenant: org gốc và mọi space (Spec 113 §1). Dựng archive ở worker (`persistence.org_export`).
- Xóa (§3): lên lịch cần gõ đúng tên tổ chức, hạn = `CAI_ORG_DELETION_GRACE_DAYS` ngày; lên lịch/hủy báo mọi thành viên
  của tenant và ghi audit. Job xóa chạy ở worker (`persistence.org_deletion`).
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from harness.runtime.messages import platform_message
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, BlobStore, default_blob_store
from persistence.org_deletion import (
    DeletionInProgress, DeletionScheduled, NoDeletionScheduled, active_deletion, cancel_deletion, deletion_view,
    notify_members, record_audit, schedule_deletion, scheduled_message,
)
from persistence.org_export import ExportInProgress, export_row, list_exports, request_export, tenant_orgs
from persistence.schema import orgs, principals
from runtime_config import org_deletion_grace_days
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

    # --- Xóa tổ chức (§3) ---

    def _deletion_view(self, conn, root: str, row) -> dict[str, Any]:
        view = deletion_view(row)
        name = None
        if view["requested_by"]:
            name = conn.execute(select(principals.c.display_name).where(
                principals.c.org_id == root, principals.c.principal_id == view["requested_by"])).scalar()
        org_name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == root)).scalar_one()
        return {**view, "requested_by_name": name, "org_name": org_name, "grace_days": org_deletion_grace_days()}

    def deletion(self, caller: str) -> dict[str, Any]:
        context, _ = self._owner(caller, {"operation": "org.deletion.view"})
        with self.engine.connect() as conn:
            return self._deletion_view(conn, context.org_id, active_deletion(conn, context.org_id))

    def schedule_deletion(self, caller: str, confirm_org_name: str) -> dict[str, Any]:
        context, digest = self._owner(caller, {"operation": "org.deletion.schedule"})
        root = context.org_id
        grace = org_deletion_grace_days()
        with self.engine.begin() as conn:
            name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == root)).scalar_one()
            if confirm_org_name.strip() != name.strip():
                raise ApiError(422, "confirm_name_mismatch", "Tên tổ chức không khớp; hãy gõ đúng tên để xác nhận.")
            try:
                row = schedule_deletion(conn, root=root, requested_by=caller, grace_days=grace)
            except DeletionScheduled:
                raise ApiError(409, "deletion_scheduled", "Tổ chức đã có lịch xóa.") from None
            record_audit(conn, root=root, actor=caller, event="org.deletion_scheduled", deletion_id=row["deletion_id"],
                         digest=digest, reason=f"orgs={','.join(row['org_ids'])};scheduled_for="
                                               f"{row['scheduled_for'].isoformat()}")
            notify_members(conn, root=root, tenant=row["org_ids"], kind="org.deletion_scheduled",
                           ref=row["deletion_id"], summary=scheduled_message(row["scheduled_for"]))
            return self._deletion_view(conn, root, row)

    def cancel_deletion(self, caller: str) -> None:
        context, digest = self._owner(caller, {"operation": "org.deletion.cancel"})
        root = context.org_id
        with self.engine.begin() as conn:
            try:
                row = cancel_deletion(conn, root=root, cancelled_by=caller)
            except NoDeletionScheduled:
                raise ApiError(409, "no_deletion_scheduled", "Tổ chức không có lịch xóa nào.") from None
            except DeletionInProgress:
                raise ApiError(409, "deletion_in_progress", "Đã bắt đầu xóa tổ chức; không hủy được nữa.") from None
            record_audit(conn, root=root, actor=caller, event="org.deletion_cancelled", deletion_id=row["deletion_id"],
                         digest=digest, reason=f"orgs={','.join(row['org_ids'])}")
            tenant = [item["org_id"] for item in tenant_orgs(conn, root)]
            notify_members(conn, root=root, tenant=tenant, kind="org.deletion_cancelled", ref=row["deletion_id"],
                           summary=platform_message("org.deletion_cancelled"))
