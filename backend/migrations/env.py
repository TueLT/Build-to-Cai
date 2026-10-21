"""Alembic env: chạy online với CAI_ADMIN_DATABASE_URL (vai trò migration, Spec 110), thiếu thì CAI_DATABASE_URL; target
metadata là persistence.schema."""

from alembic import context
from sqlalchemy import create_engine, pool

from persistence.db import admin_database_url
from persistence.schema import metadata

url = context.config.attributes.get("database_url") or admin_database_url()

# Bảng checkpoint do LangGraph PostgresSaver.setup() tự quản lý, không thuộc migration platform.
LANGGRAPH_TABLE_PREFIX = "checkpoint"


def include_object(obj, name, type_, reflected, compare_to):
    table_name = obj.table.name if type_ in ("index", "column", "unique_constraint") else name
    if reflected and compare_to is None and table_name.startswith(LANGGRAPH_TABLE_PREFIX):
        return False
    return True

if context.is_offline_mode():
    context.configure(
        url=url, target_metadata=metadata, literal_binds=True, compare_type=True, include_object=include_object
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=metadata, compare_type=True, include_object=include_object
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
