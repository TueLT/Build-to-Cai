"""Trợ giúp database cho test integration (Spec 030): database theo worker pytest-xdist, dựng schema bằng migration.

Mọi database do test tạo đều suy ra từ `CAI_TEST_DATABASE_URL` (thêm hậu tố), không đụng database khác trên server.

Spec 110: migration chạy bằng vai trò của URL (chủ bảng); app trong test (engine của fixture `engine`) chạy bằng vai trò
đăng nhập `cai_app_test` (thành viên `cai_app_rw`, không superuser, không BYPASSRLS) như vai trò của app ở production, nên
mọi test DB chạy dưới row-level security.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from persistence.db import app_engine
from persistence.rls import APP_ROLE
from persistence.app_role import ensure_app_role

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


TEST_APP_ROLE = "cai_app_test"
TEST_APP_PASSWORD = "cai-app-test-only"


def migrated_engine(url: str) -> Engine:
    """Xóa và dựng lại schema public của database bằng migration tới head; trả engine (vai trò chủ bảng) của database đó.

    Database test không cần bền khi máy sập (mỗi phiên dựng lại): `synchronous_commit = off` cho mọi kết nối mới tới nó,
    commit không chờ ghi WAL xuống đĩa. Commit vẫn thấy ngay ở mọi kết nối như trước."""
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f'ALTER DATABASE "{make_url(url).database}" SET synchronous_commit = off'))
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config_for(url), "head")
    return engine


def app_role_url(url: str) -> str:
    """URL cùng database bằng vai trò đăng nhập của app trong test (cùng lệnh tạo vai trò như deploy, Spec 110 §3)."""
    app_url = make_url(url).set(username=TEST_APP_ROLE, password=TEST_APP_PASSWORD).render_as_string(hide_password=False)
    ensure_app_role(url, app_url)
    return app_url


def app_role_engine(url: str) -> Engine:
    """Engine của app trong test: vai trò không đi qua RLS, đặt phạm vi tenant mỗi transaction."""
    return app_engine(app_role_url(url))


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


@contextmanager
def personal_accounts_allowed(engine: Engine, org_id: str, principal_ids, connector_id: str) -> Iterator[None]:
    """Spec 164: những người này luôn cho mọi agent dùng tài khoản riêng của họ ở connector trong khối `with` — cho test
    của luồng trước Spec 164 (agent gọi tool cá nhân mà không hỏi). Ra khỏi khối thì xóa đúng các dòng đã thêm."""
    ids = [f"ccon_{uuid.uuid4().hex}" for _ in principal_ids]
    with engine.begin() as conn:
        for consent_id, principal_id in zip(ids, principal_ids, strict=True):
            conn.execute(text("INSERT INTO connector_consents (consent_id, org_id, principal_id, connector_id, scope) "
                              "VALUES (:id, :org, :principal, :connector, 'always') ON CONFLICT DO NOTHING"),
                         {"id": consent_id, "org": org_id, "principal": principal_id, "connector": connector_id})
    try:
        yield
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM connector_consents WHERE consent_id = ANY(:ids)"), {"ids": ids})
