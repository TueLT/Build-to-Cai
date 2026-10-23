"""Dựng role và database cho một PostgreSQL mới trên RDS (Spec 100 §3.3): task ECS `db-bootstrap`, chạy bằng user master.

    python -m scripts.db_bootstrap

Idempotent, chạy lại an toàn (mỗi lần deploy hạ tầng hoặc sau khi xoay vòng mật khẩu):

1. Role đăng nhập, tên và mật khẩu lấy từ secret của từng role (Terraform sinh):
   - `CAI_DB_MIGRATOR_*` (`cai_migrator`): sở hữu database app và schema `public`, chạy Alembic; CREATEROLE để
     migration tạo role nhóm (step 3, `cai_app_rw`).
   - `CAI_DB_APP_*` (`cai_app`): API/worker; NOBYPASSRLS, chỉ quyền mà migration cấp qua role nhóm.
   - `CAI_DB_CONNECTOR_*` (`cai_connector`): sở hữu database riêng `CAI_DB_CONNECTOR_DATABASE` của MCP connector.
   Không role nào SUPERUSER/BYPASSRLS/CREATEDB/REPLICATION. Mật khẩu gửi lên server dạng SCRAM đã băm phía client, nên log
   của PostgreSQL không bao giờ chứa mật khẩu.
2. Extension cần quyền rds_superuser (`vector`, `unaccent`) tạo bằng master trong database app.
3. Database app: chủ sở hữu `cai_migrator`, PUBLIC mất CONNECT, `cai_app` được CONNECT/TEMP và USAGE schema `public`.
   Role nhóm `cai_app_rw` (migration của step 3) có rồi thì cấp cho `cai_app`.
4. Database connector: tạo nếu chưa có, chủ sở hữu `cai_connector`, PUBLIC mất CONNECT.

Biến môi trường: `CAI_DB_HOST`, `CAI_DB_PORT`, `CAI_DB_NAME`, `CAI_DB_SSLROOTCERT` (bật `sslmode=verify-full`),
`CAI_DB_SSLMODE` (ghi đè), `CAI_DB_MASTER_USERNAME/PASSWORD`, `CAI_DB_{APP,MIGRATOR,CONNECTOR}_USERNAME/PASSWORD`,
`CAI_DB_CONNECTOR_DATABASE`.

`--wait N`: thử lại tới N giây khi chưa kết nối được (PostgreSQL đang khởi động lần đầu, như service `db-setup` trên
Railway dựng cùng lúc với database, Spec 105 §3).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from psycopg import sql

EXTENSIONS = ("vector", "unaccent")
APP_GROUP_ROLE = "cai_app_rw"
RETRY_SECONDS = 3.0


class BootstrapError(RuntimeError):
    """Thiếu cấu hình; thông điệp chỉ nêu tên biến."""


@dataclass(frozen=True)
class LoginRole:
    name: str
    password: str
    createrole: bool = False


@dataclass(frozen=True)
class BootstrapConfig:
    host: str
    port: int
    database: str
    master_user: str
    master_password: str
    migrator: LoginRole
    app: LoginRole
    connector: LoginRole
    connector_database: str
    sslmode: str
    sslrootcert: str | None

    def conninfo(self, database: str | None = None) -> dict[str, object]:
        info: dict[str, object] = {"host": self.host, "port": self.port, "dbname": database or self.database,
                                   "user": self.master_user, "password": self.master_password,
                                   "sslmode": self.sslmode, "application_name": "cai-db-bootstrap",
                                   "connect_timeout": 15}
        if self.sslrootcert:
            info["sslrootcert"] = self.sslrootcert
        return info


def _required(environ, name: str) -> str:
    value = environ.get(name, "").strip()
    if not value:
        raise BootstrapError(f"Chưa đặt {name}")
    return value


def config_from_env(environ=None) -> BootstrapConfig:
    source = os.environ if environ is None else environ
    rootcert = source.get("CAI_DB_SSLROOTCERT", "").strip() or None

    def role(prefix: str, *, createrole: bool = False) -> LoginRole:
        return LoginRole(_required(source, f"CAI_DB_{prefix}_USERNAME"), _required(source, f"CAI_DB_{prefix}_PASSWORD"),
                         createrole)

    return BootstrapConfig(
        host=_required(source, "CAI_DB_HOST"), port=int(source.get("CAI_DB_PORT", "5432")),
        database=_required(source, "CAI_DB_NAME"),
        master_user=_required(source, "CAI_DB_MASTER_USERNAME"),
        master_password=_required(source, "CAI_DB_MASTER_PASSWORD"),
        migrator=role("MIGRATOR", createrole=True), app=role("APP"), connector=role("CONNECTOR"),
        connector_database=_required(source, "CAI_DB_CONNECTOR_DATABASE"),
        sslmode=source.get("CAI_DB_SSLMODE", "").strip() or ("verify-full" if rootcert else "prefer"),
        sslrootcert=rootcert,
    )


def _role_exists(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone() is not None


def _database_exists(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None


def ensure_login_role(conn, role: LoginRole) -> str:
    """Tạo hoặc cập nhật role đăng nhập; trả "created" / "updated"."""
    verifier = conn.pgconn.encrypt_password(role.password.encode(), role.name.encode(), b"scram-sha-256").decode()
    attributes = sql.SQL("LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOREPLICATION {} INHERIT").format(
        sql.SQL("CREATEROLE" if role.createrole else "NOCREATEROLE"))
    exists = _role_exists(conn, role.name)
    statement = "ALTER ROLE {} WITH {} PASSWORD {}" if exists else "CREATE ROLE {} WITH {} PASSWORD {}"
    conn.execute(sql.SQL(statement).format(sql.Identifier(role.name), attributes, sql.Literal(verifier)))
    return "updated" if exists else "created"


def _grant_to_master(conn, role: str, master: str) -> None:
    """Master cần là thành viên của role để đổi chủ sở hữu sang role đó (RDS: master không phải superuser thật)."""
    conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(role), sql.Identifier(master)))


def bootstrap(config: BootstrapConfig) -> list[str]:
    """Chạy cả bốn bước; trả các dòng tóm tắt (không có mật khẩu)."""
    summary: list[str] = []
    with psycopg.connect(**config.conninfo(), autocommit=True) as conn:
        for role in (config.migrator, config.app, config.connector):
            summary.append(f"role {role.name}: {ensure_login_role(conn, role)}")
        for role in (config.migrator, config.connector):
            _grant_to_master(conn, role.name, config.master_user)
        for extension in EXTENSIONS:
            conn.execute(sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(extension)))
        summary.append(f"extensions: {', '.join(EXTENSIONS)}")

        database = sql.Identifier(config.database)
        migrator = sql.Identifier(config.migrator.name)
        app = sql.Identifier(config.app.name)
        conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(database, migrator))
        conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(migrator))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(database))
        conn.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(database, app))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(app))
        if _role_exists(conn, APP_GROUP_ROLE):
            conn.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(APP_GROUP_ROLE), app))
            summary.append(f"{config.app.name} ∈ {APP_GROUP_ROLE}")
        summary.append(f"database {config.database}: owner {config.migrator.name}")

        connector_db = sql.Identifier(config.connector_database)
        connector = sql.Identifier(config.connector.name)
        if not _database_exists(conn, config.connector_database):
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(connector_db, connector))
            summary.append(f"database {config.connector_database}: created")
        conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(connector_db, connector))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(connector_db))
        conn.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(connector_db, connector))
        summary.append(f"database {config.connector_database}: owner {config.connector.name}")

    # Schema public của database connector thuộc chủ database để connector tự tạo bảng sổ chống ghi trùng.
    with psycopg.connect(**config.conninfo(config.connector_database), autocommit=True) as conn:
        conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(config.connector.name)))
    return summary


def bootstrap_when_ready(config: BootstrapConfig, *, wait_seconds: float, sleep: Callable[[float], None] = time.sleep,
                         clock: Callable[[], float] = time.monotonic) -> list[str]:
    """`bootstrap`, thử lại khi chưa kết nối được tới khi hết `wait_seconds` (0 = không thử lại)."""
    deadline = clock() + wait_seconds
    while True:
        try:
            return bootstrap(config)
        except psycopg.OperationalError:
            if clock() >= deadline:
                raise
            sleep(RETRY_SECONDS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dựng role và database (Spec 100 §3.3).")
    parser.add_argument("--wait", type=float, default=0, help="giây thử lại khi PostgreSQL chưa nhận kết nối")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        config = config_from_env()
        lines = bootstrap_when_ready(config, wait_seconds=args.wait)
    except BootstrapError as error:
        print(f"db-bootstrap: {error}", file=sys.stderr)
        return 2
    except psycopg.Error as error:
        # Lỗi của server không chứa mật khẩu (đã băm phía client); vẫn chỉ in loại lỗi và SQLSTATE.
        print(f"db-bootstrap: lỗi PostgreSQL {type(error).__name__} ({getattr(error, 'sqlstate', None)})",
              file=sys.stderr)
        return 1
    for line in lines:
        print(f"db-bootstrap: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
