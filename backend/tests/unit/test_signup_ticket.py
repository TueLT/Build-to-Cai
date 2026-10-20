"""Tự đăng ký org (Spec 098): cookie `cai_signup` ký HMAC (giả mạo, hết hạn, secret khác), slug tên org, mốc đầu ngày theo
giờ Việt Nam, cấu hình `CAI_SIGNUP_DAILY_LIMIT`. Không cần DB.
"""

from datetime import UTC, datetime

import pytest

from runtime_config import ConfigurationError, signup_daily_limit
from task_services.auth import issue_signup_ticket, read_signup_ticket
from task_services.signup import day_start, org_slug
from tests.signin_support import SESSION_SECRET

NOW = 1_800_000_000


def ticket(**overrides):
    values = {"sub": "google-sub-1", "email": "new.admin@example.test", "name": "Người Mới", "now": NOW} | overrides
    return issue_signup_ticket(SESSION_SECRET, **values)


def test_ticket_round_trip_and_expiry():
    read = read_signup_ticket(SESSION_SECRET, ticket(), now=NOW + 60)
    assert (read.sub, read.email, read.name, read.expires_at) == (
        "google-sub-1", "new.admin@example.test", "Người Mới", NOW + 1800)
    assert read_signup_ticket(SESSION_SECRET, ticket(name=None), now=NOW).name is None
    assert read_signup_ticket(SESSION_SECRET, ticket(), now=NOW + 1800) is None


def test_tampered_or_foreign_ticket_is_rejected():
    token = ticket()
    payload, signature = token.split(".")
    other = ticket(email="someone.else@example.test").split(".")[0]
    for bad in (None, "", "abc", f"{other}.{signature}", f"{payload}.{signature[:-2]}AA", f"{payload}.{signature}.x",
                token + "A" * 3000):
        assert read_signup_ticket(SESSION_SECRET, bad, now=NOW) is None
    assert read_signup_ticket("another-session-secret-0123456789abcdef", token, now=NOW) is None
    assert read_signup_ticket(None, token, now=NOW) is None


def test_org_slug_folds_vietnamese_and_limits_length():
    assert org_slug("Trường THPT Đông Đô") == "truong-thpt-dong-do"
    assert org_slug("  Công ty   ABC & Cộng sự!! ") == "cong-ty-abc-cong-su"
    assert org_slug("🙂🙂") == ""
    assert len(org_slug("a" * 30 + " " + "b" * 30)) <= 40 and not org_slug("a" * 39 + " bb").endswith("-")


def test_day_starts_at_midnight_vietnam_time():
    # 17:30 UTC ngày 19 = 00:30 ngày 20 giờ Việt Nam.
    assert day_start(datetime(2026, 10, 19, 17, 30, tzinfo=UTC)) == datetime(2026, 10, 19, 17, 0, tzinfo=UTC)
    assert day_start(datetime(2026, 10, 19, 16, 59, tzinfo=UTC)) == datetime(2026, 10, 18, 17, 0, tzinfo=UTC)


def test_daily_limit_config(monkeypatch):
    monkeypatch.delenv("CAI_SIGNUP_DAILY_LIMIT", raising=False)
    assert signup_daily_limit() == 20
    monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", "0")
    assert signup_daily_limit() == 0
    for bad in ("-1", "abc", "1.5", "10001"):
        monkeypatch.setenv("CAI_SIGNUP_DAILY_LIMIT", bad)
        with pytest.raises(ConfigurationError):
            signup_daily_limit()
