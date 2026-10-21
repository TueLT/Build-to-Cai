"""Smoke sống của connector Meta (Spec 130 §10, check D5; Spec 132): đọc tài khoản và tài sản, rồi một lệnh ghi an toàn.

- `meta-pages`: đăng một bài **không công khai** (`published: false`, không ai ngoài người quản lý Page thấy) trên Page
  canary rồi xóa ngay.
- `meta-ads`: kiểm tra hợp lệ một chiến dịch tạm dừng (`validate_only`, Meta không tạo gì, không chi tiền).

Mỗi lệnh ghi có idempotency key riêng (`SmokeContext.call(write=True)`). Chạy:
`npm run connectors:smoke -- --connector meta-pages` (biến `CAI_SMOKE_*` ở `connector_kit.smoke`).
"""

from connector_kit.smoke import SmokeContext, SmokeFailure, SmokePlan, SmokeStep

SMOKE_MESSAGE = "cAI smoke (bài ẩn, tự xóa)"


def _accounts(tool: str):
    def step(context: SmokeContext) -> None:
        accounts = context.call(tool, {})["accounts"]
        if not accounts:
            raise SmokeFailure(context.current, "account_not_connected")
        context.values["account"] = next(item["account_id"] for item in accounts if item["default"])

    return step


def _pages(context: SmokeContext) -> None:
    pages = context.call("facebook_list_pages", {})["pages"]
    if not pages:
        raise SmokeFailure(context.current, "no_page")
    context.values["page_id"] = pages[0]["page_id"]


def _unpublished_post(context: SmokeContext) -> None:
    created = context.call("facebook_publish_post", {
        "page_id": context.values["page_id"], "message": SMOKE_MESSAGE, "link": "", "image_url": "",
        "published": False, "scheduled_publish_time": 0, "account": ""}, write=True)
    context.values["post_id"] = created["post_id"]


def _delete_post(context: SmokeContext) -> None:
    context.call("facebook_delete_post", {"post_id": context.values["post_id"], "account": ""}, write=True)


def _ad_accounts(context: SmokeContext) -> None:
    found = context.call("meta_ads_list_ad_accounts", {})["ad_accounts"]
    if not found:
        raise SmokeFailure(context.current, "no_ad_account")
    context.values["ad_account_id"] = found[0]["ad_account_id"]


def _validate_campaign(context: SmokeContext) -> None:
    checked = context.call("meta_ads_create_campaign", {
        "ad_account_id": context.values["ad_account_id"], "name": "cAI smoke (validate only)",
        "objective": "OUTCOME_TRAFFIC", "daily_budget": 0, "lifetime_budget": 0, "stop_time": "",
        "special_ad_categories": "NONE", "validate_only": True, "account": ""}, write=True)
    if checked.get("validated") is not True:
        raise SmokeFailure(context.current, "not_validated")


PAGES_PLAN = SmokePlan("meta-pages", (
    SmokeStep("list accounts", _accounts("meta_pages_list_accounts")),
    SmokeStep("list pages", _pages),
    SmokeStep("create unpublished post", _unpublished_post, write=True),
    SmokeStep("delete post", _delete_post, write=True),
))
ADS_PLAN = SmokePlan("meta-ads", (
    SmokeStep("list accounts", _accounts("meta_ads_list_accounts")),
    SmokeStep("list ad accounts", _ad_accounts),
    SmokeStep("validate paused campaign", _validate_campaign, write=True),
))
PLANS = {PAGES_PLAN.connector_id: PAGES_PLAN, ADS_PLAN.connector_id: ADS_PLAN}
