"""Test integration trên PostgreSQL thật; chạy trong CI từ Hướng 21/10/2026 (CI là cổng merge, AGENTS.md).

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
from tests.db_support import (
    alembic_config_for, app_role_engine, derived_database_url, ensure_database, migrated_engine,
)

LOCAL_COMPOSE_TEST_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_test"

# Spec 062 §4: mặc định của platform là 3 việc active mỗi requester; test integration giữ trần 1 (hàng chờ FIFO tất định
# giữa các test dùng chung org mẫu). Test của việc song song tự đặt trần (`TurnQueue(max_active=…)` hoặc monkeypatch env
# trước khi dựng worker).
os.environ.setdefault("CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER", "1")
# Spec 112 §7: các test dùng chung org mẫu, principal mẫu và IP của TestClient suốt phiên test (dữ liệu không xóa giữa
# các test), nên giới hạn tần suất tắt mặc định ở test integration để kết quả không phụ thuộc thứ tự test. Test của giới
# hạn (`test_rate_limits.py`) tự bật bằng monkeypatch.
for _limit_env in ("CAI_SIGNIN_START_PER_10_MIN", "CAI_SIGNUP_PER_IP_PER_DAY", "CAI_ORG_REQUESTS_PER_HOUR",
                   "CAI_WRITES_PER_MINUTE"):
    os.environ.setdefault(_limit_env, "0")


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
def owner_engine(database_url):
    """Engine của vai trò migration (chủ bảng, đi qua RLS): chỉ cho test của chính migration/RLS."""
    try:
        engine = migrated_engine(database_url)
    except OperationalError as exc:
        pytest.fail(f"Không kết nối được PostgreSQL test ({database_url}). Đã chạy docker compose chưa?\n{exc}")
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def engine(owner_engine, database_url):
    """Engine của app (Spec 110): vai trò `cai_app_test` dưới row-level security, đặt phạm vi tenant mỗi transaction.

    Code của test (seed, kiểm kết quả) chạy trong phạm vi hệ thống (`pytest_configure` ở tests/conftest.py); request API
    và lượt worker tự vào phạm vi tenant như ở production."""
    engine = app_role_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def alembic_config(database_url):
    return alembic_config_for(database_url)



@pytest.fixture(scope="session")
def fleet_test_db(database_url):
    """DB mock đội xe của phiên test (Spec 028): `<database test>_fleet` với slice của bộ sinh (tests.fleet_support).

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


@pytest.fixture(scope="module", autouse=True)
def no_leftover_requests_between_modules(engine):
    """Mỗi worker xdist dùng chung một database cho mọi file nó nhận (`--dist loadfile` chia file theo thời gian chạy,
    nên file nào đi cùng file nào đổi mỗi lần). Request còn `queued`/`active` của file trước bị worker của file sau claim
    trước (`claim_next` theo `created_seq` toàn database) hoặc chặn migration lùi/tiến: test đúng khi chạy riêng nhưng
    hỏng ngẫu nhiên khi chạy song song. Trước mỗi file, hủy các request đó để file bắt đầu như trên database mới."""
    from persistence.schema import turn_requests

    with engine.begin() as conn:
        conn.execute(turn_requests.update().where(turn_requests.c.status.in_(["queued", "active"]))
                     .values(status="cancelled", lease_expires_at=None))


@pytest.fixture(autouse=True)
def no_real_approval_classifier(monkeypatch):
    """Spec 054 §7: worker dựng bộ duyệt tự động từ client OpenAI thật khi có `OPENAI_API_KEY`. Test integration không
    bao giờ gọi model thật: mặc định tắt bộ duyệt (effect chờ requester như trước slice 3); test của bộ duyệt tự thay
    `runner.approval_classifier` bằng bộ duyệt giả."""
    from harness.coordination import runner

    monkeypatch.setattr(runner, "approval_classifier", lambda *args, **kwargs: None)
