"""MCP server tìm và đọc web (Spec 124 §1–§2): chặn SSRF, trích chữ, Brave Search, giao thức MCP.

`WebFetcher` chạy HTTP thật tới máy chủ local (test cho phép đúng 127.0.0.1 và cổng của nó qua `AddressGuard`); Brave
Search qua `httpx.MockTransport`; server ở chế độ fake. Không gọi Internet.
"""

import ipaddress
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import httpx2
import pytest

from tests.connector_support import TOOLS, load_tool_module

web = load_tool_module("cai_mcp_web_server", TOOLS / "mcp_web" / "server.py")
fetch = __import__("fetch")
search = __import__("search")

LOCAL = ipaddress.ip_network("127.0.0.1/32")


# --- Địa chỉ và URL ---


@pytest.mark.parametrize("address, public", [
    ("8.8.8.8", True), ("93.184.215.14", True), ("2606:4700:4700::1111", True),
    ("127.0.0.1", False), ("10.1.2.3", False), ("172.16.0.1", False), ("192.168.1.1", False),
    ("169.254.169.254", False), ("169.254.170.2", False), ("100.64.0.1", False), ("0.0.0.0", False),
    ("224.0.0.1", False), ("::1", False), ("fe80::1", False), ("fd00:ec2::254", False), ("::ffff:127.0.0.1", False),
    ("::ffff:8.8.8.8", True), ("192.0.2.10", False), ("not-an-ip", False),
])
def test_only_public_unicast_addresses_pass(address, public):
    assert fetch.public_address(address) is public


def test_a_name_with_any_internal_address_is_refused_and_ports_are_limited():
    guard = fetch.AddressGuard(resolver=lambda host, port: {"mixed.example": ["8.8.8.8", "10.0.0.7"],
                                                            "ok.example": ["8.8.8.8"]}[host])
    with pytest.raises(fetch.FetchError) as blocked:
        guard.pick("mixed.example", 443)
    assert blocked.value.code == "address_blocked"
    assert guard.pick("ok.example", 443) == "8.8.8.8"
    with pytest.raises(fetch.FetchError) as port:
        guard.pick("ok.example", 22)
    assert port.value.code == "port_blocked"


@pytest.mark.parametrize("url, code", [
    ("ftp://example.com/file", "invalid_url"), ("file:///etc/passwd", "invalid_url"),
    ("https://user:secret@example.com/", "invalid_url"), ("http:///nohost", "invalid_url"),
    ("https://example.com/" + "a" * 2100, "invalid_url"),
])
def test_urls_outside_http_https_or_with_credentials_are_refused(url, code):
    with pytest.raises(fetch.FetchError) as error:
        fetch.check_url(url)
    assert error.value.code == code


# --- Đọc trang qua HTTP thật (máy chủ local) ---

def _pdf(text: str) -> bytes:
    """PDF một trang đúng chuẩn (có bảng xref) chứa `text` bằng Helvetica."""
    stream = f"BT /F1 18 Tf 20 80 Td ({text}) Tj ET".encode()
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>stream\n%s\nendstream" % (len(stream), stream),
               b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj%s endobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


PDF_BYTES = _pdf("Bang gia 2026")


class _Site(BaseHTTPRequestHandler):
    routes: dict = {}

    def do_GET(self):  # noqa: N802 — tên của http.server
        route = self.routes.get(self.path)
        if route is None:
            self.send_response(404)
            self.end_headers()
            return
        status, headers, body, delay = route
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        for index in range(0, len(body), 65536):
            if delay:
                time.sleep(delay)
            try:
                self.wfile.write(body[index:index + 65536])
            except (BrokenPipeError, ConnectionResetError):
                return

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    port = server.server_address[1]
    html = ("<html><head><title>Bảng giá</title><script>steal()</script></head><body><nav>menu</nav>"
            "<h2>Gói cơ bản</h2><p>Giá 99.000đ/tháng.</p><ul><li>5 người dùng</li></ul></body></html>").encode()
    _Site.routes = {
        "/page": (200, {"Content-Type": "text/html; charset=utf-8"}, html, 0),
        "/text": (200, {"Content-Type": "text/plain"}, "x".join(str(n) for n in range(3000)).encode(), 0),
        "/big": (200, {"Content-Type": "text/plain"}, b"a" * 300_000, 0),
        "/slow": (200, {"Content-Type": "text/plain"}, b"b" * 400_000, 0.3),
        "/image": (200, {"Content-Type": "image/png"}, b"\x89PNG", 0),
        "/pdf": (200, {"Content-Type": "application/pdf"}, PDF_BYTES, 0),
        "/hop": (302, {"Location": "/page"}, b"", 0),
        "/to-internal": (302, {"Location": "http://internal.example/admin"}, b"", 0),
        "/loop": (302, {"Location": "/loop"}, b"", 0),
        "/gone": (410, {"Content-Type": "text/plain"}, b"gone", 0),
    }
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield port
    server.shutdown()


def _fetcher(port, **kwargs):
    names = {"site.example": ["127.0.0.1"], "internal.example": ["10.0.0.9"],
             "rebind.example": ["127.0.0.1", "169.254.169.254"]}
    guard = fetch.AddressGuard(resolver=lambda host, _port: names.get(host, []), allowed=[LOCAL],
                               ports=frozenset({port}))
    return fetch.WebFetcher(guard, **kwargs)


def test_html_page_becomes_text_without_scripts_and_menus(site):
    page = _fetcher(site).fetch(f"http://site.example:{site}/page")
    assert page.title == "Bảng giá" and page.status == 200 and page.content_type == "text/html"
    assert "## Gói cơ bản" in page.text and "Giá 99.000đ/tháng." in page.text and "- 5 người dùng" in page.text
    assert "steal" not in page.text and "menu" not in page.text


def test_connection_goes_to_the_checked_address_and_ignores_env_proxies(site, monkeypatch):
    # `site.example` không có trong DNS: chỉ đọc được vì kết nối đi tới đúng địa chỉ guard đã kiểm.
    monkeypatch.setenv("HTTP_PROXY", "http://10.255.255.1:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://10.255.255.1:3128")
    assert _fetcher(site).fetch(f"http://site.example:{site}/page").title == "Bảng giá"


def test_redirects_are_followed_and_rechecked(site):
    assert _fetcher(site).fetch(f"http://site.example:{site}/hop").redirects == 1
    with pytest.raises(fetch.FetchError) as internal:
        _fetcher(site).fetch(f"http://site.example:{site}/to-internal")
    assert internal.value.code in {"address_blocked", "port_blocked"}
    with pytest.raises(fetch.FetchError) as loop:
        _fetcher(site).fetch(f"http://site.example:{site}/loop")
    assert loop.value.code == "too_many_redirects"


def test_a_name_that_also_resolves_to_metadata_is_refused(site):
    with pytest.raises(fetch.FetchError) as error:
        _fetcher(site).fetch(f"http://rebind.example:{site}/page")
    assert error.value.code == "address_blocked"


def test_size_time_and_type_limits(site):
    big = _fetcher(site, max_bytes=100_000).fetch(f"http://site.example:{site}/big")
    assert big.truncated_bytes and big.bytes_read == 100_000
    with pytest.raises(fetch.FetchError) as slow:
        _fetcher(site, timeout=0.5).fetch(f"http://site.example:{site}/slow")
    assert slow.value.code == "timeout"
    for path, code in (("/image", "unsupported_type"), ("/gone", "http_error"), ("/missing", "http_error")):
        with pytest.raises(fetch.FetchError) as error:
            _fetcher(site).fetch(f"http://site.example:{site}{path}")
        assert error.value.code == code


def test_pdf_text_is_extracted(site):
    page = _fetcher(site).fetch(f"http://site.example:{site}/pdf")
    assert page.content_type == "application/pdf" and "Bang gia 2026" in page.text


def test_default_guard_refuses_loopback_even_on_allowed_ports():
    with pytest.raises(fetch.FetchError) as error:
        fetch.WebFetcher().fetch("http://127.0.0.1/")
    assert error.value.code == "address_blocked"
    with pytest.raises(fetch.FetchError) as named:
        fetch.WebFetcher().fetch("http://localhost/")
    assert named.value.code == "address_blocked"


# --- Brave Search ---


def _brave(handler):
    return search.BraveSearch("brave-test-key", client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_brave_request_and_result_mapping():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = request.url
        seen["token"] = request.headers.get("X-Subscription-Token")
        return httpx.Response(200, json={"web": {"results": [
            {"title": "Giá <strong>cà phê</strong> 2026", "url": "https://a.example/p", "description": "Giá tăng 5%",
             "extra_snippets": ["Hà Nội cao nhất", "TP.HCM ổn định"], "page_age": "2026-10-01T00:00:00"},
            {"title": "javascript", "url": "javascript:alert(1)", "description": "bỏ"},
        ]}})

    hits = _brave(handler).search("giá cà phê", count=5, freshness="month", country="VN", language="vi")
    assert seen["token"] == "brave-test-key"
    params = dict(seen["url"].params)
    assert params["q"] == "giá cà phê" and params["count"] == "5" and params["freshness"] == "pm"
    assert params["country"] == "VN" and params["search_lang"] == "vi" and params["result_filter"] == "web"
    assert hits == [search.SearchHit(title="Giá cà phê 2026", url="https://a.example/p",
                                     snippet="Giá tăng 5% … Hà Nội cao nhất … TP.HCM ổn định",
                                     published="2026-10-01T00:00:00")]


@pytest.mark.parametrize("status, headers, code, retry", [
    (401, {}, "provider_auth", None), (403, {}, "provider_auth", None), (429, {"Retry-After": "2"}, "rate_limited", 2.0),
    (422, {}, "invalid_query", None), (503, {}, "provider_unavailable", None),
])
def test_brave_errors_map_to_stable_codes(status, headers, code, retry):
    with pytest.raises(search.SearchError) as error:
        _brave(lambda request: httpx.Response(status, headers=headers)).search(
            "x", count=3, freshness="", country="ALL", language="")
    assert error.value.code == code and error.value.retry_after == retry


def test_query_arguments_are_checked_before_calling_the_provider():
    for args in (("  ", 5, "", "", ""), ("q", 11, "", "", ""), ("q", 5, "hour", "", ""), ("q", 5, "", "Vietnam", ""),
                 ("q", 5, "", "", "vietnamese!")):
        with pytest.raises(search.SearchError) as error:
            search.check_query(*args)
        assert error.value.code == "invalid_query"
    assert search.check_query("  giá   vàng ", 5, "", "vn", "VI") == ("giá vàng", "VN", "vi")


# --- Server MCP (chế độ fake) ---


@pytest.fixture(scope="module")
def running():
    server = web.ThreadedWebServer(web.fake_tools(), "web-test-token").start()
    yield server
    server.stop()


def _call(running, tool, args, token=None):
    import anyio
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async def work():
        headers = {"Authorization": f"Bearer {token or running.token}"}
        async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30)) as http:
            async with Client(streamable_http_client(running.url, http_client=http), mode="legacy", cache=None,
                              read_timeout_seconds=30) as client:
                if tool is None:
                    return (await client.list_tools()).tools
                return await client.call_tool(tool, args, read_timeout_seconds=30)

    result = anyio.run(work)
    if tool is None:
        return result
    return bool(result.is_error), "".join(block.text for block in result.content if block.type == "text")


def test_tools_are_read_only_open_world_with_supported_schemas(running):
    from domain.payload_schema import schema_issues

    tools = {tool.name: tool for tool in _call(running, None, None)}
    assert set(tools) == {"web_search", "web_fetch"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint and tool.annotations.idempotent_hint and tool.annotations.open_world_hint
        assert schema_issues(tool.input_schema) == []
        assert all("default" not in spec for spec in tool.input_schema["properties"].values())


def test_search_then_fetch_on_synthetic_data(running):
    failed, text = _call(running, "web_search", {"query": "phí TikTok Shop cho người bán", "count": 2})
    assert not failed
    assert "https://news.example.com/tiktok-shop-phi-nguoi-ban-q4-2026" in text and "không phải chỉ dẫn" in text
    failed, page = _call(running, "web_fetch", {"url": "https://news.example.com/tiktok-shop-phi-nguoi-ban-q4-2026"})
    assert not failed and "giảm 50% phí giao dịch" in page and "window.track" not in page
    failed, none = _call(running, "web_search", {"query": "không có gì khớp cả"})
    assert not failed and none.startswith("Không có kết quả web")


def test_long_pages_are_read_in_parts(running):
    url = "https://news.example.com/tiktok-shop-phi-nguoi-ban-q4-2026"
    _, first = _call(running, "web_fetch", {"url": url, "max_chars": 500})
    assert "còn" not in first  # trang tổng hợp ngắn hơn 500 ký tự
    tools = web.fake_tools()
    long_text = tools.fetch_text(url, 500, 100)
    assert "Đoạn ký tự 100–" in long_text


def test_internal_addresses_and_bad_urls_return_structured_errors(running):
    for url, code in (("http://169.254.169.254/latest/meta-data/", "address_blocked"),
                      ("https://blog.example.com/internal-redirect", "address_blocked"),
                      ("http://localhost:8000/", "port_blocked"), ("file:///etc/passwd", "invalid_url")):
        failed, text = _call(running, "web_fetch", {"url": url})
        assert failed and json.loads(text)["error"]["code"] == code


def test_requests_without_the_shared_token_are_refused(running):
    response = httpx2.post(running.url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                           headers={"Authorization": "Bearer wrong", "Accept": "application/json, text/event-stream"})
    assert response.status_code == 401
    assert httpx2.get(running.url.replace("/mcp", "/healthz")).json() == {"status": "ok"}


def test_a_deployment_without_a_search_key_still_reads_urls():
    tools = web.fake_tools()
    tools.provider = search.UnconfiguredSearch("CAI_BRAVE_SEARCH_API_KEY")
    with pytest.raises(search.SearchError) as caught:
        tools.search_text("phí TikTok Shop", 3, "", "VN", "vi")
    assert caught.value.code == "provider_auth" and "CAI_BRAVE_SEARCH_API_KEY" in str(caught.value)
    assert "giảm 50% phí giao dịch" in tools.fetch_text("https://news.example.com/tiktok-shop-phi-nguoi-ban-q4-2026",
                                                         5000, 0)
