"""ASGI factory của preview Render: API cAI + proxy callback Google MCP chạy cùng container."""

from __future__ import annotations

from hmac import compare_digest, digest
from time import time
from urllib.parse import parse_qs

import httpx
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.auth import get_auth_config
from api.main import create_app as create_api

UPSTREAM = "http://127.0.0.1:8766"
PREVIEW_PROXY_HEADER = b"x-cai-preview-proxy-key"
RENDER_HEALTH_PATHS = frozenset({"/api/health", "/api/health/ready"})
ACCESS_PATH = "/api/preview-access"
ACCESS_COOKIE = "__Host-cai_preview"
GUEST_COOKIE = "__Host-cai_demo_guest"
AUTH_CONFIG_PATH = "/api/v1/auth/config"
PRIVATE_PREVIEW_PATHS = (
    "/api/v1/settings/provider-keys",
    "/api/v1/admin/invites",
    "/api/v1/org/exports",
    "/api/v1/org/deletion",
)
ACCESS_TTL_SECONDS = 86_400
ACCESS_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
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


def access_form(message: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html>
<html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vào bản demo cAI</title>
<style>
  body {{ margin: 0; min-height: 100svh; display: grid; place-items: center; background: #f5f7fa;
          color: #172239; font: 16px system-ui, sans-serif; }}
  main {{ box-sizing: border-box; width: min(26rem, calc(100% - 2rem)); padding: 2rem; background: white;
          border: 1px solid #dfe5ed; border-radius: 1rem; }}
  h1 {{ margin: 0 0 1.5rem; font-size: 1.5rem; }}
  label, input, button {{ display: block; }}
  input, button {{ box-sizing: border-box; width: 100%; margin-top: .5rem; padding: .75rem;
                   border: 1px solid #79869a; border-radius: .5rem; font: inherit; }}
  button {{ margin-top: 1rem; border-color: #174da8; background: #174da8; color: white; cursor: pointer; }}
  p {{ margin: 0; color: #9d241d; }}
</style>
<main><h1>Vào bản demo cAI</h1>
<form action="{ACCESS_PATH}" method="post">
  <label for="code">Mã truy cập demo</label>
  <input id="code" name="code" type="password" required maxlength="128" autocomplete="current-password">
  {message}
  <button type="submit">Tiếp tục</button>
</form></main></html>""", status_code=status, headers={
        **ACCESS_HEADERS,
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
    })


class PreviewAccessGate:
    """Protect the demo API even through an older Vercel deployment."""

    def __init__(self, app: ASGIApp, *, code: str, origin: str, proxy_key: str,
                 guest_users: frozenset[str] = frozenset()) -> None:
        self.app = app
        self.code = code.encode("utf-8")
        self.origin = origin
        self.session_key = digest(proxy_key.encode("utf-8"), b"cai-preview-access:" + self.code, "sha256")
        self.guest_users = guest_users

    def _signature(self, expiry: str, cookie_name: str) -> str:
        message = expiry if cookie_name == ACCESS_COOKIE else f"guest:{expiry}"
        return digest(self.session_key, message.encode("ascii"), "sha256").hex()

    def _authorized(self, scope: Scope, cookie_name: str = ACCESS_COOKIE) -> bool:
        cookie = HTTPConnection(scope).cookies.get(cookie_name, "")
        expiry, _, signature = cookie.partition(".")
        return (len(expiry) == 10 and expiry.isascii() and expiry.isdecimal()
                and int(expiry) > time() and signature.isascii()
                and compare_digest(signature, self._signature(expiry, cookie_name)))

    def _set_session(self, response: Response, cookie_name: str) -> None:
        expiry = str(int(time()) + ACCESS_TTL_SECONDS)
        response.set_cookie(cookie_name, f"{expiry}.{self._signature(expiry, cookie_name)}", max_age=ACCESS_TTL_SECONDS,
                            secure=True, httponly=True, samesite="lax")

    async def _unlock(self, request: Request) -> Response:
        if request.headers.get("origin") != self.origin:
            return Response(status_code=403, headers=ACCESS_HEADERS)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 512:
                return Response(status_code=413, headers=ACCESS_HEADERS)
        try:
            codes = parse_qs(body.decode("ascii"), max_num_fields=1).get("code", [])
        except ValueError:
            codes = []
        if len(codes) != 1 or not compare_digest(codes[0].strip().encode("utf-8"), self.code):
            return access_form('<p role="alert">Mã truy cập chưa đúng.</p>', status=401)

        if request.headers.get("accept") == "application/json":
            response = Response(status_code=204, headers=ACCESS_HEADERS)
        else:
            response = RedirectResponse("/login", status_code=303, headers=ACCESS_HEADERS)
        self._set_session(response, ACCESS_COOKIE)
        return response

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind, path, method = scope["type"], scope.get("path"), scope.get("method")
        if kind == "http" and path == ACCESS_PATH:
            if method == "GET":
                response = access_form()
            elif method == "POST":
                response = await self._unlock(Request(scope, receive))
            else:
                response = Response(status_code=405, headers={**ACCESS_HEADERS, "Allow": "GET, POST"})
            await response(scope, receive, send)
            return
        if kind == "http" and not (path in RENDER_HEALTH_PATHS and method in {"GET", "HEAD"}):
            if not self._authorized(scope):
                if path == AUTH_CONFIG_PATH and method == "GET":
                    config = get_auth_config().model_dump() | {
                        "preview_access_required": not self.guest_users, "preview_guest_enabled": bool(self.guest_users),
                    }
                    response = JSONResponse(config, headers=ACCESS_HEADERS)
                    if self.guest_users:
                        self._set_session(response, GUEST_COOKIE)
                elif (self.guest_users and path is not None and path.startswith("/api/v1/")
                      and self._authorized(scope, GUEST_COOKIE)):
                    private = path.endswith("/google-identity") or any(
                        path == prefix or path.startswith(f"{prefix}/") for prefix in PRIVATE_PREVIEW_PATHS
                    )
                    if private:
                        response = JSONResponse({"code": "preview_private_settings",
                                                 "message": "Thiết lập này chỉ dành cho quản trị deployment."},
                                                status_code=403, headers=ACCESS_HEADERS)
                        await response(scope, receive, send)
                    else:
                        scope.setdefault("state", {})["preview_guest_users"] = self.guest_users
                        await self.app(scope, receive, send)
                    return
                else:
                    response = JSONResponse({"code": "preview_access_required", "message": "Cần mã truy cập demo."},
                                            status_code=401, headers=ACCESS_HEADERS)
                response.delete_cookie(ACCESS_COOKIE, secure=True, httponly=True, samesite="lax")
                await response(scope, receive, send)
                return
        if kind == "websocket" and not self._authorized(scope):
            await send({"type": "websocket.close", "code": 1008})
            return
        await self.app(scope, receive, send)


def create_app(*, allowed_dev_users: frozenset[str] | None = None, proxy_key: str | None = None,
               access_code: str | None = None, access_origin: str | None = None,
               guest_users: frozenset[str] = frozenset()) -> ASGIApp:
    app = create_api()
    app.state.dev_persona_allowlist = allowed_dev_users
    guarded_api: ASGIApp = GoogleOAuthProxy(app)
    if access_code or guest_users:
        if not proxy_key or not access_origin or not access_code:
            raise ValueError("Preview access needs a proxy key, access code and public origin")
        guarded_api = PreviewAccessGate(guarded_api, code=access_code, origin=access_origin, proxy_key=proxy_key,
                                        guest_users=guest_users)
    return PreviewOriginGate(guarded_api, proxy_key) if proxy_key else guarded_api
