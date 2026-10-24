"""Route quyền dữ liệu của tổ chức `/api/v1/org` (Spec 113, hợp đồng Spec 140 §9).

- Mọi route cần `role.manage` trên org gốc của caller (từ một space → 403 `root_org_only`), kiểm qua
  `PlatformServices.authorize` có audit.
- `POST /exports` không cần `Idempotency-Key`: mỗi tổ chức chỉ một bản `queued`/`running` (409 `export_in_progress`), nên
  gửi lại không tạo bản trùng.
- `GET /exports/{export_id}/download` stream archive zip từ kho blob (410 `export_expired` khi quá hạn).
- `/deletion` (Spec 113 §3): xem, lên lịch (gõ đúng tên tổ chức) và hủy lịch xóa cả tenant. Không cần `Idempotency-Key`:
  mỗi org gốc một lịch đang chờ (409 `deletion_scheduled`), hủy lần hai → 409 `no_deletion_scheduled`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response, status
from fastapi.responses import StreamingResponse

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.data_rights import OrgDeletionRequest, OrgDeletionView, OrgExportReceipt, OrgExportsView
from task_services.data_rights import DataRightsServices

router = APIRouter(prefix="/api/v1/org", tags=["data"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
ExportId = Annotated[str, Path(pattern=r"^exp_[0-9a-f]{32}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 410)}


@router.post("/exports", response_model=OrgExportReceipt, status_code=status.HTTP_202_ACCEPTED, responses=ERRORS)
def request_org_export(caller: Caller, services: Services) -> OrgExportReceipt:
    """Xếp hàng bản xuất toàn bộ dữ liệu của tổ chức (org gốc và mọi space): JSON của mọi bảng và mọi file, không có
    secret. Xong thì người yêu cầu nhận thông báo `org.export_ready`. Audit `org.export_requested`."""
    return OrgExportReceipt.model_validate(DataRightsServices(services).request_export(caller))


@router.get("/exports", response_model=OrgExportsView, responses=ERRORS)
def list_org_exports(caller: Caller, services: Services) -> OrgExportsView:
    """20 bản xuất gần nhất, mới nhất trước, kèm trạng thái, kích thước, hạn tải và đường tải khi `ready`."""
    return OrgExportsView.model_validate(DataRightsServices(services).exports(caller))


@router.get("/exports/{export_id}/download", response_class=StreamingResponse,
            responses={**ERRORS, 200: {"content": {"application/zip": {}}, "description": "Archive zip của bản xuất."}})
def download_org_export(export_id: ExportId, caller: Caller, services: Services) -> StreamingResponse:
    """Tải archive zip của bản xuất `ready`. Chưa xong → 409 `export_not_ready`; quá hạn → 410 `export_expired`. Audit
    `org.export_downloaded`."""
    download = DataRightsServices(services).download(caller, export_id)
    headers = {"Content-Disposition": f'attachment; filename="{download.filename}"', "Cache-Control": "no-store"}
    if download.size is not None:
        headers["Content-Length"] = str(download.size)
    return StreamingResponse(download.chunks, media_type="application/zip", headers=headers)


DELETION_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 409, 422)}


@router.get("/deletion", response_model=OrgDeletionView, responses=DELETION_ERRORS)
def get_org_deletion(caller: Caller, services: Services) -> OrgDeletionView:
    """Lịch xóa của tổ chức (`none` | `scheduled`), tên phải gõ để xác nhận và số ngày ân hạn."""
    return OrgDeletionView.model_validate(DataRightsServices(services).deletion(caller))


@router.post("/deletion", response_model=OrgDeletionView, status_code=status.HTTP_202_ACCEPTED,
             responses=DELETION_ERRORS)
def schedule_org_deletion(body: OrgDeletionRequest, caller: Caller, services: Services) -> OrgDeletionView:
    """Lên lịch xóa vĩnh viễn tổ chức (org gốc và mọi space) sau `CAI_ORG_DELETION_GRACE_DAYS` ngày. Tên không khớp → 422
    `confirm_name_mismatch`; đã có lịch → 409 `deletion_scheduled`. Báo mọi thành viên (`org.deletion_scheduled`), audit
    `org.deletion_scheduled`."""
    return OrgDeletionView.model_validate(DataRightsServices(services).schedule_deletion(caller, body.confirm_org_name))


@router.delete("/deletion", status_code=status.HTTP_204_NO_CONTENT, response_class=Response,
               responses=DELETION_ERRORS)
def cancel_org_deletion(caller: Caller, services: Services) -> Response:
    """Hủy lịch xóa trong ân hạn. Không có lịch → 409 `no_deletion_scheduled`; job đã bắt đầu xóa → 409
    `deletion_in_progress`. Báo mọi thành viên (`org.deletion_cancelled`), audit `org.deletion_cancelled`."""
    DataRightsServices(services).cancel_deletion(caller)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
