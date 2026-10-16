"""Middleware ASGI đọc header `X-CAI-Org` (Spec 087 §7) vào context của request (`task_services.org_context`).

Middleware thuần ASGI (không phải dependency) để giá trị có trong context trước khi endpoint chạy, kể cả endpoint đồng bộ
chạy trong threadpool và stream SSE. Header chỉ chọn org trong các org người dùng là thành viên; org lạ → 403.
"""

from task_services.org_context import ORG_HEADER, reset_requested_org, set_requested_org

_HEADER = ORG_HEADER.lower().encode("latin-1")


class OrgContextMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        value = next((raw.decode("latin-1") for name, raw in scope.get("headers", ()) if name == _HEADER), None)
        token = set_requested_org(value)
        try:
            await self.app(scope, receive, send)
        finally:
            reset_requested_org(token)
