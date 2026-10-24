"""Lệnh của người vận hành cho lịch xóa tổ chức (Spec 113 §3), cho yêu cầu gửi qua hỗ trợ khi khách không còn đăng nhập
được (trang `/legal/data-deletion`).

Từ root (cần CAI_DATABASE_URL hoặc CAI_ADMIN_DATABASE_URL trong .env):

- `npm run org:deletion -- list [--json]`: lịch đang chờ/đang xóa, lịch xóa lỗi và tổ chức đã xóa còn chờ thu hồi token
  connector.
- `npm run org:deletion -- schedule --org <org gốc> --confirm-name "<tên tổ chức>"`: lên lịch như nút trong Cài đặt ›
  Dữ liệu (ân hạn `CAI_ORG_DELETION_GRACE_DAYS`, báo mọi thành viên). Audit `org.deletion_scheduled` với actor `cli:owner`.
- `npm run org:deletion -- cancel --org <org gốc>`: hủy lịch trong ân hạn, báo mọi thành viên.
- `npm run org:deletion -- expedite --org <org gốc>`: khách yêu cầu xóa ngay (bằng văn bản): đưa hạn về hiện tại, job xóa
  ở lượt kế. Audit `org.deletion_expedited`.
- `npm run org:deletion -- retry --org <org gốc>`: chạy lại lịch xóa đã hết lượt thử (`purge_failed`) sau khi sửa nguyên
  nhân trong log.

Chạy bằng engine quản trị trong phạm vi hệ thống (đọc mọi tenant), như các lệnh vận hành khác.
"""

import argparse
import json
import sys
from typing import Any

from sqlalchemy import or_, select, text, update

from harness.runtime.messages import platform_message
from persistence.org_deletion import (
    MAX_ATTEMPTS, DeletionInProgress, DeletionScheduled, NoDeletionScheduled, active_deletion, cancel_deletion,
    notify_members, record_audit, schedule_deletion, scheduled_message,
)
from persistence.org_export import tenant_orgs
from persistence.schema import org_deletions, orgs
from persistence.tenancy import system_entry
from runtime_config import org_deletion_grace_days

CLI_ACTOR = "cli:owner"


def deletion_rows(conn) -> list[dict[str, Any]]:
    rows = conn.execute(select(org_deletions).where(or_(
        org_deletions.c.status.in_(("scheduled", "purging")), org_deletions.c.connectors_pending,
    )).order_by(org_deletions.c.scheduled_for)).mappings().all()
    return [{"deletion_id": row["deletion_id"], "org_id": row["org_id"], "orgs": list(row["org_ids"]),
             "status": row["status"], "scheduled_for": row["scheduled_for"].isoformat(), "attempts": row["attempts"],
             "error_code": row["error_code"], "connectors_pending": row["connectors_pending"]} for row in rows]


def _root(conn, org_id: str) -> str | None:
    org = conn.execute(select(orgs.c.org_id, orgs.c.parent_org_id).where(orgs.c.org_id == org_id)).first()
    if org is None:
        print(f"không có org {org_id}", file=sys.stderr)
        return None
    if org.parent_org_id is not None:
        print(f"{org_id} là space của {org.parent_org_id}; lịch xóa đặt ở org gốc", file=sys.stderr)
        return None
    return org.org_id


def _schedule(conn, root: str, confirm: str) -> int:
    name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == root)).scalar_one()
    if confirm.strip() != name.strip():
        print(f"tên không khớp: tên của {root} là {name!r}", file=sys.stderr)
        return 2
    try:
        row = schedule_deletion(conn, root=root, requested_by=CLI_ACTOR, grace_days=org_deletion_grace_days())
    except DeletionScheduled:
        print(f"{root} đã có lịch xóa", file=sys.stderr)
        return 1
    record_audit(conn, root=root, actor=CLI_ACTOR, event="org.deletion_scheduled", deletion_id=row["deletion_id"],
                 digest=None, reason=f"orgs={','.join(row['org_ids'])};scheduled_for={row['scheduled_for'].isoformat()}")
    sent = notify_members(conn, root=root, tenant=row["org_ids"], kind="org.deletion_scheduled",
                          ref=row["deletion_id"], summary=scheduled_message(row["scheduled_for"]))
    print(f"{root}: sẽ xóa lúc {row['scheduled_for']:%Y-%m-%d %H:%M} UTC ({row['deletion_id']}); đã báo {sent} người")
    return 0


def _cancel(conn, root: str) -> int:
    try:
        row = cancel_deletion(conn, root=root, cancelled_by=CLI_ACTOR)
    except NoDeletionScheduled:
        print(f"{root} không có lịch xóa", file=sys.stderr)
        return 1
    except DeletionInProgress:
        print(f"{root} đang bị xóa; không hủy được nữa", file=sys.stderr)
        return 1
    record_audit(conn, root=root, actor=CLI_ACTOR, event="org.deletion_cancelled", deletion_id=row["deletion_id"],
                 digest=None, reason=f"orgs={','.join(row['org_ids'])}")
    sent = notify_members(conn, root=root, tenant=[item["org_id"] for item in tenant_orgs(conn, root)],
                          kind="org.deletion_cancelled", ref=row["deletion_id"],
                          summary=platform_message("org.deletion_cancelled"))
    print(f"{root}: đã hủy lịch xóa {row['deletion_id']}; đã báo {sent} người")
    return 0


def _expedite(conn, root: str) -> int:
    row = active_deletion(conn, root, lock=True)
    if row is None or row["status"] != "scheduled":
        print(f"{root} không có lịch xóa đang chờ", file=sys.stderr)
        return 1
    conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
        scheduled_for=text("now()")))
    record_audit(conn, root=root, actor=CLI_ACTOR, event="org.deletion_expedited", deletion_id=row["deletion_id"],
                 digest=None, reason=f"was={row['scheduled_for'].isoformat()}")
    print(f"{root}: lịch xóa {row['deletion_id']} tới hạn ngay; worker xóa ở lượt kế")
    return 0


def _retry(conn, root: str) -> int:
    row = active_deletion(conn, root, lock=True)
    if row is None or row["status"] != "purging" or row["attempts"] < MAX_ATTEMPTS:
        print(f"{root} không có lịch xóa đã hết lượt thử", file=sys.stderr)
        return 1
    conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
        attempts=0, lease_until=text("now()"), error_code=None))
    print(f"{root}: chạy lại lịch xóa {row['deletion_id']} ở lượt kế của worker")
    return 0


@system_entry("cli: lịch xóa tổ chức của mọi org")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="org:deletion", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="lịch xóa đang chờ, đang chạy hoặc còn việc")
    listing.add_argument("--json", action="store_true")
    schedule = commands.add_parser("schedule", help="lên lịch xóa một org gốc")
    schedule.add_argument("--org", required=True)
    schedule.add_argument("--confirm-name", required=True)
    for name, help_text in (("cancel", "hủy lịch xóa trong ân hạn"), ("expedite", "đưa hạn xóa về hiện tại"),
                            ("retry", "chạy lại lịch xóa đã hết lượt thử")):
        commands.add_parser(name, help=help_text).add_argument("--org", required=True)
    args = parser.parse_args(argv)

    from persistence.db import create_admin_engine_from_env

    engine = create_admin_engine_from_env()
    try:
        if args.command == "list":
            with engine.connect() as conn:
                rows = deletion_rows(conn)
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            for row in [] if args.json else rows:
                print(f"{row['org_id']:<28} {row['status']:<9} {row['scheduled_for'][:16]}  lượt {row['attempts']}"
                      f"  {row['error_code'] or ''}{'  connector chờ thu hồi lại' if row['connectors_pending'] else ''}")
            return 0
        with engine.begin() as conn:
            root = _root(conn, args.org)
            if root is None:
                return 1
            if args.command == "schedule":
                return _schedule(conn, root, args.confirm_name)
            return {"cancel": _cancel, "expedite": _expedite, "retry": _retry}[args.command](conn, root)
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
