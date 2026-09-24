"""Error shape chung của API (Spec 004 §1): code, message an toàn, correlation_id, retryable."""

from uuid import uuid4

from fastapi import Request, status
from fastapi.responses import JSONResponse

from api.schemas.common import ErrorBody


class ApiError(Exception):
    """Lỗi có mã và HTTP status xác định; message không chứa dữ liệu nhạy cảm."""

    def __init__(self, status_code: int, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


def unauthorized(message: str = "Chưa xác minh danh tính.") -> ApiError:
    return ApiError(status.HTTP_401_UNAUTHORIZED, "unauthenticated", message)


def forbidden(reason_code: str) -> ApiError:
    return ApiError(status.HTTP_403_FORBIDDEN, "forbidden", f"Không đủ quyền ({reason_code}).")


def not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "not_found", "Không tìm thấy resource.")


def invalid_cursor() -> ApiError:
    """Cursor hỏng/không thuộc danh sách này: lỗi schema của request, không phải deny."""
    return ApiError(422, "invalid_cursor", "Cursor không hợp lệ cho danh sách này.")


def conflict(message: str) -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, "conflict", message)


def template_not_configured(message: str) -> ApiError:
    """Org chưa có Template hiện hành (Spec 009): fail closed, không fallback cấu hình file."""
    return ApiError(status.HTTP_409_CONFLICT, "template_not_configured", message)


def unavailable(message: str) -> ApiError:
    return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "dependency_unavailable", message, retryable=True)


async def api_error_handler(_: Request, exc: Exception) -> JSONResponse:
    error = exc if isinstance(exc, ApiError) else ApiError(500, "internal_error", "Lỗi nội bộ.")
    body = ErrorBody(
        code=error.code, message=error.message, correlation_id=uuid4().hex, retryable=error.retryable
    )
    return JSONResponse(status_code=error.status_code, content=body.model_dump())
