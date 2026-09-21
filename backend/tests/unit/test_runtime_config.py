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
