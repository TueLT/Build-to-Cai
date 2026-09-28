"""Spec 020: chuẩn hóa tiêu đề hội thoại từ tin nhắn đầu tiên."""

import pytest

from api.mappers import CONVERSATION_TITLE_MAX, conversation_title


@pytest.mark.parametrize("text", [None, "", "   ", "\n\t "])
def test_empty_text_has_no_title(text):
    assert conversation_title(text) is None


def test_whitespace_and_newlines_are_collapsed():
    assert conversation_title("  Tồn kho\n\n kho-a\ttuần này?  ") == "Tồn kho kho-a tuần này?"


def test_short_text_is_kept_whole():
    text = "x" * CONVERSATION_TITLE_MAX
    assert conversation_title(text) == text


def test_long_text_is_cut_with_ellipsis_within_limit():
    title = conversation_title("đơn hàng " * 20)
    assert title is not None
    assert len(title) <= CONVERSATION_TITLE_MAX
    assert title.endswith("…")
    assert not title[:-1].endswith(" ")
