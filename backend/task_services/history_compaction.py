"""Ngân sách history theo token và tóm tắt hội thoại (Spec 055 §7, slice 5) — phần quyết định và phần đọc.

**Ước lượng tổng input của một lượt** (system + tools + thẻ outline + history + objective):

- *History* (bản tóm tắt + các lượt sau nó): đếm ký tự đúng như model nhận — `history_message_cost` (Spec 050 §8: text +
  handle nguồn + dòng chú giải lần đầu do message đưa vào) — rồi đổi sang token bằng hệ số sẵn có của platform
  `harness.runtime.rate_limit.CHARS_PER_TOKEN` (2,6 ký tự/token, đo ở Q-04 cho input của Template demo; cùng hệ số bộ giới
  hạn TPM dùng để đặt chỗ), làm tròn lên. Repo không có tokenizer; hệ số này là bộ đếm sẵn có duy nhất.
- *Phần cố định* (system + tools + thẻ outline + objective): **đo**, không đoán — `run_usage.first_input_tokens` là token
  vào provider báo cho lời gọi model đầu tiên của run gốc lượt trước (lúc đó input = phần cố định + history đã gửi). Phần
  cố định = số đo đó − ước lượng history mà run đó đã nhận (dựng lại: các lượt trước request đó + bản tóm tắt đã có lúc run
  được tạo). Objective của lượt kế tiếp coi như bằng objective lượt trước. Chưa có số đo (lượt đầu, model không báo usage)
  → phần cố định = 0: ngưỡng chỉ tính history (ước lượng thấp, không bao giờ cắt nhầm).

**Quyết định** (ngưỡng % cửa sổ `context_window_tokens` của model, đọc từ `org_model_settings`, mặc định 50 / 75):

- Sau lượt: ước lượng lượt kế tiếp > mềm → xếp job tóm tắt nền cho (hội thoại, agent đích).
- Đầu lượt: ≤ cứng → gửi history hiện có (bản tóm tắt + lượt sau nó, hoặc đầy đủ); > cứng → chờ tóm tắt; tóm tắt lỗi
  hẳn → gửi đầy đủ nếu ≤ trần input thật của model (`max_input_tokens`, không khai thì cửa sổ), quá nữa → request lỗi
  `history_too_long`. Không bao giờ cắt lượt cũ; trần message/ký tự cũ (`CAI_CONTEXT_HISTORY_*`) không áp.
- Tóm tắt: các lượt cũ nhất cho tới khi phần còn lại (phần cố định + bản tóm tắt dự kiến + lượt chưa tóm) dưới ngưỡng mềm.

**Dòng tóm tắt** `{kind, text, source_refs, requester_ref, message_ids}`; đưa vào model chỉ dòng mà requester hiện tại
đọc được mọi nguồn (`source.read`, có audit như history) và không dẫn từ tin "xem riêng" của người khác (slice 4).
"""
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from harness.runtime.rate_limit import CHARS_PER_TOKEN
from harness.runtime.source_handles import history_message_cost
from persistence.conversation_summaries import ConversationSummary, HistoryTurn

# Tác giả của mục tóm tắt trong history gửi model (không phải principal; model thấy đây là bản tóm tắt của platform).
SUMMARY_AUTHOR = "platform:history_summary"
SUMMARY_LINE_KINDS = ("conclusion", "decision", "open_item")
DEFAULT_SOFT_PCT = 50
DEFAULT_HARD_PCT = 75
# Bản tóm tắt mới chưa có lúc chọn số lượt cần tóm: dự phòng thêm 5% ngưỡng mềm cho nó (ngoài bản tóm tắt cũ).
SUMMARY_RESERVE_RATIO = 0.05
HISTORY_TOO_LONG = "history_too_long"


def estimate_tokens(chars: int) -> int:
    """Ký tự → token theo hệ số của platform (`CHARS_PER_TOKEN`), làm tròn lên."""
    return math.ceil(max(0, chars) / CHARS_PER_TOKEN)


@dataclass(frozen=True)
class HistoryBudget:
    """Ngân sách của một lượt: cửa sổ model, trần input thật, ngưỡng (%) và phần cố định đã đo (token)."""

    window_tokens: int
    input_limit_tokens: int
    soft_pct: int = DEFAULT_SOFT_PCT
    hard_pct: int = DEFAULT_HARD_PCT
    overhead_tokens: int = 0

    @property
    def soft_tokens(self) -> int:
        return self.window_tokens * self.soft_pct // 100

    @property
    def hard_tokens(self) -> int:
        return self.window_tokens * self.hard_pct // 100


@dataclass(frozen=True)
class HistoryEstimate:
    """Ước lượng tổng input của một lượt: `summary` (None = chưa có), lượt chưa tóm `turns`, token của history."""

    summary: ConversationSummary | None
    turns: tuple[HistoryTurn, ...]
    history_tokens: int
    overhead_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.overhead_tokens + self.history_tokens


def summary_line_text(line: Mapping[str, Any]) -> str:
    from harness.runtime.messages import platform_message
    kind = line.get("kind") if line.get("kind") in SUMMARY_LINE_KINDS else "conclusion"
    return platform_message(f"history.summary.{kind}", text=str(line.get("text") or ""))


def summary_history_items(lines: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Dòng tóm tắt → mục history gửi model (một mục mỗi dòng, để kiểm quyền và chú giải nguồn theo dòng)."""
    return [{"author_ref": SUMMARY_AUTHOR, "text": summary_line_text(line),
             "source_refs": list(line.get("source_refs") or [])} for line in lines]


def uncovered_turns(turns: Sequence[HistoryTurn], summary: ConversationSummary | None) -> list[HistoryTurn]:
    if summary is None:
        return list(turns)
    return [turn for turn in turns if turn.last_sequence > summary.covers_through_sequence]


def history_chars(lines: Iterable[Mapping[str, Any]], turns: Sequence[HistoryTurn], handles: dict[str, str]) -> int:
    """Ký tự gửi model của bản tóm tắt + các lượt (cách đếm Spec 050 §8; chú giải nguồn chỉ tính lần đầu)."""
    handles = dict(handles)
    introduced: set[str] = set()
    total = 0
    for item in summary_history_items(lines):
        total += history_message_cost(item["text"], item["source_refs"], handles, introduced)
    for item in sorted((item for turn in turns for item in turn.items), key=lambda entry: entry.sequence):
        total += history_message_cost(item.text, item.source_refs, handles, introduced)
    return total


def turn_tokens(turns: Sequence[HistoryTurn], handles: dict[str, str]) -> list[int]:
    """Token của từng lượt (cũ → mới), chú giải nguồn tính ở lượt đầu tiên dẫn nguồn đó."""
    handles = dict(handles)
    introduced: set[str] = set()
    return [estimate_tokens(sum(history_message_cost(item.text, item.source_refs, handles, introduced)
                                for item in turn.items)) for turn in turns]


def estimate(turns: Sequence[HistoryTurn], summary: ConversationSummary | None, handles: dict[str, str], *,
             overhead_tokens: int) -> HistoryEstimate:
    remaining = uncovered_turns(turns, summary)
    lines = summary.lines if summary is not None else ()
    return HistoryEstimate(summary=summary, turns=tuple(remaining),
                           history_tokens=estimate_tokens(history_chars(lines, remaining, handles)),
                           overhead_tokens=max(0, overhead_tokens))


def needs_background_summary(current: HistoryEstimate, budget: HistoryBudget) -> bool:
    """Sau lượt: lượt kế tiếp vượt ngưỡng mềm và còn lượt chưa tóm."""
    return bool(current.turns) and current.total_tokens > budget.soft_tokens


def start_decision(current: HistoryEstimate, budget: HistoryBudget) -> str:
    """Đầu lượt: `send` (≤ ngưỡng cứng, hoặc không còn gì để tóm) hoặc `summarize` (chờ tóm tắt)."""
    if current.total_tokens <= budget.hard_tokens or not current.turns:
        return "send"
    return "summarize"


def fits_model(current: HistoryEstimate, budget: HistoryBudget) -> bool:
    """Tóm tắt lỗi hẳn: history đầy đủ vẫn vừa trần input thật của model?"""
    return current.total_tokens <= budget.input_limit_tokens


def turns_to_summarize(current: HistoryEstimate, budget: HistoryBudget, handles: dict[str, str]) -> int:
    """Số lượt cũ nhất (trong `current.turns`) cần tóm để phần còn lại dưới ngưỡng mềm. Bản tóm tắt mới được dự phòng
    bằng bản cũ + `SUMMARY_RESERVE_RATIO` ngưỡng mềm. Không đủ dù tóm hết → tóm hết."""
    turns = list(current.turns)
    if not turns:
        return 0
    lines = current.summary.lines if current.summary is not None else ()
    reserve = estimate_tokens(history_chars(lines, [], handles)) + int(budget.soft_tokens * SUMMARY_RESERVE_RATIO)
    costs = turn_tokens(turns, handles)
    for covered in range(1, len(turns) + 1):
        if current.overhead_tokens + reserve + sum(costs[covered:]) < budget.soft_tokens:
            return covered
    return len(turns)


def readable_for(services: Any, context: Any) -> Callable[[str], bool]:
    """`source.read` của viewer/requester (qua `PlatformServices.authorize`, có audit) dạng có/không."""
    from governance.auth.actions import Action, ResourceType
    from task_services.platform import Denied

    def readable(source_id: str) -> bool:
        try:
            services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        except Denied:
            return False
        return True

    return readable


def visible_lines(lines: Iterable[Mapping[str, Any]], *, readable: Callable[[str], bool], requester_id: str,
                  private_ids: set[str]) -> list[dict[str, Any]]:
    """Dòng tóm tắt requester hiện tại được nhận: mọi nguồn đọc được, không dẫn từ tin "xem riêng" của người khác."""
    visible = []
    for line in lines:
        if any(not readable(str(ref.get("source_id", ""))) for ref in line.get("source_refs") or []):
            continue
        if line.get("requester_ref") != requester_id and private_ids.intersection(line.get("message_ids") or []):
            continue
        visible.append(dict(line))
    return visible


# --- Đọc bản tóm tắt cho web (mốc "Đã tóm tắt N lượt trước · Xem bản tóm tắt") ---


class ConversationSummaryServices:
    """`GET /conversations/{id}/summaries`: bản tóm tắt mới nhất của mỗi agent đích, chỉ đọc. Quyền như đọc history hội
    thoại (thành viên + `conversation.read`); dòng có nguồn viewer không đọc được hoặc dẫn từ tin "xem riêng" của người
    khác bị bỏ (như khi đưa vào model)."""

    def __init__(self, services: Any) -> None:
        self._services = services

    def list_for_conversation(self, verified_user_id: str, conversation_id: str) -> list[dict[str, Any]]:
        from persistence.conversation_summaries import conversation_latest_summaries, private_message_ids
        context = self._services.viewer(verified_user_id)
        self._services._read_conversation(context, verified_user_id, conversation_id)
        with self._services.engine.connect() as conn:
            summaries = conversation_latest_summaries(conn, context.org_id, conversation_id)
            ids = {message_id for summary in summaries for line in summary.lines
                   for message_id in line.get("message_ids") or []}
            private = private_message_ids(conn, context.org_id, ids)
        readable = readable_for(self._services, context)
        return [{"agent_id": summary.agent_id, "version": summary.version,
                 "covers_through_sequence": summary.covers_through_sequence, "turns_covered": summary.turns_covered,
                 "model": summary.model, "created_at": summary.created_at,
                 "lines": [{"kind": line.get("kind") if line.get("kind") in SUMMARY_LINE_KINDS else "conclusion",
                            "text": str(line.get("text") or ""), "source_refs": list(line.get("source_refs") or []),
                            "requester_ref": line.get("requester_ref")}
                           for line in visible_lines(summary.lines, readable=readable,
                                                     requester_id=verified_user_id, private_ids=private)]}
                for summary in summaries]
