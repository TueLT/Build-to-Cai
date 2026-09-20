"""LangGraph checkpointer PostgreSQL (P03.1, ADR 005).

PostgresSaver tự quản lý bảng checkpoint của nó (`setup()`), tách khỏi migration Alembic
của platform; checkpoint giữ execution state, không thay run/decision/effect records.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver

from persistence.db import libpq_url


@contextmanager
def postgres_checkpointer(database_url: str) -> Iterator[PostgresSaver]:
    with PostgresSaver.from_conn_string(libpq_url(database_url)) as saver:
        saver.setup()
        yield saver
