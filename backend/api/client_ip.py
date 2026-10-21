"""Địa chỉ client và IP rút gọn (Spec 112 §2).

`client_ip`: mặc định là địa chỉ uvicorn đã xử lý (`--proxy-headers`). Sau CloudFront + ALB, phần đầu của
`X-Forwarded-For` do client tự gửi được, nên `CAI_TRUSTED_PROXY_HOPS=N` lấy phần tử thứ N từ phải (địa chỉ mà proxy tin
cậy đầu tiên nhìn thấy).

`ip_hint`: IPv4 giữ /24, IPv6 giữ /48. Đủ để người dùng nhận ra phiên lạ và làm khóa giới hạn tần suất, không lưu IP đầy
đủ (ít dữ liệu cá nhân hơn).
"""

import ipaddress

from fastapi import Request

from runtime_config import trusted_proxy_hops
from task_services.auth import Device

USER_AGENT_MAX_CHARS = 256


def client_ip(request: Request) -> str | None:
    hops = trusted_proxy_hops()
    if hops:
        chain = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
        if len(chain) >= hops:
            return chain[-hops]
    return request.client.host if request.client else None


def ip_hint(address: str | None) -> str | None:
    if not address:
        return None
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    prefix = 24 if ip.version == 4 else 48
    return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))


def user_agent(request: Request) -> str | None:
    value = request.headers.get("user-agent", "").strip()
    return value[:USER_AGENT_MAX_CHARS] or None


def device_of(request: Request) -> Device:
    return Device(user_agent=user_agent(request), ip_hint=ip_hint(client_ip(request)))
