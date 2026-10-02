"""MCP server `fleet-db` (Spec 028 §3, Spec 035): đọc DB mock đội xe `fleet_mock` (PostgreSQL, bộ sinh v3) theo miền,
chỉ đọc view `api_*` — dữ liệu động (log, snapshot, phiên, lệnh, KPI, summary, kế hoạch). Danh mục ổn định (điểm, lịch
ngày, xe, trạm, cổng, quy tắc…) là Google Sheet trên Drive của org, không qua server này.

Mỗi miền có hai tool, mỗi tool kết nối DB bằng **user đăng nhập của role miền đó** (cô lập do PostgreSQL bảo đảm, không
chỉ do prompt hay code server):

| Miền | Role PostgreSQL | View |
| --- | --- | --- |
| `tinh_trang_xe` (A02) | `fleet_tool_a02` | `api_tinh_trang_xe.*` |
| `ha_tang_sac` (A03) | `fleet_tool_a03` | `api_ha_tang_sac.*` |
| `nhu_cau_khu_vuc` (A04) | `fleet_tool_a04` | `api_nhu_cau_khu_vuc.*` |
| `kpi` (A05) | `fleet_tool_a05` | `api_noti_bot.kpi_snapshot` |

- `describe_<miền>(view)`: view của miền — cột, kiểu, ý nghĩa (chú thích cột), cột thời gian, quy tắc nhả dữ liệu, số dòng
  thấy được tới `sim_now`, `sim_now` hiện tại, kèm `dictionary` = từ điển dữ liệu của miền (Markdown,
  `tools/fleet_db/dictionary/<miền>.md`, Spec 032 §4). Kết quả JSON vào context.
- `export_<miền>(view, time_from, time_to, filters, columns, limit)`: xuất CSV (dùng với binding `result: file`).
  `filters` là chuỗi JSON `{"cot": giá_trị | [giá_trị, …]}` (so sánh bằng / nằm trong, không SQL tự do). View lớn bắt buộc
  khung thời gian. Trần số dòng (`limit`, tối đa `MAX_ROWS`) và byte (`CAI_SANDBOX_MAX_FILE_BYTES`): vượt → cắt,
  `truncated: true` + gợi ý thu hẹp. Metadata (`sim_now`, `data_as_of`, `rows`, `truncated`, khung thời gian đã lọc…)
  đi trong `structuredContent`; cAI đưa vào tóm tắt file mà model thấy (`meta`).
- View ảo "trạng thái tại mốc" (`AsOfSpec`, không phải relation trong DB nên không cần `fleet:db:setup` lại):
  `vehicle_status_asof` của miền tình trạng xe — `export_tinh_trang_xe(view=vehicle_status_asof, time_to=<mốc>)` trả mỗi
  xe một dòng = lần đổi trạng thái gần nhất ≤ mốc trên **toàn lịch sử** `vehicle_status_log` (view nguồn vẫn áp
  available_at ≤ sim_now và quyền role miền). Tránh dựng trạng thái từ log trong một khung ngắn (mất xe đổi trạng thái
  lần cuối trước khung). `filters` áp lên trạng thái tại mốc.
- Thời gian: giờ Việt Nam. Timestamp trong CSV dạng ISO `YYYY-MM-DDTHH:MM:SS+07:00`.
- Lỗi đầu vào/DB → `isError` với `{"error": {"code", "message"}}` (mã: `unknown_view`, `time_window_required`,
  `invalid_time`, `invalid_filters`, `unknown_column`, `permission_denied`, `database_unavailable`, `query_timeout`,
  `query_failed`). `unknown_view` liệt kê view hợp lệ của miền, `unknown_column` liệt kê cột hợp lệ của view để model
  tự sửa.
- Xác thực: mọi request phải có `Authorization: Bearer <CAI_FLEET_DB_MCP_SHARED_TOKEN>`; chỉ lắng nghe loopback.
- Kết nối DB: `CAI_FLEET_DB_URL_A02|A03|A04|A05` từ môi trường, không có thì từ file credentials do
  `npm run fleet:db:setup` sinh (`CAI_FLEET_DB_CREDENTIALS_FILE`, mặc định `.local/fleet_db/credentials.env`). Server
  vẫn khởi động khi thiếu (liệt kê tool được); tool của miền thiếu URL trả `database_unavailable`.
- Nhật ký gọi tool cho quan sát (`tools/fleet_db/observe.py`): JSONL `CAI_FLEET_DB_CALL_LOG` (mặc định
  `.local/observations/fleet_db_calls.jsonl`; `off` để tắt): thời điểm, tool, args, số dòng/byte, truncated, sim_now,
  lỗi, thời lượng. Không ghi dữ liệu trả về. Tự TẮT khi `CAI_TRACING_ENABLED=true` (Spec 038: chi tiết lời gọi tool chỉ
  đi tới LangSmith, không có kho trace cục bộ mới); tracing tắt thì vẫn bật như trên.

Chạy: `npm run mcp:fleet-db` (= `uv run --directory backend python ../tools/mcp_fleet_db/server.py --port 8768`),
endpoint `http://127.0.0.1:8768/mcp`. Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import csv
import hmac
import io
import json
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any

import psycopg
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from psycopg import sql
from pydantic import Field
from starlette.responses import JSONResponse

REPO_ROOT = Path(__file__).resolve().parents[2]
# Từ điển dữ liệu theo miền (Spec 032 §4): `describe_<miền>` trả kèm.
DICTIONARY_DIR = REPO_ROOT / "tools" / "fleet_db" / "dictionary"
MCP_PATH = "/mcp"
DEFAULT_PORT = 8768
SHARED_TOKEN_ENV = "CAI_FLEET_DB_MCP_SHARED_TOKEN"
CREDENTIALS_ENV = "CAI_FLEET_DB_CREDENTIALS_FILE"
DEFAULT_CREDENTIALS = REPO_ROOT / ".local" / "fleet_db" / "credentials.env"
CALL_LOG_ENV = "CAI_FLEET_DB_CALL_LOG"
TRACING_ENABLED_ENV = "CAI_TRACING_ENABLED"
DEFAULT_CALL_LOG = REPO_ROOT / ".local" / "observations" / "fleet_db_calls.jsonl"
MAX_FILE_BYTES_ENV = "CAI_SANDBOX_MAX_FILE_BYTES"
DEFAULT_MAX_FILE_BYTES = 5_000_000
MAX_FILE_BYTES_CEILING = 50_000_000
MAX_ROWS = 200_000
STATEMENT_TIMEOUT_MS = 25_000
MAX_FILTER_KEYS = 20
MAX_FILTER_VALUES = 500
VN = timezone(timedelta(hours=7))
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
TRUNCATION_HINT = ("Kết quả bị cắt: thu hẹp time_from/time_to, thêm filters (ví dụ theo điểm hoặc khu vực) hoặc chọn ít "
                   "cột hơn rồi xuất lại.")
# Spec 052 A2: khóa trong `_meta` của kết quả MCP khai phiên bản dữ liệu — chỉ khi connector bảo đảm cùng args + cùng phiên
# bản → cùng kết quả (đồng hồ frozen: sim_now + digest bộ dữ liệu). cAI chỉ tái dùng kết quả trong một request khi có khóa.
DATA_VERSION_META_KEY = "data_version"


# ---------------------------------------------------------------------------------------------------------------------
# Danh mục view theo miền
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ViewSpec:
    name: str                       # schema.view
    time_column: str | None = None  # cột dùng cho time_from/time_to
    date_column: bool = False       # cột thời gian là date (ngày theo giờ VN) thay vì timestamptz
    window_required: bool = False   # view lớn: bắt buộc khung thời gian
    release: str = "Tĩnh: không lọc theo đồng hồ."

    @property
    def short(self) -> str:
        return self.name.split(".", 1)[1]


@dataclass(frozen=True)
class AsOfSpec:
    """View ảo "trạng thái tại mốc" (không phải relation trong DB, không cần dựng lại `fleet_mock`): mỗi giá trị của `key`
    một dòng = dòng mới nhất của view nguồn có cột thời gian ≤ mốc, xét **toàn lịch sử** (không cắt theo cửa sổ). Truy vấn
    chạy trên view `api_*` nguồn nên quy tắc nhả dữ liệu (available_at ≤ sim_now) và quyền của role miền vẫn do PostgreSQL
    áp. Mốc là `time_to`; trùng thời điểm thì dòng có `tiebreak` lớn nhất thắng (như job KPI: sự kiện ghi sau cùng)."""
    short: str
    source: str     # tên ngắn của view nguồn trong cùng miền
    key: str        # cột khóa: mỗi giá trị một dòng
    tiebreak: str   # cột phân thứ tự khi trùng thời điểm
    description: str


@dataclass(frozen=True)
class Domain:
    key: str
    agent: str
    role: str
    url_env: str
    views: tuple[ViewSpec, ...]
    as_of_views: tuple[AsOfSpec, ...] = ()


EVENT = "Chỉ dòng có available_at ≤ sim_now (sự kiện hệ thống đã biết; available_at > ts = dữ liệu trễ)."
VERSIONED = "Mỗi khóa lấy phiên bản mới nhất có available_at ≤ sim_now (cột cap_nhat_luc)."
AS_OF_RELEASE = ("Trạng thái tại mốc time_to: mỗi khóa lấy dòng mới nhất có cột thời gian ≤ mốc trên toàn lịch sử của "
                 "view nguồn, chỉ trong dữ liệu đã biết tới sim_now (available_at ≤ sim_now). Mốc chỉ có ngày = hết "
                 "ngày đó; mốc sau sim_now tính tại sim_now. Khóa chưa có dòng nào ≤ mốc thì không có trong kết quả. "
                 "Cột thời gian = lúc bắt đầu trạng thái đang có tại mốc.")
DOMAINS: dict[str, Domain] = {domain.key: domain for domain in (
    Domain("tinh_trang_xe", "A02 TINH_TRANG_XE", "fleet_tool_a02", "CAI_FLEET_DB_URL_A02", (
        ViewSpec("api_tinh_trang_xe.vehicle_status_log", "ts", window_required=True, release=EVENT),
        ViewSpec("api_tinh_trang_xe.vehicle_live_snapshot", "ts", window_required=True, release=EVENT),
        ViewSpec("api_tinh_trang_xe.bien_ban_giao_nhan", "ts_du_kien", release=(
            "Biên bản hiện khi tới ts_du_kien; ts_thuc_te, checklist_dat, loi_phat_hien sau sim_now để trống "
            "(chưa giao nhận).")),
        ViewSpec("api_tinh_trang_xe.lenh_sua_chua", "ts_vao", release=VERSIONED),
        ViewSpec("api_tinh_trang_xe.ton_kho_phu_tung", "cap_nhat_luc", release=VERSIONED),
        ViewSpec("api_tinh_trang_xe.maintenance_due", "as_of", release="Chỉ dòng có as_of ≤ sim_now (bảng tính sẵn)."),
    ), (
        AsOfSpec("vehicle_status_asof", "vehicle_status_log", "vehicle_id", "event_id", (
            "Trạng thái của từng xe tại một mốc (time_to): 1 dòng = 1 xe, là lần đổi trạng thái gần nhất ≤ mốc trên "
            "toàn lịch sử vehicle_status_log (gồm xe đổi trạng thái lần cuối từ nhiều ngày trước). Dùng cho câu hỏi "
            "\"tại mốc t\" (số xe theo trạng thái, tỷ lệ sẵn sàng) thay vì tự dựng từ log trong một khung ngắn.")),
    )),
    Domain("ha_tang_sac", "A03 HA_TANG_SAC", "fleet_tool_a03", "CAI_FLEET_DB_URL_A03", (
        ViewSpec("api_ha_tang_sac.cong_sac_status_log", "ts", release=EVENT + " Cổng chưa có dòng nào = hoạt động."),
        ViewSpec("api_ha_tang_sac.phien_sac", "ts_den", window_required=True, release=(
            "Phiên có ts_den ≤ sim_now; ts_bat_dau/ts_ket_thuc/ts_roi_tram sau sim_now và kwh khi chưa kết thúc để "
            "trống (phiên đang diễn ra).")),
        ViewSpec("api_ha_tang_sac.summary_tram_theo_gio", "ngay", date_column=True, window_required=True,
                 release="Chỉ giờ đã kết thúc (ngay + gio + 1 giờ ≤ sim_now)."),
        ViewSpec("api_ha_tang_sac.planning_capacity", "ngay", date_column=True,
                 release="Kế hoạch biết trước: luôn thấy, gồm các ngày tới."),
    )),
    Domain("nhu_cau_khu_vuc", "A04 NHU_CAU_KHU_VUC", "fleet_tool_a04", "CAI_FLEET_DB_URL_A04", (
        ViewSpec("api_nhu_cau_khu_vuc.nhu_cau_theo_gio", "ngay", date_column=True, window_required=True, release=(
            "Dự báo luôn thấy (cả ngày tương lai); so_chuyen_thuc_te, so_yeu_cau_that_bai chỉ có khi giờ đã kết thúc "
            "(trống = chưa biết, không phải 0).")),
        ViewSpec("api_nhu_cau_khu_vuc.tai_xe_san_sang", "ngay", date_column=True, window_required=True, release=(
            "Số đăng ký luôn thấy; so_tai_xe_thuc_te chỉ có khi ca đã kết thúc (ca đêm kết thúc 06:00 hôm sau).")),
        ViewSpec("api_nhu_cau_khu_vuc.ke_hoach_phan_bo"),
        ViewSpec("api_nhu_cau_khu_vuc.summary_cung_cau_ngay", "ngay", date_column=True, window_required=True,
                 release=("so_xe_can luôn thấy (cả ngày tương lai); so_tai_xe, so_chuyen, so_yeu_cau_that_bai, "
                          "ty_le_dap_ung chỉ có khi ca đã kết thúc.")),
    )),
    Domain("kpi", "A05 NOTI_BOT", "fleet_tool_a05", "CAI_FLEET_DB_URL_A05", (
        ViewSpec("api_noti_bot.kpi_snapshot", "ts", window_required=True,
                 release="Chỉ snapshot có ts ≤ sim_now (snapshot đầu mỗi ca: 06:00, 14:00, 22:00)."),
    )),
)}


class ToolError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------------------------------------------------
# Cấu hình
# ---------------------------------------------------------------------------------------------------------------------
def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
        if match and match.group(2):
            values[match.group(1)] = match.group(2).strip("'\"")
    return values


def urls_from_env() -> dict[str, str]:
    """URL kết nối theo miền: biến môi trường, không có thì file credentials của `fleet:db:setup`."""
    raw = os.environ.get(CREDENTIALS_ENV, "").strip()
    path = Path(raw) if raw else DEFAULT_CREDENTIALS
    file_values = read_env_file(path if path.is_absolute() else REPO_ROOT / path)
    urls = {}
    for domain in DOMAINS.values():
        value = os.environ.get(domain.url_env, "").strip() or file_values.get(domain.url_env, "")
        if value:
            urls[domain.key] = value
    return urls


def max_file_bytes_from_env() -> int:
    raw = os.environ.get(MAX_FILE_BYTES_ENV, "").strip()
    if not raw:
        return DEFAULT_MAX_FILE_BYTES
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{MAX_FILE_BYTES_ENV} phải là số nguyên dương, nhận {raw!r}") from None
    if not 0 < value <= MAX_FILE_BYTES_CEILING:
        raise ValueError(f"{MAX_FILE_BYTES_ENV} phải trong (0, {MAX_FILE_BYTES_CEILING}], nhận {value}")
    return value


class CallLog:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        if self.path is None:
            return
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")


def tracing_enabled_from_env() -> bool:
    """`CAI_TRACING_ENABLED` của cAI (Spec 038); `npm run dev:all` chuyển biến này cho server."""
    return os.environ.get(TRACING_ENABLED_ENV, "").strip().lower() in {"true", "1"}


def call_log_from_env() -> CallLog:
    raw = os.environ.get(CALL_LOG_ENV, "").strip()
    if raw.lower() in {"off", "0", "false", "none"} or tracing_enabled_from_env():
        return CallLog(None)
    path = Path(raw) if raw else DEFAULT_CALL_LOG
    return CallLog(path if path.is_absolute() else REPO_ROOT / path)


# ---------------------------------------------------------------------------------------------------------------------
# Tham số
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Moment:
    value: datetime
    date_only: bool


def parse_moment(text: str, field: str) -> Moment | None:
    """`YYYY-MM-DD`, `YYYY-MM-DD HH:MM[:SS]` hoặc ISO có offset; không offset = giờ Việt Nam."""
    raw = text.strip()
    if not raw:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            raise ToolError("invalid_time", f"{field} không phải ngày hợp lệ: {raw!r}") from None
        return Moment(datetime(day.year, day.month, day.day, tzinfo=VN), True)
    try:
        value = datetime.fromisoformat(raw.replace(" ", "T", 1).replace("Z", "+00:00"))
    except ValueError:
        raise ToolError("invalid_time", f"{field} phải dạng YYYY-MM-DD hoặc YYYY-MM-DD HH:MM (giờ VN), nhận {raw!r}") \
            from None
    return Moment(value if value.tzinfo else value.replace(tzinfo=VN), False)


def view_names(domain: Domain) -> str:
    """Tên ngắn mọi view gọi được của miền (view trong DB + view ảo trạng thái tại mốc)."""
    return ", ".join([spec.short for spec in domain.views] + [spec.short for spec in domain.as_of_views])


def resolve_view(domain: Domain, view: str) -> ViewSpec:
    wanted = view.strip()
    for spec in domain.views:
        if wanted in (spec.name, spec.short):
            return spec
    raise ToolError("unknown_view", f"view {wanted!r} không thuộc miền {domain.key}; view hợp lệ: "
                                    f"{view_names(domain)}")


def resolve_as_of(domain: Domain, view: str) -> AsOfSpec | None:
    wanted = view.strip()
    schema = domain.views[0].name.split(".", 1)[0] if domain.views else ""
    return next((spec for spec in domain.as_of_views if wanted in (spec.short, f"{schema}.{spec.short}")), None)


def parse_filters(raw: str | dict[str, Any] | None) -> dict[str, list[str] | None]:
    """Object (hoặc chuỗi JSON) `{"cot": giá_trị | [giá_trị, …] | null}` → cột → danh sách giá trị dạng chuỗi
    (None = IS NULL). Nhận cả object vì model hay gửi object thay cho chuỗi JSON lồng trong JSON."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    if isinstance(raw, dict):
        data: Any = raw
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise ToolError("invalid_filters", f"filters không phải JSON hợp lệ: {error.msg}") from None
    if not isinstance(data, dict):
        raise ToolError("invalid_filters", 'filters phải là object JSON, ví dụ {"diem_id": ["D01", "D02"]}')
    if len(data) > MAX_FILTER_KEYS:
        raise ToolError("invalid_filters", f"tối đa {MAX_FILTER_KEYS} cột trong filters")
    parsed: dict[str, list[str] | None] = {}
    for column, value in data.items():
        if value is None:
            parsed[column] = None
            continue
        values = value if isinstance(value, list) else [value]
        if not values or len(values) > MAX_FILTER_VALUES:
            raise ToolError("invalid_filters", f"filters.{column}: danh sách phải có 1–{MAX_FILTER_VALUES} giá trị")
        texts = []
        for item in values:
            if isinstance(item, bool):
                texts.append("true" if item else "false")
            elif isinstance(item, (str, int, float)):
                texts.append(str(item))
            else:
                raise ToolError("invalid_filters", f"filters.{column}: chỉ nhận chuỗi, số, true/false hoặc danh sách "
                                                   "của chúng (so sánh bằng / nằm trong)")
        parsed[column] = texts
    return parsed


def parse_columns(raw: str) -> list[str]:
    return [name.strip() for name in raw.split(",") if name.strip()]


# ---------------------------------------------------------------------------------------------------------------------
# Truy vấn
# ---------------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Column:
    name: str
    type: str
    comment: str | None


@dataclass(frozen=True)
class Clock:
    mode: str
    sim_now: datetime
    data_end: datetime | None
    clamped: bool
    dataset: dict[str, Any] | None

    def meta(self) -> dict[str, Any]:
        return {"sim_now": iso(self.sim_now), "clock_mode": self.mode,
                "data_end": iso(self.data_end) if self.data_end else None}

    def data_version(self) -> str | None:
        """Spec 052 A2: phiên bản dữ liệu tất định chỉ ở đồng hồ frozen (sim_now + digest bộ dữ liệu); accelerated/real
        thì dữ liệu "đến" giữa hai lời gọi → không khai (cAI không tái dùng)."""
        digest = (self.dataset or {}).get("digest")
        if self.mode != "frozen" or not digest:
            return None
        return f"{iso(self.sim_now)}|{digest}"

    def quality(self) -> tuple[str, list[str]]:
        if self.clamped:
            return "clock_at_data_end", [f"Đồng hồ mô phỏng đã chạm hết dữ liệu ({iso(self.data_end)}): bộ dữ liệu "
                                         "không có gì sau mốc này."]
        return "ok", []


def iso(value: datetime | None) -> str | None:
    return value.astimezone(VN).isoformat(timespec="seconds") if value else None


class Database:
    """Kết nối theo miền (user đăng nhập của role miền đó); mỗi lượt gọi một transaction chỉ đọc, REPEATABLE READ."""

    def __init__(self, urls: dict[str, str]) -> None:
        self.urls = dict(urls)

    def connect(self, domain: Domain) -> psycopg.Connection:
        url = self.urls.get(domain.key)
        if not url:
            raise ToolError("database_unavailable", f"chưa cấu hình kết nối DB cho miền {domain.key} ({domain.url_env}); "
                                                    "chạy `npm run fleet:db:setup`")
        try:
            conn = psycopg.connect(url, connect_timeout=5, autocommit=False)
        except psycopg.OperationalError:
            raise ToolError("database_unavailable", "không kết nối được DB mock đội xe (fleet_mock); "
                                                    "kiểm tra `npm run db:up` và `npm run fleet:db:setup`") from None
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        return conn


def _session(conn: psycopg.Connection) -> None:
    conn.execute(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
    conn.execute("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'")


def read_clock(conn: psycopg.Connection) -> Clock:
    mode, now, end, clamped = conn.execute(
        "SELECT mode, sim_now, data_end, clamped FROM sim.clock_status()").fetchone()
    info = conn.execute("SELECT kind, first_day, last_day, digest FROM sim.dataset_info WHERE id").fetchone()
    dataset = None
    if info:
        dataset = {"kind": info[0], "first_day": info[1].isoformat(), "last_day": info[2].isoformat(),
                   "digest": (info[3] or "")[:16]}
    return Clock(mode, now, end, clamped, dataset)


def view_columns(conn: psycopg.Connection, spec: ViewSpec) -> list[Column]:
    rows = conn.execute(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod), col_description(a.attrelid, a.attnum) "
        "FROM pg_attribute a WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped "
        "ORDER BY a.attnum", (spec.name,)).fetchall()
    return [Column(*row) for row in rows]


def _identifier(spec: ViewSpec) -> sql.Identifier:
    return sql.Identifier(*spec.name.split("."))


def _text_expr(column: Column) -> sql.Composable:
    """Giá trị dạng văn bản cho CSV (timestamp → ISO giờ VN); nguồn qua bí danh `v` để ORDER BY dùng giá trị gốc."""
    source, alias = sql.Identifier("v", column.name), sql.Identifier(column.name)
    if column.type == "timestamp with time zone":
        return sql.SQL("to_char({} AT TIME ZONE 'Asia/Ho_Chi_Minh', 'YYYY-MM-DD\"T\"HH24:MI:SS\"+07:00\"') AS {}").format(
            source, alias)
    return sql.SQL("{}::text AS {}").format(source, alias)


def time_conditions(spec: ViewSpec, start: Moment | None, end: Moment | None) -> tuple[list[sql.Composable], list[Any],
                                                                                         dict[str, Any]]:
    """Điều kiện khung thời gian: ngày trọn vẹn khi chỉ có ngày; mốc có giờ thì tính cả mốc cuối (≤)."""
    if spec.time_column is None:
        return [], [], {}
    column = sql.Identifier("v", spec.time_column)
    conditions: list[sql.Composable] = []
    params: list[Any] = []
    applied: dict[str, Any] = {"column": spec.time_column}
    if spec.date_column:
        if start:
            conditions.append(sql.SQL("{} >= %s").format(column))
            params.append(start.value.astimezone(VN).date())
            applied["from"] = params[-1].isoformat()
        if end:
            conditions.append(sql.SQL("{} <= %s").format(column))
            params.append(end.value.astimezone(VN).date())
            applied["to"] = params[-1].isoformat()
        return conditions, params, applied
    if start:
        conditions.append(sql.SQL("{} >= %s").format(column))
        params.append(start.value)
        applied["from"] = iso(start.value)
    if end:
        if end.date_only:
            conditions.append(sql.SQL("{} < %s").format(column))
            params.append(end.value + timedelta(days=1))
            applied["to_exclusive"] = iso(params[-1])
        else:
            conditions.append(sql.SQL("{} <= %s").format(column))
            params.append(end.value)
            applied["to"] = iso(end.value)
    return conditions, params, applied


def filter_conditions(filters: dict[str, list[str] | None], columns: dict[str, Column], view: str = "") -> tuple[
        list[sql.Composable], list[Any]]:
    conditions: list[sql.Composable] = []
    params: list[Any] = []
    for name, values in filters.items():
        column = columns.get(name)
        if column is None:
            where = f"view {view}" if view else "view"
            raise ToolError("unknown_column", f"filters: {where} không có cột {name!r}; cột hợp lệ: "
                                              f"{', '.join(columns)}")
        if column.type.endswith("[]"):
            raise ToolError("invalid_filters", f"filters: không lọc được cột mảng {name!r}")
        if values is None:
            conditions.append(sql.SQL("{} IS NULL").format(sql.Identifier("v", name)))
            continue
        # Kiểu lấy từ catalog PostgreSQL (không phải đầu vào người gọi): so sánh bằng/nằm trong đúng kiểu cột.
        conditions.append(sql.SQL("{} = ANY(CAST(%s AS " + column.type + "[]))").format(sql.Identifier("v", name)))
        params.append(values)
    return conditions, params


def _db_error(error: psycopg.Error) -> ToolError:
    if isinstance(error, psycopg.errors.InsufficientPrivilege):
        return ToolError("permission_denied", "PostgreSQL từ chối quyền đọc (role của miền không được đọc view này)")
    if isinstance(error, psycopg.errors.QueryCanceled):
        return ToolError("query_timeout", f"truy vấn quá {STATEMENT_TIMEOUT_MS // 1000} giây; thu hẹp khung thời gian "
                                          "hoặc thêm filters")
    if isinstance(error, (psycopg.errors.InvalidTextRepresentation, psycopg.errors.InvalidDatetimeFormat,
                          psycopg.errors.DatetimeFieldOverflow, psycopg.errors.NumericValueOutOfRange)):
        return ToolError("invalid_filters", "giá trị trong filters không đúng kiểu cột")
    if isinstance(error, psycopg.OperationalError):
        return ToolError("database_unavailable", "mất kết nối DB mock đội xe")
    return ToolError("query_failed", f"truy vấn lỗi ({type(error).__name__})")


def _key_scan(spec: AsOfSpec, source: ViewSpec) -> sql.Composable:
    """CTE `k(id)`: các giá trị khóa khác nhau của view nguồn, quét nhảy theo index (vehicle_id, ts, …) thay vì sắp
    xếp cả bảng — vài chục ms trên bộ đủ ~1,3 triệu dòng."""
    key = sql.Identifier("s", spec.key)
    return sql.SQL(
        "WITH RECURSIVE k(id) AS ((SELECT {key} FROM {src} AS s ORDER BY {key} LIMIT 1) UNION ALL "
        "SELECT (SELECT {key} FROM {src} AS s WHERE {key} > k.id ORDER BY {key} LIMIT 1) FROM k WHERE k.id IS NOT NULL)"
    ).format(key=key, src=_identifier(source))


def describe(db: Database, domain: Domain, view: str = "") -> dict[str, Any]:
    wanted = view.strip()
    as_of = resolve_as_of(domain, wanted) if wanted else None
    if as_of is not None:
        specs, as_of_specs = [], [as_of]
    elif wanted:
        specs, as_of_specs = [resolve_view(domain, wanted)], []
    else:
        specs, as_of_specs = list(domain.views), list(domain.as_of_views)
    detailed = bool(wanted) or len(specs) + len(as_of_specs) == 1

    def columns_of(columns: list[Column]) -> list[Any]:
        if detailed:
            return [{"name": c.name, "type": c.type, "comment": c.comment} for c in columns]
        return [f"{c.name} ({c.type})" for c in columns]

    with db.connect(domain) as conn:
        try:
            with conn.transaction():
                _session(conn)
                clock = read_clock(conn)
                items = []
                for spec in specs:
                    columns = view_columns(conn, spec)
                    rows = conn.execute(sql.SQL("SELECT count(*) FROM {}").format(_identifier(spec))).fetchone()[0]
                    comment = conn.execute("SELECT obj_description(%s::regclass, 'pg_class')", (spec.name,)).fetchone()[0]
                    items.append({"view": spec.short, "description": comment, "release": spec.release,
                                  "time_column": spec.time_column, "window_required": spec.window_required,
                                  "rows_visible": rows, "columns": columns_of(columns)})
                for spec in as_of_specs:
                    source = resolve_view(domain, spec.source)
                    keys = conn.execute(sql.SQL("{} SELECT count(id) FROM k").format(_key_scan(spec, source))).fetchone()[0]
                    items.append({"view": spec.short, "description": spec.description, "release": AS_OF_RELEASE,
                                  "time_column": source.time_column, "window_required": False,
                                  "as_of": {"source_view": source.short, "key": spec.key, "moment": "time_to"},
                                  "rows_visible": keys, "columns": columns_of(view_columns(conn, source))})
        except psycopg.Error as error:
            raise _db_error(error) from None
    quality, limitations = clock.quality()
    hint = None if detailed else (
        f"Ý nghĩa từng cột: describe_{domain.key}(view=...) cho từng view trước lần export đầu tiên của view đó. Xuất "
        f"dữ liệu: export_{domain.key}." + (
            f" Trạng thái tại một mốc: export_{domain.key}(view={domain.as_of_views[0].short}, time_to=<mốc>)."
            if domain.as_of_views else ""))
    dictionary = domain_dictionary(domain.key)
    return {"connector": "fleet-db", "domain": domain.key, **clock.meta(), "quality_flag": quality,
            "limitations": limitations, "dataset": clock.dataset, "views": items,
            **({"hint": hint} if hint else {}), **({"dictionary": dictionary} if dictionary else {})}


def describe_data_version(payload: dict[str, Any]) -> str | None:
    """Spec 052 A2: phiên bản dữ liệu của kết quả describe (cùng quy tắc `Clock.data_version`): describe tất định theo
    (view, sim_now, digest bộ dữ liệu) — khóa/cột theo thứ tự cố định của view, không có giá trị theo thời gian thực."""
    digest = (payload.get("dataset") or {}).get("digest")
    if payload.get("clock_mode") != "frozen" or not digest or not payload.get("sim_now"):
        return None
    return f"{payload['sim_now']}|{digest}"


def domain_dictionary(key: str) -> str | None:
    """Từ điển dữ liệu của miền (Spec 032 §4, `tools/fleet_db/dictionary/<miền>.md`, bỏ chú thích HTML đầu file): view,
    cột, cột thời gian, thời điểm công bố — đi theo connector, không nằm trong Template."""
    path = DICTIONARY_DIR / f"{key}.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    return re.sub(r"^\s*<!--.*?-->\s*", "", text, count=1, flags=re.DOTALL).strip()


@dataclass
class Export:
    csv_text: str
    meta: dict[str, Any]
    data_version: str | None = None


@dataclass
class _Csv:
    text: str
    rows: int
    truncated: bool
    reason: str | None
    latest: str | None


def _chosen_columns(spec_short: str, available: dict[str, Column], columns: str) -> list[Column]:
    chosen_names = parse_columns(columns) or list(available)
    unknown = [name for name in chosen_names if name not in available]
    if unknown:
        raise ToolError("unknown_column", f"view {spec_short} không có cột {', '.join(unknown)}; cột hợp lệ: "
                                          f"{', '.join(available)}")
    return [available[name] for name in dict.fromkeys(chosen_names)]


def _row_limit(limit: int) -> int:
    row_limit = limit if limit else MAX_ROWS
    if not 0 < row_limit <= MAX_ROWS:
        raise ToolError("invalid_filters", f"limit phải trong 1–{MAX_ROWS}")
    return row_limit


def _stream_csv(conn: psycopg.Connection, query: sql.Composable, params: list[Any], chosen: list[Column], *,
                row_limit: int, max_bytes: int, time_column: str | None, cutoff: str,
                extra: list[tuple[str, str]] = ()) -> _Csv:
    """Chạy truy vấn bằng cursor phía server, ghi CSV tới trần dòng/byte; `latest` = mốc lớn nhất ≤ cutoff. `extra`: cột
    hằng (tên, giá trị) thêm cuối mọi dòng (Spec 052 A1: mốc/khung đã áp), bỏ cột trùng tên cột của view."""
    extra = [(name, value) for name, value in extra if name not in {column.name for column in chosen}]
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerow([column.name for column in chosen] + [name for name, _ in extra])
    size = len(buffer.getvalue().encode("utf-8"))
    rows, truncated, reason = 0, False, None
    time_index = next((i for i, c in enumerate(chosen) if c.name == time_column), None)
    latest: str | None = None
    line = io.StringIO()
    line_writer = csv.writer(line, lineterminator="\n")
    with conn.cursor(name="fleet_export") as cur:
        cur.itersize = 2000
        cur.execute(query, params)
        for row in cur:
            if rows == row_limit:
                truncated, reason = True, "row_limit"
                break
            line.seek(0)
            line.truncate()
            line_writer.writerow([*row, *(value for _, value in extra)] if extra else row)  # None → ô trống
            text = line.getvalue()
            encoded = len(text) if text.isascii() else len(text.encode("utf-8"))
            if size + encoded > max_bytes:
                truncated, reason = True, "byte_limit"
                break
            buffer.write(text)
            size += encoded
            rows += 1
            if time_index is not None and row[time_index] is not None and row[time_index] <= cutoff:
                latest = max(latest or row[time_index], row[time_index])
    return _Csv(buffer.getvalue(), rows, truncated, reason, latest)


def export(db: Database, domain: Domain, view: str, time_from: str = "", time_to: str = "",
           filters: str | dict[str, Any] | None = "",
           columns: str = "", limit: int = 0, max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> Export:
    as_of = resolve_as_of(domain, view)
    if as_of is not None:
        return export_as_of(db, domain, as_of, time_from, time_to, filters, columns, limit, max_bytes)
    spec = resolve_view(domain, view)
    start, end = parse_moment(time_from, "time_from"), parse_moment(time_to, "time_to")
    notes: list[str] = []
    if spec.time_column is None and (start or end):
        notes.append("View tĩnh: bỏ qua time_from/time_to.")
        start = end = None
    if spec.window_required and not (start and end):
        raise ToolError("time_window_required", f"view {spec.short} lớn: bắt buộc time_from và time_to "
                                                f"(lọc theo {spec.time_column})")
    if start and end and start.value > end.value:
        raise ToolError("invalid_time", "time_from phải trước time_to")
    wanted_filters = parse_filters(filters)
    row_limit = _row_limit(limit)
    with db.connect(domain) as conn:
        try:
            with conn.transaction():
                _session(conn)
                clock = read_clock(conn)
                available = {column.name: column for column in view_columns(conn, spec)}
                chosen = _chosen_columns(spec.short, available, columns)
                time_sql, time_params, applied = time_conditions(spec, start, end)
                filter_sql, filter_params = filter_conditions(wanted_filters, available, spec.short)
                where = time_sql + filter_sql
                order = ([sql.Identifier("v", spec.time_column)] if spec.time_column else []) + [
                    sql.Identifier("v", column.name) for column in chosen]
                query = sql.SQL("SELECT {} FROM {} AS v{} ORDER BY {} LIMIT {}").format(
                    sql.SQL(", ").join(_text_expr(column) for column in chosen), _identifier(spec),
                    sql.SQL(" WHERE ") + sql.SQL(" AND ").join(where) if where else sql.SQL(""),
                    sql.SQL(", ").join(order), sql.Literal(row_limit + 1))
                cutoff = (clock.sim_now.astimezone(VN).date().isoformat() if spec.date_column else iso(clock.sim_now))
                # Spec 052 A1: view có khung thời gian mang khung đã áp ở mọi dòng (file tự mô tả, không đoán theo tên).
                window = ([("time_from", applied.get("from") or ""),
                           ("time_to", applied.get("to") or applied.get("to_exclusive") or "")]
                          if spec.time_column else [])
                result = _stream_csv(conn, query, time_params + filter_params, chosen, row_limit=row_limit,
                                     max_bytes=max_bytes, time_column=spec.time_column, cutoff=cutoff, extra=window)
        except psycopg.Error as error:
            raise _db_error(error) from None
    quality, limitations = clock.quality()
    if end and not spec.date_column and end.value + timedelta(days=1 if end.date_only else 0) > clock.sim_now:
        limitations.append("Khung thời gian vượt sim_now: phần sau sim_now chưa có dữ liệu.")
    elif end and spec.date_column and end.value.date() >= clock.sim_now.astimezone(VN).date():
        limitations.append("Khung có ngày từ ngày của sim_now trở đi: số thực tế của giờ/ca chưa kết thúc để trống "
                           "(chưa biết, không phải 0).")
    if result.truncated:
        limitations.append(TRUNCATION_HINT)
    meta = {"connector": "fleet-db", "domain": domain.key, "view": spec.name, **clock.meta(),
            "data_as_of": result.latest, "rows": result.rows, "truncated": result.truncated,
            **({"truncated_reason": result.reason} if result.reason else {}),
            "time_filter": applied or None, "filters": wanted_filters or None, "release": spec.release,
            "quality_flag": quality, "limitations": limitations + notes, "dataset": clock.dataset}
    return Export(result.text, meta, clock.data_version())


def export_as_of(db: Database, domain: Domain, spec: AsOfSpec, time_from: str = "", time_to: str = "",
                 filters: str | dict[str, Any] | None = "", columns: str = "", limit: int = 0,
                 max_bytes: int = DEFAULT_MAX_FILE_BYTES) -> Export:
    """View ảo trạng thái tại mốc (`AsOfSpec`): mỗi khóa một dòng, dòng mới nhất ≤ mốc trên toàn lịch sử của view nguồn.
    `filters` áp lên trạng thái tại mốc (lọc `trang_thai` = khóa đang ở trạng thái đó tại mốc), không áp lên log."""
    source = resolve_view(domain, spec.source)
    moment = parse_moment(time_to, "time_to")
    if moment is None:
        raise ToolError("time_window_required", f"view {spec.short}: bắt buộc time_to = mốc cần trạng thái "
                                                "(YYYY-MM-DD HH:MM giờ VN; chỉ có ngày = hết ngày đó)")
    notes = ["time_from bỏ qua: trạng thái tại mốc xét toàn lịch sử."] if time_from.strip() else []
    wanted_filters = parse_filters(filters)
    row_limit = _row_limit(limit)
    with db.connect(domain) as conn:
        try:
            with conn.transaction():
                _session(conn)
                clock = read_clock(conn)
                # Mốc chỉ có ngày = hết ngày đó (như time_to của view thường); không vượt sim_now (sau đó chưa có gì).
                requested = moment.value + timedelta(days=1) if moment.date_only else moment.value
                exclusive = moment.date_only
                if requested > clock.sim_now:
                    notes.append(f"Mốc {iso(requested)} sau sim_now: trạng thái tính tại sim_now ({iso(clock.sim_now)}).")
                    requested, exclusive = clock.sim_now, False
                available = {column.name: column for column in view_columns(conn, source)}
                chosen = _chosen_columns(spec.short, available, columns)
                filter_sql, filter_params = filter_conditions(wanted_filters, available, spec.short)
                time_col = sql.Identifier("s", source.time_column)
                latest_row = sql.SQL(
                    "SELECT s.* FROM {src} AS s WHERE {key} = k.id AND {time} " + ("<" if exclusive else "<=")
                    + " %s ORDER BY {time} DESC, {tie} DESC LIMIT 1").format(
                    src=_identifier(source), key=sql.Identifier("s", spec.key), time=time_col,
                    tie=sql.Identifier("s", spec.tiebreak))
                where = [sql.SQL("k.id IS NOT NULL")] + filter_sql
                query = sql.SQL("{} SELECT {} FROM k CROSS JOIN LATERAL ({}) AS v WHERE {} ORDER BY {} LIMIT {}").format(
                    _key_scan(spec, source), sql.SQL(", ").join(_text_expr(column) for column in chosen), latest_row,
                    sql.SQL(" AND ").join(where), sql.Identifier("v", spec.key), sql.Literal(row_limit + 1))
                # Spec 052 A1: mốc đã áp (sau khi kẹp theo sim_now) ở mọi dòng.
                result = _stream_csv(conn, query, [requested] + filter_params, chosen, row_limit=row_limit,
                                     max_bytes=max_bytes, time_column=source.time_column, cutoff=iso(clock.sim_now),
                                     extra=[("as_of", iso(requested))])
        except psycopg.Error as error:
            raise _db_error(error) from None
    quality, limitations = clock.quality()
    if result.truncated:
        limitations.append(TRUNCATION_HINT)
    applied = {"column": source.time_column, ("as_of_exclusive" if exclusive else "as_of"): iso(requested)}
    meta = {"connector": "fleet-db", "domain": domain.key, "view": spec.short, "source_view": source.name,
            **clock.meta(), "as_of": iso(requested), "data_as_of": result.latest, "rows": result.rows,
            "truncated": result.truncated, **({"truncated_reason": result.reason} if result.reason else {}),
            "time_filter": applied, "filters": wanted_filters or None, "release": AS_OF_RELEASE,
            "quality_flag": quality, "limitations": limitations + notes, "dataset": clock.dataset}
    return Export(result.text, meta, clock.data_version())


# ---------------------------------------------------------------------------------------------------------------------
# MCP
# ---------------------------------------------------------------------------------------------------------------------
def _error_result(error: ToolError) -> CallToolResult:
    body = json.dumps({"error": {"code": error.code, "message": error.message}}, ensure_ascii=False)
    return CallToolResult(content=[TextContent(type="text", text=body)], isError=True)


def build_server(db: Database, *, max_bytes: int = DEFAULT_MAX_FILE_BYTES, log: CallLog | None = None) -> MCPServer:
    server = MCPServer(name="cai-fleet-db", version="1.0.0", log_level="WARNING")
    log = log or CallLog(None)

    def run(tool: str, args: dict[str, Any], fn: Callable[[], CallToolResult]) -> CallToolResult:
        started = time.perf_counter()
        record: dict[str, Any] = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "tool": tool,
                                  "args": args}
        try:
            result = fn()
            meta = result.structured_content or {}
            record.update(status="ok", rows=meta.get("rows"), truncated=meta.get("truncated"),
                          sim_now=meta.get("sim_now"), chars=sum(len(c.text) for c in result.content))
        except ToolError as error:
            result = _error_result(error)
            record.update(status="error", error=error.code)
        record["duration_ms"] = int((time.perf_counter() - started) * 1000)
        log.write(record)
        return result

    def add_domain(domain: Domain) -> None:
        # Chuỗi view trong mô tả tham số `view` chỉ gồm view trong DB: mô tả tham số nằm trong inputSchema mà cAI pin
        # digest (đổi = tool_drift tới khi seed lại Template). View ảo trạng thái tại mốc nêu ở mô tả tool và describe.
        views = ", ".join(spec.short for spec in domain.views)
        required = ", ".join(spec.short for spec in domain.views if spec.window_required) or "không có"
        as_of_note = "".join(
            f" View ảo {spec.short} (không cần time_from): trạng thái mỗi {spec.key} tại mốc time_to, tính trên toàn "
            f"lịch sử {spec.source}." for spec in domain.as_of_views)

        def describe_tool(view: Annotated[str, Field(max_length=80, description=(
                "Tùy chọn: tên một view để xem đủ ý nghĩa từng cột; bỏ trống = mọi view của miền"))] = "",
                          ) -> CallToolResult:
            def call() -> CallToolResult:
                payload = describe(db, domain, view or "")
                version = describe_data_version(payload)
                return CallToolResult(content=[TextContent(type="text", text=json.dumps(
                    payload, ensure_ascii=False, default=str))],
                    **({"_meta": {DATA_VERSION_META_KEY: version}} if version else {}))
            return run(f"describe_{domain.key}", {"view": view}, call)

        def export_tool(
            view: Annotated[str, Field(min_length=1, max_length=80, description=f"View của miền: {views}")],
            time_from: Annotated[str, Field(max_length=40, description=(
                "Đầu khung (giờ VN): YYYY-MM-DD hoặc YYYY-MM-DD HH:MM; bắt buộc với view lớn"))] = "",
            time_to: Annotated[str, Field(max_length=40, description=(
                "Cuối khung (giờ VN): YYYY-MM-DD = hết ngày đó; YYYY-MM-DD HH:MM = tính cả mốc đó"))] = "",
            filters: Annotated[str, Field(max_length=4000, description=(
                'Tùy chọn, chuỗi JSON so sánh bằng/nằm trong: {"cot": giá_trị | [giá_trị, ...]}, '
                'ví dụ {"diem_id": ["D01", "D02"]}'))] = "",
            columns: Annotated[str, Field(max_length=1000, description=(
                "Tùy chọn: tên cột cách nhau dấu phẩy; bỏ trống = mọi cột"))] = "",
            limit: Annotated[int, Field(ge=0, le=MAX_ROWS, description=(
                f"Tùy chọn: số dòng tối đa (mặc định và tối đa {MAX_ROWS})"))] = 0,
        ) -> CallToolResult:
            args = {"view": view, "time_from": time_from, "time_to": time_to, "filters": filters, "columns": columns,
                    "limit": limit}

            def call() -> CallToolResult:
                result = export(db, domain, view, time_from, time_to, filters, columns, limit, max_bytes)
                return CallToolResult(content=[TextContent(type="text", text=result.csv_text)],
                                      structuredContent=result.meta,
                                      **({"_meta": {DATA_VERSION_META_KEY: result.data_version}}
                                         if result.data_version else {}))
            return run(f"export_{domain.key}", args, call)

        server.tool(name=f"describe_{domain.key}", description=(
            f"{domain.agent}. Danh mục dữ liệu miền {domain.key} trong DB mock đội xe: mỗi view có cột, kiểu, ý nghĩa, "
            f"cột thời gian, quy tắc nhả dữ liệu theo đồng hồ mô phỏng, số dòng thấy được tới sim_now; kèm sim_now hiện "
            f"tại và từ điển dữ liệu của miền (dictionary). Xem cột của từng view trước lần export đầu tiên của view đó "
            f"(không tham số: cột mọi view; view=...: ý nghĩa từng cột). View: {view_names(domain)}."),
            annotations=READ_ONLY)(describe_tool)
        server.tool(name=f"export_{domain.key}", description=(
            f"{domain.agent}. Xuất một view của miền {domain.key} dạng CSV (dùng với result: file để tính trong sandbox; "
            f"timestamp ISO giờ VN). Chỉ dữ liệu đã có tới sim_now. View bắt buộc time_from/time_to: {required}. "
            f"Kèm metadata: sim_now, data_as_of, rows, truncated (vượt trần dòng/byte → cắt, cần thu hẹp).{as_of_note} "
            f"Cột sai → lỗi unknown_column kèm danh sách cột hợp lệ."),
            annotations=READ_ONLY)(export_tool)

    for domain in DOMAINS.values():
        add_domain(domain)
    _flatten_schemas(server)
    return server


def _flatten_schemas(server: MCPServer) -> None:
    """Bỏ `default` khỏi inputSchema (cAI chỉ nhận tập con không `default`); tham số tùy chọn vẫn không bắt buộc."""
    for tool in server._tool_manager.list_tools():  # noqa: SLF001 — SDK không có API công khai để sửa schema
        for spec in tool.parameters.get("properties", {}).values():
            spec.pop("default", None)


class BearerGuard:
    """ASGI: mọi request HTTP phải mang đúng bearer token chia sẻ (so sánh hằng thời gian)."""

    def __init__(self, app: Any, token: str) -> None:
        if not token:
            raise ValueError("thiếu token chia sẻ")
        self.app = app
        self._expected = f"Bearer {token}".encode("utf-8")

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        if not hmac.compare_digest(headers.get(b"authorization", b""), self._expected):
            await JSONResponse({"error": {"code": "unauthorized", "message": "thiếu hoặc sai bearer token"}},
                               status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def build_app(db: Database, token: str, *, max_bytes: int = DEFAULT_MAX_FILE_BYTES, log: CallLog | None = None):
    # Stateless + JSON response như các MCP server khác trong repo: mỗi request độc lập.
    app = build_server(db, max_bytes=max_bytes, log=log).streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True, host="127.0.0.1")
    return BearerGuard(app, token)


class FleetDbServer:
    """Chạy server trong thread (test); `url` là endpoint MCP. `urls` = URL kết nối theo miền."""

    def __init__(self, port: int = 0, *, token: str, urls: dict[str, str], max_bytes: int = DEFAULT_MAX_FILE_BYTES,
                 call_log: Path | None = None) -> None:
        if not token:
            raise RuntimeError(f"cần token chia sẻ ({SHARED_TOKEN_ENV})")
        self.token = token
        self.db = Database(urls)
        app = build_app(self.db, token, max_bytes=max_bytes, log=CallLog(call_log))
        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                                     lifespan="on"))
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def start(self, timeout: float = 15.0) -> "FleetDbServer":
        self._thread = threading.Thread(target=self._server.run, name="mcp-fleet-db", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("MCP server fleet-db không khởi động được")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(port: int = 0, **kwargs: Any) -> FleetDbServer:
    return FleetDbServer(port, **kwargs).start()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="MCP server fleet-db (DB mock đội xe Green SM, chỉ đọc) cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Server chỉ lắng nghe trên loopback")
    token = os.environ.get(SHARED_TOKEN_ENV, "").strip()
    if not token:
        raise SystemExit(f"Thiếu {SHARED_TOKEN_ENV} (token chia sẻ với cAI; đặt cùng giá trị trong .env)")
    try:
        max_bytes = max_file_bytes_from_env()
    except ValueError as error:
        raise SystemExit(f"[mcp-fleet-db] {error}") from None
    urls = urls_from_env()
    missing = [domain.key for domain in DOMAINS.values() if domain.key not in urls]
    if missing:
        print(f"[mcp-fleet-db] cảnh báo: chưa có URL DB cho miền {', '.join(missing)} — chạy `npm run fleet:db:setup` "
              "(tool của các miền này trả database_unavailable)", file=sys.stderr)
    log = call_log_from_env()
    if log.path:
        print(f"[mcp-fleet-db] nhật ký gọi tool: {log.path}", file=sys.stderr)
    elif tracing_enabled_from_env():
        print("[mcp-fleet-db] nhật ký gọi tool TẮT vì CAI_TRACING_ENABLED=true (lời gọi tool xem trong LangSmith)",
              file=sys.stderr)
    print(f"[mcp-fleet-db] miền có kết nối: {', '.join(sorted(urls)) or 'không có'}; trần file {max_bytes} byte",
          file=sys.stderr)
    uvicorn.run(build_app(Database(urls), token, max_bytes=max_bytes, log=log), host=args.host, port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
