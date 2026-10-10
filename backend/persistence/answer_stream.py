"""Chữ câu trả lời đang sinh đi từ worker sang API qua Postgres `LISTEN/NOTIFY` (Spec 021).

Delta là dữ liệu tạm: không ghi outbox hay bảng nào, không replay. Worker (`PgAnswerStream`) gom chữ theo
nhịp ~100 ms rồi `pg_notify` trên kênh riêng; payload nhỏ (org, conversation, run, stream, số thứ tự, đoạn
chữ), đoạn vượt giới hạn payload thì tách. API (`AnswerDeltaHub`) giữ một kết nối LISTEN mỗi process và
chuyển delta cho các SSE stream đang mở cùng org; SSE tự kiểm quyền đọc conversation trước khi đẩy.

Lỗi ở đây không làm hỏng run hay stream: phần tạm bị bỏ, tin nhắn hoàn chỉnh vẫn tới qua outbox.

Spec 025 dùng chung kênh cho delta tóm tắt suy nghĩ của từng bước model (`frame = run.reasoning_delta`, thêm
`root_run_id`, `step_no`); bản đầy đủ lưu theo bước (`run_steps`). Payload không có `frame` là `message.delta`.
Spec 062 §3: cùng kênh mang sự kiện tạm "Đang lập kế hoạch…" (`frame = plan.drafting`, `steps` = tên các bước đã sinh);
kế hoạch thật tới qua `run.plan_updated`.
"""

import asyncio
import json
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import Any

from sqlalchemy import Engine, select, text

from persistence.db import libpq_url
from persistence.schema import runs

logger = logging.getLogger("cai.answer_stream")

ANSWER_DELTA_CHANNEL = "cai_answer_delta"
# Postgres giới hạn payload NOTIFY < 8000 byte; chừa khoảng an toàn.
NOTIFY_PAYLOAD_LIMIT = 7000
DEFAULT_FLUSH_SECONDS = 0.1
MESSAGE_DELTA_FRAME = "message.delta"
REASONING_DELTA_FRAME = "run.reasoning_delta"
# Chỉ báo "đang nhập" của người trong hội thoại (Spec 060): cùng kênh, cùng luật quyền, không id/replay.
TYPING_FRAME = "conversation.typing"
# Spec 062 §3: run gốc đang gọi `propose_plan`; `steps` là tên các bước đã sinh xong (có thể rỗng).
PLAN_DRAFTING_FRAME = "plan.drafting"
# Hàng đợi mỗi SSE stream: đầy thì bỏ delta (FE thấy hụt seq và chờ tin nhắn hoàn chỉnh).
SUBSCRIBER_QUEUE_SIZE = 512


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def split_payloads(base: dict[str, Any], text_value: str, first_seq: int,
                   limit: int = NOTIFY_PAYLOAD_LIMIT) -> list[dict[str, Any]]:
    """Tách `text_value` thành các payload có `seq` tăng dần, mỗi payload JSON ≤ `limit` byte UTF-8."""
    overhead = len(_json({**base, "done": True, "final": False, "seq": first_seq + 10_000_000,
                          "delta": ""}).encode("utf-8"))
    budget = limit - overhead
    if budget <= 0:
        raise ValueError("payload NOTIFY vượt giới hạn ngay cả khi không có chữ")
    pieces: list[str] = []
    current: list[str] = []
    size = 0
    for char in text_value:
        cost = len(json.dumps(char, ensure_ascii=False)[1:-1].encode("utf-8"))
        if current and size + cost > budget:
            pieces.append("".join(current))
            current, size = [], 0
        current.append(char)
        size += cost
    if current or not pieces:
        pieces.append("".join(current))
    return [{**base, "seq": first_seq + index, "delta": piece} for index, piece in enumerate(pieces)]


class PgAnswerSink:
    """Sink của một lượt model trên run gốc; gom chữ theo nhịp rồi NOTIFY."""

    def __init__(self, engine: Engine, *, org_id: str, conversation_id: str, run_id: str,
                 flush_seconds: float = DEFAULT_FLUSH_SECONDS, clock: Callable[[], float] = monotonic,
                 extra: dict[str, Any] | None = None) -> None:
        self._engine = engine
        # `extra`: field riêng của loại frame (Spec 025: `frame`, `root_run_id`, `step_no`).
        self._base = {"org_id": org_id, "conversation_id": conversation_id, "run_id": run_id,
                      "stream_id": uuid.uuid4().hex, **(extra or {})}
        self._flush_seconds = flush_seconds
        self._clock = clock
        self._buffer: list[str] = []
        self._seq = 0
        self._sent = False
        self._broken = False
        self._last_flush = clock()

    @property
    def stream_id(self) -> str:
        return self._base["stream_id"]

    def emit(self, text_value: str) -> None:
        if self._broken or not text_value:
            return
        self._buffer.append(text_value)
        if self._clock() - self._last_flush >= self._flush_seconds:
            self._flush()

    def plan_drafting(self, steps: list[str]) -> None:
        """Spec 062 §3: model đang soạn kế hoạch — phát ngay (không gom nhịp) danh sách tên bước đã có. Tạm như delta:
        lỗi chỉ log; payload quá giới hạn NOTIFY thì bớt bước cuối."""
        payload = {"frame": PLAN_DRAFTING_FRAME, "org_id": self._base["org_id"],
                   "conversation_id": self._base["conversation_id"], "run_id": self._base["run_id"],
                   "steps": list(steps)}
        while len(_json(payload).encode("utf-8")) > NOTIFY_PAYLOAD_LIMIT and payload["steps"]:
            payload["steps"] = payload["steps"][:-1]
        try:
            with self._engine.begin() as conn:
                conn.execute(text("SELECT pg_notify(:channel, :payload)"),
                             {"channel": ANSWER_DELTA_CHANNEL, "payload": _json(payload)})
        except Exception:
            logger.warning("không gửi được plan.drafting của run %s", self._base["run_id"], exc_info=True)

    def restart(self) -> None:
        """Lần thử lỗi giữa stream (Spec 051 §2): bỏ phần đã phát (`done`, `final=false`), lần thử sau phát trên
        stream mới (`stream_id` mới, seq từ 0) — web thay phần tạm cũ như lượt sửa."""
        self.finish(final=False)
        self._base = {**self._base, "stream_id": uuid.uuid4().hex}
        self._buffer, self._seq, self._sent, self._broken = [], 0, False, False
        self._last_flush = self._clock()

    def finish(self, *, final: bool) -> None:
        if self._broken:
            return
        if not self._sent and (not final or not self._buffer):
            return  # chưa phát gì: không có phần tạm nào cần kết thúc
        self._flush(done=True, final=final)

    def _flush(self, *, done: bool = False, final: bool | None = None) -> None:
        chunk = "".join(self._buffer)
        self._buffer = []
        self._last_flush = self._clock()
        if not chunk and not done:
            return
        base = {**self._base, "done": False}
        payloads = split_payloads(base, chunk, self._seq)
        if done:
            payloads[-1] = {**payloads[-1], "done": True, "final": final}
        try:
            with self._engine.begin() as conn:
                for payload in payloads:
                    conn.execute(text("SELECT pg_notify(:channel, :payload)"),
                                 {"channel": ANSWER_DELTA_CHANNEL, "payload": _json(payload)})
        except Exception:
            # Phần tạm không quan trọng bằng run: ngừng stream lượt này, tin nhắn thật vẫn tới.
            self._broken = True
            logger.warning("không gửi được delta câu trả lời của run %s", self._base["run_id"], exc_info=True)
            return
        self._seq += len(payloads)
        self._sent = True


class PgAnswerStream:
    """`AnswerStreamPort` của worker: chỉ run gốc có conversation mới stream."""

    def __init__(self, engine: Engine, *, flush_seconds: float = DEFAULT_FLUSH_SECONDS) -> None:
        self._engine = engine
        self._flush_seconds = flush_seconds

    def open(self, run_id: str) -> PgAnswerSink | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(runs.c.org_id, runs.c.conversation_id, runs.c.parent_run_id)
                               .where(runs.c.run_id == run_id)).one_or_none()
        if row is None or row.parent_run_id is not None or not row.conversation_id:
            return None
        return PgAnswerSink(self._engine, org_id=row.org_id, conversation_id=row.conversation_id, run_id=run_id,
                            flush_seconds=self._flush_seconds)


def publish_typing(engine: Engine, *, org_id: str, conversation_id: str, user_id: str, typing: bool) -> None:
    """Báo người `user_id` đang (hoặc thôi) nhập trong hội thoại (Spec 060). Dữ liệu tạm: không ghi bảng nào; lỗi chỉ log
    vì mất một nhịp chỉ làm chỉ báo trễ, không ảnh hưởng tin nhắn."""
    payload = {"frame": TYPING_FRAME, "org_id": org_id, "conversation_id": conversation_id, "user_id": user_id,
               "typing": typing}
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_notify(:channel, :payload)"),
                         {"channel": ANSWER_DELTA_CHANNEL, "payload": _json(payload)})
    except Exception:
        logger.warning("không gửi được chỉ báo đang nhập của %s trong %s", user_id, conversation_id, exc_info=True)


# --- Phía API ---


def parse_delta(raw: str) -> dict[str, Any] | None:
    """Payload NOTIFY → dict hợp lệ, hoặc None (bỏ, không đoán)."""
    try:
        item = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(item, dict):
        return None
    if item.get("frame") == TYPING_FRAME:
        for key in ("org_id", "conversation_id", "user_id"):
            if not isinstance(item.get(key), str) or not item[key]:
                return None
        return item if isinstance(item.get("typing"), bool) else None
    if item.get("frame") == PLAN_DRAFTING_FRAME:
        for key in ("org_id", "conversation_id", "run_id"):
            if not isinstance(item.get(key), str) or not item[key]:
                return None
        steps = item.get("steps")
        return item if isinstance(steps, list) and all(isinstance(step, str) for step in steps) else None
    for key in ("org_id", "conversation_id", "run_id", "stream_id"):
        if not isinstance(item.get(key), str) or not item[key]:
            return None
    if not isinstance(item.get("seq"), int) or item["seq"] < 0 or not isinstance(item.get("delta"), str):
        return None
    if not isinstance(item.get("done", False), bool) or item.get("final") not in (None, True, False):
        return None
    frame = item.get("frame", MESSAGE_DELTA_FRAME)
    if frame == REASONING_DELTA_FRAME:
        if not isinstance(item.get("root_run_id"), str) or not item["root_run_id"]:
            return None
        if not isinstance(item.get("step_no"), int) or isinstance(item["step_no"], bool) or item["step_no"] < 1:
            return None
    elif frame != MESSAGE_DELTA_FRAME:
        return None
    return item


@dataclass(eq=False)
class DeltaSubscription:
    """Một SSE stream đang nghe delta của một org; queue thuộc event loop của stream đó."""

    org_id: str
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(SUBSCRIBER_QUEUE_SIZE))
    hub: "AnswerDeltaHub | None" = None

    def offer(self, item: dict[str, Any]) -> None:
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            pass  # delta tạm: bỏ, FE thấy hụt seq

    def close(self) -> None:
        if self.hub is not None:
            self.hub.unsubscribe(self)


class AnswerDeltaHub:
    """Một kết nối LISTEN mỗi process API; phát delta cho subscriber cùng org."""

    def __init__(self, conninfo: str, *, retry_seconds: float = 1.0) -> None:
        self._conninfo = conninfo
        self._retry_seconds = retry_seconds
        self._subscribers: set[DeltaSubscription] = set()
        self._lock = threading.Lock()
        self._listening = threading.Event()
        self._thread: threading.Thread | None = None

    def ensure_started(self, timeout: float = 2.0) -> bool:
        """Khởi động thread LISTEN (một lần) và chờ tới khi LISTEN xong; False nếu chưa kịp."""
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="cai-answer-delta", daemon=True)
                self._thread.start()
        return self._listening.wait(timeout)

    def subscribe(self, org_id: str, loop: asyncio.AbstractEventLoop) -> DeltaSubscription:
        subscription = DeltaSubscription(org_id=org_id, loop=loop, hub=self)
        with self._lock:
            self._subscribers.add(subscription)
        return subscription

    def unsubscribe(self, subscription: DeltaSubscription) -> None:
        with self._lock:
            self._subscribers.discard(subscription)

    def dispatch(self, raw: str) -> None:
        item = parse_delta(raw)
        if item is None:
            return
        with self._lock:
            targets = [sub for sub in self._subscribers if sub.org_id == item["org_id"]]
        for subscription in targets:
            try:
                subscription.loop.call_soon_threadsafe(subscription.offer, item)
            except RuntimeError:  # event loop của stream đã đóng
                self.unsubscribe(subscription)

    def _run(self) -> None:
        import psycopg

        while True:
            try:
                with psycopg.connect(self._conninfo, autocommit=True) as conn:
                    conn.execute(f"LISTEN {ANSWER_DELTA_CHANNEL}")
                    self._listening.set()
                    while True:
                        for notify in conn.notifies(timeout=5.0):
                            self.dispatch(notify.payload)
            except Exception:
                self._listening.clear()
                logger.warning("mất kết nối LISTEN delta câu trả lời; thử lại", exc_info=True)
                sleep(self._retry_seconds)


_HUBS: dict[str, AnswerDeltaHub] = {}
_HUBS_LOCK = threading.Lock()


def answer_delta_hub(engine: Engine) -> AnswerDeltaHub:
    """Hub dùng chung theo database của engine (một kết nối LISTEN mỗi process)."""
    conninfo = libpq_url(engine.url.render_as_string(hide_password=False))
    with _HUBS_LOCK:
        hub = _HUBS.get(conninfo)
        if hub is None:
            hub = _HUBS[conninfo] = AnswerDeltaHub(conninfo)
        return hub
