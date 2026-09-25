"""Fixture MCP server tất định cho test và E2E (Spec 012 §6): bàn dịch vụ tổng hợp, Streamable HTTP.

Dữ liệu hoàn toàn tổng hợp, không gọi ra ngoài. Tool:

- `lookup_ticket(ticket_id)`, `search_tickets(keyword)`: chỉ đọc (`readOnlyHint: true`);
- `close_ticket(ticket_id)`: khai `destructiveHint: true` để test việc bind tier R/RX bị từ chối
  (không đổi dữ liệu nào, vẫn trả kết quả tổng hợp);
- `slow_lookup(seconds)`, `bulk_export(size)`: chỉ để test timeout và trần kích thước response.

Route phụ `/redirect-mcp` trả 307 sang host khác (`localhost` thay cho `127.0.0.1`) để test việc
client không theo redirect sang origin khác.

Chạy: `uv run --directory backend python ../tools/mcp_fixture/servicedesk_server.py --port 8765`
(endpoint `http://127.0.0.1:8765/mcp`). Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import threading
import time

import anyio
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import RedirectResponse

MCP_PATH = "/mcp"
REDIRECT_PATH = "/redirect-mcp"
# Trần của tool test: giữ fixture không tự làm treo test nếu gọi sai.
MAX_SLOW_SECONDS = 10.0
MAX_BULK_SIZE = 200_000

TICKETS = {
    "TCK-1001": {"ticket_id": "TCK-1001", "title": "Máy in mạng tầng 3 mất kết nối lặp lại",
                 "status": "open", "priority": "cao",
                 "note": "Lần gần nhất: máy in nhận IP mới sau khi khởi động lại (dữ liệu tổng hợp)."},
    "TCK-1002": {"ticket_id": "TCK-1002", "title": "Điểm truy cập Wi-Fi phòng họp chập chờn",
                 "status": "in_progress", "priority": "trung bình",
                 "note": "Đã thay nguồn PoE, đang theo dõi (dữ liệu tổng hợp)."},
    "TCK-1003": {"ticket_id": "TCK-1003", "title": "Máy chấm công không đồng bộ giờ",
                 "status": "closed", "priority": "thấp",
                 "note": "Đồng bộ NTP xong (dữ liệu tổng hợp)."},
}

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _format(ticket: dict[str, str]) -> str:
    return "\n".join(f"{key}: {value}" for key, value in ticket.items())


def build_server() -> MCPServer:
    server = MCPServer(name="cai-fixture-servicedesk", version="1.0.0", log_level="WARNING")

    @server.tool(description="Tra một ticket bàn dịch vụ theo mã (ví dụ TCK-1001); trả tiêu đề, trạng thái, ghi chú.",
                 annotations=READ_ONLY)
    def lookup_ticket(ticket_id: str) -> str:
        ticket = TICKETS.get(ticket_id.strip().upper())
        return _format(ticket) if ticket else f"Không có ticket {ticket_id}."

    @server.tool(description="Tìm ticket có từ khóa trong tiêu đề; trả danh sách mã, tiêu đề và trạng thái.",
                 annotations=READ_ONLY)
    def search_tickets(keyword: str) -> str:
        word = keyword.strip().casefold()
        found = [ticket for ticket in TICKETS.values() if word and word in ticket["title"].casefold()]
        return "\n".join(f"{t['ticket_id']} | {t['title']} | {t['status']}" for t in found) or "Không có ticket khớp."

    @server.tool(description="Đóng ticket (chỉ để test: server tự khai destructiveHint).",
                 annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    def close_ticket(ticket_id: str) -> str:
        return f"Ticket {ticket_id} đã được đánh dấu đóng (fixture, không đổi dữ liệu)."

    @server.tool(description="Tra ticket chậm (chỉ để test timeout).", annotations=READ_ONLY)
    async def slow_lookup(seconds: float) -> str:
        await anyio.sleep(min(max(seconds, 0.0), MAX_SLOW_SECONDS))
        return "Xong."

    @server.tool(description="Xuất nhiều dòng (chỉ để test trần kích thước).", annotations=READ_ONLY)
    def bulk_export(size: int) -> str:
        return "x" * min(max(size, 0), MAX_BULK_SIZE)

    @server.custom_route(REDIRECT_PATH, methods=["GET", "POST", "DELETE"])
    async def redirect_elsewhere(request: Request) -> RedirectResponse:
        port = request.url.port or 80
        return RedirectResponse(f"http://localhost:{port}{MCP_PATH}", status_code=307)

    return server


def build_app():
    # Stateless + JSON response: mỗi request độc lập, kết quả tất định, không giữ session.
    return build_server().streamable_http_app(streamable_http_path=MCP_PATH, stateless_http=True,
                                              json_response=True, host="127.0.0.1")


class _RecordRequests:
    """ASGI middleware cho test: ghi (method, path, header Authorization) của từng request HTTP.

    Chỉ để test kiểm có/không có lời gọi và credential tới đúng server; không log ra đâu.
    """

    def __init__(self, app, sink: list[tuple[str, str, str | None]]) -> None:
        self._app = app
        self._sink = sink

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            authorization = headers.get(b"authorization")
            self._sink.append((scope["method"], scope["path"], authorization.decode() if authorization else None))
        await self._app(scope, receive, send)


class FixtureServer:
    """Chạy fixture trong thread (test); `url` là endpoint MCP, `requests` là các request đã nhận."""

    def __init__(self, port: int = 0) -> None:
        self.requests: list[tuple[str, str, str | None]] = []
        app = _RecordRequests(build_app(), self.requests)
        self._config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        self._server = uvicorn.Server(self._config)
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def start(self, timeout: float = 15.0) -> "FixtureServer":
        self._thread = threading.Thread(target=self._server.run, name="mcp-fixture", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("fixture MCP server không khởi động được")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(port: int = 0) -> FixtureServer:
    return FixtureServer(port).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fixture MCP server (dữ liệu tổng hợp) cho test/E2E")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Fixture chỉ lắng nghe trên loopback")
    uvicorn.run(build_app(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
