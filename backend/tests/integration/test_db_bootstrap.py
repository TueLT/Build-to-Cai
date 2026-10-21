"""Task db-bootstrap (Spec 100 §3.3) trên PostgreSQL thật: tạo role đăng nhập không đặc quyền, extension, chủ sở hữu
database app và database connector; chạy lại idempotent và đổi được mật khẩu; mật khẩu không xuất hiện dạng rõ trong
catalog."""

import secrets

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from scripts import db_bootstrap
from scripts.db_bootstrap import BootstrapConfig, LoginRole, bootstrap


def _one(conn, query, params=()):
    return conn.execute(query, params).fetchone()[0]


@pytest.fixture
def scratch(database_url):
    """Database app và tên role riêng cho test (role là đối tượng cấp cluster)."""
    url = make_url(database_url)
    suffix = secrets.token_hex(4)
    names = {"db": f"cai_boot_{suffix}", "connector_db": f"cai_boot_conn_{suffix}", "migrator": f"boot_mig_{suffix}",
             "app": f"boot_app_{suffix}", "connector": f"boot_conn_{suffix}", "group": f"boot_rw_{suffix}"}
    admin = {"host": url.host, "port": url.port or 5432, "user": url.username, "password": url.password or "",
             "dbname": url.database}
    with psycopg.connect(**admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(names["db"])))
    yield url, names, admin
    with psycopg.connect(**admin, autocommit=True) as conn:
        for database in (names["db"], names["connector_db"]):
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
        for role in (names["migrator"], names["app"], names["connector"], names["group"]):
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))


def _config(url, names, passwords) -> BootstrapConfig:
    return BootstrapConfig(
        host=url.host, port=url.port or 5432, database=names["db"], master_user=url.username,
        master_password=url.password or "",
        migrator=LoginRole(names["migrator"], passwords["migrator"], createrole=True),
        app=LoginRole(names["app"], passwords["app"]), connector=LoginRole(names["connector"], passwords["connector"]),
        connector_database=names["connector_db"], sslmode="prefer", sslrootcert=None)


def test_bootstrap_creates_least_privilege_roles_and_databases(scratch, monkeypatch):
    url, names, admin = scratch
    monkeypatch.setattr(db_bootstrap, "APP_GROUP_ROLE", names["group"])
    passwords = {key: secrets.token_urlsafe(24) for key in ("migrator", "app", "connector")}
    summary = bootstrap(_config(url, names, passwords))
    assert any(names["connector_db"] in line and "created" in line for line in summary)
    assert not any(value in line for value in passwords.values() for line in summary)

    with psycopg.connect(**admin) as conn:
        roles = {row[0]: row[1:] for row in conn.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolcanlogin FROM pg_roles "
            "WHERE rolname = ANY(%s)", ([names["migrator"], names["app"], names["connector"]],))}
        assert roles[names["app"]] == (False, False, False, False, True)
        assert roles[names["migrator"]] == (False, False, False, True, True)
        assert roles[names["connector"]] == (False, False, False, False, True)
        stored = [row[0] for row in conn.execute(
            "SELECT rolpassword FROM pg_authid WHERE rolname = ANY(%s)", ([names["app"], names["migrator"]],))]
        assert all(value.startswith("SCRAM-SHA-256$") for value in stored)
        owners = dict(conn.execute(
            "SELECT d.datname, r.rolname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba "
            "WHERE d.datname = ANY(%s)", ([names["db"], names["connector_db"]],)).fetchall())
        assert owners == {names["db"]: names["migrator"], names["connector_db"]: names["connector"]}
        assert not _one(conn, "SELECT has_database_privilege('public', %s, 'CONNECT')", (names["db"],))
        assert _one(conn, "SELECT has_database_privilege(%s, %s, 'CONNECT')", (names["app"], names["db"]))
        assert not _one(conn, "SELECT has_database_privilege(%s, %s, 'CONNECT')", (names["app"], names["connector_db"]))
    with psycopg.connect(**{**admin, "dbname": names["db"]}) as conn:
        extensions = {row[0] for row in conn.execute("SELECT extname FROM pg_extension")}
        assert {"vector", "unaccent"} <= extensions
        owner = _one(conn, "SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner "
                           "WHERE n.nspname = 'public'")
        assert owner == names["migrator"]
    with psycopg.connect(**{**admin, "dbname": names["connector_db"]}) as conn:
        owner = _one(conn, "SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner "
                           "WHERE n.nspname = 'public'")
        assert owner == names["connector"]

    # Lần chạy lại: idempotent, đổi mật khẩu (xoay vòng) và cấp role nhóm khi migration đã tạo.
    with psycopg.connect(**admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(names["group"])))
    rotated = {key: secrets.token_urlsafe(24) for key in passwords}
    again = bootstrap(_config(url, names, rotated))
    assert all("updated" in line for line in again if line.startswith("role "))
    with psycopg.connect(**admin) as conn:
        assert _one(conn, "SELECT pg_has_role(%s, %s, 'MEMBER')", (names["app"], names["group"]))
