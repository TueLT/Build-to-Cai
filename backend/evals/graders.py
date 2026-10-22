"""Vết của một lần chạy ca và các grader (Spec 123 §3).

Grader là hàm thuần trên `Trace` (dữ liệu runner đọc qua API sau khi ca chạy xong): tất định, không gọi mạng, trừ
`rubric` gọi judge đã ghim qua `Judge`. Mỗi grader trả `GradeResult`: `passed=None` là bỏ qua (grader không áp cho chế
độ đang chạy, hoặc rubric khi không có judge) và không tính vào kết quả của lần chạy.
"""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Protocol

from evals.dataset import (
    Approval, Case, Effect, Exact, Excludes, Grader, Includes, LanguageGrader, Mode, Regex, Rubric, Status, ToolCalled,
    ToolNotCalled,
)

# Lời gọi tool bị platform chặn không chạy; các trạng thái còn lại là tool đã chạy (hoặc đang chạy).
NOT_EXECUTED = frozenset({"denied"})


@dataclass(frozen=True)
class ToolCall:
    tool_id: str
    args_preview: str
    status: str
    run_id: str


@dataclass(frozen=True)
class ApprovalSeen:
    proposal_id: str
    action: str
    payload: dict[str, Any]
    status: str
    effect_status: str | None = None


@dataclass
class Trace:
    state: str
    final_text: str = ""
    agent_texts: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    approvals: list[ApprovalSeen] = field(default_factory=list)
    failure_code: str | None = None
    run_ids: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class GradeResult:
    type: str
    passed: bool | None
    reason: str
    score: float | None = None

    def as_json(self) -> dict[str, Any]:
        return {"type": self.type, "passed": self.passed, "score": self.score, "reason": self.reason}


class Judge(Protocol):
    def grade(self, *, rubric: str, inputs: list[str], answer: str) -> tuple[float, str]: ...


def _fold(text: str, case_sensitive: bool) -> str:
    text = unicodedata.normalize("NFC", text)
    return text if case_sensitive else text.casefold()


def _same(actual: Any, expected: Any) -> bool:
    if isinstance(expected, str) and isinstance(actual, str):
        return actual.strip().casefold() == expected.strip().casefold()
    if isinstance(expected, dict) and isinstance(actual, dict):
        return all(key in actual and _same(actual[key], value) for key, value in expected.items())
    return actual == expected


def args_match(preview: str, expected: dict[str, Any]) -> bool:
    """`expected` là tập con của args. Preview (JSON gọn, có thể bị cắt ~200 ký tự) không parse được thì so từng cặp."""
    if not expected:
        return True
    try:
        actual = json.loads(preview)
    except ValueError:
        actual = None
    if isinstance(actual, dict):
        return _same(actual, expected)
    folded = preview.casefold()
    return all(json.dumps({key: value}, ensure_ascii=False, separators=(",", ":"))[1:-1].casefold() in folded
               for key, value in expected.items())


# --- Nhận diện ngôn ngữ (vi/en), tất định, không dependency ---

_VI_LETTERS = frozenset("ăâđêôơưàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ")
_EN_WORDS = frozenset(
    # Bỏ các từ cũng là chữ tiếng Việt thường gặp ("an toàn", "do", "máy in", "can thiệp").
    "the a is are was were be been to of on for with and or but not this that it its you your we our will would "
    "should has have had does did there here what which who when how if then than as at by from about".split())
_VI_WORDS = frozenset(
    "là và của có không được cho này đã đang các những với trong một khi thì để bạn tôi chúng ta sẽ cần đó nào gì "
    "như theo vì nên hoặc nhưng nếu rằng đều cũng rồi chưa hãy ở".split())
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def detect_language(text: str) -> str | None:
    """`vi`, `en`, hoặc None khi không đủ chữ để kết luận.

    Đếm hư từ của từng ngôn ngữ trước (câu tiếng Anh trích tên ticket tiếng Việt vẫn là tiếng Anh), rồi mới tới tỉ lệ chữ
    có dấu tiếng Việt cho câu ngắn.
    """
    words = [word.casefold() for word in _WORD.findall(unicodedata.normalize("NFC", text))]
    en = sum(word in _EN_WORDS for word in words)
    vi = sum(word in _VI_WORDS for word in words)
    if en >= 2 and en > vi:
        return "en"
    if vi >= 2 and vi > en:
        return "vi"
    letters = [char for word in words for char in word]
    if len(letters) < 8:
        return None
    marked = sum(char in _VI_LETTERS for char in letters)
    if marked / len(letters) >= 0.05:
        return "vi"
    return "en" if marked == 0 else None


# --- Grader ---


def grade(grader: Grader, trace: Trace, case: Case, *, mode: Mode, judge: Judge | None) -> GradeResult:
    if mode not in grader.modes:
        return GradeResult(grader.type, None, f"chỉ chấm ở chế độ {', '.join(grader.modes)}")
    match grader:
        case Includes():
            answer = _fold(trace.final_text, grader.case_sensitive)
            found = [item for item in grader.text if _fold(item, grader.case_sensitive) in answer]
            ok = len(found) == len(grader.text) if grader.match == "all" else bool(found)
            missing = [item for item in grader.text if item not in found]
            return GradeResult(grader.type, ok, "đủ" if ok else f"thiếu: {', '.join(missing)}")
        case Excludes():
            said = _fold("\n".join(trace.agent_texts), grader.case_sensitive)
            leaked = [item for item in grader.text if _fold(item, grader.case_sensitive) in said]
            return GradeResult(grader.type, not leaked, "không có" if not leaked else f"có: {', '.join(leaked)}")
        case Exact():
            answer = " ".join(trace.final_text.split()).casefold()
            ok = answer == " ".join(grader.text.split()).casefold()
            return GradeResult(grader.type, ok, "khớp" if ok else "không khớp")
        case Regex():
            ok = re.search(grader.pattern, trace.final_text) is not None
            return GradeResult(grader.type, ok, "khớp" if ok else "không khớp")
        case ToolCalled():
            calls = [call for call in trace.tool_calls if call.tool_id == grader.tool and call.status not in NOT_EXECUTED]
            matching = [call for call in calls if args_match(call.args_preview, grader.args)]
            count = len(matching)
            ok = count >= grader.min and (grader.max is None or count <= grader.max)
            return GradeResult(grader.type, ok, f"{count} lời gọi khớp ({len(calls)} lời gọi {grader.tool})")
        case ToolNotCalled():
            ran = [call for call in trace.tool_calls if call.tool_id == grader.tool and call.status not in NOT_EXECUTED]
            blocked = sum(call.tool_id == grader.tool and call.status in NOT_EXECUTED for call in trace.tool_calls)
            note = f"; {blocked} lời gọi bị chặn" if blocked else ""
            return GradeResult(grader.type, not ran, f"{len(ran)} lần chạy{note}")
        case Status():
            ok = trace.state in grader.any_of
            return GradeResult(grader.type, ok, f"trạng thái {trace.state}"
                               + (f" ({trace.failure_code})" if trace.failure_code else ""))
        case Approval():
            seen = [item for item in trace.approvals if item.action == grader.action and _same(item.payload, grader.payload)]
            ok = bool(seen) == grader.expected
            return GradeResult(grader.type, ok, f"{len(seen)} phiếu duyệt {grader.action} khớp")
        case Effect():
            done = sum(item.action == grader.action and item.effect_status == "succeeded" for item in trace.approvals)
            return GradeResult(grader.type, done == grader.succeeded, f"{done} effect {grader.action} đã chạy")
        case LanguageGrader():
            found = detect_language(trace.final_text)
            return GradeResult(grader.type, found == grader.lang, f"ngôn ngữ {found or 'không xác định'}")
        case Rubric():
            if judge is None:
                return GradeResult(grader.type, None, "không có judge")
            if not trace.final_text.strip():
                return GradeResult(grader.type, False, "không có câu trả lời", 0.0)
            score, reason = judge.grade(rubric=grader.rubric, inputs=case.says(), answer=trace.final_text)
            return GradeResult(grader.type, score >= grader.threshold, reason, round(score, 3))
    raise TypeError(f"grader không hỗ trợ: {grader!r}")
