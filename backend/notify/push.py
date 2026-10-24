"""Web push (Spec 168 §4): khóa VAPID (RFC 8292), mã hóa payload `aes128gcm` (RFC 8291, thư viện `http-ece`), gửi tới dịch
vụ push của trình duyệt (RFC 8030).

- `check_vapid_keys`: khóa công khai phải khớp khóa bí mật (cấu hình sai thì dừng khởi động, ADR 007).
- `check_endpoint`: endpoint https có host trong danh sách cho phép (`http` loopback chỉ ở local/test): server không bao giờ
  POST tới URL tùy ý do trình duyệt gửi lên (SSRF). `check_device_keys`: khóa của thiết bị đúng dạng.
- `send`: một payload tới một thiết bị, không theo redirect, timeout 10 giây. 404/410 = thiết bị đã hủy đăng ký (`gone`).
"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

import http_ece
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from runtime_config import ConfigurationError, WebPushSettings

HTTP_TIMEOUT_SECONDS = 10
# Push giữ ở dịch vụ push tối đa một ngày khi thiết bị đang tắt (header `TTL`).
TTL_SECONDS = 24 * 3600
# JWT VAPID sống 12 giờ (dịch vụ push từ chối `exp` quá 24 giờ).
JWT_SECONDS = 12 * 3600
# Body sau mã hóa phải ≤ 4096 byte (một record); 3000 byte JSON chừa đủ chỗ cho header và tag.
MAX_PAYLOAD_BYTES = 3000
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
LOCAL_ENVIRONMENTS = frozenset({"local", "test"})


class InvalidEndpoint(ValueError):
    """Endpoint hoặc khóa thiết bị không nhận được; message không chứa giá trị gửi lên."""


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _private_key(private: str) -> ec.EllipticCurvePrivateKey:
    raw = b64url_decode(private)
    if len(raw) != 32:
        raise ValueError("khóa bí mật VAPID phải là 32 byte")
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def _public_bytes(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def generate_vapid_keys() -> tuple[str, str]:
    """(khóa công khai, khóa bí mật) base64url cho `CAI_VAPID_PUBLIC_KEY`/`CAI_VAPID_PRIVATE_KEY`."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64url_encode(_public_bytes(key)), b64url_encode(key.private_numbers().private_value.to_bytes(32, "big"))


def check_vapid_keys(public: str, private: str) -> None:
    try:
        derived = _public_bytes(_private_key(private))
        given = b64url_decode(public)
    except (ValueError, TypeError):
        raise ConfigurationError("khóa VAPID sai dạng (base64url, P-256)") from None
    if derived != given:
        raise ConfigurationError("CAI_VAPID_PUBLIC_KEY không khớp CAI_VAPID_PRIVATE_KEY")


def vapid_authorization(endpoint: str, settings: WebPushSettings, *, now: float) -> str:
    """Header `Authorization: vapid t=<JWT ES256>, k=<khóa công khai>` cho origin của endpoint (RFC 8292 §2–§3)."""
    parts = urlsplit(endpoint)
    header = b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64url_encode(json.dumps({"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(now) + JWT_SECONDS,
                                       "sub": settings.subject}, separators=(",", ":")).encode())
    signing_input = f"{header}.{claims}".encode("ascii")
    r, s = decode_dss_signature(_private_key(settings.private_key).sign(signing_input, ec.ECDSA(hashes.SHA256())))
    signature = b64url_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={header}.{claims}.{signature}, k={settings.public_key}"


def _host_allowed(host: str, allowed_hosts: tuple[str, ...]) -> bool:
    for pattern in allowed_hosts:
        if pattern.startswith("*.") and host.endswith(pattern[1:]) and len(host) > len(pattern) - 1:
            return True
        if host == pattern:
            return True
    return False


def check_endpoint(endpoint: str, allowed_hosts: tuple[str, ...], *, environment: str) -> str:
    """Endpoint đã chuẩn hóa, hoặc `InvalidEndpoint`: https (http chỉ cho loopback ở local/test), không userinfo, host trong
    danh sách cho phép."""
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise InvalidEndpoint("endpoint push không hợp lệ")
    try:
        parts = urlsplit(endpoint.strip())
        host = (parts.hostname or "").lower()
        parts.port  # noqa: B018 — cổng sai dạng raise ValueError
    except ValueError:
        raise InvalidEndpoint("endpoint push không hợp lệ") from None
    loopback_http = parts.scheme == "http" and environment in LOCAL_ENVIRONMENTS and host in LOOPBACK_HOSTS
    if (parts.scheme != "https" and not loopback_http) or not host or parts.username or parts.password:
        raise InvalidEndpoint("endpoint push phải là https")
    if not _host_allowed(host, allowed_hosts):
        raise InvalidEndpoint("dịch vụ push của trình duyệt này chưa được cho phép")
    return endpoint.strip()


def check_device_keys(p256dh: str, auth: str) -> None:
    """`p256dh` là điểm P-256 không nén (65 byte), `auth` là bí mật 16 byte (RFC 8291 §3)."""
    try:
        point = b64url_decode(p256dh)
        secret = b64url_decode(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except (ValueError, TypeError):
        raise InvalidEndpoint("khóa của thiết bị không hợp lệ") from None
    if len(point) != 65 or len(secret) != 16:
        raise InvalidEndpoint("khóa của thiết bị không hợp lệ")


def encrypt(payload: bytes, p256dh: str, auth: str) -> bytes:
    """Body `aes128gcm` (RFC 8291): khóa tạm của server + salt ngẫu nhiên mỗi lần gửi."""
    return http_ece.encrypt(payload, salt=os.urandom(16), private_key=ec.generate_private_key(ec.SECP256R1()),
                            dh=b64url_decode(p256dh), auth_secret=b64url_decode(auth), version="aes128gcm")


def payload_bytes(*, title: str, body: str, url: str, tag: str) -> bytes:
    """JSON service worker đọc (`apps/web/public/sw.js`); thân thông báo cắt cho vừa một record."""
    text = " ".join(body.split())
    for limit in (180, 120, 60, 0):
        clipped = text if len(text) <= limit else text[: max(limit - 1, 0)].rstrip() + ("…" if limit else "")
        data = json.dumps({"title": title[:120], "body": clipped, "url": url, "tag": tag}, ensure_ascii=False).encode()
        if len(data) <= MAX_PAYLOAD_BYTES:
            return data
    raise ValueError("payload push quá lớn")


@dataclass(frozen=True)
class PushResult:
    status: Literal["sent", "gone", "failed"]
    code: str | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Dịch vụ push không redirect; theo redirect sẽ cho endpoint dẫn server tới host ngoài danh sách cho phép."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# (request, timeout) → response có `.status`; lỗi HTTP raise `urllib.error.HTTPError` như `urlopen`.
Opener = Callable[[urllib.request.Request, float], Any]
_OPENER = urllib.request.build_opener(_NoRedirect)


def default_opener(request: urllib.request.Request, timeout: float) -> Any:
    return _OPENER.open(request, timeout=timeout)


def send(settings: WebPushSettings, *, endpoint: str, p256dh: str, auth: str, payload: bytes, urgency: str,
         opener: Opener = default_opener, now: Callable[[], float] = time.time) -> PushResult:
    request = urllib.request.Request(endpoint, data=encrypt(payload, p256dh, auth), method="POST", headers={
        "Authorization": vapid_authorization(endpoint, settings, now=now()),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(TTL_SECONDS),
        "Urgency": urgency,
    })
    try:
        with opener(request, HTTP_TIMEOUT_SECONDS) as response:
            status = getattr(response, "status", 201)
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            return PushResult("gone", f"http_{error.code}")
        return PushResult("failed", f"http_{error.code}")
    except (urllib.error.URLError, TimeoutError, OSError):
        return PushResult("failed", "unreachable")
    if 200 <= status < 300:
        return PushResult("sent")
    return PushResult("failed", f"http_{status}")
