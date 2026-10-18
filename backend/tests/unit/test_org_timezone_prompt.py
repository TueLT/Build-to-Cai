"""Múi giờ của org trong chỉ dẫn hệ thống của agent: Template/skill không ghi cứng múi giờ, tool cần IANA timezone
(lịch họp, lịch chạy) lấy từ dòng này (`CAI_MEETING_TIMEZONE`)."""

from harness.runtime.openai_model import timezone_line


def test_timezone_line_follows_org_config(monkeypatch):
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Asia/Bangkok")
    assert timezone_line().startswith("Múi giờ của org: Asia/Bangkok ")
    monkeypatch.delenv("CAI_MEETING_TIMEZONE")
    assert "Asia/Ho_Chi_Minh" in timezone_line()


def test_invalid_timezone_is_left_out(monkeypatch):
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Not/AZone")
    assert timezone_line() == ""
