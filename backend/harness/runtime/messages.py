"""Catalog thông báo của platform (Spec 009 §5): văn bản hiển thị lấy theo key trung tính.

Kết quả run chỉ mang key (`effect: applied | not_applied`, `reason`); văn bản lấy ở đây để core
không hardcode câu chữ của một kịch bản. Template có thể override theo key ở phase sau
(`overrides`); key lạ là lỗi lập trình nên raise KeyError.
"""

from collections.abc import Mapping

PLATFORM_MESSAGES: dict[str, str] = {
    "effect.applied": "Đã chuyển việc và gửi thông báo cho người nhận.",
    "effect.rejected": "Đã ghi nhận từ chối. Không chuyển việc.",
    "effect.no_candidates": (
        "Không có thành viên khả dụng giữ role {role} để nhận việc. "
        "Vui lòng cho biết cách xử lý (ví dụ chờ người nhận khả dụng hoặc bỏ đề xuất)."
    ),
    "effect.choose_recipient": (
        "Có nhiều thành viên khả dụng giữ role {role}: {candidates}. Bạn muốn giao việc cho ai?"
    ),
    # Cổng "có điều tra không?" (rules.yaml `investigate_gate`, Spec 009 §6).
    "investigate.confirm": (
        "Yêu cầu này cần giao việc điều tra cho agent/người khác. Bạn có muốn tiến hành điều tra không? "
        "Trả lời \"có\" để tiếp tục hoặc \"không\" để dừng."
    ),
    "investigate.declined": "Đã dừng theo xác nhận của bạn: không tiến hành điều tra.",
    # Human task (Spec 009 §3; S4, S5).
    "human_task.cancelled": "Requester đã hủy việc này; người nhận không cần gửi kết quả.",
    "human_task.parent_ended": "Run giao việc này đã dừng ({status}); người nhận không cần gửi kết quả.",
    "human_task.not_approved": "Người duyệt không đồng ý giao việc này; task không được tạo.",
    "human_task.approval_title": "Giao việc cho {assignee}",
    # Loop budget (B4, Spec 009 §6).
    "run.loop_budget_exceeded": "Run vượt giới hạn {limit} lượt gọi model/tool; đã dừng để tránh lặp vô hạn.",
    # Dead letter của worker (B5): hết số lượt xử lý cho một request.
    "request.attempts_exhausted": (
        "Yêu cầu không xử lý được sau {attempts} lượt thử nên đã dừng. "
        "Bạn có thể gửi lại yêu cầu; nếu lỗi lặp lại, hãy báo quản trị viên."
    ),
}


def platform_message(key: str, overrides: Mapping[str, str] | None = None, **params: str) -> str:
    template = (overrides or {}).get(key) or PLATFORM_MESSAGES[key]
    return template.format(**params) if params else template
