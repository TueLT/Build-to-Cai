"""Spec 165 §1, §5: bốn dạng lịch, Đã xong, thẻ duyệt của routine do agent đề xuất."""

import json
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from api.schemas.configuration import CreateRoutineCommand, UpdateRoutineCommand
from domain.routine_schedule import (
    Schedule,
    ScheduleError,
    format_local,
    normalize_times,
)
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, NativeOutputError
from harness.runtime.routine_effects import routine_args_from_fields, routine_proposal

VN = "Asia/Ho_Chi_Minh"
# Thứ Tư 21/10/2026 10:00 giờ VN.
NOW = datetime(2026, 10, 21, 3, 0, tzinfo=UTC)


def vn(month, day, hour, minute=0, year=2026):
    """Giờ VN (UTC+7, không đổi giờ) → UTC."""
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(VN)).astimezone(UTC)


def test_times_are_sorted_unique_and_capped():
    assert normalize_times("17:00, 08:00,08:00") == "08:00,17:00"
    assert normalize_times("0 9 * * *") == "09:00"
    with pytest.raises(ScheduleError):
        normalize_times(",".join(f"{hour:02d}:00" for hour in range(7)))
    with pytest.raises(ScheduleError):
        normalize_times("8h")


def test_daily_runs_at_each_time_of_the_day():
    schedule = Schedule.build(schedule="08:00,12:00,17:00", timezone=VN)
    assert schedule.next_after(NOW) == vn(10, 21, 12)
    assert schedule.next_after(vn(10, 21, 17)) == vn(10, 22, 8)


def test_hourly_window_restarts_each_day_and_respects_weekdays():
    schedule = Schedule.build(frequency="hourly", schedule="08:00", every_hours=3, until_time="17:00", timezone=VN,
                              weekdays=[1, 2, 3, 4, 5])
    assert schedule.next_after(NOW) == vn(10, 21, 11)
    assert schedule.next_after(vn(10, 21, 14)) == vn(10, 21, 17)
    # Thứ Sáu 17:00 → thứ Hai 08:00.
    assert schedule.next_after(vn(10, 23, 17)) == vn(10, 26, 8)
    assert Schedule.build(frequency="hourly", schedule="22:30", every_hours=1, timezone=VN).next_after(
        vn(10, 21, 23, 30)) == vn(10, 22, 22, 30)


def test_monthly_runs_on_the_last_day_of_short_months():
    schedule = Schedule.build(frequency="monthly", schedule="09:00", month_day=31, timezone=VN)
    assert schedule.next_after(NOW) == vn(10, 31, 9)
    assert schedule.next_after(vn(10, 31, 9)) == vn(11, 30, 9)
    assert Schedule.build(frequency="monthly", schedule="09:00", month_day=29, timezone=VN).next_after(
        datetime(2027, 2, 1, tzinfo=UTC)) == vn(2, 28, 9, year=2027)


def test_once_and_end_date_complete_the_routine():
    once = Schedule.build(frequency="once", schedule="15:00", run_on="2026-10-21", timezone=VN)
    assert once.next_after(NOW) == vn(10, 21, 15)
    assert once.next_after(vn(10, 21, 15)) is None
    assert Schedule.build(frequency="once", schedule="09:00", run_on=date(2026, 10, 21), timezone=VN).next_after(
        NOW) is None
    ending = Schedule.build(schedule="18:00", timezone=VN, ends_on="2026-10-22")
    assert ending.next_after(vn(10, 22, 9)) == vn(10, 22, 18)
    assert ending.next_after(vn(10, 22, 18)) is None


def test_daylight_saving_gap_and_repeat_use_utc_order():
    berlin = Schedule.build(frequency="hourly", schedule="00:30", every_hours=1, until_time="03:30",
                            timezone="Europe/Berlin")
    # 25/10/2026: 03:00 CEST lùi về 02:00 CET; 02:30 xảy ra hai lần, lần đầu được chọn, rồi tới 03:30 CET.
    first = berlin.next_after(datetime(2026, 10, 25, 0, 0, tzinfo=UTC))  # 02:00 CEST
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    assert berlin.next_after(first) == datetime(2026, 10, 25, 2, 30, tzinfo=UTC)
    # 29/03/2026: 02:30 không tồn tại; zoneinfo dời theo fold=0 (03:30 CEST = 01:30 UTC), không lặp vô hạn.
    gap = Schedule.build(schedule="02:30", timezone="Europe/Berlin").next_after(
        datetime(2026, 3, 29, 0, 0, tzinfo=UTC))
    assert gap == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)


@pytest.mark.parametrize("changes", [
    {"frequency": "hourly"},  # thiếu every_hours
    {"frequency": "hourly", "every_hours": 13},
    {"frequency": "daily", "every_hours": 2},
    {"frequency": "monthly", "month_day": 32},
    {"frequency": "monthly", "month_day": 3, "weekdays": [1]},
    {"frequency": "once"},  # thiếu run_on
    {"frequency": "once", "run_on": "2026-11-01", "ends_on": "2026-11-02"},
    {"frequency": "hourly", "every_hours": 2, "until_time": "07:00"},  # trước giờ bắt đầu
    {"frequency": "monthly", "month_day": 1, "schedule": "08:00,09:00"},
    {"timezone": "Mars/Base"},
])
def test_invalid_shapes_are_refused_by_the_command(changes):
    with pytest.raises(ValidationError):
        CreateRoutineCommand(**({"agent_id": "a", "task_content": "t", "schedule": "08:00", "timezone": VN} | changes))


def test_update_command_accepts_partial_schedule_changes():
    assert UpdateRoutineCommand(expected_version=1, enabled=False).model_dump(exclude_unset=True) == {
        "expected_version": 1, "enabled": False}
    assert UpdateRoutineCommand(expected_version=1, ends_on=None).model_dump(exclude_unset=True)["ends_on"] is None
    with pytest.raises(ValidationError):
        UpdateRoutineCommand(expected_version=1, every_hours=0)


def test_describe_and_format_in_routine_timezone():
    assert Schedule.build(schedule="08:00,17:00", timezone=VN, weekdays=[1, 2, 3, 4, 5]).describe_vi() == \
        "Thứ 2–Thứ 6 lúc 08:00, 17:00 (Asia/Ho_Chi_Minh)"
    assert Schedule.build(frequency="monthly", schedule="09:00", month_day=31, timezone=VN,
                          ends_on="2027-06-30").describe_vi(with_timezone=False) == \
        "ngày 31 hằng tháng lúc 09:00 (tháng ngắn hơn: ngày cuối tháng), tới hết ngày 30/06/2027"
    assert format_local(vn(10, 26, 8), VN) == "08:00 Thứ 2 26/10/2026"


def test_confirm_card_says_owner_schedule_first_run_task_destination_and_approval():
    proposal = routine_proposal("routine_create", {
        "task_content": "Nhắc tôi gửi báo giá cho khách A", "frequency": "once", "schedule": "15:00",
        "run_on": "2026-10-21", "timezone": VN}, now=NOW)
    payload = proposal["payload"]
    assert payload["fields"] == {"task_content": "Nhắc tôi gửi báo giá cho khách A", "frequency": "once",
                                 "schedule": "15:00", "run_on": "2026-10-21", "timezone": VN}
    for text in ("quyền của bạn", "một lần ngày 21/10/2026 lúc 15:00", "Lần chạy đầu: 15:00 Thứ 4 21/10/2026",
                 "Nhắc tôi gửi báo giá", "trong hội thoại này", "chế độ Tự động", "luôn hỏi"):
        assert text in payload["summary"], text
    recurring = routine_proposal("routine_create", {"task_content": "Tổng hợp", "schedule": "08:00", "timezone": VN,
                                                    "enabled": False}, now=NOW)["payload"]["summary"]
    assert "hội thoại riêng của lịch chạy" in recurring and "trạng thái tắt" in recurring


def test_agent_schedule_mistakes_go_back_to_the_model():
    function = BUILTIN_FUNCTIONS["routine_create"]()
    base = {"task_content": "t", "frequency": None, "schedule": "08:00", "timezone": VN, "weekdays": None,
            "every_hours": None, "until_time": None, "month_day": None, "run_on": None, "ends_on": None,
            "agent_id": None, "enabled": None}
    with pytest.raises(NativeOutputError, match="every_hours"):
        function.outcome(json.dumps(base | {"frequency": "hourly"}))
    with pytest.raises(NativeOutputError, match="không còn lần chạy"):
        function.outcome(json.dumps(base | {"frequency": "once", "run_on": "2020-01-01"}))


def test_update_fields_round_trip_and_blank_clears():
    proposal = routine_proposal("routine_update", {"routine_id": "routine_x", "ends_on": "", "until_time": "",
                                                   "frequency": "hourly", "every_hours": 2})
    fields = proposal["payload"]["fields"]
    assert fields == {"routine_id": "routine_x", "ends_on": "", "until_time": "", "frequency": "hourly",
                      "every_hours": 2}
    assert "bỏ ngày kết thúc" in proposal["payload"]["summary"]
    args = routine_args_from_fields("routine_update", fields)
    assert args["ends_on"] == "" and args["every_hours"] == 2 and args["month_day"] is None
