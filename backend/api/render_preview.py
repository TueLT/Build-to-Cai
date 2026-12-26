"""ASGI factory của preview Render: API cAI + proxy callback Google MCP chạy cùng container."""

from __future__ import annotations

from hmac import compare_digest

import httpx
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.main import create_app as create_api

UPSTREAM = "http://127.0.0.1:8766"
PREVIEW_PROXY_HEADER = b"x-cai-preview-proxy-key"
RENDER_HEALTH_PATHS = frozenset({"/api/health", "/api/health/ready"})
HOP_BY_HOP = {"connection", "content-length", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailers", "transfer-encoding", "upgrade"}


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
                   if key.decode("latin1").lower() not in HOP_BY_HOP | {"host", PREVIEW_PROXY_HEADER.decode("ascii")}}
        query = scope.get("query_string", b"").decode("latin1")
        url = f"{UPSTREAM}{scope['path']}" + (f"?{query}" if query else "")
        async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
            upstream = await client.request(scope["method"], url, headers=headers, content=bytes(body))
        response_headers = {key: value for key, value in upstream.headers.items() if key.lower() not in HOP_BY_HOP}
        await Response(upstream.content, status_code=upstream.status_code, headers=response_headers)(scope, receive, send)


class PreviewOriginGate:
    def __init__(self, app: ASGIApp, proxy_key: str) -> None:
        self.app = app
        self.proxy_key = proxy_key.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in {"http", "websocket"}:
            health_check = (
                scope["type"] == "http"
                and scope.get("method") in {"GET", "HEAD"}
                and scope.get("path") in RENDER_HEALTH_PATHS
            )
            keys = [value for name, value in scope.get("headers", []) if name.lower() == PREVIEW_PROXY_HEADER]
            if not health_check and (len(keys) != 1 or not compare_digest(keys[0], self.proxy_key)):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await Response(status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(*, allowed_dev_users: frozenset[str] | None = None, proxy_key: str | None = None) -> ASGIApp:
    app = create_api()
    app.state.dev_persona_allowlist = allowed_dev_users
    oauth_proxy = GoogleOAuthProxy(app)
    return PreviewOriginGate(oauth_proxy, proxy_key) if proxy_key else oauth_proxy
