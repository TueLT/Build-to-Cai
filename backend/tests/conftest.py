"""Cấu hình chung cho unit + integration test.

`CAI_ENV` là bắt buộc cho API/worker (không có mặc định, `runtime_config.deployment_environment`).
Test chạy như môi trường `test` trừ khi shell đã đặt giá trị khác; test cần kiểm nhánh thiếu/sai
`CAI_ENV` tự `monkeypatch.delenv`/`setenv`.

Fixture MCP server (Spec 012 §6, `tools/mcp_fixture`) chạy một lần cho cả phiên test trên cổng trống
của loopback, khởi động ngay khi nạp conftest vì vài module test load `_sample_b` lúc import (Template
này bind tool MCP nên load/seed cần server truy cập được). MCP server Google ở chế độ fake
(`tools/mcp_google`, Spec 016, dữ liệu tổng hợp, không gọi Google) chạy cùng cách. URL đặt qua env như
môi trường thật (`MCP_SERVICEDESK_URL`); allowlist là danh mục connector (`CAI_MCP_DIRECTORY_FILE`) ghi ra
thư mục tạm của phiên với hai mục `servicedesk` và `google-workspace`. Server dừng khi phiên pytest kết thúc.
Server Google bắt buộc bearer token chia sẻ (Spec 018): phiên test đặt `CAI_GOOGLE_MCP_SHARED_TOKEN` một giá trị
ngẫu nhiên tổng hợp, mục danh mục khai `auth_ref` tới biến đó.
"""

import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("CAI_ENV", "test")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "mcp_fixture"))

import servicedesk_server  # noqa: E402 — cần sys.path ở trên

from tests.mcp_support import DIRECTORY_FILE_ENV, GOOGLE_TOKEN_ENV, directory_yaml, load_google_server  # noqa: E402

# Marker `goal` và `--goal-report` của scorecard production (tests/goal_plugin.py); hook nạp theo tên trong conftest.
# `pytest_configure` của plugin gọi trong `pytest_configure` dưới đây (một module chỉ có một hook mỗi tên).
from tests.goal_plugin import (  # noqa: E402,F401
    pytest_addoption,
    pytest_collection_modifyitems,
    pytest_runtest_logreport,
    pytest_sessionfinish,
)
from tests.goal_plugin import pytest_configure as goal_pytest_configure  # noqa: E402

os.environ[GOOGLE_TOKEN_ENV] = f"test-shared-{secrets.token_hex(8)}"

mcp_google_server = load_google_server()
start_google_server = mcp_google_server.start_in_thread

SAMPLE_MCP_URL_ENV = "MCP_SERVICEDESK_URL"

MCP_FIXTURE = servicedesk_server.start_in_thread()
GOOGLE_FAKE = start_google_server()
os.environ[SAMPLE_MCP_URL_ENV] = MCP_FIXTURE.url
os.environ.pop("CAI_MCP_ALLOWED_SERVERS", None)
_DIRECTORY_DIR = Path(tempfile.mkdtemp(prefix="cai-mcp-directory-"))
SESSION_DIRECTORY = _DIRECTORY_DIR / "mcp-directory.yaml"
SESSION_DIRECTORY.write_text(directory_yaml({"servicedesk": MCP_FIXTURE.url, "google-workspace": GOOGLE_FAKE.url}),
                             encoding="utf-8")
os.environ[DIRECTORY_FILE_ENV] = str(SESSION_DIRECTORY)
# Spec 064: kho file (blob + run files area mặc định của sandbox) của phiên test nằm trong thư mục tạm riêng mỗi process —
# luôn ghi đè, không bao giờ dùng `var/data` của máy dev.
_DATA_DIR = Path(tempfile.mkdtemp(prefix="cai-data-"))
os.environ["CAI_DATA_DIR"] = str(_DATA_DIR)


def pytest_xdist_auto_num_workers(config):
    """Số worker của `-n auto` (pytest-xdist, Spec 030): theo số CPU, tối đa 8 cho unit và 6 cho integration.

    Integration mỗi worker giữ một database riêng và vài pool kết nối (đỉnh chừng 8 kết nối mỗi worker; PostgreSQL local
    `max_connections` mặc định 100, dùng chung với môi trường dev); unit không cần DB. Phần lớn thời gian của
    integration là CPU của chính process test (PostgreSQL chừng một phần năm), nên thêm worker rút ngắn gần tuyến tính
    tới số CPU. `PYTEST_XDIST_AUTO_NUM_WORKERS` ghi đè như mặc định của xdist; `-n 0` chạy một process.
    """
    raw = os.environ.get("PYTEST_XDIST_AUTO_NUM_WORKERS", "").strip()
    if raw.isdigit():
        return int(raw)
    integration = any("integration" in str(arg) for arg in config.args)
    return max(1, min(os.cpu_count() or 1, 6 if integration else 8))


def pytest_configure(config):
    """Spec 110: code của test (seed, kiểm kết quả, gọi service trực tiếp) chạy trong phạm vi hệ thống của engine app.
    Request API (middleware) và lượt worker (`acting_in_org`) tự vào phạm vi tenant như ở production; thread test tự tạo
    không mang phạm vi (đóng khi thiếu) trừ khi bọc bằng `persistence.tenancy.in_current_scope`."""
    from persistence.tenancy import _scope, DbScope

    goal_pytest_configure(config)
    _scope.set(DbScope(system="test: code của test"))


def pytest_unconfigure(config):
    MCP_FIXTURE.stop()
    GOOGLE_FAKE.stop()
    shutil.rmtree(_DIRECTORY_DIR, ignore_errors=True)
    shutil.rmtree(_DATA_DIR, ignore_errors=True)


@pytest.fixture(scope="session")
def mcp_fixture_server():
    """Fixture MCP server của phiên test (URL/origin cho test tự dựng binding)."""
    return MCP_FIXTURE


@pytest.fixture(scope="session")
def google_fake_server():
    """MCP server Google chế độ fake của phiên test (Spec 016)."""
    return GOOGLE_FAKE


@pytest.fixture
def legacy_knowledge(monkeypatch):
    """Spec 176: kho tri thức đã tháo; test legacy (và test cũ dùng corpus làm nguồn) bật lại đường nạp corpus, như test
    Telegram tự gắn router."""
    from knowledge import legacy

    monkeypatch.setattr(legacy, "WIRED", True)


@pytest.fixture
def org_settings(monkeypatch):
    """Spec 177 §3: thiết lập của tổ chức cho test không có DB. Điền dict trả về (`timezone`, `workday_start`,
    `workday_end`, `workdays`, `approval_ttl_hours`); mọi org, kể cả lời gọi không biết org, đọc cùng giá trị."""
    import runtime_config
    from persistence import tenancy

    values: dict = {}
    monkeypatch.setattr(runtime_config, "_org_settings_reader", lambda org_id: values)
    monkeypatch.setattr(tenancy, "current_org", lambda: "org-unit")
    return values
