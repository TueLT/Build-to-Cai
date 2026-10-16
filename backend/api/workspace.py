"""Route workspace và artifact của chính viewer: `/api/v1/me/workspace` (bố cục) và `/api/v1/me/artifacts` (artifact cá
nhân và artifact Template viewer thấy được) — Spec 068 §4, tên theo Spec 084.

Quyền: owner rule S2 `preference.read` / `preference.write` trên principal của viewer (mọi route gọi
`PlatformServices.authorize`, có audit); tạo artifact / version mới còn kiểm quyền đọc file nguồn như
`GET /files/{id}/content`. Artifact, file hay `ref` không thuộc viewer → 404 (che sự tồn tại). Server không nhận HTML từ
client.

`PUT` bố cục/state và `PATCH` artifact lưu đè có `expected_version` (hoặc vốn idempotent) nên không cần `Idempotency-Key`;
`POST` nhận header theo quy ước mutation, gọi lại cùng `file_id` trả artifact đã có (không tạo trùng). Riêng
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
    ArtifactChangedView, ArtifactCreatedView, ArtifactDataView, ArtifactRef, ArtifactStateCommand, ArtifactStateView,
    ArtifactVersionCommand, CreateArtifactCommand, LayoutConflictBody, PatchArtifactCommand, RefreshTooSoonBody,
    StateConflictBody, WorkspaceLayoutCommand, WorkspaceLayoutView, WorkspaceView,
)
from task_services.workspace import RefreshTooSoon, WorkspaceConflict, WorkspaceServices

router = APIRouter(prefix="/api/v1/me/workspace", tags=["workspace"], generate_unique_id_function=lambda route: route.name)
artifacts_router = APIRouter(prefix="/api/v1/me/artifacts", tags=["artifacts"],
                             generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
ArtifactId = Annotated[str, Path(min_length=1, max_length=64)]
RefPath = Annotated[ArtifactRef, Path()]
_ERROR = {"model": ErrorBody}
READ_ERRORS: dict[int | str, dict[str, Any]] = {code: _ERROR for code in (401, 403, 404, 409, 503)}
WRITE_ERRORS: dict[int | str, dict[str, Any]] = {code: _ERROR for code in (401, 403, 404, 409, 410, 422, 503)}


def _conflict(exc: WorkspaceConflict) -> JSONResponse:
    body = ErrorBody(code=exc.code, message=exc.message, correlation_id=uuid4().hex, retryable=False)
    return JSONResponse(status_code=409, content={**body.model_dump(), "current": exc.current})


@router.get("", response_model=WorkspaceView, responses=READ_ERRORS)
def get_workspace(caller: Caller, services: Services) -> WorkspaceView:
    """Bố cục, artifact cá nhân (chưa lưu trữ), artifact Template viewer thấy được và state của viewer; không kèm HTML.
    Chưa lưu bố cục lần nào → bố cục mặc định (`version` 0)."""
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


@artifacts_router.post("", response_model=ArtifactCreatedView, status_code=201, responses=WRITE_ERRORS)
def create_artifact(body: CreateArtifactCommand, idempotency_key: IdempotencyKey, caller: Caller,
                    services: Services) -> Any:
    """Lưu artifact từ file `artifact_render` (version 1); `add_to_layout` ghim lên đầu bố cục trong cùng transaction.
    File không đọc được → 404; không phải `.artifact.html` của agent → 422 `not_an_artifact_file`; HTML vi phạm → 422
    `artifact_html_invalid`. Audit `artifact.created`."""
    try:
        return ArtifactCreatedView.model_validate(WorkspaceServices(services).create_artifact(
            caller, file_id=body.file_id, add_to_layout=body.add_to_layout, size=body.size, prompt=body.prompt))
    except WorkspaceConflict as exc:
        return _conflict(exc)


@artifacts_router.post("/{artifact_id}/versions", response_model=ArtifactChangedView, status_code=201,
                       responses={**WRITE_ERRORS})
def create_artifact_version(artifact_id: ArtifactId, body: ArtifactVersionCommand, idempotency_key: IdempotencyKey,
                            caller: Caller, services: Services) -> ArtifactChangedView:
    """"Dựng lại": version mới (version cũ bất biến), state bắt đầu lại (Q1). Tối đa 50 version → 422
    `too_many_versions`. Audit `artifact.versioned`."""
    return ArtifactChangedView.model_validate(WorkspaceServices(services).add_version(
        caller, artifact_id, file_id=body.file_id, prompt=body.prompt))


@artifacts_router.patch("/{artifact_id}", response_model=ArtifactChangedView, responses=WRITE_ERRORS)
def patch_artifact(artifact_id: ArtifactId, body: PatchArtifactCommand, caller: Caller,
                   services: Services) -> ArtifactChangedView:
    """Đổi tên hiển thị; `archived: true` = xoá mềm khỏi thư viện và gỡ khỏi bố cục (audit `artifact.archived`),
    `false` = khôi phục."""
    return ArtifactChangedView.model_validate(WorkspaceServices(services).patch_artifact(
        caller, artifact_id, title=body.title, archived=body.archived))


@artifacts_router.get(
    "/{ref}/content", response_class=Response,
    responses={200: {"description": "HTML của artifact (đoạn nội dung, không có dòng đầu).", "content": {"text/html": {}}},
               304: {"description": "Không đổi (`If-None-Match` khớp `ETag`)."}, **READ_ERRORS, 410: _ERROR},
)
def get_artifact_content(ref: RefPath, request: Request, caller: Caller, services: Services) -> Response:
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


@artifacts_router.get("/{ref}/data", response_model=ArtifactDataView, responses=READ_ERRORS)
def get_artifact_data(ref: RefPath, caller: Caller, services: Services) -> ArtifactDataView:
    """Số liệu mới nhất của viewer cho artifact: snapshot của lần làm mới gần nhất; chưa có thì số đầu ở header (artifact
    cá nhân) hoặc `data: null` (artifact Template, chưa làm mới lần nào). Quyền như route content."""
    return ArtifactDataView.model_validate(WorkspaceServices(services).data(caller, ref))


@artifacts_router.post("/{ref}/refresh", response_model=ArtifactDataView,
                       responses={**WRITE_ERRORS, 429: {"model": RefreshTooSoonBody}})
def refresh_artifact(ref: RefPath, caller: Caller, services: Services) -> Any:
    """"Làm mới": platform gọi lại các tool đọc đã lưu của artifact theo quyền của **người xem** (không gọi model, không
    đổi bố cục/state), lưu snapshot theo người xem. Nguồn lỗi (`denied`, `source_unavailable`, …) nằm trong `errors`, các
    nguồn khác vẫn cập nhật. Artifact không có nguồn → 422 `artifact_not_refreshable`; bấm dồn trong 5 giây → 429
    `refresh_too_soon` kèm `retry_after`. Không bắt `Idempotency-Key` (gọi lại nghĩa là làm mới lần nữa). Audit
    `artifact.refreshed`."""
    try:
        return ArtifactDataView.model_validate(WorkspaceServices(services).refresh(caller, ref))
    except RefreshTooSoon as exc:
        body = RefreshTooSoonBody(code="refresh_too_soon", message="Vừa làm mới xong, thử lại sau ít giây.",
                                  correlation_id=uuid4().hex, retryable=True, retry_after=exc.retry_after)
        return JSONResponse(status_code=429, content=body.model_dump(), headers={"Retry-After": str(exc.retry_after)})


@artifacts_router.put("/{ref}/state", response_model=ArtifactStateView,
                      responses={**WRITE_ERRORS, 409: {"model": StateConflictBody}, 413: _ERROR})
def put_artifact_state(ref: RefPath, body: ArtifactStateCommand, caller: Caller, services: Services) -> Any:
    """Lưu state artifact của viewer. Lệch `expected_version` → 409 `version_conflict`; artifact đã dựng lại
    (`artifact_version` cũ) → 409 `artifact_version_conflict`; cả hai kèm state hiện hành. Quá 20 000 ký tự → 413
    `state_too_large`."""
    try:
        return ArtifactStateView.model_validate(WorkspaceServices(services).save_state(
            caller, ref, state=body.state, artifact_version=body.artifact_version, expected_version=body.expected_version))
    except WorkspaceConflict as exc:
        return _conflict(exc)
