"""Dọn dấu vết một lần tập demo "onboard team qua Admin assistant" (kịch bản ở kich-ban-test/) trên DB local.

Seed lại Template từ file (`npm run template:seed -- … --force-new-version`) chỉ đưa Template về bản gốc; agent, phòng và
hội thoại mà trợ lý quản trị đã tạo vẫn còn trong DB: principal của agent cũ chặn tạo lại cùng `member_id`, hội thoại phòng
có id cố định theo `room_id` nên lịch sử cũ hiện lại. Script này xóa các dòng đó, đi theo khóa ngoại (con trước, cha sau):

- agent nêu ở `--agents` (phải không còn trong `templates/<dir>/agents/*.yaml`), cùng run của chúng;
- hội thoại với các agent đó và hội thoại của phòng nêu ở `--rooms` (phải không còn trong `rooms.yaml`);
- tùy chọn `--pa-conversations`: hội thoại với trợ lý quản trị có tin chứa "Yêu cầu onboard".

Người được thêm (vd `user-fleet-reporter`) giữ nguyên: seed lại đã tắt họ, lần onboard sau bật lại. Chạy **sau** khi seed lại
Template. Mặc định chỉ đếm (dry run) và liệt kê agent/phòng ngoài Template; chỉ nêu đúng agent, phòng của lần tập vì DB local
có thể còn agent thử nghiệm khác. `decisions`, `run_config_snapshots` có trigger append-only nên xóa thật cần thêm
`--bypass-append-only` (tắt trigger trong transaction của script bằng `session_replication_role = replica`, cần superuser;
backup DB trước). Chỉ dùng cho DB local/demo; tập lại nhiều lần thì restore snapshot (kịch bản demo, mục chuẩn bị).

    uv run --env-file ../.env --directory backend python ../tools/demo/reset_onboard_demo.py \
        --agents gsm-bao-cao-kpi,gsm-soan-bao-cao --rooms bao-cao-van-hanh --pa-conversations [--yes --bypass-append-only]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from persistence.db import create_admin_engine_from_env  # noqa: E402 — chạy từ backend/ (uv --directory backend)
from persistence.tenancy import system_entry  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
MAX_DEPTH = 12


def template_ids(template_dir: Path) -> tuple[set[str], set[str]]:
    agents = {yaml.safe_load(path.read_text(encoding="utf-8"))["member_id"]
              for path in sorted((template_dir / "agents").glob("*.yaml"))}
    rooms = {room["id"] for room in (yaml.safe_load((template_dir / "rooms.yaml").read_text(encoding="utf-8")) or {})
             .get("rooms") or []}
    return agents, rooms


def foreign_keys(conn, table: str) -> list[tuple[str, list[str], list[str]]]:
    """(bảng con, cột con, cột cha) của mọi khóa ngoại trỏ vào `table`."""
    rows = conn.execute(text("""
        select c.conrelid::regclass::text,
               array(select a.attname from unnest(c.conkey) with ordinality k(n, i)
                     join pg_attribute a on a.attrelid = c.conrelid and a.attnum = k.n order by k.i),
               array(select a.attname from unnest(c.confkey) with ordinality k(n, i)
                     join pg_attribute a on a.attrelid = c.confrelid and a.attnum = k.n order by k.i)
        from pg_constraint c where c.contype = 'f' and c.confrelid = cast(:t as regclass)"""), {"t": table})
    return [(child, list(cols), list(refs)) for child, cols, refs in rows]


def purge(conn, table: str, where: str, params: dict, counts: dict[str, int], *, apply: bool, depth: int = 0) -> None:
    """Xóa (hoặc đếm) dòng `table` thỏa `where`, sau khi xử lý mọi dòng con trỏ vào chúng."""
    if depth > MAX_DEPTH:
        raise SystemExit(f"khóa ngoại lồng quá sâu ở {table}; dừng, không xóa gì")
    for child, cols, refs in foreign_keys(conn, table):
        if child == table:  # tự tham chiếu (run cha/con): cùng tập, xóa trong một câu lệnh
            continue
        child_where = f"({', '.join(cols)}) in (select {', '.join(refs)} from {table} where {where})"
        purge(conn, child, child_where, params, counts, apply=apply, depth=depth + 1)
    if apply:
        removed = conn.execute(text(f"delete from {table} where {where}"), params).rowcount
    else:
        removed = conn.execute(text(f"select count(*) from {table} where {where}"), params).scalar()
    if removed:
        counts[table] = counts.get(table, 0) + removed


@system_entry("cli: dọn org demo onboarding")
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--org", default="org-green-sm")
    parser.add_argument("--template", default="templates/green_sm_fleet")
    parser.add_argument("--agents", default="", help="member_id agent của lần tập, cách nhau dấu phẩy")
    parser.add_argument("--rooms", default="", help="room id phòng của lần tập, cách nhau dấu phẩy")
    parser.add_argument("--pa-agent", default="gsm-admin-assistant")
    parser.add_argument("--pa-conversations", action="store_true", help="xóa cả hội thoại onboard với trợ lý quản trị")
    parser.add_argument("--yes", action="store_true", help="xóa thật (mặc định chỉ đếm)")
    parser.add_argument("--bypass-append-only", action="store_true",
                        help="tắt trigger (append-only, khóa ngoại) trong transaction này; chỉ DB local, đã backup")
    args = parser.parse_args()

    if os.environ.get("CAI_ENV") not in {"local", "test", "demo"}:
        raise SystemExit("chỉ chạy khi CAI_ENV là local/test/demo")
    keep_agents, keep_rooms = template_ids(REPO / args.template)
    engine = create_admin_engine_from_env()
    with engine.connect() as conn:
        transaction = conn.begin()
        if args.yes and args.bypass_append_only:
            conn.execute(text("set local session_replication_role = replica"))
        outside = [row[0] for row in conn.execute(text(
            "select principal_id from principals where org_id = :org and kind = 'agent' and principal_id <> all(:keep)"),
            {"org": args.org, "keep": sorted(keep_agents)})]
        stray_rooms = [row[0] for row in conn.execute(text(
            "select distinct room_id from conversations where org_id = :org and room_id is not null and room_id <> all(:keep)"),
            {"org": args.org, "keep": sorted(keep_rooms)})]
        print(f"agent ngoài Template: {outside or '—'} · phòng ngoài Template: {stray_rooms or '—'}")
        agents = [item for item in args.agents.split(",") if item.strip()]
        rooms = [item for item in args.rooms.split(",") if item.strip()]
        still = sorted((set(agents) & keep_agents) | (set(rooms) & keep_rooms))
        if still:
            raise SystemExit(f"{still} vẫn có trong Template file; seed lại Template trước hoặc bỏ khỏi danh sách")
        unknown = sorted(set(agents) - set(outside))
        if unknown:  # vd lần tạo agent bị lỗi giữa chừng: không còn principal nhưng còn dòng ở bảng khác
            print(f"không có principal của {unknown}; vẫn dọn các bảng khác theo id")
        conversations = [row[0] for row in conn.execute(text("""
            select conversation_id from conversations where org_id = :org and (
              target_agent_id = any(:agents) or room_id = any(:rooms)
              or (:pa and target_agent_id = :pa_agent and exists (
                select 1 from messages m where m.conversation_id = conversations.conversation_id
                and m.text like '%Yêu cầu onboard%')))"""),
            {"org": args.org, "agents": agents, "rooms": rooms, "pa": args.pa_conversations,
             "pa_agent": args.pa_agent})]
        print(f"sẽ xóa agent: {agents or '—'} · phòng: {rooms or '—'}")
        print(f"hội thoại sẽ xóa: {len(conversations)}")
        params = {"org": args.org, "agents": agents, "conversations": conversations}
        counts: dict[str, int] = {}
        purge(conn, "conversations", "org_id = :org and conversation_id = any(:conversations)", params, counts,
              apply=args.yes)
        purge(conn, "runs", "org_id = :org and agent_id = any(:agents)", params, counts, apply=args.yes)
        purge(conn, "principals", "org_id = :org and principal_id = any(:agents)", params, counts, apply=args.yes)
        # Bảng giữ id agent không qua khóa ngoại (vd agent_config_revisions: revision 0 của agent cũ chặn tạo lại cùng id).
        for table, column in conn.execute(text("""
                select c.table_name, c.column_name from information_schema.columns c
                join information_schema.columns o on o.table_schema = c.table_schema and o.table_name = c.table_name
                  and o.column_name = 'org_id'
                where c.table_schema = 'public' and c.column_name in ('agent_id', 'target_agent_id', 'via_agent_id')
                order by 1, 2""")).all():
            purge(conn, table, f"org_id = :org and {column} = any(:agents)", params, counts, apply=args.yes)
        for table, count in sorted(counts.items()):
            print(f"  {table}: {count}")
        if args.yes:
            transaction.commit()
        else:
            transaction.rollback()
            print("dry run — thêm --yes để xóa")


if __name__ == "__main__":
    sys.exit(main())
