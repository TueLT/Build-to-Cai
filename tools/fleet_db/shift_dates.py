"""Dời ngày của DB mock đội xe để ngày tình huống MVP (bộ sinh: 29/09/2026) rơi vào một ngày khác, mặc định hôm nay:
`npm run fleet:db:shift-to-today -- [--to YYYY-MM-DD] [--dry-run] [--yes] [--lock-timeout GIÂY]`.

- Dời đúng N ngày nguyên (N = ngày đích − ngày tình huống hiện tại, ghi ở `sim.dataset_shift`; chưa có bảng = chưa dời,
  ngày tình huống = `END` của bộ sinh). N = 0 → không đổi gì trong DB. `--to 2026-09-29` trả về đúng dữ liệu gốc.
- Một transaction: mọi cột `date`/`timestamp`/`timestamptz` của bảng thường trong `raw`, `derived`, `planning` (tìm từ
  pg_catalog, không liệt kê tay) và cột tình huống của `sim` (`clock_control.data_end`, `frozen_at`, `anchor_sim`;
  `dataset_info.first_day`, `last_day`) cộng N ngày theo giờ Việt Nam. Giữ nguyên: `clock_control.anchor_wall` (giờ thật
  lúc bắt đầu tua nhanh), `clock_control.updated_at`, `dataset_info.loaded_at` (sổ sách, không phải dữ liệu tình huống),
  `dataset_info.sqlite_verify` (kết quả kiểm tra SQLite gốc của team AI, có ngày gốc) và `dataset_info.digest` (digest
  lúc nạp; verify dời ngược dữ liệu trước khi so). Chế độ đồng hồ giữ nguyên; đồng hồ frozen/accelerated vẫn ở cùng
  khoảnh khắc của tình huống.
- Bảng dữ liệu: khóa chính và index có cột thời gian (dời cả bảng trong một UPDATE sẽ đụng khóa của dòng chưa dời) nên
  mỗi bảng: bỏ mọi index/ràng buộc có index → UPDATE → dựng lại đúng định nghĩa cũ (`pg_get_constraintdef`,
  `pg_get_indexdef`). Việc đó cần khóa ACCESS EXCLUSIVE: lời gọi tool fleet-db trong lúc dời phải chờ. Không lấy được khóa
  trong `--lock-timeout` giây (mặc định 10) → hủy cả transaction, in các phiên đang giữ khóa; không ngắt kết nối của ai.
  Sau commit: `VACUUM (ANALYZE)` từng bảng đã dời (thống kê ngày mới cho planner, dọn dòng cũ).
- Ghi bản dời của CSV danh mục ổn định (`CAI_FLEET_DB_REFERENCE_DIR` → `CAI_FLEET_DB_REFERENCE_SHIFTED_DIR`, mặc định
  `.local/fleet_db/reference-shifted/`): mọi ô dạng `YYYY-MM-DD` hoặc `YYYY-MM-DD HH:MM:SS` cộng tổng số ngày đã dời
  so với bộ sinh; `thu` của `raw__calendar` tính lại theo ngày mới (1 = thứ Hai … 7 = Chủ nhật, như bộ sinh); `loai_ngay`
  giữ giá trị sinh ra. In các file cần tải đè lên Google Sheet cùng tên trên Drive.

Kết nối bằng `CAI_FLEET_DB_ADMIN_URL` (chủ database) tới `CAI_FLEET_DB_NAME`, như `load_postgres.py`; đọc biến từ shell.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402

from load_postgres import (  # noqa: E402 — module cùng thư mục
    DATA_SCHEMAS, REPO_ROOT, FleetDbError, _resolve, admin_url, clock_line, confirm, connect, database_exists, db_name,
    load_generator, reference_path, with_database,
)

VN = timezone(timedelta(hours=7))
SHIFTED_ENV = "CAI_FLEET_DB_REFERENCE_SHIFTED_DIR"
DEFAULT_SHIFTED = REPO_ROOT / ".local" / "fleet_db" / "reference-shifted"
SHIFT_TABLE = ("sim", "dataset_shift")
TIME_TYPES = ("date", "timestamp without time zone", "timestamp with time zone")
# Cột thời gian của `sim` không phải dữ liệu tình huống: giữ nguyên (lý do in ở --dry-run).
SIM_SKIP = {
    "sim.clock_control.anchor_wall": "giờ thật lúc bắt đầu tua nhanh",
    "sim.clock_control.updated_at": "sổ sách (lần sửa đồng hồ)",
    "sim.dataset_info.loaded_at": "sổ sách (lúc nạp)",
}
DATE_CELL = re.compile(r"^(\d{4}-\d{2}-\d{2})( \d{2}:\d{2}:\d{2})?$")


def shifted_reference_path() -> Path:
    raw = os.environ.get(SHIFTED_ENV, "").strip()
    return _resolve(raw) if raw else DEFAULT_SHIFTED


def origin_day() -> date:
    """Ngày tình huống MVP của bộ sinh (`END`, 29/09/2026): ngày tình huống khi dữ liệu chưa dời."""
    return load_generator().END


def today_vn() -> date:
    return datetime.now(VN).date()


# ---------------------------------------------------------------------------------------------------------------------
# Trạng thái dời và kế hoạch
# ---------------------------------------------------------------------------------------------------------------------
def shift_state(conn: psycopg.Connection, origin: date) -> tuple[date, int]:
    """(ngày tình huống hiện tại, số ngày đã dời so với bộ sinh); chưa có `sim.dataset_shift` → (origin, 0)."""
    if conn.execute("SELECT to_regclass('sim.dataset_shift')").fetchone()[0] is None:
        return origin, 0
    row = conn.execute("SELECT scenario_day, shifted_days FROM sim.dataset_shift WHERE id").fetchone()
    return (row[0], row[1]) if row else (origin, 0)


def time_columns(conn: psycopg.Connection) -> dict[str, list[tuple[str, str]]]:
    """`schema.bang` → [(cột, kiểu)] mọi cột thời gian của bảng thường (không tính partition con: UPDATE qua bảng cha)
    trong schema dữ liệu và `sim` (trừ `sim.dataset_shift`)."""
    rows = conn.execute(
        "SELECT n.nspname || '.' || c.relname, a.attname, format_type(a.atttypid, NULL) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = ANY(%s) AND c.relkind IN ('r', 'p') AND NOT c.relispartition AND a.attnum > 0 "
        "AND NOT a.attisdropped AND format_type(a.atttypid, NULL) = ANY(%s) "
        "AND (n.nspname, c.relname) <> (%s, %s) ORDER BY 1, a.attnum",
        ([*DATA_SCHEMAS, "sim"], list(TIME_TYPES), *SHIFT_TABLE)).fetchall()
    found: dict[str, list[tuple[str, str]]] = {}
    for table, column, data_type in rows:
        found.setdefault(table, []).append((column, data_type))
    return found


def plan(conn: psycopg.Connection) -> tuple[dict[str, list[tuple[str, str]]], list[str]]:
    """(bảng → cột sẽ dời, cột giữ nguyên kèm lý do). Bảng có trigger của người dùng → từ chối (dời có thể kéo theo
    tác dụng phụ)."""
    shifted: dict[str, list[tuple[str, str]]] = {}
    skipped = []
    for table, columns in time_columns(conn).items():
        for column, data_type in columns:
            reason = SIM_SKIP.get(f"{table}.{column}")
            if reason:
                skipped.append(f"{table}.{column} ({reason})")
            else:
                shifted.setdefault(table, []).append((column, data_type))
    triggers = conn.execute(
        "SELECT t.tgrelid::regclass::text, t.tgname FROM pg_trigger t WHERE NOT t.tgisinternal "
        "AND t.tgrelid::regclass::text = ANY(%s)", (list(shifted),)).fetchall()
    if triggers:
        raise FleetDbError("bảng có trigger, không dời tự động: " + ", ".join(f"{t} ({n})" for t, n in triggers))
    return shifted, skipped


def _identifier(table: str) -> sql.Identifier:
    return sql.Identifier(*table.split(".", 1))


def _shift_expr(column: str, data_type: str, days: int) -> sql.Composable:
    if data_type == "date":
        return sql.SQL("{} + {}").format(sql.Identifier(column), sql.Literal(days))
    return sql.SQL("{} + make_interval(days => {})").format(sql.Identifier(column), sql.Literal(days))


def table_indexes(conn: psycopg.Connection, table: str) -> list[tuple[str, str, str]]:
    """(loại, tên, định nghĩa) của mọi index của bảng: index của ràng buộc (PK/unique/exclusion) dựng lại bằng
    `ADD CONSTRAINT`, index khác bằng `pg_get_indexdef`. Có khóa ngoại trỏ vào ràng buộc → lỗi (không bỏ được)."""
    rows = conn.execute(
        "SELECT con.conname, pg_get_constraintdef(con.oid), i.relname, pg_get_indexdef(i.oid), "
        "EXISTS (SELECT 1 FROM pg_constraint f WHERE f.contype = 'f' AND f.conindid = i.oid) "
        "FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid "
        "LEFT JOIN pg_constraint con ON con.conindid = i.oid AND con.conrelid = x.indrelid AND con.contype IN ('p','u','x') "
        "WHERE x.indrelid = %s::regclass ORDER BY con.conname NULLS LAST, i.relname", (table,)).fetchall()
    out = []
    for conname, condef, indexname, indexdef, referenced in rows:
        if referenced:
            raise FleetDbError(f"khóa ngoại trỏ vào {table} ({conname or indexname}): không dời tự động")
        out.append(("constraint", conname, condef) if conname else ("index", indexname, indexdef))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Dời DB
# ---------------------------------------------------------------------------------------------------------------------
def ensure_shift_table(conn: psycopg.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS sim.dataset_shift ("
        " id boolean PRIMARY KEY DEFAULT true CHECK (id),"
        " scenario_day date NOT NULL,"
        " shifted_days integer NOT NULL,"
        " shifted_at timestamptz NOT NULL DEFAULT now())")
    conn.execute("COMMENT ON TABLE sim.dataset_shift IS 'Ngày tình huống MVP hiện tại của dữ liệu và số ngày đã dời so "
                 "với bộ sinh (npm run fleet:db:shift-to-today). Không có dòng = chưa dời.'")


def blockers(conn: psycopg.Connection, tables: list[str]) -> list[str]:
    """Phiên khác đang giữ khóa trên các bảng sẽ dời (để báo, không ngắt)."""
    rows = conn.execute(
        "SELECT DISTINCT a.pid, a.usename, a.application_name, a.state, "
        "date_trunc('second', now() - a.xact_start) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
        "WHERE l.granted AND l.relation = ANY(SELECT to_regclass(t) FROM unnest(%s::text[]) t) "
        "AND a.pid <> pg_backend_pid() ORDER BY a.pid", (tables,)).fetchall()
    return [f"pid {pid} user {user} app {app or '-'} {state} (transaction mở {age})" for pid, user, app, state, age in rows]


def shift_database(url: str, days: int, target: date, total: int, lock_timeout_s: float,
                   progress=print) -> dict[str, Any]:
    """Dời N ngày trong một transaction; trả thời lượng từng bảng. Không lấy được khóa → FleetDbError kèm phiên giữ khóa."""
    timings: dict[str, float] = {}
    with connect(url) as conn:
        shifted, _ = plan(conn)
        data_tables = [t for t in shifted if t.split(".", 1)[0] in DATA_SCHEMAS]
        conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")
        conn.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(sql.Literal(f"{int(lock_timeout_s * 1000)}ms")))
        try:
            started = time.perf_counter()
            if data_tables:
                conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(
                    sql.SQL(", ").join(_identifier(t) for t in data_tables)))
            timings["lock_s"] = round(time.perf_counter() - started, 2)
            ensure_shift_table(conn)
            for table, columns in shifted.items():
                started = time.perf_counter()
                bulk = table in data_tables
                indexes = table_indexes(conn, table) if bulk else []
                for kind, name, _ in indexes:
                    if kind == "constraint":
                        conn.execute(sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(
                            _identifier(table), sql.Identifier(name)))
                    else:
                        conn.execute(sql.SQL("DROP INDEX {}").format(
                            sql.Identifier(table.split(".", 1)[0], name)))
                conn.execute(sql.SQL("UPDATE {} SET {}").format(_identifier(table), sql.SQL(", ").join(
                    sql.SQL("{} = {}").format(sql.Identifier(column), _shift_expr(column, data_type, days))
                    for column, data_type in columns)))
                for kind, name, definition in indexes:
                    if kind == "constraint":
                        conn.execute(sql.SQL("ALTER TABLE {} ADD CONSTRAINT {} {}").format(
                            _identifier(table), sql.Identifier(name), sql.SQL(definition)))
                    else:
                        conn.execute(sql.SQL(definition))
                timings[table] = round(time.perf_counter() - started, 2)
            for schema, name in conn.execute("SELECT schemaname, matviewname FROM pg_matviews ORDER BY 1, 2").fetchall():
                conn.execute(sql.SQL("REFRESH MATERIALIZED VIEW {}").format(sql.Identifier(schema, name)))
            conn.execute(
                "INSERT INTO sim.dataset_shift (id, scenario_day, shifted_days, shifted_at) VALUES (true, %s, %s, now()) "
                "ON CONFLICT (id) DO UPDATE SET scenario_day = excluded.scenario_day, "
                "shifted_days = excluded.shifted_days, shifted_at = excluded.shifted_at", (target, total))
            started = time.perf_counter()
            conn.commit()
            timings["commit_s"] = round(time.perf_counter() - started, 2)
        except psycopg.errors.LockNotAvailable:
            conn.rollback()
            holding = blockers(conn, data_tables)
            raise FleetDbError(
                f"không lấy được khóa trong {lock_timeout_s:g} s: phiên khác đang dùng bảng của DB mock (lời gọi tool "
                "fleet-db đang chạy, psql/công cụ để transaction mở?). Không đổi gì. Chờ chúng xong rồi chạy lại, hoặc "
                "tăng --lock-timeout. Không tự ngắt kết nối của ai."
                + ("\n  - " + "\n  - ".join(holding) if holding else "")) from None
    started = time.perf_counter()
    with connect(url, autocommit=True) as conn:
        for table in data_tables:
            conn.execute(sql.SQL("VACUUM (ANALYZE) {}").format(_identifier(table)))
    timings["vacuum_analyze_s"] = round(time.perf_counter() - started, 2)
    return timings


# ---------------------------------------------------------------------------------------------------------------------
# CSV danh mục
# ---------------------------------------------------------------------------------------------------------------------
def shift_cell(value: str, days: int) -> str | None:
    """Ô dạng `YYYY-MM-DD[ HH:MM:SS]` dời `days` ngày (giữ phần giờ); ô khác → None."""
    match = DATE_CELL.match(value)
    if not match:
        return None
    try:
        day = date.fromisoformat(match.group(1))
    except ValueError:
        return None
    return (day + timedelta(days=days)).isoformat() + (match.group(2) or "")


def shift_csv(text: str, days: int) -> tuple[str, list[str]]:
    """Nội dung CSV (không BOM) dời `days` ngày; trả (nội dung mới, cột đã dời). `thu` cạnh `ngay` tính lại theo ngày mới
    (ISO: 1 = thứ Hai, như bộ sinh). Ghi lại đúng định dạng của bộ sinh (csv.writer, xuống dòng \\n)."""
    rows = list(csv.reader(io.StringIO(text, newline="")))
    if not rows:
        return text, []
    header, body = rows[0], rows[1:]
    weekday = header.index("thu") if "thu" in header and "ngay" in header else None
    day_col = header.index("ngay") if weekday is not None else None
    changed: set[str] = set()
    out = [header]
    for row in body:
        new = list(row)
        for index, value in enumerate(row):
            moved = shift_cell(value, days)
            if moved is not None:
                new[index] = moved
                changed.add(header[index])
        if weekday is not None and DATE_CELL.match(new[day_col]):
            new[weekday] = str(date.fromisoformat(new[day_col][:10]).isoweekday())
            changed.add("thu")
        out.append(new)
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\n").writerows(out)
    return buffer.getvalue(), [name for name in header if name in changed]


def write_shifted_reference(source: Path, target: Path, total: int, *, write: bool = True) -> list[tuple[str, list[str], bool]]:
    """Bản dời `total` ngày (so với bộ sinh) của mọi CSV trong `source` vào `target`. Trả (file, cột có ngày, nội dung
    khác bản gốc) cho file có cột ngày; `write=False` chỉ tính."""
    results = []
    if write:
        target.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob("*.csv")):
        raw = path.read_bytes()
        bom = raw.startswith(b"\xef\xbb\xbf")
        text = raw.decode("utf-8-sig")
        shifted, columns = shift_csv(text, total)
        content = (("﻿" if bom else "") + shifted).encode("utf-8")
        if write:
            (target / path.name).write_bytes(content)
        if columns:
            results.append((path.name, columns, content != raw))
    return results


# ---------------------------------------------------------------------------------------------------------------------
# Lệnh
# ---------------------------------------------------------------------------------------------------------------------
def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"ngày phải dạng YYYY-MM-DD, nhận {value!r}") from None


def scenario_lines(conn: psycopg.Connection, origin: date) -> list[str]:
    scenario, total = shift_state(conn, origin)
    return [f"ngày tình huống {scenario:%d/%m/%Y} (dời {total:+d} ngày so với bộ sinh {origin:%d/%m/%Y})",
            clock_line(conn)]


def run(args: argparse.Namespace) -> int:
    name = db_name()
    base = admin_url()
    with connect(base, autocommit=True) as admin:
        if not database_exists(admin, name):
            raise FleetDbError(f"chưa có database {name}: chạy `npm run fleet:db:setup`")
    url = with_database(base, name)
    origin = origin_day()
    target = args.to or today_vn()
    with connect(url, autocommit=True) as conn:
        current, total_before = shift_state(conn, origin)
        days = (target - current).days
        total = total_before + days
        if (target - origin).days != total:
            raise FleetDbError(f"sim.dataset_shift lệch: ngày tình huống {current} nhưng đã dời {total_before} ngày "
                               f"so với {origin}")
        shifted, skipped = plan(conn)
        sizes = dict(conn.execute(
            "SELECT n.nspname || '.' || c.relname, c.reltuples::bigint FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname || '.' || c.relname = ANY(%s)",
            (list(shifted),)).fetchall())
    print(f"[fleet-shift] database {name}: ngày tình huống {current:%d/%m/%Y} → {target:%d/%m/%Y} "
          f"(N = {days:+d} ngày; tổng so với bộ sinh {total:+d})")
    if args.dry_run or days:
        for table, columns in shifted.items():
            rows = sizes.get(table, 0)
            print(f"[fleet-shift]   {table}{f' (~{rows} dòng)' if rows > 0 else ''}: "
                  f"{', '.join(c for c, _ in columns)}")
        for line in skipped:
            print(f"[fleet-shift]   giữ nguyên {line}")
    source, target_dir = reference_path(), shifted_reference_path()
    if args.dry_run:
        if source.is_dir():
            files = write_shifted_reference(source, target_dir, total, write=False)
            print(f"[fleet-shift] sẽ ghi CSV dời {total:+d} ngày vào {target_dir}: "
                  + ", ".join(f"{f} ({', '.join(c)})" for f, c, _ in files))
        print("[fleet-shift] --dry-run: không đổi gì")
        return 0
    if days == 0:
        print("[fleet-shift] dữ liệu đã ở ngày đích: không đổi DB")
    else:
        confirm(f"Dời mọi ngày của database {name} {days:+d} ngày (ngày tình huống {target:%d/%m/%Y}). Lời gọi tool "
                "fleet-db trong lúc dời phải chờ.", name, args.yes)
        started = time.perf_counter()
        timings = shift_database(url, days, target, total, args.lock_timeout)
        print(f"[fleet-shift] đã dời {days:+d} ngày trong {time.perf_counter() - started:.1f} s "
              f"({', '.join(f'{k} {v}' for k, v in timings.items())})")
    with connect(url, autocommit=True) as conn:
        for line in scenario_lines(conn, origin):
            print(f"[fleet-shift] {line}")
    if not source.is_dir():
        print(f"[fleet-shift] không có {source}: bỏ qua CSV danh mục (chạy setup bộ đủ để có CSV)")
        return 0
    files = write_shifted_reference(source, target_dir, total)
    print(f"[fleet-shift] đã ghi bản dời {total:+d} ngày của CSV danh mục vào {target_dir}")
    print("[fleet-shift] tải đè các file sau lên Google Sheet cùng tên trên Drive của org (File › Nhập › Thay thế trang "
          "tính); Doc quy định trên Drive vẫn ghi ví dụ ngày 29/09, không dời:")
    for file, columns, _ in files:
        print(f"[fleet-shift]   {target_dir / file} (cột ngày: {', '.join(columns)})")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Dời ngày DB mock đội xe để ngày tình huống MVP = ngày đích")
    parser.add_argument("--to", type=_day, help="ngày tình huống đích YYYY-MM-DD (mặc định hôm nay, giờ VN); "
                                                "2026-09-29 = dữ liệu gốc")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in kế hoạch, không đổi gì")
    parser.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    parser.add_argument("--lock-timeout", type=float, default=10.0, metavar="GIÂY",
                        help="chờ khóa bảng tối đa (mặc định 10 s); quá → hủy, không đổi gì")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except FleetDbError as error:
        print(f"[fleet-shift] LỖI: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
