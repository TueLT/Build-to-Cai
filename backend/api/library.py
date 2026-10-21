"""Route thư viện Template (Spec 162): `GET /api/v1/admin/library`, trang chi tiết, thêm mục danh mục vào org.

Quyền như màn Template (`role.manage` ở org gốc; space → `403 library_root_only`); thêm có binding `mcp` cần thêm
`connector.manage`. Xem trước thêm discover tool MCP như seed (có thể chậm, MCP server không trả lời → lỗi trong `issues`).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.bundles import TemplateImportPreview
from api.schemas.common import ErrorBody
from api.schemas.library import (
    CatalogDetail, LibraryAddCommand, LibraryAddPreviewCommand, LibraryAddReceipt, LibraryView, OrgTemplateDetail,
)
from task_services.library import LibraryServices

router = APIRouter(prefix="/api/v1/admin/library", tags=["admin"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
EntryId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9_][a-z0-9_-]{0,62}$")]
TemplateId = Annotated[str, Path(min_length=1, max_length=100)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.get("", response_model=LibraryView, responses=ERRORS)
def get_library(caller: Caller, services: Services) -> LibraryView:
    """Danh mục của deployment và Template org gốc đang giữ (không gọi mạng)."""
    return LibraryView.model_validate(LibraryServices(services).view(caller))


@router.get("/catalog/{entry_id}", response_model=CatalogDetail, responses=ERRORS)
def get_catalog_entry(entry_id: EntryId, caller: Caller, services: Services) -> CatalogDetail:
    """Trang chi tiết một mục danh mục: đội agent, điều nó biết, kỹ năng, việc tự chạy, ứng dụng, role, slot."""
    return CatalogDetail.model_validate(LibraryServices(services).catalog_detail(caller, entry_id))


@router.get("/templates/{template_id}", response_model=OrgTemplateDetail, responses=ERRORS)
def get_library_template(template_id: TemplateId, caller: Caller, services: Services) -> OrgTemplateDetail:
    """Trang chi tiết Template org gốc giữ (version mới nhất)."""
    return OrgTemplateDetail.model_validate(LibraryServices(services).template_detail(caller, template_id))


@router.post("/catalog/{entry_id}/preview", response_model=TemplateImportPreview, responses=ERRORS)
def preview_library_add(entry_id: EntryId, command: LibraryAddPreviewCommand, caller: Caller,
                        services: Services) -> TemplateImportPreview:
    """Xem trước thêm vào org (không ghi gì): mới, version mới (kèm diff), không đổi, hoặc org đang chạy."""
    return TemplateImportPreview.model_validate(
        LibraryServices(services).preview_add(caller, entry_id, command.as_template_id))


@router.post("/catalog/{entry_id}/add", response_model=LibraryAddReceipt, responses=ERRORS)
def add_library_template(entry_id: EntryId, command: LibraryAddCommand, idempotency_key: IdempotencyKey,
                         caller: Caller, services: Services) -> LibraryAddReceipt:
    """Chép mục danh mục thành định nghĩa org gốc sở hữu; audit `template.added_from_library`."""
    receipt = LibraryServices(services).add(caller, entry_id, command.model_dump(), idempotency_key)
    return LibraryAddReceipt.model_validate({key: receipt[key] for key in LibraryAddReceipt.model_fields})
