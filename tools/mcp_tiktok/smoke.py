"""Smoke sống của connector TikTok (Spec 130 §10, check D5; Spec 133): đọc tài khoản, rồi một lệnh ghi an toàn.

- `tiktok-content`: đọc hồ sơ và thông tin người tạo, rồi gửi một video **bản nháp vào hộp thư** của tài khoản canary
  (không công khai; người tạo bỏ qua trong ứng dụng TikTok). Video lấy từ `CAI_SMOKE_TIKTOK_VIDEO_URL` (file MP4 nhỏ,
  https công khai).
- `tiktok-ads`: đọc nhà quảng cáo và chiến dịch, rồi đặt TẮT một chiến dịch đang tắt (giá trị tuyệt đối, không đổi gì,
  không chi tiền); nhà quảng cáo canary chưa có chiến dịch nào tắt thì tạo một chiến dịch "cAI smoke" tắt, ngân sách ở
  nhóm quảng cáo (không bao giờ chạy).

Mỗi lệnh ghi có idempotency key riêng (`SmokeContext.call(write=True)`). Chạy:
`npm run connectors:smoke -- --connector tiktok-content` (biến `CAI_SMOKE_*` ở `connector_kit.smoke`).
"""

import os

from connector_kit.smoke import SmokeContext, SmokeFailure, SmokePlan, SmokeStep

VIDEO_URL_ENV = "CAI_SMOKE_TIKTOK_VIDEO_URL"
# Chế độ fake (test) không gọi mạng: URL mẫu chỉ dùng được với simulator.
FAKE_VIDEO_URL = "https://cdn.example.com/cai-smoke.mp4"
SMOKE_CAMPAIGN = "cAI smoke (tắt, không chạy)"


def _accounts(tool: str):
    def step(context: SmokeContext) -> None:
        accounts = context.call(tool, {})["accounts"]
        if not accounts:
            raise SmokeFailure(context.current, "account_not_connected")
        context.values["account"] = next(item["account_id"] for item in accounts if item["default"])

    return step


def _profile(context: SmokeContext) -> None:
    context.call("tiktok_profile", {})
    context.call("tiktok_creator_info", {})


def _draft(context: SmokeContext) -> None:
    url = os.environ.get(VIDEO_URL_ENV, "").strip() or FAKE_VIDEO_URL
    sent = context.call("tiktok_upload_draft", {"video_url": url, "photo_urls": "", "account": ""}, write=True)
    if sent.get("status") not in ("SEND_TO_USER_INBOX", "PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD"):
        raise SmokeFailure(context.current, str(sent.get("status") or "no_status"))


def _advertiser(context: SmokeContext) -> None:
    found = context.call("tiktok_ads_list_advertisers", {})["advertisers"]
    if not found:
        raise SmokeFailure(context.current, "no_advertiser")
    context.values["advertiser_id"] = found[0]["advertiser_id"]


def _disabled_campaign(context: SmokeContext) -> None:
    advertiser = context.values["advertiser_id"]
    campaigns = context.call("tiktok_ads_list_campaigns", {"advertiser_id": advertiser, "page": 1,
                                                           "page_size": 100})["campaigns"]
    disabled = next((item for item in campaigns if item.get("operation_status") == "DISABLE"), None)
    if disabled is None:
        created = context.call("tiktok_ads_create_campaign", {
            "advertiser_id": advertiser, "name": SMOKE_CAMPAIGN, "objective_type": "TRAFFIC",
            "budget_mode": "BUDGET_MODE_INFINITE", "budget": 0, "account": ""}, write=True)
        context.values["campaign_id"] = created["campaign_id"]
    else:
        context.values["campaign_id"] = disabled["campaign_id"]


def _keep_disabled(context: SmokeContext) -> None:
    context.call("tiktok_ads_set_status", {"advertiser_id": context.values["advertiser_id"],
                                           "object_type": "campaign", "object_id": context.values["campaign_id"],
                                           "status": "DISABLE", "account": ""}, write=True)


CONTENT_PLAN = SmokePlan("tiktok-content", (
    SmokeStep("list accounts", _accounts("tiktok_content_list_accounts")),
    SmokeStep("read profile and creator info", _profile),
    SmokeStep("send draft to inbox", _draft, write=True),
))
ADS_PLAN = SmokePlan("tiktok-ads", (
    SmokeStep("list accounts", _accounts("tiktok_ads_list_accounts")),
    SmokeStep("list advertisers", _advertiser),
    SmokeStep("find or create disabled campaign", _disabled_campaign, write=True),
    SmokeStep("keep campaign disabled", _keep_disabled, write=True),
))
PLANS = {CONTENT_PLAN.connector_id: CONTENT_PLAN, ADS_PLAN.connector_id: ADS_PLAN}
