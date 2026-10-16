"""Link `cai:` tới trang/đối tượng của app trong chữ của agent (Spec 083): parser, gỡ link trước khi lưu tin, kênh chỉ
có chữ, quy tắc trong prompt.

Kiểm tồn tại (`persistence.app_links`) chạy trên SQLite trong bộ nhớ với hai bảng tối thiểu (`tickets`,
`conversations`): câu SELECT của helper chỉ dùng các cột chung, không cần PostgreSQL.
"""

import pytest
from sqlalchemy import create_engine, text

from domain.app_links import (
    CONVERSATION, PAGE, PAGE_KEYS, TICKET, AppLink, draft_links, find_links, parse_target, plain_links, sanitize_links,
)
from harness.runtime.native_protocol import APP_LINK_RULE, native_rules
from harness.runtime.types import ModelContext
from persistence.app_links import sanitize_message_links


# --- đích ---

@pytest.mark.parametrize("target, expected", [
    ("cai:ticket/3", AppLink(TICKET, "3")),
    ("cai:ticket/123456789", AppLink(TICKET, "123456789")),
    ("cai:conversation/conv_ab12-CD", AppLink(CONVERSATION, "conv_ab12-CD")),
    ("cai:page/admin/roles", AppLink(PAGE, "admin/roles")),
    ("cai:page/settings/connectors", AppLink(PAGE, "settings/connectors")),
    ("cai:page/workspace", AppLink(PAGE, "workspace")),
])
def test_parse_target_accepts_closed_types(target, expected):
    assert parse_target(target) == expected


@pytest.mark.parametrize("target", [
    "cai:ticket/0", "cai:ticket/03", "cai:ticket/T-3", "cai:ticket/3/", "cai:ticket/3?x=1", "cai:ticket/1234567890",
    "cai:task/4", "cai:agent/agent-x", "cai:skill/s", "cai:thread/t1", "cai:conversation/", "cai:conversation/a/b",
    "cai:conversation/../admin", "cai:page/admin/secret", "cai:page/foo", "cai:page/admin/", "cai:page/Admin",
    "CAI:ticket/3", "cai:/ticket/3", "cai:", "https://example.test",
])
def test_parse_target_rejects_unknown_shapes(target):
    assert parse_target(target) is None


def test_every_page_key_parses_and_maps_to_a_web_path():
    paths = {key: parse_target(f"cai:page/{key}").web_path for key in PAGE_KEYS}
    assert paths["workspace"] == "/workspace" and paths["tickets"] == "/tickets"
    assert paths["settings"] == "/settings" and paths["settings/approval"] == "/settings/approval"
    assert all(paths[key] == "/admin" for key in PAGE_KEYS if key.startswith("admin"))
    assert AppLink(TICKET, "3").web_path == "/tickets/3"
    assert AppLink(CONVERSATION, "conv_1").web_path == "/conversations/conv_1"


# --- gỡ link trước khi lưu ---

def test_valid_links_are_kept_verbatim():
    text_value = ("Mở [ticket xin quyền](cai:ticket/3), [hội thoại hôm qua](cai:conversation/conv_1) hoặc "
                  "[tab Role & quyền](cai:page/admin/roles).")
    assert sanitize_links(text_value) == text_value
    assert find_links(text_value) == [AppLink(TICKET, "3"), AppLink(CONVERSATION, "conv_1"),
                                      AppLink(PAGE, "admin/roles")]


@pytest.mark.parametrize("link", [
    "[việc #4](cai:task/4)", "[agent phân tích](cai:agent/agent-x)", "[trang lạ](cai:page/admin/secret)",
    "[sai dạng](cai:ticket/T-3)", "[hoa](CAI:ticket/3)", "[có tiêu đề](cai:task/4 \"t\")", "[ngoặc](<cai:task/4>)",
])
def test_unknown_type_or_page_key_becomes_label(link):
    label = link[1:link.index("]")]
    assert sanitize_links(f"Xem {link} nhé.") == f"Xem {label} nhé."


def test_keep_decides_existence_and_rejected_link_becomes_label():
    text_value = "Có [ticket T-3](cai:ticket/3) và [ticket T-999](cai:ticket/999)."
    assert sanitize_links(text_value, lambda link: link.ref != "999") == (
        "Có [ticket T-3](cai:ticket/3) và ticket T-999.")


def test_other_links_and_plain_text_untouched():
    text_value = ("Nguồn [tài liệu](https://example.test/doc?id=1), [mail](mailto:a@example.test), "
                  "chữ cai:ticket/3 trần và [x](javascript:alert(1)).")
    assert sanitize_links(text_value, lambda link: False) == text_value
    assert find_links(text_value) == []


def test_image_with_cai_target_always_becomes_label():
    assert sanitize_links("Ảnh ![ticket](cai:ticket/3) đây") == "Ảnh ticket đây"
    assert find_links("![ticket](cai:ticket/3)") == []


def test_links_in_code_span_and_fenced_block_untouched():
    text_value = ("Cú pháp `[x](cai:task/4)` và ``[y](cai:task/5)``.\n\n"
                  "```markdown\n[z](cai:task/6)\n```\n"
                  "~~~\n[w](cai:ticket/9)\n~~~\n"
                  "Sau khối: [v](cai:task/7)")
    assert sanitize_links(text_value, lambda link: False) == text_value.replace("[v](cai:task/7)", "v")


def test_unclosed_fence_runs_to_end_and_unmatched_backtick_is_literal():
    assert sanitize_links("```\n[z](cai:task/6)") == "```\n[z](cai:task/6)"
    assert sanitize_links("Dấu ` lẻ rồi [x](cai:task/4)") == "Dấu ` lẻ rồi x"
    # Code span không vắt qua đoạn (dòng trống): backtick lẻ của đoạn trước không che link của đoạn sau.
    assert sanitize_links("a ` b\n\n[x](cai:task/4) ` c") == "a ` b\n\nx ` c"


def test_label_with_nested_brackets_and_escaped_link():
    assert sanitize_links("[ticket [T-9]](cai:ticket/9)", lambda link: False) == "ticket [T-9]"
    assert sanitize_links(r"Không phải link: \[x](cai:task/4)") == r"Không phải link: \[x](cai:task/4)"


def test_many_links_mixed():
    text_value = "[a](cai:ticket/1) [b](https://x.test) [c](cai:task/2) [d](cai:page/tickets) [e](cai:ticket/2)"
    assert sanitize_links(text_value, lambda link: link.ref != "2") == (
        "[a](cai:ticket/1) [b](https://x.test) c [d](cai:page/tickets) e")


# --- kênh chỉ có chữ (Telegram) ---

def test_plain_links_renders_url_or_label():
    text_value = ("[ticket xin quyền](cai:ticket/3), [hôm qua](cai:conversation/conv_1), [Role](cai:page/admin/roles), "
                  "[Kết nối](cai:page/settings/connectors), [Việc](cai:page/tasks), [lạ](cai:task/4), "
                  "[nguồn](https://x.test)")
    assert plain_links(text_value, "http://web/") == (
        "ticket xin quyền (http://web/tickets/3), hôm qua (http://web/conversations/conv_1), "
        "Role (http://web/admin), Kết nối (http://web/settings/connectors), Việc (http://web/tasks), lạ, "
        "[nguồn](https://x.test)")
    assert plain_links(text_value, "") == "ticket xin quyền, hôm qua, Role, Kết nối, Việc, lạ, [nguồn](https://x.test)"
    assert "cai:" not in plain_links(text_value, None)


def test_draft_links_hide_partial_link_at_the_end():
    assert draft_links("Mở [ticket xin quyền](cai:ticket/3) rồi [hội thoại](cai:conv") == (
        "Mở ticket xin quyền rồi hội thoại")
    assert draft_links("Không có link") == "Không có link"


# --- quy tắc prompt ---

def test_native_rules_carry_the_link_rule_with_types_and_pages():
    rules = native_rules(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"))
    assert APP_LINK_RULE in rules
    for phrase in ("cai:ticket/<số>", "cai:conversation/<conversation_id>", "cai:page/<trang>", "không bịa link",
                   "không viết URL của app", "không rải link", "kết quả tool hoặc hội thoại"):
        assert phrase in APP_LINK_RULE, phrase
    assert all(key in APP_LINK_RULE for key in PAGE_KEYS)


# --- kiểm tồn tại theo org (persistence) ---

@pytest.fixture
def conn():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE tickets (ticket_id TEXT PRIMARY KEY, org_id TEXT, number INTEGER, source_org_id TEXT)"))
        connection.execute(text("CREATE TABLE orgs (org_id TEXT PRIMARY KEY, parent_org_id TEXT)"))
        connection.execute(text(
            "CREATE TABLE conversations (conversation_id TEXT PRIMARY KEY, org_id TEXT, deleted_at TIMESTAMP)"))
        connection.execute(text("INSERT INTO orgs VALUES ('org-a', NULL), ('org-a-lop', 'org-a')"))
        # T-9: ticket space `org-a-lop` gửi, lưu ở hàng đợi org-a (Spec 087 §9).
        connection.execute(text("INSERT INTO tickets VALUES ('t1', 'org-a', 3, NULL), ('t2', 'org-b', 7, NULL), "
                                "('t3', 'org-a', 9, 'org-a-lop')"))
        connection.execute(text(
            "INSERT INTO conversations VALUES ('conv_a', 'org-a', NULL), ('conv_b', 'org-b', NULL), "
            "('conv_gone', 'org-a', '2026-10-01 00:00:00')"))
        yield connection


def test_message_links_keep_only_tickets_and_conversations_of_the_org(conn):
    body = ("[T-3](cai:ticket/3) [T-7](cai:ticket/7) [T-999](cai:ticket/999) [a](cai:conversation/conv_a) "
            "[b](cai:conversation/conv_b) [xóa](cai:conversation/conv_gone) [Role](cai:page/admin/roles) "
            "[việc](cai:task/1) [web](https://x.test)")
    assert sanitize_message_links(conn, "org-a", body) == (
        "[T-3](cai:ticket/3) T-7 T-999 [a](cai:conversation/conv_a) b xóa [Role](cai:page/admin/roles) việc "
        "[web](https://x.test)")


def test_space_keeps_only_tickets_it_sent_to_the_parent_queue(conn):
    assert sanitize_message_links(conn, "org-a-lop", "[T-9](cai:ticket/9) [T-3](cai:ticket/3)") == "[T-9](cai:ticket/9) T-3"


def test_message_without_cai_links_is_returned_unchanged(conn):
    assert sanitize_message_links(conn, "org-a", None) is None
    assert sanitize_message_links(conn, "org-a", "") == ""
    assert sanitize_message_links(conn, "org-a", "Trả lời [nguồn](https://x.test)") == "Trả lời [nguồn](https://x.test)"
