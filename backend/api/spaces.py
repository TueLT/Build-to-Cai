"""Route màn Spaces `/api/v1/admin/spaces` (Spec 087 §6): admin org gốc mở và quản lý org con (space).

Mọi route cần `space.manage` trên org gốc của caller; route ghi chỉ chạy ở `local`/`test`/`demo` và cần `Idempotency-Key`.
Không có route đọc nội dung org con: admin không là thành viên của nó. Làm mới corpus của space chỉ trả tóm tắt.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, status

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.spaces import (
    OpenSpaceCommand, SpaceCorporaReceipt, SpaceMembersCommand, SpaceReceipt, SpacesView, UpdateSpaceCommand,
)
from task_services.spaces import SpaceServices

router = APIRouter(prefix="/api/v1/admin/spaces", tags=["admin"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
SpaceId = Annotated[str, Path(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422)}


@router.get("", response_model=SpacesView, responses=ERRORS)
def list_spaces(caller: Caller, services: Services) -> SpacesView:
    """Org con của org gốc (cấu hình + số đếm) và lựa chọn cho form mở space (Template, slot, role, người)."""
    return SpacesView.model_validate(SpaceServices(services).overview(caller))


@router.post("", response_model=SpaceReceipt, status_code=status.HTTP_201_CREATED, responses=ERRORS)
def open_space(body: OpenSpaceCommand, idempotency_key: IdempotencyKey, caller: Caller,
               services: Services) -> SpaceReceipt:
    """Mở org con: dựng Template từ định nghĩa của org cha, thêm người; audit `space.opened` ở cả hai org."""
    return SpaceReceipt.model_validate(SpaceServices(services).open(caller, body, idempotency_key))


@router.patch("/{org_id}", response_model=SpaceReceipt, responses=ERRORS)
def update_space(org_id: SpaceId, body: UpdateSpaceCommand, idempotency_key: IdempotencyKey, caller: Caller,
                 services: Services) -> SpaceReceipt:
    """Đổi tên, trạng thái, version định nghĩa hoặc giá trị slot; audit `space.updated`."""
    return SpaceReceipt.model_validate(SpaceServices(services).update(caller, org_id, body, idempotency_key))


@router.put("/{org_id}/members", response_model=SpaceReceipt, responses=ERRORS)
def put_space_members(org_id: SpaceId, body: SpaceMembersCommand, idempotency_key: IdempotencyKey, caller: Caller,
                      services: Services) -> SpaceReceipt:
    """Thay người của space (chỉ người của org cha, không gồm người quản lý space); audit `space.members_changed`."""
    return SpaceReceipt.model_validate(SpaceServices(services).put_members(caller, org_id, body, idempotency_key))


@router.post("/{org_id}/corpora/refresh", response_model=SpaceCorporaReceipt, responses=ERRORS)
def refresh_space_corpora(org_id: SpaceId, caller: Caller, services: Services) -> SpaceCorporaReceipt:
    """Nạp lại mọi corpus Drive của space bằng tài khoản Google của org gốc (§8); trả tóm tắt từng corpus (số tài liệu,
    lỗi), không trả nội dung. Audit `space.corpora_refreshed` ở cả hai org."""
    return SpaceCorporaReceipt.model_validate(SpaceServices(services).refresh_corpora(caller, org_id))
