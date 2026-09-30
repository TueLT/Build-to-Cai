"""Telegram gateway (Spec 027, ADR 012): Bot DM/group → REST API của platform.

Process riêng; chạy bằng `python -m gateways.telegram` (npm run dev:telegram). Chỉ chạy ở
`local`/`test`/`demo` vì gateway mượn dev identity `X-Dev-User` của user được liên kết — production
chờ SSO thật (T05). Gateway không ghi DB platform; mọi authorize + audit xảy ra ở API.
"""
