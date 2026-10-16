"""Tìm giờ họp (Spec 057 §4) và kiểm người được mời (§5): hàm thuần — khoảng tìm, giờ làm việc theo múi giờ của org,
khung trống chung không chồng nhau, cấu hình env, kiểm email trong org khi đề xuất effect.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from harness.runtime.effects import (
    ATTENDEE_NOT_IN_ORG, EffectCatalogView, EffectSpec, attendee_emails, check_effect_proposal, outside_org,
)
from harness.runtime.types import EffectPayload, MeetingQuery, ProposalDraft, ToolRequestOutcome
from integrations.meeting_time import MeetingArgsError, free_slots, window_of
from runtime_config import ConfigurationError, MeetingSettings, meeting_settings, org_timezone

VN = ZoneInfo("Asia/Ho_Chi_Minh")
SETTINGS = MeetingSettings(timezone="Asia/Ho_Chi_Minh", workday_start_minutes=9 * 60 + 30,
                           workday_end_minutes=17 * 60 + 30, workdays=frozenset({1, 2, 3, 4, 5}))
MONDAY_8AM = datetime(2026, 10, 5, 8, 0, tzinfo=VN)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute, tzinfo=VN)


def query(**fields) -> MeetingQuery:
    return MeetingQuery(**({"attendee_ids": ["u-1"], "duration_minutes": 30} | fields))


def test_defaults_from_env_and_validation(monkeypatch):
    for name in ("CAI_MEETING_TIMEZONE", "CAI_MEETING_WORKDAY_START", "CAI_MEETING_WORKDAY_END", "CAI_MEETING_WORKDAYS"):
        monkeypatch.delenv(name, raising=False)
    assert meeting_settings() == SETTINGS
    monkeypatch.setenv("CAI_MEETING_WORKDAY_START", "18:00")
    with pytest.raises(ConfigurationError):
        meeting_settings()
    monkeypatch.setenv("CAI_MEETING_WORKDAY_START", "9h")
    with pytest.raises(ConfigurationError):
        meeting_settings()
    monkeypatch.delenv("CAI_MEETING_WORKDAY_START")
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Sao/Hoa")
    with pytest.raises(ConfigurationError):
        meeting_settings()


def test_org_timezone_default_env_and_invalid(monkeypatch):
    monkeypatch.delenv("CAI_MEETING_TIMEZONE", raising=False)
    assert org_timezone() == "Asia/Ho_Chi_Minh"
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", " Asia/Tokyo ")
    assert org_timezone() == "Asia/Tokyo"
    # Lỗi giờ làm việc của lịch họp không kéo theo múi giờ (giờ hiển thị file không phụ thuộc cấu hình lịch họp).
    monkeypatch.setenv("CAI_MEETING_WORKDAY_START", "9h")
    assert org_timezone() == "Asia/Tokyo"
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Sao/Hoa")
    with pytest.raises(ConfigurationError):
        org_timezone()


def test_default_window_is_today_plus_five_working_days():
    window = window_of(query(), SETTINGS, MONDAY_8AM.astimezone(UTC))
    assert (window.first_day.isoformat(), window.last_day.isoformat()) == ("2026-10-05", "2026-10-09")
    friday = window_of(query(), SETTINGS, at(9, 8))
    assert friday.last_day.isoformat() == "2026-10-15"  # thứ Sáu + 4 ngày làm việc tuần sau
    with pytest.raises(MeetingArgsError):
        window_of(query(window_start="2026-10-09", window_end="2026-10-05"), SETTINGS, MONDAY_8AM)
    with pytest.raises(MeetingArgsError):
        window_of(query(window_start="2026-10-05", window_end="2026-11-30"), SETTINGS, MONDAY_8AM)
    with pytest.raises(MeetingArgsError):
        window_of(query(window_start="ngày mai"), SETTINGS, MONDAY_8AM)


def test_slots_respect_working_hours_busy_blocks_and_now():
    window = window_of(query(window_start="2026-10-05", window_end="2026-10-06"), SETTINGS, MONDAY_8AM)
    busy = [(at(5, 9, 30), at(5, 10, 30)), (at(5, 11), at(5, 12, 15))]
    slots = free_slots(window, SETTINGS, busy, duration=timedelta(minutes=30))
    assert [(start.strftime("%d %H:%M"), end.strftime("%H:%M")) for start, end in slots] == [
        ("05 10:30", "11:00"), ("05 12:30", "13:00"), ("05 13:00", "13:30"), ("05 13:30", "14:00"),
        ("05 14:00", "14:30")]
    # Sau giờ làm việc thì sang ngày làm việc kế; không bao giờ trước "bây giờ" (làm tròn lên lưới 30 phút).
    late = window_of(query(), SETTINGS, at(5, 16, 50))
    first = free_slots(late, SETTINGS, [], duration=timedelta(minutes=60))[0]
    assert first == (at(6, 9, 30), at(6, 10, 30))
    noon = window_of(query(), SETTINGS, at(5, 12, 10))
    assert free_slots(noon, SETTINGS, [], duration=timedelta(minutes=30))[0][0] == at(5, 12, 30)


def test_slots_skip_weekends_and_honor_earliest_latest():
    window = window_of(query(window_start="2026-10-10", window_end="2026-10-12"), SETTINGS, MONDAY_8AM)
    slots = free_slots(window, SETTINGS, [], duration=timedelta(minutes=90), earliest=14 * 60, latest=17 * 60)
    assert [(s.isoformat(), e.isoformat()) for s, e in slots] == [
        ("2026-10-12T14:00:00+07:00", "2026-10-12T15:30:00+07:00"),
        ("2026-10-12T15:30:00+07:00", "2026-10-12T17:00:00+07:00")]
    assert free_slots(window, SETTINGS, [], duration=timedelta(minutes=540)) == []  # dài hơn giờ làm việc


def test_tool_request_carries_meeting_query():
    outcome = ToolRequestOutcome(tool="calendar_find_free_slots", meeting_query=query())
    assert outcome.meeting_query.duration_minutes == 30
    with pytest.raises(ValueError):
        ToolRequestOutcome(tool="calendar_find_free_slots")
    with pytest.raises(ValueError):
        MeetingQuery(attendee_ids=[], duration_minutes=30)
    with pytest.raises(ValueError):
        MeetingQuery(attendee_ids=["u"], duration_minutes=5)


ORG_EMAILS = frozenset({"an@example.test", "binh@example.test"})
SPEC = EffectSpec(effect_type="meeting_create", recipient_role="", payload_schema={
    "type": "object", "properties": {"summary": {"type": "string"}, "attendees": {"type": "string"}},
    "required": ["summary"]}, kind="tool", tool_id="personal_calendar_create_event", risk_tier="W",
    attendee_field="attendees")
VIEW = EffectCatalogView(requester_id="u-0", known_effect_types=frozenset({"meeting_create"}),
                         effects={"meeting_create": SPEC}, invitees=ORG_EMAILS)


def draft(attendees: str) -> ProposalDraft:
    return ProposalDraft(action="meeting_create", recipient_ref="tool:personal_calendar_create_event",
                         payload=EffectPayload(title="Họp", summary="Họp nhóm",
                                               fields={"summary": "Họp nhóm", "attendees": attendees}))


def test_attendees_must_be_linked_people_of_the_org():
    assert attendee_emails('["An@Example.test", " binh@example.test "]') == ["an@example.test", "binh@example.test"]
    assert attendee_emails("") == [] and attendee_emails("không phải json") is None
    assert outside_org('["an@example.test", "la@example.test"]', ORG_EMAILS) == ["la@example.test"]
    assert check_effect_proposal(draft('["An@example.test"]'), VIEW).kind == "ok"
    repair = check_effect_proposal(draft('["an@example.test", "nguoi-ngoai@example.test"]'), VIEW)
    assert repair.kind == "repair" and ATTENDEE_NOT_IN_ORG in repair.message
    assert "nguoi-ngoai@example.test" in repair.message
    assert check_effect_proposal(draft("an@example.test"), VIEW).kind == "repair"  # không phải mảng JSON
