"""Test hợp đồng của connector Google (Spec 130 §10, Spec 131): adapter OAuth + `GoogleApiBackend` thật đi qua
`ProviderClient` của kit trên cassette (`tools/mcp_google/cassettes/workspace.json`, hình dạng theo tài liệu Google,
giá trị tổng hợp), và smoke plan (`tools/mcp_google/smoke.py`) trên server fake.

Không gọi Google. Round 2 ghi lại cassette từ API thật bằng `RecordingTransport` rồi chạy lại đúng các test này.
"""

import importlib
import importlib.util
import json
import urllib.parse
from pathlib import Path

import pytest

from tests.mcp_support import link_fake_account, load_google_server

server = load_google_server()
google_accounts = server.sys.modules["google_accounts"]
kit_accounts = server.sys.modules["connector_kit.accounts"]
kit_cassette = importlib.import_module("connector_kit.cassette")
kit_errors = server.sys.modules["connector_kit.errors"]
kit_http = server.sys.modules["connector_kit.http"]
kit_smoke = importlib.import_module("connector_kit.smoke")
kit_vault = server.sys.modules["connector_kit.vault"]
backend_module = server.sys.modules["google_backend"]

TOOLS = Path(server.__file__).resolve().parents[1]
CASSETTE = TOOLS / "mcp_google" / "cassettes" / "workspace.json"
ORG = "org-google-contract"
EMAIL = "doi-ngu.contract@example.test"


def connected(transport):
    """Tài khoản org nối qua luồng OAuth thật (đổi code ở token endpoint của cassette); backend dùng cùng transport."""
    product = google_accounts.product_config("full")
    client = kit_http.ProviderClient(transport, rate_limited=google_accounts.google_rate_limited,
                                     sleep=lambda _seconds: None)
    provider = google_accounts.GoogleOAuthProvider(
        google_accounts.oauth_config("client-contract", "secret-contract",
                                     "http://127.0.0.1:8766/oauth/google/callback"), client, product)
    manager = kit_accounts.AccountManager(product, provider, kit_vault.MemoryVault(), kit_accounts.StateSealer())
    url = manager.start(ORG, None, return_hint="google-workspace")
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    view = manager.complete(manager.sealer.consume(state), "code-contract")
    return manager, server.KitWorkspace(manager, client), view


def test_cassette_contract_for_drive_sheets_calendar_and_revoke():
    cassette = kit_cassette.CassetteTransport(CASSETTE)
    manager, workspace, view = connected(cassette)
    assert (view["label"], view["write_access"]) == (EMAIL, True)
    backend = workspace.backend_for(ORG, write=True)

    assert backend.search("brief", 3) == [{
        "file_id": "1AbCdEfGhIjK", "name": "Brief chiến dịch tháng này",
        "mime_type": "application/vnd.google-apps.document", "modified_time": "2026-10-01T08:30:00.000Z",
        "link": "https://docs.google.com/document/d/1AbCdEfGhIjK/edit"}]
    assert backend.document_text("1AbCdEfGhIjK").startswith("Brief chiến dịch")
    assert backend.values("sheet-contract", "Log!A1:C2") == [["Ngày", "Kênh", "Chi phí"], ["01/10", "Meta", "1.200.000"]]
    # Giá trị ghi RAW: chuỗi "=SUM(A1)" không thành công thức (cassette khớp valueInputOption=RAW).
    assert backend.append_values("sheet-contract", "Log!A:C", [["02/10", "TikTok", "=SUM(A1)"]]) == {
        "updated_range": "Log!A3:C3", "updated_rows": 1, "updated_columns": 3, "updated_cells": 3}
    (event,) = backend.calendar_events("primary", "2026-10-01T00:00:00+07:00", None, 5)
    assert (event["event_id"], event["organizer_self"], event["attendees"]) == (
        "evt-contract-1", True, ["khach@example.test"])
    created = backend.calendar_insert("primary", {
        "summary": "Họp tổng kết chiến dịch", "start": {"dateTime": "2026-10-05T14:00:00+07:00"},
        "end": {"dateTime": "2026-10-05T15:00:00+07:00"},
        "conferenceData": {"createRequest": {"requestId": "req-1", "conferenceSolutionKey": {"type": "hangoutsMeet"}}}},
        send_updates="all")
    assert (created["event_id"], created["meet_link"]) == ("evt-contract-2", "https://meet.google.com/abc-defg-hij")
    assert manager.disconnect(ORG)["revoked"] is True
    cassette.assert_exhausted()
    # Bản ghi request đã lọc secret (refresh token ở form thu hồi, client secret ở lần đổi code).
    assert "1//contract-refresh" not in json.dumps(cassette.calls) and "secret-contract" not in json.dumps(cassette.calls)


def _with(*extra):
    """Cassette gồm lần đổi code (interaction đầu của cassette chính) rồi `extra`."""
    data = json.loads(CASSETTE.read_text(encoding="utf-8"))
    return kit_cassette.CassetteTransport({"interactions": [data["interactions"][0], *extra]})


SEARCH = {"method": "GET", "url": "https://www.googleapis.com/drive/v3/files"}


def test_rate_limit_is_retried_then_succeeds_and_revoked_token_asks_to_reconnect():
    rate_limited = {"error": {"code": 403, "message": "Rate Limit Exceeded",
                              "errors": [{"domain": "usageLimits", "reason": "userRateLimitExceeded"}]}}
    transport = _with({"request": SEARCH, "response": {"status": 403, "json": rate_limited}},
                      {"request": SEARCH, "response": {"status": 200, "json": {"files": []}}})
    _manager, workspace, _view = connected(transport)
    assert workspace.backend_for(ORG).search("brief", 3) == []
    transport.assert_exhausted()

    # Người dùng gỡ quyền app phía Google: access token bị từ chối (401) → lần sau làm mới → `invalid_grant`.
    unauthorized = {"error": {"code": 401, "message": "Request had invalid authentication credentials.",
                              "status": "UNAUTHENTICATED"}}
    transport = _with({"request": SEARCH, "response": {"status": 401, "json": unauthorized}},
                      {"request": {"method": "POST", "url": google_accounts.TOKEN_URL,
                                   "form": {"grant_type": "refresh_token", "refresh_token": "1//contract-refresh"}},
                       "response": {"status": 400, "json": {"error": "invalid_grant",
                                                            "error_description": "Token has been expired or revoked."}}})
    manager, workspace, _view = connected(transport)
    with pytest.raises(backend_module.BackendError) as expired:
        workspace.backend_for(ORG).search("brief", 3)
    assert expired.value.code == kit_errors.REAUTH_REQUIRED
    with pytest.raises(backend_module.BackendError) as again:
        workspace.backend_for(ORG).search("brief", 3)
    assert again.value.code == kit_errors.REAUTH_REQUIRED
    transport.assert_exhausted()
    (account,) = manager.accounts(ORG, None)
    assert (account["health"]["state"], account["health"]["action"]) == ("reauth_required", "reconnect")


def test_server_error_is_retried_for_reads_then_reported_unavailable():
    failure = {"request": SEARCH, "response": {"status": 503, "json": {"error": {"code": 503, "message": "Backend Error"}}},
               "repeat": True}
    transport = _with(failure)
    manager, workspace, _view = connected(transport)
    with pytest.raises(backend_module.BackendError) as failed:
        workspace.backend_for(ORG).search("brief", 3)
    assert failed.value.code == kit_errors.PROVIDER_UNAVAILABLE
    assert sum(1 for call in transport.calls if call["url"] == SEARCH["url"]) > 1  # lệnh đọc được thử lại
    assert manager.accounts(ORG, None)[0]["health"]["state"] == "degraded"


# --- Smoke plan (D5) trên server fake ---


def _smoke_plans():
    spec = importlib.util.spec_from_file_location("cai_connectors_smoke", TOOLS / "connectors_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.plans()


def test_smoke_plan_is_green_on_fake_and_red_for_an_unconnected_org():
    plan = _smoke_plans()["google-workspace"]
    assert [step.write for step in plan.steps] == [False, False, True, True]
    running = server.start_in_thread()
    try:
        assert link_fake_account(running, ORG).status_code == 303
        headers = {"Authorization": f"Bearer {running.token}", "X-Cai-Org-Id": ORG,
                   "X-Cai-Connector-Id": "google-workspace"}
        report = kit_smoke.run_plan(plan, kit_smoke.mcp_caller(running.url, headers))
        assert report["status"] == "green", report
        assert [step["status"] for step in report["steps"]] == ["ok"] * 4
        # Bước ghi dọn sạch: sự kiện smoke không còn trên lịch.
        assert not [event for event in running.workspace.data.calendar_events("primary", None, None, 50)
                    if event["summary"] == "cAI smoke (tự xóa)"]
        other = headers | {"X-Cai-Org-Id": "org-google-contract-b"}
        broken = kit_smoke.run_plan(plan, kit_smoke.mcp_caller(running.url, other))
        assert broken["status"] == "red" and broken["steps"][0]["code"] == "account_not_connected"
    finally:
        running.stop()
