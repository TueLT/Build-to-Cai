"""Kết nối PostgreSQL từ biến môi trường; không có URL mặc định cho ứng dụng."""

import os

from sqlalchemy import Engine, create_engine

DATABASE_URL_ENV = "CAI_DATABASE_URL"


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


def libpq_url(url: str) -> str:
    """URL dạng libpq cho psycopg/PostgresSaver (bỏ tiền tố driver SQLAlchemy)."""
    return "postgresql://" + normalize_url(url)[len("postgresql+psycopg://") :]


def create_engine_from_env() -> Engine:
    return create_engine(database_url(), pool_pre_ping=True)
