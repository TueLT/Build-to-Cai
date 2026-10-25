"""Trần chi tiêu theo tài khoản quảng cáo (Spec 135): quy tắc của `connector_kit.spend` và server thật trên nhà cung
cấp giả (Google Ads, Meta, TikTok), không gọi nền tảng thật.

Admin đặt trần qua `POST /admin/spend-caps` (chỉ tài khoản quảng cáo đã có trong tài sản đã tải, tiền tệ theo tài sản);
bản xem trước kèm `cai_monthly_cap` và `blocked`; lệnh ghi vượt trần bị từ chối trước khi gọi nhà cung cấp, slot chống
trùng được giải phóng; lần gửi lại một lệnh đã xong vẫn trả kết quả cũ.
"""

import json

import httpx2
import pytest

from tests.connector_support import TOOLS, admin_headers, connect, load_tool_module, mcp_call, redirect_query

from task_services.platform import tool_write_preview

from connector_kit import errors, spend  # noqa: E402 — sys.path do connector_support thêm

marketing = load_tool_module("cai_mcp_google_marketing_server", TOOLS / "mcp_google_marketing" / "server.py")
google_sim = __import__("google_marketing_sim")
meta = load_tool_module("cai_mcp_meta_server", TOOLS / "mcp_meta" / "server.py")
meta_sim = __import__("meta_sim")
tiktok = load_tool_module("cai_mcp_tiktok_server", TOOLS / "mcp_tiktok" / "server.py")
tiktok_sim = __import__("tiktok_sim")

ORG = "org-caps-a"
OTHER_ORG = "org-caps-b"
HEADLINES = json.dumps(["Hoa Tết giao trong ngày", "Hoa tươi TP.HCM", "Đặt hoa online dễ dàng"])
DESCRIPTIONS = json.dumps(["Hoa tươi mỗi sáng, giao tận nơi trong 2 giờ.", "Chọn mẫu, đặt online, nhận hoa đúng giờ."])
KEYWORDS = json.dumps(["hoa tết", "đặt hoa online"])


class Clock:
    def __init__(self, now: float = 1_790_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def google():
    running = marketing.start_fake(clock=Clock())
    yield running
    running.stop()


@pytest.fixture
def meta_fake():
    running = meta.start_fake(clock=Clock(), video_polls=2)
    yield running
    running.stop()


@pytest.fixture
def tiktok_fake():
    running = tiktok.start_fake(clock=Clock())
    yield running
    running.stop()


def assets(running, connector: str, org: str = ORG) -> list[dict]:
    response = httpx2.get(f"{running.origin}/admin/assets", headers=admin_headers(running, org, connector))
    assert response.status_code == 200, response.text
    return response.json()["assets"]


def set_cap(running, connector: str, ad_account_id: str, monthly_cap, org: str = ORG) -> httpx2.Response:
    return httpx2.post(f"{running.origin}/admin/spend-caps", json={"ad_account_id": ad_account_id,
                                                                    "monthly_cap": monthly_cap},
                       headers=admin_headers(running, org, connector))


def caps(running, connector: str, org: str = ORG) -> list[dict]:
    response = httpx2.get(f"{running.origin}/admin/spend-caps", headers=admin_headers(running, org, connector))
    assert response.status_code == 200, response.text
    return response.json()["caps"]


def call(running, tool: str, args: dict, *, key: str | None = None, org: str = ORG) -> tuple[bool, dict]:
    return mcp_call(running, org, tool, args, idempotency_key=key)


def ok(running, tool: str, args: dict, **kwargs) -> dict:
    is_error, body = call(running, tool, args, **kwargs)
    assert not is_error, body
    return body


def failed(running, tool: str, args: dict, **kwargs) -> dict:
    is_error, body = call(running, tool, args, **kwargs)
    assert is_error, body
    return body["error"]


def preview(running, family: str, tool: str, args: dict) -> dict:
    return ok(running, f"{family}_preview_write", {"tool": tool, "args": json.dumps(args)})


def campaign_args(**overrides) -> dict:
    return {"name": "Hoa Tết 2027 - tìm kiếm", "daily_budget": 200000, "final_url": "https://hoamai.vn/hoa-tet",
            "headlines": HEADLINES, "descriptions": DESCRIPTIONS, "keywords": KEYWORDS} | overrides


# --- Quy tắc ---


@pytest.mark.parametrize(("block", "expected"), [
    ({"monthly_max": 6_080_000, "daily_budget": 200000}, 6_080_000),
    ({"lifetime_budget": 2_000_000}, 2_000_000),
    ({"daily_budget": 100000}, 3_040_000),
    ({"daily_budget": 0, "monthly_max": None}, None),
    ({"daily_budget": float("inf"), "lifetime_budget": -5}, None),
    ({"note": "ngân sách ở nhóm quảng cáo"}, None),
])
def test_commitment_is_monthly_max_then_lifetime_then_daily(block, expected):
    assert spend.commitment(block) == expected


def test_exceeded_compares_in_the_cap_currency():
    found = {"act_1": {"monthly_cap": 5_000_000.0, "currency": "VND"}}
    assert spend.exceeded({"ad_account_id": "act_1", "currency": "VND", "monthly_max": 5_000_000}, found) is None
    over = spend.exceeded({"ad_account_id": "act_1", "currency": "VND", "monthly_max": 6_080_000}, found)
    assert over.code == errors.SPEND_CAP_EXCEEDED and "6.080.000 VND" in over.message and "5.000.000 VND" in over.message
    assert over.details == {"ad_account_id": "act_1", "monthly_cap": 5_000_000.0, "currency": "VND",
                            "commitment": 6_080_000.0}
    other = spend.exceeded({"ad_account_id": "act_1", "currency": "USD", "daily_budget": 1}, found)
    assert other.code == errors.SPEND_CAP_EXCEEDED and "USD" in other.message
    assert spend.exceeded({"ad_account_id": "act_2", "currency": "VND", "monthly_max": 9e9}, found) is None
    assert spend.exceeded(None, found) is None


@pytest.mark.parametrize("value", [-1, "5000000", True, float("nan"), 1e13])
def test_invalid_caps_are_refused(value):
    with pytest.raises(ValueError):
        spend.check_amount(value)


def test_zero_or_null_cap_means_no_cap():
    assert spend.check_amount(None) is None and spend.check_amount(0) is None
    assert spend.check_amount(5_000_000) == 5_000_000.0


def test_platform_keeps_the_cap_and_the_block_of_the_preview():
    stored = tool_write_preview({"status": "ok", "summary": "Tạo chiến dịch", "spend": {
        "ad_account_id": "act_1", "currency": "VND", "monthly_max": 6_080_000, "cai_monthly_cap": 5_000_000},
        "blocked": {"code": errors.SPEND_CAP_EXCEEDED, "message": "vượt trần"}})
    assert stored["spend"]["cai_monthly_cap"] == 5_000_000 and stored["blocked"]["code"] == "spend_cap_exceeded"
    assert tool_write_preview({"status": "ok", "spend": {"monthly_max": 1, "cai_monthly_cap": -1}})["spend"][
        "cai_monthly_cap"] is None


# --- Google Ads ---


def test_admin_sets_cap_only_on_listed_ad_account_with_its_currency(google):
    redirect_query(connect(google, ORG, "google-ads", identity=google_sim.OWNER_EMAIL))
    assert caps(google, "google-ads") == []
    refused = set_cap(google, "google-ads", "9999999999", 5_000_000)  # không phải tài sản của tài khoản nào
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "asset_not_found"
    [listed] = [item for item in assets(google, "google-ads") if item["id"] == google_sim.SHOP_CUSTOMER]
    assert "monthly_cap" not in listed
    for bad in (-1, "nhiều", 1e13):
        assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, bad).status_code == 400
    assert set_cap(google, "google-ads", "act/../x", 1).json()["error"]["code"] == "invalid_ad_account"
    stored = set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 5_000_000)
    assert stored.status_code == 200, stored.text
    assert stored.json() | {"updated_at": None} == {"ad_account_id": google_sim.SHOP_CUSTOMER, "monthly_cap": 5_000_000,
                                                   "currency": "VND", "updated_at": None}
    [cap] = caps(google, "google-ads")
    assert cap["monthly_cap"] == 5_000_000 and cap["currency"] == "VND"
    [listed] = [item for item in assets(google, "google-ads") if item["id"] == google_sim.SHOP_CUSTOMER]
    assert listed["monthly_cap"] == 5_000_000
    # Trần thuộc org (và product): org khác, product khác của cùng server không thấy.
    assert caps(google, "google-ads", org=OTHER_ORG) == [] and caps(google, "youtube") == []
    removed = set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, None)
    assert removed.status_code == 200 and removed.json()["monthly_cap"] is None and caps(google, "google-ads") == []


def test_campaign_over_cap_is_blocked_in_preview_and_refused_at_write(google):
    redirect_query(connect(google, ORG, "google-ads", identity=google_sim.OWNER_EMAIL))
    assets(google, "google-ads")
    shown = preview(google, "google_ads", "google_ads_create_search_campaign", campaign_args())
    assert shown["spend"]["monthly_max"] == 6_080_000 and "cai_monthly_cap" not in shown["spend"]
    assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 5_000_000).status_code == 200
    shown = preview(google, "google_ads", "google_ads_create_search_campaign", campaign_args())
    assert shown["spend"]["cai_monthly_cap"] == 5_000_000
    assert shown["blocked"]["code"] == errors.SPEND_CAP_EXCEEDED and "5.000.000 VND" in shown["blocked"]["message"]
    error = failed(google, "google_ads_create_search_campaign", campaign_args(), key="c1")
    assert error["code"] == errors.SPEND_CAP_EXCEEDED and error["details"]["commitment"] == 6_080_000
    assert not [item for item in google.sim.mutations if "operations" in item]  # không gọi Google
    within = preview(google, "google_ads", "google_ads_create_search_campaign", campaign_args(daily_budget=150000))
    assert "blocked" not in within and within["spend"]["cai_monthly_cap"] == 5_000_000
    # Slot chống trùng được giải phóng: admin nâng trần, cùng key chạy được; hạ trần sau đó không chặn lần gửi lại.
    assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 7_000_000).status_code == 200
    created = ok(google, "google_ads_create_search_campaign", campaign_args(), key="c1")
    assert created["status"] == "PAUSED"
    assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 1_000_000).status_code == 200
    replay = ok(google, "google_ads_create_search_campaign", campaign_args(), key="c1")
    assert replay["replayed"] is True and len([item for item in google.sim.mutations if "operations" in item]) == 1
    # Bật chiến dịch / đổi ngân sách cũng theo trần (khoản chi theo ngân sách hiện tại hoặc mới).
    enable = {"campaign_id": created["campaign_id"], "status": "ENABLED"}
    assert failed(google, "google_ads_set_status", enable, key="s1")["code"] == errors.SPEND_CAP_EXCEEDED
    assert google.sim.campaigns[created["campaign_id"]]["status"] == "PAUSED"
    pause = ok(google, "google_ads_set_status", {"campaign_id": created["campaign_id"], "status": "PAUSED"}, key="s2")
    assert pause["status"] == "PAUSED"  # tạm dừng không có khoản chi: không bị chặn
    budget = {"campaign_id": google_sim.SEED_CAMPAIGN, "daily_budget": 50000}
    assert failed(google, "google_ads_update_budget", budget, key="b1")["code"] == errors.SPEND_CAP_EXCEEDED
    assert ok(google, "google_ads_update_budget", budget | {"daily_budget": 30000}, key="b2")["daily_budget"] == 30000


def test_broken_preview_at_write_time_fails_cleanly_without_sending(google, monkeypatch):
    redirect_query(connect(google, ORG, "google-ads", identity=google_sim.OWNER_EMAIL))
    assets(google, "google-ads")
    assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 9_000_000).status_code == 200
    product, build = google.running.connector.previews["google_ads_create_search_campaign"]

    def broken(session, args):
        raise KeyError("customer")

    monkeypatch.setitem(google.running.connector.previews, "google_ads_create_search_campaign", (product, broken))
    error = failed(google, "google_ads_create_search_campaign", campaign_args(), key="k1")
    assert error["code"] == errors.PROVIDER_ERROR and "trần chi tiêu" in error["message"]
    assert not [item for item in google.sim.mutations if "operations" in item]
    # Slot không bị khóa ở `unknown`: sửa xong, cùng key chạy được.
    monkeypatch.setitem(google.running.connector.previews, "google_ads_create_search_campaign", (product, build))
    assert ok(google, "google_ads_create_search_campaign", campaign_args(), key="k1")["status"] == "PAUSED"


def test_forget_org_removes_caps(google):
    redirect_query(connect(google, ORG, "google-ads", identity=google_sim.OWNER_EMAIL))
    assets(google, "google-ads")
    assert set_cap(google, "google-ads", google_sim.SHOP_CUSTOMER, 5_000_000).status_code == 200
    response = httpx2.post(f"{google.origin}/admin/oauth/forget-org", json={}, headers=admin_headers(google, ORG))
    assert response.status_code == 200, response.text
    assert caps(google, "google-ads") == []


# --- Meta, TikTok: cùng kit, khối `spend` riêng của từng connector ---


def test_meta_budget_and_activation_follow_the_cap(meta_fake):
    redirect_query(connect(meta_fake, ORG, "meta-ads", identity=meta_sim.BISU_LABEL))
    ids = {item["id"]: item for item in assets(meta_fake, "meta-ads")}
    assert ids["act_1001"]["currency"] == "VND"
    assert set_cap(meta_fake, "meta-ads", "act_1001", 5_000_000).status_code == 200
    [campaign] = ok(meta_fake, "meta_ads_list_campaigns", {})["campaigns"]  # 200.000 VND/ngày → 6.080.000/tháng
    activate = {"object_id": campaign["id"], "status": "ACTIVE"}
    shown = preview(meta_fake, "meta_ads", "meta_ads_set_status", activate)
    assert shown["spend"]["cai_monthly_cap"] == 5_000_000 and shown["blocked"]["code"] == errors.SPEND_CAP_EXCEEDED
    assert failed(meta_fake, "meta_ads_set_status", activate, key="st1")["code"] == errors.SPEND_CAP_EXCEEDED
    assert meta_fake.sim.campaigns[campaign["id"]]["status"] == "PAUSED"
    lower = {"object_id": campaign["id"], "daily_budget": 150000}
    ok(meta_fake, "meta_ads_update_budget", lower, key="b1")
    ok(meta_fake, "meta_ads_set_status", activate, key="st2")
    assert meta_fake.sim.campaigns[campaign["id"]]["status"] == "ACTIVE"
    raise_budget = {"object_id": campaign["id"], "daily_budget": 300000}
    assert failed(meta_fake, "meta_ads_update_budget", raise_budget, key="b2")["code"] == errors.SPEND_CAP_EXCEEDED
    assert meta_fake.sim.campaigns[campaign["id"]]["daily_budget"] == "150000"


def test_tiktok_campaign_over_cap_is_refused(tiktok_fake):
    redirect_query(connect(tiktok_fake, ORG, "tiktok-ads", identity=tiktok_sim.ADS_OWNER_LABEL))
    assets(tiktok_fake, "tiktok-ads")
    assert set_cap(tiktok_fake, "tiktok-ads", tiktok_sim.VND_ADVERTISER, 5_000_000).status_code == 200
    args = {"advertiser_id": tiktok_sim.VND_ADVERTISER, "name": "Hoa Tết 2027", "objective_type": "TRAFFIC",
            "budget_mode": "BUDGET_MODE_DAY", "budget": 300000}
    shown = preview(tiktok_fake, "tiktok_ads", "tiktok_ads_create_campaign", args)
    assert shown["blocked"]["code"] == errors.SPEND_CAP_EXCEEDED
    assert failed(tiktok_fake, "tiktok_ads_create_campaign", args, key="c1")["code"] == errors.SPEND_CAP_EXCEEDED
    assert not [item for item in tiktok_fake.sim.requests if "/campaign/create/" in item["url"]]
    lifetime = args | {"budget_mode": "BUDGET_MODE_TOTAL", "budget": 2_000_000}
    assert ok(tiktok_fake, "tiktok_ads_create_campaign", lifetime, key="c2")["operation_status"] == "DISABLE"
