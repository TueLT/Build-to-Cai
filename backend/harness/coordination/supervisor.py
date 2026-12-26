"""Nhiều process runner trong một task worker (Spec 104 §6): `python -m harness.coordination.supervisor`.

Một runner xử lý một request tới điểm dừng đầu tiên rồi mới claim request khác, phần lớn thời gian là chờ model. Một
task ECS vì vậy chạy `CAI_WORKER_PROCESSES` runner (mặc định 1) để dùng hết CPU/bộ nhớ của task; nhiều process an toàn
nhờ claim/lease của request và leader lock (Spec 029 §1).

- Mỗi runner con có heartbeat riêng `<CAI_WORKER_HEARTBEAT_FILE>.<i>` và `CAI_WORKER_INDEX=<i>`. Supervisor ghi file
  heartbeat chính (file mà health check của ECS đọc) mỗi lượt kiểm khi vẫn quản lý được mọi runner.
- Runner chết thì khởi động lại sau thời gian chờ tăng dần; runner treo (heartbeat cũ quá
  `CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS`, sau thời gian khởi động bằng chừng đó) bị kill rồi khởi động lại, lease của nó
  hết hạn thì request được claim lại. Một runner chết `MAX_CRASHES` lần trong `CRASH_WINDOW` giây (vd cấu hình sai) thì
  supervisor dừng mọi runner và thoát mã 1 để ECS thay task (deploy mới thì circuit breaker rollback).
- SIGTERM/SIGINT: chuyển SIGTERM cho mọi runner (runner làm nốt lượt đang chạy rồi dừng), chờ tối đa
  `CAI_WORKER_STOP_GRACE_SECONDS` (mặc định 110, dưới `stopTimeout` 120 của task) rồi SIGKILL runner còn lại.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from observability import heartbeat
from observability.logs import configure_logging
from runtime_config import ConfigurationError

logger = logging.getLogger("cai.worker.supervisor")

PROCESSES_ENV = "CAI_WORKER_PROCESSES"
INDEX_ENV = "CAI_WORKER_INDEX"
STOP_GRACE_ENV = "CAI_WORKER_STOP_GRACE_SECONDS"
MAX_PROCESSES = 64
RUNNER_COMMAND = (sys.executable, "-m", "harness.coordination.runner")
CHECK_INTERVAL = 5.0
RESTART_BACKOFF = (1.0, 2.0, 5.0, 10.0, 30.0)
CRASH_WINDOW = 300.0
MAX_CRASHES = 5
DEFAULT_STOP_GRACE = 110.0


def processes_from_env(environ: Mapping[str, str] | None = None) -> int:
    raw = (environ if environ is not None else os.environ).get(PROCESSES_ENV, "").strip() or "1"
    try:
        count = int(raw)
    except ValueError:
        count = 0
    if not 1 <= count <= MAX_PROCESSES:
        raise ConfigurationError(f"{PROCESSES_ENV} phải là số nguyên từ 1 tới {MAX_PROCESSES}")
    return count


@dataclass
class Runner:
    index: int
    heartbeat_file: str | None
    process: subprocess.Popen | None = None
    started_at: float = 0.0
    restart_at: float | None = None
    crashes: deque = field(default_factory=deque)


class Supervisor:
    def __init__(self, count: int, *, command: Sequence[str] = RUNNER_COMMAND, environ: Mapping[str, str] | None = None,
                 clock: Callable[[], float] = time.monotonic, stop_grace: float | None = None) -> None:
        self._environ = dict(os.environ if environ is None else environ)
        self._command = list(command)
        self._clock = clock
        self._main_heartbeat = self._environ.get(heartbeat.FILE_ENV) or None
        self._max_age = float(self._environ.get(heartbeat.MAX_AGE_ENV, heartbeat.DEFAULT_MAX_AGE))
        grace = stop_grace if stop_grace is not None else self._environ.get(STOP_GRACE_ENV, DEFAULT_STOP_GRACE)
        self._stop_grace = float(grace)
        self.runners = [Runner(index, f"{self._main_heartbeat}.{index}" if self._main_heartbeat else None)
                        for index in range(count)]

    def _child_environ(self, runner: Runner) -> dict[str, str]:
        child = {**self._environ, INDEX_ENV: str(runner.index)}
        if runner.heartbeat_file:
            child[heartbeat.FILE_ENV] = runner.heartbeat_file
        return child

    def _spawn(self, runner: Runner) -> None:
        if runner.heartbeat_file:
            try:
                os.unlink(runner.heartbeat_file)
            except FileNotFoundError:
                pass
        options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {})
        runner.process = subprocess.Popen(self._command, env=self._child_environ(runner), **options)
        runner.started_at = self._clock()
        runner.restart_at = None
        logger.info("runner %s chạy (pid %s)", runner.index, runner.process.pid)

    def start(self) -> None:
        for runner in self.runners:
            self._spawn(runner)
        self._beat()

    def _hung(self, runner: Runner) -> bool:
        if not runner.heartbeat_file or self._clock() - runner.started_at <= self._max_age:
            return False
        return not heartbeat.is_fresh({heartbeat.FILE_ENV: runner.heartbeat_file,
                                       heartbeat.MAX_AGE_ENV: str(self._max_age)})

    def _record_crash(self, runner: Runner, reason: str) -> bool:
        """Ghi một lần runner chết; False khi runner chết quá `MAX_CRASHES` lần trong `CRASH_WINDOW`."""
        now = self._clock()
        runner.crashes.append(now)
        while runner.crashes and now - runner.crashes[0] > CRASH_WINDOW:
            runner.crashes.popleft()
        if len(runner.crashes) >= MAX_CRASHES:
            logger.error("runner %s %s %s lần trong %ss; dừng task", runner.index, reason, len(runner.crashes),
                         int(CRASH_WINDOW))
            return False
        delay = RESTART_BACKOFF[min(len(runner.crashes), len(RESTART_BACKOFF)) - 1]
        runner.restart_at = now + delay
        logger.warning("runner %s %s; khởi động lại sau %ss", runner.index, reason, delay)
        return True

    def tick(self) -> bool:
        """Một lượt kiểm: khởi động lại runner chết/treo tới hạn; False khi phải dừng cả task."""
        for runner in self.runners:
            process = runner.process
            if process is not None:
                code = process.poll()
                if code is None and self._hung(runner):
                    process.kill()
                    process.wait()
                    runner.process = None
                    if not self._record_crash(runner, "treo (heartbeat cũ)"):
                        return False
                elif code is not None:
                    runner.process = None
                    if not self._record_crash(runner, f"thoát mã {code}"):
                        return False
            if runner.process is None and runner.restart_at is not None and self._clock() >= runner.restart_at:
                self._spawn(runner)
        self._beat()
        return True

    def _beat(self) -> None:
        if not self._main_heartbeat:
            return
        try:
            heartbeat.beat({heartbeat.FILE_ENV: self._main_heartbeat})
        except OSError:
            logger.warning("không ghi được heartbeat của supervisor", exc_info=True)

    def stop(self) -> None:
        running = [runner.process for runner in self.runners if runner.process is not None]
        for process in running:
            if process.poll() is None:
                process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
        deadline = self._clock() + self._stop_grace
        for process in running:
            try:
                process.wait(timeout=max(0.0, deadline - self._clock()))
            except subprocess.TimeoutExpired:
                logger.warning("runner pid %s chưa dừng sau %ss; kill", process.pid, int(self._stop_grace))
                process.kill()
                process.wait()
        for runner in self.runners:
            runner.process = None

    def run(self, stop: threading.Event, *, interval: float = CHECK_INTERVAL) -> int:
        self.start()
        healthy = True
        while not stop.is_set():
            if not self.tick():
                healthy = False
                break
            stop.wait(interval)
        self.stop()
        return 0 if healthy else 1


def main() -> int:
    configure_logging("worker")
    count = processes_from_env()
    stop = threading.Event()

    def request_stop(*_: object) -> None:
        stop.set()
        logger.info("nhận tín hiệu dừng, chuyển cho %s runner", count)

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, request_stop)
    supervisor = Supervisor(count)
    logger.info("supervisor chạy %s runner", count)
    code = supervisor.run(stop)
    logger.info("supervisor dừng (mã %s)", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
