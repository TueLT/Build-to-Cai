"""Readiness của API trên PostgreSQL thật (Spec 103 §4): ready khi schema ở head của Alembic hoặc mới hơn image,
not_ready khi alembic_version cũ hơn head (migration chưa chạy). Không sửa `alembic_version` của DB test dùng chung: các
trường hợp lệch head chạy trên một transaction rollback."""

from contextlib import contextmanager

from sqlalchemy import text

from api.health import known_revisions, migration_heads, readiness


def test_ready_at_head(engine):
    assert len(migration_heads()) == 1, "chỉ được có một head Alembic"
    assert readiness(engine).status == "ready"


def _at_version(owner_engine, version):
    class AtVersion:
        """Engine trả một connection đã đổi alembic_version trong transaction chưa commit (rollback khi thoát). Đổi bằng
        vai trò chủ bảng: vai trò app chỉ được đọc `alembic_version` (Spec 110 §3)."""

        @contextmanager
        def connect(self):
            with owner_engine.connect() as conn:
                transaction = conn.begin()
                if version is None:
                    conn.execute(text("DELETE FROM alembic_version"))
                else:
                    conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": version})
                try:
                    yield conn
                finally:
                    transaction.rollback()

    return AtVersion()


def test_pending_when_database_is_behind_head(engine, owner_engine):
    (head,) = migration_heads()
    older = next(revision for revision in known_revisions() if revision != head)
    for version in (older, None):
        result = readiness(_at_version(owner_engine, version))
        assert result.status == "not_ready" and result.reason == "migrations_pending"
    assert readiness(engine).status == "ready"


def test_ready_when_a_newer_image_already_migrated(owner_engine):
    """Rolling deploy và rollback: DB ở revision image này không biết (mới hơn) thì task cũ vẫn ready."""
    assert readiness(_at_version(owner_engine, "9999_from_a_newer_image")).status == "ready"
