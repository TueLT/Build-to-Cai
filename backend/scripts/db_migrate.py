"""Migrate của mỗi lần deploy trên Railway (Spec 105 §3), nơi các service deploy cùng lúc và không xếp thứ tự được.

    python -m scripts.db_migrate [--wait 900]               # service db-admin, sau db_bootstrap
    python -m scripts.db_migrate --await-head [--wait 1200]  # pre-deploy của worker

Mặc định: ba bước như `npm run db:migrate` và task admin trên AWS: `alembic upgrade head`, bảng checkpoint, vai trò app
(`persistence.app_role ensure`), bằng vai trò migration (`CAI_ADMIN_DATABASE_URL`). Cả ba chạy dưới một advisory lock
của PostgreSQL (`wait_advisory_lock`), nên chạy hai lần cùng lúc thì lần sau chờ rồi thấy không còn việc gì. `--wait N`
thử lại kết nối tới N giây trong khi database đang khởi động hoặc vai trò chưa có (lần dựng đầu); hết hạn thì thoát mã 1.

`--await-head`: không migrate, chỉ chờ (bằng vai trò app, `CAI_DATABASE_URL`) tới khi schema không còn cũ hơn image, như
`/api/health/ready` của api. Worker dùng làm pre-deploy để bản mới không chạy trên schema cũ, mà không cần giữ mật khẩu
của vai trò migration. Hết hạn thì thoát mã 1: deploy dừng, bản cũ vẫn chạy.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config

from persistence.app_role import ensure_app_role
from persistence.checkpoint import setup_checkpoint_schema
from persistence.db import (
    DatabaseNotConfigured,
    admin_database_url,
    database_url,
    libpq_url,
    wait_advisory_lock,
)

BACKEND = Path(__file__).resolve().parents[1]
# Khóa advisory riêng của bước migrate (khác khóa của bảng checkpoint).
MIGRATE_LOCK_KEY = 0x6361_6D69  # "cami"
RETRY_SECONDS = 3.0


def wait_for_database(url: str, *, wait_seconds: float, sleep: Callable[[float], None] = time.sleep,
                      clock: Callable[[], float] = time.monotonic) -> None:
    """Chờ tới khi đăng nhập được bằng `url` (database lên, vai trò đã có); hết `wait_seconds` thì ném lỗi cuối."""
    deadline = clock() + wait_seconds
    while True:
        try:
            with psycopg.connect(libpq_url(url), connect_timeout=10):
                return
        except psycopg.OperationalError:
            if clock() >= deadline:
                raise
            sleep(RETRY_SECONDS)


def await_head(url: str, *, wait_seconds: float, sleep: Callable[[float], None] = time.sleep,
               clock: Callable[[], float] = time.monotonic) -> list[str]:
    """Chờ tới khi `alembic_version` không cũ hơn image; trả các revision hiện có."""
    from api.health import schema_behind

    deadline = clock() + wait_seconds
    while True:
        try:
            with psycopg.connect(libpq_url(url), connect_timeout=10) as conn:
                current = {row[0] for row in conn.execute("SELECT version_num FROM alembic_version")}
            if not schema_behind(current):
                return sorted(current)
            error: psycopg.Error | None = None
        except (psycopg.OperationalError, psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege) as exc:
            error = exc  # database chưa lên, vai trò app chưa có hoặc chưa migrate lần nào
        if clock() >= deadline:
            if error is not None:
                raise error
            raise TimeoutError("schema vẫn cũ hơn image")
        sleep(RETRY_SECONDS)


def _current_revisions(conn: psycopg.Connection) -> set[str]:
    try:
        return {row[0] for row in conn.execute("SELECT version_num FROM alembic_version")}
    except psycopg.errors.UndefinedTable:
        return set()


def migrate(admin_url: str, app_url: str) -> list[str]:
    """Ba bước dưới advisory lock; trả các dòng tóm tắt (không có mật khẩu)."""
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = admin_url
    from api.health import known_revisions

    with psycopg.connect(libpq_url(admin_url), autocommit=True) as lock:
        wait_advisory_lock(lock, MIGRATE_LOCK_KEY)
        try:
            current = _current_revisions(lock)
            # Database ở revision image không biết: bản mới hơn đã migrate, đây là bản cũ deploy lại (quay lui). Schema
            # không hạ (expand/contract), nên bỏ qua Alembic thay vì lỗi "Can't locate revision".
            newer = bool(current) and not current <= known_revisions()
            if not newer:
                command.upgrade(config, "head")
            setup_checkpoint_schema(admin_url)
            role = ensure_app_role(admin_url, app_url)
        finally:
            lock.execute("SELECT pg_advisory_unlock(%s)", (MIGRATE_LOCK_KEY,))
    lines = ["alembic: database mới hơn image, không migrate" if newer else "alembic: head", "bảng checkpoint: mới nhất"]
    lines.append(f"vai trò app '{role}': thành viên cai_app_rw" if role else "vai trò app trùng vai trò migration")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate dưới advisory lock, hoặc chờ schema tới head (Spec 105 §3).")
    parser.add_argument("--wait", type=float, default=0, help="giây chờ database và vai trò sẵn sàng")
    parser.add_argument("--await-head", action="store_true", help="không migrate, chờ schema tới head bằng vai trò app")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        if args.await_head:
            lines = [f"schema: {', '.join(await_head(database_url(), wait_seconds=args.wait))}"]
        else:
            admin_url, app_url = admin_database_url(), database_url()
            wait_for_database(admin_url, wait_seconds=args.wait)
            lines = migrate(admin_url, app_url)
    except DatabaseNotConfigured as error:
        print(f"db-migrate: {error}", file=sys.stderr)
        return 2
    except TimeoutError as error:
        print(f"db-migrate: {error}", file=sys.stderr)
        return 1
    except psycopg.Error as error:
        # Không in thông điệp của server (có thể nêu tên vai trò/host); loại lỗi và SQLSTATE là đủ để tra.
        print(f"db-migrate: lỗi PostgreSQL {type(error).__name__} ({getattr(error, 'sqlstate', None)})", file=sys.stderr)
        return 1
    for line in lines:
        print(f"db-migrate: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
