"""Telegram gateway (Spec 027, ADR 012): Bot DM/group → REST API của platform.

**Legacy, ngừng hoạt động từ 16/10/2026 (owner):** đã tháo khỏi app. Route `/api/v1/telegram/*`
(`api/telegram.py`) không gắn vào `api.main`; bỏ script `npm run dev:telegram` và tiến trình Telegram trong `dev:all`;
web không còn trang `/telegram` (panel liên kết đã xóa, xem git history). Code giữ lại để tham khảo; không thêm việc
hay sửa cho Telegram nếu task không yêu cầu rõ.

Process riêng; chạy bằng `python -m gateways.telegram`. Chỉ chạy ở
`local`/`test`/`demo` vì gateway mượn dev identity `X-Dev-User` của user được liên kết — production
chờ SSO thật (T05). Gateway không ghi DB platform; mọi authorize + audit xảy ra ở API.
"""
