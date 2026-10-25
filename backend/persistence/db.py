"""Kết nối PostgreSQL từ biến môi trường; không có URL mặc định cho ứng dụng.

Hai vai trò (Spec 110, ADR 020):

- `CAI_DATABASE_URL`: vai trò của app (API, worker) — thành viên `cai_app_rw`, không superuser, không BYPASSRLS, không sở
  hữu bảng. Engine của app đặt phạm vi tenant ở đầu mỗi transaction (`persistence.tenancy`). Ở `CAI_ENV=production` app
  từ chối khởi động nếu vai trò này đi qua RLS (`require_rls_role`).
- `CAI_ADMIN_DATABASE_URL`: vai trò chạy migration (chủ bảng), bảng checkpoint và lệnh quản trị; thiếu thì dùng
  `CAI_DATABASE_URL` (máy dev một vai trò).
"""

import os
import time
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine, create_engine

from persistence import tenancy

DATABASE_URL_ENV = "CAI_DATABASE_URL"
ADMIN_DATABASE_URL_ENV = "CAI_ADMIN_DATABASE_URL"


class DatabaseNotConfigured(RuntimeError):
    pass


def normalize_url(url: str) -> str:
    """Nhận postgresql://… và ép driver psycopg 3 (ADR 005)."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise DatabaseNotConfigured(f"{DATABASE_URL_ENV} phải là URL PostgreSQL")


def database_url() -> str:
    url = os.environ.get(DATABASE_URL_ENV)
    if not url:
        raise DatabaseNotConfigured(f"Chưa đặt {DATABASE_URL_ENV}")
    return normalize_url(url)


def admin_database_url() -> str:
    """URL của vai trò migration/quản trị; thiếu thì URL của app."""
    url = os.environ.get(ADMIN_DATABASE_URL_ENV)
    return normalize_url(url) if url else database_url()


def libpq_url(url: str) -> str:
    """URL dạng libpq cho psycopg/PostgresSaver (bỏ tiền tố driver SQLAlchemy)."""
    return "postgresql://" + normalize_url(url)[len("postgresql+psycopg://") :]


def app_engine(url: str, **kwargs) -> Engine:
    """Engine có phạm vi tenant (mọi engine của app và test phải đi qua đây)."""
    return tenancy.install(create_engine(url, pool_pre_ping=True, **kwargs))


def create_engine_from_env() -> Engine:
    return app_engine(database_url())


def create_admin_engine_from_env() -> Engine:
    """Engine cho lệnh quản trị (seed Template, tạo org, script vận hành): vai trò quản trị, vẫn đặt phạm vi để chạy được
    cả khi chỉ có một URL (vai trò app) — lệnh tự vào `system_scope`."""
    return app_engine(admin_database_url())


def require_rls_role(engine: Engine, environment: str) -> None:
    """Spec 110 §3: ở production vai trò của app không được đi qua RLS; môi trường khác chỉ cảnh báo."""
    reason = tenancy.bypasses_rls(engine)
    if reason is None:
        return
    message = (f"{DATABASE_URL_ENV}: {reason}; row-level security không có hiệu lực. Dùng vai trò app (thành viên "
               "cai_app_rw) cho API/worker và đặt vai trò migration ở " + ADMIN_DATABASE_URL_ENV + ".")
    if environment == "production":
        raise RuntimeError(message)
    import logging

    logging.getLogger(__name__).warning(message)


def wait_advisory_lock(conn: Any, key: int, *, poll_seconds: float = 1.0,
                       sleep: Callable[[float], None] = time.sleep) -> None:
    """Lấy advisory lock phiên trên `conn` (psycopg, autocommit) bằng `pg_try_advisory_lock` lặp lại.

    Không chờ trong `pg_advisory_lock`: phiên chờ trong một câu lệnh giữ snapshot, mà `setup()` của bảng checkpoint
    LangGraph dựng index `CONCURRENTLY` (chờ mọi snapshot cũ hơn trong database), nên phiên giữ khóa sẽ chờ ngược phiên
    đang chờ khóa và cả hai treo (Spec 105 §3)."""
    while not conn.execute("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()[0]:
        sleep(poll_seconds)
