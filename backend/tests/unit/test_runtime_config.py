import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.stream import StreamSettings
from runtime_config import ConfigurationError, page_limits, positive_number
from task_services.pagination import InvalidCursor, paginate_authorized, resolve_limit


@pytest.mark.parametrize("raw", ["0", "-1", "NaN", "inf", "-inf", "", "abc"])
def test_invalid_numbers_fail_without_echoing_value(monkeypatch, raw):
    monkeypatch.setenv("CAI_STREAM_POLL_SECONDS", raw)
    with pytest.raises(ConfigurationError, match="CAI_STREAM_POLL_SECONDS"):
        positive_number("CAI_STREAM_POLL_SECONDS")


def test_page_override_and_cross_field_validation(monkeypatch):
    monkeypatch.setenv("CAI_PAGE_DEFAULT_LIMIT", "2")
    monkeypatch.setenv("CAI_PAGE_MAX_LIMIT", "3")
    assert resolve_limit(None) == 2
    monkeypatch.setenv("CAI_PAGE_DEFAULT_LIMIT", "4")
    with pytest.raises(ConfigurationError):
        page_limits()


@pytest.mark.parametrize("path", ["conversations", "conversations/c/messages", "conversations/c/requests", "tasks", "notifications"])
def test_api_rejects_limit_above_config_before_service(monkeypatch, path):
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_PAGE_DEFAULT_LIMIT", "2")
    monkeypatch.setenv("CAI_PAGE_MAX_LIMIT", "3")
    app = create_app()
    app.state.services = object()  # Handler phải bị chặn trước khi gọi service.
    with TestClient(app) as client:
        response = client.get(f"/api/v1/{path}?limit=4", headers={"X-Dev-User": "test"})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_limit"


def test_cursor_continues_without_duplicates_when_new_rows_arrive():
    key = lambda row: {"sequence": row["sequence"]}
    rows = [{"sequence": n} for n in range(1, 5)]
    first = paginate_authorized(rows, limit=2, kind="notifications", cursor=None, key_of=key)
    second = paginate_authorized(rows + [{"sequence": 5}], limit=2, kind="notifications", cursor=first.next_cursor, key_of=key)
    assert [r["sequence"] for r in first.items + second.items] == [1, 2, 3, 4]
    with pytest.raises(InvalidCursor):
        paginate_authorized(rows, limit=2, kind="requests", cursor=first.next_cursor, key_of=key)


@pytest.mark.parametrize("raw", [None, "", "staging", "Local", "prod"])
def test_cai_env_is_required_and_validated(monkeypatch, raw):
    """Không có mặc định `local`: thiếu hoặc sai thì API/worker không khởi động."""
    from runtime_config import deployment_environment

    if raw is None:
        monkeypatch.delenv("CAI_ENV", raising=False)
    else:
        monkeypatch.setenv("CAI_ENV", raw)
    with pytest.raises(ConfigurationError, match="CAI_ENV"):
        deployment_environment()
    with pytest.raises(ConfigurationError, match="CAI_ENV"):
        create_app()


def test_worker_settings_require_cai_env(monkeypatch):
    from harness.coordination.runner import RunnerSettings

    for name, value in {"CAI_WORKER_POLL_SECONDS": "1", "CAI_MODEL_TIMEOUT_SECONDS": "1",
                        "CAI_MODEL_MAX_OUTPUT_TOKENS": "1", "CAI_APPROVAL_TTL_HOURS": "1",
                        "CAI_OUTBOX_DISPATCH_BATCH": "1"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_ENV", raising=False)
    with pytest.raises(ConfigurationError, match="CAI_ENV"):
        RunnerSettings.from_env()
    monkeypatch.setenv("CAI_ENV", "production")
    assert RunnerSettings.from_env().poll_seconds == 1


@pytest.mark.parametrize("environment", ["local", "test", "demo", "production"])
def test_valid_environments_start_without_dev_identity(monkeypatch, environment):
    monkeypatch.delenv("CAI_DEV_IDENTITY", raising=False)
    monkeypatch.setenv("CAI_ENV", environment)
    create_app()


def test_production_refuses_dev_identity(monkeypatch):
    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    with pytest.raises(RuntimeError, match="CAI_DEV_IDENTITY"):
        create_app()


def test_contract_export_does_not_need_environment(monkeypatch):
    from api.main import build_app

    monkeypatch.delenv("CAI_ENV", raising=False)
    assert "/api/health" in build_app().openapi()["paths"]


WORKER_ENV = {"CAI_WORKER_POLL_SECONDS": "1", "CAI_MODEL_TIMEOUT_SECONDS": "1", "CAI_MODEL_MAX_OUTPUT_TOKENS": "1",
              "CAI_APPROVAL_TTL_HOURS": "1", "CAI_OUTBOX_DISPATCH_BATCH": "1", "CAI_ENV": "test"}


class _FakeServices:
    engine = None

    def viewer(self, caller):
        return f"context:{caller}"


@pytest.mark.parametrize("environment", ["local", "test", "demo"])
def test_demo_environment_allows_dev_identity_and_config_editor(monkeypatch, environment):
    """`demo` (deployment dùng thử sau access gate) bật demo login và config editor như local/test."""
    from runtime_config import demo_features_allowed
    from task_services.agent_configuration import AgentConfigurationServices

    monkeypatch.setenv("CAI_ENV", environment)
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    create_app()
    assert demo_features_allowed()
    assert AgentConfigurationServices(_FakeServices(), config_dir="unused")._context("user-a") == "context:user-a"


def test_production_blocks_dev_identity_and_config_editor(monkeypatch):
    from runtime_config import demo_features_allowed
    from task_services.agent_configuration import AgentConfigurationServices
    from task_services.platform import Denied

    monkeypatch.setenv("CAI_ENV", "production")
    monkeypatch.delenv("CAI_DEV_IDENTITY", raising=False)
    assert not demo_features_allowed()
    with pytest.raises(Denied, match="demo_configuration_only"):
        AgentConfigurationServices(_FakeServices(), config_dir="unused")._context("user-a")
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    with pytest.raises(RuntimeError, match="CAI_DEV_IDENTITY"):
        create_app()


def test_worker_lease_and_attempts_defaults_and_validation(monkeypatch):
    """B3/B5: mặc định Project Lead duyệt 25/09/2026 (lease 600 s, 3 lượt); giá trị sai thì không khởi động."""
    from harness.coordination.runner import RunnerSettings

    for name, value in WORKER_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_WORKER_LEASE_SECONDS", raising=False)
    monkeypatch.delenv("CAI_WORKER_MAX_ATTEMPTS", raising=False)
    settings = RunnerSettings.from_env()
    assert (settings.lease_seconds, settings.max_attempts) == (600, 3)

    for name, raw in [("CAI_WORKER_LEASE_SECONDS", "0"), ("CAI_WORKER_LEASE_SECONDS", "abc"),
                      ("CAI_WORKER_LEASE_SECONDS", "1"), ("CAI_WORKER_MAX_ATTEMPTS", "0"),
                      ("CAI_WORKER_MAX_ATTEMPTS", "1.5"), ("CAI_WORKER_MAX_ATTEMPTS", "11")]:
        with monkeypatch.context() as scoped:
            scoped.setenv(name, raw)
            with pytest.raises(ConfigurationError, match="CAI_WORKER"):
                RunnerSettings.from_env()


def test_worker_retry_backoff_defaults_and_validation(monkeypatch):
    """Phase H: backoff mặc định 30, 120, 480 giây (Project Lead duyệt 25/09/2026); giá trị sai thì không khởi động."""
    from harness.coordination.runner import RunnerSettings

    for name, value in WORKER_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CAI_WORKER_RETRY_BACKOFF_SECONDS", raising=False)
    assert RunnerSettings.from_env().retry_backoff_seconds == (30, 120, 480)
    monkeypatch.setenv("CAI_WORKER_RETRY_BACKOFF_SECONDS", "5, 5,60")
    assert RunnerSettings.from_env().retry_backoff_seconds == (5, 5, 60)

    for raw in ["", "abc", "30,,120", "0,30", "-1", "120,30", "30,7200", "nan", ",".join(["1"] * 11)]:
        with monkeypatch.context() as scoped:
            scoped.setenv("CAI_WORKER_RETRY_BACKOFF_SECONDS", raw)
            with pytest.raises(ConfigurationError, match="CAI_WORKER_RETRY_BACKOFF_SECONDS"):
                RunnerSettings.from_env()


def test_support_links_are_optional_absolute_and_https_outside_local(monkeypatch):
    """Spec 140 §7: link trang trạng thái / trung tâm trợ giúp; bỏ trống = None, sai → từ chối khởi động."""
    from runtime_config import support_links

    monkeypatch.delenv("CAI_STATUS_PAGE_URL", raising=False)
    monkeypatch.delenv("CAI_HELP_CENTER_URL", raising=False)
    assert (support_links().status_page_url, support_links().help_center_url) == (None, None)
    monkeypatch.setenv("CAI_STATUS_PAGE_URL", "https://status.example.com")
    assert support_links().status_page_url == "https://status.example.com"
    monkeypatch.setenv("CAI_HELP_CENTER_URL", "help.example.com")
    with pytest.raises(ConfigurationError, match="CAI_HELP_CENTER_URL"):
        support_links()
    monkeypatch.setenv("CAI_HELP_CENTER_URL", "http://help.example.com")
    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(ConfigurationError, match="https"):
        support_links()
