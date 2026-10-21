"""Spec 112 §2: địa chỉ client sau proxy tin cậy và IP rút gọn lưu cho phiên."""

import pytest
from starlette.requests import Request

from api.client_ip import USER_AGENT_MAX_CHARS, client_ip, device_of, ip_hint


def _request(headers: dict[str, str] | None = None, peer: str | None = "10.0.0.5") -> Request:
    scope = {"type": "http", "method": "GET", "path": "/", "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
             "client": (peer, 1234) if peer else None}
    return Request(scope)


@pytest.mark.parametrize(("address", "hint"), [
    ("203.0.113.77", "203.0.113.0/24"),
    ("2001:db8:abcd:12::1", "2001:db8:abcd::/48"),
    ("::ffff:198.51.100.9", "198.51.100.0/24"),
    ("testclient", None),
    ("", None),
    (None, None),
])
def test_ip_hint_keeps_only_the_network(address, hint):
    assert ip_hint(address) == hint


def test_forwarded_for_is_ignored_without_trusted_hops(monkeypatch):
    monkeypatch.delenv("CAI_TRUSTED_PROXY_HOPS", raising=False)
    assert client_ip(_request({"X-Forwarded-For": "203.0.113.77"})) == "10.0.0.5"


def test_trusted_hops_pick_the_address_the_first_trusted_proxy_saw(monkeypatch):
    monkeypatch.setenv("CAI_TRUSTED_PROXY_HOPS", "2")
    # Client tự khai "1.2.3.4"; CloudFront thêm địa chỉ thật, ALB thêm địa chỉ của CloudFront.
    request = _request({"X-Forwarded-For": "1.2.3.4, 203.0.113.77, 130.176.0.10"})
    assert client_ip(request) == "203.0.113.77"
    # Chuỗi ngắn hơn số hop (gọi thẳng vào trong VPC): dùng địa chỉ peer.
    assert client_ip(_request({"X-Forwarded-For": "203.0.113.77"})) == "10.0.0.5"


def test_device_truncates_user_agent_and_hides_full_ip(monkeypatch):
    monkeypatch.delenv("CAI_TRUSTED_PROXY_HOPS", raising=False)
    device = device_of(_request({"User-Agent": "x" * 400}, peer="198.51.100.9"))
    assert device.user_agent == "x" * USER_AGENT_MAX_CHARS
    assert device.ip_hint == "198.51.100.0/24"
    assert device_of(_request(peer=None)).user_agent is None
