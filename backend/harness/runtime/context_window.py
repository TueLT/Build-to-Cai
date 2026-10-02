"""Context gọn cho lượt model (Spec 041): kết quả con cô đọng và lược kết quả tool cũ đã dùng.

Chỉ đổi **view** gửi model (`ModelContext`); state của run (checkpoint) giữ nguyên evidence thô, nên kiểm citation,
luật evidence, quyền nguồn và kết quả trả run cha vẫn dựa trên đủ dữ liệu như trước.

- Kết quả con (`condense_child`): run cha thấy summary, report của con (claim, số liệu, công thức, nguồn, hạn chế),
  citations, partial/failure và evidence của **nguồn con đã cite** (trích tối đa `child_evidence_chars` ký tự). Evidence
  thô khác (kết quả tool chưa cite, corpus full_context mà con nạp đầu run) ở lại run con.
- Kết quả tool của chính run (`clear_consumed`): khi tổng kết quả còn nguyên vượt `clear_trigger_chars`, lược một đợt
  mọi kết quả cũ đã được model xem, giữ `keep_tool_results` kết quả gần nhất và kết quả mới từ lượt trước: `excerpt`
  thay bằng một dòng tóm tắt (tool, args, kích thước, bước) — `source_ref`/`source_id` giữ nguyên nên vẫn cite được.
  Corpus `full_context`, thẻ mục lục `outline` (Spec 053), metrics, file đính kèm và kết quả lỗi không bị lược (nhỏ hoặc
  là tài liệu nền); section đọc từ corpus `outline` là kết quả tool thường, lược được. Lược theo đợt
  để không phá prompt cache mỗi lượt (Spec 041 §2).
- Kết quả con (`condense_child`, Spec 050 §7): nguồn chưa cite của nhánh con chỉ còn danh sách `uncited_sources` (model
  thấy handle `S…`), không stub, không nội dung.

Không có logic riêng của tool/kịch bản nào: quy tắc như nhau cho mọi tool.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from harness.runtime.messages import platform_message
from harness.runtime.types import (
    ATTACHMENT_TOOL_ID, ChildResult, Evidence, KnowledgeResult, ModelContext, ToolCallResult, preloaded_knowledge,
)

# Field kết quả của chính run có thể bị lược, theo thứ tự xếp khi cùng thứ tự gọi.
CLEARABLE_FIELDS = ("tool_results", "knowledge_results")
ARGS_PREVIEW_CHARS = 160

DEFAULT_KEEP_TOOL_RESULTS = 3
DEFAULT_CHILD_EVIDENCE_CHARS = 800
DEFAULT_CLEAR_TRIGGER_CHARS = 40_000


@dataclass(frozen=True)
class ContextPolicy:
    """`keep_tool_results` (≥ 1): số kết quả tool gần nhất luôn giữ nguyên. `clear_trigger_chars` (≥ 0): chỉ lược khi
    tổng ký tự kết quả tool còn nguyên vượt ngưỡng này (0 = lược ở mọi lượt). `child_evidence_chars` (≥ 0): trần ký tự
    trích mỗi evidence của nguồn con đã cite; 0 = chỉ giữ nguồn (source_ref), không trích nội dung."""

    keep_tool_results: int = DEFAULT_KEEP_TOOL_RESULTS
    child_evidence_chars: int = DEFAULT_CHILD_EVIDENCE_CHARS
    clear_trigger_chars: int = DEFAULT_CLEAR_TRIGGER_CHARS

    def __post_init__(self) -> None:
        if self.keep_tool_results < 1:
            raise ValueError("keep_tool_results phải ≥ 1")
        if self.child_evidence_chars < 0 or self.clear_trigger_chars < 0:
            raise ValueError("child_evidence_chars/clear_trigger_chars phải ≥ 0")


# --- Kết quả con ---


def _bounded(item: Evidence, max_chars: int) -> Evidence:
    text = item.excerpt
    if max_chars == 0:
        excerpt = platform_message("context.child_excerpt_omitted")
    elif len(text) > max_chars:
        excerpt = text[:max_chars] + platform_message("context.child_excerpt_cut", chars=str(len(text) - max_chars))
    else:
        return item
    return item.model_copy(update={"excerpt": excerpt})


def condense_child(result: ChildResult, max_chars: int) -> ChildResult:
    """View cô đọng của một kết quả con.

    - Nguồn con đã cite: evidence giữ, `excerpt` cắt theo `max_chars` (0 = không trích).
    - Nguồn khác của nhánh con (kết quả tool, truy xuất) — Spec 050 §7: chỉ còn trong `uncited_sources` (SourceRef; view
      gửi model là danh sách handle) — cha vẫn biết nguồn nào tồn tại (và nguồn đó vẫn qua kiểm quyền trước lượt model)
      nhưng không nhận stub hay nội dung thô. Kết quả tool không còn evidence nào được cite thì bỏ khỏi view.
    - Corpus full_context con nạp đầu run: bỏ, trừ đoạn con đã cite (tài liệu nền; cha có corpus của mình). Thẻ mục lục
      outline của con: bỏ (không có nội dung; section con đã đọc đi theo kết quả tool thường).
    - Metrics: giữ nguyên (đã là con số gọn: giá trị, đơn vị, công thức, nguồn).
    """
    cited = set(result.citations)
    omitted = platform_message("context.child_excerpt_omitted")
    uncited: dict[tuple[str, str], Any] = {}

    def view(items) -> list[Evidence]:
        out = []
        for item in items:
            if item.source_ref.source_id in cited:
                out.append(_bounded(item, max_chars))
            else:
                uncited.setdefault((item.source_ref.source_id, item.source_ref.source_version), item.source_ref)
        return out

    tools = []
    for r in result.tool_results:
        kept = view(r.evidence)
        if kept or not r.evidence:  # kết quả lỗi/không nội dung: giữ (đã nhỏ, mang mã lỗi)
            tools.append(r.model_copy(update={"evidence": kept}))
    knowledge = []
    for r in result.knowledge_results:
        if r.strategy == "outline" and r.preloaded:
            continue
        if r.strategy != "full_context":
            kept = view(r.evidence)
            if kept or not r.evidence:
                knowledge.append(r.model_copy(update={"evidence": kept}))
            continue
        # Corpus nạp sẵn (tài liệu quy định, không phải số liệu): mọi section cùng một source_id; con cite corpus thì
        # cha chỉ cần nguồn (một evidence mỗi source_id, không trích) — nguyên văn ở run con và ở corpus của cha nếu có.
        seen: set[str] = set()
        evidence = []
        for item in r.evidence:
            source_id = item.source_ref.source_id
            if source_id in cited and source_id not in seen:
                seen.add(source_id)
                evidence.append(item.model_copy(update={"excerpt": omitted}))
        if evidence:
            knowledge.append(r.model_copy(update={"evidence": evidence}))
    return result.model_copy(update={"tool_results": tools, "knowledge_results": knowledge,
                                     "uncited_sources": list(uncited.values())})


def scoped_report(report: Mapping[str, Any] | None, allowed: Sequence[str]) -> dict[str, Any] | None:
    """Report của con gửi cha: chỉ giữ source_ref nằm trong `allowed` (citation đã lọc về nguồn thật của cây con).

    Run con không bị kiểm report như run gốc, nên report có thể trỏ nguồn không tồn tại; nguồn đó không được vào context
    run cha (sẽ bị kiểm quyền như nguồn thật). Nội dung claim giữ nguyên."""
    if not report:
        return None
    keep = set(allowed)

    def refs(items):
        return [item for item in items or [] if item in keep]

    return {**report,
            "observations": [{**item, "source_refs": refs(item.get("source_refs"))}
                             for item in report.get("observations", [])],
            "hypotheses": [{**item, "source_refs": refs(item.get("source_refs"))}
                           for item in report.get("hypotheses", [])],
            "source_refs": refs(report.get("source_refs"))}


# --- Kết quả tool của chính run ---


def note_new_results(state: Mapping[str, Any], update: dict[str, Any], *, step: int,
                     args: str | None = None, tool: str | None = None) -> dict[str, Any]:
    """Ghi bước tạo ra các kết quả mới (so với state) vào `result_notes` của update: khóa `<field>:<index>` →
    {step, seq, args, tool}. Chỉ con số/args rút gọn (args đã có trong dòng hoạt động); không chép kết quả."""
    notes = dict(update.get("result_notes") or state.get("result_notes") or {})
    added = False
    for field in CLEARABLE_FIELDS:
        if field not in update:
            continue
        for index in range(len(state.get(field, []) or []), len(update[field])):
            key = f"{field}:{index}"
            if key in notes:
                continue
            note: dict[str, Any] = {"step": step, "seq": len(notes)}
            if args:
                note["args"] = args[:ARGS_PREVIEW_CHARS]
            if tool:
                note["tool"] = tool
            notes[key] = note
            added = True
    return {**update, "result_notes": notes} if added else update


def _clearable(field: str, result: Mapping[str, Any]) -> bool:
    if not result.get("evidence"):
        return False  # lỗi/không có nội dung: đã nhỏ
    if field == "tool_results":
        return result.get("tool_id") != ATTACHMENT_TOOL_ID and result.get("status") == "ok"
    return not preloaded_knowledge(result)  # corpus/mục lục nạp đầu run là tài liệu nền


def _stub(field: str, result: dict[str, Any], note: Mapping[str, Any] | None) -> dict[str, Any]:
    chars = sum(len(item.get("excerpt", "")) for item in result["evidence"])
    tool = result.get("tool_id") or (note or {}).get("tool") or "retrieve_evidence"
    args = (note or {}).get("args")
    step = (note or {}).get("step")
    text = platform_message("context.cleared_result", tool=tool, args=f" {args}" if args else "", chars=str(chars),
                            step=str(step) if step is not None else "?")
    return {**result, "evidence": [{**item, "excerpt": text} for item in result["evidence"]]}


def cleared_keys(state: Mapping[str, Any], keep: int, trigger_chars: int) -> set[tuple[str, int]]:
    """Kết quả bị lược ở lượt model sắp gọi — tất định từ state (không lưu thêm gì), nên mọi lượt tính lại ra cùng tập.

    Phát lại các lượt model 1..hiện tại: ở mỗi lượt, nếu tổng ký tự các kết quả còn nguyên (đã có trước lượt đó) vượt
    `trigger_chars` thì lược **một lần** mọi kết quả cũ, chỉ giữ `keep` kết quả gần nhất và kết quả mới từ sau lượt
    trước. Lược theo đợt (thay vì mỗi lượt một kết quả) để phần đầu context giữ nguyên lâu nhất cho prompt cache; run
    ngắn/kết quả nhỏ không bị lược. Đã lược thì giữ lược (prefix không đổi lại)."""
    notes: Mapping[str, Any] = state.get("result_notes") or {}
    current = state.get("model_steps", 0) + 1  # số thứ tự lượt model sắp gọi
    items: list[tuple[tuple[int, int, int], int, str, int]] = []  # (thứ tự, bước tạo ra, field, index)
    sizes: dict[tuple[str, int], int] = {}
    for rank, field in enumerate(CLEARABLE_FIELDS):
        for index, result in enumerate(state.get(field, []) or []):
            if not _clearable(field, result):
                continue
            note = notes.get(f"{field}:{index}")
            made = int(note.get("step", 0)) if note else 0
            items.append(((int(note.get("seq", 0)) if note else -1, rank, index), made, field, index))
            sizes[(field, index)] = sum(len(item.get("excerpt", "")) for item in result["evidence"])
    items.sort()
    cleared: set[tuple[str, int]] = set()
    for call in range(1, current + 1):
        visible = [(field, index, made) for _, made, field, index in items if made < call]
        full = [(field, index, made) for field, index, made in visible if (field, index) not in cleared]
        if sum(sizes[(field, index)] for field, index, _ in full) <= trigger_chars:
            continue
        protected = {(field, index) for field, index, _ in visible[-keep:]}
        protected |= {(field, index) for field, index, made in visible if made >= call - 1}  # mới, chưa xem
        cleared |= {(field, index) for field, index, _ in full if (field, index) not in protected}
    return cleared


def clear_consumed(state: Mapping[str, Any], keep: int, trigger_chars: int = 0) -> dict[str, list[dict[str, Any]]]:
    """`tool_results`/`knowledge_results` của view: kết quả cũ đã dùng thành dòng tóm tắt (giữ source_ref)."""
    notes: Mapping[str, Any] = state.get("result_notes") or {}
    out = {field: [dict(item) for item in state.get(field, []) or []] for field in CLEARABLE_FIELDS}
    for field, index in cleared_keys(state, keep, trigger_chars):
        out[field][index] = _stub(field, out[field][index], notes.get(f"{field}:{index}"))
    return out


def view_state(state: Mapping[str, Any], policy: ContextPolicy | None, phase: str) -> Mapping[str, Any]:
    """State dùng để dựng context lượt model: kết quả cũ đã dùng thành dòng tóm tắt. None/`finalize` = nguyên state
    (lượt cuối không gọi lại tool được nên thấy đủ kết quả của chính run)."""
    if policy is None or phase == "finalize":
        return state
    return {**state, **clear_consumed(state, policy.keep_tool_results, policy.clear_trigger_chars)}


def condense_children(context: ModelContext, policy: ContextPolicy | None) -> ModelContext:
    """Kết quả con cô đọng trong context (None = giữ nguyên)."""
    if policy is None or not context.child_results:
        return context
    return context.model_copy(update={"child_results": {
        key: condense_child(value, policy.child_evidence_chars) for key, value in context.child_results.items()}})


def restore_own_results(context: ModelContext, state: Mapping[str, Any]) -> ModelContext:
    """Lượt cuối không tool (Spec 036): model không gọi lại tool được nên thấy lại đủ kết quả của chính run."""
    return context.model_copy(update={
        "tool_results": [ToolCallResult.model_validate(item) for item in state.get("tool_results", []) or []],
        "knowledge_results": [KnowledgeResult.model_validate(item)
                              for item in state.get("knowledge_results", []) or []]})
