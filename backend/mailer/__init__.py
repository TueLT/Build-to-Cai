"""Cổng email của platform (Spec 102): template vi/en, outbox có thử lại, backend console/file/SES.

Bước khác gửi email bằng `enqueue_email` hoặc `enqueue_for_principal` trong transaction của thay đổi nghiệp vụ; worker
gửi (`EmailDispatcher`). Thêm loại email mới = thêm `mailer/templates/<tên>.toml` có đủ vi và en.
"""

from mailer.outbox import EmailDispatcher, InvalidAddress, enqueue_email, enqueue_for_principal, outbox_metrics
from mailer.templates import TemplateError, render

__all__ = ["EmailDispatcher", "InvalidAddress", "TemplateError", "enqueue_email", "enqueue_for_principal",
           "outbox_metrics", "render"]
