"""Readiness của API trên PostgreSQL thật (Spec 103 §4): ready khi schema ở head của Alembic, not_ready khi
alembic_version lệch head (migration chưa chạy). Không sửa `alembic_version` của DB test dùng chung: trường hợp lệch head
chạy trên một transaction rollback."""

from contextlib import contextmanager

from sqlalchemy import text

from api.health import migration_heads, readiness


def test_ready_at_head(engine):
    assert len(migration_heads()) == 1, "chỉ được có một head Alembic"
    assert readiness(engine).status == "ready"


def test_pending_when_database_is_behind_head(engine):
    class BehindHead:
        """Engine trả một connection đã đổi alembic_version trong transaction chưa commit (rollback khi thoát)."""

        @contextmanager
        def connect(self):
            with engine.connect() as conn:
                transaction = conn.begin()
                conn.execute(text("UPDATE alembic_version SET version_num = 'not-a-revision'"))
                try:
                    yield conn
                finally:
                    transaction.rollback()

    result = readiness(BehindHead())
    assert result.status == "not_ready" and result.reason == "migrations_pending"
    assert readiness(engine).status == "ready"
