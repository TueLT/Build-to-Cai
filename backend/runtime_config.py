"""Đọc thông số vận hành từ environment; uv nạp .env, không tự đọc secret ở đây."""

import math
import os


class ConfigurationError(RuntimeError):
    pass


def positive_number(name: str, *, integer: bool = False, default: str | None = None):
    raw = os.environ.get(name, default)
    if raw is None:
        raise ConfigurationError(f"Chưa đặt {name}; xem .env.example")
    try:
        value = int(raw) if integer else float(raw)
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        # Không echo giá trị environment vào lỗi/log.
        raise ConfigurationError(f"{name} phải là số {'nguyên ' if integer else ''}dương hữu hạn") from None
    return value


def page_limits() -> tuple[int, int]:
    default = positive_number("CAI_PAGE_DEFAULT_LIMIT", integer=True, default="50")
    maximum = positive_number("CAI_PAGE_MAX_LIMIT", integer=True, default="100")
    if default > maximum:
        raise ConfigurationError("CAI_PAGE_DEFAULT_LIMIT không được vượt CAI_PAGE_MAX_LIMIT")
    return default, maximum


ENVIRONMENT_ENV = "CAI_ENV"
# `test` chỉ dùng cho pytest/E2E. `demo`: deployment dùng thử có đăng nhập demo (X-Dev-User) và
# config editor, BẮT BUỘC đặt sau access gate (Cloudflare Access / basic auth). `production` chặn cả hai.
ENVIRONMENTS = ("local", "test", "demo", "production")
# Môi trường được bật nhận diện tạm (demo login) và config editor lưu trực tiếp.
DEMO_FEATURE_ENVIRONMENTS = frozenset({"local", "test", "demo"})


def deployment_environment() -> str:
    """`CAI_ENV` bắt buộc cho API và worker; không có mặc định để môi trường thật không vô tình
    chạy như local (nhận diện tạm `X-Dev-User`, config editor demo)."""
    value = os.environ.get(ENVIRONMENT_ENV)
    if not value:
        raise ConfigurationError(f"Chưa đặt {ENVIRONMENT_ENV} ({' | '.join(ENVIRONMENTS)}); xem .env.example")
    if value not in ENVIRONMENTS:
        raise ConfigurationError(f"{ENVIRONMENT_ENV} phải là một trong: {', '.join(ENVIRONMENTS)}")
    return value


def demo_features_allowed() -> bool:
    """Demo login và config editor chỉ chạy ở local/test/demo; `production` luôn chặn."""
    return deployment_environment() in DEMO_FEATURE_ENVIRONMENTS
