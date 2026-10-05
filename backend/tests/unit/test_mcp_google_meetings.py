"""MCP server Google — họp qua Google Calendar cá nhân (Spec 057 §3), chế độ fake qua MCP thật.

- Tạo/sửa sự kiện thêm link Meet (`add_meet_link`, mặc định true) và luôn `sendUpdates=all` (Google gửi lời mời).
- Họ cá nhân chỉ dời/hủy sự kiện do chính tài khoản tổ chức (`organizer.self`), không thì `not_organizer`.
- `POST /admin/calendar/freebusy`: khối bận lịch `primary` của từng subject bằng token của chính subject, chỉ start/end;
  subject chưa kết nối → `not_connected`. Bản Google API thật gửi đúng query (`sendUpdates`, `conferenceDataVersion`).

Dữ liệu tổng hợp (`fixtures/calendar.json`), email `*.example.test`; không gọi Google.
"""

import io
import json
import urllib.parse

import httpx2
import pytest

from integrations.mcp_account import freebusy
from integrations.mcp_client import McpSettings, call_tool, resolve_server, result_text
from integrations.mcp_directory import load_directory
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server, use_directory

server = load_google_server()
backend_module = server.sys.modules["google_backend"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
PARAMS = McpParams(server_ref="directory:google-workspace", remote_tool="personal_calendar_create_event",
                   risk_tier="W", auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
ORG = "org-google-meetings"
HOST, GUEST, NONE = "user-meet-host", "user-meet-guest", "user-meet-none"
EVENT = {"summary": "Họp kế hoạch tuần", "start": "2026-10-06T10:00:00+07:00", "end": "2026-10-06T10:30:00+07:00",
         "calendar_id": "", "description": "Tổng hợp", "location": "", "attendees": '["guest@example.test"]',
         "timezone": "Asia/Ho_Chi_Minh"}


@pytest.fixture(scope="module", autouse=True)
def linked(google_fake_server):
    google_fake_server.workspace.fake_client.granted_scopes = (*backend_module.SCOPES, *backend_module.WRITE_SCOPES)
    for subject in (HOST, GUEST):
        assert link_fake_account(google_fake_server, ORG, subject=subject).status_code == 303


def call(tool: str, args: dict, *, subject: str | None = HOST):
    target = resolve_server(PARAMS, environment="test", org_id=ORG, subject_id=subject)
    result = call_tool(target, SETTINGS, tool, args)
    return result.is_error, json.loads(result_text(result)[0])


def calendars(google_fake_server, subject: str):
    return google_fake_server.workspace.backend_for(ORG, subject).calendars


def test_create_adds_meet_link_and_sends_invitations(google_fake_server):
    error, created = call("personal_calendar_create_event", EVENT)
    assert not error, created
    assert created["meet_link"].startswith("https://meet.example.invalid/") and created["organizer_self"] is True
    assert created["attendees"] == ["guest@example.test"]
    assert calendars(google_fake_server, HOST).notifications[-1] == ("insert", "primary", "all")
    error, plain = call("personal_calendar_create_event", EVENT | {"summary": "Không Meet", "add_meet_link": False})
    assert not error and plain["meet_link"] is None
    # Lịch của người khác không bị ghi.
    assert not [item for item in calendars(google_fake_server, GUEST).writes if item[0] == "insert"]


def test_update_and_delete_only_events_the_requester_organizes(google_fake_server):
    _, created = call("personal_calendar_create_event", EVENT | {"add_meet_link": False})
    error, moved = call("personal_calendar_update_event", {
        "event_id": created["event_id"], "calendar_id": "", "summary": "", "start": "2026-10-06T14:00:00+07:00",
        "end": "2026-10-06T14:30:00+07:00", "description": "", "location": "", "attendees": "", "timezone": ""})
    assert not error, moved
    assert moved["meet_link"] and moved["previous_values"]["meet_link"] is None  # thêm Meet khi chưa có
    assert calendars(google_fake_server, HOST).notifications[-1] == ("patch", "primary", "all")
    calendars(google_fake_server, HOST).add_event("primary", {
        "id": "evt-invited", "summary": "Họp do người khác tổ chức", "organizer": {"email": "boss@example.test"},
        "start": {"dateTime": "2026-10-07T09:30:00+07:00"}, "end": {"dateTime": "2026-10-07T10:00:00+07:00"}})
    error, body = call("personal_calendar_update_event", {
        "event_id": "evt-invited", "calendar_id": "", "summary": "Đổi tên", "start": "", "end": "", "description": "",
        "location": "", "attendees": "", "timezone": ""})
    assert error and body["error"]["code"] == "not_organizer"
    error, body = call("personal_calendar_delete_event", {"event_id": "evt-invited", "calendar_id": ""})
    assert error and body["error"]["code"] == "not_organizer"
    error, deleted = call("personal_calendar_delete_event", {"event_id": created["event_id"], "calendar_id": ""})
    assert not error and deleted["deleted"] is True
    assert calendars(google_fake_server, HOST).notifications[-1] == ("delete", "primary", "all")


def admin(google_fake_server, body):
    return httpx2.post(f"{google_fake_server.origin}/admin/calendar/freebusy", json=body,
                       headers={"Authorization": f"Bearer {google_fake_server.token}", "X-Cai-Org-Id": ORG})


def test_freebusy_returns_only_busy_blocks_per_subject_token(google_fake_server):
    calendars(google_fake_server, GUEST).add_event("primary", {
        "id": "evt-guest", "summary": "Bí mật của khách", "location": "Phòng kín",
        "attendees": [{"email": "x@example.test"}],
        "start": {"dateTime": "2026-10-05T13:00:00+07:00"}, "end": {"dateTime": "2026-10-05T14:00:00+07:00"}})
    response = admin(google_fake_server, {"subjects": [HOST, GUEST, NONE], "time_min": "2026-10-05T00:00:00+07:00",
                                          "time_max": "2026-10-06T00:00:00+07:00", "timezone": "Asia/Ho_Chi_Minh"})
    assert response.status_code == 200, response.text
    by_subject = {item["subject"]: item for item in response.json()["subjects"]}
    assert by_subject[NONE] == {"subject": NONE, "status": "not_connected"}
    assert by_subject[HOST]["busy"] == [{"start": "2026-10-05T02:00:00Z", "end": "2026-10-05T02:30:00Z"}]
    assert by_subject[GUEST]["busy"][-1] == {"start": "2026-10-05T06:00:00Z", "end": "2026-10-05T07:00:00Z"}
    assert "Bí mật" not in response.text and "Phòng kín" not in response.text and "x@example.test" not in response.text


def test_freebusy_rejects_bad_requests(google_fake_server):
    base = {"subjects": [HOST], "time_min": "2026-10-05T00:00:00+07:00", "time_max": "2026-10-06T00:00:00+07:00"}
    for change in ({"subjects": []}, {"subjects": ["user/../x"]}, {"time_min": "hôm nay"},
                   {"time_max": "2026-10-04T00:00:00+07:00"}, {"timezone": "Sao/Hoa"},
                   {"time_max": "2027-10-05T00:00:00+07:00"}):
        assert admin(google_fake_server, base | change).status_code == 400, change
    unauthenticated = httpx2.post(f"{google_fake_server.origin}/admin/calendar/freebusy", json=base,
                                  headers={"X-Cai-Org-Id": ORG})
    assert unauthenticated.status_code == 401


def test_cai_client_reads_freebusy(google_fake_server, monkeypatch, tmp_path):
    use_directory(monkeypatch, tmp_path, {"google-personal": google_fake_server.url}, **{"google-personal": {
        "auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True, "risk_tier": "RX"}})
    entry = load_directory().get("google-personal")
    result = freebusy(entry, ORG, [HOST, NONE], time_min="2026-10-05T00:00:00+07:00",
                      time_max="2026-10-06T00:00:00+07:00", timezone="Asia/Ho_Chi_Minh", environment="test")
    assert result[HOST].status == "ok" and result[HOST].busy[0] == ("2026-10-05T02:00:00Z", "2026-10-05T02:30:00Z")
    assert result[NONE].status == "not_connected" and result[NONE].busy == ()


class _Recorded(io.BytesIO):
    headers: dict = {}


def test_google_api_backend_sends_meet_and_send_updates_query():
    seen = []

    def opener(request, timeout):
        seen.append((request.get_method(), request.full_url, json.loads(request.data or b"{}")))
        return _Recorded(json.dumps({"id": "e1", "hangoutLink": "https://meet.google.com/abc-defg-hij",
                                     "organizer": {"self": True},
                                     "calendars": {"primary": {"busy": [{"start": "s", "end": "e"}]}}}).encode())

    class Token:
        def get(self):
            return "token-test"

    api = backend_module.GoogleApiBackend(Token(), opener=opener)
    created = api.calendar_insert("primary", {"summary": "x", "conferenceData": {"createRequest": {"requestId": "r"}}},
                                  send_updates="all")
    assert created["meet_link"] == "https://meet.google.com/abc-defg-hij" and created["organizer_self"] is True
    method, url, _ = seen[-1]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert (method, query) == ("POST", {"sendUpdates": "all", "conferenceDataVersion": "1"})
    api.calendar_delete("primary", "e1", send_updates="all")
    assert urllib.parse.urlsplit(seen[-1][1]).query == "sendUpdates=all"
    assert api.freebusy("2026-10-05T00:00:00+07:00", "2026-10-06T00:00:00+07:00", "Asia/Ho_Chi_Minh") == [
        {"start": "s", "end": "e"}]
    assert seen[-1][2] == {"timeMin": "2026-10-05T00:00:00+07:00", "timeMax": "2026-10-06T00:00:00+07:00",
                           "items": [{"id": "primary"}], "timeZone": "Asia/Ho_Chi_Minh"}
