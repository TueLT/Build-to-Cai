"""Proxy egress của một phiên máy tính (Spec 172 §5).

Chromium của phiên bắt buộc đi qua proxy này (`--proxy-server`, `--proxy-bypass-list=<-loopback>`). Proxy:

- nhận `CONNECT host:port` (HTTPS, WSS) và request HTTP dạng absolute-form (một request mỗi kết nối, `Connection:
  close` về phía upstream);
- quyết theo `NetworkRules.evaluate_host` (chính sách org + danh sách chặn deployment), chỉ cổng cho phép;
- tra DNS **một lần**, từ chối nếu bất kỳ địa chỉ nào không public, rồi nối thẳng tới IP đã kiểm (chặn DNS rebinding);
- đếm request bị chặn theo host để admin thấy (chi tiết phiên).

Nội dung HTTPS không bị giải mã; proxy chỉ thấy host và cổng.
"""

import asyncio
import contextlib
import ipaddress
import logging
import socket
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from computer.netpolicy import NetworkRules, normalize_host

log = logging.getLogger(__name__)

MAX_HEADER_BYTES = 64 * 1024
CONNECT_TIMEOUT = 10.0
HEADER_TIMEOUT = 30.0
_CHUNK = 65536
_HOP_BY_HOP = {"proxy-connection", "proxy-authorization", "proxy-authenticate", "connection", "keep-alive",
               "te", "trailer", "upgrade"}

Resolver = Callable[[str, int], Awaitable[list[str]]]


@dataclass(frozen=True)
class Blocked:
    host: str
    reason: str
    count: int


async def system_resolver(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    seen: dict[str, None] = {}
    for _family, _type, _proto, _canon, sockaddr in infos:
        seen.setdefault(sockaddr[0].split("%", 1)[0])
    return list(seen)


class EgressProxy:
    def __init__(self, rules: NetworkRules, *, resolver: Resolver | None = None, host: str = "127.0.0.1",
                 port: int = 0) -> None:
        self._rules = rules
        self._resolver = resolver or system_resolver
        self._host = host
        self._port = port
        self._server: asyncio.base_events.Server | None = None
        self._blocked: Counter[tuple[str, str]] = Counter()
        self._tasks: set[asyncio.Task] = set()

    @property
    def rules(self) -> NetworkRules:
        return self._rules

    def set_rules(self, rules: NetworkRules) -> None:
        """Áp cho kết nối mới; tunnel đang mở giữ tới khi trang đóng nó (Chromium mở kết nối mới cho mỗi điều hướng)."""
        self._rules = rules

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("proxy chưa chạy")
        return self._server.sockets[0].getsockname()[1]

    def blocked(self) -> list[Blocked]:
        return [Blocked(host, reason, count) for (host, reason), count in self._blocked.most_common(200)]

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle, self._host, self._port, limit=MAX_HEADER_BYTES)
        return self.port

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await self._server.wait_closed()
        for task in list(self._tasks):
            task.cancel()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await self._serve(reader, writer)
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            pass
        except asyncio.CancelledError:
            raise
        except Exception:  # một kết nối lỗi không được làm sập proxy
            log.exception("egress proxy: lỗi xử lý kết nối")
        finally:
            if task is not None:
                self._tasks.discard(task)
            with contextlib.suppress(Exception):
                writer.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEADER_TIMEOUT)
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ", 2)
        except ValueError:
            await self._reply(writer, 400, "bad request")
            return
        headers = [line for line in lines[1:] if line]
        if method.upper() == "CONNECT":
            host, port = _split_host_port(target, 443)
            upstream = await self._open(host, port, writer)
            if upstream is None:
                return
            up_reader, up_writer = upstream
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await _pipe_both(reader, writer, up_reader, up_writer)
            return
        if not target.lower().startswith("http://"):
            await self._reply(writer, 400, "proxy chỉ nhận absolute-form http:// hoặc CONNECT")
            return
        rest = target[len("http://"):]
        authority, _, path = rest.partition("/")
        host, port = _split_host_port(authority, 80)
        upstream = await self._open(host, port, writer)
        if upstream is None:
            return
        up_reader, up_writer = upstream
        kept = [h for h in headers if h.split(":", 1)[0].strip().lower() not in _HOP_BY_HOP]
        request = f"{method} /{path} {version}\r\n" + "".join(f"{h}\r\n" for h in kept) + "Connection: close\r\n\r\n"
        up_writer.write(request.encode("latin-1"))
        await up_writer.drain()
        await _pipe_both(reader, writer, up_reader, up_writer)

    def _block(self, host: str, reason: str) -> None:
        self._blocked[(host[:253], reason)] += 1
        log.info("egress chặn %s (%s)", host[:253], reason)

    async def _open(self, host: str, port: int, writer: asyncio.StreamWriter):
        rules = self._rules
        try:
            name = normalize_host(host)
        except ValueError:
            self._block(host, "invalid_host")
            await self._reply(writer, 403, "host không hợp lệ")
            return None
        decision = rules.evaluate_host(name)
        if decision.verdict == "deny":
            self._block(name, decision.reason)
            await self._reply(writer, 403, f"cAI chặn {name}: {decision.reason}")
            return None
        loopback_test = rules.allow_loopback and _is_loopback_name(name)
        if port not in rules.allowed_ports and not loopback_test:
            self._block(name, "port_not_allowed")
            await self._reply(writer, 403, f"cAI chặn cổng {port}")
            return None
        try:
            if _is_ip_literal(name):
                addresses = [name]
            elif loopback_test:
                addresses = ["127.0.0.1"]  # RFC 6761: *.localhost là loopback (chỉ khi test cho loopback)
            else:
                addresses = await asyncio.wait_for(self._resolver(name, port), CONNECT_TIMEOUT)
        except (OSError, TimeoutError):
            await self._reply(writer, 502, f"không tra được DNS của {name}")
            return None
        parsed = []
        for text in addresses:
            try:
                parsed.append(ipaddress.ip_address(text))
            except ValueError:
                continue
        if not parsed or any(not rules.address_allowed(address) for address in parsed):
            self._block(name, "private_network")
            await self._reply(writer, 403, f"cAI chặn {name}: private_network")
            return None
        last_error: Exception | None = None
        for address in parsed:
            try:
                return await asyncio.wait_for(asyncio.open_connection(str(address), port), CONNECT_TIMEOUT)
            except (OSError, TimeoutError) as exc:
                last_error = exc
        log.info("egress không nối được %s:%s (%s)", name, port, type(last_error).__name__)
        await self._reply(writer, 502, f"không nối được {name}")
        return None

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, status: int, message: str) -> None:
        reason = {400: "Bad Request", 403: "Forbidden", 502: "Bad Gateway"}.get(status, "Error")
        body = (f"<!doctype html><meta charset=utf-8><title>{status}</title>"
                f"<p>{_escape(message)}</p>").encode()
        writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Type: text/html; charset=utf-8\r\n"
                     f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        with contextlib.suppress(ConnectionError):
            await writer.drain()


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _is_ip_literal(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def _is_loopback_name(name: str) -> bool:
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def _split_host_port(authority: str, default: int) -> tuple[str, int]:
    authority = authority.strip()
    if authority.startswith("["):
        host, _, rest = authority[1:].partition("]")
        port_text = rest[1:] if rest.startswith(":") else ""
    elif authority.count(":") == 1:
        host, port_text = authority.split(":", 1)
    else:
        host, port_text = authority, ""
    try:
        port = int(port_text) if port_text else default
    except ValueError:
        port = -1
    return host, port


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(_CHUNK)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        with contextlib.suppress(Exception):
            if writer.can_write_eof():
                writer.write_eof()


async def _pipe_both(client_reader, client_writer, up_reader, up_writer) -> None:
    try:
        await asyncio.gather(_pipe(client_reader, up_writer), _pipe(up_reader, client_writer))
    finally:
        with contextlib.suppress(Exception):
            up_writer.close()


def main(argv: list[str] | None = None) -> int:
    """Proxy dùng chung cho AgentCore trong VPC (Spec 170 §3): chặn mạng không public và `CAI_COMPUTER_DENY_DOMAINS`;
    danh sách theo org do executor kiểm. `python -m computer.egress --bind 0.0.0.0 --port 3128`."""
    import argparse
    import os

    from computer.netpolicy import PolicyError, normalize_pattern

    parser = argparse.ArgumentParser(prog="computer.egress")
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=3128)
    args = parser.parse_args(argv)
    deny: list[str] = []
    for item in os.environ.get("CAI_COMPUTER_DENY_DOMAINS", "").split(","):
        if item.strip():
            try:
                deny.append(normalize_pattern(item))
            except PolicyError:
                parser.error("CAI_COMPUTER_DENY_DOMAINS có mẫu không hợp lệ")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    async def serve() -> None:
        proxy = EgressProxy(NetworkRules(deployment_deny=tuple(deny)), host=args.bind, port=args.port)
        port = await proxy.start()
        log.info("egress proxy nghe %s:%s", args.bind, port)
        await asyncio.Event().wait()

    asyncio.run(serve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
