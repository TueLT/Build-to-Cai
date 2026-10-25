"""Tool máy tính gốc của provider ↔ dạng chuẩn của harness (Spec 170 §8, G6).

Dạng chuẩn là function `browser_<member>` / `computer_<member>` (Spec 043) với `function_call_output` mang chữ + ảnh
(Spec 170 §7); transcript, parser và graph chỉ thấy dạng này. Binding đặt `computer_tool: native` thì adapter đổi ở biên
provider, theo hai chiều:

- **Anthropic** (`browser_toolset_20260801`, `computer_toolset_20260801`): function của member toolset gộp thành một entry
  toolset (member cAI không chạy bị tắt trong `configs`, `file_upload` được bật); function riêng của cAI
  (`browser_request_sign_in`, `browser_handoff`, `browser_handle_dialog`, `computer_handoff`, `computer_export_file`,
  `computer_import_file`) giữ là function. `tool_use` có `toolset_name` ↔ function `<toolset>_<member>`; `tool_result`
  luôn nhắc lại `toolset_name`, lỗi mang `is_error`, lời gọi bị dừng giữa lô mang đúng chuỗi Anthropic quy định, kết
  quả quản lý tab là đúng một block `browser_state`.
- **OpenAI** (tool `{type: "computer"}` của Responses): function `computer_<member>` mà action của OpenAI biểu diễn được
  nhường chỗ cho tool `computer`; mỗi `computer_call` (nhiều `actions`) thành các function `computer_<member>` có
  `call_id` `<call_id>~<i>`; các kết quả của một `computer_call` gộp lại thành một `computer_call_output` (ảnh chụp mới
  nhất, `acknowledged_safety_checks` khi lời gọi có kiểm an toàn — hành động đã qua người duyệt mới chạy) cộng một
  message chữ mang kết quả từng action. `pending_safety_checks` → `ComputerQuery.provider_checks` (luôn chờ người duyệt).

Model hay tổ chức không nhận toolset (400 nêu tên) → adapter tắt tính năng theo model và gửi lại bằng function.
"""

import copy
import json
from collections.abc import Iterator, Mapping
from typing import Any

from computer.members import BROWSER_ARGS, DESKTOP_ARGS, HALT_TEXT

BROWSER_TOOLSET = "browser_toolset_20260801"
COMPUTER_TOOLSET = "computer_toolset_20260801"
# Member cAI tự thêm (không thuộc toolset nào) — giữ là function thường.
CAI_MEMBERS = {"browser": frozenset({"handle_dialog", "request_sign_in", "handoff"}),
               "computer": frozenset({"handoff", "export_file", "import_file"})}
TOOLSET_MEMBERS = {"browser": frozenset(BROWSER_ARGS) - CAI_MEMBERS["browser"],
                   "computer": frozenset(DESKTOP_ARGS) - CAI_MEMBERS["computer"]}
TOOLSET_TYPES = {"browser": BROWSER_TOOLSET, "computer": COMPUTER_TOOLSET}
# Member của toolset trình duyệt mà executor không chạy (Spec 170 §5); `file_upload` mặc định tắt nên bật lại.
BROWSER_CONFIGS = {"left_mouse_down": {"enabled": False}, "left_mouse_up": {"enabled": False},
                   "hold_key": {"enabled": False}, "file_upload": {"enabled": True}}
TAB_MEMBERS = frozenset({"new_tab", "list_tabs", "switch_tab", "close_tab"})
# Field của từng loại `state_changes` mà API nhận: (bắt buộc, tùy chọn).
_CHANGE_FIELDS = {"tab_opened": (("tab_id",), ()), "download_started": (("download_id", "url"), ()),
                  "download_completed": (("download_id", "url", "path", "size_bytes"), ()),
                  "download_failed": (("download_id", "url"), ("error",))}
# Toolset cho chờ / giữ phím tới 300 giây; executor giới hạn 30 giây (Spec 170 §5–§6).
MAX_SECONDS = 30


def split_function(name: str) -> tuple[str, str] | None:
    """(`browser`|`computer`, member) của function máy tính; None nếu không phải."""
    tool, _, member = name.partition("_")
    if tool in TOOLSET_MEMBERS and member in (BROWSER_ARGS if tool == "browser" else DESKTOP_ARGS):
        return tool, member
    return None


def toolset_member(name: str) -> tuple[str, str] | None:
    """(toolset, member) khi function thuộc một toolset của Anthropic."""
    parsed = split_function(name)
    return parsed if parsed and parsed[1] in TOOLSET_MEMBERS[parsed[0]] else None


# --- Anthropic ---


def anthropic_tools(tools: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Function của member toolset → một entry toolset (đúng vị trí function đầu tiên của nhóm, thứ tự ổn định)."""
    out: list[dict[str, Any]] = []
    placed: set[str] = set()
    for tool in tools:
        parsed = toolset_member(str(tool.get("name") or "")) if tool.get("type") == "function" else None
        if parsed is None:
            out.append(dict(tool))
            continue
        toolset = parsed[0]
        if toolset in placed:
            continue
        placed.add(toolset)
        entry: dict[str, Any] = {"type": TOOLSET_TYPES[toolset]}
        if toolset == "browser":
            entry["configs"] = copy.deepcopy(BROWSER_CONFIGS)
        out.append(entry)
    return out


def _clamp_seconds(args: dict[str, Any]) -> dict[str, Any]:
    if isinstance(args.get("duration"), int | float) and args["duration"] > MAX_SECONDS:
        return {**args, "duration": MAX_SECONDS}
    return args


def from_toolset_call(toolset: str, member: str, raw: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """`tool_use` của toolset → (tên function, đối số dạng chuẩn)."""
    args = _clamp_seconds(dict(raw or {}))
    if toolset == "browser" and member == "file_upload":
        # Toolset gửi `paths` (tên file của môi trường); file của cAI là file hội thoại theo tên.
        paths = args.pop("paths", None) or []
        args.pop("document_ids", None)
        args["files"] = [str(path).rsplit("/", 1)[-1] for path in paths]
    return f"{toolset}_{member}", args


def to_toolset_call(name: str, args: Mapping[str, Any]) -> dict[str, Any] | None:
    """Function của member toolset → (`name`, `toolset_name`, `input`) cho `tool_use` dựng lại; None nếu không phải."""
    parsed = toolset_member(name)
    if parsed is None:
        return None
    toolset, member = parsed
    data = dict(args)
    if toolset == "browser" and member == "file_upload":
        data["paths"] = list(data.pop("files", None) or [])
    return {"name": member, "toolset_name": toolset, "input": data}


def _result_json(output: Any) -> dict[str, Any] | None:
    text = output if isinstance(output, str) else next(
        (part.get("text") for part in output or [] if isinstance(part, Mapping) and part.get("type") == "input_text"),
        None)
    try:
        value = json.loads(text or "")
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def browser_state_block(state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Block `browser_state` (tab + thay đổi) theo giới hạn của API: tab_id không rỗng, ≤100 tab, ≤200 thay đổi."""
    if not isinstance(state, Mapping):
        return None
    tabs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for tab in state.get("tabs") or []:
        tab_id = str(tab.get("tab_id") or "")[:4096]
        if not tab_id or tab_id in seen:
            continue
        seen.add(tab_id)
        item = {"tab_id": tab_id, "title": str(tab.get("title") or "")[:4096], "url": str(tab.get("url") or "")[:4096]}
        if tab.get("active"):
            item["active"] = True
        tabs.append(item)
    if not tabs:
        return None
    block: dict[str, Any] = {"type": "browser_state", "tabs": tabs[:100]}
    changes = []
    for change in state.get("state_changes") or []:
        fields = _CHANGE_FIELDS.get(str(change.get("type"))) if isinstance(change, Mapping) else None
        if fields is None or any(not change.get(name) for name in fields[0]):
            continue
        changes.append({"type": change["type"], **{name: change[name] for name in (*fields[0], *fields[1])
                                                   if change.get(name) not in (None, "")}})
    changes = changes[:200]
    if changes:
        block["state_changes"] = changes
    return block


def toolset_result(toolset: str, member: str, block: dict[str, Any], output: Any) -> dict[str, Any]:
    """`tool_result` của member toolset: `toolset_name`, `is_error`, chuỗi dừng lô, `browser_state` theo luật toolset."""
    result = {**block, "toolset_name": toolset}
    value = _result_json(output)
    if value is None:
        return result
    if value.get("status") == "error":
        message = str((value.get("error") or {}).get("message") or "")
        result["is_error"] = True
        if message.startswith("Not executed:"):
            result["content"] = HALT_TEXT[toolset]
        return result
    if toolset != "browser":
        return result
    state = browser_state_block(value.get("browser_state"))
    if member in TAB_MEMBERS:
        # Kết quả quản lý tab: đúng một block browser_state, không chữ, không ảnh.
        result["content"] = [state] if state else (result["content"] if isinstance(result["content"], list)
                                                   else [{"type": "text", "text": result["content"]}])
    elif state is not None:
        content = result["content"]
        result["content"] = [*(content if isinstance(content, list) else [{"type": "text", "text": content}]), state]
    return result


# --- OpenAI (tool `computer` của Responses) ---

OPENAI_COMPUTER = {"type": "computer"}
# Member desktop mà action của OpenAI biểu diễn được (function tương ứng nhường chỗ cho tool `computer`).
OPENAI_MEMBERS = frozenset({"screenshot", "left_click", "right_click", "middle_click", "double_click",
                            "left_click_drag", "mouse_move", "scroll", "type", "key", "wait"})
_SEP = "~"
_BUTTONS = {"left": "left_click", "right": "right_click", "wheel": "middle_click", "middle": "middle_click"}
_KEYS = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "space": "space",
         "backspace": "BackSpace", "delete": "Delete", "tab": "Tab", "arrowup": "Up", "arrowdown": "Down",
         "arrowleft": "Left", "arrowright": "Right", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
         "home": "Home", "end": "End", "pageup": "Page_Up", "pagedown": "Page_Down", "ctrl": "ctrl", "control": "ctrl",
         "cmd": "super", "meta": "super", "super": "super", "win": "super", "alt": "alt", "option": "alt",
         "shift": "shift", "capslock": "Caps_Lock"}
# 1 nấc cuộn của executor ≈ 100 px của OpenAI.
_SCROLL_STEP = 100
# Ảnh trắng 1×1 — chỉ khi một `computer_call` không có ảnh nào để trả (API bắt buộc ảnh chụp).
_BLANK_JPEG = ("data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP////////////////////////////////////////////"
               "//////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=")


def openai_tools(tools: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    placed = False
    for tool in tools:
        parsed = split_function(str(tool.get("name") or "")) if tool.get("type") == "function" else None
        if parsed and parsed[0] == "computer" and parsed[1] in OPENAI_MEMBERS:
            if not placed:
                out.append(dict(OPENAI_COMPUTER))
                placed = True
            continue
        out.append(dict(tool))
    return out


def openai_tool_choice(choice: Any) -> Any:
    """`allowed_tools` nêu function đã nhường chỗ → tool `computer` (một lần)."""
    if not (isinstance(choice, Mapping) and choice.get("type") == "allowed_tools"):
        return choice
    tools, placed = [], False
    for tool in choice.get("tools") or []:
        parsed = split_function(str(tool.get("name") or "")) if tool.get("type") == "function" else None
        if parsed and parsed[0] == "computer" and parsed[1] in OPENAI_MEMBERS:
            if not placed:
                tools.append(dict(OPENAI_COMPUTER))
                placed = True
            continue
        tools.append(dict(tool))
    return {**choice, "tools": tools}


def _get(value: Any, key: str, default: Any = None) -> Any:
    return value.get(key, default) if isinstance(value, Mapping) else getattr(value, key, default)


def _point(action: Any) -> list[int]:
    return [int(_get(action, "x", 0) or 0), int(_get(action, "y", 0) or 0)]


def _key(name: str) -> str:
    lowered = name.strip().lower()
    return _KEYS.get(lowered, name if len(name) > 1 else lowered)


def openai_action(action: Any) -> tuple[str, dict[str, Any]]:
    """Một action của `computer_call` → (member, đối số dạng chuẩn)."""
    kind = str(_get(action, "type") or "")
    if kind == "click":
        button = str(_get(action, "button") or "left")
        if button in ("back", "forward"):
            return "key", {"text": "alt+Left" if button == "back" else "alt+Right"}
        args: dict[str, Any] = {"coordinate": _point(action)}
        keys = _get(action, "keys") or []
        if keys:
            args["text"] = "+".join(_key(str(key)) for key in keys)
        return _BUTTONS.get(button, "left_click"), args
    if kind == "double_click":
        return "double_click", {"coordinate": _point(action)}
    if kind == "drag":
        path = list(_get(action, "path") or [])
        if len(path) < 2:
            raise ValueError("drag cần ít nhất hai điểm")
        return "left_click_drag", {"start_coordinate": _point(path[0]), "coordinate": _point(path[-1])}
    if kind == "move":
        return "mouse_move", {"coordinate": _point(action)}
    if kind == "scroll":
        dx, dy = int(_get(action, "scroll_x", 0) or 0), int(_get(action, "scroll_y", 0) or 0)
        vertical = abs(dy) >= abs(dx)
        delta = dy if vertical else dx
        direction = ("down" if delta >= 0 else "up") if vertical else ("right" if delta >= 0 else "left")
        amount = max(1, min(10, round(abs(delta) / _SCROLL_STEP) or 1))
        return "scroll", {"coordinate": _point(action), "scroll_direction": direction, "scroll_amount": amount}
    if kind == "keypress":
        keys = [_key(str(key)) for key in _get(action, "keys") or []]
        if not keys:
            raise ValueError("keypress không có phím")
        return "key", {"text": "+".join(keys)}
    if kind == "type":
        return "type", {"text": str(_get(action, "text") or "")}
    if kind == "wait":
        return "wait", {"duration": 2}
    if kind == "screenshot":
        return "screenshot", {}
    raise ValueError(f"action {kind!r} của tool computer không được hỗ trợ")


def _dump(item: Any) -> dict[str, Any]:
    if isinstance(item, Mapping):
        return dict(item)
    return item.model_dump(mode="json", exclude_none=True)


def openai_calls(item: Any) -> Iterator[dict[str, Any]]:
    """`computer_call` → item `function_call` dạng chuẩn (mỗi action một lời gọi), mang item gốc để gửi lại."""
    raw = _dump(item)
    call_id = str(raw.get("call_id") or "")
    actions = list(raw.get("actions") or ([raw["action"]] if raw.get("action") else []))
    for index, action in enumerate(actions):
        try:
            member, args = openai_action(action)
        except ValueError as exc:
            member, args = "screenshot", {"_invalid_action": str(exc)}
        yield {"type": "function_call", "call_id": f"{call_id}{_SEP}{index}", "name": f"computer_{member}",
               "arguments": json.dumps(args, ensure_ascii=False),
               "native": {"provider": "openai", "item": raw, "index": index, "count": len(actions)}}


def safety_checks(item: Any) -> list[dict[str, str | None]]:
    return [{"id": str(_get(check, "id") or ""), "code": _get(check, "code"), "message": _get(check, "message")}
            for check in _get(item, "pending_safety_checks") or []]


def _last_image(parts: list[Any]) -> str | None:
    urls = [part.get("image_url") for part in parts if isinstance(part, Mapping) and part.get("type") == "input_image"
            and part.get("image_url")]
    return urls[-1] if urls else None


def openai_input(items: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Input dạng chuẩn → input của Responses có tool `computer`: lời gọi của một `computer_call` gửi lại đúng item gốc
    (một lần); kết quả của chúng gộp thành một `computer_call_output` + một message chữ."""
    out: list[dict[str, Any]] = []
    calls: dict[str, dict[str, Any]] = {}  # call_id gốc → item gốc
    pending: dict[str, list[tuple[int, Any]]] = {}
    last_image: str | None = None

    def flush(call_id: str) -> None:
        parts = sorted(pending.pop(call_id, []), key=lambda pair: pair[0])
        original = calls.get(call_id, {})
        images = [url for _, output in parts if isinstance(output, list) and (url := _last_image(output))]
        output_item: dict[str, Any] = {
            "type": "computer_call_output", "call_id": call_id,
            "output": {"type": "computer_screenshot", "image_url": images[-1] if images else last_image or _BLANK_JPEG}}
        checks = original.get("pending_safety_checks") or []
        if checks:
            output_item["acknowledged_safety_checks"] = checks
        out.append(output_item)
        texts = []
        for index, output in parts:
            text = output if isinstance(output, str) else "\n".join(
                str(part.get("text") or "") for part in output if isinstance(part, Mapping)
                and part.get("type") == "input_text")
            texts.append(f"Action {index + 1}: {text}")
        if texts:
            out.append({"role": "user", "content": [{"type": "input_text", "text": "\n".join(texts)}]})

    for item in items:
        native = item.get("native") if isinstance(item.get("native"), Mapping) else None
        if item.get("type") == "function_call" and native and native.get("provider") == "openai" and \
                isinstance(native.get("item"), Mapping):
            original = dict(native["item"])
            call_id = str(original.get("call_id") or "")
            if call_id not in calls:
                calls[call_id] = original
                out.append(original)
            continue
        if item.get("type") == "function_call_output":
            ref = str(item.get("call_id") or "")
            base, sep, index = ref.rpartition(_SEP)
            if sep and base in calls and index.isdigit():
                pending.setdefault(base, []).append((int(index), item.get("output")))
                if len(pending[base]) >= len(calls[base].get("actions") or [1]):
                    flush(base)
                continue
        for call_id in list(pending):
            flush(call_id)
        if item.get("type") == "function_call_output" and isinstance(item.get("output"), list):
            last_image = _last_image(item["output"]) or last_image
        out.append(dict(item))
    for call_id in list(pending):
        flush(call_id)
    return out


def attach_checks(outcome: dict[str, Any], checks: Mapping[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Gắn kiểm an toàn của provider vào `computer_query` của lời gọi tương ứng (theo `call_refs` của lô)."""
    if not checks:
        return outcome
    if outcome.get("outcome_kind") == "tool_batch":
        for call, ref in zip(outcome.get("calls") or [], outcome.get("call_refs") or []):
            if ref in checks and isinstance(call.get("computer_query"), dict):
                call["computer_query"]["provider_checks"] = list(checks[ref])
    return outcome
