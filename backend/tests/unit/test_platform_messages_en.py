"""Spec 140 §8e (E2): chữ platform người đọc theo ngôn ngữ tài khoản của người đọc."""

from string import Formatter

import pytest

from harness.runtime.messages import PLATFORM_MESSAGES, platform_message, reader_locale, reading_in
from harness.runtime.messages_en import PLATFORM_MESSAGES_EN


def _fields(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


def test_every_english_message_matches_a_vietnamese_key_and_its_parameters():
    assert set(PLATFORM_MESSAGES_EN) <= set(PLATFORM_MESSAGES)
    for key, english in PLATFORM_MESSAGES_EN.items():
        assert _fields(english) == _fields(PLATFORM_MESSAGES[key]), key


def test_english_messages_have_no_vietnamese_letters():
    vietnamese = set("ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ")
    for key, english in PLATFORM_MESSAGES_EN.items():
        assert not vietnamese & set(english.lower()), key


def test_reader_language_picks_the_catalog():
    assert reader_locale() == "vi"
    assert platform_message("step.approval_title", agent="A01") == "Duyệt bước của A01"
    with reading_in("en"):
        assert reader_locale() == "en"
        assert platform_message("step.approval_title", agent="A01") == "Approve a step by A01"
        # Người nhận riêng (thông báo) chọn ngôn ngữ của mình, không theo khối việc.
        assert platform_message("org.export_failed", locale="vi").startswith("Không tạo được")
        # Key chỉ model đọc: tiếng Việt cho mọi người (chỉ dẫn giữ nguyên giữa các requester).
        assert platform_message("budget.low") == PLATFORM_MESSAGES["budget.low"]
        # Override của Template thắng.
        assert platform_message("effect.applied", {"effect.applied": "Đã giao."}) == "Đã giao."
        with pytest.raises(KeyError):
            platform_message("no.such_key")
    assert reader_locale() == "vi"
    for unknown in (None, "fr", ""):
        with reading_in(unknown):
            assert platform_message("effect.applied") == PLATFORM_MESSAGES["effect.applied"]
    assert platform_message("org.export_ready", locale="en", days="7").endswith("within 7 days.")
