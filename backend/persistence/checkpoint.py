"""LangGraph checkpointer PostgreSQL (P03.1, ADR 005).

PostgresSaver tự quản lý bảng checkpoint của nó (`setup()`), tách khỏi migration Alembic
của platform; checkpoint giữ execution state, không thay run/decision/effect records.

Fencing (Spec 044): `FencedPostgresSaver` ghi checkpoint (`put`, `put_writes`) trong lúc giữ `FOR SHARE` trên dòng request
của lượt đang chạy (`persistence.lease_fence.guard`). Với `durability="sync"` checkpoint của bước N được ghi trước khi
bước N+1 bắt đầu, nên worker đã mất lease dừng ở đây: không ghi checkpoint của bước vừa xong, không chạy bước kế. Ngoài
lượt worker (không có fence) hành vi như `PostgresSaver`.

Vai trò của app (Spec 110) không có quyền DDL: bảng checkpoint dựng bằng vai trò migration (`python -m persistence.checkpoint
setup`, chạy trong `npm run db:migrate`). Worker chỉ gọi `setup()` khi bảng chưa ở migration mới nhất của thư viện (máy dev
một vai trò); thiếu quyền thì dừng với thông báo chạy migrate.
"""

import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver

from persistence.db import libpq_url
from persistence.lease_fence import guard

# Nhiều process worker khởi động cùng lúc (Spec 029 §1): `setup()` tạo bảng/ghi migration của checkpointer, nên
# chạy tuần tự dưới advisory lock để hai process không cùng tạo bảng trên DB mới.
CHECKPOINT_SETUP_LOCK_KEY = 4_811_926_305_140_003


class FencedCheckpointWrites:
    """Mixin cho checkpointer LangGraph: chỉ ghi khi lượt worker hiện hành còn giữ lease (Spec 044), raise `LeaseLost`
    nếu không. Đặt trước lớp saver trong MRO."""

    def put(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        with guard():
            return super().put(config, checkpoint, metadata, new_versions)

    def put_writes(self, config: Any, writes: Sequence[tuple[str, Any]], task_id: str, task_path: str = "") -> None:
        with guard():
            super().put_writes(config, writes, task_id, task_path)


class FencedPostgresSaver(FencedCheckpointWrites, PostgresSaver):
    """PostgresSaver của worker: ghi checkpoint có fencing (Spec 044)."""


class CheckpointSchemaMissing(RuntimeError):
    pass


def checkpoint_schema_current(conn: psycopg.Connection) -> bool:
    """Bảng checkpoint đã ở migration mới nhất của thư viện (không cần DDL)."""
    exists = conn.execute("SELECT to_regclass('checkpoint_migrations') IS NOT NULL").fetchone()[0]
    if not exists:
        return False
    latest = conn.execute("SELECT max(v) FROM checkpoint_migrations").fetchone()[0]
    return latest is not None and latest >= len(PostgresSaver.MIGRATIONS) - 1


def setup_checkpoint_schema(database_url: str) -> None:
    """Dựng/cập nhật bảng checkpoint (vai trò có quyền DDL), tuần tự dưới advisory lock."""
    with PostgresSaver.from_conn_string(libpq_url(database_url)) as saver:
        with psycopg.connect(libpq_url(database_url), autocommit=True) as lock:
            lock.execute("SELECT pg_advisory_lock(%s)", (CHECKPOINT_SETUP_LOCK_KEY,))
            try:
                saver.setup()
            finally:
                lock.execute("SELECT pg_advisory_unlock(%s)", (CHECKPOINT_SETUP_LOCK_KEY,))


@contextmanager
def postgres_checkpointer(database_url: str) -> Iterator[PostgresSaver]:
    with psycopg.connect(libpq_url(database_url), autocommit=True) as probe:
        current = checkpoint_schema_current(probe)
    if not current:
        try:
            setup_checkpoint_schema(database_url)
        except psycopg.errors.InsufficientPrivilege as exc:
            raise CheckpointSchemaMissing(
                "Bảng checkpoint chưa dựng/chưa cập nhật và vai trò của app không có quyền DDL: chạy `npm run db:migrate` "
                "(hoặc `python -m persistence.checkpoint setup` bằng CAI_ADMIN_DATABASE_URL).") from exc
    with FencedPostgresSaver.from_conn_string(libpq_url(database_url)) as saver:
        yield saver


def main(argv: list[str]) -> int:
    from persistence.db import admin_database_url

    if argv != ["setup"]:
        print("Dùng: python -m persistence.checkpoint setup", file=sys.stderr)
        return 2
    setup_checkpoint_schema(admin_database_url())
    print("bảng checkpoint đã ở migration mới nhất")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
