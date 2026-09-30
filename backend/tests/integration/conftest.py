"""Test integration trên PostgreSQL thật; không chạy trong CI (Project Lead 19/09).

Chạy: `docker compose -f infra/environments/local/compose.yaml up -d --wait` rồi `npm run test:db`.
URL mặc định trỏ database `cai_test` của compose local; đặt CAI_TEST_DATABASE_URL để đổi.
Mỗi phiên test xóa và dựng lại schema public của database đó bằng migration.
"""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from persistence.db import normalize_url

LOCAL_COMPOSE_TEST_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_test"
BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def database_url() -> str:
    return normalize_url(os.environ.get("CAI_TEST_DATABASE_URL", LOCAL_COMPOSE_TEST_URL))


@pytest.fixture(scope="session")
def engine(database_url):
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
    except OperationalError as exc:
        pytest.fail(f"Không kết nối được PostgreSQL test ({database_url}). Đã chạy docker compose chưa?\n{exc}")
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def alembic_config(database_url):
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


@pytest.fixture(scope="session")
def fleet_test_db(database_url):
    """DB mock đội xe của phiên test (Spec 028): `<database test>_fleet` với slice nhỏ của bộ sinh (tests.fleet_support).

    Dựng một lần cho cả phiên, xóa khi phiên kết thúc. Test tự đặt đồng hồ mô phỏng (`fleet_support.set_clock`).
    """
    from tests.fleet_support import build_fleet_test_db, load_fleet_db_tools

    built = build_fleet_test_db(database_url)
    yield built
    lp = load_fleet_db_tools()
    plain = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        with lp.connect(plain, autocommit=True) as admin:
            lp.drop_database(admin, built["name"])
    except lp.FleetDbError:
        pass  # còn kết nối (server test chưa đóng hẳn): để phiên sau dựng lại
