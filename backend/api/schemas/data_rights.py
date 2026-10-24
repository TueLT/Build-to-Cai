"""Schema của `/api/v1/org` (Spec 113): xuất dữ liệu và xóa tổ chức (hợp đồng Spec 140 §9)."""

from datetime import datetime
from typing import Literal

from pydantic import Field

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


class OrgDeletionRequest(ContractModel):
    """Lên lịch xóa tổ chức: gõ đúng tên tổ chức (so sau khi bỏ khoảng trắng hai đầu, phân biệt hoa thường)."""

    confirm_org_name: str = Field(min_length=1, max_length=200)


class OrgDeletionView(ContractModel):
    """Lịch xóa của tổ chức. `status` là `scheduled` cả khi job đã bắt đầu xóa (không hủy được nữa). `org_name` là tên
    phải gõ để xác nhận; `grace_days` là số ngày ân hạn của lần lên lịch kế tiếp."""

    status: Literal["none", "scheduled"]
    scheduled_for: datetime | None = None
    requested_by: str | None = None
    requested_by_name: str | None = None
    requested_at: datetime | None = None
    org_name: str
    grace_days: int
