"""Route xuất/nhập gói `cai-bundle` (ADR 030): skill (Spec 160), Template và space (Spec 161).

- Xuất trả `application/zip` (`Content-Disposition: attachment`). Quyền: `role.manage` (skill, Template), `space.manage`
  ở org gốc (space). Audit `skill.exported` / `template.exported` / `space.exported`.
- Nhập là multipart: phần `file` (gói, ≤ `CAI_BUNDLE_MAX_BYTES`) + field chữ. `/preview` không ghi gì; lệnh áp nhận
  `options` (JSON) với `expected_bundle_digest` và cần `Idempotency-Key`. Kiểm `role.manage` **trước khi đọc body** (như
  tải file lên hội thoại), rồi service kiểm lại với digest của gói.
"""

import json
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException

from api.deps import get_services
from api.dev_identity import verified_user_id
from api.errors import ApiError
from api.schemas.bundles import (
    SkillImportCommand, SkillImportPreview, SkillImportReceipt, TemplateImportCommand, TemplateImportPreview,
    TemplateImportReceipt,
)
from api.schemas.common import ErrorBody
from task_services.bundles import BundleServices
from template.bundle import max_bundle_bytes

config_router = APIRouter(prefix="/api/v1/admin/template-config", tags=["admin"],
                          generate_unique_id_function=lambda route: route.name)
spaces_router = APIRouter(prefix="/api/v1/admin/spaces", tags=["admin"],
                          generate_unique_id_function=lambda route: route.name)
Caller = Annotated[str, Depends(verified_user_id)]
Services = Annotated[Any, Depends(get_services)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1)]
TemplateIdQuery = Annotated[str | None, Query(min_length=1, max_length=100)]
ERRORS: dict[int | str, dict[str, Any]] = {code: {"model": ErrorBody} for code in (401, 403, 404, 409, 422, 503)}
UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {**ERRORS, 411: {"model": ErrorBody}, 413: {"model": ErrorBody}}
ZIP_RESPONSE: dict[int | str, dict[str, Any]] = {200: {"description": "Gói cai-bundle (zip).",
                                                        "content": {"application/zip": {}}}, **ERRORS}
MULTIPART_OVERHEAD_BYTES = 64 * 1024


def _upload_body(fields: dict[str, str]) -> dict[str, Any]:
    properties: dict[str, Any] = {"file": {"type": "string", "format": "binary", "description": "Gói .zip (hoặc SKILL.md)"}}
    properties |= {name: {"type": "string", "description": text} for name, text in fields.items()}
    return {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file"], "properties": properties}}}}}


def _zip(name: str, data: bytes) -> Response:
    ascii_name = "".join(char if 32 <= ord(char) < 127 and char not in '"\\' else "_" for char in name) or "bundle.zip"
    return Response(content=data, media_type="application/zip", headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}",
        "Cache-Control": "no-store"})


async def _read_form(request: Request) -> tuple[bytes, str | None, dict[str, str]]:
    """(byte của phần `file`, tên file, field chữ); trần byte như gói (413), thiếu Content-Length → 411."""
    limit = max_bundle_bytes()
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        raise ApiError(411, "length_required", "Cần header Content-Length khi tải file lên.")
    if int(length) > limit + MULTIPART_OVERHEAD_BYTES:
        raise ApiError(413, "bundle_too_large", f"Gói vượt {limit // 1_000_000} MB.")
    try:
        form = await request.form(max_files=1, max_fields=4)
    except (HTTPException, MultiPartException, ValueError):
        raise ApiError(422, "invalid_multipart", "Body phải là multipart/form-data có phần `file`.") from None
    try:
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise ApiError(422, "file_missing", "Thiếu phần `file` trong multipart/form-data.")
        chunks, size = [], 0
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise ApiError(413, "bundle_too_large", f"Gói vượt {limit // 1_000_000} MB.")
            chunks.append(chunk)
        fields = {key: value for key, value in form.items() if isinstance(value, str)}
        return b"".join(chunks), upload.filename, fields
    finally:
        await form.close()


def _options(fields: dict[str, str], model):
    try:
        return model.model_validate(json.loads(fields.get("options") or "{}"))
    except (ValueError, ValidationError) as exc:
        raise ApiError(422, "invalid_options", f"Field `options` không hợp lệ: {exc}") from None


def _text_field(fields: dict[str, str], name: str) -> str | None:
    value = (fields.get(name) or "").strip()
    return value or None


# --- Template ---


@config_router.get("/export", response_class=Response, responses=ZIP_RESPONSE)
def export_template_bundle(caller: Caller, services: Services, template_id: TemplateIdQuery = None,
                           version: Annotated[int | None, Query(ge=1)] = None) -> Response:
    """Gói `template` (Spec 161): định nghĩa org đang ghim, hoặc định nghĩa org sở hữu (`template_id`, `version` mặc định
    mới nhất). Không có người, credential hay giá trị slot. Cần `role.manage`; audit `template.exported`."""
    name, data = BundleServices(services).export_template(caller, template_id, version)
    return _zip(name, data)


@config_router.post("/import/preview", response_model=TemplateImportPreview, responses=UPLOAD_ERRORS,
                    openapi_extra=_upload_body({"as_template_id": "Nhập thành bản sao với id này (tùy chọn)"}))
async def preview_template_import(request: Request, caller: Caller, services: Services) -> TemplateImportPreview:
    """Xem trước nhập gói Template/space: chế độ (mới, version mới, không đổi, org đang chạy), tóm tắt, diff, lỗi chặn."""
    await run_in_threadpool(BundleServices(services).check_import, caller)
    data, _, fields = await _read_form(request)
    view = await run_in_threadpool(BundleServices(services).preview_template, caller, data,
                                   _text_field(fields, "as_template_id"))
    return TemplateImportPreview.model_validate(view)


@config_router.post("/import", response_model=TemplateImportReceipt, responses=UPLOAD_ERRORS,
                    openapi_extra=_upload_body({"options": "JSON của TemplateImportCommand"}))
async def import_template_bundle(request: Request, idempotency_key: IdempotencyKey, caller: Caller,
                                 services: Services) -> TemplateImportReceipt:
    """Áp gói đã xem trước thành định nghĩa org sở hữu (`role.manage`; thêm `connector.manage` khi có tool `mcp`);
    audit `template.imported`."""
    await run_in_threadpool(BundleServices(services).check_import, caller)
    data, _, fields = await _read_form(request)
    options = _options(fields, TemplateImportCommand)
    receipt = await run_in_threadpool(BundleServices(services).apply_template, caller, data,
                                      options.model_dump(), idempotency_key)
    return TemplateImportReceipt.model_validate(receipt)


# --- Skill ---


@config_router.get("/skills/export", response_class=Response, responses=ZIP_RESPONSE)
def export_skill_bundle(caller: Caller, services: Services,
                        skill_ids: Annotated[str, Query(min_length=1, max_length=4000,
                                                        description="Id skill, cách nhau bằng dấu phẩy")],
                        template_id: TemplateIdQuery = None) -> Response:
    """Gói `skills` (Spec 160) theo chuẩn Agent Skills; cần `role.manage`; audit `skill.exported`."""
    ids = [item.strip() for item in skill_ids.split(",") if item.strip()]
    name, data = BundleServices(services).export_skills(caller, ids, template_id)
    return _zip(name, data)


@config_router.post("/skills/import/preview", response_model=SkillImportPreview, responses=UPLOAD_ERRORS,
                    openapi_extra=_upload_body({"template_id": "Template org sở hữu (mặc định Template org đang dùng)"}))
async def preview_skill_import(request: Request, caller: Caller, services: Services) -> SkillImportPreview:
    """Xem trước nhập skill: từng skill mới/trùng/không đổi/lỗi, ghi chú (scripts, allowed-tools), agent đang dùng."""
    await run_in_threadpool(BundleServices(services).check_import, caller)
    data, filename, fields = await _read_form(request)
    view = await run_in_threadpool(BundleServices(services).preview_skills, caller, data, filename,
                                   _text_field(fields, "template_id"))
    return SkillImportPreview.model_validate(view)


@config_router.post("/skills/import", response_model=SkillImportReceipt, responses=UPLOAD_ERRORS,
                    openapi_extra=_upload_body({"options": "JSON của SkillImportCommand"}))
async def import_skill_bundle(request: Request, idempotency_key: IdempotencyKey, caller: Caller,
                              services: Services) -> SkillImportReceipt:
    """Lưu skill đã chọn thành một Template version (như màn Template); audit `skill.imported`."""
    await run_in_threadpool(BundleServices(services).check_import, caller)
    data, filename, fields = await _read_form(request)
    options = _options(fields, SkillImportCommand)
    receipt = await run_in_threadpool(BundleServices(services).apply_skills, caller, data, filename,
                                      options.model_dump(), idempotency_key)
    return SkillImportReceipt.model_validate(receipt)


# --- Space ---


@spaces_router.get("/{org_id}/export", response_class=Response, responses=ZIP_RESPONSE)
def export_space_bundle(caller: Caller, services: Services,
                        org_id: Annotated[str, Path(min_length=1, max_length=63)],
                        include_slot_values: bool = False, include_people: bool = False) -> Response:
    """Gói `space` (Spec 161): định nghĩa ở version space ghim + tên; giá trị slot và người (id, tên, role; không email) chỉ
    khi chọn. Cần `space.manage` ở org gốc; audit `space.exported`."""
    name, data = BundleServices(services).export_space(caller, org_id, include_slot_values=include_slot_values,
                                                       include_people=include_people)
    return _zip(name, data)
