"""Đọc một trang web cho agent (Spec 124 §2), có chặn SSRF.

Lời gọi đi ra Internet nhân danh agent, nên server không được thành đường vào mạng riêng (metadata ECS/EC2, database,
dịch vụ nội bộ):

- **Chặn ở lúc mở kết nối.** Mọi kết nối TCP (cả sau redirect) đi qua `GuardedBackend`: phân giải tên một lần, mọi địa
  chỉ phải là địa chỉ công khai (`ipaddress.is_global`, không multicast; IPv6 ánh xạ IPv4 xét theo IPv4), rồi nối thẳng
  tới chính địa chỉ đã kiểm. Không có khoảng hở giữa kiểm và nối nên DNS rebinding không lọt; dạng IP lạ (số thập
  phân, bát phân, IPv6) cũng bị xét sau khi phân giải. TLS vẫn kiểm chứng chỉ theo tên miền gốc.
- **URL:** chỉ `http`/`https`, cổng 80/443, không có `user:pass@`, tối đa `MAX_URL_CHARS` ký tự; tối đa
  `MAX_REDIRECTS` lần chuyển hướng, mỗi lần xét lại như URL đầu.
- **Giới hạn:** thời gian toàn bộ `timeout` giây, đọc tối đa `max_bytes` byte (dừng đọc khi vượt), chỉ nhận kiểu nội dung
  văn bản (HTML, text, JSON, XML, CSV, Markdown) và PDF. Không dùng proxy của môi trường (proxy là địa chỉ nội bộ).
- **Trích chữ:** HTML bỏ `script`/`style`/`nav`/`footer`…, giữ tiêu đề, đoạn văn, danh sách, bảng thành dòng chữ; PDF
  đọc chữ bằng `pypdf` (tối đa `MAX_PDF_PAGES` trang). Nội dung trang là dữ liệu không tin cậy (gate của cAI ghi chú).
"""

import ipaddress
import re
import socket
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO

import httpcore
import httpx

MAX_URL_CHARS = 2048
MAX_REDIRECTS = 5
ALLOWED_PORTS = frozenset({80, 443})
DEFAULT_MAX_BYTES = 2_000_000
DEFAULT_TIMEOUT_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 5.0
MAX_PDF_PAGES = 30
USER_AGENT = "cAI-web-fetch/1.0 (+https://cai.hcao.site)"
TEXT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain", "text/markdown", "text/csv", "text/xml",
                        "application/xml", "application/json", "application/ld+json", "application/rss+xml",
                        "application/atom+xml"})
PDF_TYPE = "application/pdf"
ACCEPT = "text/html,application/xhtml+xml,text/plain;q=0.9,application/pdf;q=0.8,*/*;q=0.1"

Resolver = Callable[[str, int], list[str]]


class FetchError(Exception):
    """Không đọc được trang; `code` là mã lỗi ổn định cho model và test."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def system_resolver(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise FetchError("dns_failed", f"không phân giải được tên {host}") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


class AddressGuard:
    """Phân giải và chọn địa chỉ công khai để nối. `allowed` và `ports` khác mặc định chỉ dành cho test (máy chủ HTTP
    local trên cổng ngẫu nhiên)."""

    def __init__(self, resolver: Resolver = system_resolver,
                 allowed: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
                 ports: frozenset[int] = ALLOWED_PORTS) -> None:
        self._resolver = resolver
        self._allowed = tuple(allowed)
        self._ports = ports

    def _permitted(self, value: str) -> bool:
        if public_address(value):
            return True
        address = ipaddress.ip_address(value.split("%", 1)[0])
        return any(address in network for network in self._allowed)

    def pick(self, host: str, port: int) -> str:
        if port not in self._ports:
            raise FetchError("port_blocked", f"chỉ đọc được cổng 80 và 443 (URL dùng cổng {port})")
        addresses = self._resolver(host, port)
        if not addresses:
            raise FetchError("dns_failed", f"không phân giải được tên {host}")
        blocked = [address for address in addresses if not self._permitted(address)]
        if blocked:
            # Một địa chỉ nội bộ là đủ để từ chối: tên trỏ vào mạng riêng không được đọc, kể cả khi có địa chỉ công khai.
            raise FetchError("address_blocked", f"{host} trỏ tới địa chỉ không công khai; không đọc mạng nội bộ")
        return addresses[0]


class GuardedBackend(httpcore.SyncBackend):
    """Mọi kết nối TCP của client đi qua `AddressGuard` và nối tới đúng địa chỉ đã kiểm."""

    def __init__(self, guard: AddressGuard) -> None:
        self._guard = guard

    def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None,
                    socket_options: Iterable | None = None) -> httpcore.NetworkStream:
        address = self._guard.pick(host, port)
        return super().connect_tcp(address, port, timeout=timeout, local_address=local_address,
                                   socket_options=socket_options)


class GuardedTransport(httpx.HTTPTransport):
    """`HTTPTransport` của httpx với pool dùng `GuardedBackend` (httpx không cho truyền network backend)."""

    def __init__(self, guard: AddressGuard) -> None:
        super().__init__(trust_env=False, retries=0)
        self._pool = httpcore.ConnectionPool(ssl_context=httpx.create_ssl_context(), max_connections=4,
                                             max_keepalive_connections=0, network_backend=GuardedBackend(guard))


def check_url(url: str) -> httpx.URL:
    if len(url) > MAX_URL_CHARS:
        raise FetchError("invalid_url", f"URL dài quá {MAX_URL_CHARS} ký tự")
    try:
        parsed = httpx.URL(url.strip())
    except httpx.InvalidURL as exc:
        raise FetchError("invalid_url", "URL không hợp lệ") from exc
    if parsed.scheme not in {"http", "https"}:
        raise FetchError("invalid_url", "chỉ đọc được URL http hoặc https")
    if not parsed.host:
        raise FetchError("invalid_url", "URL thiếu tên máy chủ")
    if parsed.userinfo:
        raise FetchError("invalid_url", "URL không được chứa tên đăng nhập hoặc mật khẩu")
    return parsed


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    content_type: str
    title: str
    text: str
    bytes_read: int
    truncated_bytes: bool
    redirects: int


class WebFetcher:
    def __init__(self, guard: AddressGuard | None = None, *, max_bytes: int = DEFAULT_MAX_BYTES,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS, clock: Callable[[], float] = time.monotonic) -> None:
        self._guard = guard or AddressGuard()
        self._max_bytes = max_bytes
        self._timeout = timeout
        self._clock = clock

    def fetch(self, url: str) -> Page:
        current = check_url(url)
        deadline = self._clock() + self._timeout
        timeout = httpx.Timeout(self._timeout, connect=min(CONNECT_TIMEOUT_SECONDS, self._timeout))
        headers = {"User-Agent": USER_AGENT, "Accept": ACCEPT, "Accept-Language": "vi,en;q=0.8"}
        with httpx.Client(transport=GuardedTransport(self._guard), timeout=timeout, follow_redirects=False,
                          headers=headers) as client:
            for redirects in range(MAX_REDIRECTS + 1):
                try:
                    with client.stream("GET", current) as response:
                        if response.is_redirect:
                            location = response.headers.get("location", "")
                            if not location:
                                raise FetchError("bad_redirect", "trang chuyển hướng không có đích")
                            current = check_url(str(current.join(location)))
                            continue
                        return self._read(response, current, redirects, deadline)
                except FetchError:
                    raise
                except httpx.TimeoutException as exc:
                    raise FetchError("timeout", f"trang không trả lời trong {self._timeout:g} giây") from exc
                except httpx.HTTPError as exc:
                    cause = exc.__cause__ or exc.__context__
                    if isinstance(cause, FetchError):
                        raise cause from None
                    raise FetchError("network_error", f"không kết nối được tới {current.host}") from exc
        raise FetchError("too_many_redirects", f"trang chuyển hướng quá {MAX_REDIRECTS} lần")

    def _read(self, response: httpx.Response, url: httpx.URL, redirects: int, deadline: float) -> Page:
        if response.status_code >= 400:
            raise FetchError("http_error", f"trang trả mã HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower() or "text/html"
        if content_type not in TEXT_TYPES and content_type != PDF_TYPE:
            raise FetchError("unsupported_type", f"không đọc được nội dung kiểu {content_type}")
        declared = response.headers.get("content-length", "")
        if content_type == PDF_TYPE and declared.isdigit() and int(declared) > self._max_bytes:
            raise FetchError("too_large", f"file PDF lớn hơn {self._max_bytes} byte")
        body = bytearray()
        truncated = False
        for chunk in response.iter_bytes():
            if self._clock() > deadline:
                raise FetchError("timeout", f"trang không tải xong trong {self._timeout:g} giây")
            body.extend(chunk)
            if len(body) > self._max_bytes:
                truncated = True
                del body[self._max_bytes:]
                break
        if content_type == PDF_TYPE:
            if truncated:
                raise FetchError("too_large", f"file PDF lớn hơn {self._max_bytes} byte")
            title, text = pdf_text(bytes(body))
        else:
            decoded = bytes(body).decode(response.encoding or "utf-8", errors="replace")
            title, text = html_text(decoded) if content_type in {"text/html", "application/xhtml+xml"} else ("", decoded)
        return Page(url=str(url), status=response.status_code, content_type=content_type, title=title,
                    text=text.strip(), bytes_read=len(body), truncated_bytes=truncated, redirects=redirects)


# --- Trích chữ ---

_SKIP = frozenset({"script", "style", "noscript", "template", "svg", "nav", "footer", "header", "aside", "form",
                   "iframe", "button", "select", "option"})
_BLOCK = frozenset({"p", "div", "section", "article", "main", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                    "blockquote", "pre", "table", "ul", "ol", "dl", "dt", "dd", "figcaption", "hr"})
_VOID = frozenset({"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track",
                   "wbr"})
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANKS = re.compile(r"\n\s*\n+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _VOID:
            if tag in _BLOCK:
                self.parts.append("\n")
            return
        if tag in _SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in _BLOCK and not self._skip:
            self.parts.append("\n")
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                self.parts.append("#" * int(tag[1]) + " ")
            elif tag == "li":
                self.parts.append("- ")
        elif tag in {"td", "th"} and not self._skip:
            self.parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag == "title":
            self._in_title = False
        elif tag in _BLOCK and not self._skip:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_text(markup: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    lines = [_SPACES.sub(" ", line).strip() for line in "".join(parser.parts).split("\n")]
    text = _BLANKS.sub("\n\n", "\n".join(line for line in lines if line not in {"", "-", "|"}))
    return _SPACES.sub(" ", parser.title).strip(), text


def pdf_text(data: bytes) -> tuple[str, str]:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages[:MAX_PDF_PAGES]]
        title = str((reader.metadata or {}).get("/Title") or "").strip()
    except (PdfReadError, ValueError, KeyError) as exc:
        raise FetchError("unreadable", "không đọc được chữ trong file PDF") from exc
    text = "\n\n".join(page.strip() for page in pages if page.strip())
    if len(reader.pages) > MAX_PDF_PAGES:
        text += f"\n\n(Chỉ đọc {MAX_PDF_PAGES} trang đầu trong {len(reader.pages)} trang.)"
    return title, text
