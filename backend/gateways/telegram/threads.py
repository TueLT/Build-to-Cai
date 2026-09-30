"""Thread (chat, user) → conversation của platform (ADR 012 D6).

- Key conversation: `telegram:{chat_id}:{telegram_user_id}:{agent_id}` làm `Idempotency-Key` của
  `POST /conversations` — restart process vẫn replay đúng conversation cũ; user đổi agent (bằng
  `/agent`) thì thread mới cho agent đó, quay lại agent cũ vẫn về conversation cũ.
- `last_sequence`: mốc đọc tin nhắn tăng dần cho outbound (chỉ relay tin của agent).
- `pending_wait`: run đang `waiting_human` (input/access) chờ câu trả lời của user qua Telegram.
- Trạng thái chỉ sống trong bộ nhớ process (đã ghi trong spec): restart thì draft và override
  agent mất, conversation không mất.
"""

from dataclasses import dataclass, field

from gateways.telegram.platform_client import PlatformClient

MAX_TEXT_CHARS = 3900  # Telegram giới hạn 4096; chừa biên cho markup


@dataclass(frozen=True)
class WaitRef:
    run_id: str
    wait_id: str
    wait_revision: int


@dataclass
class Thread:
    chat_id: int
    telegram_user_id: int
    principal_id: str
    conversation_id: str
    agent_id: str
    chat_type: str = "private"
    last_sequence: int = 0
    last_trigger_message_id: int | None = None
    pending_wait: WaitRef | None = None
    # Draft stream đang gõ (Spec 021): stream_id, buffer chữ, tin Telegram đang edit, mốc edit cuối.
    draft_stream_id: str | None = None
    draft_text: str = ""
    draft_message_id: int | None = None
    draft_last_edit: float = 0.0
    runs_in_flight: set[str] = field(default_factory=set)


class ThreadRegistry:
    def __init__(self, default_agent_id: str) -> None:
        self.default_agent_id = default_agent_id
        self._by_key: dict[tuple[int, int], Thread] = {}
        self._by_conversation: dict[tuple[str, str], Thread] = {}  # (principal_id, conversation_id)
        self.current_agent: dict[tuple[int, int], str] = {}

    @staticmethod
    def thread_key(chat_id: int, telegram_user_id: int, agent_id: str) -> str:
        return f"telegram:{chat_id}:{telegram_user_id}:{agent_id}"

    async def thread_for(self, client: PlatformClient, principal_id: str, chat_id: int,
                         telegram_user_id: int, *, chat_type: str = "private") -> Thread:
        """Thread hiện hành của (chat, user) với agent đang chọn; tạo conversation lần đầu nếu cần."""
        agent_id = self.current_agent.get((chat_id, telegram_user_id), self.default_agent_id)
        existing = self._by_key.get((chat_id, telegram_user_id))
        if existing is not None and existing.agent_id == agent_id:
            return existing
        created = await client.create_conversation(
            principal_id, agent_id, self.thread_key(chat_id, telegram_user_id, agent_id))
        thread = Thread(chat_id=chat_id, telegram_user_id=telegram_user_id, principal_id=principal_id,
                        conversation_id=created["conversation_id"], agent_id=agent_id, chat_type=chat_type)
        await self._sync_head(client, thread)
        self._by_key[(chat_id, telegram_user_id)] = thread
        self._by_conversation[(principal_id, created["conversation_id"])] = thread
        return thread

    @staticmethod
    async def _sync_head(client: PlatformClient, thread: Thread) -> None:
        """Chốt watermark bằng tin nhắn hiện có để không relay lại lịch sử cũ sau restart."""
        try:
            messages = await client.messages_after(thread.principal_id, thread.conversation_id, 0)
        except PlatformError:
            return
        for message in messages:
            thread.last_sequence = max(thread.last_sequence, message.get("sequence", 0))

    def thread_of_conversation(self, principal_id: str, conversation_id: str) -> Thread | None:
        """Thread do gateway tạo ứng với conversation; conversation web của user không được relay."""
        return self._by_conversation.get((principal_id, conversation_id))

    def threads_of_principal(self, principal_id: str) -> list[Thread]:
        return [thread for (owner, _), thread in self._by_conversation.items() if owner == principal_id]

    def reset_agent(self, chat_id: int, telegram_user_id: int) -> None:
        self.current_agent.pop((chat_id, telegram_user_id), None)

    def set_agent(self, chat_id: int, telegram_user_id: int, agent_id: str) -> None:
        self.current_agent[(chat_id, telegram_user_id)] = agent_id

    def agent_of(self, chat_id: int, telegram_user_id: int) -> str:
        return self.current_agent.get((chat_id, telegram_user_id), self.default_agent_id)
