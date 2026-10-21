"""Kiểm một database vừa khôi phục (restore drill, Spec 104 §4): chạy trong task `admin` của môi trường.

    python -m scripts.restore_smoke --host <endpoint của instance drill>

Dùng URL migrator (`CAI_ADMIN_DATABASE_URL`, không có thì `CAI_DATABASE_URL`) nhưng trỏ sang `--host`, giữ nguyên
user, mật khẩu, database và `sslmode=verify-full`: role và mật khẩu nằm trong database nên khôi phục mang theo. Đạt khi
kết nối được, schema ở head Alembic của image, có extension `vector` và có bảng ứng dụng. In một dòng JSON tóm tắt
(không có mật khẩu); mã thoát 0 khi đạt, 1 khi không.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from persistence.db import normalize_url

URL_ENVS = ("CAI_ADMIN_DATABASE_URL", "CAI_DATABASE_URL")


def drill_url(host: str, environ=None) -> str:
    source = os.environ if environ is None else environ
    url = next((source[name] for name in URL_ENVS if source.get(name)), None)
    if not url:
        raise SystemExit("restore_smoke: chưa đặt CAI_ADMIN_DATABASE_URL")
    return make_url(normalize_url(url)).set(host=host).render_as_string(hide_password=False)


def check(url: str) -> dict:
    from api.health import migration_heads

    engine = create_engine(url, pool_pre_ping=False, connect_args={"connect_timeout": 15})
    try:
        with engine.connect() as conn:
            versions = sorted(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            vector = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
            tables = conn.execute(text(
                "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")).scalar()
            ssl = conn.execute(text("SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()")).scalar()
            rows = conn.execute(text(
                "SELECT coalesce(sum(greatest(c.reltuples, 0)), 0)::bigint FROM pg_class c JOIN pg_namespace n "
                "ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'")).scalar()
    finally:
        engine.dispose()
    heads = sorted(migration_heads())
    result = {"alembic_version": versions, "alembic_heads": heads, "vector": vector, "tables": tables,
              "estimated_rows": rows, "ssl": bool(ssl)}
    result["ok"] = versions == heads and vector is not None and tables > 0
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kiểm database vừa khôi phục (Spec 104 §4).")
    parser.add_argument("--host", required=True)
    args = parser.parse_args(argv)
    try:
        result = check(drill_url(args.host))
    except Exception as error:  # in loại lỗi, không in URL (có mật khẩu)
        print(json.dumps({"ok": False, "error": type(error).__name__}))
        return 1
    print(json.dumps(result, default=str))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
