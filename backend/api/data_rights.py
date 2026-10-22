"""Route quyền dữ liệu của tổ chức `/api/v1/org` (Spec 113, hợp đồng Spec 140 §9).

- Mọi route cần `role.manage` trên org gốc của caller (từ một space → 403 `root_org_only`), kiểm qua
  `PlatformServices.authorize` có audit.
- `POST /exports` không cần `Idempotency-Key`: mỗi tổ chức chỉ một bản `queued`/`running` (409 `export_in_progress`), nên
  gửi lại không tạo bản trùng.
- `GET /exports/{export_id}/download` stream archive zip từ kho blob (410 `export_expired` khi quá hạn).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status
from fastapi.responses import StreamingResponse

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.data_rights import OrgExportReceipt, OrgExportsView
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
