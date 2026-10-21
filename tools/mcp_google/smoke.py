"""Smoke sống của connector Google (Spec 130 §10, check D5; Spec 131): đọc tài khoản và Drive, rồi một lệnh ghi an toàn.

Bước ghi tạo một sự kiện không mời ai, không có Meet, trên lịch chính của tài khoản canary, rồi xóa ngay (không ai nhận
email vì không có người được mời). Mỗi lệnh ghi có idempotency key riêng (`SmokeContext.call(write=True)`).
Chạy: `npm run connectors:smoke -- --connector google-workspace` (biến `CAI_SMOKE_*` ở `connector_kit.smoke`).
"""

from datetime import UTC, datetime, timedelta

from connector_kit.smoke import SmokeContext, SmokeFailure, SmokePlan, SmokeStep

CONNECTOR_ID = "google-workspace"
EVENT_SUMMARY = "cAI smoke (tự xóa)"


def _accounts(context: SmokeContext) -> None:
    accounts = context.call("google_list_accounts", {})["accounts"]
    if not accounts:
        raise SmokeFailure(context.current, "account_not_connected")
    context.values["account"] = next(item["account_id"] for item in accounts if item["default"])


def _drive(context: SmokeContext) -> None:
    context.call("drive_search", {"query": "cai-smoke", "max_results": 1})


def _create_event(context: SmokeContext) -> None:
    start = (datetime.now(UTC) + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    created = context.call("calendar_create_event", {
        "summary": EVENT_SUMMARY, "start": start.isoformat(), "end": (start + timedelta(minutes=15)).isoformat(),
        "calendar_id": "", "description": "", "location": "", "attendees": "", "timezone": "",
        "add_meet_link": False}, write=True)
    context.values["event_id"] = created["event_id"]


def _delete_event(context: SmokeContext) -> None:
    context.call("calendar_delete_event", {"calendar_id": "", "event_id": context.values["event_id"]}, write=True)


PLAN = SmokePlan(CONNECTOR_ID, (
    SmokeStep("list accounts", _accounts),
    SmokeStep("search drive", _drive),
    SmokeStep("create calendar event", _create_event, write=True),
    SmokeStep("delete calendar event", _delete_event, write=True),
))
PLANS = {PLAN.connector_id: PLAN}
