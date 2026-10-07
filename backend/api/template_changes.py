"""Route yêu cầu sửa Template `/api/v1/template-changes` (Spec 058).

Gửi cần `template.propose` trên org của caller + gate đọc của mục sửa; người đã có quyền ghi lưu trực tiếp (409
`template_change_direct_save`). Danh sách: `admin.view` thấy mọi yêu cầu của org, chỉ `template.propose` thấy yêu cầu của
chính mình. Duyệt/từ chối dùng route chung `POST /approvals/{proposal_id}/decisions`; worker áp thay đổi bằng quyền của
người duyệt. Chỉ chạy ở `local`/`test`/`demo`.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.template_changes import (
    CreateTemplateChangeCommand,
    TemplateChangeList,
    TemplateChangeReceipt,
    TemplateChangeStatus,
)
from task_services.template_changes import TemplateChangeServices

router = APIRouter(prefix="/api/v1/template-changes", tags=["template-changes"],
                   generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}


@router.post("", response_model=TemplateChangeReceipt, status_code=201, responses=ERRORS)
def create_template_change(body: CreateTemplateChangeCommand, idempotency_key: IdempotencyKey, caller: Caller,
                           services: Services) -> TemplateChangeReceipt:
    """Gửi yêu cầu: proposal `template.change` chờ admin duyệt trên một run nền tảng; audit `template_change.requested`."""
    return TemplateChangeReceipt.model_validate(TemplateChangeServices(services).submit(
        caller, body.operation, body.target, body.body, body.summary, idempotency_key))


@router.get("", response_model=TemplateChangeList, responses=ERRORS)
def list_template_changes(caller: Caller, services: Services,
                          status: Annotated[TemplateChangeStatus | None, Query()] = None) -> TemplateChangeList:
    """Yêu cầu mới nhất trước (tối đa 100), lọc theo trạng thái; `can_decide` theo quyền ghi của từng thao tác."""
    return TemplateChangeList.model_validate(TemplateChangeServices(services).listing(caller, status))


@router.put("/{proposal_id}/dismissal", status_code=204, responses=ERRORS)
def dismiss_template_change(proposal_id: str, caller: Caller, services: Services) -> Response:
    """Người gửi ẩn yêu cầu đã xử lý khỏi danh sách của mình (không xóa; admin vẫn thấy). 409 khi còn đang mở."""
    TemplateChangeServices(services).set_dismissed(caller, proposal_id, True)
    return Response(status_code=204)


@router.delete("/{proposal_id}/dismissal", status_code=204, responses=ERRORS)
def restore_template_change(proposal_id: str, caller: Caller, services: Services) -> Response:
    """Bỏ ẩn yêu cầu đã ẩn."""
    TemplateChangeServices(services).set_dismissed(caller, proposal_id, False)
    return Response(status_code=204)
