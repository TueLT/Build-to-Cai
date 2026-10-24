"""Đăng nhập riêng (Spec 171 §3–§4): đọc ô đăng nhập của trang và gõ giá trị người dùng nhập, ngoài model.

Chỉ API gọi (người dùng đang có thẻ đăng nhập mở); model không thấy gì ở đây. `read_fields` trả nhãn và loại ô — không
bao giờ đọc giá trị. `fill` gõ từng giá trị vào đúng ô (focus + `Input.insertText`, như người gõ nên khung React/Vue
nhận đủ sự kiện), tuỳ chọn gửi form (`requestSubmit`, hoặc Enter khi ô không nằm trong form). Giá trị chỉ ở trong bộ
nhớ của lời gọi: không log, không trace, không ảnh chụp.
"""

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from computer.browser import BrowserDriver, BrowserError
from computer.cdp import CDPError

FieldKind = Literal["username", "password", "code", "other"]
MAX_FIELDS = 8
MAX_VALUE_CHARS = 512

# Chạy trong isolated world: script của trang không sửa được hàm DOM của cAI.
_FIELDS_JS = r"""
(() => {
  const visible = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !el.disabled; };
  const ok = ['', 'text', 'email', 'password', 'tel', 'number'];
  return [...document.querySelectorAll('input')].filter(el => ok.includes((el.type || '').toLowerCase()) && visible(el))
    .slice(0, 8);
})()
"""

_DESCRIBE_JS = r"""
function() {
  const el = this;
  const text = s => (s || '').replace(/\s+/g, ' ').trim();
  let label = text(el.getAttribute('aria-label'));
  if (!label && el.labels && el.labels.length) label = text(el.labels[0].innerText);
  if (!label) { const by = el.getAttribute('aria-labelledby');
    if (by) label = text(by.split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' ')); }
  if (!label) label = text(el.placeholder) || text(el.name) || text(el.id);
  const type = (el.type || '').toLowerCase();
  const auto = (el.autocomplete || '').toLowerCase();
  const hint = (label + ' ' + (el.name || '') + ' ' + (el.id || '')).toLowerCase();
  let kind = 'other';
  if (type === 'password' || /current-password|new-password/.test(auto)) kind = 'password';
  else if (auto.includes('one-time-code') || /otp|\bcode\b|mã xác|mã otp|verification/.test(hint)) kind = 'code';
  else if (type === 'email' || /username|email/.test(auto) || /user|email|login|account|tài khoản|tên đăng nhập|số điện thoại|phone/.test(hint)) kind = 'username';
  return {label: label.slice(0, 80), kind, connected: el.isConnected};
}
"""

_CLEAR_JS = r"""
function() { this.focus(); if (typeof this.select === 'function') this.select(); return document.activeElement === this; }
"""

_SUBMIT_JS = r"""
function() {
  const form = this.form;
  if (!form) return false;
  if (typeof form.requestSubmit === 'function') form.requestSubmit(); else form.submit();
  return true;
}
"""


@dataclass(frozen=True)
class SignInField:
    field_id: str
    label: str
    kind: FieldKind

    def to_json(self) -> dict[str, str]:
        return {"field_id": self.field_id, "label": self.label, "kind": self.kind}


@dataclass(frozen=True)
class PageFields:
    url: str
    origin: str
    fields: list[SignInField]


def origin_of(url: str) -> str:
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    return f"{parts.scheme}://{parts.hostname.lower()}{port}"


def _node_id(field_id: str) -> int:
    if not field_id.startswith("f_") or not field_id[2:].isdigit():
        raise BrowserError("bad_input", "Ô không hợp lệ; làm mới danh sách ô.")
    return int(field_id[2:])


def _describe(driver: BrowserDriver, sid: str, object_id: str) -> dict:
    result = driver._conn.call("Runtime.callFunctionOn", {"objectId": object_id, "functionDeclaration": _DESCRIBE_JS,
                                                          "returnByValue": True}, session_id=sid)
    return (result.get("result") or {}).get("value") or {}


def read_fields(driver: BrowserDriver) -> PageFields:
    """Ô đăng nhập nhìn thấy trên tab đang dùng: nhãn và loại, không giá trị."""
    tab, sid = driver._active_sid({})
    try:
        listing = driver._conn.call("Runtime.evaluate", {"expression": _FIELDS_JS, "contextId": driver._world(sid)},
                                    session_id=sid)
        array_id = (listing.get("result") or {}).get("objectId")
        fields: list[SignInField] = []
        if array_id:
            properties = driver._conn.call("Runtime.getProperties", {"objectId": array_id, "ownProperties": True},
                                           session_id=sid).get("result", [])
            for prop in properties:
                if not str(prop.get("name", "")).isdigit():
                    continue
                object_id = (prop.get("value") or {}).get("objectId")
                if not object_id:
                    continue
                node = driver._conn.call("DOM.describeNode", {"objectId": object_id}, session_id=sid)["node"]
                info = _describe(driver, sid, object_id)
                fields.append(SignInField(field_id=f"f_{node['backendNodeId']}", label=str(info.get("label") or ""),
                                          kind=info.get("kind") if info.get("kind") in
                                          ("username", "password", "code", "other") else "other"))
    except CDPError as exc:
        raise BrowserError("computer_session_lost", f"Không đọc được trang: {exc}") from None
    return PageFields(url=tab.url, origin=origin_of(tab.url), fields=fields[:MAX_FIELDS])


def fill(driver: BrowserDriver, values: dict[str, str], *, submit: bool, expected_origin: str) -> int:
    """Gõ giá trị vào từng ô (theo `field_id` của `read_fields`); trả số ô đã gõ. Trang đã sang origin khác → lỗi."""
    if not values:
        raise BrowserError("bad_input", "Chưa có giá trị nào để điền.")
    if len(values) > MAX_FIELDS or any(len(value) > MAX_VALUE_CHARS for value in values.values()):
        raise BrowserError("bad_input", "Quá nhiều ô hoặc giá trị quá dài.")
    tab, sid = driver._active_sid({})
    if origin_of(tab.url) != expected_origin:
        raise BrowserError("page_changed", "Trang đã đổi; làm mới danh sách ô.")
    last_object: str | None = None
    try:
        for field_id, value in values.items():
            backend = _node_id(field_id)
            try:
                obj = driver._conn.call("DOM.resolveNode", {"backendNodeId": backend,
                                                            "executionContextId": driver._world(sid)},
                                        session_id=sid)["object"]
            except CDPError:
                raise BrowserError("page_changed", "Ô không còn trên trang; làm mới danh sách ô.") from None
            object_id = obj.get("objectId")
            if not object_id or not _describe(driver, sid, object_id).get("connected"):
                raise BrowserError("page_changed", "Ô không còn trên trang; làm mới danh sách ô.")
            focused = driver._conn.call("Runtime.callFunctionOn", {"objectId": object_id,
                                                                   "functionDeclaration": _CLEAR_JS,
                                                                   "returnByValue": True}, session_id=sid)
            if (focused.get("result") or {}).get("value") is not True:
                raise BrowserError("bad_input", "Không chọn được ô để điền.")
            # Ô trống: Delete xoá phần đã chọn trước khi gõ (giá trị cũ, nếu có).
            for kind in ("keyDown", "keyUp"):
                driver._conn.call("Input.dispatchKeyEvent", {"type": kind, "key": "Delete", "code": "Delete",
                                                             "windowsVirtualKeyCode": 46}, session_id=sid)
            driver._conn.call("Input.insertText", {"text": value}, session_id=sid)
            last_object = object_id
        if submit and last_object is not None:
            sent = driver._conn.call("Runtime.callFunctionOn", {"objectId": last_object,
                                                                "functionDeclaration": _SUBMIT_JS,
                                                                "returnByValue": True}, session_id=sid)
            if (sent.get("result") or {}).get("value") is not True:
                for kind in ("keyDown", "keyUp"):
                    driver._conn.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter",
                                                                 "windowsVirtualKeyCode": 13, "text": "\r"},
                                      session_id=sid)
            driver._settle(sid, navigation=True)
    except CDPError as exc:
        raise BrowserError("computer_session_lost", f"Không điền được: {type(exc).__name__}") from None
    return len(values)


def saved_values(fields: list[SignInField], username: str, password: str) -> dict[str, str]:
    """Giá trị của mật khẩu đã lưu cho các ô trên trang: tài khoản vào ô tài khoản đầu tiên, mật khẩu vào ô mật khẩu
    đầu tiên (trang đăng nhập nhiều bước chỉ có một trong hai)."""
    out: dict[str, str] = {}
    user = next((f for f in fields if f.kind == "username"), None)
    secret = next((f for f in fields if f.kind == "password"), None)
    if user is not None:
        out[user.field_id] = username
    if secret is not None:
        out[secret.field_id] = password
    return out
