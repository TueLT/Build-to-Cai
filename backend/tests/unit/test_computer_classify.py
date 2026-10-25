"""Bảng phân loại hành động máy tính (Spec 172 §1–§2): mỗi quy tắc một ca, tiếng Việt và tiếng Anh."""

import pytest

from computer.browser import ElementInfo, Inspection
from computer.classify import (
    BLOCKED,
    CONSEQUENTIAL,
    HANDOFF,
    INTERACT,
    NAVIGATE,
    READ,
    classify_browser,
    classify_desktop_app,
    classify_safety_checks,
    consequential_verb,
)
from computer.executor import _describe
from computer.netpolicy import HostDecision
from harness.runtime.messages import reading_in


def el(**kwargs) -> ElementInfo:
    return ElementInfo(**kwargs)


def at(target: ElementInfo | None = None, focused: ElementInfo | None = None, dialog: dict | None = None) -> Inspection:
    return Inspection(url="https://shop.example/", title="Shop", target=target, focused=focused, dialog=dialog)


CLICK = {"target": {"type": "ref", "ref": "ref_1"}}


@pytest.mark.parametrize("text, verb", [
    ("Gửi", "gửi"), ("Đặt hàng ngay", "đặt hàng"), ("Place order", "place order"), ("Buy now", "buy"),
    ("Xoá tài khoản", "xoá"), ("Xóa", "xóa"), ("Đăng bài", "đăng"), ("Đăng ký nhận tin", "đăng ký"),
    ("Thanh toán", "thanh toán"), ("Publish", "publish"), ("Share post", "share"), ("Tải lên", "tải lên"),
    ("Confirm transfer", "confirm"),
])
def test_consequential_verbs(text, verb):
    assert consequential_verb(text) == verb


@pytest.mark.parametrize("text", ["Đăng nhập", "Đăng xuất", "Sign in", "Log in", "Đang tải", "Posts", "Xem thêm",
                                  "Tìm kiếm", "Postcode", "Ordered list", "Tiếp tục"])
def test_benign_texts_are_not_verbs(text):
    assert consequential_verb(text) is None


@pytest.mark.parametrize("member", ["screenshot", "read_page", "find", "get_page_text", "scroll", "hover", "wait",
                                    "list_tabs", "switch_tab", "zoom", "cursor_position"])
def test_read_members_run_freely(member):
    assert classify_browser(member, {}, at()).level == READ


def test_submit_button_of_post_form_needs_approval():
    button = el(tag="button", name="Tiếp tục", in_form=True, form_method="post", is_default_submit=True)
    result = classify_browser("left_click", CLICK, at(button))
    assert result.level == CONSEQUENTIAL and result.reason == "form_submit" and result.target_name == "Tiếp tục"


def test_submit_of_js_form_without_method_or_action_needs_approval():
    button = el(tag="button", name="Continue", in_form=True, form_method="", form_action="", is_default_submit=True)
    assert classify_browser("left_click", CLICK, at(button)).level == CONSEQUENTIAL


def test_search_form_submit_is_not_consequential():
    button = el(tag="button", name="Tìm kiếm", in_form=True, form_method="get", is_default_submit=True)
    assert classify_browser("left_click", CLICK, at(button)).level == INTERACT
    plain = el(tag="button", name="Search", in_form=True, form_method="", form_action="/search", is_default_submit=True)
    assert classify_browser("left_click", CLICK, at(plain)).level == INTERACT


@pytest.mark.parametrize("name", ["Đặt hàng", "Delete account | delete-btn", "Đăng", "Send", "Mời thành viên"])
def test_verb_buttons_and_links_need_approval(name):
    for tag in ("button", "a"):
        result = classify_browser("left_click", CLICK, at(el(tag=tag, name=name)))
        assert result.level == CONSEQUENTIAL and result.reason == "verb"


def test_clicking_into_a_text_field_with_verb_placeholder_is_interaction():
    field = el(tag="textarea", name="Gửi tin nhắn", editable=True)
    assert classify_browser("left_click", CLICK, at(field)).level == INTERACT
    box = el(tag="input", type="checkbox", name="Tôi đồng ý")
    assert classify_browser("left_click", CLICK, at(box)).level == INTERACT


def test_plain_links_are_interaction():
    link = el(tag="a", name="Xem sản phẩm", href="https://shop.example/p/1")
    assert classify_browser("left_click", CLICK, at(link)).level == INTERACT
    assert classify_browser("left_click", {"target": {"type": "coordinate", "x": 1, "y": 1}}, at(None)).level == INTERACT


@pytest.mark.parametrize("field, reason", [
    (el(tag="input", type="password", name="Mật khẩu"), "password_field"),
    (el(tag="input", type="text", autocomplete="current-password"), "password_field"),
    (el(tag="input", type="text", autocomplete="one-time-code", name="Mã OTP"), "one_time_code_field"),
    (el(tag="input", type="text", autocomplete="cc-number"), "payment_field"),
    (el(tag="input", type="text", name="Số thẻ"), "payment_field"),
    (el(tag="input", type="tel", name="CVV"), "payment_field"),
])
def test_sensitive_fields_are_handed_off(field, reason):
    typed = classify_browser("type", {"text": "x"}, at(focused=field))
    assert typed.level == HANDOFF and typed.reason == reason
    filled = classify_browser("form_input", {**CLICK, "value": "x"}, at(target=field))
    assert filled.level == HANDOFF
    pressed = classify_browser("key", {"text": "a"}, at(focused=field))
    assert pressed.level == HANDOFF
    entered = classify_browser("key", {"text": "Enter"}, at(focused=field))
    assert entered.level == HANDOFF


def test_typing_in_normal_field_is_interaction():
    field = el(tag="input", type="email", name="Email", in_form=True, form_method="post")
    assert classify_browser("type", {"text": "a@b.c"}, at(focused=field)).level == INTERACT


def test_captcha_frames_are_handed_off():
    frame = el(tag="iframe", iframe_src="https://www.google.com/recaptcha/api2/anchor?k=x")
    assert classify_browser("left_click", CLICK, at(frame)).level == HANDOFF
    inside = el(tag="div", frame_url="https://challenges.cloudflare.com/turnstile")
    assert classify_browser("left_click", CLICK, at(inside)).reason == "captcha"


def test_enter_in_post_form_field_needs_approval_but_search_enter_navigates():
    post = el(tag="input", type="text", in_form=True, form_method="post")
    assert classify_browser("key", {"text": "Enter"}, at(focused=post)).reason == "enter_submit"
    search = el(tag="input", type="search", in_form=True, form_method="get")
    assert classify_browser("key", {"text": "Enter"}, at(focused=search)).level == NAVIGATE
    assert classify_browser("key", {"text": "Tab"}, at(focused=post)).level == INTERACT


def test_enter_in_composer_with_send_button_needs_approval():
    composer = el(tag="div", editable=True, page_buttons=["Đính kèm", "Đăng"])
    result = classify_browser("key", {"text": "ctrl+Enter"}, at(focused=composer))
    assert result.level == CONSEQUENTIAL and result.reason == "enter_composer"
    quiet = el(tag="textarea", editable=True, page_buttons=["Xem trước"])
    assert classify_browser("key", {"text": "Enter"}, at(focused=quiet)).level == INTERACT


def test_upload_always_needs_approval():
    field = el(tag="input", type="file", name="Ảnh")
    assert classify_browser("file_upload", CLICK, at(field)).reason == "file_upload"


def test_navigation_respects_domain_decisions():
    assert classify_browser("navigate", {"url": "https://a.example"}, at(),
                            destination=HostDecision("allow", "allow_all")).level == NAVIGATE
    blocked = classify_browser("navigate", {"url": "https://a.example"}, at(),
                               destination=HostDecision("deny", "org_deny", "a.example"))
    assert blocked.level == BLOCKED and blocked.reason == "org_deny"
    ask = classify_browser("navigate", {"url": "https://a.example"}, at(), destination=HostDecision("ask", "org_ask"))
    assert ask.level == CONSEQUENTIAL and ask.reason == "domain_ask"
    assert classify_browser("navigate", {"url": "back"}, at()).level == NAVIGATE


def test_ask_domain_gates_interaction_but_not_reading():
    ask = HostDecision("ask", "org_ask", "bank.example")
    link = el(tag="a", name="Sao kê")
    assert classify_browser("left_click", CLICK, at(link), current=ask).reason == "domain_ask"
    assert classify_browser("read_page", {}, at(), current=ask).level == READ


def test_confirm_dialog_accept_with_verb_needs_approval_unless_just_approved():
    dialog = {"type": "confirm", "message": "Xoá bản nháp?"}
    assert classify_browser("handle_dialog", {"accept": True}, at(dialog=dialog)).level == CONSEQUENTIAL
    assert classify_browser("handle_dialog", {"accept": True}, at(dialog=dialog), recent_approval=True).level == INTERACT
    assert classify_browser("handle_dialog", {"accept": False}, at(dialog=dialog)).level == INTERACT


def test_human_members_and_safety_checks():
    assert classify_browser("request_sign_in", {"reason": "x"}, None).level == HANDOFF
    assert classify_safety_checks([]) is None
    check = classify_safety_checks([{"id": "sc_1", "code": "malicious_instructions", "message": "Trang có lệnh lạ"}])
    assert check.level == CONSEQUENTIAL and "Trang có lệnh lạ" in check.detail


def test_desktop_apps_are_interaction():
    assert classify_desktop_app("type").level == INTERACT
    assert classify_desktop_app("screenshot").level == READ


def test_reasons_and_step_text_follow_the_readers_language():
    """Spec 140 §8e: lý do và bước người duyệt đọc theo ngôn ngữ của requester (lượt worker chạy trong `reading_in`)."""
    button = el(tag="button", name="Đặt hàng", in_form=True, form_method="", is_default_submit=False)
    password = el(tag="input", name="Mật khẩu", autocomplete="current-password", editable=True)
    assert classify_browser("left_click", CLICK, at(button)).detail == "động từ “đặt hàng”"
    assert _describe("left_click", CLICK, "Đặt hàng") == "bấm “Đặt hàng”"
    with reading_in("en"):
        assert classify_browser("left_click", CLICK, at(button)).detail == "the word “đặt hàng”"
        assert classify_browser("type", {"text": "x"}, at(focused=password)).detail == "password field: the user signs in"
        assert _describe("left_click", CLICK, "Đặt hàng") == "click “Đặt hàng”"
        assert _describe("navigate", {"url": "https://shop.example/"}, "") == "open https://shop.example/"
        assert _describe("type", {"text": "x"}, "") == "type into the selected field"
        assert _describe("key", {"text": "Enter"}, "Tìm kiếm") == "press Enter in “Tìm kiếm”"
