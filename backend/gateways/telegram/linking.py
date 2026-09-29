"""Danh bạ liên kết telegram user id ↔ principal (ADR 012 D2, Spec 024).

Gateway cache kết quả resolve trong bộ nhớ process: binding đổi chỉ xảy ra qua chính gateway
(confirm/unlink) hoặc thao tác quản trị, nên cache dương là an toàn trong một phiên; unlink xóa
khỏi cache ngay. Unlinked → gateway hướng dẫn liên kết, không tạo request nào lên platform.
"""

from typing import Any

from gateways.telegram.platform_client import PlatformClient


class IdentityDirectory:
    def __init__(self, client: PlatformClient, service_principal: str) -> None:
        self._client = client
        self._service_principal = service_principal
        self._cache: dict[int, dict[str, Any]] = {}

    async def linked(self, telegram_user_id: int) -> dict[str, Any] | None:
        """Binding đang hiệu lực của một telegram user; None = chưa liên kết."""
        if telegram_user_id in self._cache:
            return self._cache[telegram_user_id]
        resolved = await self._client.resolve_identity(self._service_principal, str(telegram_user_id))
        if resolved is not None:
            self._cache[telegram_user_id] = resolved
        return resolved

    def remember(self, telegram_user_id: int, resolved: dict[str, Any]) -> None:
        self._cache[telegram_user_id] = resolved

    def forget(self, telegram_user_id: int) -> None:
        self._cache.pop(telegram_user_id, None)
