"""Chính sách mạng của máy tính agent (Spec 172 §4–§5): mẫu domain, địa chỉ không public, parse URL, proxy egress."""

import asyncio
import ipaddress
import socket

import pytest

from computer.egress import EgressProxy
from computer.netpolicy import (
    DomainPolicy,
    NetworkRules,
    PolicyError,
    is_public_address,
    matches,
    normalize_pattern,
    parse_navigation_url,
)

pytestmark = pytest.mark.goal("G5")


@pytest.mark.parametrize("raw, expected", [
    ("Example.COM", "example.com"), ("*.example.com", "*.example.com"), ("bücher.de", "xn--bcher-kva.de"),
    (" shop.example. ", "shop.example"),
])
def test_patterns_normalize(raw, expected):
    assert normalize_pattern(raw) == expected


@pytest.mark.parametrize("raw", ["https://example.com", "example.com/path", "example.com:443", "10.0.0.1",
                                 "*.*.example.com", "localhost", "", "a b.com", "user@example.com"])
def test_bad_patterns_are_refused(raw):
    with pytest.raises(PolicyError):
        normalize_pattern(raw)


def test_pattern_matching():
    assert matches("example.com", "example.com") and matches("a.b.example.com", "example.com")
    assert not matches("badexample.com", "example.com")
    assert matches("a.example.com", "*.example.com") and not matches("example.com", "*.example.com")


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1",
    "::1", "fc00::1", "fe80::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254", "2002:0a00:0001::1",
    "64:ff9b::a00:1", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "192.0.2.1", "198.18.0.1", "255.255.255.255",
])
def test_non_public_addresses(address):
    assert not is_public_address(ipaddress.ip_address(address))


@pytest.mark.parametrize("address", ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111", "64:ff9b::808:808"])
def test_public_addresses(address):
    assert is_public_address(ipaddress.ip_address(address))


def test_host_evaluation_order():
    rules = NetworkRules(policy=DomainPolicy(mode="allowlist", allow=("shop.example",), deny=("ads.shop.example",),
                                             ask=("bank.example",)),
                         deployment_deny=("evil.example",))
    assert rules.evaluate_host("shop.example").verdict == "allow"
    assert rules.evaluate_host("cdn.shop.example").reason == "org_allow"
    assert rules.evaluate_host("ads.shop.example").reason == "org_deny"
    assert rules.evaluate_host("bank.example").verdict == "ask"
    assert rules.evaluate_host("other.example").reason == "not_in_allowlist"
    assert rules.evaluate_host("evil.example").reason == "deployment_deny"
    assert rules.evaluate_host("1.1.1.1").reason == "not_in_allowlist"
    assert rules.evaluate_host("169.254.169.254").reason == "private_network"
    assert rules.evaluate_host("localhost").reason == "private_network"
    open_rules = NetworkRules()
    assert open_rules.evaluate_host("anything.example").reason == "allow_all"
    assert open_rules.evaluate_host("1.1.1.1").verdict == "allow"
    assert open_rules.evaluate_host("127.0.0.1").verdict == "deny"
    assert NetworkRules(allow_loopback=True).evaluate_host("127.0.0.1").verdict == "allow"


def test_rules_round_trip_and_limits():
    rules = NetworkRules(policy=DomainPolicy(mode="allowlist", allow=("a.example",)), allowed_ports=frozenset({443}))
    assert NetworkRules.from_json(rules.to_json()) == rules
    with pytest.raises(PolicyError):
        DomainPolicy.from_json({"mode": "allowlist", "allow": [f"d{i}.example" for i in range(501)]})
    with pytest.raises(PolicyError):
        DomainPolicy.from_json({"mode": "everything"})


@pytest.mark.parametrize("raw, expected", [
    ("example.com", "https://example.com/"), ("http://Example.com/a?b=1", "http://example.com/a?b=1"),
    ("shop.example:8443/x", "https://shop.example:8443/x"), ("https://bücher.de", "https://xn--bcher-kva.de/"),
])
def test_navigation_urls(raw, expected):
    assert parse_navigation_url(raw) == expected


@pytest.mark.parametrize("raw", ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "chrome://settings",
                                 "about:blank", "https://user:pw@example.com/", "ftp://example.com", "https://",
                                 "https://exa mple.com", "view-source:https://example.com"])
def test_navigation_refuses_other_schemes(raw):
    with pytest.raises(PolicyError):
        parse_navigation_url(raw)


async def _upstream():
    async def handle(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()
    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _request(port: int, raw: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(raw)
    await writer.drain()
    data = await asyncio.wait_for(reader.read(65536), 5)
    writer.close()
    return data


def test_egress_proxy_blocks_private_targets_and_rebinding():
    async def scenario():
        upstream, upstream_port = await _upstream()

        async def resolver(host, port):  # DNS giả: rebinding.example trỏ về loopback
            if host == "rebinding.example":
                return ["127.0.0.1"]
            if host == "public.example":
                return ["93.184.216.34"]
            raise socket.gaierror

        rules = NetworkRules(allowed_ports=frozenset({80, 443, upstream_port}))
        proxy = EgressProxy(rules, resolver=resolver)
        port = await proxy.start()
        try:
            metadata = await _request(port, b"GET http://169.254.169.254/latest/meta-data/ HTTP/1.1\r\n"
                                             b"Host: 169.254.169.254\r\n\r\n")
            assert metadata.startswith(b"HTTP/1.1 403")
            rebinding = await _request(port, f"CONNECT rebinding.example:{upstream_port} HTTP/1.1\r\n"
                                             f"Host: rebinding.example\r\n\r\n".encode())
            assert rebinding.startswith(b"HTTP/1.1 403")
            odd_port = await _request(port, b"CONNECT public.example:22 HTTP/1.1\r\nHost: public.example\r\n\r\n")
            assert odd_port.startswith(b"HTTP/1.1 403")
            loopback = await _request(port, f"GET http://127.0.0.1:{upstream_port}/ HTTP/1.1\r\n"
                                            f"Host: 127.0.0.1\r\n\r\n".encode())
            assert loopback.startswith(b"HTTP/1.1 403")
            reasons = {item.host: item.reason for item in proxy.blocked()}
            assert reasons["169.254.169.254"] == "private_network"
            assert reasons["rebinding.example"] == "private_network"
            assert reasons["public.example"] == "port_not_allowed"

            proxy.set_rules(NetworkRules(allow_loopback=True, allowed_ports=frozenset({80, 443})))
            allowed = await _request(port, f"GET http://127.0.0.1:{upstream_port}/ HTTP/1.1\r\n"
                                           f"Host: 127.0.0.1\r\n\r\n".encode())
            assert allowed.startswith(b"HTTP/1.1 200") and allowed.endswith(b"ok")
        finally:
            await proxy.close()
            upstream.close()

    asyncio.run(scenario())
