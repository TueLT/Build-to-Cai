"""Dòng hoạt động của run (Spec 025): phần harness, không phụ thuộc DB hay provider.

- `ActivityPort`: nơi graph/orchestrator báo bước model, lời gọi tool, lần chạy sandbox và việc giao cho agent con
  ngay khi xảy ra. Adapter bền (PostgreSQL + outbox) nằm ở `persistence.run_activity`. Lỗi của port không bao giờ
  làm hỏng run: graph gọi qua `safely` (log rồi bỏ qua).
- `ReasoningCapture`: nhận tóm tắt suy nghĩ (reasoning summary) của một lượt model. Model port đẩy từng đoạn chữ
  (`emit`, chuyển tiếp ra luồng tạm `run.reasoning_delta`) và bản đầy đủ từ response (`complete`). Sink hiện hành đi
  qua `contextvars` (`reasoning_sink`/`current_reasoning_sink`) giống sink câu trả lời (Spec 021), nên các lớp bọc
  ModelPort không phải đổi chữ ký `decide(context)`.

Tóm tắt suy nghĩ chỉ để người xem run đọc: không vào state/checkpoint, không vào context của lượt sau, không phải
nguồn hay evidence. Có thể không khớp hoàn toàn hành động của agent.
"""

import json
import logging
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal, Protocol

logger = logging.getLogger("cai.activity")

# Trần args rút gọn của tool trong dòng hoạt động (Spec 025 §1: "tối đa ~200 ký tự"). Không cấu hình: đây là giới hạn
# hiển thị cố định của contract, không phải thông số vận hành.
TOOL_ARGS_PREVIEW_CHARS = 200
# Objective rút gọn của việc giao cho agent con và dòng code đầu của lần chạy sandbox.
OBJECTIVE_PREVIEW_CHARS = 200
CODE_LINE_PREVIEW_CHARS = 160
ELLIPSIS = "…"

StepOutcome = Literal["tool_call", "delegate", "ask", "effect", "final", "failed"]
# `waiting`: tool chưa chạy vì bước đang chờ người duyệt (corpus cần duyệt); `denied`: thiếu quyền (run chờ quyền)
# hoặc corpus đã bị từ chối trong run.
ToolStatus = Literal["running", "ok", "warning", "error", "denied", "waiting"]


class DeltaSink(Protocol):
    """Đích tạm của đoạn chữ (NOTIFY). Lỗi của sink không được làm hỏng lượt model."""

    def emit(self, text: str) -> None: ...

    def finish(self, *, final: bool) -> None: ...


def truncate(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + ELLIPSIS


class ReasoningCapture:
    """Tóm tắt suy nghĩ của MỘT lượt model: gom delta, chuyển tiếp ra `publish` (nếu có), giữ bản đầy đủ.

    `summary()` ưu tiên bản đầy đủ đọc từ response (`complete`); không có thì ghép các delta. Cắt theo `max_chars`.
    """

    def __init__(self, *, max_chars: int, publish: DeltaSink | None = None) -> None:
        if max_chars < 1:
            raise ValueError("max_chars phải >= 1")
        self._max_chars = max_chars
        self._publish = publish
        self._parts: list[str] = []
        self._final: str | None = None
        self._closed = False

    def emit(self, text: str) -> None:
        if not text or self._closed:
            return
        self._parts.append(text)
        if self._publish is None:
            return
        try:
            self._publish.emit(text)
        except Exception:  # chữ tạm không được làm hỏng lượt model
            logger.warning("không phát được delta tóm tắt suy nghĩ; bỏ phần tạm", exc_info=True)
            self._publish = None

    def complete(self, text: str) -> None:
        """Bản đầy đủ từ response cuối (nguồn chính thức của tóm tắt đã lưu)."""
        if text and text.strip():
            self._final = text

    def summary(self) -> str | None:
        text = self._final if self._final is not None else "".join(self._parts)
        text = text.strip()
        return truncate(text, self._max_chars) if text else None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._publish is None:
            return
        try:
            self._publish.finish(final=True)
        except Exception:
            logger.warning("không đóng được luồng tóm tắt suy nghĩ", exc_info=True)


_SINK: ContextVar[ReasoningCapture | None] = ContextVar("cai_reasoning_sink", default=None)


@contextmanager
def reasoning_sink(sink: ReasoningCapture | None) -> Iterator[None]:
    token = _SINK.set(sink)
    try:
        yield
    finally:
        _SINK.reset(token)


def current_reasoning_sink() -> ReasoningCapture | None:
    return _SINK.get()


class ActivityPort(Protocol):
    """Báo hoạt động của run khi xảy ra (Spec 025 §1). Mọi method phải idempotent theo khóa bước (lượt worker chạy
    lại một node sau crash ghi đè đúng bước đó, không nhân đôi)."""

    def open_reasoning(self, *, run_id: str, step_no: int) -> ReasoningCapture | None:
        """Capture tóm tắt suy nghĩ cho lượt model; None khi tắt (`CAI_REASONING_SUMMARY=off`)."""
        ...

    def step_started(self, *, run_id: str, agent_id: str, step_no: int, reasoning: bool) -> None: ...

    def step_finished(self, *, run_id: str, agent_id: str, step_no: int, outcome_kind: StepOutcome,
                      duration_ms: int, reasoning_summary: str | None) -> None: ...

    def tool_started(self, *, run_id: str, agent_id: str, step_no: int, tool_id: str, args_preview: str,
                     activity_label: str | None = None, call_index: int = 0) -> None:
        """`activity_label` (Spec 054 §3): câu ngắn "đang làm gì" của lời gọi (≤ 80 ký tự) — chỉ để hiển thị, không vào
        context/evidence; nay platform dựng từ tên tool + args, sau này model có thể tự viết. `call_index` (Spec 062
        D19): vị trí lời gọi trong lô song song của lượt (graph chỉ truyền khi > 0); mỗi lời gọi một dòng."""
        ...

    def tool_finished(self, *, run_id: str, agent_id: str, step_no: int, tool_id: str, status: ToolStatus,
                      quality_flag: str | None, business_status: str | None, result_chars: int | None,
                      duration_ms: int, call_index: int = 0, connection_needed: dict[str, Any] | None = None) -> None:
        """`connection_needed` (Spec 137): tài khoản connector cần kết nối (`ConnectionNeeded` dạng dict) khi lời gọi
        thất bại vì tài khoản; graph chỉ truyền khi có."""
        ...

    def sandbox_executed(self, *, run_id: str, agent_id: str, step_no: int, call_id: str, status: str) -> None: ...

    def delegation_dispatched(self, *, parent_run_id: str, agent_id: str, assignment_id: str, child_run_id: str,
                              target_agent_id: str, objective: str) -> None: ...

    def progress_noted(self, *, run_id: str, agent_id: str, step_no: int, text: str, source: str) -> None:
        """Spec 054 §3b: câu tiến độ của lượt `step_no` (`source`: `model` = chữ model viết, `platform` = câu dựng từ
        sự kiện) — message `progress` của hội thoại; idempotent theo (run, bước). Spec 055 §2: run con cũng có câu,
        là tin của việc đó gửi agent cha."""
        ...


def safely(call: Callable[[], Any], what: str) -> Any:
    """Gọi port hoạt động; lỗi chỉ log (dòng hoạt động là quan sát, không được chặn run)."""
    try:
        return call()
    except Exception:
        logger.warning("không ghi được dòng hoạt động (%s)", what, exc_info=True)
        return None


# --- Rút gọn dữ liệu cho dòng hoạt động ---


def step_outcome(outcome: dict[str, Any] | None) -> StepOutcome:
    """Loại outcome gọn của một lượt model (Spec 025 §1) từ outcome của harness."""
    if not outcome:
        return "failed"
    kind = outcome.get("outcome_kind")
    if kind in {"tool_request", "tool_call", "tool_batch"}:  # tool_batch: lời gọi song song (Spec 043)
        return "tool_call"
    if kind == "task_message":  # Spec 066 §3: nhắn vào việc đang chạy (mỗi tin một dòng vết như lời gọi tool)
        return "tool_call"
    if kind == "keep_waiting":  # Spec 066 §3: chờ tiếp các việc đã giao
        return "delegate"
    if kind in {"delegate", "open_debate"}:
        return "delegate"
    if kind == "human_request":
        return "effect" if outcome.get("wait_reason") == "approval" else "ask"
    if kind in {"step_approval", "plan_proposal"}:  # Spec 042: đề xuất kế hoạch = chờ người duyệt
        return "ask"
    if kind in {"ask_parent", "answer_child"}:  # Spec 055 §5: hỏi agent giao việc / trả lời agent nhận việc
        return "ask"
    if kind in {"final", "debate_assessment", "debate_summary"}:
        return "final"
    return "failed"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def tool_args_preview(outcome: dict[str, Any]) -> tuple[str, str]:
    """(tool_id, args rút gọn) của outcome gọi tool. Chỉ args model gửi, không có kết quả tool."""
    if outcome.get("outcome_kind") == "tool_call":
        return str(outcome.get("tool_id") or ""), truncate(_json(outcome.get("args") or {}), TOOL_ARGS_PREVIEW_CHARS)
    tool = str(outcome.get("tool") or "")
    if tool == "metrics_query":
        args: Any = outcome.get("metric_query") or {}
    elif tool == "sandbox_run":
        args = {"code_chars": len(str((outcome.get("sandbox_query") or {}).get("code") or ""))}
    elif tool in ("files_list", "files_read", "files_save", "artifact_render"):
        query = outcome.get("conversation_files_query") or {}
        args = {key: query[key] for key in ("name", "file_id", "offset", "artifact_key") if query.get(key)}
        if query.get("content") is not None:
            args["content_chars"] = len(str(query["content"]))
    elif tool == "calendar_find_free_slots":
        args = outcome.get("meeting_query") or {}
    elif tool == "skill_load":
        args = {key: value for key, value in (outcome.get("skill_query") or {}).items() if value is not None}
    elif tool == "memory":
        # F14 (sửa đổi 12/10/2026): lệnh + đường dẫn; nội dung ghi/thay chỉ còn số ký tự.
        query = outcome.get("memory_query") or {}
        args = {key: query[key] for key in ("command", "path", "old_path", "new_path", "view_range", "insert_line")
                if query.get(key) is not None}
        for key in ("file_text", "old_str", "new_str", "insert_text"):
            if query.get(key) is not None:
                args[f"{key}_chars"] = len(str(query[key]))
    elif tool == "notify":
        args = outcome.get("notify_query") or {}
    elif tool in ("browser", "computer"):
        # Spec 170, Spec 172 §7: member + đích; chữ gõ/giá trị điền chỉ còn số ký tự (không lộ ra dòng hoạt động).
        query = outcome.get("computer_query") or {}
        args = {"member": query.get("member")}
        for key, value in (query.get("args") or {}).items():
            args[f"{key}_chars" if key in ("text", "value", "prompt_text") else key] = (
                len(str(value)) if key in ("text", "value", "prompt_text") else value)
    elif tool == "routine_list":
        args = {}
    elif tool == "template_request_change":
        query = outcome.get("template_change_query") or {}
        args = {key: query[key] for key in ("operation", "target") if query.get(key)}
    elif outcome.get("platform_query") is not None:
        # Spec 065: tool ticket / template_read / trace_read — bỏ nội dung dài (mô tả, bình luận) khỏi dòng hoạt động.
        query = outcome.get("platform_query") or {}
        args = {key: value for key, value in query.items() if key not in ("description", "text")}
    else:
        query = outcome.get("knowledge_query") or {}
        args = {key: query[key] for key in ("query", "corpus_refs", "section_refs") if query.get(key)}
    return tool, truncate(_json(args), TOOL_ARGS_PREVIEW_CHARS)


_QUALITY = re.compile(r'"quality_flag"\s*:\s*"([^"]{1,64})"')
_STATUS = re.compile(r'"status"\s*:\s*"([^"]{1,64})"')


def tool_result_facts(result: dict[str, Any] | None) -> tuple[ToolStatus, str | None, str | None, int | None]:
    """(status, quality_flag, status nghiệp vụ, số ký tự kết quả) của kết quả tool, không giữ nội dung kết quả.

    `quality_flag`/`status` nghiệp vụ đọc từ đầu payload tool nếu có (ví dụ `meta` trong tóm tắt file của `fleet-db`);
    cờ khác `ok` hoặc status nghiệp vụ khác `OK` → `warning`. Kết quả metrics/knowledge dùng status của chính kết quả.
    """
    if not result:
        return "error", None, None, None
    raw_status = result.get("status")
    if raw_status == "denied":
        return "denied", None, None, None
    evidence = result.get("evidence") or []
    if "evidence" in result:
        chars = sum(len(item.get("excerpt") or "") for item in evidence)
        if not evidence:
            # Tool built-in (memory, skill_load, files_*) trả chữ trong `limitations`, không có evidence (F14).
            chars = sum(len(str(note)) for note in result.get("limitations") or [])
    else:
        chars = len(_json({key: value for key, value in result.items() if key != "limitations"}))
    if raw_status == "error":
        return "error", None, None, chars
    head = (evidence[0].get("excerpt") or "")[:2000] if evidence else ""
    quality = _QUALITY.search(head)
    business = _STATUS.search(head)
    quality_flag = quality.group(1) if quality else None
    business_status = business.group(1) if business else None
    if raw_status in {"no_data", "no_evidence"}:
        return "warning", quality_flag, business_status or str(raw_status), chars
    bad = (quality_flag is not None and quality_flag.lower() != "ok") or (
        business_status is not None and business_status.upper() != "OK")
    return ("warning" if bad else "ok"), quality_flag, business_status, chars


def first_code_line(code: str) -> str:
    """Dòng code đầu tiên có nội dung (bỏ dòng trống), rút gọn."""
    for line in code.splitlines():
        if line.strip():
            return truncate(line, CODE_LINE_PREVIEW_CHARS)
    return ""
