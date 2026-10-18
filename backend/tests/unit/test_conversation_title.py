"""Spec 020: chuẩn hóa tiêu đề hội thoại từ tin nhắn đầu tiên; review UX 04/10 (#17): đối tượng + chủ đề, ≤ 40 ký tự."""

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


# Review UX 04/10 (#17): tiêu đề dẫn bằng đối tượng + chủ đề, bỏ từ chỉ thời gian ở đầu, tối đa 40 ký tự. Dữ liệu FIXTURE.
@pytest.mark.parametrize(("text", "title"), [
    ("Sáng nay 29/09 tỷ lệ sẵn sàng của Ba Đình giảm thế nào?", "Ba Đình · tỷ lệ sẵn sàng giảm"),
    ("Sáng nay Cầu Giấy có bao nhiêu xe chờ phụ tùng?", "Cầu Giấy · xe chờ phụ tùng"),
    ("Tuần này KV01 có vấn đề gì?", "KV01 · vấn đề"),
    ("Xe chờ phụ tùng KV01 theo điểm", "KV01 · xe chờ phụ tùng theo điểm"),
    ("Cho tôi biết tỷ lệ sẵn sàng của Đống Đa lúc 06:10 ngày 29/09/2026 so với hôm qua",
     "Đống Đa · tỷ lệ sẵn sàng so với hôm qua"),
    ("Hôm nay, 29/09: gộp 3 việc ưu tiên", "Gộp 3 việc ưu tiên"),
])
def test_title_leads_with_subject_and_drops_leading_time_words(text, title):
    assert conversation_title(text) == title


# Persona test 18/10: một từ viết hoa lẻ (đầu câu thứ hai, chữ đầu của tên vai trò) không thành "đối tượng".
@pytest.mark.parametrize(("text", "title"), [
    ("Sáng nay xe nào cần ưu tiên đưa vào xưởng trước? Cho tôi 5 xe và lý do.",
     "Xe nào cần ưu tiên đưa vào xưởng…"),
    ("Đặt lịch họp 30 phút với Quản lý phụ trách đội xe lúc 15:00 chiều mai",
     "Đặt lịch họp 30 phút với Quản lý phụ…"),
    ("Giao cho Trưởng xưởng kỹ thuật kiểm tra lại 5 xe", "Giao cho Trưởng xưởng kỹ thuật kiểm…"),
    ("Phân tích lỗi gần đây, có nên chỉnh gì ở Template không?", "Phân tích lỗi gần đây, có nên chỉnh gì…"),
    # Prompt widget: FE nối thêm "(Người dùng tạo artifact…)" sau câu của người dùng.
    ("Số xe chờ sạc theo từng trạm, có nút làm mới\n\n(Người dùng tạo artifact cho workspace: dựng một artifact…)",
     "Số xe chờ sạc theo từng trạm, có nút…"),
    # Routine: "Đầu ca chiều." là mốc thời gian, bỏ cả cụm.
    ("Đầu ca chiều. Đánh giá quy tắc cảnh báo trên kpi_snapshot mới nhất", "Đánh giá quy tắc cảnh báo trên…"),
])
def test_single_capitalized_word_is_not_a_subject(text, title):
    assert conversation_title(text) == title


def test_near_duplicate_questions_get_distinct_titles():
    first = conversation_title("Sáng nay tỷ lệ sẵn sàng của Ba Đình thế nào?")
    second = conversation_title("Sáng nay tỷ lệ sẵn sàng của Cầu Giấy thế nào?")
    assert first != second and first.startswith("Ba Đình") and second.startswith("Cầu Giấy")


def test_text_of_only_time_words_is_kept():
    assert conversation_title("Hôm nay") == "Hôm nay"


def test_long_subject_title_is_cut_on_a_word_within_limit():
    title = conversation_title("Sáng nay 29/09, tỷ lệ sẵn sàng ở Cầu Giấy giảm mạnh, tìm nguyên nhân và phương án")
    assert title.startswith("Cầu Giấy · tỷ lệ sẵn sàng") and title.endswith("…")
    assert len(title) <= CONVERSATION_TITLE_MAX and not title[:-1].endswith((" ", ","))
