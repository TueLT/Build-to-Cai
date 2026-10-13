"""MCP server `fleet-db` (Spec 028 §3, Spec 035): đọc DB mock đội xe `fleet_mock` (PostgreSQL, bộ sinh v3) theo miền,
chỉ đọc view `api_*` — dữ liệu động (log, snapshot, phiên, lệnh, KPI, summary, kế hoạch). Danh mục ổn định (điểm, lịch
ngày, xe, trạm, cổng, quy tắc…) là Google Sheet trên Drive của org, không qua server này.

Mỗi miền có hai tool (cộng tool chỉ số, xem dưới), mỗi tool kết nối DB bằng **user đăng nhập của role miền đó** (cô lập do PostgreSQL bảo đảm, không
chỉ do prompt hay code server):

| Miền | Tên trong tool (Spec 063) | Role PostgreSQL | View |
| --- | --- | --- | --- |
| `tinh_trang_xe` (A02) | `vehicles` | `fleet_tool_a02` | `api_tinh_trang_xe.*` |
| `ha_tang_sac` (A03) | `charging` | `fleet_tool_a03` | `api_ha_tang_sac.*` |
| `nhu_cau_khu_vuc` (A04) | `demand` | `fleet_tool_a04` | `api_nhu_cau_khu_vuc.*` |
| `kpi` (A05) | `kpi` | `fleet_tool_a05` | `api_noti_bot.kpi_snapshot` |

- `fleet_describe_<miền>(view)`: view của miền — cột, kiểu, ý nghĩa (chú thích cột), cột thời gian, quy tắc nhả dữ liệu, số dòng
  thấy được tới `sim_now`, `sim_now` hiện tại, kèm `dictionary` = từ điển dữ liệu của miền (Markdown,
  `tools/fleet_db/dictionary/<miền>.md`, Spec 032 §4). Kết quả JSON vào context.
- `fleet_export_<miền>(view, time_from, time_to, filters, columns, limit)`: xuất CSV (dùng với binding `result: file`).
  `filters` là chuỗi JSON `{"cot": giá_trị | [giá_trị, …]}` (so sánh bằng / nằm trong, không SQL tự do). View lớn bắt buộc
  khung thời gian. Trần số dòng (`limit`, tối đa `MAX_ROWS`) và byte (`CAI_SANDBOX_MAX_FILE_BYTES`): vượt → cắt,
  `truncated: true` + gợi ý thu hẹp. Metadata (`sim_now`, `data_as_of`, `rows`, `truncated`, khung thời gian đã lọc…)
  đi trong `structuredContent`; cAI đưa vào tóm tắt file mà model thấy (`meta`).
- View ảo "trạng thái tại mốc" (`AsOfSpec`, không phải relation trong DB nên không cần `fleet:db:setup` lại):
  `vehicle_status_asof` của miền tình trạng xe — `fleet_export_vehicles(view=vehicle_status_asof, time_to=<mốc>)` trả mỗi
  xe một dòng = lần đổi trạng thái gần nhất ≤ mốc trên **toàn lịch sử** `vehicle_status_log` (view nguồn vẫn áp
  available_at ≤ sim_now và quyền role miền). Tránh dựng trạng thái từ log trong một khung ngắn (mất xe đổi trạng thái
  lần cuối trước khung). `filters` áp lên trạng thái tại mốc.
- Tool chỉ số (Spec 028, bổ sung 07/10/2026): `fleet_get_readiness`, `fleet_list_unready_vehicles` (A02),
  `fleet_get_station_metrics` (A03), `fleet_get_demand_fulfillment` (A04) — một lời gọi trả JSON nhỏ (tử số, mẫu số,
  công thức, mốc, `sim_now`, `data_as_of`) cho chỉ số hay hỏi, định nghĩa trùng skill `computing-*-metrics` của
  Template; chạy bằng role của miền như describe/export. Câu hỏi
  khác vẫn export + sandbox.
- Tool dashboard (Spec 067 §2, sửa 13/10/2026): `fleet_get_dashboard(ngay)` (miền kpi, role `fleet_tool_a05`) — một lời
  gọi đọc `kpi_snapshot` lúc 06:00 của ngày + 7 ngày trước, trả **spec dashboard** đúng schema `build_dashboard.py`
  (skill building-dashboards của Template) làm nội dung (dùng với `result: file`: sandbox đọc nguyên văn, model không gõ
  lại số) và mốc + số chính trong `structuredContent`. Toàn đội = cộng cấp điểm, tỷ lệ tính lại từ tử số, mẫu số.
- Thời gian: giờ Việt Nam. Timestamp trong CSV dạng ISO `YYYY-MM-DDTHH:MM:SS+07:00`.
- Lỗi đầu vào/DB → `isError` với `{"error": {"code", "message"}}` (mã: `unknown_view`, `time_window_required`,
  `invalid_time`, `invalid_filters`, `invalid_argument`, `unknown_column`, `permission_denied`, `database_unavailable`,
  `query_timeout`, `query_failed`, `no_data`). `unknown_view` liệt kê view hợp lệ của miền, `unknown_column` liệt kê cột hợp lệ của view để model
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
import math
import os
import re
import sys
import threading
import time
from collections import Counter, defaultdict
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
# Từ điển dữ liệu theo miền (Spec 032 §4): `fleet_describe_<miền>` trả kèm.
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


# Spec 063: tên tool tiếng Anh theo quy ước `<namespace>_<verb>[_<object>]` (namespace `fleet`); khóa miền (`key`) giữ
# nguyên vì là tên schema/role trong DB.
TOOL_SLUGS = {"tinh_trang_xe": "vehicles", "ha_tang_sac": "charging", "nhu_cau_khu_vuc": "demand", "kpi": "kpi"}


def describe_tool_name(domain: "Domain") -> str:
    return f"fleet_describe_{TOOL_SLUGS[domain.key]}"


def export_tool_name(domain: "Domain") -> str:
    return f"fleet_export_{TOOL_SLUGS[domain.key]}"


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


def _latest_row(spec: AsOfSpec, source: ViewSpec, exclusive: bool) -> sql.Composable:
    """Truy vấn con LATERAL: dòng mới nhất của khóa `k.id` có cột thời gian ≤ mốc (`<` khi mốc chỉ có ngày); tham số
    `%s` = mốc."""
    time_col = sql.Identifier("s", source.time_column)
    return sql.SQL(
        "SELECT s.* FROM {src} AS s WHERE {key} = k.id AND {time} " + ("<" if exclusive else "<=")
        + " %s ORDER BY {time} DESC, {tie} DESC LIMIT 1").format(
        src=_identifier(source), key=sql.Identifier("s", spec.key), time=time_col,
        tie=sql.Identifier("s", spec.tiebreak))


def resolve_moment(moment: Moment | None, clock: Clock) -> tuple[datetime, bool, list[str]]:
    """Mốc → (thời điểm, exclusive, ghi chú). Trống = sim_now; chỉ có ngày = hết ngày đó (exclusive, như time_to của view
    thường); sau sim_now → tính tại sim_now (sau đó chưa có dữ liệu)."""
    if moment is None:
        return clock.sim_now, False, []
    requested = moment.value + timedelta(days=1) if moment.date_only else moment.value
    if requested > clock.sim_now:
        return clock.sim_now, False, [
            f"Mốc {iso(requested)} sau sim_now: trạng thái tính tại sim_now ({iso(clock.sim_now)})."]
    return requested, moment.date_only, []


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
        f"Ý nghĩa từng cột: {describe_tool_name(domain)}(view=...) cho từng view trước lần export đầu tiên của view "
        f"đó. Xuất dữ liệu: {export_tool_name(domain)}." + (
            f" Trạng thái tại một mốc: {export_tool_name(domain)}(view={domain.as_of_views[0].short}, time_to=<mốc>)."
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
                requested, exclusive, clamp_notes = resolve_moment(moment, clock)
                notes += clamp_notes
                available = {column.name: column for column in view_columns(conn, source)}
                chosen = _chosen_columns(spec.short, available, columns)
                filter_sql, filter_params = filter_conditions(wanted_filters, available, spec.short)
                where = [sql.SQL("k.id IS NOT NULL")] + filter_sql
                query = sql.SQL("{} SELECT {} FROM k CROSS JOIN LATERAL ({}) AS v WHERE {} ORDER BY {} LIMIT {}").format(
                    _key_scan(spec, source), sql.SQL(", ").join(_text_expr(column) for column in chosen),
                    _latest_row(spec, source, exclusive), sql.SQL(" AND ").join(where), sql.Identifier("v", spec.key),
                    sql.Literal(row_limit + 1))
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
# Tool chỉ số (Spec 028, bổ sung 07/10/2026)
# ---------------------------------------------------------------------------------------------------------------------
# Một lời gọi trả đúng chỉ số hay hỏi (JSON nhỏ vào context) thay cho describe → export → pandas trong sandbox. Định nghĩa
# trùng skill computing-*-metrics của Template; mỗi tool chạy bằng role PostgreSQL của miền (cô lập như export) và chỉ đọc view api_*
# (quy tắc nhả dữ liệu theo sim_now do PostgreSQL áp). Câu hỏi ngoài các chỉ số này vẫn dùng export + sandbox.
READY_STATUSES = ("SAN_SANG", "DANG_CHAY", "DANG_SAC")
# Ca: giờ bắt đầu/kết thúc tính từ 0:00 của ngày ca (ca đêm thuộc ngày bắt đầu ca, kết thúc 06:00 hôm sau).
SHIFTS = {"sang": (6, 14), "chieu": (14, 22), "dem": (22, 30)}
MAX_GROUPS = 20
AUTO_DETAIL = 30            # tổng số xe ≤ ngưỡng này → luôn kèm chi tiết từng xe
MAX_VEHICLE_DETAIL = 60     # trần chi tiết từng xe trong một kết quả
PORT_LOOKBACK = timedelta(days=30)   # cổng ↔ trạm suy từ phiên sạc trong khoảng này trước mốc
QUEUE_LOOKBACK = timedelta(hours=24)  # phiên đến trước mốc quá khoảng này không tính là đang chờ/đang sạc
CONGESTED_FILL = 90.0
ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
SKIP_VALUES = {"khong", "không", "none", "-"}

READINESS_DEFINITION = {
    "san_sang": list(READY_STATUSES),
    "ty_le_san_sang": "so_xe_san_sang / tong_xe × 100, làm tròn 2 chữ số; mọi trạng thái khác (gồm CHO_SAC) là chưa "
                      "sẵn sàng",
    "tong_xe": "mọi xe của phạm vi có trạng thái tại mốc = lần đổi trạng thái gần nhất ≤ mốc trên toàn lịch sử "
               "vehicle_status_log (đã biết tới sim_now); phạm vi theo diem_id của dòng đó; xe chưa có dòng nào ≤ mốc "
               "không có trong tong_xe",
    "phan_ra_chua_san_sang": "theo (trang_thai, trang_thai_con); ty_trong = so_xe / so_xe_chua_san_sang × 100, 1 chữ số "
                             "(làm tròn theo phần dư lớn nhất để tổng đúng 100)",
}


@dataclass
class Metric:
    payload: dict[str, Any]
    data_version: str | None = None


def parse_ids(raw: Any, field: str) -> list[str]:
    """Danh sách mã (điểm, trạm, trạng thái…): chuỗi cách nhau dấu phẩy/khoảng trắng, mảng JSON hoặc list."""
    if raw is None:
        return []
    items: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                items = json.loads(text)
            except json.JSONDecodeError:
                raise ToolError("invalid_argument", f"{field}: mảng JSON không hợp lệ") from None
        else:
            items = re.split(r"[,;\s]+", text)
    if not isinstance(items, list):
        raise ToolError("invalid_argument", f"{field}: cần danh sách mã cách nhau dấu phẩy")
    values = [str(item).strip() for item in items if str(item).strip()]
    bad = [value for value in values if not ID_PATTERN.match(value)]
    if bad:
        raise ToolError("invalid_argument", f"{field}: mã không hợp lệ {', '.join(bad[:5])}")
    if len(values) > MAX_FILTER_VALUES:
        raise ToolError("invalid_argument", f"{field}: tối đa {MAX_FILTER_VALUES} mã")
    return list(dict.fromkeys(values))


def parse_groups(raw: Any, field: str = "nhom_diem") -> dict[str, list[str]]:
    """Nhóm điểm (ví dụ khu vực): object JSON `{"<tên nhóm>": [mã điểm, …] | "mã,mã"}`."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    data: Any = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ToolError("invalid_argument", f"{field}: không phải JSON hợp lệ") from None
    if not isinstance(data, dict) or not data:
        raise ToolError("invalid_argument", f'{field}: cần object JSON {{"<tên nhóm>": ["<mã điểm>", ...]}}')
    if len(data) > MAX_GROUPS:
        raise ToolError("invalid_argument", f"{field}: tối đa {MAX_GROUPS} nhóm")
    groups: dict[str, list[str]] = {}
    for name, ids in data.items():
        label = str(name).strip()
        if not label or len(label) > 60:
            raise ToolError("invalid_argument", f"{field}: tên nhóm 1–60 ký tự")
        values = parse_ids(ids if isinstance(ids, (str, list)) else 0, f"{field}.{label}")
        if not values:
            raise ToolError("invalid_argument", f"{field}.{label}: nhóm không có mã nào")
        groups[label] = values
    return groups


def parse_day(text: str, field: str) -> date | None:
    moment = parse_moment(text, field)
    return moment.value.astimezone(VN).date() if moment else None


def _fetch(conn: psycopg.Connection, query: Any, params: Any = ()) -> list[dict[str, Any]]:
    cur = conn.execute(query, params)
    names = [column.name for column in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _metric(db: Database, domain: Domain, tool: str,
            compute: Callable[[psycopg.Connection, Clock], tuple[dict[str, Any], list[str]]]) -> Metric:
    """Một transaction chỉ đọc bằng role của miền; `compute` trả (thân kết quả, ghi chú hạn chế)."""
    with db.connect(domain) as conn:
        try:
            with conn.transaction():
                _session(conn)
                clock = read_clock(conn)
                body, notes = compute(conn, clock)
        except psycopg.Error as error:
            raise _db_error(error) from None
    quality, limitations = clock.quality()
    payload = {"connector": "fleet-db", "domain": domain.key, "tool": tool, **clock.meta(), **body,
               "quality_flag": quality, "limitations": limitations + notes, "dataset": clock.dataset}
    return Metric(payload, clock.data_version())


def _moment_info(at: datetime, exclusive: bool) -> dict[str, Any]:
    return {"as_of": iso(at), **({"as_of_exclusive": True} if exclusive else {})}


def _latest(values: Any) -> str | None:
    present = [value for value in values if value is not None]
    return iso(max(present)) if present else None


def _span(values: Any) -> dict[str, str] | None:
    present = [value for value in values if value is not None]
    return {"som_nhat": iso(min(present)), "muon_nhat": iso(max(present))} if present else None


def _shares(counts: list[int]) -> list[float]:
    """Tỷ trọng % một chữ số thập phân, làm tròn theo phần dư lớn nhất để tổng đúng 100,0."""
    total = sum(counts)
    if not total:
        return [0.0 for _ in counts]
    units = [count * 1000 / total for count in counts]
    floors = [int(unit) for unit in units]
    for index in sorted(range(len(counts)), key=lambda i: units[i] - floors[i], reverse=True)[:1000 - sum(floors)]:
        floors[index] += 1
    return [value / 10 for value in floors]


# --- A02: trạng thái xe tại mốc -------------------------------------------------------------------------------------
def state_rows(conn: psycopg.Connection, domain: Domain, at: datetime, exclusive: bool) -> list[dict[str, Any]]:
    """Trạng thái mỗi xe tại mốc (cùng truy vấn với view ảo vehicle_status_asof)."""
    spec = domain.as_of_views[0]
    source = resolve_view(domain, spec.source)
    query = sql.SQL("{} SELECT v.* FROM k CROSS JOIN LATERAL ({}) AS v WHERE k.id IS NOT NULL ORDER BY {}").format(
        _key_scan(spec, source), _latest_row(spec, source, exclusive), sql.Identifier("v", spec.key))
    return _fetch(conn, query, [at])


def _in_scope(rows: list[dict[str, Any]], points: list[str]) -> list[dict[str, Any]]:
    return [row for row in rows if row["diem_id"] in points] if points else rows


def readiness(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Tỷ lệ sẵn sàng + phân rã xe chưa sẵn sàng (skill computing-vehicle-metrics, định nghĩa 2–4)."""
    total = len(rows)
    ready = sum(1 for row in rows if row["trang_thai"] in READY_STATUSES)
    counts = Counter((row["trang_thai"], row["trang_thai_con"]) for row in rows
                     if row["trang_thai"] not in READY_STATUSES)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1] or ""))
    shares = _shares([count for _, count in ordered])
    return {"tong_xe": total, "so_xe_san_sang": ready, "so_xe_chua_san_sang": total - ready,
            "ty_le_san_sang": round(100 * ready / total, 2) if total else None,
            "phan_ra_chua_san_sang": [{"trang_thai": status, "trang_thai_con": sub, "so_xe": count, "ty_trong": share}
                                      for ((status, sub), count), share in zip(ordered, shares)]}


def readiness_change(now: dict[str, Any], before: dict[str, Any]) -> dict[str, Any]:
    def by_group(metric: dict[str, Any]) -> dict[tuple[str, str | None], int]:
        return {(item["trang_thai"], item["trang_thai_con"]): item["so_xe"] for item in metric["phan_ra_chua_san_sang"]}

    current, previous = by_group(now), by_group(before)
    keys = sorted(set(current) | set(previous),
                  key=lambda key: (-(current.get(key, 0) - previous.get(key, 0)), key[0], key[1] or ""))
    rate = (round(now["ty_le_san_sang"] - before["ty_le_san_sang"], 2)
            if now["ty_le_san_sang"] is not None and before["ty_le_san_sang"] is not None else None)
    return {"so_xe_san_sang": now["so_xe_san_sang"] - before["so_xe_san_sang"],
            "so_xe_chua_san_sang": now["so_xe_chua_san_sang"] - before["so_xe_chua_san_sang"],
            "ty_le_san_sang_diem_phan_tram": rate,
            "theo_nhom": [{"trang_thai": status, "trang_thai_con": sub, "moc": current.get((status, sub), 0),
                           "moc_so_sanh": previous.get((status, sub), 0),
                           "chenh": current.get((status, sub), 0) - previous.get((status, sub), 0)}
                          for status, sub in keys]}


def fleet_get_readiness(db: Database, moc: str = "", moc_so_sanh: str = "", diem_id: Any = "", nhom_diem: Any = "",
                        theo_diem: bool = False) -> Metric:
    domain = DOMAINS["tinh_trang_xe"]
    moment = parse_moment(moc, "moc")
    compare_text = (moc_so_sanh or "").strip()
    skip_compare = compare_text.lower() in SKIP_VALUES
    compare = None if skip_compare else parse_moment(compare_text, "moc_so_sanh")
    points, groups = parse_ids(diem_id, "diem_id"), parse_groups(nhom_diem)

    def compute(conn: psycopg.Connection, clock: Clock) -> tuple[dict[str, Any], list[str]]:
        at, exclusive, notes = resolve_moment(moment, clock)
        all_now = state_rows(conn, domain, at, exclusive)
        now_rows = _in_scope(all_now, points)
        main = readiness(now_rows)
        body: dict[str, Any] = {"data_as_of": _latest(row["ts"] for row in all_now),
                                "dinh_nghia": READINESS_DEFINITION,
                                "pham_vi": {"diem_id": points or None},
                                "moc": {**_moment_info(at, exclusive), **main}}
        all_before: list[dict[str, Any]] = []
        if not skip_compare:
            if compare is None:
                before_at, before_exclusive = at - timedelta(days=1), exclusive
            else:
                before_at, before_exclusive, more = resolve_moment(compare, clock)
                notes += more
            all_before = state_rows(conn, domain, before_at, before_exclusive)
            before = readiness(_in_scope(all_before, points))
            body["moc_so_sanh"] = {**_moment_info(before_at, before_exclusive), **before}
            body["chenh_lech"] = readiness_change(main, before)
        if groups:
            body["nhom"] = [{"ten": name, "diem_id": ids, "moc": readiness(_in_scope(all_now, ids)),
                             **({"moc_so_sanh": readiness(_in_scope(all_before, ids))} if not skip_compare else {})}
                            for name, ids in groups.items()]
        if theo_diem:
            table = []
            for point in sorted({row["diem_id"] for row in now_rows}):
                metric = readiness(_in_scope(now_rows, [point]))
                entry = {"diem_id": point, "tong_xe": metric["tong_xe"], "so_xe_san_sang": metric["so_xe_san_sang"],
                         "ty_le_san_sang": metric["ty_le_san_sang"],
                         "chua_san_sang": {f"{item['trang_thai']}/{item['trang_thai_con'] or '-'}": item["so_xe"]
                                           for item in metric["phan_ra_chua_san_sang"]}}
                if not skip_compare:
                    entry["ty_le_san_sang_moc_so_sanh"] = readiness(_in_scope(all_before, [point]))["ty_le_san_sang"]
                table.append(entry)
            body["theo_diem"] = table
        if not now_rows:
            notes.append("Không có xe nào của phạm vi tại mốc: kiểm lại mã điểm (diem_id).")
        return body, notes

    return _metric(db, domain, "fleet_get_readiness", compute)


_OPEN_ORDERS = (
    "SELECT DISTINCT ON (vehicle_id) vehicle_id, wo_id, loai, xuong_id, ts_vao, trang_thai_con, ma_phu_tung, "
    "ts_du_kien_xong, cap_nhat_luc FROM api_tinh_trang_xe.lenh_sua_chua WHERE vehicle_id = ANY(%s) AND ts_vao <= %s "
    "AND (ts_hoan_thanh IS NULL OR ts_hoan_thanh > %s) ORDER BY vehicle_id, ts_vao DESC, cap_nhat_luc DESC")
_PARTS = ("SELECT ma_phu_tung, ten, ton_kho, muc_toi_thieu, lead_time_ngay, cap_nhat_luc "
          "FROM api_tinh_trang_xe.ton_kho_phu_tung WHERE ma_phu_tung = ANY(%s)")
_PENDING_HANDOVERS = (
    "SELECT DISTINCT ON (vehicle_id) vehicle_id, handover_id, loai, diem_id, ts_du_kien "
    "FROM api_tinh_trang_xe.bien_ban_giao_nhan WHERE vehicle_id = ANY(%s) AND ts_thuc_te IS NULL "
    "ORDER BY vehicle_id, ts_du_kien")
NOT_READY_DEFINITION = {
    "chua_san_sang": f"trạng thái tại mốc ngoài {', '.join(READY_STATUSES)} (như fleet_get_readiness)",
    "tu": "lúc bắt đầu trạng thái đang có tại mốc (ts của lần đổi trạng thái gần nhất ≤ mốc)",
    "lenh_sua_chua": "lệnh đang mở tại mốc (ts_vao ≤ mốc, chưa hoàn thành tại mốc) của xe; nội dung là phiên bản mới nhất "
                     "đã biết tới sim_now (cap_nhat_luc)",
    "du_kien_co_hang_uoc_tinh": "ngày của cap_nhat_luc + lead_time_ngay (phiên bản tồn kho mới nhất) khi ton_kho ≤ 0; "
                                "ước tính, không phải lịch hàng về",
    "giao_nhan_chua_xong": "biên bản giao/nhận đã tới ts_du_kien nhưng chưa có ts_thuc_te tới sim_now",
}


def _part(code: str, count: int, part: dict[str, Any] | None) -> dict[str, Any]:
    if part is None:
        return {"ma_phu_tung": code, "so_xe": count, "ton_kho": None, "ghi_chu": "không có trong ton_kho_phu_tung"}
    entry = {"ma_phu_tung": code, "ten": part["ten"], "so_xe": count, "ton_kho": part["ton_kho"],
             "muc_toi_thieu": part["muc_toi_thieu"], "lead_time_ngay": part["lead_time_ngay"],
             "cap_nhat_luc": iso(part["cap_nhat_luc"])}
    if part["ton_kho"] is not None and part["ton_kho"] <= 0 and part["lead_time_ngay"] and part["cap_nhat_luc"]:
        arrival = part["cap_nhat_luc"].astimezone(VN) + timedelta(days=int(part["lead_time_ngay"]))
        entry["du_kien_co_hang_uoc_tinh"] = arrival.date().isoformat()
    return entry


def fleet_list_unready_vehicles(db: Database, moc: str = "", trang_thai: Any = "", trang_thai_con: Any = "",
                                diem_id: Any = "", chi_tiet: bool = False) -> Metric:
    domain = DOMAINS["tinh_trang_xe"]
    moment = parse_moment(moc, "moc")
    statuses, subs = parse_ids(trang_thai, "trang_thai"), parse_ids(trang_thai_con, "trang_thai_con")
    points = parse_ids(diem_id, "diem_id")

    def compute(conn: psycopg.Connection, clock: Clock) -> tuple[dict[str, Any], list[str]]:
        at, exclusive, notes = resolve_moment(moment, clock)
        rows = [row for row in _in_scope(state_rows(conn, domain, at, exclusive), points)
                if row["trang_thai"] not in READY_STATUSES
                and (not statuses or row["trang_thai"] in statuses)
                and (not subs or (row["trang_thai_con"] or "") in subs)]
        vehicles = [row["vehicle_id"] for row in rows]
        orders = {row["vehicle_id"]: row for row in _fetch(conn, _OPEN_ORDERS, [vehicles, at, at])} if vehicles else {}
        codes = sorted({order["ma_phu_tung"] for order in orders.values() if order["ma_phu_tung"]})
        parts = {row["ma_phu_tung"]: row for row in _fetch(conn, _PARTS, [codes])} if codes else {}
        handovers = ({row["vehicle_id"]: row for row in _fetch(conn, _PENDING_HANDOVERS, [vehicles])}
                     if vehicles else {})
        detail = chi_tiet or len(rows) <= AUTO_DETAIL
        if detail and len(rows) > MAX_VEHICLE_DETAIL:
            notes.append(f"Chi tiết từng xe chỉ cho {MAX_VEHICLE_DETAIL} xe đầu (theo nhóm); thu hẹp bằng trang_thai, "
                         "trang_thai_con hoặc diem_id để xem đủ.")
        grouped: dict[tuple[str, str | None], list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[(row["trang_thai"], row["trang_thai_con"])].append(row)
        detailed = 0
        result = []
        for (status, sub), members in sorted(grouped.items(),
                                             key=lambda item: (-len(item[1]), item[0][0], item[0][1] or "")):
            ids = [row["vehicle_id"] for row in members]
            entry: dict[str, Any] = {"trang_thai": status, "trang_thai_con": sub, "so_xe": len(members),
                                     "tu": _span(row["ts"] for row in members),
                                     "theo_diem": dict(sorted(Counter(row["diem_id"] for row in members).items()))}
            own_orders = [orders[vehicle] for vehicle in ids if vehicle in orders]
            if own_orders:
                entry["lenh_sua_chua"] = {
                    "so_xe_co_lenh": len(own_orders),
                    "trang_thai_lenh": dict(Counter(order["trang_thai_con"] for order in own_orders)),
                    "du_kien_xong": _span(order["ts_du_kien_xong"] for order in own_orders),
                    "theo_xuong": dict(sorted(Counter(order["xuong_id"] for order in own_orders).items()))}
            used = Counter(order["ma_phu_tung"] for order in own_orders if order["ma_phu_tung"])
            if used:
                entry["phu_tung"] = [_part(code, count, parts.get(code)) for code, count in used.most_common()]
            pending = [handovers[vehicle] for vehicle in ids if vehicle in handovers]
            if pending:
                entry["giao_nhan_chua_xong"] = {"so_xe": len(pending),
                                                "ts_du_kien": _span(item["ts_du_kien"] for item in pending)}
            if detail and detailed < MAX_VEHICLE_DETAIL:
                cars = []
                for row in members[:MAX_VEHICLE_DETAIL - detailed]:
                    order, handover = orders.get(row["vehicle_id"]), handovers.get(row["vehicle_id"])
                    car = {"vehicle_id": row["vehicle_id"], "diem_id": row["diem_id"], "tu": iso(row["ts"]),
                           "wo_id": order and order["wo_id"], "xuong_id": order and order["xuong_id"],
                           "ma_phu_tung": order and order["ma_phu_tung"],
                           "du_kien_xong": order and iso(order["ts_du_kien_xong"]),
                           "giao_nhan_du_kien": handover and iso(handover["ts_du_kien"])}
                    cars.append({key: value for key, value in car.items() if value is not None})
                detailed += len(cars)
                entry["chi_tiet_xe"] = cars
                if len(cars) < len(ids):
                    entry["xe"] = ids
            else:
                entry["xe"] = ids
            result.append(entry)
        stamps = [row["ts"] for row in rows] + [order["cap_nhat_luc"] for order in orders.values()] + [
            part["cap_nhat_luc"] for part in parts.values()]
        body = {"data_as_of": _latest(stamps), "dinh_nghia": NOT_READY_DEFINITION,
                "pham_vi": {"diem_id": points or None, "trang_thai": statuses or None,
                            "trang_thai_con": subs or None},
                "moc": _moment_info(at, exclusive), "tong_xe_chua_san_sang": len(rows), "nhom": result}
        return body, notes

    return _metric(db, domain, "fleet_list_unready_vehicles", compute)


# --- A03: trạm và cổng sạc -------------------------------------------------------------------------------------------
def _p90(values: list[float]) -> float | None:
    """P90 nearest-rank (skill computing-charging-metrics)."""
    ordered = sorted(values)
    return round(ordered[math.ceil(0.9 * len(ordered)) - 1], 1) if ordered else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _minutes(delta: timedelta) -> float:
    return delta.total_seconds() / 60


def fleet_get_station_metrics(db: Database, moc: str = "", tu: str = "", station_id: Any = "") -> Metric:
    domain = DOMAINS["ha_tang_sac"]
    moment, start_moment = parse_moment(moc, "moc"), parse_moment(tu, "tu")
    stations = parse_ids(station_id, "station_id")

    def compute(conn: psycopg.Connection, clock: Clock) -> tuple[dict[str, Any], list[str]]:
        at, exclusive, notes = resolve_moment(moment, clock)

        def by(value: datetime | None) -> bool:
            return value is not None and (value < at if exclusive else value <= at)

        last = at - timedelta(microseconds=1) if exclusive else at
        start = start_moment.value if start_moment else datetime.combine(last.astimezone(VN).date(),
                                                                          datetime.min.time(), VN)
        if start > at:
            raise ToolError("invalid_time", "tu phải trước moc")
        op = "<" if exclusive else "<="
        port_map = _fetch(conn, "SELECT DISTINCT station_id, port_id FROM api_ha_tang_sac.phien_sac "
                                f"WHERE ts_den > %s AND ts_den {op} %s", [at - PORT_LOOKBACK, at])
        status = {row["port_id"]: row for row in _fetch(
            conn, "SELECT DISTINCT ON (port_id) port_id, ts, trang_thai FROM api_ha_tang_sac.cong_sac_status_log "
                  f"WHERE ts {op} %s ORDER BY port_id, ts DESC", [at])}
        sessions = _fetch(conn, "SELECT station_id, port_id, ts_den, ts_bat_dau, ts_ket_thuc "
                                f"FROM api_ha_tang_sac.phien_sac WHERE ts_den > %s AND ts_den {op} %s",
                          [min(start, at - QUEUE_LOOKBACK), at])
        hours = _fetch(conn, "SELECT station_id, ngay, gio, ty_le_lap_day, so_xe_cho FROM "
                             "api_ha_tang_sac.summary_tram_theo_gio WHERE ngay >= %s AND ngay <= %s",
                       [start.astimezone(VN).date(), last.astimezone(VN).date()])
        ports: dict[str, set[str]] = defaultdict(set)
        for row in port_map:
            ports[row["station_id"]].add(row["port_id"])
        unmapped = sorted(set(status) - {port for members in ports.values() for port in members})
        if unmapped:
            notes.append(f"Cổng có nhật ký tình trạng nhưng không có phiên sạc trong {PORT_LOOKBACK.days} ngày trước "
                         f"mốc (không xác định trạm): {', '.join(unmapped)}.")
        wanted = stations or sorted(set(ports) | {row["station_id"] for row in sessions})
        missing = [station for station in wanted if station not in ports]
        if missing:
            notes.append(f"Trạm không có phiên sạc nào trong {PORT_LOOKBACK.days} ngày trước mốc (không suy được cổng): "
                         f"{', '.join(missing)}.")
        table = []
        for station in wanted:
            own_ports = sorted(ports.get(station, set()))
            faulty = [{"port_id": port, "tu": iso(status[port]["ts"])} for port in own_ports
                      if port in status and status[port]["trang_thai"] == "loi"]
            working = len(own_ports) - len(faulty)
            own = [row for row in sessions if row["station_id"] == station]
            charging = [row for row in own if by(row["ts_bat_dau"]) and not by(row["ts_ket_thuc"])]
            queue = [row for row in own if by(row["ts_den"]) and not by(row["ts_bat_dau"])
                     and row["ts_den"] > at - QUEUE_LOOKBACK]
            waits_now = [_minutes(at - row["ts_den"]) for row in queue]
            started = [row for row in own if by(row["ts_bat_dau"]) and row["ts_bat_dau"] >= start]
            waits = [_minutes(row["ts_bat_dau"] - row["ts_den"]) for row in started]
            usage = round(100 * len(charging) / working, 1) if working else None
            congested = bool(queue) and (len(queue) >= working or (usage or 0) >= CONGESTED_FILL)
            in_window = []
            for row in hours:
                begin = datetime.combine(row["ngay"], datetime.min.time(), VN) + timedelta(hours=row["gio"])
                if row["station_id"] == station and begin >= start and begin + timedelta(hours=1) <= at:
                    in_window.append((begin, row))
            fills = [float(row["ty_le_lap_day"]) for _, row in in_window if row["ty_le_lap_day"] is not None]
            table.append({
                "station_id": station,
                "cong": {"tong": len(own_ports), "hoat_dong": working, "loi": len(faulty), "cong_loi": faulty},
                "tai_moc": {"dang_sac": len(charging), "dang_cho": len(queue), "ty_le_su_dung": usage,
                            "cho_tb_phut": _mean(waits_now), "cho_lau_nhat_phut": round(max(waits_now), 1)
                            if waits_now else None, "nghen": congested},
                "trong_khung": {
                    "so_phien_den": sum(1 for row in own if by(row["ts_den"]) and row["ts_den"] >= start),
                    "so_phien_bat_dau_sac": len(started), "cho_tb_phut": _mean(waits), "cho_p90_phut": _p90(waits),
                    "gio_tong_hop": len(in_window), "lap_day_tb": _mean(fills), "lap_day_max": max(fills) if fills else None,
                    "so_xe_cho_max": max((row["so_xe_cho"] for _, row in in_window if row["so_xe_cho"] is not None),
                                         default=None),
                    "gio_nghen": [iso(begin) for begin, row in sorted(in_window, key=lambda item: item[0])
                                  if (row["ty_le_lap_day"] or 0) >= CONGESTED_FILL and (row["so_xe_cho"] or 0) > 0]},
            })
        table.sort(key=lambda item: (not item["tai_moc"]["nghen"], -item["tai_moc"]["dang_cho"], -item["cong"]["loi"],
                                     -(item["tai_moc"]["ty_le_su_dung"] or 0), item["station_id"]))
        stamps = [row["ts"] for row in status.values()] + [row["ts_den"] for row in sessions if by(row["ts_den"])]
        body = {
            "data_as_of": _latest(stamps),
            "dinh_nghia": {
                "cong": f"cổng ↔ trạm suy từ phiên sạc {PORT_LOOKBACK.days} ngày trước mốc (danh mục cổng chính thức là "
                        "Sheet cổng sạc trên Drive); tình trạng cổng tại mốc = dòng cong_sac_status_log gần nhất ≤ mốc, "
                        "chưa có dòng = hoạt động; cổng loi không tính vào năng lực",
                "dang_sac": "phiên đã bắt đầu sạc ≤ mốc, chưa kết thúc tại mốc",
                "dang_cho": f"phiên đã đến trạm ≤ mốc (trong {int(QUEUE_LOOKBACK.total_seconds() // 3600)} giờ trước "
                            "mốc), chưa bắt đầu sạc tại mốc; cho_tb_phut/cho_lau_nhat_phut = mốc − ts_den",
                "ty_le_su_dung": "dang_sac / cong.hoat_dong × 100",
                "nghen": f"có xe đang chờ và (số xe chờ ≥ số cổng hoạt động hoặc ty_le_su_dung ≥ "
                         f"{CONGESTED_FILL:g})",
                "trong_khung": "khung [tu, moc]: phut_cho = ts_bat_dau − ts_den của phiên bắt đầu sạc trong khung "
                               "(trung bình, P90 nearest-rank); lap_day/so_xe_cho/gio_nghen từ summary_tram_theo_gio các "
                               f"giờ đã kết thúc trong khung (giờ nghẽn = lấp đầy ≥ {CONGESTED_FILL:g}% và so_xe_cho > 0)",
            },
            "pham_vi": {"station_id": stations or None},
            "moc": _moment_info(at, exclusive), "khung": {"tu": iso(start), "den": iso(at)},
            "tong": {"so_tram": len(table), "cong_tong": sum(item["cong"]["tong"] for item in table),
                     "cong_loi": sum(item["cong"]["loi"] for item in table),
                     "dang_sac": sum(item["tai_moc"]["dang_sac"] for item in table),
                     "dang_cho": sum(item["tai_moc"]["dang_cho"] for item in table),
                     "tram_nghen": [item["station_id"] for item in table if item["tai_moc"]["nghen"]]},
            "tram": table,
        }
        return body, notes

    return _metric(db, domain, "fleet_get_station_metrics", compute)


# --- A04: cung–cầu theo ca -------------------------------------------------------------------------------------------
def _shift_of(day: date, row_day: date, hour: int) -> str | None:
    if row_day == day:
        return next((name for name, (begin, end) in SHIFTS.items() if begin <= hour < min(end, 24)), None)
    if row_day == day + timedelta(days=1) and hour < SHIFTS["dem"][1] - 24:
        return "dem"
    return None


def fleet_get_demand_fulfillment(db: Database, ngay: str = "", ca: Any = "", diem_id: Any = "", nhom_diem: Any = "",
                                 he_so: float = 0, theo_diem: bool = False) -> Metric:
    domain = DOMAINS["nhu_cau_khu_vuc"]
    wanted_day = parse_day(ngay, "ngay")
    shifts = parse_ids(ca, "ca") or list(SHIFTS)
    unknown = [name for name in shifts if name not in SHIFTS]
    if unknown:
        raise ToolError("invalid_argument", f"ca không hợp lệ: {', '.join(unknown)}; ca hợp lệ: {', '.join(SHIFTS)}")
    points, groups = parse_ids(diem_id, "diem_id"), parse_groups(nhom_diem)
    if he_so and not 0 < he_so <= 5:
        raise ToolError("invalid_argument", "he_so phải trong (0, 5]")

    def compute(conn: psycopg.Connection, clock: Clock) -> tuple[dict[str, Any], list[str]]:
        notes: list[str] = []
        day = wanted_day or clock.sim_now.astimezone(VN).date()
        summary = {(row["diem_id"], row["ca"]): row for row in _fetch(
            conn, "SELECT diem_id, ca, so_xe_can, so_chuyen, so_yeu_cau_that_bai FROM "
                  "api_nhu_cau_khu_vuc.summary_cung_cau_ngay WHERE ngay = %s", [day])}
        drivers = {(row["diem_id"], row["ca"]): row for row in _fetch(
            conn, "SELECT diem_id, ca, sum(so_tai_xe_dang_ky) AS dang_ky, sum(so_tai_xe_thuc_te) AS thuc_te, "
                  "count(so_tai_xe_thuc_te) AS co_thuc_te, count(*) AS dong FROM api_nhu_cau_khu_vuc.tai_xe_san_sang "
                  "WHERE ngay = %s GROUP BY diem_id, ca", [day])}
        plan = {(row["diem_id"], row["ca"]): row for row in _fetch(
            conn, "SELECT diem_id, ca, sum(so_xe_muc_tieu) AS muc_tieu, sum(so_xe_toi_thieu) AS toi_thieu FROM "
                  "api_nhu_cau_khu_vuc.ke_hoach_phan_bo GROUP BY diem_id, ca")}
        hourly: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in _fetch(conn, "SELECT diem_id, ngay, gio, sum(so_chuyen_du_bao) AS du_bao, "
                                "sum(so_chuyen_thuc_te) AS thuc_te, sum(so_yeu_cau_that_bai) AS that_bai, "
                                "count(so_chuyen_thuc_te) AS co_thuc_te FROM api_nhu_cau_khu_vuc.nhu_cau_theo_gio "
                                "WHERE ngay >= %s AND ngay <= %s GROUP BY diem_id, ngay, gio",
                          [day, day + timedelta(days=1)]):
            shift = _shift_of(day, row["ngay"], row["gio"])
            if shift:
                hourly[(row["diem_id"], shift)].append(row)
        known_points = sorted({point for point, _ in summary} | {point for point, _ in hourly})
        missing = [point for point in points if point not in known_points]
        if missing:
            notes.append(f"Không có dữ liệu cho điểm: {', '.join(missing)}.")
        scope = [point for point in known_points if not points or point in points]

        def shift_status(name: str) -> str:
            begin = datetime.combine(day, datetime.min.time(), VN) + timedelta(hours=SHIFTS[name][0])
            end = datetime.combine(day, datetime.min.time(), VN) + timedelta(hours=SHIFTS[name][1])
            return "da_ket_thuc" if clock.sim_now >= end else ("dang_dien_ra" if clock.sim_now >= begin else
                                                                "chua_bat_dau")

        def metrics(name: str, members: list[str], full: bool) -> dict[str, Any]:
            rows = [summary[(point, name)] for point in members if (point, name) in summary]
            hours = [row for point in members for row in hourly.get((point, name), [])]
            known = [row for row in hours if row["co_thuc_te"]]
            served = sum(int(row["thuc_te"] or 0) for row in known)
            failed = sum(int(row["that_bai"] or 0) for row in known)
            need = sum(int(row["so_xe_can"] or 0) for row in rows)
            driver_rows = [drivers[(point, name)] for point in members if (point, name) in drivers]
            actual_known = driver_rows and all(row["co_thuc_te"] == row["dong"] for row in driver_rows)
            entry: dict[str, Any] = {"ca": name, "so_xe_can": need}
            if he_so:
                entry["so_xe_can_dieu_chinh"] = sum(math.ceil(int(row["so_xe_can"] or 0) * he_so) for row in rows)
            entry.update({
                "tai_xe_dang_ky": sum(int(row["dang_ky"] or 0) for row in driver_rows),
                "tai_xe_thuc_te": sum(int(row["thuc_te"] or 0) for row in driver_rows) if actual_known else None,
                "chuyen_thuc_te": served, "yeu_cau_that_bai": failed,
                "ty_le_dap_ung": round(100 * served / (served + failed), 1) if served + failed else None})
            if full:
                hours_known = len({(row["ngay"], row["gio"]) for row in known})
                plans = [plan[(point, name)] for point in members if (point, name) in plan]
                entry.update({
                    "trang_thai_ca": shift_status(name),
                    "so_xe_muc_tieu": sum(int(row["muc_tieu"] or 0) for row in plans),
                    "so_xe_toi_thieu": sum(int(row["toi_thieu"] or 0) for row in plans),
                    "chuyen_du_bao": round(sum(float(row["du_bao"] or 0) for row in hours), 1),
                    "gio_da_co_thuc_te": hours_known, "gio_cua_ca": SHIFTS[name][1] - SHIFTS[name][0]})
                ended = [row for row in rows if row["so_chuyen"] is not None]
                if rows and len(ended) == len(rows):
                    trips = sum(int(row["so_chuyen"]) for row in ended)
                    lost = sum(int(row["so_yeu_cau_that_bai"] or 0) for row in ended)
                    entry.update({"chuyen_summary": trips, "yeu_cau_that_bai_summary": lost,
                                  "ty_le_dap_ung_summary": round(100 * trips / (trips + lost), 1) if trips + lost
                                  else None})
            return entry

        body: dict[str, Any] = {
            "data_as_of": _latest(datetime.combine(row["ngay"], datetime.min.time(), VN) + timedelta(hours=row["gio"] + 1)
                                  for rows in hourly.values() for row in rows if row["co_thuc_te"]),
            "dinh_nghia": {
                "ca": "sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca)",
                "ty_le_dap_ung": "Σ chuyen_thuc_te / Σ (chuyen_thuc_te + yeu_cau_that_bai) × 100 (1 chữ số), chỉ trên giờ "
                                 "đã có số thực tế (gio_da_co_thuc_te / gio_cua_ca); nhóm tính lại từ tử số, mẫu số",
                "ty_le_dap_ung_summary": "cùng công thức trên so_chuyen, so_yeu_cau_that_bai của summary_cung_cau_ngay, chỉ "
                                         "khi ca đã kết thúc (đối chiếu; khác số theo giờ thì nêu cả hai)",
                "so_xe_can": "Σ so_xe_can của summary_cung_cau_ngay (số có sẵn từ dự báo)",
                "so_xe_can_dieu_chinh": "Σ ceil(so_xe_can × he_so) theo điểm; he_so do người gọi đưa (giả định)",
                "so_xe_muc_tieu_toi_thieu": "ke_hoach_phan_bo",
                "tai_xe": "tai_xe_san_sang: đăng ký luôn có; thực tế chỉ khi ca đã kết thúc (null = chưa biết)",
                "ngoai_mien": "xe sẵn sàng/trạng thái xe thuộc miền tình trạng xe, không có trong tool này",
            },
            "ngay": day.isoformat(), "pham_vi": {"diem_id": points or None, "so_diem": len(scope)},
            **({"he_so": he_so} if he_so else {}),
            "ca": [metrics(name, scope, True) for name in shifts],
        }
        if groups:
            body["nhom"] = [{"ten": name, "diem_id": ids, "ca": [metrics(shift, ids, False) for shift in shifts]}
                            for name, ids in groups.items()]
        if theo_diem:
            body["theo_diem"] = [{"diem_id": point, "ca": [metrics(shift, [point], False) for shift in shifts]}
                                 for point in scope]
        if any(entry["trang_thai_ca"] != "da_ket_thuc" for entry in body["ca"]):
            notes.append("Có ca chưa kết thúc: chuyến/thất bại chỉ gồm giờ đã kết thúc (gio_da_co_thuc_te); "
                         "tai_xe_thuc_te null = chưa biết, không phải 0.")
        return body, notes

    return _metric(db, domain, "fleet_get_demand_fulfillment", compute)


# --- Miền kpi: dashboard đội xe từ snapshot đầu ca sáng (Spec 067 §2, sửa 13/10/2026) --------------------------------
# Một lời gọi đọc bảng KPI tính sẵn (`kpi_snapshot`) của mốc 06:00 trong ngày + 7 ngày trước, trả spec dashboard đúng
# schema của `build_dashboard.py` (skill building-dashboards của Template) — agent điều phối không lập kế hoạch, không giao
# việc, không gõ lại số. Chạy bằng role miền kpi (fleet_tool_a05) như describe/export của miền.
DASHBOARD_HOUR = 6                # snapshot đầu ca sáng (bảng KPI có 06:00, 14:00, 22:00)
DASHBOARD_TREND_DAYS = 7
# Trạng thái chưa sẵn sàng có trong bảng KPI; cùng so_xe_san_sang chia hết đội xe (so_xe_cho_phu_tung nằm trong sửa chữa).
NOT_READY_KPIS = ("so_xe_sua_chua", "so_xe_bao_duong", "so_xe_cho_sac", "so_xe_khoa_phap_ly")
COUNT_KPIS = ("tong_xe", "so_xe_san_sang", *NOT_READY_KPIS, "so_xe_cho_phu_tung")
UNREADY_REASONS = (("Sửa chữa – chờ phụ tùng", "so_xe_cho_phu_tung"), ("Sửa chữa – khác", None),
                   ("Chờ sạc", "so_xe_cho_sac"), ("Bảo dưỡng", "so_xe_bao_duong"),
                   ("Khóa pháp lý", "so_xe_khoa_phap_ly"))
# `structuredContent` của kết quả `result: file` chỉ vào tóm tắt model thấy khi ≤ 2000 ký tự (FILE_META_MAX_CHARS của cAI).
DASHBOARD_META_MAX_CHARS = 1900
DASHBOARD_DEFINITION = {
    "toan_doi": "cộng cấp điểm của snapshot; ty_le_san_sang = Σ so_xe_san_sang / Σ tong_xe × 100 (không trung bình tỷ lệ)",
    "tong_xe": "so_xe_san_sang + so_xe_sua_chua + so_xe_bao_duong + so_xe_cho_sac + so_xe_khoa_phap_ly",
    "khu_vuc": "giá trị cấp khu vực tính sẵn trong snapshot",
    "ty_le_dap_ung_nhu_cau": "của ca đêm vừa kết thúc lúc 06:00; không có toàn đội (snapshot không có số chuyến)",
}


def _morning(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, DASHBOARD_HOUR, tzinfo=VN)


def snapshot_index(rows: list[dict[str, Any]]) -> dict[datetime, dict[str, dict[str, dict[str, float]]]]:
    """Dòng kpi_snapshot → ts → pham_vi → scope_id → kpi → giá trị."""
    index: dict[datetime, dict[str, dict[str, dict[str, float]]]] = {}
    for row in rows:
        scope = index.setdefault(row["ts"], {}).setdefault(row["pham_vi"], {}).setdefault(row["scope_id"], {})
        scope[row["kpi"]] = float(row["gia_tri"])
    return index


def _scope_counts(values: dict[str, float]) -> dict[str, int]:
    counts = {kpi: int(round(values.get(kpi, 0))) for kpi in ("so_xe_san_sang", *NOT_READY_KPIS, "so_xe_cho_phu_tung")}
    counts["tong_xe"] = counts["so_xe_san_sang"] + sum(counts[kpi] for kpi in NOT_READY_KPIS)
    return {kpi: counts[kpi] for kpi in COUNT_KPIS}


def _rate(ready: int, total: int) -> float | None:
    return round(100 * ready / total, 2) if total else None


def _inconsistent(values: dict[str, float]) -> bool:
    """Tổng xe suy từ số xe theo trạng thái không khớp ty_le_san_sang của chính dòng snapshot (lệch > làm tròn)."""
    counts = _scope_counts(values)
    return ("ty_le_san_sang" in values and counts["tong_xe"] > 0
            and abs(100 * counts["so_xe_san_sang"] / counts["tong_xe"] - values["ty_le_san_sang"]) > 0.01)


def fleet_totals(snapshot: dict[str, dict[str, dict[str, float]]] | None) -> dict[str, Any] | None:
    """Toàn đội tại một snapshot: cộng cấp điểm (mỗi xe thuộc đúng một điểm), không có cấp điểm thì cộng cấp khu vực; tỷ
    lệ sẵn sàng tính lại từ tử số, mẫu số (không trung bình tỷ lệ)."""
    scopes = (snapshot or {}).get("diem") or (snapshot or {}).get("khu_vuc")
    if not scopes:
        return None
    totals = {kpi: 0 for kpi in COUNT_KPIS}
    for values in scopes.values():
        for kpi, count in _scope_counts(values).items():
            totals[kpi] += count
    return {**totals, "ty_le_san_sang": _rate(totals["so_xe_san_sang"], totals["tong_xe"])}


def _day(moment: datetime, year: bool = False) -> str:
    return moment.astimezone(VN).strftime("%d/%m/%Y" if year else "%d/%m")


def dashboard_spec(index: dict[datetime, dict[str, dict[str, dict[str, float]]]], at: datetime) -> tuple[
        dict[str, Any], dict[str, Any], list[str]]:
    """(spec cho build_dashboard.build, tóm tắt số chính cho model, ghi chú hạn chế) của snapshot `at`; so sánh với
    snapshot cùng giờ hôm trước, xu hướng 7 ngày tới `at`."""
    notes: list[str] = []
    before = at - timedelta(days=1)
    trend = [at - timedelta(days=offset) for offset in range(DASHBOARD_TREND_DAYS - 1, -1, -1)]
    now, prev = fleet_totals(index[at]), fleet_totals(index.get(before))
    areas = index[at].get("khu_vuc", {})
    prev_areas = (index.get(before) or {}).get("khu_vuc", {})
    if prev is None:
        notes.append(f"Không có snapshot 06:00 ngày {_day(before, True)}: thẻ KPI không có so sánh với hôm trước.")
    mismatched = sorted(scope for level in ("diem", "khu_vuc") for scope, values in index[at].get(level, {}).items()
                        if _inconsistent(values))
    if mismatched:
        notes.append("Tổng xe suy từ số xe theo trạng thái không khớp ty_le_san_sang của snapshot ở: "
                     f"{', '.join(mismatched[:10])} (có thể có trạng thái ngoài bảng KPI).")

    def compare(value_before: float | None, label: str) -> dict[str, Any]:
        return {"compare": {"value": value_before, "label": label}} if value_before is not None else {}

    since = f"06:00 {_day(before)}"
    kpis: list[dict[str, Any]] = [
        {"label": "Tỷ lệ sẵn sàng toàn đội", "value": now["ty_le_san_sang"], "unit": "%", "decimals": 1,
         **compare(prev and prev["ty_le_san_sang"], since),
         "note": f"{now['so_xe_san_sang']}/{now['tong_xe']} xe sẵn sàng"},
        {"label": "Xe sẵn sàng", "value": now["so_xe_san_sang"], "unit": "xe", "decimals": 0,
         **compare(prev and prev["so_xe_san_sang"], since), "note": f"trên {now['tong_xe']} xe"},
        {"label": "Xe chờ sạc", "value": now["so_xe_cho_sac"], "unit": "xe", "decimals": 0, "higher_is_better": False,
         **compare(prev and prev["so_xe_cho_sac"], since)},
    ]
    demand = {area: values["ty_le_dap_ung_nhu_cau"] for area, values in areas.items()
              if values.get("ty_le_dap_ung_nhu_cau") is not None}
    lowest = min(sorted(demand), key=lambda area: demand[area]) if demand else None
    if lowest is not None:
        kpis.append({"label": "Đáp ứng nhu cầu ca đêm qua – khu vực thấp nhất", "value": demand[lowest], "unit": "%",
                     "decimals": 1, **compare(prev_areas.get(lowest, {}).get("ty_le_dap_ung_nhu_cau"), "ca đêm trước đó"),
                     "note": f"{lowest if len(set(demand.values())) > 1 else 'mọi khu vực bằng nhau'}; không có số "
                             "toàn đội (snapshot không có số chuyến)"})
    else:
        notes.append("Snapshot không có tỷ lệ đáp ứng nhu cầu của ca đêm vừa qua ở cấp khu vực.")

    def area_rate(moment: datetime, area: str) -> float | None:
        return ((index.get(moment) or {}).get("khu_vuc", {}).get(area) or {}).get("ty_le_san_sang")

    area_ids = sorted(areas)
    unready_now = [now["so_xe_sua_chua"] - now["so_xe_cho_phu_tung"] if kpi is None else now[kpi]
                   for _, kpi in UNREADY_REASONS]
    charts: list[dict[str, Any]] = [
        {"title": f"Tỷ lệ sẵn sàng lúc 06:00 – {DASHBOARD_TREND_DAYS} ngày", "type": "line",
         "labels": [_day(moment) for moment in trend],
         "series": [{"name": "Toàn đội", "values": [(fleet_totals(index.get(moment)) or {}).get("ty_le_san_sang")
                                                    for moment in trend]}]
         + [{"name": area, "values": [area_rate(moment, area) for moment in trend]} for area in area_ids],
         "y_label": "%", "unit": "%"},
        {"title": "Xe chưa sẵn sàng theo lý do lúc 06:00", "type": "bar", "labels": [label for label, _ in UNREADY_REASONS],
         "series": [{"name": f"06:00 {_day(at)}", "values": unready_now}]
         + ([{"name": since, "values": [prev["so_xe_sua_chua"] - prev["so_xe_cho_phu_tung"] if kpi is None else prev[kpi]
                                        for _, kpi in UNREADY_REASONS]}] if prev else []),
         "y_label": "Số xe", "unit": "xe"},
    ]
    if area_ids:
        charts.append({"title": f"Theo khu vực lúc 06:00 {_day(at)}", "type": "bar", "labels": area_ids,
                       "series": [{"name": "Tỷ lệ sẵn sàng", "values": [areas[a].get("ty_le_san_sang") for a in area_ids]},
                                  {"name": "Đáp ứng nhu cầu ca đêm qua",
                                   "values": [areas[a].get("ty_le_dap_ung_nhu_cau") for a in area_ids]}],
                       "y_label": "%", "unit": "%"})

    def table_row(name: str, counts: dict[str, Any], rate: float | None, served: float | None) -> list[Any]:
        return [name, counts["tong_xe"], counts["so_xe_san_sang"], rate, counts["so_xe_cho_sac"],
                counts["so_xe_sua_chua"], counts["so_xe_cho_phu_tung"], counts["so_xe_bao_duong"],
                counts["so_xe_khoa_phap_ly"], served]

    number = {"type": "number", "decimals": 0}
    table = {
        "title": f"Chi tiết theo khu vực lúc 06:00 {_day(at, True)}",
        "columns": ["Khu vực", {"label": "Tổng xe", **number}, {"label": "Sẵn sàng", **number},
                    {"label": "Tỷ lệ sẵn sàng", "type": "percent", "decimals": 2}, {"label": "Chờ sạc", **number},
                    {"label": "Sửa chữa", **number}, {"label": "Trong đó chờ phụ tùng", **number},
                    {"label": "Bảo dưỡng", **number}, {"label": "Khóa pháp lý", **number},
                    {"label": "Đáp ứng ca đêm qua", "type": "percent", "decimals": 1}],
        "rows": [table_row(area, _scope_counts(areas[area]), areas[area].get("ty_le_san_sang"),
                           areas[area].get("ty_le_dap_ung_nhu_cau")) for area in area_ids]
        + [table_row("Toàn đội", now, now["ty_le_san_sang"], None)],
        "note": "Khu vực: giá trị tính sẵn của snapshot. Toàn đội: cộng cấp điểm. Đáp ứng: ca đêm kết thúc lúc 06:00.",
    }
    days = f"{_day(trend[0])}–{_day(at, True)}"
    spec = {
        "title": "Dashboard đội xe",
        "subtitle": f"Toàn đội · snapshot KPI đầu ca sáng 06:00 ngày {_day(at, True)}"
                    + (f" · so sánh với 06:00 ngày {_day(before, True)}" if prev else ""),
        "data_as_of": iso(at), "kpis": kpis, "charts": charts, "tables": [table],
        "sources": [f"fleet-db, bảng KPI đầu ca kpi_snapshot (tool fleet_get_dashboard): snapshot 06:00 ngày {days}",
                    "Tỷ lệ sẵn sàng toàn đội = Σ xe sẵn sàng / Σ tổng xe × 100 của các điểm; tổng xe = sẵn sàng + sửa "
                    "chữa + bảo dưỡng + chờ sạc + khóa pháp lý"],
    }
    summary = {"snapshot": iso(at), "snapshot_so_sanh": iso(before) if prev else None, "toan_doi": now,
               "toan_doi_so_sanh": prev,
               "khu_vuc": {area: {"tong_xe": _scope_counts(areas[area])["tong_xe"],
                                  "ty_le_san_sang": areas[area].get("ty_le_san_sang"),
                                  "ty_le_dap_ung_nhu_cau": areas[area].get("ty_le_dap_ung_nhu_cau")}
                           for area in area_ids},
               "dinh_nghia": DASHBOARD_DEFINITION}
    return spec, summary, notes


def fleet_get_dashboard(db: Database, ngay: str = "") -> Metric:
    """Spec dashboard đội xe từ snapshot 06:00 của `ngay` (trống = ngày của sim_now); snapshot chưa nhả (sau sim_now) thì
    dùng snapshot 06:00 gần nhất đã có và ghi chú."""
    domain = DOMAINS["kpi"]
    wanted = parse_day(ngay, "ngay")

    def compute(conn: psycopg.Connection, clock: Clock) -> tuple[dict[str, Any], list[str]]:
        notes: list[str] = []
        now = clock.sim_now.astimezone(VN)
        latest = now.date() if now >= _morning(now.date()) else now.date() - timedelta(days=1)
        day = wanted or now.date()
        if day > latest:
            notes.append(f"Snapshot 06:00 ngày {day:%d/%m/%Y} chưa có tại sim_now ({iso(clock.sim_now)}): dùng ngày "
                         f"{latest:%d/%m/%Y}.")
            day = latest
        moments = [_morning(day - timedelta(days=offset)) for offset in range(DASHBOARD_TREND_DAYS, -1, -1)]
        # View api_noti_bot.kpi_snapshot chỉ trả ts ≤ sim_now (quy tắc nhả dữ liệu do PostgreSQL áp).
        index = snapshot_index(_fetch(conn, "SELECT ts, pham_vi, scope_id, kpi, gia_tri FROM api_noti_bot.kpi_snapshot "
                                            "WHERE ts = ANY(%s)", [moments]))
        available = [moment for moment in moments if (fleet_totals(index.get(moment)) or {}).get("tong_xe")]
        if not available:
            raise ToolError("no_data", f"không có snapshot KPI 06:00 nào từ {moments[0]:%d/%m/%Y} tới {day:%d/%m/%Y} "
                                       f"(sim_now {iso(clock.sim_now)}); chọn ngày khác (ngay)")
        at = available[-1]
        if at != moments[-1]:
            notes.append(f"Không có snapshot 06:00 ngày {day:%d/%m/%Y}: dùng snapshot 06:00 ngày {_day(at, True)}.")
        spec, summary, more = dashboard_spec(index, at)
        return {"data_as_of": iso(at), **summary, "spec": spec}, notes + more

    return _metric(db, domain, "fleet_get_dashboard", compute)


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
            return run(describe_tool_name(domain), {"view": view}, call)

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
            return run(export_tool_name(domain), args, call)

        server.tool(name=describe_tool_name(domain), description=(
            f"{domain.agent}. Danh mục dữ liệu miền {domain.key} trong DB mock đội xe: mỗi view có cột, kiểu, ý nghĩa, "
            f"cột thời gian, quy tắc nhả dữ liệu theo đồng hồ mô phỏng, số dòng thấy được tới sim_now; kèm sim_now hiện "
            f"tại và từ điển dữ liệu của miền (dictionary). Xem cột của từng view trước lần export đầu tiên của view đó "
            f"(không tham số: cột mọi view; view=...: ý nghĩa từng cột). View: {view_names(domain)}."),
            annotations=READ_ONLY)(describe_tool)
        server.tool(name=export_tool_name(domain), description=(
            f"{domain.agent}. Xuất một view của miền {domain.key} dạng CSV (dùng với result: file để tính trong sandbox; "
            f"timestamp ISO giờ VN). Chỉ dữ liệu đã có tới sim_now. View bắt buộc time_from/time_to: {required}. "
            f"Kèm metadata: sim_now, data_as_of, rows, truncated (vượt trần dòng/byte → cắt, cần thu hẹp).{as_of_note} "
            f"Cột sai → lỗi unknown_column kèm danh sách cột hợp lệ."),
            annotations=READ_ONLY)(export_tool)

    for domain in DOMAINS.values():
        add_domain(domain)
    _add_metric_tools(server, db, run)
    _flatten_schemas(server)
    return server


def _metric_result(metric: Metric) -> CallToolResult:
    text = json.dumps(metric.payload, ensure_ascii=False, separators=(",", ":"), default=str)
    return CallToolResult(content=[TextContent(type="text", text=text)],
                          **({"_meta": {DATA_VERSION_META_KEY: metric.data_version}} if metric.data_version else {}))


def _dashboard_result(metric: Metric) -> CallToolResult:
    """Nội dung = đúng spec của build_dashboard (binding `result: file` lưu thành file `.json` của run, sandbox đọc nguyên
    văn — model không gõ lại số); phần còn lại (mốc, số chính, hạn chế) đi trong `structuredContent` → tóm tắt model
    thấy. Tóm tắt quá trần thì bỏ dần phần phụ."""
    meta = dict(metric.payload)
    spec = meta.pop("spec")
    for key in ("dinh_nghia", "khu_vuc", "toan_doi_so_sanh"):
        if len(json.dumps(meta, ensure_ascii=False, default=str)) <= DASHBOARD_META_MAX_CHARS:
            break
        meta.pop(key, None)
    text = json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
    return CallToolResult(content=[TextContent(type="text", text=text)], structuredContent=meta,
                          **({"_meta": {DATA_VERSION_META_KEY: metric.data_version}} if metric.data_version else {}))


MOMENT_HELP = "Mốc (giờ VN): YYYY-MM-DD HH:MM; chỉ có ngày = hết ngày đó; trống = sim_now"
POINTS_HELP = "Tùy chọn: mã điểm cách nhau dấu phẩy (phạm vi); trống = mọi điểm"
GROUPS_HELP = ('Tùy chọn, chuỗi JSON nhóm → mã điểm, ví dụ {"<tên khu vực>": ["<mã điểm>", ...]}: thêm chỉ số theo '
               "từng nhóm (tính lại từ tử số, mẫu số)")
METRIC_NOTE = (" Một lời gọi trả JSON nhỏ (tử số, mẫu số, công thức, mốc, sim_now, data_as_of) — dùng thay export + "
               "sandbox_run khi câu hỏi là chỉ số này; câu hỏi khác vẫn export.")


def _add_metric_tools(server: MCPServer, db: Database,
                      run: Callable[[str, dict[str, Any], Callable[[], CallToolResult]], CallToolResult]) -> None:
    """Tool chỉ số (Spec 028, bổ sung 07/10/2026): mỗi tool thuộc một miền, chạy bằng role của miền đó."""
    a02, a03, a04 = (DOMAINS[key].agent for key in ("tinh_trang_xe", "ha_tang_sac", "nhu_cau_khu_vuc"))

    def san_sang(
        moc: Annotated[str, Field(max_length=40, description=MOMENT_HELP)] = "",
        moc_so_sanh: Annotated[str, Field(max_length=40, description=(
            "Mốc so sánh (giờ VN); trống = moc − 1 ngày (cùng giờ hôm trước); 'khong' = không so sánh"))] = "",
        diem_id: Annotated[str, Field(max_length=2000, description=POINTS_HELP)] = "",
        nhom_diem: Annotated[str, Field(max_length=4000, description=GROUPS_HELP)] = "",
        theo_diem: Annotated[bool, Field(description="true = thêm bảng theo từng điểm")] = False,
    ) -> CallToolResult:
        args = {"moc": moc, "moc_so_sanh": moc_so_sanh, "diem_id": diem_id, "nhom_diem": nhom_diem,
                "theo_diem": theo_diem}
        return run("fleet_get_readiness", args, lambda: _metric_result(
            fleet_get_readiness(db, moc, moc_so_sanh, diem_id, nhom_diem, theo_diem)))

    def chua_san_sang(
        moc: Annotated[str, Field(max_length=40, description=MOMENT_HELP)] = "",
        trang_thai: Annotated[str, Field(max_length=200, description=(
            "Tùy chọn: trạng thái cách nhau dấu phẩy (ví dụ SUA_CHUA); trống = mọi trạng thái chưa sẵn sàng"))] = "",
        trang_thai_con: Annotated[str, Field(max_length=200, description=(
            "Tùy chọn: trạng thái con cách nhau dấu phẩy (giá trị của từ điển dữ liệu)"))] = "",
        diem_id: Annotated[str, Field(max_length=2000, description=POINTS_HELP)] = "",
        chi_tiet: Annotated[bool, Field(description=(
            f"true = kèm chi tiết từng xe (tối đa {MAX_VEHICLE_DETAIL}); tự bật khi ≤ {AUTO_DETAIL} xe"))] = False,
    ) -> CallToolResult:
        args = {"moc": moc, "trang_thai": trang_thai, "trang_thai_con": trang_thai_con, "diem_id": diem_id,
                "chi_tiet": chi_tiet}
        return run("fleet_list_unready_vehicles", args, lambda: _metric_result(
            fleet_list_unready_vehicles(db, moc, trang_thai, trang_thai_con, diem_id, chi_tiet)))

    def tram_sac(
        moc: Annotated[str, Field(max_length=40, description=MOMENT_HELP)] = "",
        tu: Annotated[str, Field(max_length=40, description=(
            "Đầu khung (giờ VN) cho chỉ số trong khung [tu, moc]; trống = 00:00 ngày của moc"))] = "",
        station_id: Annotated[str, Field(max_length=500, description=(
            "Tùy chọn: mã trạm cách nhau dấu phẩy; trống = mọi trạm"))] = "",
    ) -> CallToolResult:
        args = {"moc": moc, "tu": tu, "station_id": station_id}
        return run("fleet_get_station_metrics", args, lambda: _metric_result(fleet_get_station_metrics(db, moc, tu, station_id)))

    def dap_ung(
        ngay: Annotated[str, Field(max_length=40, description="Ngày ca (YYYY-MM-DD, giờ VN); trống = ngày của sim_now")] = "",
        ca: Annotated[str, Field(max_length=40, description="Tùy chọn: sang, chieu, dem (cách nhau dấu phẩy); trống = cả ba")] = "",
        diem_id: Annotated[str, Field(max_length=2000, description=POINTS_HELP)] = "",
        nhom_diem: Annotated[str, Field(max_length=4000, description=GROUPS_HELP)] = "",
        he_so: Annotated[float, Field(ge=0, le=5, description=(
            "Tùy chọn: hệ số nhu cầu (Sheet hệ số trên Drive) để tính so_xe_can_dieu_chinh; 0 = không áp"))] = 0,
        theo_diem: Annotated[bool, Field(description="true = thêm bảng theo từng điểm")] = False,
    ) -> CallToolResult:
        args = {"ngay": ngay, "ca": ca, "diem_id": diem_id, "nhom_diem": nhom_diem, "he_so": he_so,
                "theo_diem": theo_diem}
        return run("fleet_get_demand_fulfillment", args, lambda: _metric_result(
            fleet_get_demand_fulfillment(db, ngay, ca, diem_id, nhom_diem, he_so, theo_diem)))

    def dashboard(
        ngay: Annotated[str, Field(max_length=40, description=(
            "Ngày của snapshot 06:00 (YYYY-MM-DD, giờ VN); trống = ngày của sim_now (chưa tới 06:00 thì hôm trước)"))] = "",
    ) -> CallToolResult:
        return run("fleet_get_dashboard", {"ngay": ngay}, lambda: _dashboard_result(fleet_get_dashboard(db, ngay)))

    server.tool(name="fleet_get_readiness", description=(
        f"{a02}. Tool chỉ số: tỷ lệ sẵn sàng (SAN_SANG, DANG_CHAY, DANG_SAC / mọi xe) và phân rã xe chưa sẵn sàng theo "
        f"(trang_thai, trang_thai_con) tổng 100% tại một mốc, so với mốc so sánh (mặc định cùng giờ hôm trước) kèm chênh "
        f"lệch theo nhóm; theo phạm vi điểm, nhóm điểm (khu vực) hoặc từng điểm.{METRIC_NOTE}"),
        annotations=READ_ONLY)(san_sang)
    server.tool(name="fleet_list_unready_vehicles", description=(
        f"{a02}. Tool chỉ số: các xe chưa sẵn sàng tại một mốc theo nhóm (trang_thai, trang_thai_con): mã xe, từ khi "
        f"nào, theo điểm; lệnh sửa chữa đang mở (xưởng, dự kiến xong), phụ tùng đang chờ (tồn kho, lead time, ngày có "
        f"hàng ước tính), biên bản giao nhận chưa xong.{METRIC_NOTE}"),
        annotations=READ_ONLY)(chua_san_sang)
    server.tool(name="fleet_get_station_metrics", description=(
        f"{a03}. Tool chỉ số: theo trạm tại một mốc — cổng tổng/hoạt động/lỗi (từ khi nào), xe đang sạc, xe đang chờ, "
        f"thời gian chờ, tỷ lệ sử dụng, nghẽn; trong khung [tu, moc] — phiên đến/bắt đầu, chờ TB và P90, lấp đầy, giờ "
        f"nghẽn. Trạm nghẽn/xếp hàng đứng trước.{METRIC_NOTE}"),
        annotations=READ_ONLY)(tram_sac)
    server.tool(name="fleet_get_demand_fulfillment", description=(
        f"{a04}. Tool chỉ số: cung–cầu theo ca của một ngày — số xe cần (và điều chỉnh theo hệ số nếu đưa), số xe mục "
        f"tiêu/tối thiểu, tài xế đăng ký/thực tế, chuyến, yêu cầu thất bại, tỷ lệ đáp ứng (chỉ giờ đã kết thúc); theo "
        f"phạm vi điểm, nhóm điểm (khu vực) hoặc từng điểm.{METRIC_NOTE}"),
        annotations=READ_ONLY)(dap_ung)
    server.tool(name="fleet_get_dashboard", description=(
        f"{DOMAINS['kpi'].agent} (miền kpi). Tool dashboard đội xe: một lời gọi đọc bảng KPI tính sẵn (kpi_snapshot) lúc "
        f"06:00 của một ngày và {DASHBOARD_TREND_DAYS} ngày trước, trả spec JSON sẵn cho build_dashboard.build (skill "
        "building-dashboards): ô KPI toàn đội (tỷ lệ sẵn sàng, xe sẵn sàng, xe chờ sạc so với 06:00 hôm trước; đáp ứng "
        "nhu cầu ca đêm khu vực thấp nhất), biểu đồ xu hướng 7 ngày, xe chưa sẵn sàng theo lý do, theo khu vực, bảng khu "
        "vực. Toàn đội tính lại từ tử số, mẫu số. Dùng với result: file; mốc và số chính ở structuredContent."),
        annotations=READ_ONLY)(dashboard)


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
