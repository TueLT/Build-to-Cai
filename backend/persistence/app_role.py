"""Vai trò đăng nhập của app dưới row-level security (Spec 110 §3, ADR 020).

`python -m persistence.app_role ensure` (bước cuối của `npm run db:migrate` và của deploy): bằng vai trò migration
(`CAI_ADMIN_DATABASE_URL`), tạo vai trò có tên và mật khẩu trong `CAI_DATABASE_URL` khi chưa có (LOGIN, không superuser,
không BYPASSRLS, không tạo database/vai trò) và cho vai trò đó vào `cai_app_rw` (nhóm DML do migration 0079 tạo). Vai trò
đã có (ví dụ do bước bootstrap của database tạo bằng tài khoản master) thì giữ nguyên thuộc tính và mật khẩu, chỉ cấp nhóm;
API/worker vẫn tự kiểm lúc khởi động (`db.require_rls_role`). Hai URL cùng một vai trò (máy dev một vai trò) → không làm
gì; production từ chối khởi động với cấu hình đó. Đổi mật khẩu vai trò app sau này là việc vận hành (`ALTER ROLE`).
"""

import sys
import time

import psycopg
from psycopg import errors, sql
from sqlalchemy.engine import make_url

from persistence.db import admin_database_url, database_url, libpq_url
from persistence.rls import APP_ROLE

RETRIES = 5


def ensure_app_role(admin_url: str, app_url: str) -> str | None:
    """Tạo (nếu chưa có) vai trò của `app_url` bằng `admin_url` và cấp nhóm `cai_app_rw`; trả tên vai trò, hoặc None khi
    hai URL cùng vai trò."""
    app, admin = make_url(app_url), make_url(admin_url)
    if not app.username or app.username == admin.username:
        return None
    role = sql.Identifier(app.username)
    with psycopg.connect(libpq_url(admin_url), autocommit=True) as conn:
        # Vai trò thuộc cả cluster: tiến trình khác (deploy song song, worker test) có thể tạo/grant cùng lúc → thử lại.
        for attempt in range(RETRIES):
            try:
                if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app.username,)).fetchone() is None:
                    if not app.password:
                        raise RuntimeError("URL của app cần mật khẩu để tạo vai trò đăng nhập")
                    conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT "
                                         "PASSWORD {}").format(role, sql.Literal(app.password)))
                conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(APP_ROLE), role))
                break
            except (errors.DuplicateObject, errors.UniqueViolation, errors.InternalError_):
                if attempt == RETRIES - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))
    return app.username


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["ensure"]:
        print("usage: python -m persistence.app_role ensure", file=sys.stderr)
        return 2
    role = ensure_app_role(admin_database_url(), database_url())
    if role is None:
        print("CAI_DATABASE_URL dùng cùng vai trò với CAI_ADMIN_DATABASE_URL: app đi qua RLS (chỉ dùng cho máy dev).")
    else:
        print(f"vai trò app '{role}': thành viên {APP_ROLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
