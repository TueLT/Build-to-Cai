"""Cấu hình gateway từ environment (ADR 007: env là nguồn cấu hình vận hành).

Bắt buộc: `CAI_TELEGRAM_BOT_TOKEN`, `CAI_TELEGRAM_DEFAULT_AGENT_ID`. Gateway từ chối khởi động khi
`CAI_ENV=production` hoặc dev identity chưa bật (giống `api.dev_identity.assert_dev_identity_is_safe`).
Không ghi token ra log.
"""

import math
import os
from dataclasses import dataclass

from api.dev_identity import dev_identity_enabled
from runtime_config import DEMO_FEATURE_ENVIRONMENTS, ConfigurationError, deployment_environment

BOT_TOKEN_ENV = "CAI_TELEGRAM_BOT_TOKEN"
DEFAULT_AGENT_ENV = "CAI_TELEGRAM_DEFAULT_AGENT_ID"
API_BASE_URL_ENV = "CAI_API_BASE_URL"
API_BASE_URL_DEFAULT = "http://127.0.0.1:8000"
SERVICE_PRINCIPAL_ENV = "CAI_TELEGRAM_SERVICE_PRINCIPAL"
SERVICE_PRINCIPAL_DEFAULT = "user-telegram-gateway"
WEB_BASE_URL_ENV = "CAI_WEB_BASE_URL"
WEB_BASE_URL_DEFAULT = "http://localhost:5173"
POLL_TIMEOUT_ENV = "CAI_TELEGRAM_POLL_TIMEOUT_SECONDS"
POLL_TIMEOUT_DEFAULT = "30"
EDIT_INTERVAL_ENV = "CAI_TELEGRAM_EDIT_INTERVAL_SECONDS"
EDIT_INTERVAL_DEFAULT = "1.5"


def _positive(source: dict[str, str], name: str, default: str) -> float:
    """Giống `runtime_config.positive_number` nhưng đọc từ dict để test được; không echo giá trị."""
    raw = source.get(name, default)
    try:
        value = float(raw)
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise ConfigurationError(f"{name} phải là số dương hữu hạn") from None
    return value


@dataclass(frozen=True)
class GatewaySettings:
    bot_token: str
    default_agent_id: str
    api_base_url: str
    service_principal: str
    web_base_url: str
    poll_timeout_seconds: float
    edit_interval_seconds: float

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "GatewaySettings":
        source = os.environ if env is None else env
        bot_token = (source.get(BOT_TOKEN_ENV) or "").strip()
        if not bot_token:
            raise ConfigurationError(f"Chưa đặt {BOT_TOKEN_ENV}; xem .env.example")
        default_agent = (source.get(DEFAULT_AGENT_ENV) or "").strip()
        if not default_agent:
            raise ConfigurationError(f"Chưa đặt {DEFAULT_AGENT_ENV}; xem .env.example")
        return cls(
            bot_token=bot_token,
            default_agent_id=default_agent,
            api_base_url=(source.get(API_BASE_URL_ENV) or API_BASE_URL_DEFAULT).rstrip("/"),
            service_principal=(source.get(SERVICE_PRINCIPAL_ENV) or SERVICE_PRINCIPAL_DEFAULT).strip(),
            web_base_url=(source.get(WEB_BASE_URL_ENV) or WEB_BASE_URL_DEFAULT).rstrip("/"),
            poll_timeout_seconds=_positive(source, POLL_TIMEOUT_ENV, POLL_TIMEOUT_DEFAULT),
            edit_interval_seconds=_positive(source, EDIT_INTERVAL_ENV, EDIT_INTERVAL_DEFAULT),
        )


def assert_gateway_environment_safe() -> None:
    """Gateway mượn dev identity nên bị chặn ngoài local/test/demo; `production` bị chặn tuyệt đối."""
    environment = deployment_environment()
    if environment not in DEMO_FEATURE_ENVIRONMENTS:
        raise ConfigurationError(
            f"Telegram gateway chỉ chạy ở {sorted(DEMO_FEATURE_ENVIRONMENTS)} (dev identity, chờ SSO T05); "
            f"hiện tại là {environment!r}.")
    if not dev_identity_enabled():
        raise ConfigurationError("Telegram gateway cần CAI_DEV_IDENTITY=1 để gọi API thay user được liên kết.")
