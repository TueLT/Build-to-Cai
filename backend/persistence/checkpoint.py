"""LangGraph checkpointer PostgreSQL (P03.1, ADR 005).

PostgresSaver tự quản lý bảng checkpoint của nó (`setup()`), tách khỏi migration Alembic
của platform; checkpoint giữ execution state, không thay run/decision/effect records.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver

from persistence.db import libpq_url

# Nhiều process worker khởi động cùng lúc (Spec 029 §1): `setup()` tạo bảng/ghi migration của checkpointer, nên
# chạy tuần tự dưới advisory lock để hai process không cùng tạo bảng trên DB mới.
CHECKPOINT_SETUP_LOCK_KEY = 4_811_926_305_140_003


@contextmanager
def postgres_checkpointer(database_url: str) -> Iterator[PostgresSaver]:
    with PostgresSaver.from_conn_string(libpq_url(database_url)) as saver:
        with psycopg.connect(libpq_url(database_url), autocommit=True) as lock:
            lock.execute("SELECT pg_advisory_lock(%s)", (CHECKPOINT_SETUP_LOCK_KEY,))
            try:
                saver.setup()
            finally:
                lock.execute("SELECT pg_advisory_unlock(%s)", (CHECKPOINT_SETUP_LOCK_KEY,))
        yield saver
