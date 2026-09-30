"""Test integration trên PostgreSQL thật; không chạy trong CI (Project Lead 19/09).

Chạy: `docker compose -f infra/environments/local/compose.yaml up -d --wait` rồi `npm run test:db`.
URL mặc định trỏ database `cai_test` của compose local; đặt CAI_TEST_DATABASE_URL để đổi.
Mỗi phiên test xóa và dựng lại schema public của database đó bằng migration.

Chạy song song bằng pytest-xdist (Spec 030): mỗi worker xdist dùng database riêng `<db>_<worker>` (ví dụ
`cai_test_gw0`), tạo nếu chưa có rồi dựng schema như trên. Không có xdist (`-n 0` hoặc chạy trực tiếp) thì dùng
đúng database của URL.
"""

import os

import pytest
from sqlalchemy.exc import OperationalError

from persistence.db import normalize_url
from tests.db_support import alembic_config_for, derived_database_url, ensure_database, migrated_engine

LOCAL_COMPOSE_TEST_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_test"


@pytest.fixture(scope="session")
def database_url() -> str:
    base = normalize_url(os.environ.get("CAI_TEST_DATABASE_URL", LOCAL_COMPOSE_TEST_URL))
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    url = derived_database_url(base, worker)
    if worker:
        try:
            ensure_database(url)
        except OperationalError as exc:
            pytest.fail(f"Không tạo được database test cho worker {worker} ({url}). Đã chạy docker compose chưa?\n{exc}")
    return url


@pytest.fixture(scope="session")
def engine(database_url):
    try:
        engine = migrated_engine(database_url)
    except OperationalError as exc:
        pytest.fail(f"Không kết nối được PostgreSQL test ({database_url}). Đã chạy docker compose chưa?\n{exc}")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def alembic_config(database_url):
    return alembic_config_for(database_url)
