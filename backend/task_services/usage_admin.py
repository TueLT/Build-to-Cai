"""Lệnh của owner nền tảng cho chi phí model và hạn mức tháng (Spec 122 §6).

Từ root (cần CAI_DATABASE_URL hoặc CAI_ADMIN_DATABASE_URL trong .env):

- `npm run usage:orgs -- [--month YYYY-MM] [--json]`: mọi org gốc với hạn mức, chi tiêu bằng khóa nền tảng, chi tiêu bằng
  khóa riêng (BYOK) và trạng thái của tháng (UTC); dòng `_platform` là lời gọi không gán được org.
- `npm run usage:cap -- --org <org_id> (--usd N | --unlimited | --default)`: đặt hạn mức tháng của một org gốc (USD), bỏ
  giới hạn, hoặc quay về mặc định của deployment (`CAI_FREE_TIER_MONTHLY_CAP_USD`, 10). Có hiệu lực với lượt sau (worker
  đọc lại sau tối đa 10 giây). Audit `org.usage_cap.changed`.

Chạy bằng engine quản trị trong phạm vi hệ thống (đọc mọi tenant), như các lệnh vận hành khác.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from persistence.audit import append_audit
from persistence.schema import model_usage_hourly, orgs
from persistence.tenancy import system_entry
from persistence.usage_ledger import (
    UNATTRIBUTED, CapConfigurationError, default_cap_micros, micros_to_usd, month_bounds, read_allowance, set_cap,
)
from task_services.usage import parse_month

CLI_ACTOR = "cli:owner"


def org_rows(conn, now: datetime) -> list[dict[str, Any]]:
    """Mọi org gốc (và dòng không gán org nếu có) cho tháng chứa `now`."""
    start, end = month_bounds(now)
    roots = conn.execute(select(orgs.c.org_id, orgs.c.name).where(orgs.c.parent_org_id.is_(None))
                         .order_by(orgs.c.org_id)).all()
    rows = []
    for root in roots:
        allowance = read_allowance(conn, root.org_id, now)
        rows.append({"org_id": root.org_id, "name": root.name,
                     "cap_usd": None if allowance.cap_micros is None else micros_to_usd(allowance.cap_micros),
                     "spent_usd": micros_to_usd(allowance.spent_micros),
                     "byok_usd": micros_to_usd(allowance.byok_micros),
                     "state": "unlimited" if allowance.cap_micros is None else allowance.state})
    h = model_usage_hourly.c
    unattributed = conn.execute(select(func.coalesce(func.sum(h.cost_micros), 0)).where(
        h.org_id == UNATTRIBUTED, h.hour >= start, h.hour < end)).scalar_one()
    if unattributed:
        rows.append({"org_id": UNATTRIBUTED, "name": "(không gán org)", "cap_usd": None,
                     "spent_usd": micros_to_usd(int(unattributed)), "byok_usd": 0.0, "state": "unlimited"})
    rows.sort(key=lambda row: -(row["spent_usd"] + row["byok_usd"]))
    return rows


def _print_orgs(rows: list[dict[str, Any]], month: str) -> None:
    print(f"Chi phí model tháng {month} (USD, UTC)")
    print(f"{'org':<28} {'hạn mức':>9} {'nền tảng':>10} {'khóa riêng':>10}  trạng thái")
    for row in rows:
        cap = "∞" if row["cap_usd"] is None else f"{row['cap_usd']:.2f}"
        print(f"{row['org_id'][:28]:<28} {cap:>9} {row['spent_usd']:>10.4f} {row['byok_usd']:>10.4f}  {row['state']}")


@system_entry("cli: chi phí model và hạn mức của mọi org")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="usage", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("orgs", help="chi phí và hạn mức của mọi org gốc")
    listing.add_argument("--month", help="YYYY-MM (mặc định tháng hiện tại, UTC)")
    listing.add_argument("--json", action="store_true")
    cap = commands.add_parser("cap", help="đặt hạn mức tháng của một org gốc")
    cap.add_argument("--org", required=True)
    choice = cap.add_mutually_exclusive_group(required=True)
    choice.add_argument("--usd", type=float)
    choice.add_argument("--unlimited", action="store_true")
    choice.add_argument("--default", action="store_true")
    args = parser.parse_args(argv)

    from persistence.db import create_admin_engine_from_env

    engine = create_admin_engine_from_env()
    now = datetime.now(UTC)
    try:
        if args.command == "orgs":
            try:
                when = parse_month(args.month, now)
            except Exception:
                print("--month phải có dạng YYYY-MM", file=sys.stderr)
                return 2
            with engine.connect() as conn:
                rows = org_rows(conn, when)
            month = when.strftime("%Y-%m")
            if args.json:
                print(json.dumps({"month": month, "orgs": rows}, ensure_ascii=False, indent=2))
            else:
                _print_orgs(rows, month)
            return 0
        with engine.begin() as conn:
            org = conn.execute(select(orgs.c.org_id, orgs.c.parent_org_id).where(orgs.c.org_id == args.org)).first()
            if org is None:
                print(f"không có org {args.org}", file=sys.stderr)
                return 1
            if org.parent_org_id is not None:
                print(f"{args.org} là space của {org.parent_org_id}; hạn mức đặt ở org gốc", file=sys.stderr)
                return 1
            try:
                set_cap(conn, args.org, actor=CLI_ACTOR, usd=args.usd, unlimited=args.unlimited)
            except CapConfigurationError as error:
                print(str(error), file=sys.stderr)
                return 2
            label = "unlimited" if args.unlimited else "default" if args.default else f"{args.usd:.2f}"
            append_audit(conn, org_id=args.org, actor_id=CLI_ACTOR, event="org.usage_cap.changed",
                         resource_type="org", resource_id=args.org, decision="allow", reason_code=label)
            allowance = read_allowance(conn, args.org, now)
        cap_text = ("không giới hạn" if allowance.cap_micros is None
                    else f"${micros_to_usd(allowance.cap_micros):.2f}"
                    + (" (mặc định)" if args.default and allowance.cap_micros == default_cap_micros() else ""))
        print(f"{args.org}: hạn mức tháng {cap_text}; đã dùng ${micros_to_usd(allowance.spent_micros):.4f} "
              f"bằng khóa nền tảng ({allowance.state})")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
