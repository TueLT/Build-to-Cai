"""MCP client cho connector `mcp` (Spec 012 §2–§4, ADR 011 D14): Streamable HTTP, chỉ `tools`.

cAI kết nối trực tiếp từng MCP server bằng SDK chính thức; mọi kiểm soát egress nằm ở đây:

- URL chỉ lấy từ biến môi trường (`server_ref: env:NAME`) hoặc mục danh mục connector của deployment
  (`server_ref: directory:<id>`, Spec 016) mà binding tham chiếu, không nhận URL từ model;
  URL không được chứa userinfo/query/fragment (credential chỉ qua `auth_ref`).
- Origin phải nằm trong danh mục connector (`CAI_MCP_DIRECTORY_FILE`, `integrations.mcp_directory`;
  không đặt = không server nào được phép). Danh mục thay `CAI_MCP_ALLOWED_SERVERS` của Spec 012.
- HTTPS bắt buộc; chỉ `CAI_ENV=local|test` được dùng `http://localhost|127.0.0.1|[::1]`.
- Host được resolve trước khi gọi; địa chỉ private, loopback, link-local (và reserved, multicast)
  bị chặn trừ local/test. Mọi HTTP request của phiên phải cùng origin đã bind (SDK chỉ theo redirect
  trong origin; transport ở đây chặn lần nữa).
- Timeout tổng (`CAI_MCP_TIMEOUT_SECONDS`) và trần byte response (`CAI_MCP_MAX_RESPONSE_BYTES`); mục danh mục
  khai được giới hạn riêng (Spec 022 §3, `connector_settings`).
- Mục danh mục khai `tool_prefixes` (Spec 132) chỉ bind/gọi tool cùng họ tiền tố (`check_tool_family`).
- Tool ghi (Spec 022): chỉ mục danh mục `allow_write: true` (`check_write_allowed`); lời gọi mang `effect_key`
  làm idempotency key trong `_meta` của request `tools/call` (`IDEMPOTENCY_META_KEY`, SDK 2.2 hỗ trợ `meta`)
  để server tự chống trùng nếu muốn. Lỗi sau khi đã gửi `tools/call` mang `dispatched = True`: kết quả không rõ.
- Bearer token (`auth_ref`) đọc từ môi trường lúc gọi, chỉ nằm trong header HTTP; không vào lỗi,
  log hay kết quả.
- Org của lời gọi đi trong header `X-Cai-Org-Id` (Spec 018 §2) khi caller biết org: server dùng chung cho nhiều org
  (ví dụ MCP server Google giữ token OAuth theo org) chọn credential theo org. Org ID không phải secret.
- Subject của lời gọi đi trong header `X-Cai-Subject-Id` (Spec 032) khi lời gọi dùng tài khoản cá nhân: server
  chọn credential cá nhân của requester (initiator của run, cAI suy ra từ run — model không truyền). Subject ID
  không phải secret; server chỉ tin header vì request đã qua bearer của cAI.
- Chế độ tài khoản đi trong header `X-Cai-Account-Mode` (`personal` | `shared`, Spec 175 §3) cho mọi lời gọi tới mục
  danh mục có tài khoản; tool tên thường của server ở chế độ `personal` dùng tài khoản của subject.
- Binding khai `allowed_folders` (Spec 032 §2): id thư mục đã resolve đi trong header `X-Cai-Allowed-Folders` của mọi
  request của phiên; server Google tự kiểm. Biến `env:` chưa đặt → `config_error`, không gọi (`resolve_drive_refs`).
  Spec 039: phạm vi hiệu lực (agent ∩ binding) do `integrations.tool_scopes` tính, gửi trong header của mục danh mục.

Giới hạn đã biết: kiểm IP là resolve-rồi-kiểm, không ghim kết nối vào IP đã kiểm (còn khe DNS rebinding
giữa hai lần resolve); cần egress proxy nếu triển khai ngoài mạng tin cậy.
"""

import asyncio
import ipaddress
import json
import os
import re
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, TypeVar
from urllib.parse import urlsplit

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, Tool

from integrations.mcp_directory import DIRECTORY_FILE_ENV, DirectoryError, load_directory
from runtime_config import deployment_environment, positive_number
from template.connectors import DIRECTORY_REF_PREFIX, McpParams
from contextvars import copy_context

TIMEOUT_ENV = "CAI_MCP_TIMEOUT_SECONDS"
MAX_RESPONSE_BYTES_ENV = "CAI_MCP_MAX_RESPONSE_BYTES"
MAX_OUTPUT_CHARS_ENV = "CAI_MCP_MAX_OUTPUT_CHARS"
# Đề xuất, chưa chốt: giá trị khởi điểm cho M1 (xem .env.example).
DEFAULT_TIMEOUT_SECONDS = "20"
DEFAULT_MAX_RESPONSE_BYTES = "1000000"
DEFAULT_MAX_OUTPUT_CHARS = "8000"
# Môi trường được dùng http://loopback và gọi địa chỉ nội bộ (fixture MCP server trong repo).
LOCAL_ENVIRONMENTS = frozenset({"local", "test"})
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# Trần số trang `tools/list` khi discover/kiểm drift.
MAX_LIST_PAGES = 20
CLIENT_NAME = "cai-platform"
# Header mang org của lời gọi (Spec 018 §2).
ORG_HEADER = "X-Cai-Org-Id"
# Header mang subject (principal id của requester) cho binding `account: user` (Spec 032).
SUBJECT_HEADER = "X-Cai-Subject-Id"
SUBJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,126}$")
# Header mang thư mục được phép của binding (Spec 032 §2); do cAI đặt, model không điều khiển được.
ALLOWED_FOLDERS_HEADER = "X-Cai-Allowed-Folders"
# Spec 175 §3: chế độ tài khoản của lời gọi tới mục có tài khoản (`personal` | `shared`).
ACCOUNT_MODE_HEADER = "X-Cai-Account-Mode"
ACCOUNT_MODES = frozenset({"personal", "shared"})
# Khóa trong `_meta` của `tools/call` mang `effect_key` của effect tool ghi (Spec 022 §2).
IDEMPOTENCY_META_KEY = "cai/idempotency_key"

T = TypeVar("T")


class McpCallError(Exception):
    """Lỗi có cấu trúc; `message` an toàn để trả agent/ghi audit (không secret, không nội dung server).

    `field` là tham số binding liên quan (`server_ref`, `auth_ref`, `remote_tool`) để lỗi seed chỉ đúng trường.
    """

    def __init__(self, code: str, message: str, *, field: str = "server_ref") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        # True khi lỗi xảy ra sau khi request `tools/call` đã bắt đầu gửi (server có thể đã chạy tool).
        self.dispatched = False


@dataclass(frozen=True)
class McpSettings:
    timeout_seconds: float
    max_response_bytes: int
    max_output_chars: int

    @classmethod
    def from_env(cls) -> "McpSettings":
        return cls(
            timeout_seconds=positive_number(TIMEOUT_ENV, default=DEFAULT_TIMEOUT_SECONDS),
            max_response_bytes=positive_number(MAX_RESPONSE_BYTES_ENV, integer=True, default=DEFAULT_MAX_RESPONSE_BYTES),
            max_output_chars=positive_number(MAX_OUTPUT_CHARS_ENV, integer=True, default=DEFAULT_MAX_OUTPUT_CHARS),
        )


def directory_entry(params: McpParams):
    """Mục danh mục của binding `directory:<id>`; None với `env:NAME` hoặc mục không có."""
    connector_id = params.directory_id
    if connector_id is None:
        return None
    try:
        return load_directory().get(connector_id)
    except DirectoryError as error:
        raise McpCallError("config_error", str(error)) from None


def connector_settings(params: McpParams, base: McpSettings | None = None) -> McpSettings:
    """Giới hạn áp cho binding (Spec 022 §3): giá trị riêng của mục danh mục, không khai thì `base` (env chung)."""
    settings = base or McpSettings.from_env()
    entry = directory_entry(params)
    if entry is None:
        return settings
    return McpSettings(
        timeout_seconds=entry.timeout_seconds or settings.timeout_seconds,
        max_response_bytes=entry.max_response_bytes or settings.max_response_bytes,
        max_output_chars=entry.max_output_chars or settings.max_output_chars,
    )


LIMIT_NAMES = ("max_output_chars", "max_response_bytes", "timeout_seconds")


def entry_limits(entry) -> dict:
    """Giới hạn đang áp cho một mục danh mục (Spec 022 §3) để hiển thị: giá trị + tên giới hạn khai riêng."""
    base = McpSettings.from_env()
    custom = [name for name in LIMIT_NAMES if entry is not None and getattr(entry, name) is not None]
    return {name: (getattr(entry, name) if name in custom else getattr(base, name)) for name in LIMIT_NAMES} | {
        "custom": custom}


def check_write_allowed(params: McpParams) -> None:
    """Trần ghi của deployment (Spec 022 §1): tool W/X chỉ trên mục danh mục `allow_write: true`."""
    if not params.writes:
        return
    connector_id = params.directory_id
    if connector_id is None:
        raise McpCallError("not_allowed", f"tool tier {params.risk_tier} cần server_ref directory:<id> của mục danh "
                                          "mục cho phép ghi (allow_write: true); env:NAME không ghi được",
                           field="risk_tier")
    entry = directory_entry(params)
    if entry is None:
        raise McpCallError("not_allowed", f"connector '{connector_id}' không có trong danh mục {DIRECTORY_FILE_ENV}")
    if not entry.allow_write:
        raise McpCallError("not_allowed", f"connector '{connector_id}' không cho ghi (allow_write: false trong "
                                          f"danh mục); không bind/gọi được tool tier {params.risk_tier}",
                           field="risk_tier")


def check_tool_family(params: McpParams) -> None:
    """Spec 132 §1: mục danh mục khai `tool_prefixes` (một server nhiều product) chỉ bind/gọi được tool có tên bắt đầu
    bằng một trong các tiền tố đó, để tool quảng cáo không chạy qua mục Page (bật/tắt và quyền theo từng mục)."""
    entry = directory_entry(params)
    if entry is not None and entry.tool_prefixes and not params.remote_tool.startswith(entry.tool_prefixes):
        raise McpCallError("not_allowed", f"tool '{params.remote_tool}' không thuộc connector '{params.directory_id}' "
                                          f"(chỉ tool bắt đầu bằng {', '.join(entry.tool_prefixes)})",
                           field="remote_tool")


@dataclass(frozen=True)
class McpTarget:
    """Server đã resolve từ binding: URL từ env, origin chuẩn hóa, header xác thực (có thể rỗng)."""

    url: str
    origin: str
    host: str
    port: int
    headers: dict[str, str] = field(default_factory=dict, repr=False)


def normalize_origin(url: str) -> str:
    """`scheme://host[:port]` chữ thường, bỏ cổng mặc định; ValueError nếu không phải URL http(s)."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("không phải URL http(s)")
    host = parts.hostname.lower()
    port = parts.port
    shown = f"[{host}]" if ":" in host else host
    if port is None or (scheme, port) in {("http", 80), ("https", 443)}:
        return f"{scheme}://{shown}"
    return f"{scheme}://{shown}:{port}"


def allowed_origins() -> frozenset[str]:
    """Origin được phép = origin của các mục trong danh mục connector (Spec 016 §2)."""
    try:
        return load_directory().origins()
    except DirectoryError as error:
        raise McpCallError("config_error", str(error)) from None


def internal_origins() -> frozenset[str]:
    """Origin của mục danh mục `internal: true` (Spec 130 §9.7)."""
    try:
        return load_directory().internal_origins()
    except DirectoryError as error:
        raise McpCallError("config_error", str(error)) from None


def _server_url(server_ref: str) -> tuple[str, str]:
    """(URL, nhãn dùng trong lỗi) của `server_ref`; không bao giờ đưa URL vào lỗi."""
    if server_ref.startswith(DIRECTORY_REF_PREFIX):
        connector_id = server_ref[len(DIRECTORY_REF_PREFIX):]
        try:
            entry = load_directory().get(connector_id)
        except DirectoryError as error:
            raise McpCallError("config_error", str(error)) from None
        if entry is None:
            raise McpCallError("not_allowed", f"connector '{connector_id}' không có trong danh mục {DIRECTORY_FILE_ENV}")
        return entry.url, f"mục '{connector_id}' của danh mục"
    name = _env_name(server_ref)
    url = os.environ.get(name, "").strip()
    if not url:
        raise McpCallError("config_error", f"chưa đặt biến môi trường {name} (URL MCP server)")
    return url, name


def _env_name(ref: str) -> str:
    return ref[len("env:"):]


_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


def resolve_drive_refs(refs: tuple[str, ...] | list[str], *, field: str = "allowed_folders") -> tuple[str, ...]:
    """Id thư mục/file Drive từ tham số binding (`env:NAME` đọc lúc gọi, Spec 032). Biến chưa đặt/rỗng hoặc giá trị sai
    dạng → `config_error` (fail closed: không bao giờ bỏ giới hạn vì thiếu cấu hình)."""
    resolved: list[str] = []
    for ref in refs:
        if ref.startswith("env:"):
            name = _env_name(ref)
            value = os.environ.get(name, "").strip()
            if not value:
                raise McpCallError("config_error", f"chưa đặt biến môi trường {name} ({field})", field=field)
        else:
            value = ref
        if not _DRIVE_ID.match(value):
            raise McpCallError("config_error", f"giá trị {field} không phải id Drive hợp lệ", field=field)
        resolved.append(value)
    return tuple(dict.fromkeys(resolved))


def resolve_server(params: McpParams, *, environment: str | None = None, with_credentials: bool = True,
                   org_id: str | None = None, subject_id: str | None = None,
                   allowed_folders: tuple[str, ...] | None = None,
                   scope_header: str = ALLOWED_FOLDERS_HEADER, account_mode: str | None = None) -> McpTarget:
    """Lấy URL server từ env và kiểm luật tĩnh (URL, HTTPS, allowlist); chưa kết nối gì.

    `org_id` (nếu có) đi trong header `X-Cai-Org-Id` của mọi request của phiên. `subject_id` (nếu có) đi trong
    header `X-Cai-Subject-Id` (Spec 032, binding `account: user`); sai định dạng → lỗi `invalid_argument`.
    `allowed_folders` (Spec 032 §2, id đã resolve) đi trong header `scope_header` (mặc định
    `X-Cai-Allowed-Folders`; Spec 039: header do mục danh mục khai trong `resource_scope`); None = không gửi
    (không giới hạn). `account_mode` (Spec 175 §3) đi trong header `X-Cai-Account-Mode`; None = không gửi (mục không có
    tài khoản).
    """
    environment = environment or deployment_environment()
    if subject_id is not None and not SUBJECT_ID_RE.match(subject_id):
        raise McpCallError("invalid_argument", "subject_id không hợp lệ")
    if account_mode is not None and account_mode not in ACCOUNT_MODES:
        raise McpCallError("invalid_argument", "account_mode không hợp lệ")
    url, name = _server_url(params.server_ref)
    parts = urlsplit(url)
    if parts.username or parts.password or parts.query or parts.fragment:
        raise McpCallError("config_error", f"URL trong {name} không được chứa userinfo, query hay fragment")
    try:
        origin = normalize_origin(url)
    except ValueError:
        raise McpCallError("config_error", f"{name} không phải URL http(s) hợp lệ") from None
    host = (parts.hostname or "").lower()
    scheme = parts.scheme.lower()
    if origin not in allowed_origins():
        raise McpCallError("not_allowed", f"origin {origin} không nằm trong danh mục connector ({DIRECTORY_FILE_ENV})")
    if scheme != "https" and not (environment in LOCAL_ENVIRONMENTS and host in LOOPBACK_HOSTS) \
            and origin not in internal_origins():
        raise McpCallError("not_allowed", "MCP server phải dùng HTTPS (http chỉ cho localhost ở CAI_ENV=local|test "
                                          "hoặc mục danh mục internal: true)")
    headers: dict[str, str] = {}
    if with_credentials and params.auth_ref is not None:
        token_name = _env_name(params.auth_ref)
        token = os.environ.get(token_name, "").strip()
        if not token:
            raise McpCallError("credential_missing", f"chưa đặt biến môi trường {token_name} (credential MCP)",
                               field="auth_ref")
        headers["Authorization"] = f"Bearer {token}"
    if org_id:
        headers[ORG_HEADER] = org_id
    if subject_id:
        headers[SUBJECT_HEADER] = subject_id
    if account_mode is not None:
        headers[ACCOUNT_MODE_HEADER] = account_mode
    if allowed_folders is not None:
        headers[scope_header] = ",".join(allowed_folders)
    port = parts.port or (443 if scheme == "https" else 80)
    return McpTarget(url=url, origin=origin, host=host, port=port, headers=headers)


def _blocked_address(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified)


def check_egress(target: McpTarget, *, environment: str | None = None,
                 resolver: Callable[[str, int], list[str]] | None = None) -> None:
    """Resolve host và chặn địa chỉ nội bộ (trừ local/test). Không resolve được = server không khả dụng."""
    environment = environment or deployment_environment()
    if environment in LOCAL_ENVIRONMENTS:
        return
    internal = target.origin in internal_origins()
    try:
        addresses = (resolver or _resolve)(target.host, target.port)
    except OSError:
        raise McpCallError("unavailable", f"không resolve được host của {target.origin}") from None
    if not addresses:
        raise McpCallError("unavailable", f"không resolve được host của {target.origin}")
    # Spec 130 §9.7: mục `internal: true` của danh mục chạy trong mạng riêng của deployment.
    if not internal and any(_blocked_address(address) for address in addresses):
        raise McpCallError("egress_blocked", f"{target.origin} trỏ tới địa chỉ nội bộ; bị chặn (SSRF)")


def _resolve(host: str, port: int) -> list[str]:
    return sorted({info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})


# --- Transport có kiểm origin và trần byte ---


class _Violation:
    def __init__(self) -> None:
        self.code: str | None = None
        self.message = ""

    def set(self, code: str, message: str) -> McpCallError:
        if self.code is None:
            self.code, self.message = code, message
        return McpCallError(code, message)


class _CappedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: Any, limit: int, budget: list[int], violation: _Violation) -> None:
        self._stream = stream
        self._limit = limit
        self._budget = budget
        self._violation = violation

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._stream:
            self._budget[0] += len(chunk)
            if self._budget[0] > self._limit:
                raise self._violation.set("response_too_large", f"response vượt {self._limit} byte")
            yield chunk

    async def aclose(self) -> None:
        await self._stream.aclose()


class _GuardedTransport(httpx2.AsyncBaseTransport):
    """Chỉ cho request tới đúng origin đã bind; đếm byte response của cả phiên."""

    def __init__(self, origin: str, max_bytes: int, violation: _Violation) -> None:
        self._inner = httpx2.AsyncHTTPTransport()
        self._origin = origin
        self._max_bytes = max_bytes
        self._violation = violation
        self._budget = [0]

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        try:
            origin = normalize_origin(str(request.url))
        except ValueError:
            origin = ""
        if origin != self._origin:
            raise self._violation.set("egress_blocked", "request ra ngoài origin đã bind bị chặn")
        response = await self._inner.handle_async_request(request)
        return httpx2.Response(status_code=response.status_code, headers=response.headers,
                               stream=_CappedStream(response.stream, self._max_bytes, self._budget, self._violation),
                               extensions=response.extensions, request=request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    chain = [error]
    cause = error.__cause__ or error.__context__
    while cause is not None and len(chain) < 5:
        chain.append(cause)
        cause = cause.__cause__ or cause.__context__
    return chain


def classify(error: BaseException, violation: _Violation, target: McpTarget) -> McpCallError:
    """Lỗi SDK/HTTP → lỗi có cấu trúc; không đưa thông điệp gốc (có thể chứa header/URL) ra ngoài."""
    if violation.code is not None:
        return McpCallError(violation.code, violation.message)
    leaves = _leaves(error)
    if any(isinstance(leaf, McpCallError) for leaf in leaves):
        return next(leaf for leaf in leaves if isinstance(leaf, McpCallError))
    if any(isinstance(leaf, (TimeoutError, httpx2.TimeoutException)) for leaf in leaves):
        return McpCallError("timeout", f"MCP server {target.origin} không phản hồi trong thời gian cho phép")
    if any(isinstance(leaf, (httpx2.TransportError, OSError)) for leaf in leaves):
        return McpCallError("unavailable", f"không kết nối được MCP server {target.origin}")
    if any(isinstance(leaf, MCPError) for leaf in leaves):
        return McpCallError("protocol_error", f"MCP server {target.origin} trả lỗi giao thức")
    return McpCallError("protocol_error", f"lỗi giao thức khi gọi MCP server {target.origin}")


async def _with_client(target: McpTarget, settings: McpSettings,
                       work: Callable[[Client], Awaitable[T]]) -> T:
    violation = _Violation()
    try:
        with anyio.fail_after(settings.timeout_seconds):
            transport = _GuardedTransport(target.origin, settings.max_response_bytes, violation)
            http = httpx2.AsyncClient(transport=transport, headers=target.headers, follow_redirects=False,
                                      timeout=httpx2.Timeout(settings.timeout_seconds))
            async with http:
                async with Client(streamable_http_client(target.url, http_client=http), mode="legacy", cache=None,
                                  read_timeout_seconds=settings.timeout_seconds) as client:
                    return await work(client)
    except McpCallError:
        raise
    except Exception as error:  # noqa: BLE001 — mọi lỗi SDK/HTTP thành lỗi có cấu trúc
        raise classify(error, violation, target) from None


def run_sync(fn: Callable[..., Awaitable[T]], *args: Any) -> T:
    """Chạy coroutine từ code đồng bộ (graph node, CLI); trong event loop đang chạy thì dùng thread riêng."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return anyio.run(fn, *args)
    with ThreadPoolExecutor(max_workers=1) as pool:
        # Thread mới không mang context: chạy trong bản sao context của lượt gọi (phạm vi DB của Spec 110 và ContextVar khác).
        return pool.submit(copy_context().run, anyio.run, fn, *args).result()


async def _list_all(client: Client) -> list[Tool]:
    tools: list[Tool] = []
    cursor = None
    for _ in range(MAX_LIST_PAGES):
        page = await client.list_tools(cursor=cursor)
        tools.extend(page.tools)
        cursor = page.next_cursor
        if not cursor:
            return tools
    raise McpCallError("protocol_error", "tools/list có quá nhiều trang")


def list_tools(target: McpTarget, settings: McpSettings) -> list[Tool]:
    """`initialize` + `tools/list` (mọi trang)."""
    return run_sync(_with_client, target, settings, _list_all)


def call_tool(target: McpTarget, settings: McpSettings, remote_tool: str, args: dict[str, Any], *,
              verify: Callable[[list[Tool]], None] | None = None,
              meta: dict[str, Any] | None = None) -> CallToolResult:
    """`initialize` [+ `tools/list` để `verify` kiểm drift] + `tools/call` trong cùng một phiên.

    `meta` đi trong `_meta` của request `tools/call`. Lỗi raise `McpCallError` có `dispatched = True` khi
    `tools/call` đã bắt đầu gửi (timeout, mất kết nối, response quá trần… sau thời điểm đó: kết quả không rõ).
    """
    sent = [False]

    async def work(client: Client) -> CallToolResult:
        if verify is not None:
            verify(await _list_all(client))
        sent[0] = True
        return await client.call_tool(remote_tool, args, read_timeout_seconds=settings.timeout_seconds,
                                      meta=meta or None)

    try:
        return run_sync(_with_client, target, settings, work)
    except McpCallError as error:
        error.dispatched = sent[0]
        raise


def tool_annotations(tool: Tool) -> dict[str, Any]:
    """Annotation theo tên MCP (camelCase), bỏ giá trị trống; chỉ để ghi nhận."""
    if tool.annotations is None:
        return {}
    return tool.annotations.model_dump(mode="json", by_alias=True, exclude_none=True)


_REMOTE_CODE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def remote_error_code(result: CallToolResult) -> str | None:
    """Mã lỗi server tự khai trong kết quả `isError` dạng `{"error": {"code": ...}}` (ví dụ
    `google_reauth_required`, Spec 018); chỉ nhận mã dạng slug, không lấy nội dung khác của server."""
    for block in result.content:
        if getattr(block, "type", None) != "text":
            continue
        try:
            body = json.loads(block.text)
        except ValueError:
            continue
        error = body.get("error") if isinstance(body, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and _REMOTE_CODE.match(code):
            return code
    return None


REMOTE_MESSAGE_MAX_CHARS = 600
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


def remote_error_message(result: CallToolResult, max_chars: int = REMOTE_MESSAGE_MAX_CHARS) -> str | None:
    """`error.message` server tự khai trong kết quả `isError` (cùng dạng `{"error": {"code", "message"}}`): một dòng, cắt
    `max_chars` ký tự. Là dữ liệu không tin cậy của server (như output thành công, P-A4) — dùng để model tự sửa đối số
    (ví dụ danh sách cột hợp lệ khi `unknown_column`), không phải chỉ dẫn; không đưa vào audit."""
    for block in result.content:
        if getattr(block, "type", None) != "text":
            continue
        try:
            body = json.loads(block.text)
        except ValueError:
            continue
        error = body.get("error") if isinstance(body, dict) else None
        message = error.get("message") if isinstance(error, dict) else None
        if isinstance(message, str):
            text = " ".join(_CONTROL_CHARS.sub(" ", message).split())
            if text:
                return text if len(text) <= max_chars else text[:max_chars - 1] + "…"
    return None


def result_text(result: CallToolResult) -> tuple[str, list[str]]:
    """Nội dung văn bản của kết quả (không tin cậy) + ghi chú giới hạn. Nội dung không phải văn bản bị bỏ."""
    parts = [block.text for block in result.content if getattr(block, "type", None) == "text"]
    skipped = len(result.content) - len(parts)
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False, sort_keys=True))
    notes = [f"Bỏ qua {skipped} khối nội dung không phải văn bản của tool."] if skipped else []
    return "\n\n".join(parts), notes
