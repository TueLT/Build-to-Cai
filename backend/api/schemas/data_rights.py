"""Schema của `/api/v1/org` (Spec 113): xuất dữ liệu của tổ chức (hợp đồng Spec 140 §9)."""

from datetime import datetime
from typing import Literal

from api.schemas.common import ContractModel, OpaqueId

ExportStatus = Literal["queued", "running", "ready", "failed", "expired"]


class OrgExportReceipt(ContractModel):
    """Bản xuất vừa xếp hàng; worker dựng archive rồi gửi thông báo `org.export_ready` cho người yêu cầu."""

    export_id: OpaqueId
    status: ExportStatus


class OrgExportView(ContractModel):
    """Một bản xuất của cả tenant (org gốc + space). `download_url` (đường dẫn cùng origin, cần đăng nhập) chỉ có khi
    `ready`; `expires_at` = hạn tải, sau đó archive bị xóa (`expired`). `error_code` khi `failed`."""

    export_id: OpaqueId
    status: ExportStatus
    requested_by: str
    created_at: datetime
    finished_at: datetime | None = None
    size_bytes: int | None = None
    download_url: str | None = None
    expires_at: datetime | None = None
    error_code: str | None = None


class OrgExportsView(ContractModel):
    """20 bản xuất gần nhất của tổ chức, mới nhất trước."""

    items: list[OrgExportView]
