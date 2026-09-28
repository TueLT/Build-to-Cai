"""Kiểm tra truy cập MCP server cho dashboard quản trị (Spec 013 §2 tab Kết nối, §3).

Là lời gọi ra ngoài nên đi đúng egress guard của gate `tool.execute` (Spec 012 §4, `mcp_client`):
URL chỉ từ env hoặc danh mục connector của binding, allowlist = danh mục (`CAI_MCP_DIRECTORY_FILE`), HTTPS (http chỉ loopback ở
local/test), chặn địa chỉ nội bộ, cùng origin, trần byte. Chỉ `initialize` + `tools/list`, không bao
giờ `tools/call`. Timeout ngắn hơn lời gọi tool (`PROBE_TIMEOUT_SECONDS`, không vượt
`CAI_MCP_TIMEOUT_SECONDS`) và kết quả chỉ cache ngắn (`PROBE_CACHE_SECONDS`) để mở tab nhiều lần
không dội server. Credential (`auth_ref`) chỉ nằm trong header HTTP của phiên kiểm tra; kết quả chỉ
có trạng thái, mã lỗi, thời lượng và danh sách tool (tên, schema, annotation) để so drift.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from integrations.mcp_client import (
    McpCallError, McpSettings, McpTarget, check_egress, connector_settings, list_tools, resolve_server,
    tool_annotations,
)
from template.connectors import McpParams

# Project Lead duyệt 26/09/2026, giữ là hằng số (không env): đủ ngắn để tab mở nhanh khi server treo,
# đủ dài cho server chạy bình thường.
PROBE_TIMEOUT_SECONDS = 5.0
# Project Lead duyệt 26/09/2026, hằng số: "không cache lâu" (Spec 013 §2).
PROBE_CACHE_SECONDS = 30.0

Reachability = Literal["reachable", "unreachable", "blocked", "misconfigured"]
# Mã lỗi của mcp_client → trạng thái hiển thị.
_BLOCKED = frozenset({"not_allowed", "egress_blocked"})
_MISCONFIGURED = frozenset({"config_error", "credential_missing"})


@dataclass(frozen=True)
class ProbeResult:
    origin: str | None
    reachability: Reachability
    error_code: str | None
    latency_ms: int | None
    checked_at: datetime
    # Tool server khai (tên → (inputSchema, annotations)); None khi không kết nối được.
    tools: dict[str, tuple[Any, dict[str, Any]]] | None = None
    cached: bool = False


def _status_of(code: str) -> Reachability:
    if code in _BLOCKED:
        return "blocked"
    if code in _MISCONFIGURED:
        return "misconfigured"
    return "unreachable"


class ConnectorProbe:
    """Kiểm tra theo binding; cache theo (org, server_ref, auth_ref) trong `ttl_seconds`."""

    def __init__(self, *, ttl_seconds: float = PROBE_CACHE_SECONDS, clock: Callable[[], float] = time.monotonic,
                 lister: Callable[[McpTarget, McpSettings], list[Any]] = list_tools,
                 environment: str | None = None) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._lister = lister
        self._environment = environment
        self._cache: dict[tuple[str, str, str | None], tuple[float, ProbeResult]] = {}
        self._lock = threading.Lock()

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def check(self, org_id: str, params: McpParams) -> ProbeResult:
        key = (org_id, params.server_ref, params.auth_ref)
        now = self._clock()
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None and now - hit[0] < self._ttl:
            return replace(hit[1], cached=True)
        result = self._probe(org_id, params)
        with self._lock:
            self._cache[key] = (now, result)
        return result

    def _probe(self, org_id: str, params: McpParams) -> ProbeResult:
        started = time.monotonic()
        checked_at = datetime.now(UTC)
        origin: str | None = None

        def failed(error: McpCallError) -> ProbeResult:
            return ProbeResult(origin=origin, reachability=_status_of(error.code), error_code=error.code,
                               latency_ms=int((time.monotonic() - started) * 1000), checked_at=checked_at)

        try:
            target = resolve_server(params, environment=self._environment, org_id=org_id)
        except McpCallError as error:
            return failed(error)
        origin = target.origin
        try:
            check_egress(target, environment=self._environment)
            base = connector_settings(params)  # giới hạn byte/timeout của mục danh mục (Spec 022 §3)
            settings = replace(base, timeout_seconds=min(base.timeout_seconds, PROBE_TIMEOUT_SECONDS))
            tools = self._lister(target, settings)
        except McpCallError as error:
            return failed(error)
        return ProbeResult(
            origin=origin, reachability="reachable", error_code=None,
            latency_ms=int((time.monotonic() - started) * 1000), checked_at=checked_at,
            tools={tool.name: (tool.input_schema, tool_annotations(tool)) for tool in tools},
        )

