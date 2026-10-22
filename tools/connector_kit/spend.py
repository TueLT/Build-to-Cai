"""Trần chi tiêu quảng cáo theo tài khoản quảng cáo (Spec 135): admin đặt, connector server tự chặn.

Admin của org đặt **trần tháng** cho từng tài khoản quảng cáo (ad account Meta, nhà quảng cáo TikTok, tài khoản Google
Ads) ở trang Kết nối; cAI chuyển qua `POST /admin/spend-caps`. Trần nằm trong kho token của server
(`<product>/<org>/spend-caps`, cùng vòng đời với tài khoản: `forget-org` xóa), không trong DB của cAI.

Khoản cam kết của một lệnh ghi đọc từ khối `spend` của bản xem trước (Spec 132 §4), đúng con số người duyệt thấy:

| Khối `spend` có | Khoản cam kết một tháng |
| --- | --- |
| `monthly_max` | `monthly_max` (connector đã tính: ngân sách ngày × 30,4 hoặc ngân sách trọn đời) |
| `lifetime_budget` | `lifetime_budget` |
| `daily_budget` | `daily_budget` × 30,4 |
| không số nào | không kiểm (vd. ngân sách nằm ở nhóm quảng cáo): lệnh được chạy |

Khoản cam kết > trần → bản xem trước có `blocked` (`spend_cap_exceeded`) và lệnh ghi bị từ chối trước khi gọi nhà cung
cấp. Tiền tệ của khối khác tiền tệ của trần → cũng chặn (không quy đổi). Trần áp cho **từng thay đổi** (một chiến dịch,
một nhóm, một lần đổi ngân sách), không cộng dồn mọi chiến dịch của tài khoản; trần của chính nền tảng (account spending
limit của Meta, Budget Manager của TikTok) vẫn là lớp chặn tổng.
"""

import math
import re
import time
from typing import Any

from connector_kit import errors
from connector_kit.accounts import AccountManager, account_path, check_org
from connector_kit.errors import ConnectorError

DAYS_PER_MONTH = 30.4
MAX_CAP = 1e12
MAX_CAPS = 200
CAPS_NAME = "spend-caps"
AD_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def caps_key(manager: AccountManager, org_id: str) -> str:
    return account_path(manager.product.product_id, check_org(org_id), None) + "/" + CAPS_NAME


def caps(manager: AccountManager, org_id: str) -> dict[str, dict[str, Any]]:
    """`{ad_account_id: {"monthly_cap", "currency", "updated_at"}}` của org cho product này."""
    record = manager.vault.get(caps_key(manager, org_id)) or {}
    found = record.get("caps")
    return found if isinstance(found, dict) else {}


def set_cap(manager: AccountManager, org_id: str, ad_account_id: str, monthly_cap: float | None,
            currency: str) -> dict[str, Any] | None:
    """Đặt (hoặc bỏ, khi `monthly_cap` là None) trần tháng của một tài khoản quảng cáo; trả mục đã lưu."""
    key = caps_key(manager, org_id)
    current = dict(caps(manager, org_id))
    if monthly_cap is None:
        current.pop(ad_account_id, None)
        stored = None
    else:
        if len(current) >= MAX_CAPS and ad_account_id not in current:
            raise ConnectorError(errors.INVALID_ARGUMENT, f"quá {MAX_CAPS} trần chi tiêu cho một connector")
        stored = {"monthly_cap": monthly_cap, "currency": currency, "updated_at": time.time()}
        current[ad_account_id] = stored
    if current:
        manager.vault.put(key, {"caps": current})
    else:
        manager.vault.delete(key)
    return stored


def check_amount(value: Any) -> float | None:
    """Trần hợp lệ: số hữu hạn > 0 và ≤ MAX_CAP; None/0 = bỏ trần. Sai dạng → ValueError."""
    if value is None or value == 0:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 < value <= MAX_CAP:
        raise ValueError(f"monthly_cap phải là số lớn hơn 0 và không quá {MAX_CAP:.0f}, hoặc null để bỏ trần")
    return float(value)


def commitment(spend: dict[str, Any]) -> float | None:
    """Khoản cam kết một tháng của khối `spend` (bảng ở đầu module); không có số → None."""
    def amount(name: str) -> float | None:
        value = spend.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            return None
        return float(value)

    monthly, lifetime, daily = amount("monthly_max"), amount("lifetime_budget"), amount("daily_budget")
    if monthly is not None:
        return monthly
    if lifetime is not None:
        return lifetime
    return round(daily * DAYS_PER_MONTH, 2) if daily is not None else None


def money_text(amount: float, currency: str) -> str:
    """Số tiền kiểu Việt Nam (dấu chấm nhóm nghìn), không phần lẻ khi tròn: `9.120.000 VND`."""
    text = f"{amount:,.0f}" if float(amount).is_integer() else f"{amount:,.2f}"
    return text.replace(",", " ").replace(".", ",").replace(" ", ".") + (f" {currency}" if currency else "")


def exceeded(spend: Any, found: dict[str, dict[str, Any]]) -> ConnectorError | None:
    """Lỗi `spend_cap_exceeded` khi khoản cam kết của khối `spend` vượt trần của tài khoản quảng cáo; không trần → None."""
    if not isinstance(spend, dict):
        return None
    cap = found.get(str(spend.get("ad_account_id") or ""))
    amount = commitment(spend)
    if cap is None or amount is None:
        return None
    limit, currency = float(cap["monthly_cap"]), str(cap.get("currency") or "")
    details = {"ad_account_id": str(spend.get("ad_account_id")), "monthly_cap": limit, "currency": currency,
               "commitment": amount}
    spent_in = str(spend.get("currency") or "")
    if currency and spent_in and spent_in != currency:
        return ConnectorError(errors.SPEND_CAP_EXCEEDED, (
            f"tài khoản quảng cáo dùng {spent_in}, trần chi tiêu đặt theo {currency}: admin đặt lại trần ở trang Kết "
            "nối"), details=details)
    if amount <= limit:
        return None
    return ConnectorError(errors.SPEND_CAP_EXCEEDED, (
        f"khoản chi cam kết khoảng {money_text(amount, currency)} một tháng vượt trần {money_text(limit, currency)} "
        "mà admin đặt cho tài khoản quảng cáo này; giảm ngân sách hoặc nhờ admin nâng trần ở trang Kết nối"),
        details=details)


def annotate(preview: dict[str, Any], found: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Bản xem trước kèm trần: `spend.cai_monthly_cap` và `blocked` khi vượt (không ghi đè `blocked` sẵn có)."""
    spend = preview.get("spend")
    if not isinstance(spend, dict):
        return preview
    cap = found.get(str(spend.get("ad_account_id") or ""))
    if cap is None:
        return preview
    annotated = preview | {"spend": spend | {"cai_monthly_cap": float(cap["monthly_cap"])}}
    problem = exceeded(spend, found)
    if problem is not None and not preview.get("blocked"):
        annotated["blocked"] = {"code": problem.code, "message": problem.message}
    return annotated
