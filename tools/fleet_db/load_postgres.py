"""Dựng DB mock đội xe `fleet_mock` trên PostgreSQL local (Spec 028 §1).

Lệnh (chạy từ root repo qua npm):

- `npm run fleet:db:setup`  — tạo database, chạy `schema/001_schema.sql` (của team AI, giữ nguyên) + phần platform
  (`010_platform_clock.sql`, `011_platform_access.sql`), sinh SQLite tạm bằng bộ sinh của team AI
  (`generate_fleet_sqlite.py`, seed cố định) rồi nạp vào PostgreSQL **theo tên cột**, tạo user đăng nhập local cho từng
  role và ghi `.local/fleet_db/credentials.env` (gitignored). Database đã có → hỏi xác nhận rồi làm lại từ đầu
  (`--yes` để bỏ hỏi). Schema SQLite và PostgreSQL lệch nhau (thiếu bảng/cột) → dừng, liệt kê mọi chỗ lệch.
- `npm run fleet:db:verify` — chạy `schema/002_smoke_test.sql` (trong transaction, ROLLBACK), đếm dòng + digest dữ liệu
  (so với `expected_dataset.json` khi là bộ đủ), thử quyền bằng user đăng nhập của từng role, in trạng thái đồng hồ.
- `npm run fleet:db:reset`  — xóa database + user đăng nhập local + file credentials (có xác nhận). Role nhóm (NOLOGIN)
  của 001/011 giữ lại vì là đối tượng cấp cluster (database test có thể còn dùng).

Biến môi trường (ADR 007, đều có mặc định cho máy dev):

- `CAI_FLEET_DB_ADMIN_URL`  kết nối quản trị (tạo database/role), mặc định cluster docker local của repo
  (`postgresql://cai:cai-local-only@127.0.0.1:5433/postgres`, xem infra/environments/local/compose.yaml).
- `CAI_FLEET_DB_NAME`  tên database, mặc định `fleet_mock`.
- `CAI_FLEET_DB_CREDENTIALS_FILE`  file credentials sinh ra, mặc định `.local/fleet_db/credentials.env`.

`--slice-from/--slice-to YYYY-MM-DD` chỉ sinh các ngày trong khoảng (dữ liệu là tập con đúng của bộ đủ; dùng cho test
và máy yếu). Không cần tải file lớn: dữ liệu sinh lại tất định từ seed.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import sqlite3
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

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
SCHEMA_DIR = ROOT / "schema"
TEAM_SCHEMA = "001_schema.sql"
SMOKE_TEST = "002_smoke_test.sql"
PLATFORM_SQL = ("010_platform_clock.sql", "011_platform_access.sql")
GENERATOR = ROOT / "generate_fleet_sqlite.py"
EXPECTED_FILE = ROOT / "expected_dataset.json"

ADMIN_URL_ENV = "CAI_FLEET_DB_ADMIN_URL"
DEFAULT_ADMIN_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/postgres"
DB_NAME_ENV = "CAI_FLEET_DB_NAME"
DEFAULT_DB_NAME = "fleet_mock"
CREDENTIALS_ENV = "CAI_FLEET_DB_CREDENTIALS_FILE"
DEFAULT_CREDENTIALS = REPO_ROOT / ".local" / "fleet_db" / "credentials.env"
DB_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

# Role nhóm (NOLOGIN, 001 + 011) → user đăng nhập local + biến URL trong file credentials.
LOGINS: dict[str, tuple[str, str]] = {
    "fleet_tool_a02": ("fleet_login_a02", "CAI_FLEET_DB_URL_A02"),
    "fleet_tool_a03": ("fleet_login_a03", "CAI_FLEET_DB_URL_A03"),
    "fleet_tool_a04": ("fleet_login_a04", "CAI_FLEET_DB_URL_A04"),
    "fleet_tool_a05": ("fleet_login_a05", "CAI_FLEET_DB_URL_A05"),
    "fleet_tool_shared": ("fleet_login_shared", "CAI_FLEET_DB_URL_SHARED"),
    "fleet_tool_scenario": ("fleet_login_scenario", "CAI_FLEET_DB_URL_SCENARIO"),
    "fleet_sim": ("fleet_login_sim", "CAI_FLEET_DB_URL_SIM"),
    "fleet_test": ("fleet_login_test", "CAI_FLEET_DB_URL_TEST"),
}
# Bảng của platform trong schema sim: không có trong bộ sinh SQLite nên không so sánh.
PLATFORM_TABLES = {"sim.clock_control", "sim.dataset_info"}
DATA_SCHEMAS = ("raw", "derived", "sim")
DIGEST_SCHEMAS = ("raw", "derived")
# Thử quyền trong verify: role → (view được đọc, view miền khác phải bị từ chối).
ACCESS_CHECKS = {
    "fleet_tool_a02": ("api_tinh_trang_xe.vehicle_status_log", "api_ha_tang_sac.phien_sac"),
    "fleet_tool_a03": ("api_ha_tang_sac.phien_sac", "api_nhu_cau_khu_vuc.nhu_cau_theo_gio"),
    "fleet_tool_a04": ("api_nhu_cau_khu_vuc.nhu_cau_theo_gio", "api_tinh_trang_xe.vehicle_status_log"),
    "fleet_tool_a05": ("api_shared.kpi_snapshot", "api_shared.geo"),
    "fleet_tool_shared": ("api_shared.geo", "api_shared.kpi_snapshot"),
}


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
    spec = importlib.util.spec_from_file_location("fleet_generator", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def generator_sha256() -> str:
    """Digest nội dung bộ sinh (bỏ khác biệt CRLF/LF giữa các máy)."""
    digest = hashlib.sha256()
    for path in (GENERATOR, ROOT / "fleet_schema.sql"):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def day_range(generator) -> tuple[date, date]:
    return generator.START, generator.END


def build_sqlite(path: Path, first_day: date | None = None, last_day: date | None = None,
                 progress: Callable[[str], None] = print) -> tuple[date, date, bool]:
    """Sinh SQLite tạm; trả (ngày đầu, ngày cuối, là bộ đủ). Bộ đủ gọi nguyên `generate()` của team AI."""
    generator = load_generator()
    start, end = day_range(generator)
    first, last = first_day or start, last_day or end
    if first > last:
        raise FleetDbError(f"khoảng ngày rỗng: {first} > {last}")
    if first < start or last > end:
        raise FleetDbError(f"khoảng ngày phải nằm trong {start}…{end} của bộ sinh")
    if (first, last) == (start, end):
        generator.generate(path)
        return first, last, True
    # Slice: cùng hàm sinh theo ngày của team AI, chỉ các ngày trong khoảng (tập con đúng của bộ đủ).
    schema_sql = (generator.ROOT / "fleet_schema.sql").read_text(encoding="utf-8-sig")
    schema, _ = schema_sql.split("CREATE INDEX idx_status_available", 1)
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA synchronous=OFF")
        db.executescript(schema)
        generator.static_data(db)
        for day_no in range(generator.DAYS):
            day = start + timedelta(days=day_no)
            if first <= day <= last:
                generator.daily_data(db, day, day_no)
        db.commit()
    finally:
        db.close()
    progress(f"[fleet-db] SQLite slice {first}…{last}: {path.stat().st_size / 1048576:.1f} MiB")
    return first, last, False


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
        if table not in PLATFORM_TABLES:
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


def _converter(data_type: str) -> Callable[[Any], Any] | None:
    if data_type == "boolean":
        return lambda value: None if value is None else bool(int(value))
    if data_type == "ARRAY":
        return lambda value: json.loads(value) if isinstance(value, str) and value.startswith("[") else value
    return None


def copy_table(lite: sqlite3.Connection, conn: psycopg.Connection, table: str, columns: list[PgColumn],
               sqlite_columns: list[str]) -> int:
    """COPY một bảng theo tên cột (thời gian SQLite là UTC: phiên nạp đặt TimeZone = UTC)."""
    by_name = {column.name: column for column in columns}
    names = [name for name in sqlite_columns if name in by_name]
    converters = [_converter(by_name[name].data_type) for name in names]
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
def dataset_digest(conn: psycopg.Connection) -> dict[str, Any]:
    """Số dòng + checksum không phụ thuộc thứ tự của mọi bảng raw/derived; `digest` = sha256 của toàn bộ."""
    conn.execute("SET TIME ZONE 'UTC'")
    tables = [row[0] for row in conn.execute(
        "SELECT table_schema || '.' || table_name FROM information_schema.tables "
        "WHERE table_schema = ANY(%s) AND table_type = 'BASE TABLE' ORDER BY 1", (list(DIGEST_SCHEMAS),))]
    result = {}
    for table in tables:
        schema, _, name = table.partition(".")
        count, checksum = conn.execute(sql.SQL(
            "SELECT count(*), coalesce(sum(('x' || substr(md5(t::text), 1, 15))::bit(60)::bigint), 0)::text "
            "FROM {} t").format(sql.Identifier(schema, name))).fetchone()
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
        run_sql_file(conn, SCHEMA_DIR / TEAM_SCHEMA)
        for name in PLATFORM_SQL:
            run_sql_file(conn, SCHEMA_DIR / name)


def finish_load(conn: psycopg.Connection, first: date, last: date, full: bool, digest: str | None) -> None:
    conn.execute("UPDATE sim.clock_control SET data_end = ((%s::date + 1)::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh'), "
                 "updated_at = now() WHERE id", (last,))
    conn.execute("INSERT INTO sim.dataset_info (id, kind, first_day, last_day, generator_sha256, digest) "
                 "VALUES (true, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, "
                 "first_day = excluded.first_day, last_day = excluded.last_day, "
                 "generator_sha256 = excluded.generator_sha256, digest = excluded.digest, loaded_at = now()",
                 ("full" if full else "slice", first, last, generator_sha256(), digest))


def build_database(url: str, *, first_day: date | None = None, last_day: date | None = None,
                   sqlite_path: Path | None = None, progress: Callable[[str], None] = print) -> dict[str, Any]:
    """Schema + dữ liệu vào database (đã tạo, rỗng) ở `url`. Trả số dòng, digest, thời lượng từng bước."""
    timings = {}
    started = time.perf_counter()
    create_schema(url)
    timings["schema_s"] = round(time.perf_counter() - started, 1)
    with tempfile.TemporaryDirectory(prefix="fleet-db-") as tmp:
        lite = sqlite_path or Path(tmp) / "fleet.sqlite"
        started = time.perf_counter()
        first, last, full = build_sqlite(lite, first_day, last_day, progress)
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
        finish_load(conn, first, last, full, digest["digest"])
        size = conn.execute("SELECT pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
    timings["analyze_digest_s"] = round(time.perf_counter() - started, 1)
    return {"counts": counts, "digest": digest, "first_day": first, "last_day": last, "full": full,
            "timings": timings, "database_size": size}


def ensure_logins(admin: psycopg.Connection, database: str) -> dict[str, tuple[str, str]]:
    """Tạo (hoặc đặt lại mật khẩu) user đăng nhập local cho từng role nhóm; trả role → (user, mật khẩu)."""
    created = {}
    for group, (login, _) in LOGINS.items():
        password = secrets.token_urlsafe(24)
        exists = admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        admin.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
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
    with connect(base, autocommit=True) as admin:
        if database_exists(admin, name):
            confirm(f"Database {name} đã có: setup sẽ XÓA và dựng lại từ đầu (mật khẩu user local cũng đổi).", name,
                    args.yes)
            drop_database(admin, name)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    print(f"[fleet-db] đã tạo database {name}; sinh + nạp dữ liệu (bộ đủ mất vài phút)…")
    result = build_database(with_database(base, name), first_day=args.slice_from, last_day=args.slice_to)
    with connect(base, autocommit=True) as admin:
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
        mismatch = compare_expected(result["digest"])
        if mismatch:
            print("[fleet-db] CẢNH BÁO: dữ liệu khác expected_dataset.json:\n  - " + "\n  - ".join(mismatch))
    print("[fleet-db] tiếp theo: npm run fleet:db:verify")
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
    """Chạy 002 (team AI) trong một transaction của verify: đồng hồ về real, bỏ trần data_end; ROLLBACK của 002 hoàn
    tác cả phần đặt lại này. Trả các NOTICE; lỗi kiểm tra → FleetDbError."""
    notices: list[str] = []
    conn.add_notice_handler(lambda diag: notices.append(diag.message_primary or ""))
    prelude = ("BEGIN; UPDATE sim.clock_control SET mode = 'real', data_end = NULL WHERE id; ")
    try:
        conn.execute(prelude + (SCHEMA_DIR / SMOKE_TEST).read_text(encoding="utf-8-sig"))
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
            for target in (denied, "raw.geo"):
                try:
                    conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(*target.split("."))))
                except psycopg.errors.InsufficientPrivilege:
                    continue
                raise FleetDbError(f"{group} đọc được {target} — phân quyền hỏng")
        lines.append(f"{group}: đọc {allowed}; bị từ chối {denied}, raw.geo")
    return lines


def clock_line(conn: psycopg.Connection) -> str:
    mode, now, raw, end, clamped, legacy, speed = conn.execute(
        "SELECT mode, sim_now AT TIME ZONE 'Asia/Ho_Chi_Minh', raw_now AT TIME ZONE 'Asia/Ho_Chi_Minh', "
        "data_end AT TIME ZONE 'Asia/Ho_Chi_Minh', clamped, legacy_frozen_at, speed FROM sim.clock_status()").fetchone()
    text = f"đồng hồ {mode}: sim_now {now:%Y-%m-%d %H:%M:%S} (giờ VN), hết dữ liệu {end:%Y-%m-%d %H:%M}"
    if speed:
        text += f", tua ×{speed:g}"
    if clamped:
        text += f" — ĐÃ CHẠM TRẦN DỮ LIỆU (giờ mô phỏng {raw:%Y-%m-%d %H:%M})"
    if legacy:
        text += " — sim.sim_clock.frozen_at đang đặt (ưu tiên hơn clock_control)"
    return text


def cmd_verify(args: argparse.Namespace) -> int:
    name = db_name()
    url = with_database(admin_url(), name)
    with connect(admin_url(), autocommit=True) as admin:
        if not database_exists(admin, name):
            raise FleetDbError(f"chưa có database {name}: chạy `npm run fleet:db:setup`")
    with connect(url, autocommit=True) as conn:
        info = conn.execute("SELECT kind, first_day, last_day, digest FROM sim.dataset_info WHERE id").fetchone()
        if info is None:
            raise FleetDbError(f"database {name} chưa nạp xong dữ liệu (không có sim.dataset_info): chạy lại setup")
        kind, first, last, loaded_digest = info
        for notice in run_smoke_test(conn):
            print(f"[fleet-db] 002: {notice}")
        digest = dataset_digest(conn)
        rows = sum(item["rows"] for item in digest["tables"].values())
        print(f"[fleet-db] dữ liệu {kind} {first}…{last}: {rows} dòng raw/derived, digest {digest['digest']}")
        for table, item in digest["tables"].items():
            print(f"[fleet-db]   {table}: {item['rows']}")
        problems = []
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
    parser = argparse.ArgumentParser(description="DB mock đội xe Green SM trên PostgreSQL local (Spec 028)")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup", help="tạo database, schema, dữ liệu, user đăng nhập local")
    setup.add_argument("--yes", action="store_true", help="không hỏi xác nhận khi database đã có")
    setup.add_argument("--slice-from", type=_day, help="chỉ sinh từ ngày này (YYYY-MM-DD)")
    setup.add_argument("--slice-to", type=_day, help="chỉ sinh tới ngày này (YYYY-MM-DD)")
    verify = commands.add_parser("verify", help="smoke test 002, digest, thử quyền, trạng thái đồng hồ")
    verify.add_argument("--write-expected", action="store_true",
                        help="ghi digest bộ đủ hiện tại vào expected_dataset.json (sau khi đổi bộ sinh)")
    reset = commands.add_parser("reset", help="xóa database + user đăng nhập local + credentials")
    reset.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    args = parser.parse_args(argv)
    try:
        return {"setup": cmd_setup, "verify": cmd_verify, "reset": cmd_reset}[args.command](args)
    except FleetDbError as error:
        print(f"[fleet-db] LỖI: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
