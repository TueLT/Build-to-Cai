"""Câu tiến độ của agent gốc và nhãn việc đang làm (Spec 054 §3, §3b).

- Câu tiến độ (progress note): mỗi lượt của agent gốc có lời gọi tool/giao việc kèm một câu ngắn cho người dùng (≤ 160
  ký tự). Protocol native: chữ model trả cùng function call (output item `message`) là câu tiến độ — port đẩy qua
  `publish_model_text` (contextvar, như sink câu trả lời của Spec 021) nên các lớp bọc ModelPort không đổi chữ ký. Model
  không viết chữ thì platform dựng câu từ sự kiện của lượt (`fallback_note`): con nào vừa xong kèm câu đầu kết quả,
  giao việc cho ai việc gì, hoặc tool đang gọi. Câu của model thắng: một lượt có đúng một câu.
- Câu tiến độ chỉ để người dùng theo dõi: không vào state/checkpoint, history của lượt sau, context hay evidence.
- `tool_activity_label`: nhãn đọc được của lời gọi tool cho dòng "{tên}: {việc đang làm}" (≤ 80 ký tự) khi model chưa
  viết `activity_label` — built-in: việc + phần chính của args; tool connector: loại việc + tên đọc được theo Template
  (`source.title`, sửa 12/10/2026), không bao giờ tool id hay args thô (args xem ở chi tiết dòng vết).

Câu chữ lấy từ catalog thông báo của platform (`messages.py`), không gắn use case.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from harness.runtime.activity import truncate
from harness.runtime.messages import platform_message
from harness.runtime.types import (
    DEBATE_KEY_PREFIX, FILES_LIST_TOOL_ID, FILES_READ_TOOL_ID, FILES_SAVE_TOOL_ID, KNOWLEDGE_READ_TOOL_ID, ARTIFACT_RENDER_TOOL_ID,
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


def _connector_title(display: Any, args: Mapping[str, Any]) -> str | None:
    """Tên đọc được của lời gọi tool connector theo Template: tên bảng (`name_arg` → `value_titles`) hoặc `title`."""
    if display is None:
        return None
    name_arg = getattr(display, "name_arg", None)
    titles = getattr(display, "value_titles", None) or {}
    value = args.get(name_arg) if name_arg else None
    if isinstance(value, str) and value.strip():
        key = value.strip()
        mapped = titles.get(key) or (titles.get(key.rsplit(".", 1)[-1]) if "." in key else None)
        if mapped:
            return mapped
    title = getattr(display, "title", None)
    return title if isinstance(title, str) and title.strip() else None


def tool_activity_label(outcome: Mapping[str, Any], *, skill_names: Mapping[str, str] | None = None,
                        tools: Mapping[str, Any] | None = None) -> str:
    """Nhãn của lời gọi tool cho dòng "{tên}: {việc đang làm}". Chỉ args model gửi, không có kết quả tool.
    `skill_names` (Spec 062 D24): tên đọc được của skill cho `skill_load`. `tools`: cách hiện nguồn của tool theo Template
    (`SourceCatalog.tools`: `kind`, `title`, `name_arg`, `value_titles`) — tool connector hiện "đọc dữ liệu: <tên>" /
    "đọc tài liệu: <tên>" / "tra cứu: <tên>"; không có tên thì chỉ loại việc. Không có tool id hay args thô (sửa 12/10/2026)."""
    if outcome.get("outcome_kind") == "tool_call":
        tool_id = str(outcome.get("tool_id") or "")
        display = (tools or {}).get(tool_id) or (tools or {}).get(tool_id.rsplit(".", 1)[-1])
        kind = getattr(display, "kind", None)
        kind = kind if kind in {"data", "document", "lookup"} else "data"
        title = _connector_title(display, outcome.get("args") or {})
        label = (platform_message(f"progress.tool_connector.{kind}", title=title) if title
                 else platform_message(f"progress.tool_connector_bare.{kind}"))
        return truncate(label.strip(), ACTIVITY_LABEL_CHARS)
    tool = str(outcome.get("tool") or "")
    if tool not in _BUILTIN_DETAIL:
        tool = KNOWLEDGE_SEARCH_TOOL_ID
    detail = _BUILTIN_DETAIL[tool](outcome, skill_names or {})
    label = platform_message(f"progress.tool.{tool}", detail=truncate(_arg_text(detail), _ARG_CHARS))
    return truncate(" ".join(label.split()), ACTIVITY_LABEL_CHARS)  # không có detail: không để hai dấu cách


def _files_detail(outcome: Mapping[str, Any], _names: Mapping[str, str]) -> Any:
    """Tên file (graph điền tên của file theo id trước khi dựng nhãn); không bao giờ id `rf_…`/`cf_…` (F11)."""
    query = outcome.get("conversation_files_query") or {}
    return query.get("name") or ""


def _skill_detail(outcome: Mapping[str, Any], names: Mapping[str, str]) -> Any:
    query = outcome.get("skill_query") or {}
    skill_id = str(query.get("skill_id") or "")
    name = names.get(skill_id) or skill_id
    # Spec 063 §3: đọc một file kèm của skill → "tên skill · đường dẫn".
    return f"{name} · {query['path']}" if query.get("path") else name


_COMPUTER_ACTIVITY = {
    "navigate": "navigate", "new_tab": "navigate", "read_page": "read", "find": "read", "get_page_text": "read",
    "screenshot": "look", "zoom": "look", "cursor_position": "look", "left_click": "click", "right_click": "click",
    "middle_click": "click", "double_click": "click", "triple_click": "click", "hover": "click", "mouse_move": "click",
    "left_click_drag": "click", "left_mouse_down": "click", "left_mouse_up": "click", "form_input": "type",
    "type": "type", "key": "key", "hold_key": "key", "scroll": "scroll", "scroll_to": "scroll", "wait": "wait",
    "list_tabs": "tabs", "switch_tab": "tabs", "close_tab": "tabs", "handle_dialog": "click",
    "file_upload": "upload", "request_sign_in": "sign_in", "handoff": "handoff", "export_file": "files",
    "import_file": "files",
}


def _computer_detail(outcome: Mapping[str, Any], _names: Mapping[str, str]) -> Any:
    """Spec 170: việc của member (mở <host>, bấm, nhập chữ…) — không bao giờ chữ model gõ hay URL đầy đủ."""
    query = outcome.get("computer_query") or {}
    member = str(query.get("member") or "")
    key = _COMPUTER_ACTIVITY.get(member, "other")
    if key == "navigate":
        url = str((query.get("args") or {}).get("url") or "")
        host = urlsplit(url if "://" in url else f"https://{url}").hostname or url
        return platform_message("progress.computer.navigate", host=host[:80]) if url else platform_message(
            "progress.computer.read")
    return platform_message(f"progress.computer.{key}")


# Phần args chính trong nhãn của từng tool built-in (khóa = tool_id = khóa nhãn `progress.tool.<tool_id>`, Spec 063).
_BUILTIN_DETAIL: dict[str, Callable[[Mapping[str, Any], Mapping[str, str]], Any]] = {
    METRICS_TOOL_ID: lambda outcome, _: (outcome.get("metric_query") or {}).get("metric_id") or "",
    KNOWLEDGE_SEARCH_TOOL_ID: lambda outcome, _: (outcome.get("knowledge_query") or {}).get("query") or "",
    KNOWLEDGE_READ_TOOL_ID: lambda outcome, _: ", ".join((outcome.get("knowledge_query") or {}).get("section_refs")
                                                         or []),
    FILES_LIST_TOOL_ID: lambda outcome, _: "",
    FILES_READ_TOOL_ID: _files_detail,
    FILES_SAVE_TOOL_ID: _files_detail,
    ARTIFACT_RENDER_TOOL_ID: _files_detail,
    SANDBOX_TOOL_ID: lambda outcome, _: "",
    LOAD_SKILL_TOOL_ID: _skill_detail,
    MEMORY_TOOL_ID: lambda outcome, _: (outcome.get("memory_query") or {}).get("path") or "",
    MEETING_TOOL_ID: lambda outcome, _: "",
    TEMPLATE_CHANGE_TOOL_ID: lambda outcome, _: "",
    "routine_list": lambda outcome, _: "",
    "notify": lambda outcome, _: "",
    "browser": _computer_detail,
    "computer": _computer_detail,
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
    "admin_overview": lambda outcome, _: "",
    "run_list": lambda outcome, _: " ".join(
        str(value) for value in ((outcome.get("platform_query") or {}).get("agent_id"),
                                 (outcome.get("platform_query") or {}).get("status")) if value),
    "approval_list": lambda outcome, _: " ".join(
        str(value) for value in ((outcome.get("platform_query") or {}).get("kind"),
                                 (outcome.get("platform_query") or {}).get("state")) if value),
    "connector_status": lambda outcome, _: "",
    "audit_search": lambda outcome, _: (outcome.get("platform_query") or {}).get("action") or "",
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
                  name: Callable[[str], str], *, tools: Mapping[str, Any] | None = None) -> str | None:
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
            labels = list(dict.fromkeys(tool_activity_label(call, tools=tools) for call in calls))
            parts.append(platform_message("progress.tools", tools="; ".join(labels[:3])))
    return clean_note(" ".join(parts)) if parts else None
