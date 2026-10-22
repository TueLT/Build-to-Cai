"""Webhook công khai của routine (Spec 165 §3): `POST /api/v1/hooks/routines/{routine_id}`.

Không có cookie hay `X-Dev-User`: người gọi là hệ thống bên ngoài, xác thực bằng khóa riêng của routine trong
`Authorization: Bearer <khóa>`. Khóa đúng thì lần chạy dùng quyền hiện hành của người tạo routine (như lần chạy theo lịch);
body JSON (tối đa 16 KB, có thể trống) vào tin mở việc như **dữ liệu**, không phải chỉ dẫn. 202 = đã vào hàng đợi.

Lỗi: khóa sai / webhook tắt / routine không tồn tại → 401 như nhau; routine tạm dừng hoặc Đã xong, agent bị tắt, người tạo
mất quyền → 409; quá 30 lần/giờ → 429 kèm `Retry-After`; body không phải JSON → 400; quá lớn → 413.
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Path, Request, status

from api.deps import get_services
from api.errors import ApiError
from api.schemas.common import OpaqueId
from api.schemas.configuration import RoutineWebhookFireReceipt
from task_services.routines import WEBHOOK_MAX_BODY_BYTES, RoutineServices

router = APIRouter(prefix="/api/v1/hooks", tags=["hooks"])


def _bearer(value: str | None) -> str | None:
    if not value:
        return None
    scheme, _, key = value.partition(" ")
    return key.strip() or None if scheme.lower() == "bearer" else None


@router.post(
    "/routines/{routine_id}",
    response_model=RoutineWebhookFireReceipt,
    status_code=status.HTTP_202_ACCEPTED,
    responses={code: {"description": text} for code, text in (
        (400, "Body không phải JSON"), (401, "Khóa sai hoặc webhook tắt"), (409, "Routine không chạy được"),
        (413, "Body quá 16 KB"), (429, "Quá 30 lần mỗi giờ"))},
)
async def fire_routine_webhook(
    request: Request,
    routine_id: Annotated[OpaqueId, Path()],
    services: Annotated[Any, Depends(get_services)],
    authorization: Annotated[str | None, Header()] = None,
) -> RoutineWebhookFireReceipt:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > WEBHOOK_MAX_BODY_BYTES:
        raise ApiError(413, "payload_too_large", "Body webhook tối đa 16 KB.")
    body = await request.body()
    if len(body) > WEBHOOK_MAX_BODY_BYTES:
        raise ApiError(413, "payload_too_large", "Body webhook tối đa 16 KB.")
    payload = None
    if body.strip():
        try:
            payload = json.loads(body)
        except ValueError:
            raise ApiError(400, "invalid_json", "Body webhook phải là JSON (hoặc để trống).") from None
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(RoutineServices(services).fire_webhook, routine_id, _bearer(authorization), payload)
