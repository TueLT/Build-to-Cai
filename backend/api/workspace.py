"""Route workspace của chính viewer `/api/v1/me/workspace` (Spec 068 §4).

Quyền: owner rule S2 `preference.read` / `preference.write` trên principal của viewer (mọi route gọi
`PlatformServices.authorize`, có audit); tạo thẻ / version mới còn kiểm quyền đọc file nguồn như `GET /files/{id}/content`.
Widget, file hay `ref` không thuộc viewer → 404 (che sự tồn tại). Server không nhận HTML từ client.

`PUT` bố cục/state và `PATCH` widget lưu đè có `expected_version` (hoặc vốn idempotent) nên không cần `Idempotency-Key`;
`POST` nhận header theo quy ước mutation, gọi lại cùng `file_id` trả widget đã có (không tạo trùng). Riêng
`POST …/refresh` (Spec 068 §7) không bắt header: gọi lại nghĩa là làm mới lần nữa (chống bấm dồn bằng 429).
"""

from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Path, Request
from fastapi.responses import JSONResponse, Response

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.schemas.common import ErrorBody
from api.schemas.workspace import (
    CreateWidgetCommand, LayoutConflictBody, PatchWidgetCommand, RefreshTooSoonBody, StateConflictBody,
    WidgetChangedView, WidgetCreatedView, WidgetDataView, WidgetRef, WidgetStateCommand, WidgetStateView,
    WidgetVersionCommand, WorkspaceLayoutCommand, WorkspaceLayoutView, WorkspaceView,
)
from task_services.workspace import RefreshTooSoon, WorkspaceConflict, WorkspaceServices

router = APIRouter(prefix="/api/v1/me/workspace", tags=["workspace"], generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
WidgetId = Annotated[str, Path(min_length=1, max_length=64)]
RefPath = Annotated[WidgetRef, Path()]
_ERROR = {"model": ErrorBody}
READ_ERRORS: dict[int | str, dict[str, Any]] = {code: _ERROR for code in (401, 403, 404, 409, 503)}
WRITE_ERRORS: dict[int | str, dict[str, Any]] = {code: _ERROR for code in (401, 403, 404, 409, 410, 422, 503)}


def _conflict(exc: WorkspaceConflict) -> JSONResponse:
    body = ErrorBody(code=exc.code, message=exc.message, correlation_id=uuid4().hex, retryable=False)
    return JSONResponse(status_code=409, content={**body.model_dump(), "current": exc.current})


@router.get("", response_model=WorkspaceView, responses=READ_ERRORS)
def get_workspace(caller: Caller, services: Services) -> WorkspaceView:
    """Bố cục, thẻ cá nhân (chưa lưu trữ), thẻ Template viewer thấy được và state của viewer; không kèm HTML. Chưa lưu bố
    cục lần nào → bố cục mặc định (`version` 0)."""
    return WorkspaceView.model_validate(WorkspaceServices(services).view(caller))


@router.put("/layout", response_model=WorkspaceLayoutView,
            responses={**WRITE_ERRORS, 409: {"model": LayoutConflictBody}})
def put_workspace_layout(body: WorkspaceLayoutCommand, caller: Caller, services: Services) -> Any:
    """Lưu đè bố cục. Lệch `expected_version` → 409 `version_conflict` kèm bố cục hiện hành (web gộp theo `ref` rồi lưu
    lại); `ref` không tồn tại / không thuộc viewer / trùng → 422 `layout_invalid`."""
    try:
        return WorkspaceLayoutView.model_validate(WorkspaceServices(services).save_layout(
            caller, items=[item.model_dump() for item in body.items], expected_version=body.expected_version))
    except WorkspaceConflict as exc:
        return _conflict(exc)


@router.post("/widgets", response_model=WidgetCreatedView, status_code=201, responses=WRITE_ERRORS)
def create_workspace_widget(body: CreateWidgetCommand, idempotency_key: IdempotencyKey, caller: Caller,
                            services: Services) -> Any:
    """Ghim thẻ `widget_render` (version 1); `add_to_layout` chèn vào đầu bố cục trong cùng transaction. File không đọc
    được → 404; không phải `.widget.html` của agent → 422 `not_a_widget_file`; HTML vi phạm → 422 `widget_html_invalid`.
    Audit `workspace.widget_created`."""
    try:
        return WidgetCreatedView.model_validate(WorkspaceServices(services).create_widget(
            caller, file_id=body.file_id, add_to_layout=body.add_to_layout, size=body.size, prompt=body.prompt))
    except WorkspaceConflict as exc:
        return _conflict(exc)


@router.post("/widgets/{widget_id}/versions", response_model=WidgetChangedView, status_code=201,
             responses={**WRITE_ERRORS})
def create_workspace_widget_version(widget_id: WidgetId, body: WidgetVersionCommand, idempotency_key: IdempotencyKey,
                                    caller: Caller, services: Services) -> WidgetChangedView:
    """"Dựng lại": version mới (version cũ bất biến), state bắt đầu lại (Q1). Tối đa 50 version → 422
    `too_many_versions`. Audit `workspace.widget_versioned`."""
    return WidgetChangedView.model_validate(WorkspaceServices(services).add_version(
        caller, widget_id, file_id=body.file_id, prompt=body.prompt))


@router.patch("/widgets/{widget_id}", response_model=WidgetChangedView, responses=WRITE_ERRORS)
def patch_workspace_widget(widget_id: WidgetId, body: PatchWidgetCommand, caller: Caller,
                           services: Services) -> WidgetChangedView:
    """Đổi tên hiển thị; `archived: true` = xoá mềm khỏi thư viện và gỡ khỏi bố cục (audit `workspace.widget_archived`),
    `false` = khôi phục."""
    return WidgetChangedView.model_validate(WorkspaceServices(services).patch_widget(
        caller, widget_id, title=body.title, archived=body.archived))


@router.get(
    "/widgets/{ref}/content", response_class=Response,
    responses={200: {"description": "HTML của thẻ (đoạn nội dung, không có dòng đầu).", "content": {"text/html": {}}},
               304: {"description": "Không đổi (`If-None-Match` khớp `ETag`)."}, **READ_ERRORS, 410: _ERROR},
)
def get_workspace_widget_content(ref: RefPath, request: Request, caller: Caller, services: Services) -> Response:
    """HTML của version hiện hành. Web render trong `HtmlCard` (iframe sandbox); mở thẳng URL thì CSP `sandbox` chặn
    script chạy cùng origin với web."""
    digest, html = WorkspaceServices(services).content(caller, ref)
    headers = {
        "ETag": f'"{digest}"', "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    }
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(content=html, media_type="text/html; charset=utf-8", headers=headers)


@router.get("/widgets/{ref}/data", response_model=WidgetDataView, responses=READ_ERRORS)
def get_workspace_widget_data(ref: RefPath, caller: Caller, services: Services) -> WidgetDataView:
    """Số liệu mới nhất của viewer cho thẻ: snapshot của lần làm mới gần nhất; chưa có thì số đầu ở header (thẻ cá nhân)
    hoặc `data: null` (thẻ Template, chưa làm mới lần nào). Quyền như route content."""
    return WidgetDataView.model_validate(WorkspaceServices(services).data(caller, ref))


@router.post("/widgets/{ref}/refresh", response_model=WidgetDataView,
             responses={**WRITE_ERRORS, 429: {"model": RefreshTooSoonBody}})
def refresh_workspace_widget(ref: RefPath, caller: Caller, services: Services) -> Any:
    """"Làm mới": platform gọi lại các tool đọc đã lưu của thẻ theo quyền của **người xem** (không gọi model, không đổi bố
    cục/state của thẻ), lưu snapshot theo người xem. Nguồn lỗi (`denied`, `source_unavailable`, …) nằm trong `errors`, các
    nguồn khác vẫn cập nhật. Thẻ không có nguồn → 422 `widget_not_refreshable`; bấm dồn trong 5 giây → 429
    `refresh_too_soon` kèm `retry_after`. Không bắt `Idempotency-Key` (gọi lại nghĩa là làm mới lần nữa). Audit
    `workspace.widget_refreshed`."""
    try:
        return WidgetDataView.model_validate(WorkspaceServices(services).refresh(caller, ref))
    except RefreshTooSoon as exc:
        body = RefreshTooSoonBody(code="refresh_too_soon", message="Vừa làm mới xong, thử lại sau ít giây.",
                                  correlation_id=uuid4().hex, retryable=True, retry_after=exc.retry_after)
        return JSONResponse(status_code=429, content=body.model_dump(), headers={"Retry-After": str(exc.retry_after)})


@router.put("/states/{ref}", response_model=WidgetStateView,
            responses={**WRITE_ERRORS, 409: {"model": StateConflictBody}, 413: _ERROR})
def put_workspace_widget_state(ref: RefPath, body: WidgetStateCommand, caller: Caller, services: Services) -> Any:
    """Lưu state thẻ của viewer. Lệch `expected_version` → 409 `version_conflict`; thẻ đã dựng lại (`widget_version` cũ)
    → 409 `widget_version_conflict`; cả hai kèm state hiện hành. Quá 20 000 ký tự → 413 `state_too_large`."""
    try:
        return WidgetStateView.model_validate(WorkspaceServices(services).save_state(
            caller, ref, state=body.state, widget_version=body.widget_version, expected_version=body.expected_version))
    except WorkspaceConflict as exc:
        return _conflict(exc)
