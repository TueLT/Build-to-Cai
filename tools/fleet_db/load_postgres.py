"""Dựng DB mock đội xe `fleet_mock` trên PostgreSQL local (Spec 028 §1, Spec 035: bộ sinh của team AI).

Lệnh (chạy từ root repo qua npm):

- `npm run fleet:db:setup`  — sinh SQLite bằng bộ sinh của team AI (`generate_fleet_sqlite.py`, seed cố định, không sửa;
  lịch sử END−395…END và 92 ngày tương lai END+1…END+92 nằm sẵn trong bảng) vào `.local/fleet_db/` cùng 13 CSV danh mục
  ổn định (`.local/fleet_db/reference/`, bản dùng là Google Sheet trên Drive, không nạp vào DB), chạy kiểm tra SQLite của
  team AI (`verify_fleet_sqlite.py`) — hỏng thì dừng, không đụng database. Sau đó tạo database, chạy
  `schema/001_schema.sql` (bảng động) + `010_platform_clock.sql` (đồng hồ) + `011_platform_access.sql` (view nhả dữ liệu,
  role, quyền), nạp SQLite vào PostgreSQL **theo tên cột**, tạo user đăng nhập local cho từng role và ghi
  `.local/fleet_db/credentials.env` (gitignored). Database đã có → hỏi xác nhận rồi làm lại từ đầu (`--yes` để bỏ hỏi).
  Schema SQLite và PostgreSQL lệch nhau (thiếu bảng/cột) → dừng, liệt kê mọi chỗ lệch. SQLite giữ lại cho verify
  (`--drop-sqlite` để xóa sau khi nạp).
- `npm run fleet:db:verify` — kiểm tra SQLite của team AI (khi file SQLite còn; không còn thì đọc kết quả đã ghi lúc setup),
  `schema/002_smoke_test.sql` (trong transaction, ROLLBACK), đếm dòng + digest dữ liệu (so với `expected_dataset.json`
  khi là bộ đủ), thử quyền bằng user đăng nhập của từng role, in trạng thái đồng hồ.
- `npm run fleet:db:reset`  — xóa database + user đăng nhập local + file credentials (có xác nhận). Role nhóm (NOLOGIN)
  của 011 giữ lại vì là đối tượng cấp cluster (database test có thể còn dùng).

Biến môi trường (ADR 007, đều có mặc định cho máy dev):

- `CAI_FLEET_DB_ADMIN_URL`  kết nối quản trị (tạo database/role), mặc định cluster docker local của repo
  (`postgresql://cai:cai-local-only@127.0.0.1:5433/postgres`, xem infra/environments/local/compose.yaml).
- `CAI_FLEET_DB_NAME`  tên database, mặc định `fleet_mock`.
- `CAI_FLEET_DB_CREDENTIALS_FILE`  file credentials sinh ra, mặc định `.local/fleet_db/credentials.env`.
- `CAI_FLEET_DB_REFERENCE_DIR`  nơi bộ sinh ghi CSV danh mục ổn định, mặc định `.local/fleet_db/reference`.
- `CAI_FLEET_DB_SQLITE_FILE`  SQLite bộ đủ do setup sinh, mặc định `.local/fleet_db/green_sm_fleet_mock.sqlite`.

Thời gian trong SQLite là chuỗi UTC (nạp với `TimeZone = UTC`), trừ `derived__maintenance_due.due_at/latest_start`: bộ
sinh ghi giờ địa phương (Asia/Ho_Chi_Minh) nên nạp kèm `+07:00` (`LOCAL_TIME_COLUMNS`).

`--slice-from/--slice-to YYYY-MM-DD` chỉ nạp các ngày trong khoảng (dùng cho test và máy yếu). Bộ sinh dùng một chuỗi
ngẫu nhiên cho mỗi ngày nên ngày ngoài khoảng được bỏ qua hẳn (không sinh); dòng của slice là tập con đúng của bộ đủ (bằng
chứng tình huống MVP/E1–E4, kế hoạch sạc luôn có; KPI chỉ giữ snapshot trong khoảng). Slice không chạy kiểm tra SQLite
của team AI (kiểm tra đó cần bộ đủ).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
SCHEMA_DIR = ROOT / "schema"
SCHEMA_SQL = ("001_schema.sql", "010_platform_clock.sql", "011_platform_access.sql")
SMOKE_TEST = "002_smoke_test.sql"
GENERATOR = ROOT / "generate_fleet_sqlite.py"
SQLITE_VERIFIER = ROOT / "verify_fleet_sqlite.py"
EXPECTED_FILE = ROOT / "expected_dataset.json"

ADMIN_URL_ENV = "CAI_FLEET_DB_ADMIN_URL"
DEFAULT_ADMIN_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/postgres"
DB_NAME_ENV = "CAI_FLEET_DB_NAME"
DEFAULT_DB_NAME = "fleet_mock"
CREDENTIALS_ENV = "CAI_FLEET_DB_CREDENTIALS_FILE"
DEFAULT_CREDENTIALS = REPO_ROOT / ".local" / "fleet_db" / "credentials.env"
REFERENCE_ENV = "CAI_FLEET_DB_REFERENCE_DIR"
DEFAULT_REFERENCE = REPO_ROOT / ".local" / "fleet_db" / "reference"
SQLITE_ENV = "CAI_FLEET_DB_SQLITE_FILE"
DEFAULT_SQLITE = REPO_ROOT / ".local" / "fleet_db" / "green_sm_fleet_mock.sqlite"
DB_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

# Role nhóm (NOLOGIN, 011) → user đăng nhập local + biến URL trong file credentials.
LOGINS: dict[str, tuple[str, str]] = {
    "fleet_tool_a02": ("fleet_login_a02", "CAI_FLEET_DB_URL_A02"),
    "fleet_tool_a03": ("fleet_login_a03", "CAI_FLEET_DB_URL_A03"),
    "fleet_tool_a04": ("fleet_login_a04", "CAI_FLEET_DB_URL_A04"),
    "fleet_tool_a05": ("fleet_login_a05", "CAI_FLEET_DB_URL_A05"),
    "fleet_sim": ("fleet_login_sim", "CAI_FLEET_DB_URL_SIM"),
    "fleet_test": ("fleet_login_test", "CAI_FLEET_DB_URL_TEST"),
}
# User đăng nhập của bản Spec 028 không còn dùng (miền `shared` và `run_scenario` đã bỏ): setup/reset xóa nếu còn.
LEGACY_LOGINS = ("fleet_login_shared", "fleet_login_scenario")
# Schema chứa bảng dữ liệu của bộ sinh (SQLite `schema__bang`); sim chỉ có bảng của platform.
DATA_SCHEMAS = ("raw", "derived", "planning")
DIGEST_SCHEMAS = DATA_SCHEMAS
# Cột thời gian bộ sinh ghi theo giờ địa phương (Asia/Ho_Chi_Minh), không qua `utc()` như mọi cột khác (verify của team AI
# so chúng với datetime địa phương): nạp kèm múi giờ +07:00.
LOCAL_TIME_COLUMNS = {"derived.maintenance_due": frozenset({"due_at", "latest_start"})}
# Thử quyền trong verify: role → (view được đọc, view miền khác phải bị từ chối). Mọi role cũng bị từ chối ở raw.
ACCESS_CHECKS = {
    "fleet_tool_a02": ("api_tinh_trang_xe.vehicle_status_log", "api_ha_tang_sac.phien_sac"),
    "fleet_tool_a03": ("api_ha_tang_sac.phien_sac", "api_nhu_cau_khu_vuc.nhu_cau_theo_gio"),
    "fleet_tool_a04": ("api_nhu_cau_khu_vuc.nhu_cau_theo_gio", "api_noti_bot.kpi_snapshot"),
    "fleet_tool_a05": ("api_noti_bot.kpi_snapshot", "api_tinh_trang_xe.vehicle_status_log"),
}
RAW_PROBE = "raw.vehicle_status_log"


class FleetDbError(RuntimeError):
    """Lỗi có thông điệp rõ cho người chạy lệnh (không in traceback)."""


# ---------------------------------------------------------------------------------------------------------------------
# Cấu hình
# ---------------------------------------------------------------------------------------------------------------------
def read_env_file(path: Path) -> dict[str, str]:
    """`KEY=VALUE` của một file env (bỏ dòng trống/chú thích)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
        if match and match.group(2):
            values[match.group(1)] = match.group(2).strip("'\"")
    return values


def _resolve(path: str) -> Path:
    candidate = Path(path)
    return candidate if candidate.is_absolute() else REPO_ROOT / candidate


def admin_url() -> str:
    return os.environ.get(ADMIN_URL_ENV, "").strip() or DEFAULT_ADMIN_URL


def db_name() -> str:
    name = os.environ.get(DB_NAME_ENV, "").strip() or DEFAULT_DB_NAME
    if not DB_NAME_PATTERN.match(name):
        raise FleetDbError(f"{DB_NAME_ENV} phải khớp {DB_NAME_PATTERN.pattern}, nhận {name!r}")
    return name


def credentials_path() -> Path:
    raw = os.environ.get(CREDENTIALS_ENV, "").strip()
    return _resolve(raw) if raw else DEFAULT_CREDENTIALS


def reference_path() -> Path:
    raw = os.environ.get(REFERENCE_ENV, "").strip()
    return _resolve(raw) if raw else DEFAULT_REFERENCE


def sqlite_path() -> Path:
    raw = os.environ.get(SQLITE_ENV, "").strip()
    return _resolve(raw) if raw else DEFAULT_SQLITE


def with_database(url: str, database: str, *, user: str | None = None, password: str | None = None,
                  role: str | None = None) -> str:
    """URL `url` trỏ sang `database` (tùy chọn đổi user/mật khẩu, hoặc `SET ROLE` lúc kết nối qua `options`)."""
    parts = urlsplit(url)
    netloc = parts.netloc
    if user is not None:
        host = netloc.rsplit("@", 1)[-1]
        netloc = f"{quote(user, safe='')}:{quote(password or '', safe='')}@{host}"
    query = parts.query
    if role is not None:
        option = quote(f"-c role={role}", safe="")
        query = f"{query}&options={option}" if query else f"options={option}"
    return urlunsplit((parts.scheme, netloc, f"/{database}", query, parts.fragment))


def connect(url: str, **kwargs: Any) -> psycopg.Connection:
    try:
        return psycopg.connect(url, connect_timeout=10, **kwargs)
    except psycopg.OperationalError as error:
        host = urlsplit(url).hostname
        raise FleetDbError(f"không kết nối được PostgreSQL ({host}): {str(error).strip().splitlines()[0]}. "
                           "Đã chạy `npm run db:up` chưa?") from None


# ---------------------------------------------------------------------------------------------------------------------
# Bộ sinh SQLite của team AI
# ---------------------------------------------------------------------------------------------------------------------
def load_generator():
    """Bản nạp mới của module bộ sinh cho mỗi lần gọi (slice thay `daily_data` trên bản này, không ảnh hưởng lần khác).
    Module nằm trong `sys.modules` lúc chạy (dataclass của bộ sinh cần) rồi gỡ ra."""
    name = "fleet_generator"
    spec = importlib.util.spec_from_file_location(name, GENERATOR)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(name, None)
    return module


def generator_sha256() -> str:
    """Digest nội dung bộ sinh (bỏ khác biệt CRLF/LF giữa các máy)."""
    digest = hashlib.sha256()
    for path in (GENERATOR, ROOT / "fleet_schema.sql"):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def day_range(generator) -> tuple[date, date]:
    """Mọi ngày bộ sinh ghi vào bảng: lịch sử START…END và tương lai END+1…FORECAST_END (view nhả theo đồng hồ)."""
    return generator.START, generator.FORECAST_END


def build_sqlite(path: Path, first_day: date | None = None, last_day: date | None = None,
                 progress: Callable[[str], None] = print, reference_dir: Path | None = None) -> tuple[date, date, bool]:
    """Sinh SQLite ở `path` (chưa tồn tại); trả (ngày đầu, ngày cuối, là bộ đủ). Luôn gọi nguyên `generate()` của team AI.

    Bộ đủ: CSV danh mục ổn định ghi vào `reference_dir` (bắt buộc; CSV cũ khác nội dung → bộ sinh dừng, người gọi dọn
    trước). Slice: `daily_data` của module bộ sinh (bản nạp riêng cho lần gọi này) chỉ chạy cho ngày trong khoảng — mỗi
    ngày có chuỗi ngẫu nhiên riêng nên dòng của ngày trong khoảng giống hệt bộ đủ; KPI ngoài khoảng bị xóa (trạng thái xe
    trước ngày đầu không có trong slice). Ngày đầu nằm giữa một đợt xe ngừng của bộ sinh → lỗi (KPI sẽ lệch bộ đủ). CSV
    của slice ghi vào thư mục tạm rồi bỏ."""
    generator = load_generator()
    start, end = day_range(generator)
    first, last = first_day or start, last_day or end
    if first > last:
        raise FleetDbError(f"khoảng ngày rỗng: {first} > {last}")
    if first < start or last > end:
        raise FleetDbError(f"khoảng ngày phải nằm trong {start}…{end} của bộ sinh")
    if path.exists():
        raise FleetDbError(f"đã có file {path}: xóa trước khi sinh lại")
    if (first, last) == (start, end):
        if reference_dir is None:
            raise FleetDbError("bộ đủ cần thư mục ghi CSV danh mục ổn định")
        generator.generate(path, reference_dir)
        return first, last, True
    boundary = generator.local(first)
    crossing = sorted({f"TX{o.vehicle + 1:04}" for items in generator.OUTAGES.values() for o in items
                       if o.start < boundary <= o.end})
    if crossing:
        raise FleetDbError(f"ngày đầu slice {first} nằm giữa đợt ngừng của {', '.join(crossing[:5])}"
                           f"{'…' if len(crossing) > 5 else ''}: chọn ngày đầu khác")
    whole_day = generator.daily_data

    def day_in_slice(db, references, day, day_no, rng):
        if first <= day <= last:
            whole_day(db, references, day, day_no, rng)

    generator.daily_data = day_in_slice
    with tempfile.TemporaryDirectory(prefix="fleet-slice-csv-") as csv_dir, \
            contextlib.redirect_stdout(io.StringIO()):
        generator.generate(path, Path(csv_dir))
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("DELETE FROM derived__kpi_snapshot WHERE ts < ? OR ts >= ?",
                   (generator.utc(first), generator.utc(last + timedelta(days=1))))
        db.commit()
    progress(f"[fleet-db] SQLite slice {first}…{last}: {path.stat().st_size / 1048576:.1f} MiB")
    return first, last, False


def clear_reference(directory: Path) -> None:
    """Xóa 13 CSV danh mục ổn định cũ trong `directory` (bộ sinh không ghi đè CSV khác nội dung)."""
    for name in load_generator().REFERENCE_COLUMNS:
        (directory / f"{name}.csv").unlink(missing_ok=True)


def run_sqlite_verify(lite_path: Path, reference_dir: Path) -> dict[str, Any]:
    """Chạy `verify_fleet_sqlite.py` của team AI trên SQLite bộ đủ + CSV danh mục (process riêng: script import bộ sinh theo
    tên module). Trả JSON kết quả (status PASS) kèm digest bộ sinh; hỏng → FleetDbError với phần cuối lỗi."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    started = time.perf_counter()
    done = subprocess.run([sys.executable, str(SQLITE_VERIFIER), "--db", str(lite_path), "--reference-dir",
                           str(reference_dir)], capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    if done.returncode != 0:
        tail = "\n    ".join((done.stderr or done.stdout).strip().splitlines()[-6:])
        raise FleetDbError(f"kiểm tra SQLite của team AI (verify_fleet_sqlite.py) không đạt:\n    {tail}")
    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise FleetDbError("verify_fleet_sqlite.py không in JSON kết quả") from None
    if result.get("status") != "PASS":
        raise FleetDbError(f"verify_fleet_sqlite.py trả status {result.get('status')!r}")
    return {**result, "generator_sha256": generator_sha256(), "seconds": round(time.perf_counter() - started, 1)}


def sqlite_row_counts(lite_path: Path) -> dict[str, int]:
    """Số dòng từng bảng động của SQLite, theo tên PostgreSQL (`schema.bang`)."""
    with contextlib.closing(sqlite3.connect(f"file:{lite_path.resolve().as_posix()}?mode=ro", uri=True)) as lite:
        return {table: lite.execute(f'SELECT count(*) FROM "{table.replace(".", "__", 1)}"').fetchone()[0]
                for table in sqlite_tables(lite)}


def describe_sqlite_verify(result: dict[str, Any]) -> list[str]:
    """Tóm tắt kết quả `verify_fleet_sqlite.py` (một dòng mỗi phần)."""
    lines = [f"{result.get('status')}: {result.get('tables')} bảng, {result.get('api_views')} view, "
             f"{result.get('reference_csv')} CSV danh mục"]
    case = result.get("use_case_5_1") or {}
    if case:
        lines.append(f"5.1: tỷ lệ sẵn sàng {case.get('ready_rate_pct')}, nguyên nhân (%) "
                     f"{case.get('unavailable_causes_pct')}")
    future = result.get("future_alerts") or {}
    if future:
        lines.append(f"tương lai: luật theo đợt {future.get('episodes')}, loại {future.get('kinds')}, "
                     f"{len(future.get('background_days') or [])} ngày cảnh báo nền")
    plan = result.get("use_case_5_2") or {}
    if plan:
        lines.append(f"5.2: bảo dưỡng {plan.get('maintenance_due')}, đăng kiểm {plan.get('inspection_due')}")
    return lines


# ---------------------------------------------------------------------------------------------------------------------
# So sánh schema SQLite ↔ PostgreSQL và nạp theo tên cột
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PgColumn:
    name: str
    data_type: str


def sqlite_tables(db: sqlite3.Connection) -> dict[str, list[str]]:
    """`schema.table` → cột, cho bảng `schema__table` (không lấy view)."""
    tables = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE '%\\_\\_%' ESCAPE '\\'"
                              " ORDER BY name"):
        schema, _, table = name.partition("__")
        tables[f"{schema}.{table}"] = [row[1] for row in db.execute(f'PRAGMA table_info("{name}")')]
    return tables


def pg_tables(conn: psycopg.Connection) -> dict[str, list[PgColumn]]:
    rows = conn.execute(
        "SELECT c.table_schema || '.' || c.table_name, c.column_name, c.data_type "
        "FROM information_schema.columns c JOIN information_schema.tables t "
        "  ON t.table_schema = c.table_schema AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE' "
        "WHERE c.table_schema = ANY(%s) ORDER BY 1, c.ordinal_position", (list(DATA_SCHEMAS),)).fetchall()
    tables: dict[str, list[PgColumn]] = {}
    for table, column, data_type in rows:
        tables.setdefault(table, []).append(PgColumn(column, data_type))
    return tables


def schema_mismatches(sqlite_side: dict[str, list[str]], pg_side: dict[str, list[PgColumn]]) -> list[str]:
    """Mọi chỗ lệch giữa bảng/cột của SQLite và PostgreSQL (rỗng = khớp; thứ tự cột không quan trọng)."""
    problems = []
    for table in sorted(set(pg_side) - set(sqlite_side)):
        problems.append(f"bảng {table}: có trong PostgreSQL (001), không có trong SQLite")
    for table in sorted(set(sqlite_side) - set(pg_side)):
        problems.append(f"bảng {table}: có trong SQLite, không có trong PostgreSQL (001)")
    for table in sorted(set(sqlite_side) & set(pg_side)):
        lite, pg = set(sqlite_side[table]), {column.name for column in pg_side[table]}
        for column in sorted(pg - lite):
            problems.append(f"cột {table}.{column}: có trong PostgreSQL, không có trong SQLite")
        for column in sorted(lite - pg):
            problems.append(f"cột {table}.{column}: có trong SQLite, không có trong PostgreSQL")
    return problems


def load_order(conn: psycopg.Connection, tables: Iterable[str]) -> list[str]:
    """Thứ tự nạp theo khóa ngoại (bảng được tham chiếu trước)."""
    wanted = set(tables)
    edges: dict[str, set[str]] = {table: set() for table in wanted}
    for child, parent in conn.execute(
            "SELECT c.conrelid::regclass::text, c.confrelid::regclass::text FROM pg_constraint c WHERE c.contype = 'f'"):
        if child in wanted and parent in wanted and child != parent:
            edges[child].add(parent)
    ordered: list[str] = []
    while edges:
        ready = sorted(table for table, parents in edges.items() if not parents - set(ordered))
        if not ready:
            raise FleetDbError(f"vòng khóa ngoại giữa: {', '.join(sorted(edges))}")
        for table in ready:
            ordered.append(table)
            del edges[table]
    return ordered


def _converter(data_type: str, local_time: bool = False) -> Callable[[Any], Any] | None:
    if data_type == "boolean":
        return lambda value: None if value is None else bool(int(value))
    if data_type == "ARRAY":
        return lambda value: json.loads(value) if isinstance(value, str) and value.startswith("[") else value
    if local_time:
        return lambda value: None if value is None else f"{value}+07:00"
    return None


def copy_table(lite: sqlite3.Connection, conn: psycopg.Connection, table: str, columns: list[PgColumn],
               sqlite_columns: list[str]) -> int:
    """COPY một bảng theo tên cột (thời gian SQLite là UTC: phiên nạp đặt TimeZone = UTC; cột giờ địa phương ở
    `LOCAL_TIME_COLUMNS` nạp kèm +07:00)."""
    by_name = {column.name: column for column in columns}
    names = [name for name in sqlite_columns if name in by_name]
    local = LOCAL_TIME_COLUMNS.get(table, frozenset())
    converters = [_converter(by_name[name].data_type, name in local) for name in names]
    schema, _, name = table.partition(".")
    select = f'SELECT {", ".join(chr(34) + n + chr(34) for n in names)} FROM "{schema}__{name}"'
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(schema, name), sql.SQL(", ").join(sql.Identifier(n) for n in names))
    count = 0
    with conn.cursor() as cur, cur.copy(statement) as copy:
        if any(converters):
            for row in lite.execute(select):
                copy.write_row([conv(value) if conv else value for conv, value in zip(converters, row)])
                count += 1
        else:
            for row in lite.execute(select):
                copy.write_row(row)
                count += 1
    return count


def load_sqlite(lite_path: Path, conn: psycopg.Connection, progress: Callable[[str], None] = print) -> dict[str, int]:
    """Nạp mọi bảng của SQLite vào PostgreSQL; schema lệch → FleetDbError liệt kê mọi chỗ lệch."""
    lite = sqlite3.connect(lite_path)
    try:
        sqlite_side = sqlite_tables(lite)
        pg_side = pg_tables(conn)
        problems = schema_mismatches(sqlite_side, pg_side)
        if problems:
            raise FleetDbError("schema SQLite (bộ sinh) và PostgreSQL (001_schema.sql) lệch nhau:\n  - "
                               + "\n  - ".join(problems))
        conn.execute("SET TIME ZONE 'UTC'")
        counts = {}
        for table in load_order(conn, pg_side):
            started = time.perf_counter()
            counts[table] = copy_table(lite, conn, table, pg_side[table], sqlite_side[table])
            progress(f"[fleet-db] nạp {table}: {counts[table]} dòng ({time.perf_counter() - started:.1f} s)")
        return counts
    finally:
        lite.close()


# ---------------------------------------------------------------------------------------------------------------------
# Digest dữ liệu (hai người chạy phải ra cùng số)
# ---------------------------------------------------------------------------------------------------------------------
def _row_text(conn: psycopg.Connection, schema: str, name: str, shift_days: int) -> sql.Composable:
    """Biểu thức text của một dòng (`t::text`). `shift_days` ≠ 0 (dữ liệu đã dời bằng `shift_dates.py`): cột
    date/timestamp dời ngược `shift_days` ngày trước khi tính, nên checksum bằng checksum của dữ liệu gốc."""
    if not shift_days:
        return sql.SQL("t::text")
    columns = conn.execute(
        "SELECT a.attname, format_type(a.atttypid, NULL) FROM pg_attribute a WHERE a.attrelid = %s::regclass "
        "AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum", (f"{schema}.{name}",)).fetchall()
    parts = []
    for column, data_type in columns:
        ident = sql.SQL("t.{}").format(sql.Identifier(column))
        if data_type == "date":
            parts.append(sql.SQL("{} - {}").format(ident, sql.Literal(shift_days)))
        elif data_type.startswith("timestamp"):
            parts.append(sql.SQL("{} - make_interval(days => {})").format(ident, sql.Literal(shift_days)))
        else:
            parts.append(ident)
    return sql.SQL("ROW({})::text").format(sql.SQL(", ").join(parts))


def shifted_days(conn: psycopg.Connection) -> int:
    """Số ngày dữ liệu đã dời so với bộ sinh (`sim.dataset_shift`, ghi bởi `shift_dates.py`); chưa dời → 0."""
    if conn.execute("SELECT to_regclass('sim.dataset_shift')").fetchone()[0] is None:
        return 0
    row = conn.execute("SELECT shifted_days FROM sim.dataset_shift WHERE id").fetchone()
    return row[0] if row else 0


def dataset_digest(conn: psycopg.Connection, shift_days: int = 0) -> dict[str, Any]:
    """Số dòng + checksum không phụ thuộc thứ tự của mọi bảng raw/derived/planning; `digest` = sha256 của toàn bộ.
    `shift_days`: tính trên dữ liệu dời ngược về ngày gốc của bộ sinh (dữ liệu đã dời bằng `shift_dates.py`)."""
    conn.execute("SET TIME ZONE 'UTC'")
    tables = [row[0] for row in conn.execute(
        "SELECT table_schema || '.' || table_name FROM information_schema.tables "
        "WHERE table_schema = ANY(%s) AND table_type = 'BASE TABLE' ORDER BY 1", (list(DIGEST_SCHEMAS),))]
    result = {}
    for table in tables:
        schema, _, name = table.partition(".")
        count, checksum = conn.execute(sql.SQL(
            "SELECT count(*), coalesce(sum(('x' || substr(md5({}), 1, 15))::bit(60)::bigint), 0)::text "
            "FROM {} t").format(_row_text(conn, schema, name, shift_days), sql.Identifier(schema, name))).fetchone()
        result[table] = {"rows": count, "checksum": checksum}
    digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode("utf-8")).hexdigest()
    return {"tables": result, "digest": digest}


# ---------------------------------------------------------------------------------------------------------------------
# Database và role
# ---------------------------------------------------------------------------------------------------------------------
def database_exists(admin: psycopg.Connection, name: str) -> bool:
    return admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None


def drop_database(admin: psycopg.Connection, name: str) -> None:
    others = admin.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                           (name,)).fetchone()[0]
    if others:
        raise FleetDbError(f"đang có {others} kết nối tới database {name} (MCP server fleet-db hoặc công cụ khác?). "
                           "Dừng chúng rồi chạy lại.")
    admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def run_sql_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8-sig"))


def create_schema(url: str) -> None:
    with connect(url, autocommit=True) as conn:
        for name in SCHEMA_SQL:
            run_sql_file(conn, SCHEMA_DIR / name)


def finish_load(conn: psycopg.Connection, first: date, last: date, full: bool, digest: str | None,
                sqlite_verify: dict[str, Any] | None = None) -> None:
    """Trần đồng hồ = 0:00 giờ VN sau ngày cuối đã nạp (bộ đủ: hết 92 ngày tương lai); ghi `sim.dataset_info`."""
    conn.execute("UPDATE sim.clock_control SET data_end = ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh'), "
                 "updated_at = now() WHERE id", (last,))
    conn.execute("INSERT INTO sim.dataset_info (id, kind, first_day, last_day, generator_sha256, digest, sqlite_verify) "
                 "VALUES (true, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, "
                 "first_day = excluded.first_day, last_day = excluded.last_day, "
                 "generator_sha256 = excluded.generator_sha256, digest = excluded.digest, "
                 "sqlite_verify = excluded.sqlite_verify, loaded_at = now()",
                 ("full" if full else "slice", first, last, generator_sha256(), digest,
                  Jsonb(sqlite_verify) if sqlite_verify is not None else None))


def prepare_full_sqlite(lite_path: Path, reference_dir: Path,
                        progress: Callable[[str], None] = print) -> dict[str, Any]:
    """Setup bộ đủ, trước khi đụng database: sinh SQLite (`lite_path`, file cũ bị thay) + CSV danh mục (`reference_dir`,
    CSV cũ bị thay) rồi chạy kiểm tra SQLite của team AI. Trả kết quả kiểm tra + thời lượng; hỏng → FleetDbError."""
    lite_path.parent.mkdir(parents=True, exist_ok=True)
    lite_path.unlink(missing_ok=True)
    clear_reference(reference_dir)
    started = time.perf_counter()
    build_sqlite(lite_path, progress=progress, reference_dir=reference_dir)
    generated = round(time.perf_counter() - started, 1)
    progress("[fleet-db] kiểm tra SQLite của team AI (verify_fleet_sqlite.py)…")
    result = run_sqlite_verify(lite_path, reference_dir)
    for line in describe_sqlite_verify(result):
        progress(f"[fleet-db] SQLite verify {line}")
    return {"sqlite_verify": result, "generate_s": generated, "sqlite_mib": round(lite_path.stat().st_size / 1048576, 1)}


def build_database(url: str, *, first_day: date | None = None, last_day: date | None = None,
                   sqlite_path: Path | None = None, sqlite_verify: dict[str, Any] | None = None,
                   progress: Callable[[str], None] = print) -> dict[str, Any]:
    """Schema + dữ liệu vào database (đã tạo, rỗng) ở `url`. Trả số dòng, digest, thời lượng từng bước.

    `sqlite_path`: SQLite bộ đủ đã sinh và kiểm tra (`prepare_full_sqlite`, kết quả `sqlite_verify` ghi vào
    `sim.dataset_info`). Không có → sinh trong thư mục tạm khoảng `first_day…last_day` (slice; test) rồi xóa."""
    timings: dict[str, Any] = {}
    started = time.perf_counter()
    create_schema(url)
    timings["schema_s"] = round(time.perf_counter() - started, 1)
    with tempfile.TemporaryDirectory(prefix="fleet-db-") as tmp:
        if sqlite_path is not None:
            lite = sqlite_path
            generator = load_generator()
            first, last = day_range(generator)
            full = True
        else:
            lite = Path(tmp) / "fleet.sqlite"
            started = time.perf_counter()
            first, last, full = build_sqlite(lite, first_day, last_day, progress, reference_dir=Path(tmp) / "reference")
            timings["generate_s"] = round(time.perf_counter() - started, 1)
        timings["sqlite_mib"] = round(lite.stat().st_size / 1048576, 1)
        started = time.perf_counter()
        with connect(url) as conn:
            counts = load_sqlite(lite, conn, progress)
            conn.commit()
        timings["load_s"] = round(time.perf_counter() - started, 1)
    started = time.perf_counter()
    with connect(url, autocommit=True) as conn:
        conn.execute("ANALYZE")
        digest = dataset_digest(conn)
        finish_load(conn, first, last, full, digest["digest"], sqlite_verify)
        size = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
    timings["analyze_digest_s"] = round(time.perf_counter() - started, 1)
    return {"counts": counts, "digest": digest, "first_day": first, "last_day": last, "full": full,
            "timings": timings, "database_size": size}


def drop_legacy_logins(admin: psycopg.Connection, progress: Callable[[str], None] = print) -> None:
    """Xóa user đăng nhập của bản Spec 028 không còn dùng; không xóa được (còn quyền ở database khác) → chỉ cảnh báo."""
    for login in LEGACY_LOGINS:
        if admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login,)).fetchone():
            try:
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(login)))
                progress(f"[fleet-db] đã xóa user cũ {login}")
            except psycopg.Error as error:
                progress(f"[fleet-db] cảnh báo: không xóa được user cũ {login}: {str(error).strip().splitlines()[0]}")


def ensure_logins(admin: psycopg.Connection, database: str) -> dict[str, tuple[str, str]]:
    """Tạo (hoặc đặt lại mật khẩu) user đăng nhập local cho từng role nhóm; trả role → (user, mật khẩu)."""
    created = {}
    for group, (login, _) in LOGINS.items():
        password = secrets.token_urlsafe(24)
        exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        # Managed PostgreSQL owners (for example Render) may create and rotate
        # ordinary roles but cannot mention the SUPERUSER attribute at all.
        # New roles are NOSUPERUSER by default, and an existing Fleet login is
        # already constrained by this bootstrap, so keep only the attributes
        # the database owner is allowed to manage.
        admin.execute(sql.SQL(verb + " ROLE {} LOGIN NOCREATEDB NOCREATEROLE PASSWORD {}").format(
            sql.Identifier(login), sql.Literal(password)))
        admin.execute(sql.SQL("GRANT {} TO {}").format(sql.Identifier(group), sql.Identifier(login)))
        admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database),
                                                                           sql.Identifier(login)))
        created[group] = (login, password)
    return created


def write_credentials(path: Path, base_url: str, database: str, logins: dict[str, tuple[str, str]]) -> None:
    lines = ["# Sinh bởi `npm run fleet:db:setup` (tools/fleet_db/load_postgres.py). Mật khẩu local ngẫu nhiên cho DB mock",
             "# đội xe; KHÔNG commit, không gửi qua chat/Drive. Chạy lại setup là đổi mật khẩu.",
             f"CAI_FLEET_DB_NAME={database}"]
    for group, (_, env_name) in LOGINS.items():
        user, password = logins[group]
        lines.append(f"{env_name}={with_database(base_url, database, user=user, password=password)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def confirm(prompt: str, expected: str, assume_yes: bool) -> None:
    if assume_yes:
        return
    if not sys.stdin.isatty():
        raise FleetDbError(f"{prompt} — cần xác nhận: chạy lại với --yes (không có terminal để hỏi)")
    answer = input(f"{prompt}\nGõ '{expected}' để tiếp tục: ").strip()
    if answer != expected:
        raise FleetDbError("đã hủy (không xác nhận)")


# ---------------------------------------------------------------------------------------------------------------------
# Lệnh
# ---------------------------------------------------------------------------------------------------------------------
def cmd_setup(args: argparse.Namespace) -> int:
    name = db_name()
    base = admin_url()
    total = time.perf_counter()
    sliced = args.slice_from is not None or args.slice_to is not None
    prepared: dict[str, Any] = {}
    lite = sqlite_path()
    if not sliced:
        print(f"[fleet-db] sinh bộ đủ (lịch sử + 92 ngày tương lai) vào {lite} và CSV danh mục vào {reference_path()} "
              "(vài phút)…")
        prepared = prepare_full_sqlite(lite, reference_path())
    with connect(base, autocommit=True) as admin:
        if database_exists(admin, name):
            confirm(f"Database {name} đã có: setup sẽ XÓA và dựng lại từ đầu (mật khẩu user local cũng đổi).", name,
                    args.yes)
            drop_database(admin, name)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    print(f"[fleet-db] đã tạo database {name}; nạp dữ liệu…")
    if sliced:
        result = build_database(with_database(base, name), first_day=args.slice_from, last_day=args.slice_to)
    else:
        result = build_database(with_database(base, name), sqlite_path=lite,
                                sqlite_verify=prepared["sqlite_verify"])
        result["timings"] = {"generate_s": prepared["generate_s"],
                             "sqlite_verify_s": prepared["sqlite_verify"]["seconds"], **result["timings"]}
    with connect(base, autocommit=True) as admin:
        drop_legacy_logins(admin)
        logins = ensure_logins(admin, name)
    path = credentials_path()
    write_credentials(path, base, name, logins)
    rows = sum(result["counts"].values())
    print(f"[fleet-db] xong: {rows} dòng ({'bộ đủ' if result['full'] else 'slice'} {result['first_day']}…"
          f"{result['last_day']}), database {result['database_size']}, tổng {time.perf_counter() - total:.0f} s "
          f"({json.dumps(result['timings'])})")
    print(f"[fleet-db] digest dữ liệu: {result['digest']['digest']}")
    print(f"[fleet-db] user đăng nhập: {', '.join(login for login, _ in logins.values())}; credentials: {path}")
    if result["full"]:
        print(f"[fleet-db] 13 CSV danh mục ổn định (bản dùng là Google Sheet trên Drive, không nạp vào DB): "
              f"{reference_path()}")
        if args.drop_sqlite:
            lite.unlink(missing_ok=True)
            print(f"[fleet-db] đã xóa {lite} (--drop-sqlite); verify dùng kết quả kiểm tra SQLite đã ghi lúc setup")
        else:
            print(f"[fleet-db] giữ SQLite {lite} ({prepared['sqlite_mib']} MiB) cho verify; xóa được bất cứ lúc nào")
        mismatch = compare_expected(result["digest"])
        if mismatch:
            print("[fleet-db] CẢNH BÁO: dữ liệu khác expected_dataset.json:\n  - " + "\n  - ".join(mismatch))
    print("[fleet-db] tiếp theo: npm run fleet:db:verify")
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    """Reuse a complete managed-Postgres dataset and rotate ephemeral login credentials.

    Render free stops the web process while its managed PostgreSQL database persists. Rebuilding the
    whole Fleet slice on every wake makes OAuth callbacks sit on Render's waking page for minutes.
    A completed load has ``sim.dataset_info`` with a digest; incomplete or generator-stale databases
    still fall back to the normal destructive setup path.
    """
    name = db_name()
    base = admin_url()
    reusable = False
    row = None
    with connect(base, autocommit=True) as admin:
        exists = database_exists(admin, name)
    if exists:
        try:
            with connect(with_database(base, name)) as conn:
                row = conn.execute(
                    "SELECT kind, generator_sha256, digest FROM sim.dataset_info WHERE id"
                ).fetchone()
            reusable = bool(row and row[1] == generator_sha256() and row[2])
        except psycopg.Error:
            reusable = False
    if not reusable:
        print(f"[fleet-db] {name} chưa có dataset hoàn chỉnh cùng generator; dựng lại preview")
        return cmd_setup(args)

    with connect(base, autocommit=True) as admin:
        drop_legacy_logins(admin)
        logins = ensure_logins(admin, name)
    path = credentials_path()
    write_credentials(path, base, name, logins)
    print(f"[fleet-db] tái dùng dataset {name} ({row[0]}); đã cấp lại {len(logins)} login vào {path}")
    return 0


def compare_expected(digest: dict[str, Any]) -> list[str]:
    """Chỗ khác giữa digest vừa tính và `expected_dataset.json` (rỗng = khớp)."""
    if not EXPECTED_FILE.is_file():
        return [f"chưa có {EXPECTED_FILE.name}"]
    expected = json.loads(EXPECTED_FILE.read_text(encoding="utf-8"))
    problems = []
    if expected.get("generator_sha256") != generator_sha256():
        problems.append("bộ sinh (generate_fleet_sqlite.py/fleet_schema.sql) khác bản đã ghi expected — cập nhật file "
                        "expected khi team AI đổi bộ sinh")
    for table, value in expected["tables"].items():
        actual = digest["tables"].get(table)
        if actual != value:
            problems.append(f"{table}: mong đợi {value}, thực tế {actual}")
    for table in sorted(set(digest["tables"]) - set(expected["tables"])):
        problems.append(f"{table}: không có trong expected")
    if not problems and expected.get("digest") != digest["digest"]:
        problems.append("digest tổng khác")
    return problems


def write_expected(digest: dict[str, Any]) -> None:
    """Ghi digest bộ đủ làm mốc so sánh (khi team AI đổi bộ sinh: chạy setup rồi verify --write-expected)."""
    body = {"note": "Số dòng + checksum của bộ dữ liệu đủ do fleet:db:setup sinh; verify so với file này.",
            "generator_sha256": generator_sha256(), "digest": digest["digest"], "tables": digest["tables"]}
    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    EXPECTED_FILE.write_bytes(text.encode("utf-8"))


def run_smoke_test(conn: psycopg.Connection) -> list[str]:
    """Chạy 002 (một transaction, ROLLBACK ở cuối: đồng hồ và dữ liệu giữ nguyên). Trả các NOTICE; lỗi kiểm tra →
    FleetDbError."""
    notices: list[str] = []
    conn.add_notice_handler(lambda diag: notices.append(diag.message_primary or ""))
    try:
        conn.execute((SCHEMA_DIR / SMOKE_TEST).read_text(encoding="utf-8-sig"))
    except psycopg.Error as error:
        conn.execute("ROLLBACK")
        raise FleetDbError(f"002_smoke_test.sql hỏng: {str(error).strip().splitlines()[0]}") from None
    if not any("TAT CA DAT" in notice for notice in notices):
        raise FleetDbError("002_smoke_test.sql không in 'SMOKE TEST: TAT CA DAT'")
    return [notice for notice in notices if notice.startswith(("KT", "SMOKE"))]


def access_checks(urls: dict[str, str]) -> list[str]:
    """Đăng nhập bằng user của từng role: đọc được view của mình, bị từ chối ở raw và view miền khác."""
    lines = []
    for group, (allowed, denied) in ACCESS_CHECKS.items():
        url = urls.get(LOGINS[group][1])
        if not url:
            lines.append(f"{group}: bỏ qua (không có URL trong credentials)")
            continue
        with connect(url, autocommit=True) as conn:
            conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(*allowed.split("."))))
            for target in (denied, RAW_PROBE):
                try:
                    conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(*target.split("."))))
                except psycopg.errors.InsufficientPrivilege:
                    continue
                raise FleetDbError(f"{group} đọc được {target} — phân quyền hỏng")
        lines.append(f"{group}: đọc {allowed}; bị từ chối {denied}, {RAW_PROBE}")
    return lines


def clock_line(conn: psycopg.Connection) -> str:
    mode, now, raw, end, clamped, speed = conn.execute(
        "SELECT mode, sim_now AT TIME ZONE 'Asia/Ho_Chi_Minh', raw_now AT TIME ZONE 'Asia/Ho_Chi_Minh', "
        "data_end AT TIME ZONE 'Asia/Ho_Chi_Minh', clamped, speed FROM sim.clock_status()").fetchone()
    text = f"đồng hồ {mode}: sim_now {now:%Y-%m-%d %H:%M:%S} (giờ VN), hết dữ liệu {end:%Y-%m-%d %H:%M}"
    if speed:
        text += f", tua ×{speed:g}"
    if clamped:
        text += f" — ĐÃ CHẠM TRẦN DỮ LIỆU (giờ mô phỏng {raw:%Y-%m-%d %H:%M})"
    return text


def sqlite_checks(kind: str, stored: dict[str, Any] | None, pg_tables: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Phần SQLite của verify: chạy `verify_fleet_sqlite.py` của team AI khi SQLite bộ đủ còn (và so số dòng 15 bảng với
    PostgreSQL); đã xóa → dùng kết quả ghi lúc setup (`sim.dataset_info.sqlite_verify`). Trả (dòng in, vấn đề)."""
    if kind != "full":
        return ["không áp dụng cho slice (kiểm tra của team AI cần bộ đủ)"], []
    lite = sqlite_path()
    if not lite.is_file():
        if not stored:
            return [], [f"không có {lite} và không có kết quả kiểm tra SQLite lúc setup — chạy lại setup"]
        lines = [f"không còn {lite}: dùng kết quả kiểm tra lúc setup"] + describe_sqlite_verify(stored)
        if stored.get("generator_sha256") != generator_sha256():
            return lines, ["kết quả kiểm tra SQLite lúc setup thuộc bộ sinh khác bản hiện tại — chạy lại setup"]
        return lines, []
    try:
        result = run_sqlite_verify(lite, reference_path())
    except FleetDbError as error:
        return [], [str(error)]
    lines = describe_sqlite_verify(result)
    counts = sqlite_row_counts(lite)
    loaded = {table: item["rows"] for table, item in pg_tables.items()}
    if counts != loaded:
        diff = sorted(table for table in set(counts) | set(loaded) if counts.get(table) != loaded.get(table))
        return lines, [f"SQLite {lite.name} khác dữ liệu đã nạp (số dòng lệch ở {', '.join(diff)}) — chạy lại setup"]
    lines.append(f"số dòng {len(counts)} bảng của {lite.name} = PostgreSQL")
    return lines, []


def cmd_verify(args: argparse.Namespace) -> int:
    name = db_name()
    url = with_database(admin_url(), name)
    with connect(admin_url(), autocommit=True) as admin:
        if not database_exists(admin, name):
            raise FleetDbError(f"chưa có database {name}: chạy `npm run fleet:db:setup`")
    with connect(url, autocommit=True) as conn:
        info = conn.execute("SELECT kind, first_day, last_day, digest, sqlite_verify FROM sim.dataset_info "
                            "WHERE id").fetchone()
        if info is None:
            raise FleetDbError(f"database {name} chưa nạp xong dữ liệu (không có sim.dataset_info): chạy lại setup")
        kind, first, last, loaded_digest, stored_sqlite_verify = info
        for notice in run_smoke_test(conn):
            print(f"[fleet-db] 002: {notice}")
        shift = shifted_days(conn)
        if shift:
            print(f"[fleet-db] dữ liệu đã dời {shift:+d} ngày (npm run fleet:db:shift-to-today): số dòng/digest tính "
                  "trên dữ liệu dời ngược về ngày gốc của bộ sinh")
        digest = dataset_digest(conn, shift)
        rows = sum(item["rows"] for item in digest["tables"].values())
        print(f"[fleet-db] dữ liệu {kind} {first}…{last}: {rows} dòng raw/derived, digest {digest['digest']}")
        for table, item in digest["tables"].items():
            print(f"[fleet-db]   {table}: {item['rows']}")
        problems = []
        lines, sqlite_problems = sqlite_checks(kind, stored_sqlite_verify, digest["tables"])
        for line in lines:
            print(f"[fleet-db] SQLite verify (team AI): {line}")
        problems += sqlite_problems
        if digest["digest"] != loaded_digest:
            problems.append("digest khác lúc nạp (dữ liệu raw/derived đã bị sửa?)")
        if kind == "full" and args.write_expected:
            write_expected(digest)
            print(f"[fleet-db] đã ghi {EXPECTED_FILE.name}")
        elif kind == "full":
            problems += compare_expected(digest)
        elif args.write_expected:
            problems.append("--write-expected chỉ dùng với bộ dữ liệu đủ (không phải slice)")
        clock = clock_line(conn)
    urls = read_env_file(credentials_path())
    if not urls:
        problems.append(f"không có file credentials {credentials_path()} — chạy lại setup")
    else:
        for line in access_checks(urls):
            print(f"[fleet-db] quyền: {line}")
    print(f"[fleet-db] {clock}")
    if problems:
        raise FleetDbError("verify không đạt:\n  - " + "\n  - ".join(problems))
    print("[fleet-db] VERIFY ĐẠT")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    name = db_name()
    with connect(admin_url(), autocommit=True) as admin:
        confirm(f"Xóa database {name}, user đăng nhập local ({', '.join(l for l, _ in LOGINS.values())}) và file "
                "credentials.", name, args.yes)
        if database_exists(admin, name):
            drop_database(admin, name)
            print(f"[fleet-db] đã xóa database {name}")
        for login, _ in LOGINS.values():
            if admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login,)).fetchone():
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(login)))
                print(f"[fleet-db] đã xóa user {login}")
        drop_legacy_logins(admin)
    path = credentials_path()
    if path.is_file():
        path.unlink()
        print(f"[fleet-db] đã xóa {path}")
    print("[fleet-db] role nhóm fleet_tool_*/fleet_sim/fleet_test (NOLOGIN) giữ lại (cấp cluster).")
    return 0


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"ngày phải dạng YYYY-MM-DD, nhận {value!r}") from None


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="DB mock đội xe Green SM trên PostgreSQL local (Spec 028/035)")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup", help="tạo database, schema, dữ liệu, user đăng nhập local")
    setup.add_argument("--yes", action="store_true", help="không hỏi xác nhận khi database đã có")
    setup.add_argument("--slice-from", type=_day, help="chỉ nạp các ngày từ ngày này (YYYY-MM-DD; test, máy yếu)")
    setup.add_argument("--slice-to", type=_day, help="chỉ nạp các ngày tới ngày này (YYYY-MM-DD)")
    setup.add_argument("--drop-sqlite", action="store_true",
                       help="xóa SQLite bộ đủ sau khi nạp (verify dùng kết quả kiểm tra SQLite ghi lúc setup)")
    prepare = commands.add_parser("prepare", help="tái dùng dataset hoàn chỉnh hoặc setup lại; dành cho preview managed DB")
    prepare.add_argument("--yes", action="store_true", help="không hỏi xác nhận khi cần dựng lại database")
    prepare.add_argument("--slice-from", type=_day, help="ngày đầu của slice khi cần dựng lại")
    prepare.add_argument("--slice-to", type=_day, help="ngày cuối của slice khi cần dựng lại")
    prepare.add_argument("--drop-sqlite", action="store_true", help="xóa SQLite bộ đủ sau khi nạp")
    verify = commands.add_parser("verify", help="kiểm tra SQLite của team AI, smoke test 002, digest, thử quyền, "
                                                "trạng thái đồng hồ")
    verify.add_argument("--write-expected", action="store_true",
                        help="ghi digest bộ đủ hiện tại vào expected_dataset.json (sau khi đổi bộ sinh)")
    reset = commands.add_parser("reset", help="xóa database + user đăng nhập local + credentials")
    reset.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    args = parser.parse_args(argv)
    try:
        return {"setup": cmd_setup, "prepare": cmd_prepare, "verify": cmd_verify, "reset": cmd_reset}[args.command](args)
    except FleetDbError as error:
        print(f"[fleet-db] LỖI: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
