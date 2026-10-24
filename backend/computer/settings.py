"""Cấu hình máy tính của agent từ environment (Spec 170 §11, Spec 172 §6). Lỗi không echo giá trị environment."""

import os
from dataclasses import dataclass

from computer.netpolicy import PolicyError, normalize_pattern
from runtime_config import ConfigurationError, deployment_environment

BROWSER_BACKENDS = ("local", "agentcore", "ecs")
DESKTOP_BACKENDS = ("local", "ecs")


@dataclass(frozen=True)
class ComputerSettings:
    browser_backend: str = "local"
    desktop_backend: str = "local"
    idle_seconds: int = 600
    max_seconds: int = 3600
    hold_seconds: int = 1800
    max_sessions: int = 20
    max_sessions_per_org: int = 5
    max_sessions_per_device: int = 3
    viewport: tuple[int, int] = (1280, 800)
    max_profile_bytes: int = 100 * 1024 * 1024
    max_download_bytes: int = 25 * 1024 * 1024
    max_downloads: int = 20
    max_upload_bytes: int = 10 * 1024 * 1024
    max_actions_per_run: int = 300
    trace_retention_days: int = 30
    deny_domains: tuple[str, ...] = ()
    allowed_ports: frozenset[int] = frozenset({80, 443})
    allow_loopback: bool = False
    lease_seconds: int = 60
    busy_wait_seconds: int = 20


def _int(name: str, default: int, *, minimum: int = 1, maximum: int = 10**9) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigurationError(f"{name} phải là số nguyên") from None
    if not minimum <= value <= maximum:
        raise ConfigurationError(f"{name} phải trong khoảng {minimum}–{maximum}")
    return value


def _choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    value = os.environ.get(name, "").strip() or default
    if value not in choices:
        raise ConfigurationError(f"{name} phải là một trong: {', '.join(choices)}")
    return value


def _viewport(raw: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in raw.lower().split("x"))
    except ValueError:
        raise ConfigurationError("CAI_COMPUTER_VIEWPORT phải có dạng 1280x800") from None
    if not (640 <= width <= 1920 and 480 <= height <= 1200):
        raise ConfigurationError("CAI_COMPUTER_VIEWPORT phải trong 640x480–1920x1200")
    return width, height


def computer_settings() -> ComputerSettings:
    environment = deployment_environment()
    deny: list[str] = []
    for item in os.environ.get("CAI_COMPUTER_DENY_DOMAINS", "").split(","):
        if item.strip():
            try:
                deny.append(normalize_pattern(item))
            except PolicyError:
                raise ConfigurationError("CAI_COMPUTER_DENY_DOMAINS có mẫu tên miền không hợp lệ") from None
    ports: set[int] = set()
    for item in (os.environ.get("CAI_COMPUTER_ALLOWED_PORTS", "").strip() or "80,443").split(","):
        try:
            port = int(item)
        except ValueError:
            raise ConfigurationError("CAI_COMPUTER_ALLOWED_PORTS phải là danh sách cổng") from None
        if not 1 <= port <= 65535:
            raise ConfigurationError("CAI_COMPUTER_ALLOWED_PORTS có cổng không hợp lệ")
        ports.add(port)
    loopback = os.environ.get("CAI_COMPUTER_ALLOW_LOOPBACK", "").strip().lower() in ("1", "true", "yes")
    if loopback and environment not in ("local", "test"):
        # Chỉ cho site fixture của test/dev; môi trường thật không bao giờ vào được loopback.
        raise ConfigurationError("CAI_COMPUTER_ALLOW_LOOPBACK chỉ dùng ở local/test")
    max_seconds = _int("CAI_COMPUTER_MAX_SECONDS", 3600, minimum=300, maximum=8 * 3600)
    return ComputerSettings(
        browser_backend=_choice("CAI_COMPUTER_BROWSER_BACKEND", "local", BROWSER_BACKENDS),
        desktop_backend=_choice("CAI_COMPUTER_DESKTOP_BACKEND", "local", DESKTOP_BACKENDS),
        idle_seconds=_int("CAI_COMPUTER_IDLE_SECONDS", 600, minimum=30, maximum=max_seconds),
        max_seconds=max_seconds,
        hold_seconds=_int("CAI_COMPUTER_HOLD_SECONDS", 1800, minimum=60, maximum=8 * 3600),
        max_sessions=_int("CAI_COMPUTER_MAX_SESSIONS", 20, maximum=10000),
        max_sessions_per_org=_int("CAI_COMPUTER_MAX_SESSIONS_PER_ORG", 5, maximum=1000),
        max_sessions_per_device=_int("CAI_COMPUTER_MAX_SESSIONS_PER_DEVICE", 3, maximum=20),
        viewport=_viewport(os.environ.get("CAI_COMPUTER_VIEWPORT", "").strip() or "1280x800"),
        max_profile_bytes=_int("CAI_COMPUTER_MAX_PROFILE_BYTES", 100 * 1024 * 1024, minimum=1024 * 1024),
        max_download_bytes=_int("CAI_COMPUTER_MAX_DOWNLOAD_BYTES", 25 * 1024 * 1024, minimum=1024),
        max_downloads=_int("CAI_COMPUTER_MAX_DOWNLOADS", 20, maximum=1000),
        max_upload_bytes=_int("CAI_COMPUTER_MAX_UPLOAD_BYTES", 10 * 1024 * 1024, minimum=1024,
                              maximum=50 * 1024 * 1024),
        max_actions_per_run=_int("CAI_COMPUTER_MAX_ACTIONS_PER_RUN", 300, maximum=10000),
        trace_retention_days=_int("CAI_COMPUTER_TRACE_RETENTION_DAYS", 30, maximum=3650),
        deny_domains=tuple(deny),
        allowed_ports=frozenset(ports),
        allow_loopback=loopback,
    )
