"""Stream câu trả lời cuối của run gốc (Spec 021): phần harness, không phụ thuộc DB hay provider.

- `AnswerSink`: nơi nhận đoạn chữ tạm của một lượt model; adapter (Postgres NOTIFY) nằm ngoài harness.
- `AnswerStreamPort`: graph mở một sink cho mỗi lượt model của run gốc; None = không stream lượt đó.
- Sink hiện hành đi qua `contextvars` (`answer_sink`/`current_answer_sink`), nên các lớp bọc ModelPort
  (member/corpus/tool/delegate/authorized context) không phải đổi chữ ký `decide(context)`.
- `FinalAnswerExtractor`: đọc JSON structured output đang sinh dở, chỉ trả chữ của `summary` khi
  `outcome_kind` (đứng trước trong schema) là `final`.
- `draft_step_titles` (Spec 062 §3): tên các bước đã sinh xong trong đối số `propose_plan` đang sinh dở; sink có
  `plan_drafting(steps)` thì nhận danh sách này (sự kiện tạm `plan.drafting`, "Đang lập kế hoạch…").

Chữ stream chỉ là bản tạm: kết quả thật vẫn là outcome đã parse + validate, và tin nhắn lưu DB luôn
thay thế phần đang stream.
"""

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Protocol

ANSWER_FIELD = "summary"
FINAL_KIND = "final"


class AnswerSink(Protocol):
    """Nhận chữ tạm của một lượt model. Lỗi của sink không được làm hỏng lượt model."""

    def emit(self, text: str) -> None: ...

    def finish(self, *, final: bool) -> None:
        """Lượt model xong: `final=False` nghĩa là bỏ phần đã stream (outcome không phải final hợp lệ)."""
        ...


class AnswerStreamPort(Protocol):
    """Mở sink cho một lượt model của run; None khi run không stream (không có conversation, đã tắt…)."""

    def open(self, run_id: str) -> AnswerSink | None: ...


_SINK: ContextVar[AnswerSink | None] = ContextVar("cai_answer_sink", default=None)


@contextmanager
def answer_sink(sink: AnswerSink | None) -> Iterator[None]:
    token = _SINK.set(sink)
    try:
        yield
    finally:
        _SINK.reset(token)


def current_answer_sink() -> AnswerSink | None:
    return _SINK.get()


# Spec 062 §3: tối đa số bước của kế hoạch (PLAN_MAX_STEPS) và độ dài tên bước gửi trong sự kiện tạm.
DRAFT_MAX_STEPS = 12
DRAFT_TITLE_CHARS = 120
_STEPS_KEY = re.compile(r'"steps"\s*:\s*\[')
_TITLE = re.compile(r'"title"\s*:\s*"((?:[^"\\]|\\.)*)"')


def draft_step_titles(partial: str) -> list[str]:
    """Tên các bước đã sinh xong (chuỗi `title` đã đóng) trong mảng `steps` của đối số `propose_plan` đang sinh dở.
    Chỉ để hiện tạm; chuỗi lỗi escape thì bỏ (kế hoạch thật vẫn tới khi lời gọi xong)."""
    found = _STEPS_KEY.search(partial)
    if found is None:
        return []
    titles: list[str] = []
    for match in _TITLE.finditer(partial, found.end()):
        try:
            title = json.loads(f'"{match.group(1)}"')
        except ValueError:
            continue
        titles.append(title.strip()[:DRAFT_TITLE_CHARS])
        if len(titles) >= DRAFT_MAX_STEPS:
            break
    return [title for title in titles if title]


_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


class FinalAnswerExtractor:
    """Parser JSON tăng dần, chỉ theo dõi key cấp 1 của object gốc.

    `feed(chunk)` trả phần chữ mới của `summary` (đã giải escape) khi `outcome_kind` đã đọc xong và là
    `final`; outcome khác, hoặc `summary` đứng trước `outcome_kind`, không trả gì (fail closed).
    """

    def __init__(self) -> None:
        self._depth = 0
        self._in_string = False
        self._escape: str | None = None
        self._expect_key = False
        self._role: str | None = None  # "key" | "value" | None (chuỗi lồng sâu)
        self._key: str | None = None
        self._buffer: list[str] = []
        self._high_surrogate: int | None = None
        self.kind: str | None = None

    def feed(self, chunk: str) -> str:
        out: list[str] = []
        for char in chunk:
            self._step(char, out)
        return "".join(out)

    def _step(self, char: str, out: list[str]) -> None:
        if self._in_string:
            self._string_char(char, out)
            return
        if char == '"':
            self._in_string = True
            self._role = ("key" if self._expect_key else "value") if self._depth == 1 else None
            self._buffer = []
            return
        if char in "{[":
            self._depth += 1
            if char == "{" and self._depth == 1:
                self._expect_key = True
            return
        if char in "}]":
            self._depth -= 1
            return
        if self._depth == 1:
            if char == ",":
                self._expect_key = True
            elif char == ":":
                self._expect_key = False

    def _string_char(self, char: str, out: list[str]) -> None:
        if self._escape is not None:
            if self._escape == "":
                if char == "u":
                    self._escape = "u"
                    return
                self._escape = None
                self._char(_ESCAPES.get(char, char), out)
                return
            self._escape += char
            if len(self._escape) < 5:
                return
            digits, self._escape = self._escape[1:], None
            try:
                code = int(digits, 16)
            except ValueError:
                return
            self._code_point(code, out)
            return
        if char == "\\":
            self._escape = ""
            return
        if char == '"':
            self._in_string = False
            self._end_string()
            return
        self._char(char, out)

    def _code_point(self, code: int, out: list[str]) -> None:
        if 0xD800 <= code < 0xDC00:
            self._high_surrogate = code
            return
        if 0xDC00 <= code < 0xE000:
            high, self._high_surrogate = self._high_surrogate, None
            if high is not None:
                self._char(chr(0x10000 + ((high - 0xD800) << 10) + (code - 0xDC00)), out)
            return
        self._high_surrogate = None
        self._char(chr(code), out)

    def _char(self, char: str, out: list[str]) -> None:
        if self._role == "key" or (self._role == "value" and self._key == "outcome_kind"):
            self._buffer.append(char)
        elif self._role == "value" and self._key == ANSWER_FIELD and self.kind == FINAL_KIND:
            out.append(char)

    def _end_string(self) -> None:
        if self._role == "key":
            self._key = "".join(self._buffer)
        elif self._role == "value" and self._key == "outcome_kind":
            self.kind = "".join(self._buffer)
        self._role = None
        self._buffer = []
