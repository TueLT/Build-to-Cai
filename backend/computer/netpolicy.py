"""Chính sách mạng của máy tính agent (Spec 172 §4–§5): mẫu domain theo org, URL điều hướng, địa chỉ không public.

Thuần (không I/O) để worker, API, proxy egress và `sessiond` dùng chung một cách hiểu.

- Mẫu `example.com` khớp domain đó và mọi subdomain; `*.example.com` chỉ subdomain. Chữ thường, IDN → punycode.
- Thứ tự quyết: địa chỉ không public (proxy kiểm sau khi tra DNS) → chặn; danh sách chặn của deployment → chặn; `deny`
  → chặn; `allowlist` mà không khớp `allow`/`ask` → chặn; `ask` → cho tải, hành động của agent cần duyệt.
"""

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

Mode = Literal["allow_all", "allowlist"]
HostVerdict = Literal["allow", "ask", "deny"]

MAX_PATTERNS = 500
NAVIGATION_SCHEMES = frozenset({"http", "https"})
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class PolicyError(ValueError):
    """Mẫu domain hoặc URL không hợp lệ; thông điệp an toàn để trả cho người dùng/model."""


def normalize_host(host: str) -> str:
    """Host chữ thường, bỏ dấu chấm cuối, IDN → punycode; IP giữ dạng chuẩn. Lỗi → `PolicyError`."""
    if not isinstance(host, str):
        raise PolicyError("host không hợp lệ")
    value = host.strip().rstrip(".").lower()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if not value or len(value) > 253:
        raise PolicyError("host không hợp lệ")
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    try:
        ascii_host = value.encode("idna").decode("ascii")
    except UnicodeError:
        raise PolicyError("host không hợp lệ") from None
    if not all(_LABEL.match(label) for label in ascii_host.split(".")):
        raise PolicyError("host không hợp lệ")
    return ascii_host


def normalize_pattern(pattern: str) -> str:
    """`example.com` hoặc `*.example.com`; không nhận scheme, đường dẫn, cổng hay IP."""
    if not isinstance(pattern, str):
        raise PolicyError("mẫu domain không hợp lệ")
    raw = pattern.strip().lower()
    wildcard = raw.startswith("*.")
    body = raw[2:] if wildcard else raw
    if not body or any(ch in body for ch in "/:@*?#[] "):
        raise PolicyError(f"mẫu domain không hợp lệ: {pattern.strip()[:80]}")
    host = normalize_host(body)
    if _is_ip(host):
        raise PolicyError("mẫu domain không nhận địa chỉ IP")
    if "." not in host:
        raise PolicyError(f"mẫu domain cần ít nhất một dấu chấm: {pattern.strip()[:80]}")
    return f"*.{host}" if wildcard else host


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def matches(host: str, pattern: str) -> bool:
    if pattern.startswith("*."):
        return host.endswith(pattern[1:])
    return host == pattern or host.endswith("." + pattern)


def _clean_list(values: object, name: str) -> tuple[str, ...]:
    if values is None:
        return ()
    if not isinstance(values, (list, tuple)):
        raise PolicyError(f"{name} phải là danh sách")
    if len(values) > MAX_PATTERNS:
        raise PolicyError(f"{name} tối đa {MAX_PATTERNS} mẫu")
    seen: dict[str, None] = {}
    for item in values:
        seen.setdefault(normalize_pattern(item))
    return tuple(seen)


@dataclass(frozen=True)
class DomainPolicy:
    mode: Mode = "allow_all"
    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()
    ask: tuple[str, ...] = ()

    @classmethod
    def from_json(cls, data: object) -> "DomainPolicy":
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise PolicyError("chính sách không hợp lệ")
        mode = data.get("mode", "allow_all")
        if mode not in ("allow_all", "allowlist"):
            raise PolicyError("mode phải là allow_all hoặc allowlist")
        return cls(mode=mode, allow=_clean_list(data.get("allow"), "allow"),
                   deny=_clean_list(data.get("deny"), "deny"), ask=_clean_list(data.get("ask"), "ask"))

    def to_json(self) -> dict:
        return {"mode": self.mode, "allow": list(self.allow), "deny": list(self.deny), "ask": list(self.ask)}


@dataclass(frozen=True)
class HostDecision:
    verdict: HostVerdict
    reason: str
    pattern: str | None = None


@dataclass(frozen=True)
class NetworkRules:
    """Chính sách org + danh sách chặn của deployment, gói cho proxy và executor."""

    policy: DomainPolicy = field(default_factory=DomainPolicy)
    deployment_deny: tuple[str, ...] = ()
    allow_loopback: bool = False  # chỉ test/local: site fixture trên 127.0.0.1 (Spec 172 §5)
    allowed_ports: frozenset[int] = frozenset({80, 443})

    def to_json(self) -> dict:
        return {"policy": self.policy.to_json(), "deployment_deny": list(self.deployment_deny),
                "allow_loopback": self.allow_loopback, "allowed_ports": sorted(self.allowed_ports)}

    @classmethod
    def from_json(cls, data: object) -> "NetworkRules":
        if not isinstance(data, dict):
            raise PolicyError("rules không hợp lệ")
        ports = data.get("allowed_ports") or [80, 443]
        if not isinstance(ports, list) or not all(isinstance(p, int) and 0 < p < 65536 for p in ports):
            raise PolicyError("allowed_ports không hợp lệ")
        return cls(policy=DomainPolicy.from_json(data.get("policy")),
                   deployment_deny=_clean_list(data.get("deployment_deny"), "deployment_deny"),
                   allow_loopback=bool(data.get("allow_loopback", False)), allowed_ports=frozenset(ports))

    def evaluate_host(self, host: str) -> HostDecision:
        try:
            name = normalize_host(host)
        except PolicyError:
            return HostDecision("deny", "invalid_host")
        if _is_ip(name):
            address = ipaddress.ip_address(name)
            if not is_public_address(address) and not (self.allow_loopback and address.is_loopback):
                return HostDecision("deny", "private_network")
            # IP public: chỉ cho khi org cho mọi domain (allowlist không liệt kê được IP).
            if self.policy.mode == "allowlist":
                return HostDecision("deny", "not_in_allowlist")
            return HostDecision("allow", "public_ip")
        loopback = name == "localhost" or name.endswith(".localhost")
        if loopback and not self.allow_loopback:
            return HostDecision("deny", "private_network")
        for pattern in self.deployment_deny:
            if matches(name, pattern):
                return HostDecision("deny", "deployment_deny", pattern)
        for pattern in self.policy.deny:
            if matches(name, pattern):
                return HostDecision("deny", "org_deny", pattern)
        for pattern in self.policy.ask:
            if matches(name, pattern):
                return HostDecision("ask", "org_ask", pattern)
        if self.policy.mode == "allowlist":
            for pattern in self.policy.allow:
                if matches(name, pattern):
                    return HostDecision("allow", "org_allow", pattern)
            return HostDecision("deny", "not_in_allowlist")
        # Site fixture của test (`*.localhost`) đi như domain thường: chặn, hỏi và allowlist đều áp.
        return HostDecision("allow", "loopback_test" if loopback else "allow_all")

    def address_allowed(self, address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        if is_public_address(address):
            return True
        return self.allow_loopback and _unwrap(address).is_loopback


def _unwrap(address: ipaddress.IPv4Address | ipaddress.IPv6Address):
    """IPv6 chứa IPv4 (mapped, 6to4, NAT64) → IPv4 bên trong để kiểm."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        if address.sixtofour is not None:
            return address.sixtofour
        if address in _NAT64:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def is_public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Chỉ địa chỉ unicast toàn cầu: chặn loopback, RFC 1918, link-local (gồm metadata 169.254.169.254), CGNAT, 0/8,
    multicast, ULA, dải tài liệu/benchmark, Teredo và mọi dạng IPv6 bọc IPv4 của các dải trên."""
    if isinstance(address, ipaddress.IPv6Address) and address.teredo is not None:
        return False
    inner = _unwrap(address)
    return bool(inner.is_global) and not inner.is_multicast and not inner.is_reserved


def parse_navigation_url(raw: str) -> str:
    """URL agent muốn mở: chỉ http/https; không scheme → https. Trả URL đã chuẩn hoá (host punycode)."""
    if not isinstance(raw, str):
        raise PolicyError("url phải là chuỗi")
    text = raw.strip()
    if not text or len(text) > 8192 or any(ord(ch) < 0x20 for ch in text):
        raise PolicyError("url không hợp lệ")
    if "://" not in text and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", text):
        text = "https://" + text
    elif re.match(r"^[a-zA-Z0-9.-]+:\d+(/|$)", text):  # host:port không scheme
        text = "https://" + text
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    if scheme not in NAVIGATION_SCHEMES:
        raise PolicyError(f"Chỉ mở được http/https (không nhận {scheme or 'scheme rỗng'}:)")
    if not parts.hostname or parts.username is not None or parts.password is not None:
        raise PolicyError("url cần host và không được chứa tài khoản")
    host = normalize_host(parts.hostname)
    netloc = f"[{host}]" if ":" in host else host
    try:
        port = parts.port
    except ValueError:
        raise PolicyError("cổng không hợp lệ") from None
    if port is not None:
        netloc += f":{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, parts.fragment))


def url_host(url: str) -> str | None:
    try:
        host = urlsplit(url).hostname
        return normalize_host(host) if host else None
    except (ValueError, PolicyError):
        return None


def url_port(url: str) -> int:
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    return port or (443 if parts.scheme == "https" else 80)
