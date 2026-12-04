"""Supervisor chạy nhiều runner trong một task worker (Spec 104 §6) với runner giả là process Python nhỏ."""

import sys
import threading
import time
from pathlib import Path

import pytest

from harness.coordination import supervisor as sup
from observability import heartbeat
from runtime_config import ConfigurationError

FAKE_RUNNER = r'''
import os, signal, sys, time
from pathlib import Path

mode = os.environ.get("FAKE_MODE", "ok")
index = os.environ["CAI_WORKER_INDEX"]
base_log = Path(os.environ["FAKE_LOG"])
# Mỗi process index ghi file riêng: nhiều process cùng append một file trên Windows
# không bảo đảm atomic và có thể làm mất một dòng dù runner đã chạy/heartbeat.
log = base_log.with_name(f"{base_log.name}.{index}")
with log.open("a") as f:
    f.write(f"start {index}\n")
stop = False

def handle(*_):
    global stop
    if mode != "stubborn":
        stop = True

signal.signal(signal.SIGTERM, handle)
if hasattr(signal, "SIGBREAK"):
    signal.signal(signal.SIGBREAK, handle)
if mode == "crash":
    sys.exit(3)
beat = os.environ.get("CAI_WORKER_HEARTBEAT_FILE")
while not stop:
    if beat and mode != "hang":
        Path(beat).write_text(f"{time.time():.3f}\n")
    time.sleep(0.02)
with log.open("a") as f:
    f.write(f"stop {index}\n")
'''


@pytest.fixture
def world(tmp_path):
    script = tmp_path / "fake_runner.py"
    script.write_text(FAKE_RUNNER)
    log = tmp_path / "runner.log"
    log.touch()

    def make(count, mode="ok", **kwargs):
        environ = {"FAKE_MODE": mode, "FAKE_LOG": str(log), "PATH": "/usr/bin:/bin",
                   heartbeat.FILE_ENV: str(tmp_path / "heartbeat"), **kwargs.pop("environ", {})}
        return sup.Supervisor(count, command=[sys.executable, str(script)], environ=environ, **kwargs)

    return make, log, tmp_path


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def lines(log: Path) -> list[str]:
    return [line for path in sorted(log.parent.glob(f"{log.name}.*")) for line in path.read_text().splitlines()]


def test_each_runner_gets_its_own_index_and_heartbeat_and_stops_gracefully(world):
    make, log, tmp = world
    supervisor = make(3)
    supervisor.start()
    try:
        assert wait_for(lambda: all(Path(f"{tmp}/heartbeat.{i}").exists() for i in range(3)))
        assert supervisor.tick() is True
        assert heartbeat.is_fresh({heartbeat.FILE_ENV: str(tmp / "heartbeat")})
    finally:
        supervisor.stop()
    assert sorted(lines(log)) == ["start 0", "start 1", "start 2", "stop 0", "stop 1", "stop 2"]
    assert all(runner.process is None for runner in supervisor.runners)


def test_crashing_runner_is_restarted_then_the_task_gives_up(world, monkeypatch):
    monkeypatch.setattr(sup, "RESTART_BACKOFF", (0.0,))
    monkeypatch.setattr(sup, "MAX_CRASHES", 3)
    make, log, _ = world
    supervisor = make(1, mode="crash")
    stop = threading.Event()
    assert supervisor.run(stop, interval=0.05) == 1
    assert lines(log).count("start 0") == 3


def test_hung_runner_is_killed_and_restarted(world, monkeypatch):
    monkeypatch.setattr(sup, "RESTART_BACKOFF", (0.0,))
    make, log, _ = world
    supervisor = make(1, mode="hang", environ={heartbeat.MAX_AGE_ENV: "0.3"})
    supervisor.start()
    try:
        first = supervisor.runners[0].process
        time.sleep(0.4)
        assert supervisor.tick() is True
        assert first.poll() is not None
        restarted = supervisor.runners[0].process
        assert restarted is not None and restarted is not first
        assert restarted.poll() is None
    finally:
        supervisor.stop()


def test_runner_ignoring_sigterm_is_killed_after_the_grace(world):
    make, log, _ = world
    supervisor = make(2, mode="stubborn", stop_grace=0.3)
    supervisor.start()
    assert wait_for(lambda: len(lines(log)) == 2)
    processes = [runner.process for runner in supervisor.runners]
    started = time.monotonic()
    supervisor.stop()
    assert time.monotonic() - started < 3
    assert all(process.poll() is not None for process in processes)
    assert "stop 0" not in lines(log)


def test_without_heartbeat_file_runners_are_not_checked_for_staleness(world):
    make, log, _ = world
    supervisor = make(1, environ={heartbeat.FILE_ENV: ""})
    supervisor.start()
    try:
        assert wait_for(lambda: lines(log) == ["start 0"])
        assert supervisor.runners[0].heartbeat_file is None
        assert supervisor.tick() is True
    finally:
        supervisor.stop()
    assert lines(log) == ["start 0", "stop 0"]


@pytest.mark.parametrize("raw,expected", [(None, 1), ("", 1), ("8", 8), (" 2 ", 2)])
def test_process_count_from_env(raw, expected):
    environ = {} if raw is None else {sup.PROCESSES_ENV: raw}
    assert sup.processes_from_env(environ) == expected


@pytest.mark.parametrize("raw", ["0", "-1", "abc", "65", "1.5"])
def test_process_count_rejects_bad_values(raw):
    with pytest.raises(ConfigurationError):
        sup.processes_from_env({sup.PROCESSES_ENV: raw})
