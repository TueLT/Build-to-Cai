"""Tải file media từ URL do agent đưa (video/ảnh để đăng lên nền tảng) an toàn với SSRF (Spec 133 §5).

URL là dữ liệu không tin cậy (model soạn, có thể bị prompt injection): connector không được tải từ mạng nội bộ của
deployment (metadata ECS/EC2, VPC, localhost). `SafeFetcher.fetch(url)`:

- chỉ `https`, không user/pass trong URL, chỉ cổng 443;
- phân giải tên miền một lần, **mọi** địa chỉ phải là địa chỉ công cộng (`ipaddress.is_global`, loại 169.254.x,
  100.64/10, IPv6 ULA…), rồi kết nối thẳng tới địa chỉ đã kiểm (chống DNS rebinding) với SNI + kiểm chứng chỉ theo tên
  miền gốc; không đi qua proxy của môi trường;
- không theo redirect (3xx → lỗi: dùng URL trực tiếp của file), chỉ nhận 200;
- trần byte (`Content-Length` và đếm khi đọc), timeout kết nối và tổng thời gian;
- nhận diện loại file theo byte đầu (MP4/MOV `ftyp`, WebM, JPEG, WebP, PNG), không tin `Content-Type`.

File lưu ở thư mục tạm, người gọi xóa bằng `FetchedFile.close()` (hoặc `with`). Lỗi là `ConnectorError` mã
`invalid_argument` (URL/loại/kích thước sai) hoặc `provider_unavailable` (máy chủ file không phản hồi).
"""

import http.client
import ipaddress
import os
import socket
import ssl
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from connector_kit import errors
from connector_kit.errors import ConnectorError

DEFAULT_MAX_BYTES = 500 * 1024 * 1024
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_TOTAL_TIMEOUT = 300.0
READ_CHUNK = 1024 * 1024
MAX_URL_CHARS = 2000
VIDEO_TYPES = frozenset({"video/mp4", "video/quicktime", "video/webm"})
IMAGE_TYPES = frozenset({"image/jpeg", "image/webp", "image/png"})

Resolver = Callable[[str, int], list[str]]


def resolve_host(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def sniff(head: bytes) -> str | None:
    """Loại media theo byte đầu file (không tin header của máy chủ)."""
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


@dataclass
class FetchedFile:
    path: str
    size: int
    content_type: str
    url: str

    def read_range(self, start: int, end: int) -> bytes:
        """Byte [start, end] (gồm cả end) của file."""
        with open(self.path, "rb") as handle:
            handle.seek(start)
            return handle.read(end - start + 1)

    def close(self) -> None:
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def __enter__(self) -> "FetchedFile":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS tới đúng địa chỉ IP đã kiểm, SNI và chứng chỉ theo tên miền gốc."""

    def __init__(self, host: str, address: str, *, timeout: float, context: ssl.SSLContext) -> None:
        super().__init__(host, 443, timeout=timeout, context=context)
        self._address = address
        self._context = context

    def connect(self) -> None:
        sock = socket.create_connection((self._address, 443), timeout=self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


ConnectionFactory = Callable[[str, str, float], Any]


def _pinned_connection(host: str, address: str, timeout: float) -> http.client.HTTPSConnection:
    return _PinnedHTTPSConnection(host, address, timeout=timeout, context=ssl.create_default_context())


class SafeFetcher:
    def __init__(self, *, max_bytes: int = DEFAULT_MAX_BYTES, connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
                 total_timeout: float = DEFAULT_TOTAL_TIMEOUT, resolver: Resolver = resolve_host,
                 connection: ConnectionFactory = _pinned_connection, clock: Callable[[], float] = time.monotonic,
                 temp_dir: str | None = None) -> None:
        self.max_bytes = max_bytes
        self.connect_timeout = connect_timeout
        self.total_timeout = total_timeout
        self._resolver = resolver
        self._connection = connection
        self._clock = clock
        self._temp_dir = temp_dir

    @staticmethod
    def check_url(url: str) -> urllib.parse.SplitResult:
        value = (url or "").strip()
        parts = urllib.parse.urlsplit(value)
        if (parts.scheme != "https" or not parts.hostname or len(value) > MAX_URL_CHARS
                or any(ord(char) < 33 for char in value)):
            raise ConnectorError(errors.INVALID_ARGUMENT, "URL media phải là https công khai")
        if parts.username or parts.password:
            raise ConnectorError(errors.INVALID_ARGUMENT, "URL media không được chứa tên đăng nhập hay mật khẩu")
        try:
            port = parts.port
        except ValueError:
            port = -1
        if port not in (None, 443):
            raise ConnectorError(errors.INVALID_ARGUMENT, "URL media phải dùng cổng https mặc định (443)")
        return parts

    def _address(self, host: str) -> str:
        try:
            ipaddress.ip_address(host)
            literal = True
        except ValueError:
            literal = False
        if literal:
            addresses = [host]
        else:
            try:
                addresses = self._resolver(host, 443)
            except (OSError, UnicodeError):
                raise ConnectorError(errors.INVALID_ARGUMENT, f"không phân giải được tên miền {host}") from None
        if not addresses or not all(public_address(address) for address in addresses):
            raise ConnectorError(errors.INVALID_ARGUMENT, "URL media trỏ tới địa chỉ nội bộ hoặc không công khai; chỉ "
                                                          "nhận file trên Internet công cộng")
        return addresses[0]

    def fetch(self, url: str, *, allowed: frozenset[str] = VIDEO_TYPES | IMAGE_TYPES) -> FetchedFile:
        parts = self.check_url(url)
        host = str(parts.hostname)
        address = self._address(host)
        target = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        started = self._clock()
        connection = self._connection(host, address, self.connect_timeout)
        handle, path = tempfile.mkstemp(prefix="cai-media-", dir=self._temp_dir)
        size = 0
        head = b""
        try:
            try:
                connection.request("GET", target, headers={"Host": host, "User-Agent": "cAI-connector/1.0",
                                                           "Accept": "*/*"})
                response = connection.getresponse()
            except (OSError, http.client.HTTPException, ssl.SSLError):
                raise ConnectorError(errors.PROVIDER_UNAVAILABLE, f"máy chủ file {host} không phản hồi") from None
            if 300 <= response.status < 400:
                raise ConnectorError(errors.INVALID_ARGUMENT, "URL media chuyển hướng sang chỗ khác; dùng URL trực "
                                                              "tiếp của file")
            if response.status != 200:
                raise ConnectorError(errors.INVALID_ARGUMENT, f"máy chủ file trả HTTP {response.status}")
            declared = response.getheader("Content-Length")
            if declared and declared.isdigit() and int(declared) > self.max_bytes:
                raise ConnectorError(errors.INVALID_ARGUMENT, f"file lớn hơn trần {self.max_bytes // (1024 * 1024)} MB")
            with os.fdopen(handle, "wb") as out:
                handle = -1
                while True:
                    if self._clock() - started > self.total_timeout:
                        raise ConnectorError(errors.PROVIDER_UNAVAILABLE, "tải file media quá lâu")
                    try:
                        chunk = response.read(READ_CHUNK)
                    except (OSError, http.client.HTTPException):
                        raise ConnectorError(errors.PROVIDER_UNAVAILABLE, "đứt kết nối khi tải file media") from None
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise ConnectorError(errors.INVALID_ARGUMENT,
                                             f"file lớn hơn trần {self.max_bytes // (1024 * 1024)} MB")
                    if len(head) < 16:
                        head = (head + chunk)[:16]
                    out.write(chunk)
            kind = sniff(head)
            if size == 0 or kind is None or kind not in allowed:
                raise ConnectorError(errors.INVALID_ARGUMENT, "file không phải định dạng được nhận (" +
                                     ", ".join(sorted(allowed)) + ")")
            return FetchedFile(path, size, kind, url)
        except BaseException:
            if handle != -1:
                os.close(handle)
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            raise
        finally:
            connection.close()


# --- File media giả (chế độ fake của các connector, test) ---


class FakeMediaFetcher:
    """Thay `SafeFetcher` ở chế độ fake: kiểm URL như thật nhưng không gọi mạng, trả file MP4 tổng hợp. `size` trong
    query của URL chọn kích thước (mặc định 1,5 MB; tối đa 64 MB) để thử tải lên theo đoạn."""

    def __init__(self) -> None:
        self.fetched: list[str] = []

    def fetch(self, url: str, *, allowed: frozenset[str] = VIDEO_TYPES | IMAGE_TYPES) -> FetchedFile:
        parts = SafeFetcher.check_url(url)
        size = int(dict(urllib.parse.parse_qsl(parts.query)).get("size") or 1_500_000)
        size = max(32, min(size, 64 * 1024 * 1024))
        head = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
        kind = sniff(head)
        if kind not in allowed:
            raise ConnectorError(errors.INVALID_ARGUMENT, "file không phải định dạng được nhận")
        handle, path = tempfile.mkstemp(prefix="cai-fake-media-")
        with open(handle, "wb") as out:
            out.write(head)
            remaining = size - len(head)
            block = b"\x00" * (1024 * 1024)
            while remaining > 0:
                out.write(block[:remaining])
                remaining -= len(block)
        self.fetched.append(url)
        return FetchedFile(path, size, str(kind), url)
