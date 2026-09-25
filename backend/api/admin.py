"""Route dashboard quản trị chỉ đọc `/api/v1/admin/...` (Spec 013 §3): chỉ GET.

Mọi route kiểm `admin.view` trên org của viewer (403 khi thiếu) trước khi đọc; dữ liệu chỉ trong org
đó và chỉ metadata. Tab Kết nối kiểm tra MCP server qua egress guard của Spec 012 (`initialize` +
`tools/list`, không gọi tool).
"""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.admin import (
    AdminApprovalPage,
    AdminAuditPage,
    AdminConnectorsView,
    AdminOverviewView,
    AdminRequestPage,
    AdminRunPage,
    AdminTemplateDiffView,
    AdminTemplateVersionPage,
    ApprovalKind,
    ApprovalState,
    AuditDecision,
    RequestStatus,
)
from api.schemas.common import Cursor, ErrorBody
from api.schemas.enums import RunStatus
from task_services.admin import AdminServices, TimeRange
from task_services.pagination import resolve_limit

router = APIRouter(prefix="/api/v1/admin", tags=["admin"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
READ_ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}
PageCursor = Annotated[Cursor | None, Query()]
Since = Annotated[AwareDatetime | None, Query(description="Từ thời điểm (bao gồm), theo lúc tạo")]
Until = Annotated[AwareDatetime | None, Query(description="Tới thời điểm (không bao gồm), theo lúc tạo")]
FilterId = Annotated[str | None, Query(min_length=1, max_length=256)]


def page_limit(limit: Annotated[int | None, Query(ge=1)] = None) -> int:
    return resolve_limit(limit)


PageLimit = Annotated[int, Depends(page_limit)]


def _range(since: datetime | None, until: datetime | None) -> TimeRange:
    return TimeRange(since=since, until=until)


@router.get("/overview", response_model=AdminOverviewView, responses=READ_ERRORS)
def get_admin_overview(caller: Caller, services: Services) -> AdminOverviewView:
    """Tổng quan: run đang chạy/chờ và phê duyệt đang chờ theo trạng thái hiện tại; run lỗi, phê duyệt hết hạn,
    dead letter, lỗi tool call trong 24 giờ gần nhất. FE dùng route này để biết có hiện mục "Quản trị" không
    (403 thì ẩn)."""
    return AdminOverviewView.model_validate(AdminServices(services).overview(caller))


@router.get("/runs", response_model=AdminRunPage, responses=READ_ERRORS)
def list_admin_runs(
    caller: Caller, services: Services, status: Annotated[RunStatus | None, Query()] = None,
    agent_id: FilterId = None, since: Since = None, until: Until = None,
    cursor: PageCursor = None, limit: PageLimit = None,
) -> AdminRunPage:
    """Run của org, mới nhất trước theo sequence; kèm `trace_id` và link trace nếu có cấu hình."""
    page = AdminServices(services).runs(caller, status=status.value if status else None, agent_id=agent_id,
                                        time_range=_range(since, until), cursor=cursor, limit=limit)
    return AdminRunPage.model_validate({"items": page.items, "next_cursor": page.next_cursor})


@router.get("/requests", response_model=AdminRequestPage, responses=READ_ERRORS)
def list_admin_requests(
    caller: Caller, services: Services, status: Annotated[RequestStatus | None, Query()] = None,
    agent_id: FilterId = None, since: Since = None, until: Until = None,
    cursor: PageCursor = None, limit: PageLimit = None,
) -> AdminRequestPage:
    """Hàng đợi: request kèm lease, attempts, `next_attempt_at`; dead letter (`failed`) kèm `failure_code`."""
    page = AdminServices(services).requests(caller, status=status, agent_id=agent_id,
                                            time_range=_range(since, until), cursor=cursor, limit=limit)
    return AdminRequestPage.model_validate({"items": page.items, "next_cursor": page.next_cursor})


@router.get("/approvals", response_model=AdminApprovalPage, responses=READ_ERRORS)
def list_admin_approvals(
    caller: Caller, services: Services, kind: Annotated[ApprovalKind | None, Query()] = None,
    state: Annotated[ApprovalState | None, Query()] = None, since: Since = None, until: Until = None,
    cursor: PageCursor = None, limit: PageLimit = None,
) -> AdminApprovalPage:
    """Proposal theo revision: kind, trạng thái, người duyệt, thời điểm quyết định, hạn; không có payload."""
    page = AdminServices(services).approvals(caller, kind=kind, state=state, time_range=_range(since, until),
                                             cursor=cursor, limit=limit)
    return AdminApprovalPage.model_validate({"items": page.items, "next_cursor": page.next_cursor})


@router.get("/connectors", response_model=AdminConnectorsView, responses=READ_ERRORS)
def get_admin_connectors(caller: Caller, services: Services) -> AdminConnectorsView:
    """MCP server (allowlist, truy cập được không), tool (tier, digest đã pin, drift, agent bind), lời gọi gần đây."""
    return AdminConnectorsView.model_validate(AdminServices(services).connectors(caller))


@router.get("/audit", response_model=AdminAuditPage, responses=READ_ERRORS)
def list_admin_audit(
    caller: Caller, services: Services, action: FilterId = None, actor_id: FilterId = None,
    decision: Annotated[AuditDecision | None, Query()] = None, since: Since = None, until: Until = None,
    cursor: PageCursor = None, limit: PageLimit = None,
) -> AdminAuditPage:
    """Tìm audit theo action (tên event hoặc action sau `:`), actor, kết quả, thời gian."""
    page = AdminServices(services).audit(caller, action=action, actor_id=actor_id, decision=decision,
                                         time_range=_range(since, until), cursor=cursor, limit=limit)
    return AdminAuditPage.model_validate({"items": page.items, "next_cursor": page.next_cursor})


@router.get("/template-versions", response_model=AdminTemplateVersionPage, responses=READ_ERRORS)
def list_admin_template_versions(
    caller: Caller, services: Services, cursor: PageCursor = None, limit: PageLimit = None,
) -> AdminTemplateVersionPage:
    """Version Template của org (ai tạo, lúc nào, digest), mới nhất trước."""
    page = AdminServices(services).template_versions(caller, cursor=cursor, limit=limit)
    return AdminTemplateVersionPage.model_validate({"items": page.items, "next_cursor": page.next_cursor})


@router.get("/template-versions/diff", response_model=AdminTemplateDiffView, responses=READ_ERRORS)
def get_admin_template_diff(
    caller: Caller, services: Services,
    from_version: Annotated[int, Query(ge=1)], to_version: Annotated[int, Query(ge=1)],
) -> AdminTemplateDiffView:
    """Diff hai version theo file/trường: chỉ đường dẫn và loại thay đổi, không kèm giá trị."""
    return AdminTemplateDiffView.model_validate(
        AdminServices(services).template_diff(caller, from_version=from_version, to_version=to_version))
