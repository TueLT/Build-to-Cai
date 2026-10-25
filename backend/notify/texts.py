"""Tiêu đề thông báo ngoài app theo kind và ngôn ngữ người nhận (Spec 168 §4–§5): cùng chữ với nhãn kind ở chuông của web
(`notifications.kinds.*` trong `apps/web/src/i18n/locales`). Kind lạ dùng tiêu đề chung."""

from mailer.templates import normalize_locale

TITLES: dict[str, tuple[str, str]] = {
    "request.finished": ("Agent đã trả lời bạn", "Your agent replied"),
    "request.question": ("Agent đang hỏi bạn", "An agent has a question for you"),
    "task.assigned": ("Được giao việc", "Work assigned"),
    "task.cancelled": ("Việc đã bị hủy", "Work cancelled"),
    "task.result": ("Kết quả việc đã giao", "Assigned work reported back"),
    "routine.alert": ("Routine có kết quả", "Routine result"),
    "routine.failed": ("Routine chạy lỗi", "Routine failed"),
    "agent.message": ("Tin từ agent", "Message from an agent"),
    "request.failed": ("Yêu cầu không hoàn tất", "Request not completed"),
    "approval.requested": ("Yêu cầu phê duyệt", "Approval request"),
    "access.requested": ("Chờ xử lý quyền", "Access pending"),
    "room.question": ("Agent hỏi bạn trong phòng", "An agent asks you in a room"),
    "room.mention": ("Được nhắc trong phòng", "Mentioned in a room"),
    "ticket.created": ("Ticket mới", "New ticket"),
    "ticket.updated": ("Ticket có cập nhật", "Ticket updated"),
    "org.usage.warning": ("Sắp hết hạn mức sử dụng", "Nearing usage limit"),
    "org.usage.cap_reached": ("Đã hết hạn mức sử dụng", "Usage limit reached"),
    "org.export_ready": ("Bản xuất dữ liệu đã sẵn sàng", "Data export ready"),
    "org.export_failed": ("Không tạo được bản xuất dữ liệu", "Data export failed"),
}
FALLBACK = ("Thông báo mới từ cAI", "New notification from cAI")


def title(kind: str, locale: str | None) -> str:
    vi, en = TITLES.get(kind, FALLBACK)
    return en if normalize_locale(locale) == "en" else vi
