"""Smoke sống của connector Google marketing (Spec 130 §10, Spec 134): đọc tài khoản, rồi một lệnh ghi an toàn.

- `google-ads`: đọc tài khoản quảng cáo và chiến dịch, rồi đặt TẠM DỪNG một chiến dịch đang tạm dừng (giá trị tuyệt
  đối, không đổi gì, không chi tiền); tài khoản canary chưa có chiến dịch tạm dừng nào thì tạo chiến dịch "cAI smoke"
  tạm dừng (không bao giờ chạy).
- `google-analytics`, `search-console`: chỉ đọc (property và báo cáo 7 ngày; site và hiệu quả tìm kiếm).
- `youtube`: đọc kênh, rồi tải một video **riêng tư** lên kênh canary từ `CAI_SMOKE_YOUTUBE_VIDEO_URL` (file MP4 nhỏ,
  https công khai; tốn một lượt trong quota tải lên của ngày).

Mỗi lệnh ghi có idempotency key riêng (`SmokeContext.call(write=True)`). Chạy:
`npm run connectors:smoke -- --connector google-ads` (biến `CAI_SMOKE_*` ở `connector_kit.smoke`).
"""

import json
import os
from datetime import date, timedelta

from connector_kit.smoke import SmokeContext, SmokeFailure, SmokePlan, SmokeStep

VIDEO_URL_ENV = "CAI_SMOKE_YOUTUBE_VIDEO_URL"
# Chế độ fake (test) không gọi mạng: URL mẫu chỉ dùng được với simulator.
FAKE_VIDEO_URL = "https://cdn.example.com/cai-smoke.mp4"
SMOKE_CAMPAIGN = "cAI smoke (tạm dừng, không chạy)"


def _accounts(tool: str):
    def step(context: SmokeContext) -> None:
        accounts = context.call(tool, {})["accounts"]
        if not accounts:
            raise SmokeFailure(context.current, "account_not_connected")
        context.values["account"] = next(item["account_id"] for item in accounts if item["default"])

    return step


def _customer(context: SmokeContext) -> None:
    found = [item for item in context.call("google_ads_list_customers", {})["customers"]
             if not item.get("manager") and item.get("status") == "ENABLED"]
    if not found:
        raise SmokeFailure(context.current, "no_customer")
    # Tài khoản test của Google Ads (nếu có) trước: quảng cáo không bao giờ hiển thị thật.
    context.values["customer_id"] = sorted(found, key=lambda item: not item.get("test_account"))[0]["customer_id"]


def _paused_campaign(context: SmokeContext) -> None:
    customer = context.values["customer_id"]
    campaigns = context.call("google_ads_campaigns", {"customer_id": customer})["campaigns"]
    paused = next((item for item in campaigns if item.get("status") == "PAUSED"), None)
    if paused is None:
        created = context.call("google_ads_create_search_campaign", {
            "customer_id": customer, "name": SMOKE_CAMPAIGN, "daily_budget": 1, "final_url": "https://www.example.com/",
            "headlines": json.dumps(["cAI smoke", "Không chạy", "Tạm dừng"]),
            "descriptions": json.dumps(["Chiến dịch kiểm tra của cAI.", "Luôn tạm dừng, không chi tiền."]),
            "keywords": json.dumps(["cai smoke test"]), "account": ""}, write=True)
        context.values["campaign_id"] = created["campaign_id"]
    else:
        context.values["campaign_id"] = paused["campaign_id"]


def _keep_paused(context: SmokeContext) -> None:
    context.call("google_ads_set_status", {"customer_id": context.values["customer_id"],
                                           "campaign_id": context.values["campaign_id"], "status": "PAUSED",
                                           "account": ""}, write=True)


def _analytics(context: SmokeContext) -> None:
    properties = context.call("google_analytics_properties", {})["properties"]
    if not properties:
        raise SmokeFailure(context.current, "no_property")
    context.call("google_analytics_report", {"metrics": "sessions", "start_date": "7daysAgo", "end_date": "yesterday",
                                             "property_id": properties[0]["property_id"]})


def _channel(context: SmokeContext) -> None:
    context.call("youtube_channel", {})
    context.call("youtube_videos", {"limit": 1})


def _private_upload(context: SmokeContext) -> None:
    url = os.environ.get(VIDEO_URL_ENV, "").strip() or FAKE_VIDEO_URL
    sent = context.call("youtube_upload_video", {"video_url": url, "title": "cAI smoke (riêng tư)",
                                                 "privacy_status": "private", "made_for_kids": False,
                                                 "account": ""}, write=True)
    if sent.get("privacy_status") != "private" or not sent.get("video_id"):
        raise SmokeFailure(context.current, "upload_not_private")


def _search_console(context: SmokeContext) -> None:
    sites = context.call("search_console_sites", {})["sites"]
    verified = [item for item in sites if item.get("permission_level") != "siteUnverifiedUser"]
    if not verified:
        raise SmokeFailure(context.current, "no_site")
    end = date.today() - timedelta(days=3)
    context.call("search_console_search_analytics", {"site_url": verified[0]["site_url"], "row_limit": 5,
                                                     "start_date": (end - timedelta(days=6)).isoformat(),
                                                     "end_date": end.isoformat()})


ADS_PLAN = SmokePlan("google-ads", (
    SmokeStep("list accounts", _accounts("google_ads_list_accounts")),
    SmokeStep("list customers", _customer),
    SmokeStep("find or create paused campaign", _paused_campaign, write=True),
    SmokeStep("keep campaign paused", _keep_paused, write=True),
))
ANALYTICS_PLAN = SmokePlan("google-analytics", (
    SmokeStep("list accounts", _accounts("google_analytics_list_accounts")),
    SmokeStep("read properties and a 7-day report", _analytics),
))
YOUTUBE_PLAN = SmokePlan("youtube", (
    SmokeStep("list accounts", _accounts("youtube_list_accounts")),
    SmokeStep("read channel and videos", _channel),
    SmokeStep("upload private video", _private_upload, write=True),
))
SEARCH_CONSOLE_PLAN = SmokePlan("search-console", (
    SmokeStep("list accounts", _accounts("search_console_list_accounts")),
    SmokeStep("read sites and search analytics", _search_console),
))
PLANS = {plan.connector_id: plan for plan in (ADS_PLAN, ANALYTICS_PLAN, YOUTUBE_PLAN, SEARCH_CONSOLE_PLAN)}
