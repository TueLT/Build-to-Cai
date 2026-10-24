"""Driver trình duyệt trên CDP (Spec 170 §5): member của tool `browser`, đọc cây accessibility, thao tác như người dùng.

Không giữ trạng thái giữa các call ngoài tab đang dùng (worker có thể đổi process giữa hai bước): `ref_N` là
`backendDOMNodeId` của Chromium nên ổn định tới khi node bị xoá hoặc tab điều hướng; ref cũ → `StaleRef`.

Driver không quyết quyền: executor (`computer.tools`) gọi `inspect` → `classify` → duyệt → `run`.
"""

import base64
import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from computer.cdp import CDPAborted, CDPConnection, CDPError

SETTLE_SECONDS = 0.35
LOAD_TIMEOUT = 15.0
MAX_READ_CHARS = 12000
MAX_TEXT_CHARS = 20000
MAX_FIND = 20
DIALOG_EVENTS = frozenset({"Page.javascriptDialogOpening"})
INTERACTIVE_ROLES = frozenset({
    "button", "link", "textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "slider", "spinbutton",
    "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "option", "listbox", "treeitem", "textarea",
    "PopUpButton", "ComboBoxGrouping", "ComboBoxMenuButton", "DisclosureTriangle", "ToggleButton",
})
CONTEXT_ROLES = frozenset({"heading", "dialog", "alertdialog", "alert", "form", "navigation", "main", "banner",
                           "table", "row", "cell", "columnheader", "list", "listitem", "img", "status"})
SKIP_ROLES = frozenset({"none", "generic", "InlineTextBox", "LineBreak", "presentation", "ignored"})

_DESCRIBE_JS = r"""
function() {
  let el = this && this.nodeType === 1 ? this : (this && this.parentElement);
  if (!el) return null;
  const sel = 'a[href],button,input,select,textarea,summary,iframe,[role=button],[role=link],[role=menuitem],' +
    '[role=tab],[role=checkbox],[role=radio],[role=switch],[role=option],[role=textbox],[contenteditable=""],' +
    '[contenteditable=true],[onclick]';
  const t = el.closest(sel) || el;
  const form = t.form || t.closest('form');
  const r = t.getBoundingClientRect();
  const text = (t.innerText || t.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 200);
  const label = (t.labels && t.labels.length) ? t.labels[0].innerText.trim().slice(0, 120) : '';
  const names = [t.getAttribute('aria-label'), text, t.getAttribute('title'), t.getAttribute('alt'),
    (t.tagName === 'INPUT' && ['submit','button','reset','image'].includes((t.type||'').toLowerCase())) ? t.value : '',
    label, t.getAttribute('placeholder'), t.getAttribute('name'), t.id].filter(Boolean);
  const visibleButtons = (root) => [...root.querySelectorAll('button,input[type=submit],[role=button]')]
    .filter(b => { const q = b.getBoundingClientRect(); return q.width > 0 && q.height > 0; })
    .map(b => (b.getAttribute('aria-label') || b.innerText || b.value || '').trim().replace(/\s+/g, ' ').slice(0, 60))
    .filter(Boolean).slice(0, 30);
  return {
    tag: t.tagName.toLowerCase(), type: (t.getAttribute('type') || '').toLowerCase(),
    role: (t.getAttribute('role') || '').toLowerCase(), name: names.join(' | ').slice(0, 400),
    autocomplete: (t.getAttribute('autocomplete') || '').toLowerCase(),
    in_form: !!form, form_method: form ? (form.getAttribute('method') || '').toLowerCase() : '',
    form_action: form ? (form.getAttribute('action') || '') : '',
    form_has_password: form ? !!form.querySelector('input[type=password]') : false,
    form_buttons: form ? visibleButtons(form) : [],
    page_buttons: visibleButtons(document),
    editable: !!(t.isContentEditable || t.tagName === 'TEXTAREA'),
    href: t.href ? String(t.href).slice(0, 500) : '', iframe_src: t.tagName === 'IFRAME' ? String(t.src).slice(0, 500) : '',
    rect: [r.x, r.y, r.width, r.height], frame_url: String(location.href).slice(0, 500),
    is_default_submit: (t.tagName === 'BUTTON' && (!t.getAttribute('type') || t.getAttribute('type').toLowerCase() === 'submit') && !!form)
      || (t.tagName === 'INPUT' && ['submit', 'image'].includes((t.type || '').toLowerCase())),
  };
}
"""

_FOCUSED_JS = r"""
(() => { let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  return (a && a !== document.body && a !== document.documentElement) ? a : null; })()
"""

_FORM_INPUT_JS = r"""
function(value) {
  const el = this;
  const tag = el.tagName;
  const fire = () => { el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); };
  if (tag === 'SELECT') {
    const want = String(value).trim().toLowerCase();
    const opt = [...el.options].find(o => o.value.toLowerCase() === want || o.text.trim().toLowerCase() === want);
    if (!opt) return {ok: false, error: 'Không có lựa chọn "' + String(value).slice(0, 80) + '"',
                      options: [...el.options].map(o => o.text.trim()).slice(0, 30)};
    el.value = opt.value; fire(); return {ok: true, value: opt.text.trim()};
  }
  if (tag === 'INPUT' && ['checkbox', 'radio'].includes((el.type || '').toLowerCase())) {
    const want = (value === true || value === 'true' || value === 1 || value === '1' || value === 'on');
    if (el.checked !== want) el.click();
    return {ok: true, value: el.checked};
  }
  if (tag === 'INPUT' && (el.type || '').toLowerCase() === 'file') return {ok: false, error: 'Dùng file_upload cho ô file'};
  if (el.isContentEditable) { el.focus(); el.textContent = String(value); fire(); return {ok: true, value: String(value).slice(0, 200)}; }
  if (tag === 'INPUT' || tag === 'TEXTAREA') {
    const proto = tag === 'INPUT' ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    el.focus(); setter.call(el, String(value)); fire(); return {ok: true, value: String(value).slice(0, 200)};
  }
  return {ok: false, error: 'Phần tử không phải ô nhập liệu'};
}
"""

_UPLOAD_JS = r"""
function(files) {
  if (this.tagName !== 'INPUT' || (this.type || '').toLowerCase() !== 'file') return {ok: false, error: 'Không phải ô chọn file'};
  const dt = new DataTransfer();
  for (const f of files) {
    const bin = atob(f.data); const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    dt.items.add(new File([bytes], f.name, {type: f.type || 'application/octet-stream'}));
  }
  this.files = dt.files;
  this.dispatchEvent(new Event('input', {bubbles: true}));
  this.dispatchEvent(new Event('change', {bubbles: true}));
  return {ok: true, count: dt.files.length};
}
"""

# key → (key, code, windowsVirtualKeyCode, text)
_KEYS: dict[str, tuple[str, str, int, str]] = {
    "enter": ("Enter", "Enter", 13, "\r"), "return": ("Enter", "Enter", 13, "\r"),
    "tab": ("Tab", "Tab", 9, ""), "backspace": ("Backspace", "Backspace", 8, ""),
    "delete": ("Delete", "Delete", 46, ""), "del": ("Delete", "Delete", 46, ""),
    "escape": ("Escape", "Escape", 27, ""), "esc": ("Escape", "Escape", 27, ""),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""), "left": ("ArrowLeft", "ArrowLeft", 37, ""),
    "arrowup": ("ArrowUp", "ArrowUp", 38, ""), "up": ("ArrowUp", "ArrowUp", 38, ""),
    "arrowright": ("ArrowRight", "ArrowRight", 39, ""), "right": ("ArrowRight", "ArrowRight", 39, ""),
    "arrowdown": ("ArrowDown", "ArrowDown", 40, ""), "down": ("ArrowDown", "ArrowDown", 40, ""),
    "home": ("Home", "Home", 36, ""), "end": ("End", "End", 35, ""),
    "pageup": ("PageUp", "PageUp", 33, ""), "prior": ("PageUp", "PageUp", 33, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""), "next": ("PageDown", "PageDown", 34, ""),
    "space": (" ", "Space", 32, " "), "insert": ("Insert", "Insert", 45, ""),
    **{f"f{n}": (f"F{n}", f"F{n}", 111 + n, "") for n in range(1, 13)},
}
_MODIFIERS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "super": 4, "win": 4, "shift": 8}
_MOD_KEYS = {1: ("Alt", "AltLeft", 18), 2: ("Control", "ControlLeft", 17), 4: ("Meta", "MetaLeft", 91),
             8: ("Shift", "ShiftLeft", 16)}


class BrowserError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class StaleRef(BrowserError):
    def __init__(self, ref: str) -> None:
        super().__init__("stale_ref", f"Error: {ref} is stale or not found on the current page. Re-read the page "
                                      "to get fresh references.")


@dataclass
class Tab:
    target_id: str
    url: str
    title: str
    active: bool = False
    opener: str | None = None

    @property
    def tab_id(self) -> str:
        return "tab-" + self.target_id[:8].lower()

    def to_json(self) -> dict:
        return {"tab_id": self.tab_id, "title": self.title[:200], "url": self.url[:500], "active": self.active}


@dataclass
class ElementInfo:
    tag: str = ""
    type: str = ""
    role: str = ""
    name: str = ""
    autocomplete: str = ""
    in_form: bool = False
    form_method: str = ""
    form_action: str = ""
    form_has_password: bool = False
    form_buttons: list[str] = field(default_factory=list)
    page_buttons: list[str] = field(default_factory=list)
    editable: bool = False
    href: str = ""
    iframe_src: str = ""
    rect: list[float] = field(default_factory=list)
    frame_url: str = ""
    is_default_submit: bool = False
    backend_node_id: int | None = None

    @classmethod
    def from_js(cls, data: dict | None, backend_node_id: int | None = None) -> "ElementInfo | None":
        if not isinstance(data, dict):
            return None
        known = {key: data[key] for key in cls.__dataclass_fields__ if key in data}
        return cls(**known, backend_node_id=backend_node_id)


@dataclass
class Inspection:
    url: str
    title: str
    target: ElementInfo | None = None
    focused: ElementInfo | None = None
    point: tuple[int, int] | None = None
    dialog: dict | None = None


@dataclass
class ActionResult:
    text: str
    images: list[bytes] = field(default_factory=list)
    tabs: list[dict] = field(default_factory=list)
    state_changes: list[dict] = field(default_factory=list)
    url: str = ""
    title: str = ""
    active_target: str | None = None
    is_error: bool = False
    error_code: str | None = None


class SubmitGate:
    """Chốt gửi form (Spec 172 §2): trong lúc một hành động chưa được duyệt chạy, request tài liệu (khung chính, iframe,
    popup) không phải GET/HEAD bị huỷ bằng `Aborted` — trang giữ nguyên, không hiện trang lỗi.

    Dựa trên request thật của Chromium (`Fetch` ở mức trình duyệt, mọi tab) nên bắt cả những ca quy tắc DOM bỏ sót: nút
    giả bằng `div`, `form.submit()` của script, Enter trong ô. Request fetch/XHR không qua chốt (trang dùng chúng liên
    tục); nút gửi kiểu đó do quy tắc động từ bắt. Không bật được chốt thì hành động không chạy (đóng an toàn).
    """

    def __init__(self, conn: CDPConnection) -> None:
        self._conn = conn
        self._token: int | None = None
        self.blocked: list[dict[str, str]] = []

    def __enter__(self) -> "SubmitGate":
        self._token = self._conn.on("Fetch.requestPaused", self._paused)
        try:
            self._conn.call("Fetch.enable", {"patterns": [{"resourceType": "Document", "requestStage": "Request"}]},
                            timeout=10)
        except CDPError as exc:
            self._conn.off(self._token)
            self._token = None
            raise BrowserError("computer_session_lost", f"Không bật được chốt gửi form: {exc}") from None
        return self

    def __exit__(self, *exc) -> None:
        if self._token is None:
            return
        try:
            self._conn.call("Fetch.disable", timeout=10)  # trước khi bỏ listener: request đang dừng được thả ra
        except CDPError:
            pass
        self._conn.off(self._token)
        self._token = None

    def _paused(self, message: dict) -> None:
        params = message.get("params") or {}
        request = params.get("request") or {}
        method = str(request.get("method") or "GET").upper()
        request_id = params.get("requestId")
        session_id = message.get("sessionId")
        if method in ("GET", "HEAD"):
            self._conn.send("Fetch.continueRequest", {"requestId": request_id}, session_id=session_id)
            return
        self.blocked.append({"method": method, "url": str(request.get("url") or "")[:500]})
        self._conn.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "Aborted"},
                        session_id=session_id)


def _norm(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).replace("đ", "d")


class BrowserDriver:
    def __init__(self, conn: CDPConnection, *, viewport: tuple[int, int] = (1280, 800),
                 active_target: str | None = None, observer_state: Callable[[], dict] | None = None) -> None:
        self._conn = conn
        self.viewport = viewport
        self._active = active_target
        self._observer_state = observer_state
        self._sessions: dict[str, str] = {}
        self._worlds: dict[str, int] = {}

    # --- tab ---

    def _targets(self) -> list[Tab]:
        infos = self._conn.call("Target.getTargets").get("targetInfos", [])
        return [Tab(target_id=i["targetId"], url=i.get("url", ""), title=i.get("title", ""),
                    opener=i.get("openerId")) for i in infos if i.get("type") == "page"]

    def tabs(self) -> list[Tab]:
        tabs = self._targets()
        if not tabs:
            created = self._conn.call("Target.createTarget", {"url": "about:blank"})
            self._active = created["targetId"]
            tabs = self._targets()
        ids = {t.target_id for t in tabs}
        if self._active not in ids:
            self._active = tabs[-1].target_id
        for tab in tabs:
            tab.active = tab.target_id == self._active
        return tabs

    @property
    def active_target(self) -> str | None:
        return self._active

    def _tab(self, tab_id: str | None) -> Tab:
        tabs = self.tabs()
        if not tab_id:
            return next(t for t in tabs if t.active)
        wanted = str(tab_id).lower()
        for tab in tabs:
            if tab.tab_id == wanted or tab.target_id.lower() == wanted:
                return tab
        raise BrowserError("bad_input", f"Không có tab {tab_id}; gọi list_tabs.")

    def _session(self, target_id: str) -> str:
        sid = self._sessions.get(target_id)
        if sid:
            return sid
        try:
            sid = self._conn.call("Target.attachToTarget", {"targetId": target_id, "flatten": True})["sessionId"]
        except CDPError as exc:
            raise BrowserError("computer_session_lost", f"Không mở được tab: {exc}") from None
        self._sessions[target_id] = sid
        self._conn.call("Page.enable", session_id=sid)
        self._conn.call("DOM.enable", session_id=sid)
        return sid

    def _world(self, sid: str) -> int:
        """Execution context riêng (isolated world): script của trang không sửa được hàm của cAI."""
        cached = self._worlds.get(sid)
        if cached:
            return cached
        frame = self._conn.call("Page.getFrameTree", session_id=sid)["frameTree"]["frame"]["id"]
        ctx = self._conn.call("Page.createIsolatedWorld", {"frameId": frame, "worldName": "cai",
                                                           "grantUniveralAccess": False}, session_id=sid)
        self._worlds[sid] = ctx["executionContextId"]
        return self._worlds[sid]

    def _evaluate(self, sid: str, expression: str) -> Any:
        for attempt in range(2):
            try:
                result = self._conn.call("Runtime.evaluate", {"expression": expression, "returnByValue": True,
                                                              "contextId": self._world(sid)}, session_id=sid)
                return (result.get("result") or {}).get("value")
            except CDPError:
                self._worlds.pop(sid, None)  # context mất sau điều hướng: tạo lại một lần
                if attempt:
                    raise
        return None

    # --- phần tử ---

    def _resolve_ref(self, sid: str, ref: str) -> tuple[int, str]:
        match = re.fullmatch(r"ref_(\d+)", str(ref).strip())
        if not match:
            raise BrowserError("bad_input", f"ref không hợp lệ: {str(ref)[:40]}")
        backend = int(match.group(1))
        try:
            obj = self._conn.call("DOM.resolveNode", {"backendNodeId": backend, "executionContextId": self._world(sid)},
                                  session_id=sid)["object"]
        except CDPError:
            try:
                obj = self._conn.call("DOM.resolveNode", {"backendNodeId": backend}, session_id=sid)["object"]
            except CDPError:
                raise StaleRef(ref) from None
        object_id = obj.get("objectId")
        if not object_id:
            raise StaleRef(ref)
        # Node của trang cũ có thể còn trong bộ nhớ sau điều hướng: chỉ nhận node còn gắn vào trang hiện tại.
        try:
            connected = self._conn.call("Runtime.callFunctionOn", {
                "objectId": object_id, "functionDeclaration": "function() { return this.isConnected; }",
                "returnByValue": True}, session_id=sid)
        except CDPError:
            raise StaleRef(ref) from None
        if (connected.get("result") or {}).get("value") is not True:
            raise StaleRef(ref)
        return backend, object_id

    def _node_at(self, sid: str, x: int, y: int) -> tuple[int, str] | None:
        try:
            node = self._conn.call("DOM.getNodeForLocation", {"x": x, "y": y, "includeUserAgentShadowDOM": False,
                                                              "ignorePointerEventsNone": True}, session_id=sid)
        except CDPError:
            return None
        backend = node.get("backendNodeId")
        if not backend:
            return None
        try:
            obj = self._conn.call("DOM.resolveNode", {"backendNodeId": backend}, session_id=sid)["object"]
        except CDPError:
            return None
        return backend, obj["objectId"]

    def _describe(self, sid: str, object_id: str, backend: int | None) -> ElementInfo | None:
        try:
            result = self._conn.call("Runtime.callFunctionOn", {"objectId": object_id, "functionDeclaration": _DESCRIBE_JS,
                                                                "returnByValue": True}, session_id=sid)
        except CDPError:
            return None
        return ElementInfo.from_js((result.get("result") or {}).get("value"), backend)

    def _focused(self, sid: str) -> ElementInfo | None:
        try:
            result = self._conn.call("Runtime.evaluate", {"expression": _FOCUSED_JS, "contextId": self._world(sid)},
                                     session_id=sid)
        except CDPError:
            return None
        obj = result.get("result") or {}
        if obj.get("subtype") == "null" or not obj.get("objectId"):
            return None
        return self._describe(sid, obj["objectId"], None)

    def _point_of(self, sid: str, target: Any) -> tuple[int, int, int | None, str | None]:
        """(x, y, backendNodeId, objectId) của một Target `{type: ref|coordinate}`."""
        if not isinstance(target, dict):
            raise BrowserError("bad_input", "target phải là {type: ref, ref} hoặc {type: coordinate, x, y}")
        if target.get("type") == "coordinate" or ("x" in target and "y" in target and "ref" not in target):
            x, y = int(round(float(target.get("x")))), int(round(float(target.get("y"))))
            width, height = self.viewport
            if not (0 <= x < width and 0 <= y < height):
                raise BrowserError("bad_input", f"Toạ độ ngoài viewport {width}x{height}")
            found = self._node_at(sid, x, y)
            return x, y, found[0] if found else None, found[1] if found else None
        ref = target.get("ref")
        backend, object_id = self._resolve_ref(sid, str(ref))
        try:
            self._conn.call("DOM.scrollIntoViewIfNeeded", {"backendNodeId": backend}, session_id=sid)
            quads = self._conn.call("DOM.getContentQuads", {"backendNodeId": backend}, session_id=sid).get("quads")
        except CDPError:
            raise StaleRef(str(ref)) from None
        if not quads:
            raise BrowserError("not_visible", f"{ref} không hiển thị trên màn hình (bị ẩn hoặc kích thước 0).")
        quad = quads[0]
        x = int(sum(quad[0::2]) / 4)
        y = int(sum(quad[1::2]) / 4)
        return x, y, backend, object_id

    # --- kiểm tra trước khi phân loại ---

    def inspect(self, member: str, args: dict) -> Inspection:
        tab = self._tab(args.get("tab_id"))
        info = Inspection(url=tab.url, title=tab.title)
        state = self._observer_state() if self._observer_state else {}
        for dialog in state.get("dialogs", []):
            if dialog.get("target_id") == tab.target_id:
                info.dialog = dialog
        if member in ("navigate", "new_tab", "list_tabs", "switch_tab", "close_tab", "wait", "handle_dialog",
                      "screenshot", "zoom", "get_page_text", "read_page", "find"):
            return info
        sid = self._session(tab.target_id)
        if member in ("type", "key"):
            info.focused = self._focused(sid)
            return info
        target = args.get("target")
        if member == "left_click_drag":
            target = args.get("target")
        if target is None:
            return info
        try:
            x, y, backend, object_id = self._point_of(sid, target)
        except BrowserError:
            return info  # lỗi ref/toạ độ báo ở bước chạy
        info.point = (x, y)
        if object_id:
            info.target = self._describe(sid, object_id, backend)
        if member in ("form_input",):
            info.focused = info.target
        return info

    # --- chạy ---

    def run(self, member: str, args: dict, *, upload: list[dict] | None = None) -> ActionResult:
        before = {t.target_id for t in self.tabs()}
        handler = getattr(self, f"_m_{member}", None)
        if handler is None:
            raise BrowserError("bad_input", f"member không hỗ trợ: {member}")
        if member == "file_upload":
            result = handler(args, upload or [])
        else:
            result = handler(args)
        return self._finish(result, before)

    def _finish(self, result: ActionResult, before: set[str]) -> ActionResult:
        tabs = self.tabs()
        opened = [t for t in tabs if t.target_id not in before]
        for tab in opened:
            result.state_changes.append({"type": "tab_opened", "tab_id": tab.tab_id, "url": tab.url[:500]})
        popup = next((t for t in opened if t.opener == self._active), None)
        if popup is not None:
            self._active = popup.target_id
            tabs = self.tabs()
        active = next(t for t in tabs if t.active)
        result.tabs = [t.to_json() for t in tabs]
        result.url, result.title = active.url, active.title
        result.active_target = self._active
        return result

    def _settle(self, sid: str, *, navigation: bool = False) -> None:
        time.sleep(SETTLE_SECONDS)
        deadline = time.monotonic() + (LOAD_TIMEOUT if navigation else 5.0)
        while time.monotonic() < deadline:
            try:
                state = self._evaluate(sid, "document.readyState")
            except CDPError:
                state = None
            if state == "complete":
                return
            time.sleep(0.2)

    def _active_sid(self, args: dict) -> tuple[Tab, str]:
        tab = self._tab(args.get("tab_id"))
        return tab, self._session(tab.target_id)

    def _dialog_note(self, event: dict) -> ActionResult:
        params = event.get("params") or {}
        kind = params.get("type", "dialog")
        message = str(params.get("message", ""))[:500]
        if kind in ("alert", "beforeunload"):
            return ActionResult(text=f"Trang hiện hộp thoại {kind}: \"{message}\" (đã tự đồng ý).")
        return ActionResult(text=f"Trang mở hộp thoại {kind}: \"{message}\". Trả lời bằng handle_dialog "
                                 "(accept=true để đồng ý, false để huỷ).")

    def _mouse(self, sid: str, kind: str, x: int, y: int, *, button: str = "none", clicks: int = 0,
               modifiers: int = 0, delta: tuple[float, float] | None = None) -> None:
        params: dict[str, Any] = {"type": kind, "x": x, "y": y, "modifiers": modifiers}
        if kind in ("mousePressed", "mouseReleased"):
            params.update(button=button, clickCount=clicks, buttons=1 if button == "left" else 2)
        if delta is not None:
            params.update(deltaX=delta[0], deltaY=delta[1])
        self._conn.call("Input.dispatchMouseEvent", params, session_id=sid, timeout=15, abort_on=DIALOG_EVENTS)

    def _click(self, args: dict, *, button: str, clicks: int) -> ActionResult:
        _tab, sid = self._active_sid(args)
        x, y, _backend, _obj = self._point_of(sid, args.get("target"))
        modifiers = _modifier_mask(args.get("modifiers"))
        try:
            self._mouse(sid, "mouseMoved", x, y, modifiers=modifiers)
            for count in range(1, clicks + 1):
                self._mouse(sid, "mousePressed", x, y, button=button, clicks=count, modifiers=modifiers)
                self._mouse(sid, "mouseReleased", x, y, button=button, clicks=count, modifiers=modifiers)
        except CDPAborted as exc:
            return self._dialog_note(exc.event)
        self._settle(sid)
        target = args.get("target") or {}
        where = target.get("ref") if isinstance(target, dict) and target.get("ref") else f"({x}, {y})"
        return ActionResult(text=f"Đã bấm {where}.")

    def _m_left_click(self, args: dict) -> ActionResult:
        return self._click(args, button="left", clicks=1)

    def _m_right_click(self, args: dict) -> ActionResult:
        return self._click(args, button="right", clicks=1)

    def _m_middle_click(self, args: dict) -> ActionResult:
        return self._click(args, button="middle", clicks=1)

    def _m_double_click(self, args: dict) -> ActionResult:
        return self._click(args, button="left", clicks=2)

    def _m_triple_click(self, args: dict) -> ActionResult:
        return self._click(args, button="left", clicks=3)

    def _m_hover(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        x, y, _b, _o = self._point_of(sid, args.get("target"))
        self._mouse(sid, "mouseMoved", x, y)
        time.sleep(0.2)
        return ActionResult(text=f"Đã di chuột tới ({x}, {y}).")

    _m_mouse_move = _m_hover

    def _m_left_click_drag(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        sx, sy, _b, _o = self._point_of(sid, args.get("from"))
        ex, ey, _b2, _o2 = self._point_of(sid, args.get("target"))
        try:
            self._mouse(sid, "mouseMoved", sx, sy)
            self._mouse(sid, "mousePressed", sx, sy, button="left", clicks=1)
            for step in range(1, 6):
                self._mouse(sid, "mouseMoved", sx + (ex - sx) * step // 5, sy + (ey - sy) * step // 5)
            self._mouse(sid, "mouseReleased", ex, ey, button="left", clicks=1)
        except CDPAborted as exc:
            return self._dialog_note(exc.event)
        self._settle(sid)
        return ActionResult(text=f"Đã kéo từ ({sx}, {sy}) tới ({ex}, {ey}).")

    def _m_scroll(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        direction = str(args.get("scroll_direction", "down"))
        amount = max(1, min(int(args.get("scroll_amount") or 3), 10))
        deltas = {"down": (0, 100), "up": (0, -100), "right": (100, 0), "left": (-100, 0)}
        if direction not in deltas:
            raise BrowserError("bad_input", "scroll_direction phải là up/down/left/right")
        target = args.get("target") or {"type": "coordinate", "x": self.viewport[0] // 2, "y": self.viewport[1] // 2}
        x, y, _b, _o = self._point_of(sid, target)
        dx, dy = deltas[direction]
        self._mouse(sid, "mouseWheel", x, y, delta=(dx * amount, dy * amount))
        time.sleep(0.3)
        return ActionResult(text=f"Đã cuộn {direction} {amount}.")

    def _m_scroll_to(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        self._point_of(sid, args.get("target"))  # scrollIntoViewIfNeeded
        time.sleep(0.2)
        return ActionResult(text="Đã cuộn tới phần tử.")

    def _m_type(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        text = str(args.get("text", ""))
        if len(text) > 5000:
            raise BrowserError("bad_input", "text tối đa 5000 ký tự")
        self._conn.call("Input.insertText", {"text": text}, session_id=sid, abort_on=DIALOG_EVENTS)
        return ActionResult(text=f"Đã gõ {len(text)} ký tự.")

    def _m_key(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        sequence = [part for part in str(args.get("text", "")).split() if part]
        if not sequence:
            raise BrowserError("bad_input", "text của key rỗng")
        repeat = max(1, min(int(args.get("repeat") or 1), 100))
        try:
            for _ in range(repeat):
                for chord in sequence:
                    self._press(sid, chord)
        except CDPAborted as exc:
            return self._dialog_note(exc.event)
        self._settle(sid)
        return ActionResult(text=f"Đã nhấn {' '.join(sequence)}" + (f" ×{repeat}" if repeat > 1 else "") + ".")

    def _press(self, sid: str, chord: str) -> None:
        parts = [p for p in chord.split("+") if p]
        if not parts:
            raise BrowserError("bad_input", "phím rỗng")
        mask = 0
        for part in parts[:-1]:
            bit = _MODIFIERS.get(part.lower())
            if bit is None:
                raise BrowserError("bad_input", f"phím bổ trợ không hỗ trợ: {part[:20]}")
            mask |= bit
        name = parts[-1]
        if name.lower() in _MODIFIERS and len(parts) == 1:
            key, code, vk = _MOD_KEYS[_MODIFIERS[name.lower()]]
            text = ""
        elif name.lower() in _KEYS:
            key, code, vk, text = _KEYS[name.lower()]
        elif len(name) == 1:
            key = name
            upper = name.upper()
            code = f"Key{upper}" if upper.isalpha() and upper.isascii() else (f"Digit{name}" if name.isdigit() else "")
            vk = ord(upper) if upper.isascii() else 0
            text = name
        else:
            raise BrowserError("bad_input", f"phím không hỗ trợ: {name[:20]}")
        if mask & ~8:  # ctrl/alt/meta: phím tắt, không sinh ký tự
            text = ""
        for bit, (mkey, mcode, mvk) in _MOD_KEYS.items():
            if mask & bit:
                self._conn.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": mkey, "code": mcode,
                                                           "windowsVirtualKeyCode": mvk, "modifiers": mask},
                                session_id=sid)
        down: dict[str, Any] = {"type": "keyDown" if text else "rawKeyDown", "key": key, "code": code,
                                "windowsVirtualKeyCode": vk, "modifiers": mask}
        if text:
            down.update(text=text, unmodifiedText=text)
        self._conn.call("Input.dispatchKeyEvent", down, session_id=sid, abort_on=DIALOG_EVENTS)
        self._conn.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code,
                                                   "windowsVirtualKeyCode": vk, "modifiers": mask},
                        session_id=sid, abort_on=DIALOG_EVENTS)
        for bit, (mkey, mcode, mvk) in reversed(list(_MOD_KEYS.items())):
            if mask & bit:
                self._conn.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": mkey, "code": mcode,
                                                           "windowsVirtualKeyCode": mvk}, session_id=sid)

    def _m_wait(self, args: dict) -> ActionResult:
        duration = max(0.0, min(float(args.get("duration") or 1), 30.0))
        time.sleep(duration)
        return ActionResult(text=f"Đã chờ {duration:g} giây.")

    def _m_navigate(self, args: dict) -> ActionResult:
        tab, sid = self._active_sid(args)
        url = str(args.get("url", "")).strip()
        if url in ("back", "forward"):
            history = self._conn.call("Page.getNavigationHistory", session_id=sid)
            index = history["currentIndex"] + (-1 if url == "back" else 1)
            entries = history.get("entries", [])
            if not 0 <= index < len(entries):
                return ActionResult(text=f"Không có trang để {url}.", is_error=True, error_code="bad_input")
            self._conn.call("Page.navigateToHistoryEntry", {"entryId": entries[index]["id"]}, session_id=sid)
        elif url == "reload":
            self._conn.call("Page.reload", session_id=sid)
        else:
            result = self._conn.call("Page.navigate", {"url": url}, session_id=sid, timeout=LOAD_TIMEOUT + 5)
            if result.get("errorText"):
                self._settle(sid)
                return ActionResult(text=f"Không mở được {url}: {result['errorText']}", is_error=True,
                                    error_code="navigation_failed")
        self._worlds.pop(sid, None)
        self._settle(sid, navigation=True)
        current = self._tab(tab.tab_id)
        return ActionResult(text=f"Đã mở {current.url} ({current.title or 'không tiêu đề'}).")

    def _m_screenshot(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        return ActionResult(text="Ảnh chụp màn hình.", images=[self.capture(sid)])

    def capture(self, sid: str | None = None, *, quality: int = 80, clip: dict | None = None) -> bytes:
        if sid is None:
            _tab, sid = self._active_sid({})
        params: dict[str, Any] = {"format": "jpeg", "quality": quality, "fromSurface": True}
        if clip:
            params["clip"] = clip
        data = self._conn.call("Page.captureScreenshot", params, session_id=sid, timeout=20)["data"]
        return base64.b64decode(data)

    def _m_zoom(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        region = args.get("region")
        if not isinstance(region, (list, tuple)) or len(region) != 4:
            raise BrowserError("bad_input", "region phải là [x0, y0, x1, y1]")
        x0, y0, x1, y1 = (float(v) for v in region)
        width, height = abs(x1 - x0), abs(y1 - y0)
        if width < 4 or height < 4:
            raise BrowserError("bad_input", "vùng zoom quá nhỏ")
        scale = min(self.viewport[0] / width, self.viewport[1] / height, 8.0)
        clip = {"x": min(x0, x1), "y": min(y0, y1), "width": width, "height": height, "scale": scale}
        return ActionResult(text="Ảnh phóng to.", images=[self.capture(sid, clip=clip)])

    def _ax_nodes(self, sid: str, depth: int | None = None) -> list[dict]:
        params = {"depth": depth} if depth else {}
        return self._conn.call("Accessibility.getFullAXTree", params, session_id=sid, timeout=30).get("nodes", [])

    def _m_read_page(self, args: dict) -> ActionResult:
        tab, sid = self._active_sid(args)
        mode = str(args.get("filter") or "interactive")
        if mode not in ("interactive", "all"):
            raise BrowserError("bad_input", "filter phải là interactive hoặc all")
        depth = max(1, min(int(args.get("depth") or 15), 60))
        nodes = self._ax_nodes(sid)
        root_ref = args.get("ref")
        text = render_ax_tree(nodes, mode=mode, depth=depth, root_backend=_ref_number(root_ref) if root_ref else None)
        if root_ref and text is None:
            raise StaleRef(str(root_ref))
        header = f"Trang: {tab.title or '(không tiêu đề)'} — {tab.url}\n"
        return ActionResult(text=header + (text or "(trang trống)"))

    def _m_find(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        query = str(args.get("query", "")).strip()
        if not query:
            raise BrowserError("bad_input", "query rỗng")
        lines = find_ax_nodes(self._ax_nodes(sid), query)
        if not lines:
            return ActionResult(text=f"Không tìm thấy phần tử khớp \"{query[:80]}\".")
        return ActionResult(text="\n".join(lines))

    def _m_get_page_text(self, args: dict) -> ActionResult:
        tab, sid = self._active_sid(args)
        text = self._evaluate(sid, "document.body ? document.body.innerText : ''") or ""
        if len(text) > MAX_TEXT_CHARS:
            text = text[:MAX_TEXT_CHARS] + f"\n… (đã cắt, trang dài {len(text)} ký tự)"
        return ActionResult(text=f"Trang: {tab.title} — {tab.url}\n{text}")

    def _m_form_input(self, args: dict) -> ActionResult:
        _tab, sid = self._active_sid(args)
        target = args.get("target") or {}
        if not isinstance(target, dict) or not target.get("ref"):
            raise BrowserError("bad_input", "form_input cần target dạng ref")
        _backend, object_id = self._resolve_ref(sid, str(target["ref"]))
        result = self._conn.call("Runtime.callFunctionOn", {"objectId": object_id, "functionDeclaration": _FORM_INPUT_JS,
                                                            "arguments": [{"value": args.get("value")}],
                                                            "returnByValue": True}, session_id=sid,
                                 abort_on=DIALOG_EVENTS)
        value = (result.get("result") or {}).get("value") or {}
        if not value.get("ok"):
            options = value.get("options")
            extra = f" Lựa chọn có: {', '.join(options)}" if options else ""
            return ActionResult(text=f"{value.get('error', 'Không đặt được giá trị')}.{extra}", is_error=True,
                                error_code="bad_input")
        time.sleep(0.15)
        return ActionResult(text=f"Đã đặt {target['ref']} = {json.dumps(value.get('value'), ensure_ascii=False)}.")

    def _m_file_upload(self, args: dict, upload: list[dict]) -> ActionResult:
        _tab, sid = self._active_sid(args)
        target = args.get("target") or {}
        if not isinstance(target, dict) or not target.get("ref"):
            raise BrowserError("bad_input", "file_upload cần target dạng ref của ô file")
        if not upload:
            raise BrowserError("bad_input", "Không có file để tải lên")
        _backend, object_id = self._resolve_ref(sid, str(target["ref"]))
        payload = [{"name": f["name"], "type": f.get("mime") or "", "data": base64.b64encode(f["content"]).decode()}
                   for f in upload]
        result = self._conn.call("Runtime.callFunctionOn", {"objectId": object_id, "functionDeclaration": _UPLOAD_JS,
                                                            "arguments": [{"value": payload}], "returnByValue": True},
                                 session_id=sid, timeout=60)
        value = (result.get("result") or {}).get("value") or {}
        if not value.get("ok"):
            return ActionResult(text=value.get("error", "Không tải lên được"), is_error=True, error_code="bad_input")
        return ActionResult(text=f"Đã chọn {value.get('count')} file cho {target['ref']}: "
                                 + ", ".join(f["name"] for f in upload) + ".")

    def _m_new_tab(self, args: dict) -> ActionResult:
        created = self._conn.call("Target.createTarget", {"url": "about:blank"})
        self._active = created["targetId"]
        return ActionResult(text="Đã mở tab mới.")

    def _m_list_tabs(self, args: dict) -> ActionResult:
        return ActionResult(text="")

    def _m_switch_tab(self, args: dict) -> ActionResult:
        tab = self._tab(args.get("tab_id"))
        self._conn.call("Target.activateTarget", {"targetId": tab.target_id})
        self._active = tab.target_id
        return ActionResult(text="")

    def _m_close_tab(self, args: dict) -> ActionResult:
        tab = self._tab(args.get("tab_id"))
        self._conn.call("Target.closeTarget", {"targetId": tab.target_id})
        self._sessions.pop(tab.target_id, None)
        if self._active == tab.target_id:
            self._active = None
        time.sleep(0.2)
        return ActionResult(text="")

    def _m_handle_dialog(self, args: dict) -> ActionResult:
        tab, sid = self._active_sid(args)
        params: dict[str, Any] = {"accept": bool(args.get("accept"))}
        if args.get("prompt_text") is not None:
            params["promptText"] = str(args["prompt_text"])[:1000]
        try:
            self._conn.call("Page.handleJavaScriptDialog", params, session_id=sid)
        except CDPError:
            return ActionResult(text="Không có hộp thoại nào đang mở.", is_error=True, error_code="bad_input")
        self._settle(sid)
        return ActionResult(text="Đã " + ("đồng ý" if params["accept"] else "huỷ") + " hộp thoại.")

    def element_rect(self, args: dict) -> list[float] | None:
        """Khung phần tử đích (toạ độ viewport) cho ảnh trong thẻ duyệt."""
        try:
            _tab, sid = self._active_sid(args)
            target = args.get("target")
            if not isinstance(target, dict):
                return None
            if target.get("ref"):
                backend, object_id = self._resolve_ref(sid, str(target["ref"]))
                info = self._describe(sid, object_id, backend)
                return info.rect if info else None
            x, y = int(target.get("x", 0)), int(target.get("y", 0))
            return [x - 12, y - 12, 24, 24]
        except (BrowserError, CDPError, TypeError, ValueError):
            return None


def _ref_number(ref: Any) -> int | None:
    match = re.fullmatch(r"ref_(\d+)", str(ref or "").strip())
    return int(match.group(1)) if match else None


def _modifier_mask(text: Any) -> int:
    mask = 0
    for part in str(text or "").split("+"):
        bit = _MODIFIERS.get(part.strip().lower())
        if bit:
            mask |= bit
    return mask


def _ax_value(node: dict, key: str) -> str:
    value = (node.get(key) or {}).get("value")
    return "" if value is None else str(value)


def _ax_props(node: dict) -> dict[str, Any]:
    return {p.get("name"): (p.get("value") or {}).get("value") for p in node.get("properties") or []}


def _ax_line(node: dict, indent: int, *, with_ref: bool) -> str | None:
    role = _ax_value(node, "role")
    name = _ax_value(node, "name").strip().replace("\n", " ")
    if len(name) > 160:
        name = name[:157] + "…"
    if role == "StaticText":
        return ("  " * indent + name) if name else None
    if role in SKIP_ROLES or not role:
        return None
    parts = [f'{role} "{name}"' if name else role]
    value = _ax_value(node, "value").strip()
    if value and role in ("textbox", "searchbox", "combobox", "spinbutton", "slider", "textarea"):
        parts.append(f'value="{value[:80]}"')
    props = _ax_props(node)
    for flag in ("checked", "pressed", "expanded", "selected"):
        if props.get(flag) not in (None, False, "false"):
            parts.append(f"{flag}={props[flag]}")
    if props.get("disabled"):
        parts.append("disabled")
    if props.get("required"):
        parts.append("required")
    if props.get("focused"):
        parts.append("focused")
    backend = node.get("backendDOMNodeId")
    if with_ref and backend:
        parts.append(f"[ref_{backend}]")
    return "  " * indent + " ".join(parts)


def render_ax_tree(nodes: list[dict], *, mode: str = "interactive", depth: int = 15,
                   root_backend: int | None = None) -> str | None:
    """Cây accessibility dạng chữ: `role "tên" [ref_N]`. `interactive`: chỉ phần tử tương tác và tiêu đề/ngữ cảnh."""
    by_id = {node["nodeId"]: node for node in nodes}
    if not nodes:
        return ""
    if root_backend is not None:
        root = next((n for n in nodes if n.get("backendDOMNodeId") == root_backend), None)
        if root is None:
            return None
    else:
        child_ids = {c for n in nodes for c in n.get("childIds") or []}
        root = next((n for n in nodes if n["nodeId"] not in child_ids), nodes[0])
    lines: list[str] = []
    size = 0
    truncated = False

    def walk(node: dict, level: int, shown_depth: int) -> None:
        nonlocal size, truncated
        if truncated or shown_depth > depth:
            return
        role = _ax_value(node, "role")
        ignored = node.get("ignored")
        show = False
        if not ignored:
            if mode == "all":
                show = role not in SKIP_ROLES
            else:
                show = role in INTERACTIVE_ROLES or role in ("heading", "dialog", "alertdialog", "alert")
        next_level = level
        if show:
            line = _ax_line(node, level, with_ref=role in INTERACTIVE_ROLES or mode == "all")
            if line:
                if size + len(line) > MAX_READ_CHARS:
                    truncated = True
                    return
                lines.append(line)
                size += len(line) + 1
                next_level = level + 1
        for child in node.get("childIds") or []:
            if child in by_id:
                walk(by_id[child], next_level, shown_depth + 1)

    walk(root, 0, 0)
    if truncated:
        lines.append("… (đã cắt; dùng find hoặc read_page với ref để xem một phần)")
    return "\n".join(lines)


def find_ax_nodes(nodes: list[dict], query: str) -> list[str]:
    tokens = [t for t in _norm(query).split() if t]
    scored: list[tuple[int, int, str]] = []
    for index, node in enumerate(nodes):
        if node.get("ignored") or not node.get("backendDOMNodeId"):
            continue
        role = _ax_value(node, "role")
        if role in SKIP_ROLES or role == "StaticText":
            continue
        haystack = _norm(" ".join([role, _ax_value(node, "name"), _ax_value(node, "value"),
                                   _ax_value(node, "description")]))
        hits = sum(1 for t in tokens if t in haystack)
        if hits == len(tokens):
            bonus = 1 if role in INTERACTIVE_ROLES else 0
            line = _ax_line(node, 0, with_ref=True)
            if line:
                scored.append((-(hits + bonus), index, line))
    scored.sort()
    return [line for _s, _i, line in scored[:MAX_FIND]]
