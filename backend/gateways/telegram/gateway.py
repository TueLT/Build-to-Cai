"""Orchestrator gateway: vòng long-polling Telegram → xử lý command/tin nhắn → platform API.

RBAC (ADR 012 D2): mọi tin nhắn của user chưa liên kết bị chặn ở gateway (không tạo gì trên
platform); tin của user đã liên kết đi vào platform **như chính user đó** — platform vẫn từ chối
nếu thiếu quyền (ví dụ `agent.execute`), gateway chỉ dịch lỗi thành tin nhắn thân thiện.
"""

import asyncio
import logging
from typing import Any

from gateways.telegram.inbound import GROUP, InboundText, parse_command, parse_update
from gateways.telegram.linking import IdentityDirectory
from gateways.telegram.outbound import OutboundRelay
from gateways.telegram.platform_client import PlatformClient, PlatformError
from gateways.telegram.threads import ThreadRegistry
from gateways.telegram.transport import TelegramError, TelegramPort

log = logging.getLogger("gateways.telegram")  # chỉ metadata: chat id, user id, mã lỗi — không log nội dung

HELP_TEXT = (
    "Các lệnh:\n"
    "/start <code> — liên kết tài khoản (lấy code từ trang web)\n"
    "/agent — xem / chọn agent cho thread này\n"
    "/whoami — tài khoản đang liên kết\n"
    "/unlink — gỡ liên kết tài khoản\n"
    "/help — trợ giúp"
)


class TelegramGateway:
    def __init__(self, settings, transport: TelegramPort, client: PlatformClient) -> None:
        self.settings = settings
        self.transport = transport
        self.client = client
        self.registry = ThreadRegistry(settings.default_agent_id)
        self.directory = IdentityDirectory(client, settings.service_principal)
        self.relay = OutboundRelay(client, transport, self.registry,
                                   edit_interval_seconds=settings.edit_interval_seconds,
                                   web_base_url=settings.web_base_url)
        self._me: dict[str, Any] = {}
        self._offset: int | None = None
        self._stopping = asyncio.Event()

    # --- Vòng chính ---

    async def run(self) -> None:
        self._me = await asyncio.to_thread(self.transport.get_me)
        log.info("Telegram bot @%s khởi động (agent mặc định %s)", self._me.get("username"),
                 self.settings.default_agent_id)
        while not self._stopping.is_set():
            try:
                updates = await asyncio.to_thread(self.transport.get_updates, self._offset,
                                                  self.settings.poll_timeout_seconds)
            except TelegramError as exc:
                if not exc.retryable:
                    raise
                await asyncio.sleep(2.0)
                continue
            for update in updates:
                self._offset = max(self._offset or 0, update.get("update_id", 0) + 1)
                try:
                    await self.handle_update(update)
                except Exception:  # noqa: BLE001 — một update lỗi không được chết vòng poll
                    log.exception("Xử lý update %s lỗi", update.get("update_id"))

    async def stop(self) -> None:
        self._stopping.set()
        await self.relay.stop()
        await self.client.aclose()

    # --- Update → command / tin nhắn ---

    async def handle_update(self, update: dict[str, Any]) -> None:
        parsed = parse_update(update, bot_id=self._me.get("id", 0),
                              bot_username=self._me.get("username") or "")
        if parsed is None or not parsed.triggered:
            return
        command = parse_command(parsed.text) if parsed.is_command else None
        if parsed.chat_type == GROUP and command is not None:
            await self._send_dm_hint(parsed)
            return
        if command is not None:
            await self._handle_command(parsed, *command)
            return
        await self._handle_message(parsed)

    async def _handle_command(self, parsed: InboundText, name: str, args: str) -> None:
        handler = {
            "start": self._cmd_start,
            "agent": self._cmd_agent,
            "whoami": self._cmd_whoami,
            "unlink": self._cmd_unlink,
            "help": self._cmd_help,
        }.get(name)
        if handler is None:
            await self._reply(parsed, "Lệnh chưa biết. " + HELP_TEXT)
            return
        await handler(parsed, args)

    async def _cmd_start(self, parsed: InboundText, args: str) -> None:
        if not args.strip():
            identity = await self.directory.linked(parsed.user_id)
            if identity is None:
                await self._reply(parsed, self._link_instructions())
            else:
                await self._reply(parsed, f"Tài khoản Telegram này đã liên kết với `{identity['principal_id']}`. "
                                          f"Gõ tin nhắn để bắt đầu; /help xem các lệnh.")
            return
        try:
            resolved = await self.client.confirm_link(
                self.settings.service_principal, code=args, external_id=parsed.user_id,
                display_name=parsed.display_name)
        except PlatformError as exc:
            if exc.status_code == 404:
                await self._reply(parsed, "Code không đúng, đã hết hạn hoặc đã dùng. Tạo code mới trên web "
                                          "rồi gõ lại `/start <code>`.")
            elif exc.status_code == 409:
                await self._reply(parsed, "Telegram này đã được liên kết với một tài khoản khác. "
                                          "Gõ `/unlink` để gỡ liên kết cũ, rồi `/start <code>` lại.")
            else:
                await self._reply(parsed, f"Không xác nhận được code ({exc.code}).")
            return
        self.directory.remember(parsed.user_id, resolved)
        await self._reply(parsed, f"Đã liên kết với tài khoản `{resolved['principal_id']}`. "
                                  f"Gõ tin nhắn để bắt đầu; /help xem các lệnh.")

    async def _cmd_agent(self, parsed: InboundText, args: str) -> None:
        identity = await self._require_linked(parsed)
        if identity is None:
            return
        args = args.strip()
        if not args:
            agents = await self.client.list_agents(identity["principal_id"])
            current = self.registry.agent_of(parsed.chat_id, parsed.user_id)
            lines = [f"• {agent['agent_id']}{' (đang dùng)' if agent['agent_id'] == current else ''}"
                     for agent in agents]
            await self._reply(parsed, "Agent khả dụng:\n" + "\n".join(lines) +
                              "\nChọn bằng `/agent <id>`.")
            return
        self.registry.set_agent(parsed.chat_id, parsed.user_id, args)
        await self._reply(parsed, f"Thread này sẽ dùng agent `{args}` cho các tin nhắn tiếp theo.")

    async def _cmd_whoami(self, parsed: InboundText, args: str) -> None:
        identity = await self.directory.linked(parsed.user_id)
        if identity is None:
            await self._reply(parsed, self._link_instructions())
            return
        await self._reply(parsed, f"Telegram {parsed.user_id} → `{identity['principal_id']}` "
                                  f"(org {identity['org_id']}).")

    async def _cmd_unlink(self, parsed: InboundText, args: str) -> None:
        # /unlink đi qua route theo external id (không qua resolve trong org): binding unique toàn
        # cục nên liên kết cũ có thể do bot của org khác giữ — đó chính là case user cần thoát.
        try:
            unlinked = await self.client.unlink_external(self.settings.service_principal,
                                                         str(parsed.user_id))
        except PlatformError as exc:
            if exc.status_code == 404:
                await self._reply(parsed, self._link_instructions())
            else:
                await self._reply(parsed, f"Không gỡ được liên kết ({exc.code}).")
            return
        self.directory.forget(parsed.user_id)
        await self._reply(parsed, f"Đã gỡ liên kết khỏi tài khoản `{unlinked['principal_id']}` "
                                  f"(org {unlinked['org_id']}). Từ giờ tin nhắn của bạn sẽ không "
                                  f"được xử lý cho tới khi liên kết lại bằng `/start <code>`.")

    async def _cmd_help(self, parsed: InboundText, args: str) -> None:
        await self._reply(parsed, HELP_TEXT)

    # --- Tin nhắn thường ---

    async def _handle_message(self, parsed: InboundText) -> None:
        identity = await self._require_linked(parsed)
        if identity is None:
            return
        principal_id = identity["principal_id"]
        try:
            thread = await self.registry.thread_for(self.client, principal_id, parsed.chat_id,
                                                    parsed.user_id, chat_type=parsed.chat_type)
            thread.last_trigger_message_id = parsed.message_id
            self.relay.ensure_relay(principal_id)
            if thread.pending_wait is not None:
                await self._answer_pending_wait(thread, parsed)
                return
            key = f"telegram-msg:{parsed.chat_id}:{parsed.message_id}"
            await self.client.post_message(principal_id, thread.conversation_id, text=parsed.text,
                                           agent_id=thread.agent_id, key=key)
        except PlatformError as exc:
            await self._surface_error(parsed, exc)

    async def _answer_pending_wait(self, thread, parsed: InboundText) -> None:
        wait = thread.pending_wait
        key = f"telegram-reply:{parsed.chat_id}:{parsed.message_id}"
        try:
            await self.client.reply_run(thread.principal_id, wait.run_id, wait_id=wait.wait_id,
                                        wait_revision=wait.wait_revision, text=parsed.text, key=key)
            thread.pending_wait = None
        except PlatformError as exc:
            if exc.status_code == 409:  # wait đã đóng/đổi revision: gửi như tin nhắn mới
                thread.pending_wait = None
                await self._handle_message(parsed)
                return
            await self._surface_error(parsed, exc)

    # --- Tiện ích ---

    async def _require_linked(self, parsed: InboundText) -> dict[str, Any] | None:
        identity = await self.directory.linked(parsed.user_id)
        if identity is None:
            instructions = self._link_instructions()
            if parsed.chat_type == GROUP:
                instructions = (f"{parsed.display_name}: tài khoản của bạn chưa liên kết. "
                                "Nhắn tin trực tiếp cho bot để liên kết trước khi dùng trong group.")
            await self._reply(parsed, instructions)
        return identity

    def _link_instructions(self) -> str:
        return ("Tài khoản Telegram của bạn chưa liên kết với platform.\n"
                "1. Mở web và đăng nhập: " + self.settings.web_base_url + "\n"
                "2. Vào mục Telegram → tạo code liên kết.\n"
                "3. Gõ tại đây: /start <code>")

    async def _surface_error(self, parsed: InboundText, exc: PlatformError) -> None:
        if exc.status_code == 403:
            await self._reply(parsed, "Bạn không có quyền cho thao tác này (agent hoặc tài khoản chưa "
                                      "đủ quyền). Liên hệ quản trị org.")
        else:
            await self._reply(parsed, f"Không xử lý được tin nhắn ({exc.code}).")

    async def _send_dm_hint(self, parsed: InboundText) -> None:
        sender = await self.directory.linked(parsed.user_id)
        if sender is None:
            await self._reply(parsed, f"{parsed.display_name}: hãy nhắn tin trực tiếp cho bot và gõ "
                                      f"/start <code> để liên kết tài khoản trước khi dùng ở group.")
        else:
            await self._reply(parsed, f"{parsed.display_name}: mình chỉ xử lý lệnh trong tin nhắn trực "
                                      f"tiếp; ở group hãy mention mình trong câu hỏi.")

    async def _reply(self, parsed: InboundText, text: str) -> None:
        await asyncio.to_thread(self.transport.send_message, parsed.chat_id, text)
