"""Trợ giúp test cho connector dựng trên `tools/connector_kit` (Spec 130): nạp gói kit, đi luồng OAuth giả qua HTTP.

`tools/` được thêm vào **cuối** `sys.path` (không che package nào của backend) để `import connector_kit` và nạp server
connector như khi chạy thật.
"""

import importlib.util
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

import httpx2

TOOLS = Path(__file__).resolve().parents[2] / "tools"
if str(TOOLS) not in sys.path:
    sys.path.append(str(TOOLS))


def load_tool_module(name: str, path: Path):
    """Nạp file server dưới tên riêng (nhiều server cùng tên `server.py`)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def admin_headers(running, org: str, connector: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {running.token}", "X-Cai-Org-Id": org}
    return headers | ({"X-Cai-Connector-Id": connector} if connector else {})


def consent_links(running, authorization_url: str) -> list[tuple[str, str]]:
    """Các link (nhãn, href) trên màn đồng ý giả của server."""
    page = httpx2.get(authorization_url if authorization_url.startswith("http") else running.origin + authorization_url)
    assert page.status_code == 200, page.text
    return [(text, href.replace("&amp;", "&")) for href, text in re.findall(r'<a href="([^"]+)">([^<]+)</a>', page.text)]


def connect(running, org: str, connector: str, *, identity: str | None = None, read_only: bool = False,
            subject: str | None = None, account_id: str | None = None, return_hint: str | None = None,
            deny: bool = False) -> httpx2.Response:
    """Đi hết luồng: start (bearer) → màn đồng ý giả → callback. Trả response callback (303 về trang Kết nối)."""
    body: dict[str, Any] = {"return_hint": return_hint or connector}
    if subject:
        body["subject"] = subject
    if account_id:
        body["account_id"] = account_id
    started = httpx2.post(f"{running.origin}/admin/oauth/start", json=body,
                          headers=admin_headers(running, org, connector))
    assert started.status_code == 200, started.text
    links = consent_links(running, started.json()["authorization_url"])
    if deny:
        href = next(href for text, href in links if text == "Từ chối")
    else:
        allows = [(text, href) for text, href in links if text.startswith("Cho phép")]
        index = 0
        if identity is not None:
            index = next(i for i, (text, _) in enumerate(allows) if identity in text)
        href = allows[index][1]
        if read_only:
            position = links.index(allows[index])
            href = links[position + 1][1]
    return httpx2.get(running.origin + href, follow_redirects=False)


def redirect_query(response: httpx2.Response) -> dict[str, str]:
    assert response.status_code == 303, response.text
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(response.headers["location"]).query))


def mcp_call(running, org: str, tool: str, args: dict[str, Any], *, subject: str | None = None,
             idempotency_key: str | None = None) -> tuple[bool, dict[str, Any]]:
    """Gọi tool qua MCP như cAI (bearer + header org/subject); trả (is_error, JSON)."""
    import json

    import anyio
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    headers = admin_headers(running, org) | ({"X-Cai-Subject-Id": subject} if subject else {})
    meta = {"cai/idempotency_key": idempotency_key} if idempotency_key else None

    async def work():
        async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30)) as http:
            async with Client(streamable_http_client(running.url, http_client=http), mode="legacy", cache=None,
                              read_timeout_seconds=30) as client:
                return await client.call_tool(tool, args, read_timeout_seconds=30, meta=meta)

    result = anyio.run(work)
    text = "".join(block.text for block in result.content if getattr(block, "type", None) == "text")
    return bool(result.is_error), json.loads(text) if text else {}


def list_tools(running, org: str = "org-x") -> list[Any]:
    import anyio
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async def work():
        async with httpx2.AsyncClient(headers=admin_headers(running, org), timeout=httpx2.Timeout(30)) as http:
            async with Client(streamable_http_client(running.url, http_client=http), mode="legacy", cache=None,
                              read_timeout_seconds=30) as client:
                return (await client.list_tools()).tools

    return anyio.run(work)
