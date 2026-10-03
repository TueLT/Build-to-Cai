"""Trợ giúp database cho test integration (Spec 030): database theo worker pytest-xdist, dựng schema bằng migration.

Mọi database do test tạo đều suy ra từ `CAI_TEST_DATABASE_URL` (thêm hậu tố), không đụng database khác trên server.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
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


@contextmanager
def org_plan_first(engine: Engine, org_id: str) -> Iterator[None]:
    """Org chạy `plan_first` cho mọi người (công tắc org tắt `auto`, Spec 054 §1) trong khối `with` — cho test của luồng
    trước Spec 054 (cổng "có điều tra không?", kế hoạch chờ duyệt). Thêm một revision `org_model_settings` chép giá trị của
    revision hiện hành (nếu có) với `auto_mode_disabled = true`; ra khỏi khối thì xóa đúng revision đó. Không có FK nên
    dùng được trước khi seed Template."""
    key = f"test-plan-first-{uuid.uuid4().hex}"
    fields = ("max_output_tokens", "model_ref", "max_model_steps", "tree_max_model_steps", "reasoning_summary",
              "max_tokens", "tree_max_tokens", "tree_max_seconds")
    with engine.begin() as conn:
        current = conn.execute(text("SELECT * FROM org_model_settings WHERE org_id = :org ORDER BY revision DESC LIMIT 1"),
                               {"org": org_id}).mappings().first()
        values = {field: (current[field] if current else None) for field in fields}
        conn.execute(text(
            f"INSERT INTO org_model_settings (org_id, revision, {', '.join(fields)}, auto_mode_disabled, actor_id,"
            f" idempotency_key, request_digest) VALUES (:org, :revision, {', '.join(':' + f for f in fields)}, true,"
            " 'test', :key, 'test')"),
            {"org": org_id, "revision": (current["revision"] if current else 0) + 1, "key": key, **values})
    try:
        yield
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM org_model_settings WHERE org_id = :org AND idempotency_key = :key"),
                         {"org": org_id, "key": key})


def set_approval_mode(engine: Engine, org_id: str, principal_id: str, mode: str | None) -> None:
    """Chế độ duyệt của một người (Spec 054 §1) cho test; None = xóa dòng (về mặc định `auto`). DB test dùng chung trong
    phiên nên test đặt `plan_first` phải trả về None khi xong."""
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM user_preferences WHERE org_id = :org AND principal_id = :principal"),
                     {"org": org_id, "principal": principal_id})
        if mode is not None:
            conn.execute(text("INSERT INTO user_preferences (org_id, principal_id, approval_mode) "
                              "VALUES (:org, :principal, :mode)"), {"org": org_id, "principal": principal_id, "mode": mode})
