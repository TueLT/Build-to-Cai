"""Handle nguồn ngắn trong view gửi model (Spec 050).

Model chỉ thấy **handle theo hội thoại** (`S7`) thay cho `SourceRef` đủ 9 field, và một dòng chú giải mỗi nguồn (khóa
`sources`) — mỗi nguồn một lần trong transcript của run. Bản ghi đủ (`SourceRef`, `Evidence`) vẫn nằm trong state/DB cho
kiểm quyền, kiểm citation và audit: module này chỉ đổi **view** (như Spec 041).

- **Khóa** của một nguồn là `(source_id, source_version)` (`source_key`): version mới ⇒ handle mới.
- **Gán**: `SourceHandleModel` (lớp context trong harness, sau kiểm quyền) gom mọi nguồn trong context của lượt và gán
  theo lô một lần trước lượt model (`HandleStore.assign`, bảng `conversation_source_handles`, một dãy `S` cho cả hội
  thoại: run gốc, run con, request sau dùng chung). Kết quả vào `ModelContext.source_handles`. Không có store (test,
  probe) hoặc run không thuộc hội thoại: transcript của run tự đánh số tiếp (giữ trong state nên không đổi số giữa lượt).
- **View** (`SourceView.render`): `source_ref` → `source: "S7"`; danh sách `SourceRef` → `["S7", …]`; `source_id` (file đính
  kèm, citation tranh luận) → `source`; chuỗi `source_id` trong `source_refs`/`citations` → handle khi biết. Bỏ
  `evidence_id`, `retrieved_at` (evidence), `query_id`, `index_generation` (truy xuất), `args` (kết quả tool — đã ở chú
  giải). Corpus nạp sẵn (`corpus_view`): `{corpus, sections: [{passage_locator, excerpt}]}`, không nguồn theo section.
- **Chú giải** (`legend`): `S12: export_x(time_to=…, view=…)` cho nguồn tool (tool_id + args có cấu trúc trong state,
  khóa theo alphabet, giá trị scalar viết nguyên, giá trị lồng → `…`, mỗi giá trị ≤ 40 ký tự); nguồn khác
  `S7: <citation_ref> (<provider>)`, file: tên file. Nhãn ≤ 120 ký tự, cắt cuối bằng `…`. Tất định.
- **Output** (`resolve_outcome`): handle trong `source_refs` → `source_id` trước kiểm citation; handle lạ giữ nguyên (bị
  luật evidence chặn). Cụm citation trong ngoặc chỉ gồm handle của map (`[S7]`, `(S7; S9)`) bị bỏ khỏi mọi field văn bản
  và ghi cờ `handle_in_text`; token trần (`S7`) giữ nguyên, chỉ ghi cờ.
"""

import json
import logging
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Protocol

from harness.runtime.types import SANDBOX_TOOL_ID, ModelContext

logger = logging.getLogger("cai.source_handles")

HANDLE_PREFIX = "S"
LABEL_MAX_CHARS = 120
ARG_VALUE_MAX_CHARS = 40
ELLIPSIS = "…"
_SOURCE_SIGNATURE = frozenset({"source_id", "provider", "connection_ref", "access_ref"})
_HANDLE = re.compile(r"^S([1-9][0-9]{0,8})$")
# Field chỉ để kiểm/đối soát, không gửi model (giữ trong state).
_EVIDENCE_DROP = ("evidence_id", "retrieved_at")
_RETRIEVAL_DROP = ("query_id", "index_generation")
# Field danh sách chuỗi mang source_id (report, kết quả con, payload) → handle khi biết.
_ID_LISTS = frozenset({"source_refs", "citations"})


def source_key(source_id: str, source_version: str) -> str:
    return f"{source_id}@{source_version}"


def is_source_ref(value: Any) -> bool:
    return isinstance(value, Mapping) and _SOURCE_SIGNATURE <= value.keys()


def handle_number(handle: str) -> int | None:
    match = _HANDLE.match(handle) if isinstance(handle, str) else None
    return int(match.group(1)) if match else None


def collect_refs(value: Any, out: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """`SourceRef` (dict) trong JSON, theo thứ tự xuất hiện, không trùng khóa."""
    out = {} if out is None else out
    if isinstance(value, Mapping):
        if is_source_ref(value):
            key = source_key(str(value["source_id"]), str(value.get("source_version", "")))
            out.setdefault(key, dict(value))
            return out
        for child in value.values():
            collect_refs(child, out)
    elif isinstance(value, list):
        for child in value:
            collect_refs(child, out)
    return out


# Thứ tự gom nguồn của context (= thứ tự xuất hiện trong view: phần ổn định, kết quả, kết quả con, lượt).
_CONTEXT_ORDER = ("knowledge_results", "history", "attachments", "metrics_results", "tool_results", "child_results",
                  "proposal", "plan", "debate")


def context_sources(context: ModelContext) -> dict[str, dict[str, Any]]:
    """Mọi `SourceRef` của context lượt model (key → SourceRef JSON) theo thứ tự xuất hiện trong view."""
    dumped = context.model_dump(mode="json", include=set(_CONTEXT_ORDER))
    out: dict[str, dict[str, Any]] = {}
    knowledge = dumped.get("knowledge_results", [])
    stable = [item for item in knowledge if item.get("strategy") == "full_context"]
    collect_refs(stable, out)
    for key in ("history", "attachments"):
        collect_refs(dumped.get(key), out)
    collect_refs(dumped.get("metrics_results"), out)
    collect_refs([item for item in knowledge if item.get("strategy") != "full_context"], out)
    for key in ("tool_results", "child_results", "proposal", "plan", "debate"):
        collect_refs(dumped.get(key), out)
    return out


# --- Nhãn chú giải ---


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + ELLIPSIS


def _arg_value(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return ELLIPSIS
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return _cut(" ".join(text.split()), ARG_VALUE_MAX_CHARS)


def call_label(tool_id: str, args: Mapping[str, Any] | None) -> str:
    """`tool_id(k=v, …)`: khóa theo alphabet, giá trị scalar viết nguyên (≤ 40 ký tự), giá trị lồng → `…`; args không
    biết (nguồn chỉ có trong history) → `tool_id(…)`. Toàn nhãn ≤ 120 ký tự."""
    if args is None:
        return _cut(f"{tool_id}({ELLIPSIS})", LABEL_MAX_CHARS)
    inner = ", ".join(f"{key}={_arg_value(args[key])}" for key in sorted(args))
    return _cut(f"{tool_id}({inner})", LABEL_MAX_CHARS)


def source_label(ref: Mapping[str, Any], *, tool: tuple[str, Mapping[str, Any] | None] | None = None,
                 name: str | None = None) -> str:
    """Nhãn tất định của một nguồn (không gồm handle). `tool`: (tool_id, args) của lời gọi đã trả nguồn này (nguồn
    `mcp`/`sandbox`); `name`: tên file (nguồn `file`)."""
    provider = str(ref.get("provider", ""))
    if provider in ("mcp", "sandbox"):
        if tool is not None:
            return call_label(tool[0], tool[1])
        source_id = str(ref.get("source_id", ""))
        tool_id = SANDBOX_TOOL_ID if provider == "sandbox" else (source_id.split(":")[1] if source_id.count(":") >= 2
                                                                 else source_id)
        return call_label(tool_id, None)
    if provider == "memory":  # F16: nhãn là path trong kho memory (bỏ tiền tố `memory:` và `@revision`)
        return _cut(str(ref.get("source_id", "")).removeprefix("memory:"), LABEL_MAX_CHARS)
    if provider == "file" and name:
        return _cut(" ".join(name.split()), LABEL_MAX_CHARS)
    if provider == "computer":  # Spec 170: "tiêu đề trang — URL" của trang lúc agent đọc
        locator = ref.get("locator")
        url = locator if isinstance(locator, str) else ""
        title = " ".join(str(ref.get("citation_ref") or "").split())
        return _cut(" — ".join(part for part in (title, url) if part) or str(ref.get("source_id", "")), LABEL_MAX_CHARS)
    suffix = f" ({provider})"
    return _cut(str(ref.get("citation_ref") or ref.get("source_id", "")), LABEL_MAX_CHARS - len(suffix)) + suffix


def legend_line(handle: str, label: str) -> str:
    return f"{handle}: {label}"


@dataclass(frozen=True)
class LabelInfo:
    """Dữ liệu để dựng nhãn từ context: lời gọi tool đã trả mỗi nguồn (theo source_id) và tên file đính kèm."""

    calls: Mapping[str, tuple[str, Mapping[str, Any] | None]] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def from_context(cls, context: ModelContext) -> "LabelInfo":
        calls: dict[str, tuple[str, Mapping[str, Any] | None]] = {}
        results = [*context.tool_results, *(item for child in context.child_results.values()
                                            for item in child.tool_results)]
        for result in results:
            for item in result.evidence:
                if item.source_ref.provider in ("mcp", "sandbox"):
                    calls.setdefault(item.source_ref.source_id, (result.tool_id, result.args))
        # Spec 052 B3: file của con mang lời gọi đã sinh ra file (nguồn chưa cite không còn evidence trong view).
        for child in context.child_results.values():
            for file in child.files:
                if file.tool_id and file.args is not None:
                    calls.setdefault(file.source_id, (file.tool_id, file.args))
        return cls(calls=calls, names={item.source_id: item.name for item in context.attachments})

    def label(self, ref: Mapping[str, Any]) -> str:
        source_id = str(ref.get("source_id", ""))
        return source_label(ref, tool=self.calls.get(source_id), name=self.names.get(source_id))


# --- Bản đồ handle ---


class HandleMap:
    """`source_key` → handle, và các chiều tra ngược. Handle gán theo `handle_no` tăng dần, không đánh số lại."""

    def __init__(self, handles: Mapping[str, str] | None = None, refs: Mapping[str, Mapping[str, Any]] | None = None):
        self.by_key: dict[str, str] = {}
        self.ids: dict[str, str] = {}  # handle → source_id
        self.versions: dict[str, str] = {}  # handle → source_version
        self._latest: dict[str, str] = {}  # source_id → handle mới nhất
        for key, handle in (handles or {}).items():
            source_id, _, version = key.rpartition("@")
            self._add(key, handle, source_id, version)
        # key → SourceRef JSON (để dựng nhãn chú giải).
        self.refs: dict[str, dict[str, Any]] = {key: dict(value) for key, value in (refs or {}).items()}

    def _add(self, key: str, handle: str, source_id: str, version: str) -> None:
        self.by_key[key] = handle
        self.ids[handle] = source_id
        self.versions[handle] = version
        current = self._latest.get(source_id)
        if current is None or (handle_number(handle) or 0) > (handle_number(current) or 0):
            self._latest[source_id] = handle

    @property
    def next_number(self) -> int:
        return max((handle_number(item) or 0 for item in self.ids), default=0) + 1

    def ensure(self, refs: Mapping[str, Mapping[str, Any]]) -> None:
        """Đánh số tiếp (dãy local của transcript) cho nguồn chưa có handle, theo thứ tự xuất hiện."""
        number = self.next_number
        for key, ref in refs.items():
            self.refs.setdefault(key, dict(ref))
            if key in self.by_key:
                continue
            self._add(key, f"{HANDLE_PREFIX}{number}", str(ref["source_id"]), str(ref.get("source_version", "")))
            number += 1

    def handle_for_ref(self, ref: Mapping[str, Any]) -> str | None:
        return self.by_key.get(source_key(str(ref["source_id"]), str(ref.get("source_version", ""))))

    def handle_for_id(self, source_id: str) -> str | None:
        """Handle của source_id (chuỗi, không version): handle mới nhất của id đó."""
        return self._latest.get(source_id)

    def to_source_ids(self) -> dict[str, str]:
        return dict(self.ids)

    def dump(self) -> dict[str, list[str]]:
        """Dạng lưu trong transcript (state): handle → [source_id, source_version]."""
        return {handle: [self.ids[handle], self.versions[handle]] for handle in sorted(
            self.ids, key=lambda item: handle_number(item) or 0)}

    @classmethod
    def load(cls, stored: Mapping[str, Sequence[str]] | None) -> "HandleMap":
        handles = {}
        for handle, pair in (stored or {}).items():
            if handle_number(handle) is not None and isinstance(pair, (list, tuple)) and len(pair) == 2:
                handles[source_key(str(pair[0]), str(pair[1]))] = handle
        return cls(handles)

    def merged(self, authoritative: Mapping[str, str] | None) -> "HandleMap":
        """Map của store (hội thoại) thắng; số local trùng số/khóa của store bị bỏ."""
        if not authoritative:
            return self
        taken = set(authoritative.values())
        local = {key: handle for key, handle in self.by_key.items()
                 if key not in authoritative and handle not in taken}
        merged = HandleMap({**local, **authoritative})
        merged.refs = dict(self.refs)
        return merged


def sort_handles(handles: Iterable[str]) -> list[str]:
    return sorted(set(handles), key=lambda item: handle_number(item) or 0)


# --- View ---


def _drop(value: dict[str, Any], keys: Iterable[str]) -> None:
    for key in keys:
        value.pop(key, None)


class SourceView:
    """Render JSON của context thành view dùng handle; ghi handle đã dùng vào `used` (theo thứ tự)."""

    def __init__(self, handles: HandleMap, info: LabelInfo) -> None:
        self.handles = handles
        self.info = info

    @classmethod
    def for_context(cls, context: ModelContext, stored: Mapping[str, Sequence[str]] | None = None) -> "SourceView":
        """Map hiệu lực của lượt: map của store (`context.source_handles`) + dãy local đã lưu trong transcript; nguồn
        còn thiếu được đánh số tiếp (local)."""
        handles = HandleMap.load(stored).merged(context.source_handles)
        handles.ensure(context_sources(context))
        return cls(handles, LabelInfo.from_context(context))

    def _handle(self, ref: Mapping[str, Any]) -> str:
        return self.handles.handle_for_ref(ref) or str(ref.get("source_id", ""))

    def render(self, value: Any, used: list[str] | None = None) -> Any:
        used = [] if used is None else used

        def note(handle: str | None) -> None:
            if handle is not None and handle_number(handle) is not None:
                used.append(handle)

        def walk(item: Any) -> Any:
            if isinstance(item, list):
                return [walk(child) for child in item]
            if not isinstance(item, Mapping):
                return item
            if is_source_ref(item):
                handle = self._handle(item)
                note(handle)
                return handle
            out: dict[str, Any] = {}
            evidence = "source_ref" in item and "excerpt" in item
            retrieval = "query_id" in item and "evidence" in item
            tool_result = "tool_id" in item and "call_id" in item and "status" in item
            for key, child in item.items():
                if evidence and key in _EVIDENCE_DROP or retrieval and key in _RETRIEVAL_DROP:
                    continue
                if tool_result and (key in ("args", "connection_needed") or key == "reused_from_call" and child is None):
                    continue
                if key == "source_ref" and is_source_ref(child):
                    handle = self._handle(child)
                    note(handle)
                    out["source"] = handle
                elif key == "source_id" and isinstance(child, str):
                    handle = self.handles.handle_for_id(child)
                    note(handle)
                    out["source"] = handle or child
                elif key in _ID_LISTS and isinstance(child, list):
                    mapped = []
                    for ref in child:
                        if isinstance(ref, str):
                            handle = self.handles.handle_for_id(ref)
                            note(handle)
                            mapped.append(handle or ref)
                        else:
                            mapped.append(walk(ref))
                    out[key] = mapped
                else:
                    out[key] = walk(child)
            return out

        return walk(value)

    def corpus_view(self, item: Mapping[str, Any], used: list[str]) -> dict[str, Any]:
        """Corpus nạp sẵn (`full_context`): khối không mang handle (byte giống nhau giữa các hội thoại); nguồn của corpus
        đi vào `used` để chú giải nằm ở `sources`, sau khối corpus."""
        for key in collect_refs(item.get("evidence", [])):
            handle = self.handles.by_key.get(key)
            if handle is not None:
                used.append(handle)
        corpus = ", ".join(item.get("corpus_refs") or [])
        view: dict[str, Any] = {"corpus": corpus, "sections": [
            {"passage_locator": evidence.get("passage_locator"), "excerpt": evidence.get("excerpt")}
            for evidence in item.get("evidence", [])]}
        if item.get("status") != "ok":
            view["status"] = item.get("status")
            view["limitations"] = list(item.get("limitations") or [])
        return view

    def preloaded_view(self, item: Mapping[str, Any], used: list[str]) -> dict[str, Any]:
        """Tài liệu nạp sẵn đầu run: corpus `full_context` (`corpus_view`) hoặc thẻ mục lục `outline` (Spec 053). Thẻ không
        mang handle (byte giống nhau giữa các hội thoại); nguồn của thẻ đi vào `used` để chú giải ở `sources`."""
        if item.get("strategy") == "full_context":
            return self.corpus_view(item, used)
        rendered = self.render(item, used)
        rendered.pop("source", None)
        return rendered

    def legend(self, handles: Iterable[str]) -> list[str]:
        lines = []
        for handle in sort_handles(handles):
            key = source_key(self.handles.ids.get(handle, ""), self.handles.versions.get(handle, ""))
            ref = self.handles.refs.get(key) or {"source_id": self.handles.ids.get(handle, ""), "provider": ""}
            lines.append(legend_line(handle, self.info.label(ref)))
        return lines

    def text(self, value: str | None) -> str | None:
        """Chuỗi do platform viết (feedback lượt sửa) nhắc source_id → handle tương ứng."""
        if not value:
            return value
        for source_id in sorted(set(self.handles.ids.values()), key=len, reverse=True):
            handle = self.handles.handle_for_id(source_id)
            if handle is None or source_id not in value:
                continue
            value = re.sub(rf"(?<![\w:/.@-]){re.escape(source_id)}(?![\w:/.@-])", handle, value)
        return value


# --- Chỉ dẫn cho model (chung hai protocol) ---

CITATION_RULE = (
    " Nguồn trong input mang handle ngắn (S1, S2, …): `source` của evidence/file, danh sách `source_refs`, "
    "`uncited_sources`; `sources` là chú giải, mỗi nguồn một dòng `S7: <tool(args) hoặc tên nguồn>` xuất hiện một lần. "
    "Cite bằng handle, viết nguyên văn (ví dụ \"S7\"), CHỈ trong field source_refs của claim/report/payload; KHÔNG BAO "
    "GIỜ viết handle (kể cả dạng [S7] hay (S7)) trong summary, statement, câu hỏi, limitation, objective hay nội dung đề "
    "xuất — người đọc không thấy handle. Chỉ cite handle có trong input của phần việc này."
)

# R-04 (Project Lead 04/10/2026): nguồn của câu trả lời trước trong history cite được (platform đã kiểm quyền khi dựng).
HISTORY_CITATION_RULE = (
    " Số liệu bạn dùng lại từ câu trả lời trước trong history thì cite handle nguồn đi kèm câu trả lời đó; câu hỏi cần "
    "dữ liệu mới hoặc khác mốc thời gian/phạm vi thì vẫn gọi tool lấy lại."
)


# Spec 052 B3: hướng dẫn mềm cho report của phần việc (nhất là khi agent được giao việc) — không cắt cứng.
REPORT_GUIDE = (
    " Report kết quả cuối cô đọng, thường khoảng 1.000–2.000 token: kết luận, số liệu kèm công thức và nguồn, mốc dữ "
    "liệu, hạn chế; chi tiết thăm dò ở lại phần việc (file, kết quả tool) — không chép lại dữ liệu thô vào report."
)

# Review UX 04/10/2026 (#1): chữ người dùng đọc không lộ thuật ngữ máy — quy tắc chung của platform (không theo use case);
# nhãn của mã trạng thái thuộc từ điển dữ liệu / Template, không nằm ở core.
PLAIN_LANGUAGE_RULE = (
    " Chữ người dùng đọc (summary của final_answer, câu hỏi cho requester, câu tiến độ) viết bằng ngôn ngữ thường của "
    "người dùng: mã trạng thái/danh mục ghi bằng tên dễ hiểu (theo nhãn của từ điển dữ liệu hoặc quy ước của Template "
    "nếu có), không ghi mã thô, tên field/cột nội bộ, cờ chất lượng dữ liệu hay dạng `field = giá trị`; thời điểm ghi dạng "
    "\"06:10 ngày 29/09/2026\" thay vì dạng ISO (2026-09-29T06:10:00+07:00). Ghi chú về chất lượng hoặc mốc dữ liệu chỉ "
    "viết khi nó làm đổi kết luận, một câu ngắn (nguồn đã hiện riêng). report và trao đổi giữa agent (objective, kết quả "
    "cho agent giao việc) vẫn giữ field, mã và mốc chính xác khi cần."
)


# --- Output: handle → source_id, bỏ cụm handle khỏi văn bản ---

_BRACKET = re.compile(r"[ \t]*(\[|\()\s*(S\d+(?:\s*[,;]\s*S\d+)*)\s*(\]|\))")
_BARE = re.compile(r"(?<![\w-])S\d+(?![\w-])")
# Field định danh/tham số (không phải văn bản cho người đọc): không bỏ cụm handle.
_NOT_TEXT = frozenset({
    "outcome_kind", "tool", "tool_id", "args", "metric_query", "knowledge_query", "file_query", "action",
    "recipient_ref", "wait_reason", "claim_type", "metric_id", "formula_ref", "delegation_key", "target_agent_id",
    "allowed_scope_ref", "plan_step_id", "step_id", "agent_ref", "participant_id", "code", "category", "input_refs",
    "call_refs", "source_refs",
})


@dataclass
class HandleFlags:
    """Số cụm citation trong ngoặc đã bỏ và số token handle trần còn trong văn bản của một output."""

    removed: int = 0
    bare: int = 0

    def __bool__(self) -> bool:
        return bool(self.removed or self.bare)


_FLAGS: ContextVar[list[HandleFlags] | None] = ContextVar("cai_handle_flags", default=None)


@contextmanager
def handle_flag_capture() -> Iterator[list[HandleFlags]]:
    """Gom cờ `handle_in_text` của lượt model (port ghi, lớp `SourceHandleModel` đưa vào trace)."""
    holder: list[HandleFlags] = []
    token = _FLAGS.set(holder)
    try:
        yield holder
    finally:
        _FLAGS.reset(token)


def strip_handles(text: str, known: Mapping[str, str], flags: HandleFlags) -> str:
    def bracket(match: re.Match[str]) -> str:
        opening, inner, closing = match.group(1), match.group(2), match.group(3)
        handles = [item.strip() for item in re.split(r"[,;]", inner)]
        if (opening == "[") != (closing == "]") or not all(item in known for item in handles):
            return match.group(0)
        flags.removed += 1
        return ""

    stripped = _BRACKET.sub(bracket, text)
    flags.bare += sum(1 for item in _BARE.findall(stripped) if item in known)
    return stripped


def resolve_outcome(outcome: Any, known: Mapping[str, str]) -> tuple[Any, HandleFlags]:
    """Outcome (dict) của model → handle trong `source_refs` đổi thành source_id; cụm handle trong ngoặc bị bỏ khỏi văn
    bản. `known`: handle → source_id của lượt. Handle lạ giữ nguyên (luật evidence chặn như source_id không có)."""
    flags = HandleFlags()
    if not known:
        return outcome, flags

    def walk(value: Any, key: str | None) -> Any:
        if key == "source_refs" and isinstance(value, list):
            return list(dict.fromkeys(known.get(item, item) if isinstance(item, str) else walk(item, None)
                                      for item in value))
        if key in _NOT_TEXT:
            return value  # định danh/tham số tool (cả cây con): giữ nguyên
        if isinstance(value, dict):
            return {name: walk(child, name) for name, child in value.items()}
        if isinstance(value, list):
            return [walk(item, key) for item in value]
        if isinstance(value, str):
            return strip_handles(value, known, flags)
        return value

    resolved = walk(outcome, None)
    if flags:
        holder = _FLAGS.get()
        if holder is not None:
            holder.append(flags)
    return resolved, flags


# --- Lớp context: gán handle theo lô trước mỗi lượt model ---


class HandleStore(Protocol):
    """Gán handle theo hội thoại của run (một transaction mỗi lượt). None = run không thuộc hội thoại nào."""

    def assign(self, run_id: str, sources: Mapping[str, Mapping[str, Any]]) -> dict[str, str] | None: ...


class SourceHandleModel:
    """Gán handle cho mọi nguồn của context (theo thứ tự xuất hiện) trước lượt model rồi gọi port. Đặt ngay quanh
    port (context đã đủ: kết quả, file đính kèm, kết quả con) và bên trong `AuthorizedContextModel` (nguồn đã kiểm).
    Lỗi gán (DB) không chặn lượt: port tự đánh số local trong transcript. Cờ `handle_in_text` của output đi vào trace
    (`trace(name, inputs, outputs)`) và log."""

    def __init__(self, model: Any, store: HandleStore | None,
                 trace: Callable[[str, Mapping[str, Any], Mapping[str, Any]], None] | None = None) -> None:
        self.model = model
        self._store = store
        self._trace = trace

    def decide(self, context: ModelContext):
        if self._store is not None:
            try:
                assigned = self._store.assign(context.run_id, context_sources(context))
            except Exception:  # noqa: BLE001 — gán handle là tối ưu view, không được chặn run
                logger.warning("run %s: không gán được handle nguồn; dùng dãy local của transcript", context.run_id,
                               exc_info=True)
                assigned = None
            if assigned is not None:
                context = context.model_copy(update={"source_handles": assigned})
        with handle_flag_capture() as captured:
            outcome = self.model.decide(context)
        removed = sum(item.removed for item in captured)
        bare = sum(item.bare for item in captured)
        if removed or bare:
            logger.info("run %s agent %s: handle_in_text removed=%s bare=%s", context.run_id, context.agent_id,
                        removed, bare)
            if self._trace is not None:
                try:
                    self._trace("source_handles.handle_in_text", {"run_id": context.run_id},
                                {"handle_in_text": removed + bare, "removed": removed, "bare": bare})
                except Exception:  # noqa: BLE001 — tracing không làm hỏng run
                    pass
        return outcome


# --- Trần history (Spec 050 §8) ---


def history_message_cost(text: str, refs: Sequence[Mapping[str, Any]], handles: dict[str, str],
                         introduced: set[str]) -> int:
    """Ký tự gửi model của một message history: text + danh sách handle + dòng chú giải lần đầu do message đưa vào.
    `handles`: key → handle đã gán trong hội thoại; nguồn chưa có handle được ước theo số kế tiếp (ghi thêm vào
    `handles`). `introduced`: key đã tính chú giải (đổi tại chỗ)."""
    cost = len(text)
    for ref in refs:
        key = source_key(str(ref.get("source_id", "")), str(ref.get("source_version", "")))
        handle = handles.get(key)
        if handle is None:
            number = max((handle_number(item) or 0 for item in handles.values()), default=0) + 1
            handle = handles[key] = f"{HANDLE_PREFIX}{number}"
        cost += len(handle) + 4  # `"S7", `
        if key not in introduced:
            introduced.add(key)
            cost += len(legend_line(handle, source_label(ref))) + 4
    return cost
