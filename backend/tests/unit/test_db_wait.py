"""`--wait` của db_bootstrap và db_migrate (Spec 105 §3): thử lại khi PostgreSQL chưa nhận kết nối, hết hạn thì ném lỗi
cuối; lỗi khác (sai cấu hình, lỗi SQL) không thử lại."""

import psycopg
import pytest

from scripts import db_bootstrap, db_migrate


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _flaky(failures: int, result="ok", error=psycopg.OperationalError):
    calls = {"n": 0}

    def call(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] <= failures:
            raise error("connection refused")
        return result
    return call, calls


def test_bootstrap_retries_until_postgres_accepts(monkeypatch):
    clock = FakeClock()
    call, calls = _flaky(3, result=["xong"])
    monkeypatch.setattr(db_bootstrap, "bootstrap", call)
    assert db_bootstrap.bootstrap_when_ready(object(), wait_seconds=60, sleep=clock.sleep, clock=clock) == ["xong"]
    assert calls["n"] == 4 and clock.sleeps == [db_bootstrap.RETRY_SECONDS] * 3


def test_bootstrap_gives_up_after_wait_and_does_not_retry_other_errors(monkeypatch):
    clock = FakeClock()
    call, calls = _flaky(100)
    monkeypatch.setattr(db_bootstrap, "bootstrap", call)
    with pytest.raises(psycopg.OperationalError):
        db_bootstrap.bootstrap_when_ready(object(), wait_seconds=10, sleep=clock.sleep, clock=clock)
    assert calls["n"] == 5  # 0, 3, 6, 9, 12 giây

    call, calls = _flaky(1, error=psycopg.errors.InsufficientPrivilege)
    monkeypatch.setattr(db_bootstrap, "bootstrap", call)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db_bootstrap.bootstrap_when_ready(object(), wait_seconds=60, sleep=clock.sleep, clock=clock)
    assert calls["n"] == 1


def test_bootstrap_without_wait_tries_once(monkeypatch):
    clock = FakeClock()
    call, calls = _flaky(1)
    monkeypatch.setattr(db_bootstrap, "bootstrap", call)
    with pytest.raises(psycopg.OperationalError):
        db_bootstrap.bootstrap_when_ready(object(), wait_seconds=0, sleep=clock.sleep, clock=clock)
    assert calls["n"] == 1 and clock.sleeps == []


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_migrate_waits_for_login(monkeypatch):
    clock = FakeClock()
    call, calls = _flaky(2, result=_Conn())
    monkeypatch.setattr(db_migrate.psycopg, "connect", call)
    db_migrate.wait_for_database("postgresql://m:p@db:5432/cai", wait_seconds=30, sleep=clock.sleep, clock=clock)
    assert calls["n"] == 3 and clock.now == 2 * db_migrate.RETRY_SECONDS


def test_migrate_main_reports_missing_config(monkeypatch, capsys):
    monkeypatch.delenv("CAI_DATABASE_URL", raising=False)
    monkeypatch.delenv("CAI_ADMIN_DATABASE_URL", raising=False)
    assert db_migrate.main([]) == 2
    assert "db-migrate:" in capsys.readouterr().err


def test_await_head_gives_up_when_schema_stays_behind(monkeypatch):
    clock = FakeClock()

    class Conn(_Conn):
        def execute(self, _query):
            return [("0001_old",)]

    monkeypatch.setattr(db_migrate.psycopg, "connect", lambda *_a, **_k: Conn())
    monkeypatch.setattr("api.health.schema_behind", lambda current: True)
    with pytest.raises(TimeoutError):
        db_migrate.await_head("postgresql://a:p@db/cai", wait_seconds=7, sleep=clock.sleep, clock=clock)
    assert clock.sleeps == [db_migrate.RETRY_SECONDS] * 3
