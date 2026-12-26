"""ASGI factory của preview Render: API cAI + proxy callback Google MCP chạy cùng container."""

from __future__ import annotations

from hmac import compare_digest, digest

import httpx
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.main import create_app as create_api

UPSTREAM = "http://127.0.0.1:8766"
HOP_BY_HOP = {"connection", "content-length", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailers", "transfer-encoding", "upgrade"}
DEV_PERSONAS_PATH = "/api/v1/auth/dev-personas"
DEMO_ACCESS_HEADER = "X-CAI-Demo-Access"
DEMO_ACCESS_COOKIE = "__Host-cai_demo_access"


def is_google_oauth_path(path: str) -> bool:
    return path == "/oauth/callback" or path.startswith("/oauth/google/")


class GoogleOAuthProxy:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_google_oauth_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message: Message = await receive()
            body.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break
        headers = {key.decode("latin1"): value.decode("latin1") for key, value in scope.get("headers", [])
                   if key.decode("latin1").lower() not in HOP_BY_HOP | {"host"}}
        query = scope.get("query_string", b"").decode("latin1")
        url = f"{UPSTREAM}{scope['path']}" + (f"?{query}" if query else "")
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            upstream = await client.request(scope["method"], url, headers=headers, content=bytes(body))
        response_headers = {key: value for key, value in upstream.headers.items() if key.lower() not in HOP_BY_HOP}
        await Response(upstream.content, status_code=upstream.status_code, headers=response_headers)(scope, receive, send)


class DemoPersonaGate:
    """Mở thêm người mẫu cho trình duyệt đã nhận link demo riêng."""

    def __init__(self, app: ASGIApp, users: frozenset[str], token: str) -> None:
        self.app = app
        self.users = users
        self.token = token.encode()
        self.cookie_value = digest(self.token, b"cai-render-preview-access", "sha256").hex()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        is_picker = request.method == "GET" and request.url.path == DEV_PERSONAS_PATH
        redeeming = is_picker and compare_digest(request.headers.get(DEMO_ACCESS_HEADER, "").encode(), self.token)
        cookie = request.cookies.get(DEMO_ACCESS_COOKIE, "")
        if redeeming or compare_digest(cookie.encode(), self.cookie_value.encode()):
            request.state.dev_persona_allowlist = self.users

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                if redeeming and message["status"] == 200:
                    response = Response()
                    response.set_cookie(DEMO_ACCESS_COOKIE, self.cookie_value, secure=True, httponly=True, samesite="strict")
                    headers.append("Set-Cookie", response.headers["Set-Cookie"])
            await send(message)

        await self.app(scope, receive, send_with_cookie if is_picker else send)


def create_app(
    *,
    allowed_dev_users: frozenset[str] | None = None,
    gated_dev_users: frozenset[str] = frozenset(),
    demo_access_token: str = "",
) -> ASGIApp:
    app = create_api()
    app.state.dev_persona_allowlist = allowed_dev_users
    preview = GoogleOAuthProxy(app)
    if allowed_dev_users is not None and gated_dev_users and len(demo_access_token) >= 32:
        return DemoPersonaGate(preview, allowed_dev_users | gated_dev_users, demo_access_token)
    return preview
