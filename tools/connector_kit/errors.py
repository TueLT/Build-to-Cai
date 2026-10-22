"""Lỗi có cấu trúc của connector (Spec 130 §4): mã ổn định cho model, cAI và trang Kết nối; message không chứa token.

Mã chung (mọi connector dựng trên kit dùng đúng các mã này; cAI đọc vài mã để đổi hành vi):

| Mã | Nghĩa | cAI làm gì |
| --- | --- | --- |
| `account_not_connected` | org/người chưa kết nối tài khoản nào cho connector | ghi chú "admin kết nối ở Kết nối" (tài khoản org) |
| `account_reauth_required` | token hết hạn, bị thu hồi, hoặc nhà cung cấp từ chối | như trên, trang Kết nối hiện "Kết nối lại" |
| `account_not_found` | `account` không khớp tài khoản đã kết nối nào | model xem `*_list_accounts` rồi gọi lại |
| `insufficient_scope` | tài khoản chưa cấp quyền tool cần (bỏ chọn ở màn đồng ý) | kết nối lại để cấp thêm quyền |
| `permission_denied` | tài khoản không có quyền trên tài sản (Page, ad account…) | báo người dùng |
| `not_found` | tài sản không tồn tại hoặc không thấy được | model sửa đối số |
| `invalid_argument` | đối số sai/vượt trần; không gọi nhà cung cấp hoặc nhà cung cấp từ chối | model sửa đối số |
| `rate_limited` | nhà cung cấp giới hạn tốc độ quá thời gian chờ cho phép (`retry_after` giây) | thử lại sau |
| `provider_unavailable` | nhà cung cấp lỗi/không phản hồi; lời gọi **đọc** đã thử lại hết | thử lại sau |
| `provider_error` | nhà cung cấp trả lỗi khác (đã cắt, không tin cậy) | báo người dùng |
| `outcome_unknown` | lời gọi **ghi** có thể đã tới nhà cung cấp nhưng không rõ kết quả | effect `unconfirmed`, con người đối soát |
| `idempotency_conflict` | cùng idempotency key cho lời gọi ghi khác | không ghi |
| `write_in_progress` | cùng idempotency key đang chạy ở replica khác | effect `unconfirmed` |
| `subject_missing` | tool cá nhân thiếu header subject của cAI | lỗi cấu hình |
| `spend_cap_exceeded` | khoản chi cam kết của lệnh ghi vượt trần tháng admin đặt cho tài khoản quảng cáo (Spec 135); không gọi nhà cung cấp | model giảm ngân sách hoặc báo người dùng nhờ admin nâng trần |
"""

from typing import Any

NOT_CONNECTED = "account_not_connected"
REAUTH_REQUIRED = "account_reauth_required"
ACCOUNT_NOT_FOUND = "account_not_found"
INSUFFICIENT_SCOPE = "insufficient_scope"
PERMISSION_DENIED = "permission_denied"
NOT_FOUND = "not_found"
INVALID_ARGUMENT = "invalid_argument"
RATE_LIMITED = "rate_limited"
PROVIDER_UNAVAILABLE = "provider_unavailable"
PROVIDER_ERROR = "provider_error"
OUTCOME_UNKNOWN = "outcome_unknown"
IDEMPOTENCY_CONFLICT = "idempotency_conflict"
WRITE_IN_PROGRESS = "write_in_progress"
SUBJECT_MISSING = "subject_missing"
UNSUPPORTED = "unsupported"
SPEND_CAP_EXCEEDED = "spend_cap_exceeded"

# Mã do tài khoản (không phải do người gọi): trang Kết nối đánh dấu tài khoản cần kết nối lại.
ACCOUNT_CODES = frozenset({NOT_CONNECTED, REAUTH_REQUIRED, INSUFFICIENT_SCOPE})
# Trần message gửi về (message của nhà cung cấp là dữ liệu không tin cậy).
MAX_MESSAGE_CHARS = 500


class ConnectorError(Exception):
    """Lỗi có cấu trúc; `retry_after` (giây) khi bị giới hạn tốc độ; `details` là dữ liệu nhỏ, an toàn để trả về."""

    def __init__(self, code: str, message: str, *, retry_after: float | None = None,
                 details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message[:MAX_MESSAGE_CHARS]
        self.retry_after = retry_after
        self.details = details or {}

    def body(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.retry_after is not None:
            error["retry_after"] = round(self.retry_after, 1)
        if self.details:
            error["details"] = self.details
        return {"error": error}


class InvalidGrant(Exception):
    """Nhà cung cấp từ chối credential (hết hạn, bị thu hồi, đổi mật khẩu); không mang giá trị token."""


class OAuthFlowError(Exception):
    """Lỗi luồng đăng nhập; `code` ổn định để trả về trang Kết nối (không chứa token)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
