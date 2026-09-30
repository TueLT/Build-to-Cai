"""Telegram Bot API transport: long-polling `getUpdates` + gửi/sửa tin nhắn, bằng httpx thuần.

Không thêm SDK. `TelegramPort` là Port để test thay bằng transport giả (scripted). Method gọi là
blocking được bọc async ở `__main__` bằng `asyncio.to_thread` — nhịp bot là long-poll nên không cần
event-loop hiệu năng cao.
"""

import time
from typing import Any, Protocol

import httpx

TELEGRAM_API = "https://api.telegram.org"


class TelegramError(RuntimeError):
    """Lỗi từ Telegram Bot API hoặc mạng; `retryable` quyết định có poll tiếp hay dừng."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class TelegramPort(Protocol):
    """Port tối thiểu gateway cần; test cung cấp bản giả theo cùng hình dạng."""

    def get_me(self) -> dict[str, Any]: ...

    def get_updates(self, offset: int | None, timeout_seconds: float) -> list[dict[str, Any]]: ...

    def send_message(self, chat_id: int, text: str, *, reply_to: int | None = None) -> dict[str, Any]: ...

    def edit_message_text(self, chat_id: int, message_id: int, text: str) -> dict[str, Any]: ...


class HttpTelegramTransport:
    def __init__(self, bot_token: str, *, timeout_seconds: float = 40.0, api_base: str = TELEGRAM_API) -> None:
        self._client = httpx.Client(
            base_url=f"{api_base}/bot{bot_token}", timeout=httpx.Timeout(timeout_seconds, connect=10.0))

    def _call(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._client.post(f"/{method}", json=payload)
        except httpx.HTTPError as exc:
            raise TelegramError(f"Telegram {method}: {type(exc).__name__}") from exc
        if response.status_code == httpx.codes.CONFLICT:
            # Một process getUpdates khác đang chạy: không retry được, dừng để người vận hành xử lý.
            raise TelegramError("Telegram getUpdates bị tranh chấp (409): có process bot khác?", retryable=False)
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            raise TelegramError("Telegram rate limit (429)", retryable=True)
        if response.status_code != httpx.codes.OK:
            raise TelegramError(f"Telegram {method}: HTTP {response.status_code}",
                                retryable=response.status_code >= 500)
        body = response.json()
        if not body.get("ok"):
            raise TelegramError(f"Telegram {method}: {body.get('description', 'lỗi không rõ')}")
        return body.get("result", {})

    def get_me(self) -> dict[str, Any]:
        return self._call("getMe", {})

    def get_updates(self, offset: int | None, timeout_seconds: float) -> list[dict[str, Any]]:
        # Long polling: Telegram giữ kết nối tới khi có update hoặc hết timeout.
        return self._call("getUpdates", {"offset": offset, "timeout": int(timeout_seconds)}) or []

    def send_message(self, chat_id: int, text: str, *, reply_to: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply_to is not None:
            payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        return self._call("sendMessage", payload)

    def edit_message_text(self, chat_id: int, message_id: int, text: str) -> dict[str, Any]:
        return self._call("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text})


class ScriptedTelegramTransport:
    """Transport giả cho test: hàng đợi update trả theo lượt, ghi lại mọi tin nhắn đã gửi/sửa."""

    def __init__(self, *, bot_id: int = 9001, bot_username: str = "cai_demo_bot") -> None:
        self.bot_id = bot_id
        self.bot_username = bot_username
        self.updates: list[dict[str, Any]] = []
        self.sent: list[dict[str, Any]] = []
        self.edited: list[dict[str, Any]] = []
        self._message_id = 5000

    def push_update(self, update: dict[str, Any]) -> None:
        self.updates.append(update)

    def _next_message_id(self) -> int:
        self._message_id += 1
        return self._message_id

    def get_me(self) -> dict[str, Any]:
        return {"id": self.bot_id, "username": self.bot_username, "is_bot": True}

    def get_updates(self, offset: int | None, timeout_seconds: float) -> list[dict[str, Any]]:
        if not self.updates:
            time.sleep(min(timeout_seconds, 0.01))
            return []
        batch, self.updates = self.updates, []
        return batch

    def send_message(self, chat_id: int, text: str, *, reply_to: int | None = None) -> dict[str, Any]:
        message = {"message_id": self._next_message_id(), "chat": {"id": chat_id}, "text": text,
                   "reply_to_message": {"message_id": reply_to} if reply_to else None}
        self.sent.append({**message, "reply_to": reply_to})
        return message

    def edit_message_text(self, chat_id: int, message_id: int, text: str) -> dict[str, Any]:
        self.edited.append({"chat_id": chat_id, "message_id": message_id, "text": text})
        return {"message_id": message_id, "chat": {"id": chat_id}, "text": text}
