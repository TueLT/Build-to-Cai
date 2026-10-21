"""Đưa Template của một org về bản gốc sau khi test ticket sửa Template (chỉ `CAI_ENV=local|test`).

Làm ba việc trong MỘT transaction:
1. Xóa ticket sửa Template (Spec 058): run nền tảng `platform:template-change` và mọi dòng con theo foreign key
   (proposal, decision, effect…), cùng execution scope của chúng và thông báo trỏ tới chúng. `audit_events` giữ nguyên
   (nhật ký append-only).
2. Xóa mọi Template version SAU `--base` (và dòng con: corpora, member/role theo version…), đưa `template_current` về
   `--base`. Lịch sử Template không dài ra: version tiếp theo lại là base+1. `template_versions` có trigger chặn xóa; script tạm
   tắt đúng trigger đó trong transaction (hoàn tác nếu lỗi), như `clear_conversations`.
3. Đồng bộ lại principal agent theo nội dung của `--base`: tên hiển thị, agent có trong base thì `active`, agent tạo thêm
   sau base thì `disabled`.
4. Ghim lại định nghĩa Template (Spec 087) theo nội dung của `--base`: `template_defs` bất biến nên định nghĩa của version
   đã xóa vẫn còn; org ghim định nghĩa trùng `--base` (dùng lại version mới nhất nếu trùng digest, không thì version mới).

Không đụng hội thoại/phòng: dùng `npm run dev:clear-chats`. Run/hội thoại còn ghim version đã xóa sẽ mồ côi, nên xóa chat
trước hoặc cùng lúc (`npm run dev:reset-test`).

Mặc định chỉ in số dòng (dry run); thêm `--yes` để thực hiện thật.
    npm run dev:reset-template -- --org org-green-sm --base 15          # dry run
    npm run dev:reset-template -- --org org-green-sm --base 15 --yes
"""

import argparse
import sys

from sqlalchemy import and_, select, text, update

from persistence.db import create_admin_engine_from_env
from persistence.schema import metadata
from runtime_config import deployment_environment
from scripts.clear_conversations import (
    ALLOWED_ENVIRONMENTS, _add_rows, _chunks, _close, _immutability_triggers, _in, _ids, collect_notifications,
)
from template.loader import template_from_content
from template.store import lock_org, record_definition
from persistence.tenancy import system_entry

PLATFORM_AGENT_ID = "platform:template-change"


def _delete(conn, selected, *, yes: bool) -> None:
    for table in reversed(metadata.sorted_tables):  # con trước cha
        rows = selected.get(table.name)
        if not rows:
            continue
        keys = list(rows)
        pk_cols = list(table.primary_key.columns)
        guards = _immutability_triggers(conn, table.name)
        print(f"  {table.name}: {len(keys)} dòng" + (" (append-only: tạm tắt trigger chặn xóa)" if guards else ""))
        if not yes:
            continue
        for name in guards:
            conn.execute(text(f'ALTER TABLE "{table.name}" DISABLE TRIGGER "{name}"'))
        conn.execute(table.delete().where(_in(pk_cols, keys)))
        for name in guards:
            conn.execute(text(f'ALTER TABLE "{table.name}" ENABLE TRIGGER "{name}"'))


@system_entry("cli: dọn dữ liệu thử Template của các org được chọn")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Xóa ticket sửa Template và đưa Template về version gốc (chỉ local/test).")
    parser.add_argument("--org", required=True)
    parser.add_argument("--base", required=True, type=int, help="version Template giữ lại làm bản gốc")
    parser.add_argument("--yes", action="store_true", help="thực hiện thật (mặc định chỉ in số dòng)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    environment = deployment_environment()
    if environment not in ALLOWED_ENVIRONMENTS:
        print(f"Từ chối: CAI_ENV={environment!r}; script chỉ chạy ở {', '.join(ALLOWED_ENVIRONMENTS)}.", file=sys.stderr)
        return 2

    t = metadata.tables
    versions, current, runs, principals = t["template_versions"], t["template_current"], t["runs"], t["principals"]
    engine = create_admin_engine_from_env()
    with engine.begin() as conn:
        lock_org(conn, args.org)
        base = conn.execute(select(versions.c.content).where(
            versions.c.org_id == args.org, versions.c.version == args.base)).scalar_one_or_none()
        if base is None:
            print(f"Org {args.org} không có Template version {args.base}.", file=sys.stderr)
            return 1
        now = conn.execute(select(current.c.version).where(current.c.org_id == args.org)).scalar_one()

        selected: dict[str, dict] = {}
        # 1. Ticket: run nền tảng + dòng con; execution scope của chúng (cha của run, nên thêm riêng) nếu không còn run khác dùng.
        _add_rows(conn, selected, runs, and_(runs.c.org_id == args.org, runs.c.agent_id == PLATFORM_AGENT_ID))
        _close(conn, selected)
        scopes = t["execution_scopes"]
        scope_ids = _ids(selected, "runs", "execution_scope_ref")
        run_ids = _ids(selected, "runs", "run_id")
        for part in _chunks(sorted(scope_ids)):
            for scope_id in part:
                others = conn.execute(select(runs.c.run_id).where(runs.c.execution_scope_ref == scope_id)).scalars().all()
                if all(r in run_ids for r in others):
                    _add_rows(conn, selected, scopes, scopes.c.scope_ref == scope_id)
        _close(conn, selected)
        collect_notifications(conn, selected, sweep_org=None)
        tickets = len(run_ids)
        # 2. Version sau base (và dòng con theo foreign key).
        _add_rows(conn, selected, versions, and_(versions.c.org_id == args.org, versions.c.version > args.base))
        _close(conn, selected)
        selected.pop("template_current", None)  # con trỏ được chuyển về base bên dưới, không xóa dòng
        dropped = sorted(row["version"] for row in selected.get("template_versions", {}).values())

        print(f"Org {args.org}: version hiện hành {now} → {args.base}; {tickets} ticket; "
              f"version bị xóa: {dropped or 'không có'}. {'THỰC HIỆN' if args.yes else 'Dry run — thêm --yes để thực hiện'}:")
        if args.yes:
            conn.execute(update(current).where(current.c.org_id == args.org).values(version=args.base))
        _delete(conn, selected, yes=args.yes)

        # 3. Principal agent theo nội dung base.
        template = template_from_content(base)
        names = {agent.member_id: agent.display_name for agent in template.agents}
        rows = conn.execute(select(principals.c.principal_id, principals.c.display_name, principals.c.status)
                            .where(principals.c.org_id == args.org, principals.c.kind == "agent")).all()
        for principal_id, display_name, status in rows:
            changes = {}
            if principal_id in names:
                if display_name != names[principal_id]:
                    changes["display_name"] = names[principal_id]
                if status != "active":
                    changes["status"] = "active"
            elif status == "active":
                changes["status"] = "disabled"
            if changes:
                print(f"  principals {principal_id}: {changes}")
                if args.yes:
                    conn.execute(update(principals).where(principals.c.org_id == args.org,
                                                          principals.c.principal_id == principal_id)
                                 .values(**changes, version=principals.c.version + 1))
        # 4. Định nghĩa ghim theo base.
        if args.yes:
            record_definition(conn, template, base, created_by="reset-template", note=f"về version {args.base}",
                              definition=None, slot_values=None)
        if not args.yes:
            conn.rollback()
    if args.yes:
        print("Xong. Tải lại trang web (F5).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
