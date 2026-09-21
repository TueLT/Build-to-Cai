from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from api.schemas.configuration import CreateRoutineCommand, UpdateRoutineCommand
from task_services.routines import next_daily


def make(**changes):
    return CreateRoutineCommand(**(dict(agent_id="agent-headline", task_content="Kiểm tra headline fixture",
        schedule="09:00", timezone="Asia/Ho_Chi_Minh", enabled=True) | changes))


def test_daily_timezone_and_exact_boundary():
    before = datetime(2026, 9, 21, 1, 59, tzinfo=UTC)
    due = next_daily("09:00", "Asia/Ho_Chi_Minh", before)
    assert due == datetime(2026, 9, 21, 2, 0, tzinfo=UTC)
    assert next_daily("09:00", "Asia/Ho_Chi_Minh", due) == datetime(2026, 9, 22, 2, 0, tzinfo=UTC)


def test_daily_cron_contract_is_normalized():
    assert make(schedule="0 9 * * *").schedule == "09:00"
    assert UpdateRoutineCommand(expected_version=0, schedule="30 18 * * *").schedule == "18:30"


@pytest.mark.parametrize("schedule", ["25:00", "09:60", "*/5 * * * *", "0 9 * * 1", "bad"])
def test_unsupported_schedules_rejected(schedule):
    with pytest.raises(ValidationError):
        make(schedule=schedule)


def test_unknown_timezone_and_naive_time_rejected():
    with pytest.raises(ValidationError):
        make(timezone="invalid/timezone")
    with pytest.raises(ValueError):
        next_daily("09:00", "Asia/Ho_Chi_Minh", datetime(2026, 9, 21))
