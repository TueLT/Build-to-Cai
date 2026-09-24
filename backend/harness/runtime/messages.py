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
    # Luật T10 hardcode chỉ cho org legacy; org Template dùng evidence rule khai trong rules.yaml.
    "evidence.missing_metrics": "Thiếu số liệu để xác minh; chỉ báo lại requester, không thực hiện đề xuất (T10).",
    "evidence.missing_knowledge": "Thiếu evidence từ KB; diễn giải/nguyên nhân chưa được xác minh (T10).",
}


def platform_message(key: str, overrides: Mapping[str, str] | None = None, **params: str) -> str:
    template = (overrides or {}).get(key) or PLATFORM_MESSAGES[key]
    return template.format(**params) if params else template
