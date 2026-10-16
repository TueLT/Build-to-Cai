"""Entrypoint gateway: `uv run --directory backend python -m gateways.telegram` (legacy: không còn script npm, route API đã tháo).

Tự validate môi trường (`CAI_ENV` local/test/demo + dev identity) và cấu hình (token, agent mặc
định) trước khi bật vòng long-polling. Ctrl+C dừng sạch: hủy relay task và đóng HTTP client.
"""

import asyncio
import logging

from gateways.telegram.config import GatewaySettings, assert_gateway_environment_safe
from gateways.telegram.gateway import TelegramGateway
from gateways.telegram.platform_client import PlatformClient
from gateways.telegram.transport import HttpTelegramTransport


async def _amain(gateway: TelegramGateway) -> None:
    try:
        await gateway.run()
    finally:
        await gateway.stop()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    assert_gateway_environment_safe()
    settings = GatewaySettings.from_env()
    gateway = TelegramGateway(settings, HttpTelegramTransport(settings.bot_token),
                              PlatformClient(settings.api_base_url))
    try:
        asyncio.run(_amain(gateway))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
