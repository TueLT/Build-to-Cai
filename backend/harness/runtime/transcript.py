"""Input model chỉ nối thêm (Spec 046, AB-06): lượt N+1 = nguyên văn input lượt N + output lượt N + phần mới.

OpenAI chỉ dùng lại phần đầu prompt đã từng là **toàn bộ** input của một request trước (đo 02/10, review
`agent-behavior-test-2026-10-01.md` §8). Dựng lại một context JSON mỗi lượt và chèn kết quả mới vào giữa làm mọi lượt chỉ
cache được system prompt. Module này giữ **transcript** của một run (một agent) trong state của graph (checkpoint) và
mỗi lượt chỉ nối thêm:

1. Phần ổn định trong run — dựng một lần ở lượt đầu, giữ nguyên từng byte — tách thành các message `user` theo thứ tự
   (Spec 046 §7, để prompt cache dùng lại được giữa các run): message context của agent (corpus nạp sẵn và thẻ mục lục
   outline, danh mục), mỗi tin history một message, rồi message của yêu cầu (objective, memory, file đính kèm). Message
   context và tin history cuối mang breakpoint tường minh (`bp`, `prompt_cache_breakpoint` lúc gửi): run sau của cùng
   hội thoại dùng lại instructions + context + history cũ. Phần ổn định đổi giữa run: danh sách chỉ dài thêm (history,
   file đính kèm) → nối phần thêm; đổi kiểu khác (danh bạ/quyền/khóa bị gỡ, history bị lược vì mất quyền nguồn) → dựng
   lại transcript (một lần mất cache), không giữ nội dung cũ.
2. Output của response trước: khi provider lưu response (mặc định `store`), mọi output item (reasoning, code interpreter,
   message, function_call) được nối bằng `item_reference` theo id — đúng khuyến nghị "trả lại reasoning item" của
   OpenAI mà không lưu nội dung model cục bộ; không tham chiếu được thì nối `function_call` (native) hoặc message
   `assistant` (decision) dựng từ output đã parse.
3. Kết quả: protocol native trả kết quả lời gọi tool thành `function_call_output` đúng `call_id`; lời gọi không có kết
   quả (lô bị dừng, tạm dừng có chỉ dẫn, output sai) nhận output `not_executed`. Kết quả khác (file đính kèm, chạy code,
   tool ghi đã duyệt, bước đã duyệt; mọi kết quả ở protocol decision) mỗi kết quả một message `user`.
4. Kết quả con mới, rồi message `user` của lượt (planning/proposal/plan/debate khi đổi, feedback, phase, budget) và
   message `developer` chỉ dẫn bước.

Lược kết quả cũ (Spec 041) vẫn theo đợt: item mang kết quả được đánh dấu `ref`; khi view của context đổi cách hiển thị
kết quả đó (đợt lược vừa kích hoạt, hoặc lượt cuối thấy lại đủ) thì chỉ item đó được viết lại tại chỗ — các lượt khác
giữ append-only. Message sau message đầu là phần bổ sung: field danh sách nối thêm, field khác là giá trị mới.

Transcript là dict JSON (không phụ thuộc class) để checkpoint đọc được; ảnh lưu dạng tham chiếu file (`file_id`), port
đổi thành data URL lúc gửi. Khóa `usage` (port ghi sau mỗi lời gọi, R-05): usage thật của lời gọi trước để bucket TPM ước
lượng lời gọi sau (`rate_limit.input_estimate`); transcript dựng lại thì bỏ.

Nguồn (Spec 050, v2): view dùng handle ngắn (`S7`, `harness.runtime.source_handles`) thay cho `SourceRef` đủ; chú giải
(`sources`) mỗi nguồn một dòng, một lần trong transcript: nguồn của phần ổn định ở khóa `sources` của message đầu (nối
thêm), nguồn mới giữa run đi cùng item kết quả đầu tiên chứa nó. `handles` (handle → [source_id, version]) là map hiệu
lực của run — port quy đổi handle model cite về source_id theo map này; `legend` là các handle đã có chú giải.
"""

import copy
import hashlib
import json
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from harness.runtime.source_handles import SourceView
from harness.runtime.types import ModelContext, preloaded_knowledge

# Spec 050: v2 = view dùng handle nguồn. Spec 046 §7: v3 = phần ổn định tách context / history / yêu cầu. Transcript
# phiên bản cũ được dựng lại một lần.
TRANSCRIPT_VERSION = 3
# Khóa của phần ổn định, theo thứ tự (Spec 041 §3, Spec 050 §5: không còn `run_id` — model không dùng, và nó làm
# prefix khác nhau giữa các run của cùng agent); field rỗng không gửi. `memory` là chỉ mục memory của agent và requester
# (F16) — đổi khi agent ghi memory nên đứng sau history; `unavailable_delegates` theo quyền của requester.
STABLE_KEYS = ("agent_id", "knowledge_results", "tools", "corpora", "delegates", "effects", "members", "debate_option",
               "sources", "history", "objective", "unavailable_delegates", "requester_timezone", "memory", "input_refs",
               "attachments", "conversation_files")
# Spec 046 §7: message context (trước history) và message của yêu cầu (sau history). `unavailable_delegates` đi cạnh
# objective: model thấy ngay việc cần agent nào requester chưa dùng được (browser pass 19/10); `requester_timezone` (Spec
# 140 §8c) cũng theo requester.
CONTEXT_KEYS = ("agent_id", "knowledge_results", "tools", "corpora", "delegates", "effects", "members", "debate_option")
REQUEST_KEYS = ("objective", "unavailable_delegates", "requester_timezone", "memory", "input_refs", "attachments",
                "conversation_files")
# Khóa ổn định dạng danh sách chỉ dài thêm trong run: phần thêm được nối, không dựng lại.
APPEND_KEYS = frozenset({"sources", "history", "attachments"})
# Khóa của lượt chỉ gửi khi đổi so với lần gửi trước.
CHANGED_KEYS = ("planning", "proposal", "plan", "debate")
_OMIT_EMPTY = frozenset({"members", "effects", "corpora", "tools", "delegates", "unavailable_delegates",
                         "requester_timezone", "debate_option", "attachments", "conversation_files", "memory",
                         "knowledge_results", "input_refs", "sources"})
# (field của ModelContext, khóa trong message) của kết quả mỗi item một kết quả.
RESULT_FIELDS = (("metrics_results", "metrics_results"), ("knowledge_results", "retrieved_knowledge"),
                 ("tool_results", "tool_results"))
HANDLED = {"status": "handled",
           "note": "Platform đã xử lý hành động này; kết quả (kết quả con, câu trả lời, quyết định duyệt) ở message sau."}
NOT_EXECUTED = {"status": "not_executed",
                "reason": "Lời gọi không chạy: platform dừng lô (chờ quyền hoặc duyệt bị từ chối, tạm dừng có chỉ dẫn "
                          "mới, lượt cuối) hoặc response trước không hợp lệ. Xem message tiếp theo; cần thì gọi lại."}

# Spec 170 §7: ảnh của kết quả tool máy tính (tham chiếu `cimg:<action_id>`). Chỉ vài ảnh gần nhất được gửi lại model;
# lược theo đợt (quá `IMAGE_MAX` thì lược tới còn `IMAGE_KEEP`) để prefix của prompt cache chỉ đổi mỗi vài ảnh.
IMAGE_KEEP = 3
IMAGE_MAX = 5
IMAGE_MIME = "image/jpeg"
PRUNED_IMAGE = "[ảnh chụp cũ đã lược]"
MISSING_IMAGE = "[ảnh chụp không còn trong trace]"

_CAPTURE: ContextVar[list[dict[str, Any]] | None] = ContextVar("cai_transcript", default=None)


@contextmanager
def transcript_capture() -> Iterator[list[dict[str, Any]]]:
    """Gom transcript mới của một lượt model (port publish sau khi gọi provider); graph ghi vào state."""
    holder: list[dict[str, Any]] = []
    token = _CAPTURE.set(holder)
    try:
        yield holder
    finally:
        _CAPTURE.reset(token)


def publish_transcript(transcript: dict[str, Any]) -> None:
    holder = _CAPTURE.get()
    if holder is not None:
        holder.append(transcript)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def _user(payload: Mapping[str, Any], extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "input_text", "text": _dumps(payload)}, *(extra or [])]}


def _image_part(ref: str) -> dict[str, Any]:
    return {"type": "input_image", "detail": "auto", "file_id": ref, "mime_type": IMAGE_MIME}


def _result_images(value: Mapping[str, Any]) -> list[str]:
    refs = value.get("images") if isinstance(value, Mapping) else None
    return [str(ref) for ref in refs] if isinstance(refs, list) else []


def _function_output(value: Any, lines: list[str], *, pruned: bool = False) -> Any:
    """`output` của `function_call_output`: chuỗi JSON như cũ; kết quả có ảnh (Spec 170 §7) → danh sách part (chữ +
    `input_image` tham chiếu), ảnh đã lược → chữ thay ảnh."""
    refs = _result_images(value)
    if not refs:
        return _dumps(_with_sources(value, lines))
    body = {key: item for key, item in value.items() if key != "images"}
    if pruned:
        return _dumps(_with_sources({**body, "images": [PRUNED_IMAGE] * len(refs)}, lines))
    return [{"type": "input_text", "text": _dumps(_with_sources(body, lines))}, *(_image_part(ref) for ref in refs)]


def _result_message(key: str, value: Any, lines: list[str], *, pruned: bool = False) -> dict[str, Any]:
    """Message `user` của một kết quả (không phải lời gọi native); ảnh đi sau phần chữ như ảnh đính kèm."""
    refs = _result_images(value)
    if not refs:
        return _user(_with_sources({key: [value]}, lines))
    body = {name: item for name, item in value.items() if name != "images"}
    if pruned:
        return _user(_with_sources({key: [{**body, "images": [PRUNED_IMAGE] * len(refs)}]}, lines))
    return _user(_with_sources({key: [body]}, lines), [_image_part(ref) for ref in refs])


def _prune_images(entries: list[dict[str, Any]],
                  results: Mapping[str, tuple[str, Any, list[str]]]) -> None:
    """Lược ảnh của kết quả cũ theo đợt (Spec 170 §7): quá `IMAGE_MAX` ảnh còn gửi thì lược từ cũ tới mới tới khi còn
    `IMAGE_KEEP`. Item bị lược viết lại tại chỗ một lần và giữ cờ `pruned` (lượt sau không gửi lại ảnh đó)."""
    live = [entry for entry in entries if entry.get("img") and not entry.get("pruned")]
    total = sum(int(entry["img"]) for entry in live)
    if total <= IMAGE_MAX:
        return
    for entry in live:
        if total <= IMAGE_KEEP:
            break
        entry["pruned"] = True
        total -= int(entry["img"])
        ref = entry.get("r")
        if ref not in results:
            continue
        key, value, _ = results[ref]
        lines = list(entry.get("src") or [])
        item = entry["i"]
        entry["i"] = ({**item, "output": _function_output(value, lines, pruned=True)}
                      if item.get("type") == "function_call_output" else _result_message(key, value, lines, pruned=True))


def _images(attachments: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Ảnh gửi kèm (Spec 026) dạng tham chiếu; port đổi thành `image_url` lúc gửi."""
    return [{"type": "input_image", "detail": "auto", "file_id": item["file_id"], "mime_type": item["mime_type"]}
            for item in attachments if item.get("image_attached")]


# --- Tách context thành các phần ---


def _stable_parts(context: ModelContext, protocol: str,
                  view: SourceView) -> tuple[dict[str, Any], list[str], list[list[str]], list[str]]:
    """Phần ổn định (chưa có chú giải `sources`) + handle mà message context, từng tin history và message của yêu cầu
    dùng (Spec 046 §7), theo đúng thứ tự view gán handle: corpus nạp sẵn, history, file đính kèm."""
    body = context.model_dump(mode="json", include=set(STABLE_KEYS) - {"sources", "memory"})
    if context.memory_block:
        body["memory"] = context.memory_block
    body["knowledge_results"] = [item for item in body.get("knowledge_results", []) if preloaded_knowledge(item)]
    if protocol == "native":
        body.pop("tools", None)
    context_used: list[str] = []
    body["knowledge_results"] = [view.preloaded_view(item, context_used) for item in body["knowledge_results"]]
    history_used: list[list[str]] = []
    if "history" in body:
        rendered = []
        for item in body["history"]:
            used: list[str] = []
            rendered.append(view.render(item, used))
            history_used.append(used)
        body["history"] = rendered
    request_used: list[str] = []
    if "attachments" in body:
        body["attachments"] = view.render(body["attachments"], request_used)
    return body, context_used, history_used, request_used


def _ordered(body: Mapping[str, Any]) -> dict[str, Any]:
    ordered = {key: body[key] for key in STABLE_KEYS if key in body}
    return {key: value for key, value in ordered.items() if key not in _OMIT_EMPTY or value}


def stable_body(context: ModelContext, protocol: str, view: SourceView | None = None) -> dict[str, Any]:
    """Phần ổn định trong run: corpus `full_context` và thẻ mục lục `outline` (Spec 053; không gồm kết quả
    `knowledge_search`/`knowledge_read`), danh mục, chú giải nguồn, history, objective, memory, file đính kèm. Protocol
    native không gửi `tools` (đã là function). Spec 050: nguồn dạng handle; corpus là `{corpus, sections}` (không nguồn
    theo section), chú giải của nguồn phần ổn định ở `sources` theo số. Dạng gộp này dùng để phát hiện thay đổi (digest);
    input gửi đi tách thành các message của `_stable_entries`."""
    view = view or SourceView.for_context(context)
    body, context_used, history_used, request_used = _stable_parts(context, protocol, view)
    body["sources"] = view.legend([*context_used, *(handle for used in history_used for handle in used), *request_used])
    return _ordered(body)


def _stable_entries(context: ModelContext, protocol: str, view: SourceView) -> tuple[list[dict[str, Any]], list[str]]:
    """Entry của phần ổn định (Spec 046 §7): message context, mỗi tin history một message, message của yêu cầu (kèm ảnh
    đính kèm). Chú giải của mỗi nguồn đi cùng message đầu tiên dùng nó. Message context và tin history cuối mang `bp`
    (breakpoint tường minh): request lượt đầu của run sau trong cùng hội thoại có ranh giới message trùng đúng chỗ đó.
    Trả (entries, handle đã có chú giải)."""
    body, context_used, history_used, request_used = _stable_parts(context, protocol, view)
    body = _ordered(body)
    legend: list[str] = []

    def lines(used: list[str]) -> list[str]:
        new = [handle for handle in dict.fromkeys(used) if handle not in legend]
        legend.extend(new)
        return view.legend(new)

    context_part = {key: body[key] for key in CONTEXT_KEYS if key in body}
    entries = [{"i": _user(_with_sources(context_part, lines(context_used))), "r": "stable", "bp": True}]
    history = body.get("history", [])
    for index, (item, used) in enumerate(zip(history, history_used)):
        entries.append({"i": _user(_with_sources({"history": [item]}, lines(used))), "r": "history",
                        "bp": index == len(history) - 1})
    request = {key: body[key] for key in REQUEST_KEYS if key in body}
    entries.append({"i": _user(_with_sources(request, lines(request_used)), _images(request.get("attachments", []))),
                    "r": "request"})
    return entries, legend


def stable_handles(stable: Mapping[str, Any]) -> list[str]:
    """Handle có chú giải trong phần ổn định (dòng `S7: …` của khóa `sources`)."""
    return [line.split(":", 1)[0] for line in stable.get("sources", [])]


def _results(context: ModelContext, view: SourceView | None = None) -> list[tuple[str, str, dict[str, Any], list[str]]]:
    """(ref, khóa message, kết quả JSON theo view, handle trong kết quả) của mọi kết quả của chính run, trừ corpus nạp
    sẵn."""
    view = view or SourceView.for_context(context)
    out = []
    for field, key in RESULT_FIELDS:
        for index, item in enumerate(getattr(context, field)):
            value = item.model_dump(mode="json")
            if field == "knowledge_results" and preloaded_knowledge(value):
                continue
            used: list[str] = []
            out.append((f"{field}:{index}", key, view.render(value, used), used))
    return out


def turn_values(context: ModelContext, view: SourceView | None = None,
                used: list[str] | None = None) -> dict[str, Any]:
    values = context.model_dump(mode="json", include={*CHANGED_KEYS, "feedback", "phase", "budget", "running_tasks",
                                                      "handed_tasks"})
    if view is None:
        return values
    rendered = view.render({key: value for key, value in values.items() if key in CHANGED_KEYS}, used)
    return {**values, **rendered, "feedback": view.text(values.get("feedback"))}


# --- Transcript ---


def _empty(protocol: str, model: str) -> dict[str, Any]:
    return {"v": TRANSCRIPT_VERSION, "protocol": protocol, "model": model, "entries": [], "stable": {}, "lists": {},
            "sent": [], "children": [], "turn": {}, "pending": [], "refs": True, "turns": 0, "rebuilds": 0,
            "handles": {}, "legend": []}


def _stable_state(stable: Mapping[str, Any]) -> tuple[dict[str, str], dict[str, list[str]]]:
    digests = {key: _digest(value) for key, value in stable.items() if key not in APPEND_KEYS}
    lists = {key: [_digest(item) for item in value] for key, value in stable.items() if key in APPEND_KEYS}
    return digests, lists


def _stable_delta(previous: Mapping[str, Any], stable: Mapping[str, Any]) -> dict[str, list[Any]] | None:
    """Phần thêm của khóa ổn định (danh sách dài thêm), hoặc None khi phải dựng lại (đổi kiểu khác)."""
    digests, lists = _stable_state(stable)
    if digests != previous["stable"]:
        return None
    added: dict[str, list[Any]] = {}
    for key in APPEND_KEYS:
        old = previous["lists"].get(key, [])
        new = lists.get(key, [])
        if new[: len(old)] != old:
            return None
        if len(new) > len(old):
            added[key] = list(stable[key][len(old):])
    return added


def compatible(transcript: Mapping[str, Any] | None, protocol: str, model: str) -> bool:
    return bool(transcript) and transcript.get("v") == TRANSCRIPT_VERSION and transcript.get(
        "protocol") == protocol and transcript.get("model") == model


def _with_sources(payload: dict[str, Any], lines: list[str]) -> dict[str, Any]:
    return {**payload, "sources": lines} if lines else payload


def begin_turn(context: ModelContext, *, protocol: str, model: str, step: str) -> dict[str, Any]:
    """Transcript nháp của lượt này (input sẽ gửi = `entries`); `finish_turn`/`finish_with_response` nối output."""
    previous = context.transcript
    # Spec 050: map handle của run giữ qua mọi lượt (kể cả khi dựng lại) để số local không đổi.
    view = SourceView.for_context(context, (previous or {}).get("handles"))
    stable = stable_body(context, protocol, view)
    delta = _stable_delta(previous, stable) if compatible(previous, protocol, model) else None
    if delta is None:
        transcript = _empty(protocol, model)
        if previous:
            transcript["rebuilds"] = int(previous.get("rebuilds", 0)) + (1 if previous.get("entries") else 0)
            transcript["turns"] = int(previous.get("turns", 0))
            transcript["refs"] = bool(previous.get("refs", True))
        entries, legend = _stable_entries(context, protocol, view)
        transcript["entries"].extend(entries)
        transcript["legend"] = legend
    else:
        transcript = copy.deepcopy(dict(previous))
    transcript["handles"] = view.handles.dump()
    transcript["stable"], transcript["lists"] = _stable_state(stable)
    entries: list[dict[str, Any]] = transcript["entries"]
    results = {ref: (key, value, used) for ref, key, value, used in _results(context, view)}
    sent = set(transcript["sent"])
    legend: list[str] = list(transcript.get("legend", []))
    if delta:
        legend += [handle for handle in stable_handles(delta) if handle not in legend]

    def fresh_lines(used: list[str]) -> list[str]:
        """Dòng chú giải của nguồn chưa có chú giải trong transcript (đi cùng item đầu tiên chứa nguồn đó)."""
        new = [handle for handle in dict.fromkeys(used) if handle not in legend]
        legend.extend(new)
        return view.legend(new)

    # 1. Kết quả của lời gọi function đang chờ (protocol native), theo thứ tự gọi.
    paired = {record.call_id: record.result for record in context.native_calls}
    for call in transcript["pending"]:
        ref = paired.get(call["call_id"])
        lines: list[str] = []
        images = 0
        if ref in results and ref not in sent:
            lines = fresh_lines(results[ref][2])
            output, owner = _function_output(results[ref][1], lines), ref
            images = len(_result_images(results[ref][1]))
            sent.add(ref)
        else:
            output, owner = _dumps(HANDLED if call.get("handled") else NOT_EXECUTED), None
        entry = {"i": {"type": "function_call_output", "call_id": call["call_id"], "output": output}, "r": owner}
        if lines:
            entry["src"] = lines
        if images:
            entry["img"] = images
        entries.append(entry)
    transcript["pending"] = []

    # 2. Phần ổn định dài thêm (history sau khi requester trả lời/tạm dừng có chỉ dẫn, file đính kèm mới).
    if delta:
        entries.append({"i": _user(delta, _images(delta.get("attachments", []))), "r": None})

    # 3. Viết lại tại chỗ item có kết quả mà view đổi cách hiển thị (đợt lược Spec 041, lượt cuối thấy lại đủ); chú
    # giải của item giữ nguyên (`src`).
    for entry in entries:
        ref = entry.get("r")
        if not ref or ref not in results:
            continue
        key, value, _ = results[ref]
        lines = list(entry.get("src") or [])
        item = entry["i"]
        pruned = bool(entry.get("pruned"))
        if item.get("type") == "function_call_output":
            text = _function_output(value, lines, pruned=pruned)
            if item["output"] != text:
                entry["i"] = {**item, "output": text}
        else:
            fresh = _result_message(key, value, lines, pruned=pruned)
            if fresh != item:
                entry["i"] = fresh
        if not pruned:
            entry.pop("img", None)
            if _result_images(value):
                entry["img"] = len(_result_images(value))

    # 4. Kết quả mới chưa gửi: mỗi kết quả một item.
    for ref, (key, value, used) in results.items():
        if ref in sent:
            continue
        sent.add(ref)
        lines = fresh_lines(used)
        entry = {"i": _result_message(key, value, lines), "r": ref}
        if lines:
            entry["src"] = lines
        if _result_images(value):
            entry["img"] = len(_result_images(value))
        entries.append(entry)
    transcript["sent"] = sorted(sent)
    _prune_images(entries, results)

    # 5. Kết quả con mới (keyed theo assignment_id, không đổi sau khi nhận).
    children = context.model_dump(mode="json", include={"child_results"}).get("child_results", {})
    fresh_children = {key: value for key, value in children.items() if key not in transcript["children"]}
    if fresh_children:
        used: list[str] = []
        rendered = view.render(fresh_children, used)
        entries.append({"i": _user(_with_sources({"child_results": rendered}, fresh_lines(used))), "r": None})
        transcript["children"] = [*transcript["children"], *fresh_children]

    # 6. Message của lượt: field đổi so với lần gửi trước + feedback, phase, budget.
    turn_used: list[str] = []
    values = turn_values(context, view, turn_used)
    turn: dict[str, Any] = {}
    for key in CHANGED_KEYS:
        digest = _digest(values.get(key))
        if digest != transcript["turn"].get(key, _digest(None)):
            turn[key] = values.get(key)
        transcript["turn"][key] = digest
    for key in ("feedback", "phase", "budget"):
        if values.get(key) is not None:
            turn[key] = values[key]
    if values.get("running_tasks"):  # Spec 062 §5: chỉ lượt đầu của run gốc có việc khác của requester đang chạy
        turn["running_tasks"] = values["running_tasks"]
    if values.get("handed_tasks"):  # Spec 066 §2: chỉ lượt đầu của run có delegates — việc đã giao có thể tiếp nối
        turn["handed_tasks"] = values["handed_tasks"]
    entries.append({"i": _user(_with_sources(turn, fresh_lines(turn_used))), "r": None})
    entries.append({"i": {"role": "developer", "content": [{"type": "input_text", "text": step}]}, "r": None})
    transcript["legend"] = legend
    return transcript


def source_ids(transcript: Mapping[str, Any] | None) -> dict[str, str]:
    """Handle → source_id của map hiệu lực trong transcript (port quy đổi citation của model)."""
    return {handle: pair[0] for handle, pair in ((transcript or {}).get("handles") or {}).items()
            if isinstance(pair, (list, tuple)) and pair}


def finish_turn(transcript: dict[str, Any], output: list[dict[str, Any]],
                calls: list[dict[str, str]] = ()) -> dict[str, Any]:
    """Nối output của response dựng lại (`output`: function_call / message assistant) và ghi các lời gọi function chờ
    kết quả (`calls`: `{call_id, name}`). Model scripted và client không có id dùng đường này."""
    done = {**transcript, "entries": list(transcript["entries"])}
    for item in output:
        meta = {"call": item["call_id"]} if item.get("type") == "function_call" else {}
        done["entries"].append({"i": item, "r": None, "o": True, **meta})
    done["pending"] = [dict(call) for call in calls]
    done["turns"] = int(transcript.get("turns", 0)) + 1
    return done


def finish_with_response(transcript: dict[str, Any], response: Any, *, fallback: list[dict[str, Any]],
                         calls: list[dict[str, str]] = ()) -> dict[str, Any]:
    """Nối output của response thật. Mọi output item có id và transcript còn dùng tham chiếu → mỗi item một
    `item_reference` theo đúng thứ tự (reasoning, code interpreter, message, function_call đều được trả lại provider,
    nội dung không lưu cục bộ); item dựng lại tương ứng (`fallback`: function_call theo `call_id`, message assistant)
    giữ ở `alt` để dùng khi provider từ chối tham chiếu. Ngược lại nối `fallback`.

    Spec 120: response của adapter provider khác (Anthropic, Chat Completions) mang `cai_replay` — block gốc của
    provider (thinking có chữ ký, text, tool_use) dạng item; nối nguyên văn để lượt sau gửi lại đúng như provider trả."""
    replay = _get(response, "cai_replay")
    if isinstance(replay, list) and replay:
        return finish_turn(transcript, [dict(item) for item in replay], calls)
    items = list(_get(response, "output") or [])
    ids = [_get(item, "id") for item in items]
    if not (transcript.get("refs", True) and items and all(isinstance(value, str) and value for value in ids)):
        return finish_turn(transcript, fallback, calls)
    by_call = {item["call_id"]: item for item in fallback if item.get("type") == "function_call"}
    messages = [item for item in fallback if item.get("type") != "function_call"]
    done = finish_turn(transcript, [], calls)
    for item, item_id in zip(items, ids):
        entry: dict[str, Any] = {"i": {"type": "item_reference", "id": item_id}, "r": None, "o": True}
        kind = _get(item, "type")
        if kind == "function_call":
            call_id = str(_get(item, "call_id") or "")
            entry["call"] = call_id
            entry["alt"] = by_call.get(call_id)
        elif kind == "message" and messages:
            entry["alt"] = messages.pop(0)
        done["entries"].append(entry)
    return done


def drop_references(transcript: dict[str, Any]) -> dict[str, Any]:
    """Provider không tham chiếu được output đã lưu (`store: false`/ZDR): bỏ mọi `item_reference`, giữ item dựng lại
    (`alt`) nếu có; transcript từ đây không dùng tham chiếu nữa."""
    entries = []
    for entry in transcript["entries"]:
        if entry["i"].get("type") == "item_reference":
            if entry.get("alt") is not None:
                entries.append({**entry, "i": entry["alt"], "alt": None})
            continue
        entries.append(entry)
    return {**transcript, "entries": entries, "refs": False}


def has_references(transcript: Mapping[str, Any]) -> bool:
    return any(entry["i"].get("type") == "item_reference" for entry in transcript.get("entries", []))


BREAKPOINT = {"mode": "explicit"}


def _resolve_parts(parts: list[Any], image: Callable[[str, str], str | None] | None) -> list[Any]:
    out = []
    for part in parts:
        if not isinstance(part, Mapping) or part.get("type") != "input_image":
            out.append(part)
            continue
        if image is None:
            continue
        url = image(part["file_id"], part["mime_type"])
        out.append({"type": "input_image", "detail": part.get("detail", "auto"), "image_url": url} if url
                   else {"type": "input_text", "text": MISSING_IMAGE})
    return out


def input_items(transcript: Mapping[str, Any], image: Callable[[str, str], str | None] | None = None, *,
                breakpoints: bool = True) -> list[dict[str, Any]]:
    """Input gửi provider: item của transcript theo thứ tự; ảnh tham chiếu (trong `content` của message và `output` của
    `function_call_output`, Spec 170 §7) đổi thành data URL qua `image(file_id, mime)` (None = bỏ ảnh; trả None = ảnh
    không còn → ghi chú chữ). `breakpoints`: entry có `bp` mang `prompt_cache_breakpoint` ở phần text cuối (Spec 046 §7;
    False khi model từ chối tham số này)."""
    items = []
    for entry in transcript["entries"]:
        item = entry["i"]
        if breakpoints and entry.get("bp"):
            item = _with_breakpoint(item)
        content = item.get("content")
        if isinstance(content, list) and any(part.get("type") == "input_image" for part in content):
            item = {**item, "content": _resolve_parts(content, image)}
        output = item.get("output") if item.get("type") == "function_call_output" else None
        if isinstance(output, list):
            item = {**item, "output": _resolve_parts(output, image)}
        items.append(item)
    return items


def _with_breakpoint(item: dict[str, Any]) -> dict[str, Any]:
    content = list(item.get("content") or [])
    for index in range(len(content) - 1, -1, -1):
        if content[index].get("type") == "input_text":
            content[index] = {**content[index], "prompt_cache_breakpoint": dict(BREAKPOINT)}
            return {**item, "content": content}
    return item


def strip_breakpoints(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Input không có `prompt_cache_breakpoint` (model từ chối tham số)."""
    out = []
    for item in items:
        content = item.get("content")
        if isinstance(content, list) and any("prompt_cache_breakpoint" in part for part in content):
            item = {**item, "content": [{key: value for key, value in part.items() if key != "prompt_cache_breakpoint"}
                                        for part in content]}
        out.append(item)
    return out


def check_transcript(transcript: Mapping[str, Any], tools: list[dict[str, Any]] | None = None) -> None:
    """Bất biến của input native (model scripted, test): mỗi lời gọi function (item hoặc tham chiếu) có đúng một
    `function_call_output` cùng `call_id` đứng sau, `call_id` không trùng, tên function có trong `tools` (nếu truyền),
    không còn lời gọi chờ kết quả lúc gửi."""
    names = {tool.get("name") for tool in tools or [] if tool.get("type") == "function"}
    calls: dict[str, int] = {}
    outputs: dict[str, int] = {}
    for position, entry in enumerate(transcript["entries"]):
        item = entry["i"]
        kind = item.get("type")
        call_id = entry.get("call") or (item.get("call_id") if kind == "function_call" else None)
        if call_id:
            if call_id in calls:
                raise ValueError(f"call_id trùng: {call_id}")
            if tools is not None and kind == "function_call" and item["name"] not in names:
                raise ValueError(f"function_call {item['name']} không có trong tools")
            calls[call_id] = position
        elif kind == "function_call_output":
            if item["call_id"] in outputs or item["call_id"] not in calls:
                raise ValueError(f"function_call_output không ghép đúng call_id: {item['call_id']}")
            outputs[item["call_id"]] = position
    if set(calls) != set(outputs):
        raise ValueError(f"function_call thiếu output: {sorted(set(calls) - set(outputs))}")


def _get(item: Any, key: str) -> Any:
    return item.get(key) if isinstance(item, Mapping) else getattr(item, key, None)
