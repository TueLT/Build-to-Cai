"""Xóa nội dung hội thoại / phòng để kiểm thử lại từ đầu (chỉ `CAI_ENV=local|test`).

Xóa mọi thứ gắn với hội thoại được chọn: tin nhắn, request, run (kể cả run con), việc giao, đề xuất/duyệt/effect, task,
file của run, tóm tắt hội thoại, usage… Cách làm: từ các dòng `conversations` được chọn, đi theo foreign key của schema
xuống mọi dòng con (cháu…, kể cả run con trỏ run cha) tới khi không còn dòng mới, rồi xóa từ bảng lá lên trong một
transaction — bảng mới thêm sau này tự được tính, không cần sửa script.

Hai chỗ không đi được theo foreign key xuống (issue #110), gom riêng:
- Task: run trỏ tới task (`runs.task_id`), task không trỏ về hội thoại; việc giao cho người / task của effect chỉ ghi
  `source_run_id` (không có foreign key). Gom task của run bị xóa, trừ task còn run ngoài phạm vi dùng tới.
- `notifications` (không có foreign key): xóa thông báo trỏ tới task/run/đề xuất/hội thoại bị xóa (`target_ref`).
Với `--org` (không kèm `--rooms-only`), dọn luôn task và thông báo mồ côi do lần xóa trước (bản cũ của script) để lại.

Sau khi xóa dòng (Spec 064): xóa blob nội dung file (`run_files`, `conversation_files` đã xóa) không còn dòng nào khác của
org trỏ tới, và dọn sandbox mồ côi — thư mục run files area + container `cai-sbx-*` của cây run không còn trong DB (cả
mồ côi do lần xóa trước để lại; chỉ container mount trong gốc run files area hiện hành của máy này).

Giữ lại:
- Dòng `conversations` (phòng vẫn mở được, hội thoại riêng vẫn ở thanh bên) — trừ khi `--drop-conversations` (chỉ xóa
  hội thoại riêng không thuộc routine; phòng luôn được giữ vì gắn với Template).
- `routines` / `routine_occurrences` (lịch chạy của Template); memory của agent (`memory_file_revisions.run_id` → NULL);
  `audit_events` (nhật ký append-only, không có foreign key).

Mặc định chỉ in số dòng sẽ xóa (dry run); thêm `--yes` để xóa thật. Từ chối khi còn run đang chạy/chờ trong phạm vi chọn
(queued/running — dừng worker hoặc chờ xong), trừ khi `--force`.

Chạy (từ root):
    npm run dev:clear-chats -- --org org-green-sm                     # dry run: mọi hội thoại + phòng của org
    npm run dev:clear-chats -- --org org-green-sm --yes
    npm run dev:clear-chats -- --conversation conv_room_… --yes       # một hội thoại/phòng (lặp lại được)
    npm run dev:clear-chats -- --org org-green-sm --rooms-only --yes  # chỉ phòng
"""

import argparse
import sys
from collections.abc import Iterable

from sqlalchemy import Connection, Table, and_, or_, select, text, tuple_, update

from persistence.blobs import BlobGarbageCollector
from persistence.db import create_admin_engine_from_env
from persistence.schema import metadata
from runtime_config import ConfigurationError, deployment_environment
from persistence.tenancy import system_entry

ALLOWED_ENVIRONMENTS = ("local", "test")
# Lịch chạy của Template: không đi xuống qua foreign key (routine giữ hội thoại riêng của nó).
KEEP_TABLES = frozenset({"routines", "routine_occurrences"})
# Foreign key tới run chỉ là "nguồn gốc": giữ dòng, bỏ liên kết (memory của agent không mất khi xóa hội thoại).
NULLIFY = {"memory_file_revisions": ("run_id",)}
# Run worker đang cầm (đang chạy/sắp chạy); run chờ người/chờ con không bị worker đụng nên xóa được.
ACTIVE_RUN_STATUSES = ("queued", "running")
CHUNK = 500

Rows = dict[tuple, dict]


def _chunks(values: list, size: int = CHUNK) -> Iterable[list]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _in(columns: list, values: list):
    return columns[0].in_([v[0] for v in values]) if len(columns) == 1 else tuple_(*columns).in_(values)


def _pk(table: Table, row) -> tuple:
    return tuple(row[c.name] for c in table.primary_key.columns)


def collect(conn: Connection, conversation_filter) -> dict[str, Rows]:
    """Dòng sẽ xử lý của mỗi bảng (khóa chính → dòng), đi theo foreign key tới điểm bất động."""
    conversations = metadata.tables["conversations"]
    selected: dict[str, Rows] = {"conversations": {
        _pk(conversations, r): dict(r) for r in conn.execute(select(conversations).where(conversation_filter)).mappings()}}
    _close(conn, selected)
    return selected


def _close(conn: Connection, selected: dict[str, Rows]) -> None:
    """Thêm vào `selected` mọi dòng con (theo foreign key) của các dòng đã chọn, tới điểm bất động."""
    changed = True
    while changed:
        changed = False
        for table in metadata.sorted_tables:
            if table.name in KEEP_TABLES:
                continue
            for fk in table.foreign_key_constraints:
                parent = fk.referred_table.name
                if parent not in selected or not selected[parent]:
                    continue
                child_cols = [e.parent for e in fk.elements]
                parent_cols = [e.column.name for e in fk.elements]
                values = list({tuple(row[c] for c in parent_cols) for row in selected[parent].values()
                               if all(row[c] is not None for c in parent_cols)})
                rows = selected.setdefault(table.name, {})
                for part in _chunks(values):
                    for r in conn.execute(select(table).where(_in(child_cols, part))).mappings():
                        key = _pk(table, r)
                        if key not in rows:
                            rows[key] = dict(r)
                            changed = True


def _add_rows(conn: Connection, selected: dict[str, Rows], table: Table, condition) -> None:
    rows = selected.setdefault(table.name, {})
    for r in conn.execute(select(table).where(condition)).mappings():
        rows.setdefault(_pk(table, r), dict(r))


def _ids(selected: dict[str, Rows], table: str, column: str) -> set[str]:
    return {row[column] for row in selected.get(table, {}).values() if row.get(column)}


def collect_tasks(conn: Connection, selected: dict[str, Rows], *, sweep_org: str | None) -> None:
    """Task của run bị xóa (không tới được theo foreign key) và, nếu `sweep_org`, task mồ côi của org."""
    tasks, runs = metadata.tables["tasks"], metadata.tables["runs"]
    run_ids = _ids(selected, "runs", "run_id")
    task_ids = _ids(selected, "runs", "task_id")
    for part in _chunks(sorted(run_ids)):
        task_ids |= set(conn.execute(select(tasks.c.task_id).where(tasks.c.source_run_id.in_(part))).scalars())
    if sweep_org:
        # Mồ côi: không run nào trỏ tới, run tạo ra nó (nếu có) không còn, không gắn hội thoại.
        task_ids |= set(conn.execute(select(tasks.c.task_id).where(
            tasks.c.org_id == sweep_org, tasks.c.conversation_id.is_(None),
            ~select(runs.c.run_id).where(runs.c.task_id == tasks.c.task_id).exists(),
            ~select(runs.c.run_id).where(runs.c.run_id == tasks.c.source_run_id).exists(),
        )).scalars())
    # Task còn run ngoài phạm vi xóa dùng tới thì giữ (xóa sẽ kéo theo run của hội thoại khác).
    for part in _chunks(sorted(task_ids)):
        for run_id, task_id in conn.execute(select(runs.c.run_id, runs.c.task_id).where(runs.c.task_id.in_(part))):
            if run_id not in run_ids:
                task_ids.discard(task_id)
    for part in _chunks(sorted(task_ids)):
        _add_rows(conn, selected, tasks, tasks.c.task_id.in_(part))
    _close(conn, selected)


def collect_notifications(conn: Connection, selected: dict[str, Rows], *, sweep_org: str | None) -> None:
    """Thông báo trỏ tới task/run/đề xuất/hội thoại bị xóa; nếu `sweep_org`, cả thông báo trỏ tới task/run không còn."""
    notifications, tasks, runs = (metadata.tables[n] for n in ("notifications", "tasks", "runs"))
    targets = (_ids(selected, "tasks", "task_id") | _ids(selected, "runs", "run_id")
               | _ids(selected, "proposals", "proposal_id") | _ids(selected, "conversations", "conversation_id"))
    for part in _chunks(sorted(targets)):
        _add_rows(conn, selected, notifications, notifications.c.target_ref.in_(part))
    if sweep_org:
        _add_rows(conn, selected, notifications, and_(
            notifications.c.org_id == sweep_org,
            or_(and_(notifications.c.target_ref.like("task\\_%"),
                     ~select(tasks.c.task_id).where(tasks.c.task_id == notifications.c.target_ref).exists()),
                and_(notifications.c.target_ref.like("run\\_%"),
                     ~select(runs.c.run_id).where(runs.c.run_id == notifications.c.target_ref).exists()))))


def _immutability_triggers(conn: Connection, table: str) -> list[str]:
    """Trigger do migration tạo (không phải trigger nội bộ của foreign key) chặn DELETE trên bảng."""
    return list(conn.execute(text(
        "SELECT t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE c.relname = :table AND NOT t.tgisinternal AND (t.tgtype & 8) <> 0"), {"table": table}).scalars())


def file_digests(selected: dict[str, Rows]) -> dict[str, set[str]]:
    """org → digest blob của các dòng file sẽ xóa (`run_files.digest`, `conversation_files.sha256`)."""
    out: dict[str, set[str]] = {}
    for table, column in (("run_files", "digest"), ("conversation_files", "sha256")):
        for row in selected.get(table, {}).values():
            if row.get(column):
                out.setdefault(row["org_id"], set()).add(row[column])
    return out


def clean_storage(engine, digests: dict[str, set[str]]) -> tuple[int, int]:
    """Spec 064: (số blob đã xóa, số cây sandbox mồ côi đã dọn) sau khi dòng đã xóa và commit."""
    collector = BlobGarbageCollector(engine)
    blobs = sum(collector.collect(org_id, items) for org_id, items in sorted(digests.items()))
    try:
        from harness.runtime.sandbox.config import sandbox_settings
        from harness.runtime.sandbox.docker_backend import DockerExecBackend
        from persistence.sandbox import SandboxCleaner

        config = sandbox_settings()
        backend = DockerExecBackend(image=config.image, workspace_root=config.workspace_dir, cpu=config.cpu,
                                    memory_mb=config.memory_mb, exec_timeout_seconds=config.exec_timeout_seconds,
                                    max_output_chars=config.max_output_chars)
        trees = SandboxCleaner(engine, backend, retention_hours=0).sweep_orphans()
    except ConfigurationError as error:
        print(f"  Bỏ qua dọn sandbox: {error}", file=sys.stderr)
        trees = 0
    return blobs, trees


@system_entry("cli: xóa hội thoại theo bộ lọc của người vận hành")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Xóa nội dung hội thoại/phòng để kiểm thử (chỉ local/test).")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--org", help="mọi hội thoại + phòng của org")
    scope.add_argument("--conversation", action="append", help="conversation_id (lặp lại được)")
    parser.add_argument("--rooms-only", action="store_true", help="chỉ phòng (kind = room)")
    parser.add_argument("--drop-conversations", action="store_true",
                        help="xóa luôn dòng hội thoại riêng (phòng và hội thoại của routine luôn được giữ)")
    parser.add_argument("--yes", action="store_true", help="xóa thật (mặc định chỉ in số dòng)")
    parser.add_argument("--force", action="store_true", help="xóa cả khi còn run đang chạy/chờ")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # console Windows (cp1252) không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    environment = deployment_environment()
    if environment not in ALLOWED_ENVIRONMENTS:
        print(f"Từ chối: CAI_ENV={environment!r}; script chỉ chạy ở {', '.join(ALLOWED_ENVIRONMENTS)}.", file=sys.stderr)
        return 2

    conversations = metadata.tables["conversations"]
    condition = (conversations.c.org_id == args.org) if args.org else conversations.c.conversation_id.in_(args.conversation)
    if args.rooms_only:
        condition = and_(condition, conversations.c.kind == "room")

    engine = create_admin_engine_from_env()
    with engine.begin() as conn:
        selected = collect(conn, condition)
        sweep_org = args.org if args.org and not args.rooms_only else None
        collect_tasks(conn, selected, sweep_org=sweep_org)
        collect_notifications(conn, selected, sweep_org=sweep_org)
        picked = selected["conversations"]
        if not picked:
            print("Không có hội thoại nào khớp.")
            return 1
        active = sorted(row["run_id"] for row in selected.get("runs", {}).values()
                        if row.get("status") in ACTIVE_RUN_STATUSES)
        if active and not args.force:
            print(f"Còn {len(active)} run đang chạy/chờ ({', '.join(active[:3])}…). Dừng worker hoặc chờ xong, hoặc thêm "
                  "--force.", file=sys.stderr)
            return 3
        rooms = sum(1 for row in picked.values() if row.get("kind") == "room")
        print(f"{len(picked)} hội thoại ({rooms} phòng). {'XÓA' if args.yes else 'Dry run — thêm --yes để xóa'}:")
        routine_conversations = {r for (r,) in conn.execute(select(metadata.tables["routines"].c.conversation_id))
                                 if r is not None}
        for table in reversed(metadata.sorted_tables):  # con trước cha
            rows = selected.get(table.name)
            if not rows:
                continue
            keys = list(rows)
            if table.name == "conversations":
                if not args.drop_conversations:
                    continue
                keys = [k for k, row in rows.items()
                        if row.get("kind") != "room" and row["conversation_id"] not in routine_conversations]
                if not keys:
                    continue
            pk_cols = list(table.primary_key.columns)
            if table.name in NULLIFY:
                print(f"  {table.name}: {len(keys)} dòng — bỏ liên kết ({', '.join(NULLIFY[table.name])} → NULL)")
                if args.yes:
                    for part in _chunks(keys):
                        conn.execute(update(table).where(_in(pk_cols, part))
                                     .values({col: None for col in NULLIFY[table.name]}))
                continue
            guards = _immutability_triggers(conn, table.name)
            print(f"  {table.name}: {len(keys)} dòng" + (" (bảng append-only: tạm tắt trigger chặn xóa)" if guards else ""))
            if args.yes:
                # Bảng append-only (decisions, run_config_snapshots…) có trigger chặn UPDATE/DELETE. Tắt đúng trigger đó
                # trong transaction này rồi bật lại; DDL của PostgreSQL theo transaction nên lỗi giữa chừng cũng hoàn tác.
                for name in guards:
                    conn.execute(text(f'ALTER TABLE "{table.name}" DISABLE TRIGGER "{name}"'))
                # Một câu lệnh mỗi bảng: bảng tự tham chiếu (run con → run cha) xóa cả hai trong cùng câu lệnh.
                conn.execute(table.delete().where(_in(pk_cols, keys)))
                for name in guards:
                    conn.execute(text(f'ALTER TABLE "{table.name}" ENABLE TRIGGER "{name}"'))
        digests = file_digests(selected)
        print(f"  kho file: tối đa {sum(len(items) for items in digests.values())} blob (blob còn dòng khác trỏ tới thì "
              "giữ) + thư mục/container sandbox của cây run không còn trong DB")
        if not args.yes:
            conn.rollback()
    if args.yes:
        blobs, trees = clean_storage(engine, digests)
        print(f"  đã xóa {blobs} blob, dọn {trees} cây sandbox mồ côi")
        print("Xong. Tải lại trang web (F5).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
