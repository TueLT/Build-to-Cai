"""Nhịp của vòng tự nạp corpus (Spec 093 §3): biến môi trường, `0` = tắt, mỗi lúc tối đa một lượt."""

import pytest

from knowledge.corpus_autoload import INTERVAL_ENV, CorpusAutoloadLoop, autoload_interval_from_env
from runtime_config import ConfigurationError


class Autoloader:
    def __init__(self) -> None:
        self.runs = 0

    def run_once(self):
        self.runs += 1
        return []


def test_interval_defaults_to_60_and_rejects_bad_values(monkeypatch):
    monkeypatch.delenv(INTERVAL_ENV, raising=False)
    assert autoload_interval_from_env() == 60
    monkeypatch.setenv(INTERVAL_ENV, "0")
    assert autoload_interval_from_env() == 0
    for bad in ("-1", "abc", "inf", ""):
        monkeypatch.setenv(INTERVAL_ENV, bad)
        with pytest.raises(ConfigurationError):
            autoload_interval_from_env()


def test_zero_interval_never_starts_a_pass():
    started = []
    loop = CorpusAutoloadLoop(Autoloader(), 0, spawn=started.append)
    assert not loop.tick() and not loop.tick()
    assert started == []


def test_one_pass_at_a_time_on_the_interval():
    clock = [1000.0]
    started = []
    autoloader = Autoloader()
    loop = CorpusAutoloadLoop(autoloader, 60, spawn=started.append, clock=lambda: clock[0])
    assert loop.tick()  # lượt đầu chạy ngay
    clock[0] += 120
    assert not loop.tick()  # lượt trước chưa xong
    started.pop()()
    assert autoloader.runs == 1
    assert loop.tick()  # đã quá nhịp kể từ lượt trước
    started.pop()()
    clock[0] += 30
    assert not loop.tick()  # chưa tới nhịp
    clock[0] += 31
    assert loop.tick()


def test_a_failing_pass_releases_the_loop():
    class Broken:
        def run_once(self):
            raise RuntimeError("lỗi tổng hợp")

    started = []
    clock = [0.0]
    loop = CorpusAutoloadLoop(Broken(), 1, spawn=started.append, clock=lambda: clock[0])
    assert loop.tick()
    started.pop()()  # lỗi chỉ log
    clock[0] += 2
    assert loop.tick()
