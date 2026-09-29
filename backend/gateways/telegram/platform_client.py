"""Client REST + SSE của platform cho gateway (Spec 024, ADR 012 D1).

Gateway gọi API **như chính user được liên kết** (header `X-Dev-User`, đúng đường FE đang dùng) và
như principal gateway cho linking/resolve. Mọi mutation kèm `Idempotency-Key` sinh tất định từ bản
chất của thao tác (chat + update) nên gửi trùng không nhân bản. Gateway không ghi DB platform.
"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any, AsyncIterator

import httpx


class PlatformError(RuntimeError):
    """Lỗi từ platform API; giữ (status, code) để gateway dịch thành tin nhắn Telegram."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"{status_code} {code}: {message}")
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class StreamFrame:
    """Một frame SSE đã parse: `kind` là `event` (có cursor) | `delta` | `ready` | `reset_required`."""

    kind: str
    event_type: str
    data: dict[str, Any]
    cursor: str | None = None


class PlatformClient:
    def __init__(self, base_url: str, *, timeout_seconds: float = 30.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._base = base_url.rstrip("/")
        # `transport` cho test (ASGI); production None → HTTP thật.
        self._client = httpx.AsyncClient(base_url=self._base, timeout=httpx.Timeout(timeout_seconds, connect=10.0),
                                         transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    @staticmethod
    def _idempotency_key(*parts: Any) -> str:
        return ":".join(str(part) for part in parts)

    async def _request(self, method: str, path: str, *, user: str, json: dict[str, Any] | None = None,
                       params: dict[str, Any] | None = None, key: str | None = None) -> dict[str, Any]:
        headers: dict[str, str] = {"X-Dev-User": user}
        if key is not None:
            headers["Idempotency-Key"] = key
        response = await self._client.request(method, path, json=json, params=params, headers=headers)
        if response.status_code in (httpx.codes.OK, httpx.codes.CREATED, httpx.codes.ACCEPTED):
            return response.json()
        try:
            body = response.json()
            code, message = body.get("code", "unknown"), body.get("message", "")
        except ValueError:
            code, message = "unknown", ""
        raise PlatformError(response.status_code, code, message)

    # --- Liên kết tài khoản (gateway dùng principal service) ---

    async def resolve_identity(self, service_principal: str, external_id: str) -> dict[str, Any] | None:
        try:
            return await self._request("GET", f"/api/v1/telegram/identities/{external_id}",
                                       user=service_principal, params={"channel": "telegram"})
        except PlatformError as exc:
            if exc.status_code == httpx.codes.NOT_FOUND:
                return None
            raise

    async def confirm_link(self, service_principal: str, *, code: str, external_id: str,
                           display_name: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/api/v1/telegram/links", user=service_principal,
            json={"code": code, "channel": "telegram", "external_id": str(external_id),
                  "display_name": display_name or ""},
            key=self._idempotency_key("telegram-link", code, external_id))

    async def link_status(self, user: str) -> dict[str, Any]:
        return await self._request("GET", "/api/v1/telegram/links", user=user)

    async def unlink_external(self, service_principal: str, external_id: str) -> dict[str, Any]:
        """Gỡ binding của external id (lệnh `/unlink`) — cả binding do org khác giữ (ADR 012 D9)."""
        return await self._request("DELETE", f"/api/v1/telegram/identities/{external_id}",
                                   user=service_principal, params={"channel": "telegram"},
                                   key=self._idempotency_key("telegram-unlink", external_id))

    # --- Conversation / run (gateway mượn danh tính user) ---

    async def create_conversation(self, user: str, agent_id: str, thread_key: str) -> dict[str, Any]:
        """Idempotent theo thread_key (`telegram:{chat}:{user}:{agent}`): restart vẫn về đúng conversation."""
        return await self._request("POST", "/api/v1/conversations", user=user,
                                   json={"target_agent_id": agent_id}, key=thread_key)

    async def post_message(self, user: str, conversation_id: str, *, text: str, agent_id: str,
                           key: str) -> dict[str, Any]:
        return await self._request("POST", f"/api/v1/conversations/{conversation_id}/messages", user=user,
                                   json={"text": text, "target_agent_id": agent_id}, key=key)

    async def messages_after(self, user: str, conversation_id: str, after_sequence: int) -> list[dict[str, Any]]:
        response = await self._request("GET", f"/api/v1/conversations/{conversation_id}/messages", user=user,
                                       params={"after_sequence": after_sequence, "limit": 100})
        return response.get("items", [])

    async def get_run(self, user: str, run_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/v1/runs/{run_id}", user=user)

    async def reply_run(self, user: str, run_id: str, *, wait_id: str, wait_revision: int,
                        text: str, key: str) -> dict[str, Any]:
        return await self._request("POST", f"/api/v1/runs/{run_id}/replies", user=user,
                                   json={"wait_id": wait_id, "wait_revision": wait_revision, "text": text}, key=key)

    async def list_agents(self, user: str) -> list[dict[str, Any]]:
        response = await self._request("GET", "/api/v1/agents", user=user)
        return response.get("items", [])

    async def notifications(self, user: str) -> list[dict[str, Any]]:
        response = await self._request("GET", "/api/v1/notifications", user=user)
        return response.get("items", [])

    # --- SSE (Spec 004 §5, Spec 021) ---

    async def stream_frames(self, user: str, cursor: str | None = None) -> AsyncIterator[StreamFrame]:
        """Mở SSE cho viewer và yield từng frame cho tới khi kết nối đứt (caller tự reconnect).

        `reset_required` được yield để caller ném cursor và bắt đầu lại; heartbeat (comment) bị bỏ qua.
        """
        headers: dict[str, str] = {"X-Dev-User": user, "Accept": "text/event-stream"}
        if cursor:
            headers["Last-Event-ID"] = cursor
        event_type, event_id, data_lines = None, None, []
        async with self._client.stream("GET", "/api/v1/stream", headers=headers) as response:
            if response.status_code != httpx.codes.OK:
                raise PlatformError(response.status_code, "stream_failed", "SSE stream bị từ chối")
            async for line in response.aiter_lines():
                if line.startswith(":"):
                    continue  # heartbeat
                if not line.strip():
                    if data_lines:
                        yield _build_frame(event_type, event_id, data_lines)
                    event_type, event_id, data_lines = None, None, []
                    continue
                if line.startswith("event:"):
                    event_type = line.removeprefix("event:").strip()
                elif line.startswith("id:"):
                    event_id = line.removeprefix("id:").strip()
                elif line.startswith("data:"):
                    data_lines.append(line.removeprefix("data:").strip())

    async def wait_fixed(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _build_frame(event_type: str | None, event_id: str | None, data_lines: list[str]) -> StreamFrame:
    try:
        data = json.loads("\n".join(data_lines)) if data_lines else {}
    except ValueError:
        data = {}
    if event_type == "message.delta":
        return StreamFrame("delta", "message.delta", data)
    frame_type = data.get("frame_type")
    if frame_type in ("ready", "reset_required"):
        return StreamFrame(frame_type, event_type or frame_type, data, cursor=data.get("cursor"))
    return StreamFrame("event", event_type or "", data, cursor=event_id)
