"""Unit test gateway Telegram (Spec 027): config, inbound, thread key, outbound relay logic.

Không cần database: transport giả, client giả inline. Throttle thời gian giả lập bằng mốc
`draft_last_edit` (time.monotonic). Test integration với PostgreSQL thật nằm ở `tests/integration/`.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from gateways.telegram.config import GatewaySettings, assert_gateway_environment_safe
from gateways.telegram.inbound import chunk_text, parse_command, parse_update
from gateways.telegram.outbound import OutboundRelay
from gateways.telegram.platform_client import StreamFrame
from gateways.telegram.threads import Thread, ThreadRegistry
from persistence.channel_identities import code_digest, normalize_code


# --- config ---

BASE_ENV = {"CAI_TELEGRAM_BOT_TOKEN": "secret-token", "CAI_TELEGRAM_DEFAULT_AGENT_ID": "orch-1"}


def test_settings_requires_token_and_agent():
    from runtime_config import ConfigurationError

    with pytest.raises(ConfigurationError):
        GatewaySettings.from_env({})
    with pytest.raises(ConfigurationError):
        GatewaySettings.from_env({"CAI_TELEGRAM_BOT_TOKEN": "x"})


def test_settings_defaults():
    settings = GatewaySettings.from_env(BASE_ENV)
    assert settings.api_base_url == "http://127.0.0.1:8000"
    assert settings.service_principal == "user-telegram-gateway"
    assert settings.poll_timeout_seconds == 30.0
    assert settings.edit_interval_seconds == 1.5


def test_environment_gate(monkeypatch):
    from runtime_config import ConfigurationError

    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    with pytest.raises(ConfigurationError, match="local"):
        assert_gateway_environment_safe()
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.delenv("CAI_DEV_IDENTITY", raising=False)
    with pytest.raises(ConfigurationError, match="CAI_DEV_IDENTITY"):
        assert_gateway_environment_safe()
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    assert_gateway_environment_safe()


# --- inbound: parse update + trigger policy ---

def _message(chat_type="private", text="xin chào", chat_id=700, user_id=111, reply_from=None, entities=None):
    chat = {"id": chat_id, "type": chat_type}
    message = {"message_id": 42, "chat": chat, "from": {"id": user_id, "is_bot": False,
               "first_name": "Hùng", "username": "hung"}, "text": text, "date": 0}
    if reply_from is not None:
        message["reply_to_message"] = {"from": {"id": reply_from}}
    if entities:
        message["entities"] = entities
    return {"update_id": 1, "message": message}


BOT_ID, BOT_USERNAME = 9001, "cai_demo_bot"


def test_parse_dm_always_triggers():
    parsed = parse_update(_message(), bot_id=BOT_ID, bot_username=BOT_USERNAME)
    assert parsed is not None and parsed.triggered and parsed.chat_type == "private"


def test_parse_group_needs_mention_or_reply():
    group = "supergroup"
    plain = parse_update(_message(chat_type=group), bot_id=BOT_ID, bot_username=BOT_USERNAME)
    assert plain is not None and not plain.triggered
    mention = parse_update(_message(chat_type=group, text="@cai_demo_bot báo cáo hôm nay",
                                    entities=[{"type": "mention", "offset": 0, "length": 13}]),
                           bot_id=BOT_ID, bot_username=BOT_USERNAME)
    assert mention.triggered
    wrong_bot = parse_update(_message(chat_type=group, text="@khac_bot hey",
                                      entities=[{"type": "mention", "offset": 0, "length": 8}]),
                             bot_id=BOT_ID, bot_username=BOT_USERNAME)
    assert not wrong_bot.triggered
    reply = parse_update(_message(chat_type=group, reply_from=BOT_ID), bot_id=BOT_ID, bot_username=BOT_USERNAME)
    assert reply.triggered


def test_parse_skips_edited_and_bot_messages():
    assert parse_update({"update_id": 2, "edited_message": _message()["message"]}, bot_id=BOT_ID,
                        bot_username=BOT_USERNAME) is None
    bot_message = _message()
    bot_message["message"]["from"] = {"id": 555, "is_bot": True}
    assert parse_update(bot_message, bot_id=BOT_ID, bot_username=BOT_USERNAME) is None


def test_parse_command_variants():
    assert parse_command("/start KQ2M-7XPD") == ("start", "KQ2M-7XPD")
    assert parse_command("/agent@cai_demo_bot orch-1") == ("agent", "orch-1")
    assert parse_command("chào bạn") is None


def test_chunk_text_prefers_line_breaks():
    paragraph = "\n".join(f"dòng {i}" for i in range(1000))
    chunks = chunk_text(paragraph, limit=100)
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert "\n".join(chunks) == paragraph
    assert chunk_text("x" * 250, limit=100) == ["x" * 100, "x" * 100, "x" * 50]


# --- thread registry ---

class _FakeClient:
    def __init__(self):
        self.created = []

    async def create_conversation(self, user, agent_id, key):
        self.created.append((user, agent_id, key))
        return {"conversation_id": f"c{len(self.created)}"}

    async def messages_after(self, user, conversation_id, after_sequence):
        return []


def test_thread_key_reuses_conversation_via_idempotency():
    """Cùng thread key → platform replay cùng conversation (idempotency), registry trả cùng Thread."""
    registry = ThreadRegistry("default-agent")
    client = _FakeClient()

    async def scenario():
        first = await registry.thread_for(client, "user-1", 700, 111)
        again = await registry.thread_for(client, "user-1", 700, 111)
        assert first.conversation_id == again.conversation_id == "c1"
        other = await registry.thread_for(client, "user-2", 700, 222)
        assert other.conversation_id == "c2"

    asyncio.run(scenario())


def test_thread_key_format():
    assert ThreadRegistry.thread_key(700, 111, "orch-1") == "telegram:700:111:orch-1"


def test_agent_override_in_memory():
    registry = ThreadRegistry("default-agent")
    assert registry.agent_of(700, 111) == "default-agent"
    registry.set_agent(700, 111, "other-agent")
    assert registry.agent_of(700, 111) == "other-agent"
    registry.reset_agent(700, 111)
    assert registry.agent_of(700, 111) == "default-agent"


# --- outbound relay logic ---

class _FakeTransport:
    def __init__(self):
        self.sent, self.edited = [], []
        self._next_id = 5000

    def send_message(self, chat_id, text, *, reply_to=None):
        self._next_id += 1
        self.sent.append({"chat_id": chat_id, "text": text, "reply_to": reply_to})
        return {"message_id": self._next_id}

    def edit_message_text(self, chat_id, message_id, text):
        self.edited.append({"chat_id": chat_id, "message_id": message_id, "text": text})
        return {"message_id": message_id}


class _FakeRegistry:
    def __init__(self, threads):
        self._threads = threads

    def thread_of_conversation(self, principal_id, conversation_id):
        return next((t for t in self._threads if t.principal_id == principal_id
                     and t.conversation_id == conversation_id), None)

    def threads_of_principal(self, principal_id):
        return [t for t in self._threads if t.principal_id == principal_id]


def _thread(**extra):
    base = dict(chat_id=700, telegram_user_id=111, principal_id="user-1", conversation_id="c1",
                agent_id="orch-1")
    base.update(extra)
    return Thread(**base)


def _message_row(sequence, author, text, conversation_id="c1"):
    return {"sequence": sequence, "author_ref": author, "text": text,
            "conversation_id": conversation_id, "message_id": f"m{sequence}"}


class _FakeClientForRelay:
    """Client giả cho relay: `messages_after` trả theo script; stream không mở (chỉ dùng polling)."""

    def __init__(self, script):
        self.script = script

    async def stream_frames(self, user, cursor):
        await asyncio.sleep(3600)
        yield StreamFrame("ready", "ready", {"frame_type": "ready", "cursor": "c0"})  # pragma: no cover

    async def messages_after(self, user, conversation_id, after_sequence):
        return self.script.get(conversation_id, {}).get(after_sequence, [])

    async def get_run(self, user, run_id):
        return {"run_id": run_id, "wait_id": "w1", "wait_revision": 2, "proposal_id": "p1"}


def test_relay_poll_fallback_sends_agent_messages_once():
    """Polling: tin của agent sau watermark được gửi; tin của user và tin cũ không gửi, gọi lại không nhân bản."""
    script = {"c1": {0: [_message_row(1, "user-1", "câu hỏi"), _message_row(2, "orch-1", "trả lời")],
                     2: [_message_row(3, "orch-1", "trả lời hai")]}}
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=1.0, web_base_url="http://web")

    async def scenario():
        await relay.relay_new_messages(thread)
        await relay.relay_new_messages(thread)

    asyncio.run(scenario())
    assert [item["text"] for item in relay._transport.sent] == ["trả lời", "trả lời hai"]
    assert thread.last_sequence == 3
    assert len(relay._transport.sent) == 2


def test_relay_sends_answer_with_report_lines_and_skips_progress_notes():
    """Spec 054: kênh chỉ có chữ nhận câu trả lời kèm report nối dòng (web hiện ở "Chi tiết & nguồn"); câu tiến độ không
    gửi nhưng vẫn qua watermark."""
    progress = {**_message_row(2, "orch-1", "Đang giao chuyên viên"), "kind": "progress"}
    answer = {**_message_row(3, "orch-1", "Kết luận FIXTURE"), "kind": "result",
              "report": {"observations": [{"statement": "FIXTURE 100/136"}], "hypotheses": [],
                         "limitations": ["FIXTURE chưa có ca đêm"]}}
    script = {"c1": {0: [_message_row(1, "user-1", "câu hỏi"), progress, answer]}}
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=1.0, web_base_url="http://web")
    asyncio.run(relay.relay_new_messages(thread))
    assert [item["text"] for item in relay._transport.sent] == [
        "Kết luận FIXTURE\nFIXTURE 100/136\nGiới hạn: FIXTURE chưa có ca đêm"]
    assert thread.last_sequence == 3


def test_relay_skips_agent_dialogue_but_sends_child_question():
    """Spec 055 §2: tin giữa agent (giao việc, câu tiến độ/kết quả của agent con) chỉ ở web; câu hỏi của agent con vẫn
    gửi (người trả lời ở kênh này). Mọi tin vẫn qua watermark."""
    def row(sequence, author, text, kind, thread_id=None):
        return {**_message_row(sequence, author, text), "kind": kind, "thread_id": thread_id}

    script = {"c1": {0: [
        row(1, "orch-1", "FIXTURE việc giao", "delegation", "asg-1"),
        row(2, "child-1", "FIXTURE đang đọc sheet", "progress", "asg-1"),
        row(3, "child-1", "FIXTURE kho nào?", "question", "asg-1"),
        row(4, "child-1", "FIXTURE kết quả của con", "result", "asg-1"),
        row(5, "orch-1", "FIXTURE câu trả lời", "result"),
    ]}}
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=1.0, web_base_url="http://web")
    asyncio.run(relay.relay_new_messages(thread))
    assert [item["text"] for item in relay._transport.sent] == ["FIXTURE kho nào?", "FIXTURE câu trả lời"]
    assert thread.last_sequence == 5


def test_relay_turns_app_links_into_web_urls_or_labels():
    """Spec 083: Telegram không thấy `cai:` thô — có base URL web thì `nhãn (<base>/<path>)`, không có thì chỉ nhãn;
    link ngoài giữ nguyên."""
    body = ("Mở [ticket xin quyền](cai:ticket/3), [hội thoại hôm qua](cai:conversation/conv_1) và "
            "[tab Role & quyền](cai:page/admin/roles); nguồn [tài liệu](https://example.test/doc).")
    script = {"c1": {0: [{**_message_row(1, "orch-1", body), "kind": "result"}]}}

    def relay_with(base_url):
        thread = _thread()
        relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                              edit_interval_seconds=1.0, web_base_url=base_url)
        asyncio.run(relay.relay_new_messages(thread))
        return [item["text"] for item in relay._transport.sent]

    assert relay_with("http://web") == [
        "Mở ticket xin quyền (http://web/tickets/3), hội thoại hôm qua (http://web/conversations/conv_1) và "
        "tab Role & quyền (http://web/admin); nguồn [tài liệu](https://example.test/doc)."]
    assert relay_with("") == ["Mở ticket xin quyền, hội thoại hôm qua và tab Role & quyền; nguồn "
                              "[tài liệu](https://example.test/doc)."]


def test_relay_draft_shows_link_labels_only():
    """Spec 083: bản nháp "đang gõ" chưa qua kiểm của backend → link `cai:` chỉ còn nhãn, kể cả link đang viết dở."""
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay({}), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=10.0, web_base_url="http://web")

    def delta(seq, text):
        return StreamFrame("delta", "message.delta", {"conversation_id": "c1", "stream_id": "s1", "seq": seq,
                                                      "delta": text})

    async def scenario():
        await relay._handle_delta("user-1", delta(0, "Xem [ticket](cai:tic"))
        thread.draft_last_edit = 0.0
        await relay._handle_delta("user-1", delta(1, "ket/3) nhé"))

    asyncio.run(scenario())
    assert [item["text"] for item in relay._transport.sent] == ["Xem ticket"]
    assert relay._transport.edited == [{"chat_id": 700, "message_id": 5001, "text": "Xem ticket nhé"}]


def test_relay_message_created_replaces_draft():
    """Có draft delta đang mở: message.created đầu tiên edit draft thành bản cuối, phần còn gửi mới."""
    script = {"c1": {0: [_message_row(1, "orch-1", "Phần một của câu trả lời dài"),
                         _message_row(2, "orch-1", "bổ sung")]}}
    thread = _thread(draft_message_id=99, draft_text="Phần m")
    relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=1.0, web_base_url="http://web")
    asyncio.run(relay.relay_new_messages(thread))
    assert relay._transport.edited == [{"chat_id": 700, "message_id": 99,
                                        "text": "Phần một của câu trả lời dài"}]
    assert [item["text"] for item in relay._transport.sent] == ["bổ sung"]
    assert thread.draft_message_id is None and thread.draft_stream_id is None


def test_relay_wait_status_marks_pending_and_approval_notice():
    script = {"c1": {}}
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay(script), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=1.0, web_base_url="http://web")

    async def scenario():
        await relay._handle_run_status(thread, "r1", {"status": "waiting_human", "wait_reason": "input"})
        assert thread.pending_wait is not None
        await relay._handle_run_status(thread, "r1", {"status": "waiting_human", "wait_reason": "approval"})
        assert thread.pending_wait is not None
        await relay._handle_run_status(thread, "r1", {"status": "succeeded"})
        assert thread.pending_wait is None

    asyncio.run(scenario())
    assert (thread.pending_wait is None)
    assert any("chờ bạn trả lời" in item["text"] for item in relay._transport.sent)
    assert any("phê duyệt" in item["text"] and "http://web" in item["text"]
               for item in relay._transport.sent)
    assert thread.pending_wait is None


def test_relay_delta_progressive_edit_throttled():
    """Delta: preview gửi ngay, edit theo throttle; `done` + `final=false` bỏ draft (bản cuối qua message.created)."""
    thread = _thread()
    relay = OutboundRelay(_FakeClientForRelay({}), _FakeTransport(), _FakeRegistry([thread]),
                          edit_interval_seconds=10.0, web_base_url="http://web")

    def delta(seq, text, **extra):
        return StreamFrame("delta", "message.delta", {"conversation_id": "c1", "stream_id": "s1",
                                                      "seq": seq, "delta": text, **extra})

    async def scenario():
        await relay._handle_delta("user-1", delta(0, "Xin "))
        await relay._handle_delta("user-1", delta(1, "chào"))
        thread.draft_last_edit = 0.0  # giả lập đã qua nhịp throttle
        await relay._handle_delta("user-1", delta(2, " bạn"))
        await relay._handle_delta("user-1", delta(3, "", done=True, final=False))

    asyncio.run(scenario())
    assert len(relay._transport.sent) == 1  # chỉ preview đầu
    assert relay._transport.edited == [{"chat_id": 700, "message_id": 5001, "text": "Xin chào bạn"}]
    assert thread.draft_message_id is None and thread.draft_text == ""


# --- code chuẩn hóa + TTL ---

def test_normalize_and_digest():
    """Chuẩn hóa bỏ dấu gạch/khoảng trắng nên gõ code có hoặc không có gạch đều khớp cùng hash."""
    assert normalize_code(" kq2m-7xpd ") == "KQ2M7XPD"
    assert normalize_code("kq2m 7xpd") == "KQ2M7XPD"
    assert code_digest("kq2m-7xpd") == code_digest("KQ2M7XPD") == code_digest("kq2m7xpd")


def test_link_code_ttl_from_env(monkeypatch):
    from task_services.telegram_identity import link_code_ttl_seconds

    monkeypatch.setenv("CAI_IDENTITY_LINK_CODE_TTL_SECONDS", "120")
    assert link_code_ttl_seconds() == 120
    monkeypatch.delenv("CAI_IDENTITY_LINK_CODE_TTL_SECONDS", raising=False)
    assert link_code_ttl_seconds() == 600


def test_link_code_shape():
    from persistence.channel_identities import _new_code

    code = _new_code()
    assert len(code.replace("-", "")) == 8 and "-" in code
    assert (datetime.now(UTC) + timedelta(seconds=600)).tzinfo is not None
