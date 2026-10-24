"""Phân loại hành động máy tính trước mỗi call (Spec 172 §1–§2).

Hàm thuần: đầu vào là member, đối số, thông tin DOM thật của phần tử đích/đang focus (`browser.Inspection`) và quyết
định domain; không đọc chữ model viết hay chữ trang yêu cầu. Executor dùng kết quả để chạy luôn, xin duyệt hoặc từ chối.
"""

import re
import unicodedata
from dataclasses import dataclass

from computer.browser import ElementInfo, Inspection
from computer.netpolicy import HostDecision
from harness.runtime.messages import platform_message

READ = "read"
NAVIGATE = "navigate"
INTERACT = "interact"
CONSEQUENTIAL = "consequential"
HANDOFF = "handoff"
BLOCKED = "blocked"
LEVELS = (READ, NAVIGATE, INTERACT, CONSEQUENTIAL, HANDOFF, BLOCKED)

READ_MEMBERS = frozenset({"screenshot", "zoom", "read_page", "find", "get_page_text", "scroll", "scroll_to", "hover",
                          "mouse_move", "wait", "list_tabs", "switch_tab", "cursor_position"})
NAVIGATE_MEMBERS = frozenset({"navigate", "new_tab"})
CLICK_MEMBERS = frozenset({"left_click", "right_click", "middle_click", "double_click", "triple_click",
                           "left_mouse_down", "left_mouse_up"})
INPUT_MEMBERS = frozenset({"type", "form_input"})
HUMAN_MEMBERS = frozenset({"request_sign_in", "handoff"})

# Động từ hệ trọng (Spec 172 §2). So theo từ/cụm từ trọn vẹn trên chữ thường NFC (tiếng Việt giữ dấu: "đăng" khác "đang").
_VERBS_EN = ("send", "submit", "post", "publish", "share", "buy", "purchase", "order", "checkout", "check out", "pay",
             "place order", "confirm", "delete", "remove", "transfer", "subscribe", "sign up", "register", "accept",
             "agree", "book", "reserve", "donate", "invite", "apply", "upload")
_VERBS_VI = ("gửi", "đăng", "chia sẻ", "mua", "đặt hàng", "thanh toán", "xác nhận", "xoá", "xóa", "chuyển khoản",
             "chuyển tiền", "đăng ký", "đồng ý", "chấp nhận", "đặt chỗ", "đặt lịch", "ứng tuyển", "mời", "tải lên")
# Cụm chứa động từ nhưng không hệ trọng.
_BENIGN = ("đăng nhập", "đăng xuất", "sign in", "log in", "login", "log out", "logout", "sign out")
_VERB_RE = re.compile(r"(?<![\w])(" + "|".join(re.escape(v) for v in sorted(_VERBS_EN + _VERBS_VI, key=len, reverse=True))
                      + r")(?![\w])", re.UNICODE)
_BENIGN_RE = re.compile(r"(?<![\w])(" + "|".join(re.escape(v) for v in _BENIGN) + r")(?![\w])", re.UNICODE)

_SENSITIVE_AUTOCOMPLETE = ("current-password", "new-password", "one-time-code", "cc-number", "cc-csc", "cc-exp",
                           "cc-exp-month", "cc-exp-year", "cc-name", "cc-type")
_PAYMENT_NAME = re.compile(r"(card ?number|cardnumber|cc-?num|credit ?card|cvv|cvc|csc|security code|expir|"
                           r"số thẻ|mã bảo mật|ngày hết hạn|hạn thẻ)", re.IGNORECASE)
_CAPTCHA_HOSTS = ("google.com/recaptcha", "recaptcha.net", "hcaptcha.com", "challenges.cloudflare.com",
                  "gstatic.com/recaptcha", "arkoselabs.com", "funcaptcha.com")
_MUTATING_METHODS = ("post", "put", "patch", "delete")


@dataclass(frozen=True)
class Classification:
    level: str
    reason: str  # mã ổn định cho UI/trace
    # Chữ ngắn cho trace và model; lý do người đọc (hệ trọng, cần người) theo ngôn ngữ của người đọc (`_detail`).
    detail: str = ""
    target_name: str = ""

    @property
    def needs_approval(self) -> bool:
        return self.level == CONSEQUENTIAL

    def to_json(self) -> dict:
        return {"level": self.level, "reason": self.reason, "detail": self.detail, "target_name": self.target_name}


def _text(value: str) -> str:
    return unicodedata.normalize("NFC", value or "").lower()


def consequential_verb(text: str) -> str | None:
    """Động từ hệ trọng đầu tiên trong chữ (đã bỏ cụm vô hại như "đăng nhập")."""
    cleaned = _BENIGN_RE.sub(" ", _text(text))
    match = _VERB_RE.search(cleaned)
    return match.group(1) if match else None


def _display_name(element: ElementInfo | None) -> str:
    if element is None:
        return ""
    return element.name.split(" | ", 1)[0][:120]


def _sensitive_field(element: ElementInfo | None) -> str | None:
    """'password' | 'payment' | 'one_time_code' khi phần tử là ô nhạy cảm."""
    if element is None:
        return None
    if element.tag == "input" and element.type == "password":
        return "password"
    auto = element.autocomplete.split()
    if any(token in ("current-password", "new-password") for token in auto):
        return "password"
    if "one-time-code" in auto:
        return "one_time_code"
    if any(token.startswith("cc-") for token in auto):
        return "payment"
    if element.tag in ("input", "textarea") and _PAYMENT_NAME.search(element.name or ""):
        return "payment"
    return None


def _captcha(element: ElementInfo | None) -> bool:
    if element is None:
        return False
    sources = (element.iframe_src or "") + " " + (element.frame_url or "")
    return any(host in sources for host in _CAPTCHA_HOSTS)


def _mutating_form(element: ElementInfo) -> bool:
    if not element.in_form:
        return False
    method = element.form_method
    if method in _MUTATING_METHODS:
        return True
    # Form không có method và không có action: trang tự gửi bằng JS (không phải form tìm kiếm GET).
    return method == "" and not element.form_action


def _is_field(element: ElementInfo) -> bool:
    """Ô nhập/chọn: bấm vào chỉ để focus, không gửi gì (chữ gợi ý "Gửi tin nhắn" không làm nó hệ trọng)."""
    if element.editable or element.tag in ("textarea", "select"):
        return True
    if element.tag == "input":
        return element.type not in ("submit", "button", "image", "reset")
    return element.role in ("textbox", "searchbox", "combobox", "checkbox", "radio", "switch", "slider", "spinbutton")


def _domain_ask(decision: HostDecision | None) -> bool:
    return decision is not None and decision.verdict == "ask"


# Site chưa được phép trên máy của chính người dùng (Spec 173 §6): như domain `ask`, lý do riêng cho thẻ duyệt.
DEVICE_SITE = "device_site"


def _ask_classification(decision: HostDecision, target_name: str = "") -> Classification:
    if decision.reason == DEVICE_SITE:
        return Classification(CONSEQUENTIAL, DEVICE_SITE, _detail(DEVICE_SITE), target_name)
    return Classification(CONSEQUENTIAL, "domain_ask", _detail("domain_ask"), target_name)


def classify_browser(member: str, args: dict, inspection: Inspection | None, *,
                     destination: HostDecision | None = None, current: HostDecision | None = None,
                     recent_approval: bool = False) -> Classification:
    """`destination`: quyết định domain cho URL của `navigate`; `current`: cho trang đang mở."""
    if member in HUMAN_MEMBERS:
        return Classification(HANDOFF, "agent_request", "agent nhờ người")
    if member == "navigate" and str(args.get("url", "")).strip() in ("back", "forward", "reload"):
        return _with_domain(Classification(NAVIGATE, "history", "điều hướng lịch sử"), current)
    if member in NAVIGATE_MEMBERS:
        if destination is not None and destination.verdict == "deny":
            return Classification(BLOCKED, destination.reason, f"domain bị chặn ({destination.reason})")
        if _domain_ask(destination):
            return _ask_classification(destination)
        return Classification(NAVIGATE, "navigate", "mở trang")
    if member in READ_MEMBERS:
        return Classification(READ, "read", "")
    if member == "close_tab":
        return Classification(INTERACT, "close_tab", "đóng tab")
    if member == "file_upload":
        target = inspection.target if inspection else None
        return Classification(CONSEQUENTIAL, "file_upload", _detail("file_upload"), _display_name(target))
    if member == "handle_dialog":
        return _classify_dialog(args, inspection, recent_approval=recent_approval)

    target = inspection.target if inspection else None
    focused = inspection.focused if inspection else None

    if member in INPUT_MEMBERS:
        element = target if member == "form_input" else (focused or target)
        sensitive = _sensitive_field(element)
        if sensitive:
            return Classification(HANDOFF, f"{sensitive}_field", _detail(f"{sensitive}_field"), _display_name(element))
        if _captcha(element):
            return Classification(HANDOFF, "captcha", _detail("captcha"), _display_name(element))
        return _with_domain(Classification(INTERACT, "input", "nhập liệu", _display_name(element)), current)

    if member in ("key", "hold_key"):
        return _classify_key(str(args.get("text", "")), focused, current)

    if member in CLICK_MEMBERS or member == "left_click_drag":
        if _captcha(target):
            return Classification(HANDOFF, "captcha", _detail("captcha"), _display_name(target))
        if target is not None:
            name = _display_name(target)
            if target.is_default_submit and _mutating_form(target):
                return Classification(CONSEQUENTIAL, "form_submit", _detail("form_submit"), name)
            verb = consequential_verb(target.name)
            if verb and not _is_field(target):
                return Classification(CONSEQUENTIAL, "verb", _detail("verb", verb=verb), name)
        return _with_domain(Classification(INTERACT, "click", "bấm", _display_name(target)), current)

    return _with_domain(Classification(INTERACT, "other", member), current)


def _detail(code: str, **params: str) -> str:
    """Lý do người đọc trên thẻ duyệt và câu hỏi duyệt (Spec 140 §8e): theo ngôn ngữ của requester (`reading_in`)."""
    return platform_message(f"computer.detail.{code}", **params)


def _with_domain(result: Classification, current: HostDecision | None) -> Classification:
    if result.level in (INTERACT, NAVIGATE) and _domain_ask(current):
        return _ask_classification(current, result.target_name)
    return result


def _classify_key(text: str, focused: ElementInfo | None, current: HostDecision | None) -> Classification:
    chords = [part.lower() for part in text.split() if part]
    enters = any(chord.split("+")[-1] in ("enter", "return", "kp_enter") for chord in chords)
    sensitive = _sensitive_field(focused)
    if sensitive and any(len(chord.split("+")[-1]) == 1 or chord.split("+")[-1] in ("space",) for chord in chords):
        return Classification(HANDOFF, f"{sensitive}_field", _detail(f"{sensitive}_field"), _display_name(focused))
    if enters and focused is not None:
        if sensitive:
            # Enter trong ô mật khẩu gửi form đăng nhập: người dùng làm (Spec 171 §3).
            return Classification(HANDOFF, f"{sensitive}_field", _detail(f"{sensitive}_field"), _display_name(focused))
        if focused.in_form and _mutating_form(focused) and not focused.editable:
            return Classification(CONSEQUENTIAL, "enter_submit", _detail("enter_submit"), _display_name(focused))
        if focused.in_form and focused.form_method == "get" and not focused.editable:
            return Classification(NAVIGATE, "enter_search", "Enter gửi form tìm kiếm", _display_name(focused))
        buttons = focused.form_buttons if focused.in_form else focused.page_buttons
        if focused.editable or focused.tag == "input":
            verb = next((v for v in (consequential_verb(b) for b in buttons) if v), None)
            if verb:
                return Classification(CONSEQUENTIAL, "enter_composer", _detail("enter_composer", verb=verb),
                                      _display_name(focused))
    return _with_domain(Classification(INTERACT, "key", "nhấn phím", _display_name(focused)), current)


def _classify_dialog(args: dict, inspection: Inspection | None, *, recent_approval: bool) -> Classification:
    dialog = inspection.dialog if inspection else None
    if not dialog:
        return Classification(INTERACT, "dialog_none", "không có hộp thoại")
    kind = dialog.get("type", "")
    accept = bool(args.get("accept"))
    if kind == "confirm" and accept and not recent_approval:
        message = str(dialog.get("message", ""))[:120]
        if consequential_verb(message):
            return Classification(CONSEQUENTIAL, "dialog_confirm", _detail("dialog_confirm", message=message))
    return Classification(INTERACT, "dialog", "trả lời hộp thoại")


def classify_safety_checks(checks: list[dict]) -> Classification | None:
    """OpenAI `pending_safety_checks` không rỗng → hệ trọng (Spec 172 §2)."""
    if not checks:
        return None
    first = checks[0]
    detail = str(first.get("message") or first.get("code") or "safety check")[:200]
    return Classification(CONSEQUENTIAL, "safety_check", _detail("safety_check", detail=detail))


def classify_desktop_app(member: str) -> Classification:
    """Ứng dụng không phải trình duyệt trong desktop (soạn thảo, xem file): không có mạng, không có terminal."""
    if member in READ_MEMBERS:
        return Classification(READ, "read", "")
    if member in ("computer_export_file", "export_file"):
        return Classification(INTERACT, "export_file", "chép file ra hội thoại")
    if member in ("computer_import_file", "import_file"):
        return Classification(INTERACT, "import_file", "chép file vào máy")
    return Classification(INTERACT, "desktop_app", "thao tác ứng dụng desktop")
