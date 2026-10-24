"""`scripts.db_migrate` (Spec 105 §3) trên PostgreSQL thật: hai lần migrate cùng lúc đều thành công nhờ advisory lock,
schema tới head và vai trò app được cấp nhóm `cai_app_rw`; `--await-head` (pre-deploy của worker) chờ bằng vai trò app
tới khi migrate xong."""

import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg import sql
from sqlalchemy.engine import make_url

from persistence.db import libpq_url
from tests.db_support import derived_database_url

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture
def scratch(database_url):
    """Database riêng và tên vai trò app riêng (vai trò thuộc cả cluster), dọn sau test."""
    suffix = secrets.token_hex(4)
    url = derived_database_url(database_url, f"migrate_{suffix}")
    app_role, app_password = f"mig_app_{suffix}", secrets.token_urlsafe(18)
    app_url = make_url(url).set(username=app_role, password=app_password).render_as_string(hide_password=False)
    maintenance = libpq_url(make_url(url).set(database="postgres").render_as_string(hide_password=False))
    with psycopg.connect(maintenance, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(make_url(url).database)))
    yield url, app_url, app_role
    with psycopg.connect(maintenance, autocommit=True) as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(make_url(url).database)))
        conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(app_role)))


def _run_migrate(admin_url: str | None, app_url: str, wait: int = 30, *extra: str) -> subprocess.Popen:
    env = {**os.environ, "CAI_DATABASE_URL": app_url, "PYTHONPATH": str(BACKEND)}
    env.pop("CAI_ADMIN_DATABASE_URL", None)
    if admin_url:
        env["CAI_ADMIN_DATABASE_URL"] = admin_url
    return subprocess.Popen([sys.executable, "-m", "scripts.db_migrate", "--wait", str(wait), *extra], cwd=BACKEND,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")


def test_parallel_migrations_serialize_and_reach_head(scratch):
    admin_url, app_url, app_role = scratch
    # Worker chờ trước khi có vai trò app và schema (lần dựng đầu), chỉ với URL của app.
    waiter = _run_migrate(None, app_url, 240, "--await-head")
    runs = [_run_migrate(admin_url, app_url) for _ in range(2)]
    results = [run.communicate(timeout=300) for run in runs]
    out, err = waiter.communicate(timeout=300)
    assert waiter.returncode == 0, err
    assert out.startswith("db-migrate: schema: ")
    for run, (out, err) in zip(runs, results, strict=True):
        assert run.returncode == 0, err
        assert "db-migrate: alembic: head" in out
        assert f"vai trò app '{app_role}'" in out
        assert make_url(app_url).password not in out + err  # không in mật khẩu

    head = ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini"))).get_current_head()
    with psycopg.connect(libpq_url(admin_url)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == head
        assert conn.execute("SELECT pg_has_role(%s, 'cai_app_rw', 'MEMBER')", (app_role,)).fetchone()[0]
    # Vai trò app đăng nhập được và đi qua RLS (không BYPASSRLS).
    with psycopg.connect(libpq_url(app_url)) as conn:
        assert conn.execute("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()[0] is False


def test_unreachable_database_exits_1_without_secrets(scratch):
    admin_url, app_url, _ = scratch
    dead = make_url(admin_url).set(port=1).render_as_string(hide_password=False)
    run = _run_migrate(dead, app_url, wait=0)
    out, err = run.communicate(timeout=60)
    assert run.returncode == 1
    # Linux từ chối ngay (OperationalError); Windows chờ rồi báo ConnectionTimeout, lớp con của OperationalError.
    name = re.search(r"lỗi PostgreSQL (\w+) ", err)
    assert name and issubclass(getattr(psycopg.errors, name[1], type(None)), psycopg.OperationalError), err
    password = make_url(admin_url).password
    assert not password or password not in out + err


def test_await_head_without_wait_fails_on_unmigrated_database(scratch):
    admin_url, _, _ = scratch
    run = _run_migrate(None, admin_url, 0, "--await-head")
    _, err = run.communicate(timeout=60)
    assert run.returncode == 1
    assert "UndefinedTable" in err


def test_older_image_skips_alembic_on_newer_database(scratch):
    admin_url, app_url, _ = scratch
    first = _run_migrate(admin_url, app_url)
    assert first.wait(timeout=300) == 0
    with psycopg.connect(libpq_url(admin_url), autocommit=True) as conn:
        conn.execute("UPDATE alembic_version SET version_num = 'ffff_from_newer_image'")
    run = _run_migrate(admin_url, app_url)
    out, err = run.communicate(timeout=300)
    assert run.returncode == 0, err
    assert "db-migrate: alembic: database mới hơn image, không migrate" in out
    with psycopg.connect(libpq_url(admin_url)) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "ffff_from_newer_image"
