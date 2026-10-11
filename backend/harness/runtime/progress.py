"""Câu tiến độ của agent gốc và nhãn việc đang làm (Spec 054 §3, §3b).

- Câu tiến độ (progress note): mỗi lượt của agent gốc có lời gọi tool/giao việc kèm một câu ngắn cho người dùng (≤ 160
  ký tự). Protocol native: chữ model trả cùng function call (output item `message`) là câu tiến độ — port đẩy qua
  `publish_model_text` (contextvar, như sink câu trả lời của Spec 021) nên các lớp bọc ModelPort không đổi chữ ký. Model
  không viết chữ thì platform dựng câu từ sự kiện của lượt (`fallback_note`): con nào vừa xong kèm câu đầu kết quả,
  giao việc cho ai việc gì, hoặc tool đang gọi. Câu của model thắng: một lượt có đúng một câu.
- Câu tiến độ chỉ để người dùng theo dõi: không vào state/checkpoint, history của lượt sau, context hay evidence.
- `tool_activity_label`: nhãn đọc được của lời gọi tool cho dòng "{tên}: {việc đang làm}" (≤ 80 ký tự) khi model chưa
  viết `activity_label` — tên tool + phần chính của args.

Câu chữ lấy từ catalog thông báo của platform (`messages.py`), không gắn use case.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from harness.runtime.activity import truncate
from harness.runtime.messages import platform_message
from harness.runtime.types import (
    DEBATE_KEY_PREFIX, FILES_LIST_TOOL_ID, FILES_READ_TOOL_ID, FILES_SAVE_TOOL_ID, KNOWLEDGE_READ_TOOL_ID,
    KNOWLEDGE_SEARCH_TOOL_ID, LOAD_SKILL_TOOL_ID, MEETING_TOOL_ID, MEMORY_TOOL_ID, METRICS_TOOL_ID, SANDBOX_TOOL_ID,
    TEMPLATE_CHANGE_TOOL_ID,
)

PROGRESS_NOTE_CHARS = 160
ACTIVITY_LABEL_CHARS = 80
# Phần args trong nhãn tool và objective trong câu giao việc (trước khi cắt cả câu).
_ARG_CHARS = 48
_OBJECTIVE_CHARS = 90
_SUMMARY_CHARS = 90

_HANDLES = re.compile(r"[ \t]*[\[(]\s*S\d+(?:\s*[,;]\s*S\d+)*\s*[\])]")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s|\n")


# --- Chữ model của lượt ---


@dataclass
class ModelText:
    """Chữ model trả cùng lời gọi function trong lượt gần nhất (None = không có chữ)."""

    text: str | None = None


_TEXT: ContextVar[ModelText | None] = ContextVar("cai_model_text", default=None)


@contextmanager
def model_text_capture() -> Iterator[ModelText]:
    holder = ModelText()
    token = _TEXT.set(holder)
    try:
        yield holder
    finally:
        _TEXT.reset(token)


def reset_model_text() -> None:
    """Đầu mỗi lượt model: bỏ chữ của lượt trước trong cùng node (lượt sửa output)."""
    holder = _TEXT.get()
    if holder is not None:
        holder.text = None


def publish_model_text(text: str | None) -> None:
    """Port model báo chữ của lượt (protocol native: output item `message`)."""
    holder = _TEXT.get()
    if holder is not None:
        holder.text = text if isinstance(text, str) and text.strip() else None


def response_text(output: Sequence[Any] | None) -> str | None:
    """Chữ của các output item `message` (type `output_text`) trong response Responses API; None khi không có."""
    parts: list[str] = []
    for item in output or []:
        kind = item.get("type") if isinstance(item, Mapping) else getattr(item, "type", None)
        if kind != "message":
            continue
        content = item.get("content") if isinstance(item, Mapping) else getattr(item, "content", None)
        for part in content or []:
            part_type = part.get("type") if isinstance(part, Mapping) else getattr(part, "type", None)
            text = part.get("text") if isinstance(part, Mapping) else getattr(part, "text", None)
            if part_type == "output_text" and isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return "\n".join(parts) or None


# --- Câu tiến độ ---


def clean_note(text: str | None, limit: int = PROGRESS_NOTE_CHARS) -> str | None:
    """Một dòng, bỏ cụm handle nguồn (S1…), cắt theo trần; None khi rỗng."""
    if not text:
        return None
    cleaned = " ".join(_HANDLES.sub("", text).split())
    return truncate(cleaned, limit) if cleaned else None


def first_sentence(text: str | None, limit: int = _SUMMARY_CHARS) -> str:
    """Câu đầu (hoặc dòng đầu) của một đoạn kết quả, bỏ đánh dấu markdown đầu dòng, rút gọn."""
    if not text:
        return ""
    stripped = re.sub(r"^[\s#>*\-]+", "", text.replace("**", "").replace("__", "").strip())
    head = _SENTENCE_END.split(stripped, maxsplit=1)[0]
    return truncate(" ".join(head.split()).rstrip(" .!?:;"), limit)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _arg_text(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, list):
        return ", ".join(_arg_text(item) for item in value[:3]) + (", …" if len(value) > 3 else "")
    return _json(value)


_OPAQUE_ID = re.compile(r"[A-Za-z0-9_\-]{20,}[?#]?[A-Za-z0-9_\-=&]*")


def _opaque_id(value: Any) -> bool:
    """Đối số chỉ là ID máy (vd ID file Drive dài, không khoảng trắng): người dùng không đọc được, không đưa vào nhãn
    (retest 04/10: "gọi sheets_describe 1mvag9iJ…")."""
    return isinstance(value, str) and " " not in value.strip() and bool(_OPAQUE_ID.fullmatch(value.strip()))


def tool_activity_label(outcome: Mapping[str, Any], *, skill_names: Mapping[str, str] | None = None) -> str:
    """Nhãn của lời gọi tool cho dòng "{tên}: {việc đang làm}": tên tool (bỏ tiền tố connector) + phần chính của args.
    Chỉ args model gửi, không có kết quả tool. `skill_names` (Spec 062 D24): tên đọc được của skill cho `skill_load`."""
    if outcome.get("outcome_kind") == "tool_call":
        tool_id = str(outcome.get("tool_id") or "")
        name = tool_id.rsplit(".", 1)[-1] or tool_id
        args = outcome.get("args") or {}
        values = [_arg_text(value) for value in args.values()
                  if value not in (None, "", [], {}) and not _opaque_id(value)][:2]
        detail = truncate(" · ".join(values), _ARG_CHARS) if values else ""
        return truncate(platform_message("progress.tool_connector", tool=name, detail=detail).strip(),
                        ACTIVITY_LABEL_CHARS)
    tool = str(outcome.get("tool") or "")
    if tool not in _BUILTIN_DETAIL:
        tool = KNOWLEDGE_SEARCH_TOOL_ID
    detail = _BUILTIN_DETAIL[tool](outcome, skill_names or {})
    return truncate(platform_message(f"progress.tool.{tool}", detail=truncate(_arg_text(detail), _ARG_CHARS)).strip(),
                    ACTIVITY_LABEL_CHARS)


def _files_detail(outcome: Mapping[str, Any], _names: Mapping[str, str]) -> Any:
    query = outcome.get("conversation_files_query") or {}
    return query.get("name") or query.get("file_id") or ""


def _skill_detail(outcome: Mapping[str, Any], names: Mapping[str, str]) -> Any:
    query = outcome.get("skill_query") or {}
    skill_id = str(query.get("skill_id") or "")
    name = names.get(skill_id) or skill_id
    # Spec 063 §3: đọc một file kèm của skill → "tên skill · đường dẫn".
    return f"{name} · {query['path']}" if query.get("path") else name


# Phần args chính trong nhãn của từng tool built-in (khóa = tool_id = khóa nhãn `progress.tool.<tool_id>`, Spec 063).
_BUILTIN_DETAIL: dict[str, Callable[[Mapping[str, Any], Mapping[str, str]], Any]] = {
    METRICS_TOOL_ID: lambda outcome, _: (outcome.get("metric_query") or {}).get("metric_id") or "",
    KNOWLEDGE_SEARCH_TOOL_ID: lambda outcome, _: (outcome.get("knowledge_query") or {}).get("query") or "",
    KNOWLEDGE_READ_TOOL_ID: lambda outcome, _: ", ".join((outcome.get("knowledge_query") or {}).get("section_refs")
                                                         or []),
    FILES_LIST_TOOL_ID: lambda outcome, _: "",
    FILES_READ_TOOL_ID: _files_detail,
    FILES_SAVE_TOOL_ID: _files_detail,
    SANDBOX_TOOL_ID: lambda outcome, _: "",
    LOAD_SKILL_TOOL_ID: _skill_detail,
    MEMORY_TOOL_ID: lambda outcome, _: (outcome.get("memory_query") or {}).get("path") or "",
    MEETING_TOOL_ID: lambda outcome, _: "",
    TEMPLATE_CHANGE_TOOL_ID: lambda outcome, _: "",
    "routine_list": lambda outcome, _: "",
    "notify": lambda outcome, _: "",
    # Spec 065.
    "ticket_create": lambda outcome, _: (outcome.get("platform_query") or {}).get("title") or "",
    "ticket_list": lambda outcome, _: "",
    "ticket_read": lambda outcome, _: (outcome.get("platform_query") or {}).get("ticket") or "",
    "ticket_comment": lambda outcome, _: (outcome.get("platform_query") or {}).get("ticket") or "",
    "ticket_update_status": lambda outcome, _: " → ".join(
        str(value) for value in ((outcome.get("platform_query") or {}).get("ticket"),
                                 (outcome.get("platform_query") or {}).get("status")) if value),
    "template_read": lambda outcome, _: "/".join(
        str(value) for value in ((outcome.get("platform_query") or {}).get("section"),
                                 (outcome.get("platform_query") or {}).get("id")) if value),
    "trace_read": lambda outcome, _: (outcome.get("platform_query") or {}).get("run") or "",
}


def _tool_calls(outcome: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if outcome.get("outcome_kind") == "tool_batch":
        return list(outcome.get("calls") or [])
    if outcome.get("outcome_kind") in {"tool_call", "tool_request"}:
        return [outcome]
    return []


def finished_children(child_results: Mapping[str, Mapping[str, Any]], seen: Sequence[str]) -> list[str]:
    """assignment_id của kết quả con (agent/người, không tính vòng tranh luận) chưa được nhắc trong câu tiến độ nào."""
    return [key for key, result in child_results.items()
            if key not in seen and not str(result.get("delegation_key") or "").startswith(DEBATE_KEY_PREFIX)]


def fallback_note(outcome: Mapping[str, Any], finished: Sequence[Mapping[str, Any]],
                  name: Callable[[str], str]) -> str | None:
    """Câu tiến độ platform dựng khi model không viết chữ: con vừa xong (câu đầu kết quả), rồi việc của lượt (giao việc
    cho ai, việc gì; hoặc tool đang gọi). None khi lượt không có gì để nói."""
    parts: list[str] = []
    for result in finished:
        agent = name(str(result.get("agent_id") or ""))
        if result.get("status") != "succeeded":
            parts.append(platform_message("progress.child_failed", agent=agent))
            continue
        human = result.get("human_result") or {}
        summary = first_sentence(result.get("summary") or human.get("summary"))
        parts.append(platform_message("progress.child_done", agent=agent, summary=summary) if summary
                     else platform_message("progress.child_done_bare", agent=agent))
    kind = outcome.get("outcome_kind")
    if kind == "delegate":
        assignments = list(outcome.get("assignments") or [])
        if len(assignments) == 1:
            item = assignments[0]
            parts.append(platform_message("progress.delegate_one", agent=name(str(item.get("target_agent_id") or "")),
                                          objective=truncate(" ".join(str(item.get("objective") or "").split()),
                                                             _OBJECTIVE_CHARS)))
        elif assignments:
            names = ", ".join(dict.fromkeys(name(str(item.get("target_agent_id") or "")) for item in assignments))
            parts.append(platform_message("progress.delegate_many", agents=names))
    else:
        calls = _tool_calls(outcome)
        if calls:
            labels = list(dict.fromkeys(tool_activity_label(call) for call in calls))
            parts.append(platform_message("progress.tools", tools="; ".join(labels[:3])))
    return clean_note(" ".join(parts)) if parts else None
