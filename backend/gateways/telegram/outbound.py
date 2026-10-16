"""Outbound relay: đẩy output của agent về Telegram (ADR 012 D7–D8, Spec 027).

Mỗi principal được liên kết có tối đa một task relay:
- Giữ một SSE stream (`GET /api/v1/stream`) của chính user đó; `message.created` → kéo tin nhắn mới
  theo watermark `last_sequence` rồi gửi/sửa tin Telegram; `message.delta` (Spec 021) → edit
  progressive kiểu "đang gõ", throttle theo `CAI_TELEGRAM_EDIT_INTERVAL_SECONDS`.
- `run.status_changed`: `waiting_human` reason `input|access` → đánh dấu pending_wait (tin nhắn tiếp
  theo của user trở thành reply cho run); reason `approval` → thông báo + hướng dẫn mở web quyết
  định (quyết định vẫn làm ở web, ADR 012 D7).
- Stream lỗi → fallback polling tin nhắn rồi reconnect (đúng quy tắc SSE hiện hành).
- Chỉ relay conversation do gateway tạo (`thread_of_conversation`); tin của chính user không relay.
- Link tới trang của app (Spec 083, `[nhãn](cai:…)`) không lộ `cai:` thô: tin đã lưu (đã kiểm ở backend) thành
  `nhãn (<CAI_WEB_BASE_URL>/<path>)`, hoặc chỉ nhãn khi không có base URL; bản nháp "đang gõ" (chưa kiểm) chỉ còn nhãn.
"""

import asyncio
import time
from typing import Any

import httpx

from domain.app_links import draft_links, plain_links
from domain.message_report import text_with_report
from gateways.telegram.inbound import chunk_text
from gateways.telegram.platform_client import PlatformClient, PlatformError, StreamFrame
from gateways.telegram.threads import MAX_TEXT_CHARS, Thread, ThreadRegistry, WaitRef
from gateways.telegram.transport import TelegramError, TelegramPort

RECONNECT_SECONDS = 1.0
POLL_FALLBACK_SECONDS = 2.0
# Spec 055 §2: loại tin giữa agent (và câu tiến độ của agent con) không gửi về kênh chỉ có chữ.
AGENT_DIALOGUE_KINDS = frozenset({"delegation", "ask_parent", "answer_child", "guidance"})


class OutboundRelay:
    def __init__(self, client: PlatformClient, transport: TelegramPort, registry: ThreadRegistry, *,
                 edit_interval_seconds: float, web_base_url: str) -> None:
        self._client = client
        self._transport = transport
        self._registry = registry
        self._edit_interval = edit_interval_seconds
        self._web_base_url = web_base_url
        self._tasks: dict[str, asyncio.Task] = {}
        self._cursors: dict[str, str | None] = {}
        self._run_threads: dict[tuple[str, str], Thread] = {}  # (principal, run_id) → thread
        self._locks: dict[str, asyncio.Lock] = {}

    def ensure_relay(self, principal_id: str) -> None:
        """Bật relay cho user (idempotent); task sống tới khi gateway dừng."""
        if principal_id in self._tasks and not self._tasks[principal_id].done():
            return
        self._tasks[principal_id] = asyncio.create_task(self._run(principal_id), name=f"relay:{principal_id}")

    async def stop(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        for task in self._tasks.values():
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 — lúc dừng thì im lặng, không che lỗi chạy bình thường
                pass
        self._tasks.clear()

    # --- Vòng relay ---

    async def _run(self, principal_id: str) -> None:
        while True:
            try:
                async for frame in self._client.stream_frames(principal_id, self._cursors.get(principal_id)):
                    if frame.kind == "ready":
                        continue
                    if frame.kind == "reset_required":
                        self._cursors[principal_id] = None
                        continue
                    if frame.kind == "delta":
                        await self._handle_delta(principal_id, frame)
                    else:
                        self._cursors[principal_id] = frame.cursor or self._cursors.get(principal_id)
                        await self._handle_event(principal_id, frame)
            except asyncio.CancelledError:
                raise
            except (PlatformError, httpx.HTTPError, TelegramError):
                await self._poll_fallback(principal_id)
            await asyncio.sleep(RECONNECT_SECONDS)

    async def _handle_event(self, principal_id: str, frame: StreamFrame) -> None:
        event_type, payload = frame.event_type, frame.data.get("payload", {})
        if event_type == "message.created":
            thread = self._registry.thread_of_conversation(principal_id, payload.get("conversation_id", ""))
            if thread is not None:
                await self.relay_new_messages(thread)
        elif event_type == "request.status_changed":
            run_id = payload.get("run_id")
            thread = self._registry.thread_of_conversation(principal_id, payload.get("conversation_id", ""))
            if run_id and thread is not None:
                self._run_threads[(principal_id, run_id)] = thread
        elif event_type == "run.status_changed":
            thread = self._run_threads.get((principal_id, payload.get("run_id", "")))
            if thread is not None:
                await self._handle_run_status(thread, payload.get("run_id", ""), payload)

    async def _handle_run_status(self, thread: Thread, run_id: str, payload: dict[str, Any]) -> None:
        status, reason = payload.get("status"), payload.get("wait_reason")
        if status == "waiting_human" and reason in ("input", "access"):
            run = await self._client.get_run(thread.principal_id, run_id)
            wait_id, revision = run.get("wait_id"), run.get("wait_revision")
            if wait_id:
                thread.pending_wait = WaitRef(run_id=run_id, wait_id=wait_id, wait_revision=revision or 1)
                await self._send(thread, "Agent đang chờ bạn trả lời — nhắn tin trả lời ngay tại đây.")
        elif status == "waiting_human" and reason == "approval":
            run = await self._client.get_run(thread.principal_id, run_id)
            await self._send(thread, "Run cần phê duyệt trước khi tiếp tục. Mở web để quyết định: "
                             f"{self._web_base_url} (proposal {run.get('proposal_id', '?')})")
        elif status in ("succeeded", "failed", "cancelled"):
            thread.pending_wait = None
            thread.runs_in_flight.discard(run_id)

    # --- Tin nhắn mới ---

    async def relay_new_messages(self, thread: Thread) -> None:
        """Kéo tin nhắn sau watermark và gửi về Telegram; gọi từ SSE lẫn polling nên có khóa theo user."""
        lock = self._locks.setdefault(thread.principal_id, asyncio.Lock())
        async with lock:
            messages = await self._client.messages_after(
                thread.principal_id, thread.conversation_id, thread.last_sequence)
            for message in messages:
                thread.last_sequence = max(thread.last_sequence, message.get("sequence", 0))
                # Spec 054: kênh chỉ có chữ nhận câu trả lời kèm chi tiết (report nối dòng, web hiện ở "Chi tiết &
                # nguồn"); câu tiến độ không gửi (Telegram đã có bản nháp "đang gõ" của lượt model).
                if message.get("kind") == "progress":
                    continue
                # Spec 055 §2: tin giữa agent (giao việc, hỏi/đáp con ↔ cha, kết quả của agent con) chỉ ở web; câu hỏi/
                # phiếu duyệt của agent con vẫn gửi (người trả lời ở đây).
                if message.get("kind") in AGENT_DIALOGUE_KINDS or (
                        message.get("kind") == "result" and message.get("thread_id")):
                    continue
                text = text_with_report(message.get("text"), message.get("report"))
                if message.get("author_ref") == thread.principal_id or not text:
                    continue
                await self._deliver_agent_message(thread, plain_links(text, self._web_base_url))

    async def _deliver_agent_message(self, thread: Thread, text: str) -> None:
        """`message.created` thay thế phần draft tạm (Spec 021): có draft thì edit thành bản cuối."""
        chunks = chunk_text(text)
        if thread.draft_message_id is not None:
            await self._edit(thread, thread.draft_message_id, chunks[0])
            thread.draft_message_id = thread.draft_stream_id = None
            thread.draft_text = ""
            chunks = chunks[1:]
        for chunk in chunks:
            await self._send(thread, chunk)

    # --- Draft "đang gõ" (Spec 021) ---

    async def _handle_delta(self, principal_id: str, frame: StreamFrame) -> None:
        data = frame.data
        thread = self._registry.thread_of_conversation(principal_id, data.get("conversation_id", ""))
        if thread is None:
            return
        stream_id = data.get("stream_id")
        if thread.draft_stream_id != stream_id:
            thread.draft_stream_id, thread.draft_text, thread.draft_message_id = stream_id, "", None
        if data.get("done") and data.get("final") is False:
            # Draft bị bỏ: tin nhắn hoàn chỉnh sẽ đến qua `message.created` (Spec 021).
            thread.draft_stream_id = thread.draft_message_id = None
            thread.draft_text = ""
            return
        thread.draft_text += data.get("delta", "")
        shown = draft_links(thread.draft_text)
        if thread.draft_message_id is None and shown:
            sent = await asyncio.to_thread(self._transport.send_message, thread.chat_id, shown[:80] or "…")
            thread.draft_message_id = sent["message_id"]
            thread.draft_last_edit = time.monotonic()
            return
        due = time.monotonic() - thread.draft_last_edit >= self._edit_interval
        if thread.draft_message_id is not None and len(shown) <= MAX_TEXT_CHARS and due:
            await self._edit(thread, thread.draft_message_id, shown)
            thread.draft_last_edit = time.monotonic()

    # --- Gửi/sửa + fallback polling ---

    async def _send(self, thread: Thread, text: str) -> None:
        reply_to = thread.last_trigger_message_id if thread.chat_type == "group" else None
        await asyncio.to_thread(self._transport.send_message, thread.chat_id, text, reply_to=reply_to)

    async def _edit(self, thread: Thread, message_id: int, text: str) -> None:
        try:
            await asyncio.to_thread(self._transport.edit_message_text, thread.chat_id, message_id, text)
        except TelegramError as exc:
            if not exc.retryable:
                raise

    async def _poll_fallback(self, principal_id: str) -> None:
        """Stream lỗi: polling tin nhắn cho mọi thread của user (câu trả lời đi qua watermark)."""
        for thread in self._registry.threads_of_principal(principal_id):
            try:
                await self.relay_new_messages(thread)
            except (PlatformError, httpx.HTTPError):
                return
        await asyncio.sleep(POLL_FALLBACK_SECONDS)
