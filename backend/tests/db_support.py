"""Trợ giúp database cho test integration (Spec 030): database theo worker pytest-xdist, dựng schema bằng migration.

Mọi database do test tạo đều suy ra từ `CAI_TEST_DATABASE_URL` (thêm hậu tố), không đụng database khác trên server.
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parents[1]


def derived_database_url(url: str, suffix: str | None) -> str:
    """URL cùng server với tên database thêm `_<suffix>` (ví dụ `cai_test_gw0`); không có suffix thì giữ nguyên."""
    if not suffix:
        return url
    parsed = make_url(url)
    return parsed.set(database=f"{parsed.database}_{suffix}").render_as_string(hide_password=False)


def ensure_database(url: str) -> None:
    """Tạo database nếu chưa có (kết nối database bảo trì `postgres` của cùng server)."""
    parsed = make_url(url)
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :name"),
                                  {"name": parsed.database}).first()
            if exists is None:
                conn.execute(text(f'CREATE DATABASE "{parsed.database}"'))
    finally:
        admin.dispose()


def alembic_config_for(url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = url
    return config


def migrated_engine(url: str) -> Engine:
    """Xóa và dựng lại schema public của database bằng migration tới head; trả engine của database đó."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config_for(url), "head")
    return engine
