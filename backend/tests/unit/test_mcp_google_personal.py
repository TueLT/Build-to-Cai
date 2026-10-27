"""MCP server Google — tài khoản cá nhân theo từng người dùng và tool Calendar (Spec 032, acceptance 1).

Chế độ fake qua MCP thật: user tự link tài khoản (luồng OAuth giả với `subject`), tool họ `personal_*` dùng token
theo `(org, subject)` của header `X-Cai-Subject-Id` mà cAI gửi; thiếu subject → `subject_missing`, chưa link →
`account_not_connected` (mã chung của connector kit, Spec 131), không bao giờ fallback sang org token. Calendar: 5 tool per family (đọc trực tiếp,
ghi W/X cho effect), dữ liệu per-account từ `fixtures/calendar.json`.
"""

import json

import httpx2
import pytest

from integrations.mcp_client import McpSettings, call_tool, resolve_server, result_text
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server

server = load_google_server()
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
PARAMS = McpParams(server_ref="directory:google-workspace", remote_tool="drive_search", risk_tier="RX",
                   auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
ORG = "org-google-personal"
USER_A, USER_B, USER_NONE = "user-personal-a", "user-personal-b", "user-personal-none"


@pytest.fixture(scope="module", autouse=True)
def linked(google_fake_server):
    """Org + hai user đã kết nối tài khoản giả; user_none chưa link."""
    assert link_fake_account(google_fake_server, ORG).status_code == 303
    assert link_fake_account(google_fake_server, ORG, subject=USER_A).status_code == 303
    assert link_fake_account(google_fake_server, ORG, subject=USER_B).status_code == 303


def call(tool: str, args: dict, *, subject: str | None = None, meta: dict | None = None, mode: str | None = None):
    target = resolve_server(PARAMS, environment="test", org_id=ORG, subject_id=subject, account_mode=mode)
    result = call_tool(target, SETTINGS, tool, args, meta=meta)
    text, _ = result_text(result)
    return result.is_error, json.loads(text)


def auth_headers(current, org: str = ORG) -> dict[str, str]:
    return {"Authorization": f"Bearer {current.token}", "X-Cai-Org-Id": org}


# --- Fail closed (acceptance 1, 3) ---


def test_personal_tool_without_subject_fails_closed(google_fake_server):
    error, body = call("personal_drive_search", {"query": "báo cáo", "max_results": 3})
    assert error and body["error"]["code"] == "subject_missing"


def test_personal_tool_with_unlinked_subject_does_not_fall_back(google_fake_server):
    error, body = call("personal_drive_search", {"query": "báo cáo", "max_results": 3}, subject=USER_NONE)
    assert error and body["error"]["code"] == "account_not_connected" and "bạn" in body["error"]["message"]


def test_org_tool_ignores_subject_header(google_fake_server):
    # Họ org luôn dùng account của org; subject (kể cả của user chưa link) bị bỏ qua.
    error, _ = call("drive_search", {"query": "báo cáo", "max_results": 3}, subject=USER_NONE)
    assert not error


# --- Spec 175 §4: tool tên thường theo chế độ tài khoản (`X-Cai-Account-Mode`) ---


def test_personal_mode_needs_a_subject_and_never_falls_back(google_fake_server):
    error, body = call("drive_search", {"query": "báo cáo", "max_results": 3}, mode="personal")
    assert error and body["error"]["code"] == "subject_missing"
    error, body = call("drive_search", {"query": "báo cáo", "max_results": 3}, subject=USER_NONE, mode="personal")
    assert error and body["error"]["code"] == "account_not_connected"
    # Dùng chung (hoặc cAI cũ không gửi header): tài khoản của org, bỏ qua subject.
    assert not call("drive_search", {"query": "báo cáo", "max_results": 3}, subject=USER_NONE, mode="shared")[0]


def test_personal_mode_and_the_old_personal_alias_use_the_same_account(google_fake_server):
    """Tool tên thường ở chế độ Cá nhân dùng tài khoản của subject; `personal_*` (Template cũ) là bí danh của nó."""
    event = {"summary": "Họp chế độ cá nhân", "start": "2026-10-22T10:00:00+07:00", "end": "2026-10-22T11:00:00+07:00",
             "calendar_id": "", "description": "", "location": "", "attendees": "[]", "timezone": ""}
    error, created = call("calendar_create_event", event, subject=USER_A, mode="personal")
    assert not error and created["event_id"]
    window = {"calendar_id": "", "time_min": "", "time_max": "", "max_results": 25}
    _, alias = call("personal_calendar_list_events", window, subject=USER_A)
    assert "Họp chế độ cá nhân" in {item["summary"] for item in alias["events"]}
    _, org = call("calendar_list_events", window, mode="shared")
    _, other = call("calendar_list_events", window, subject=USER_B, mode="personal")
    assert "Họp chế độ cá nhân" not in {item["summary"] for item in org["events"] + other["events"]}


def test_bearer_guard_rejects_a_bad_account_mode_header(google_fake_server):
    response = httpx2.get(f"{google_fake_server.origin}/admin/oauth/status",
                          headers={**auth_headers(google_fake_server), "X-Cai-Account-Mode": "everyone"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_account_mode"


def test_bearer_guard_rejects_malformed_subject_header(google_fake_server):
    response = httpx2.get(f"{google_fake_server.origin}/admin/oauth/status",
                          headers={**auth_headers(google_fake_server), "X-Cai-Subject-Id": "user/../evil"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_subject"


# --- Trạng thái per subject + danh sách subject (admin protocol) ---


def test_status_per_subject_and_subjects_listing(google_fake_server):
    connected = httpx2.get(f"{google_fake_server.origin}/admin/oauth/status", params={"subject": USER_A}, headers=auth_headers(google_fake_server))
    assert connected.json()["status"] == "connected" and connected.json()["email"]
    missing = httpx2.get(f"{google_fake_server.origin}/admin/oauth/status", params={"subject": USER_NONE}, headers=auth_headers(google_fake_server))
    assert missing.json()["status"] == "not_connected"
    listed = httpx2.get(f"{google_fake_server.origin}/admin/oauth/subjects", headers=auth_headers(google_fake_server))
    subjects = {item["subject"]: item["status"] for item in listed.json()["subjects"]}
    assert subjects[USER_A] == "connected" and subjects[USER_B] == "connected" and USER_NONE not in subjects


def test_disconnect_only_removes_one_subject(google_fake_server):
    response = httpx2.post(f"{google_fake_server.origin}/admin/oauth/disconnect", json={"subject": USER_B},
                           headers=auth_headers(google_fake_server))
    assert response.json()["had_account"] is True
    assert link_fake_account(google_fake_server, ORG, subject=USER_B).status_code == 303


# --- Calendar: đọc + ghi per account (acceptance 6) ---


def test_calendar_list_and_events(google_fake_server):
    error, body = call("calendar_list_calendars", {})
    ids = {item["calendar_id"]: item for item in body["calendars"]}
    assert not error and ids["primary"]["primary"] is True and "cal-readonly" in ids
    error, body = call("calendar_list_events", {
        "calendar_id": "primary", "time_min": "2026-10-05T00:00:00+07:00", "time_max": "2026-10-06T00:00:00+07:00",
        "max_results": 10})
    assert not error
    assert [event["event_id"] for event in body["events"]] == ["evt-standup"]
    assert body["events"][0]["source_id"] == "gcal:primary@evt-standup"


def test_personal_calendar_isolated_between_users_and_org(google_fake_server):
    error, created = call("personal_calendar_create_event", {
        "summary": "Họp của A", "start": "2026-10-20T10:00:00+07:00", "end": "2026-10-20T11:00:00+07:00",
        "calendar_id": "", "description": "", "location": "", "attendees": '["a@example.test"]', "timezone": ""}, subject=USER_A)
    assert not error and created["calendar_id"] == "primary" and created["event_id"]
    # User B và org không thấy sự kiện của A (mỗi account một bản dữ liệu).
    _, b_events = call("personal_calendar_list_events",
                       {"calendar_id": "", "time_min": "", "time_max": "", "max_results": 25}, subject=USER_B)
    assert all(event["summary"] != "Họp của A" for event in b_events["events"])
    _, org_events = call("calendar_list_events", {"calendar_id": "", "time_min": "", "time_max": "", "max_results": 25})
    assert all(event["summary"] != "Họp của A" for event in org_events["events"])


def test_personal_calendar_update_returns_previous_values(google_fake_server):
    _, created = call("personal_calendar_create_event", {
        "summary": "Nháp", "start": "2026-10-21T09:00:00+07:00", "end": "2026-10-21T10:00:00+07:00",
        "calendar_id": "", "description": "", "location": "", "attendees": "", "timezone": ""}, subject=USER_A)
    error, updated = call("personal_calendar_update_event", {
        "event_id": created["event_id"], "calendar_id": "", "summary": "Nháp đã sửa", "start": "", "end": "",
        "description": "", "location": "", "attendees": "", "timezone": ""}, subject=USER_A)
    assert not error and updated["summary"] == "Nháp đã sửa"
    assert updated["previous_values"]["summary"] == "Nháp"


def test_personal_calendar_delete_returns_previous_values(google_fake_server):
    _, created = call("personal_calendar_create_event", {
        "summary": "Sẽ xóa", "start": "2026-10-22T09:00:00+07:00", "end": "2026-10-22T10:00:00+07:00",
        "calendar_id": "", "description": "", "location": "", "attendees": "", "timezone": ""}, subject=USER_A)
    error, deleted = call("personal_calendar_delete_event",
                          {"event_id": created["event_id"], "calendar_id": ""}, subject=USER_A)
    assert not error and deleted["deleted"] is True
    assert deleted["previous_values"]["summary"] == "Sẽ xóa"


def test_write_to_reader_calendar_denied(google_fake_server):
    error, body = call("personal_calendar_create_event", {
        "summary": "Không được", "start": "2026-10-23T09:00:00+07:00", "end": "2026-10-23T10:00:00+07:00",
        "calendar_id": "cal-readonly", "description": "", "location": "", "attendees": "", "timezone": ""},
        subject=USER_A)
    assert error and body["error"]["code"] == "permission_denied"


# --- Drive/Sheets per subject + WriteLedger phân biệt account ---


def test_personal_sheets_write_isolated_and_idempotency_per_subject(google_fake_server):
    key = "effect-key-1"
    error, first = call("personal_sheets_append_rows", {
        "spreadsheet_id": "fake-sheet-nhat-ky-xu-ly", "range": "Nhật ký!A:C", "values": '[["A1", "x", ""]]'},
        subject=USER_A, meta={"cai/idempotency_key": key})
    assert not error and first.get("replayed") is not True
    # Cùng account + cùng key + cùng args → replay; account khác + cùng key → ghi bình thường (slot phân biệt subject).
    _, replay = call("personal_sheets_append_rows", {
        "spreadsheet_id": "fake-sheet-nhat-ky-xu-ly", "range": "Nhật ký!A:C", "values": '[["A1", "x", ""]]'},
        subject=USER_A, meta={"cai/idempotency_key": key})
    assert replay.get("replayed") is True
    error, other = call("personal_sheets_append_rows", {
        "spreadsheet_id": "fake-sheet-nhat-ky-xu-ly", "range": "Nhật ký!A:C", "values": '[["B2", "y", ""]]'},
        subject=USER_B, meta={"cai/idempotency_key": key})
    assert not error and other.get("replayed") is not True
    # Org account không thấy dòng của user (bản dữ liệu khác nhau).
    _, org_values = call("sheets_read", {"spreadsheet_id": "fake-sheet-nhat-ky-xu-ly", "range": "Nhật ký"})
    joined = str(org_values["values"])
    assert "A1" not in joined and "B2" not in joined
