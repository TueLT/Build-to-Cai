"""Trợ giúp test cho connector fleet-db (Spec 028/033, Template green_sm_fleet): MCP server `tools/mcp_fleet_db` + DB
mock đội xe (`tools/fleet_db`, bộ sinh của team AI).

- `load_fleet_db_server()` / `load_fleet_db_tools()` nạp module server và bộ nạp DB (tên riêng, không trùng `server.py`
  của MCP server khác).
- `build_fleet_test_db(database_url)` dựng database `<database test>_fleet` trên cùng cluster: schema 001 + 010 + 011 +
  **slice** `SLICE_FROM…SLICE_TO` của bộ sinh (vài giây; không cần bộ đủ ~0,9 GB): 8 ngày lịch sử KPI trước tình huống
  MVP, ngày MVP, rồi các ngày tương lai tới hết đợt E1 (13/10) để thử nhả dữ liệu tương lai theo đồng hồ. Bằng chứng của
  MVP/E1–E4 (lệnh sửa chữa, biên bản, tồn kho) và kế hoạch sạc 92 ngày luôn có trong slice. Không tạo user đăng nhập:
  server kết nối bằng user của database test + `options=-c role=<role miền>` nên quyền đúng bằng role miền (PostgreSQL
  vẫn là nơi từ chối đọc chéo miền/raw).
- `fleet_db_session()` chạy server trong thread trên cổng trống với token chia sẻ tổng hợp, trỏ `CAI_MCP_DIRECTORY_FILE`
  tới danh mục có mục `fleet-db` (kèm servicedesk/google của phiên test) và bật `CAI_SANDBOX_BACKEND` (Template bind
  `sandbox_run`; seed bị từ chối khi sandbox tắt). `urls=None` → server không có DB (đủ cho validate/discover).
  Khôi phục env khi thoát. Không gọi mạng ngoài loopback, không gọi model thật.
"""

import importlib.util
import os
import secrets
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from integrations.mcp_directory import DIRECTORY_FILE_ENV

REPO = Path(__file__).resolve().parents[2]
FLEET_DB_DIR = REPO / "tools" / "fleet_db"
FLEET_SERVER_DIR = REPO / "tools" / "mcp_fleet_db"
FLEET_TOKEN_ENV = "CAI_FLEET_DB_MCP_SHARED_TOKEN"
SANDBOX_ENV = "CAI_SANDBOX_BACKEND"
FLEET_TEMPLATE = REPO / "templates" / "green_sm_fleet"
FLEET_PEOPLE = REPO / "configs" / "environments" / "local" / "people-green-sm.yaml"
FLEET_SPACES = REPO / "configs" / "environments" / "local" / "spaces-green-sm.yaml"
FLEET_ENTRY = {"auth_ref": f"env:{FLEET_TOKEN_ENV}", "risk_tier": "R", "timeout_seconds": 60, "max_output_chars": 20000,
               # Spec 052: như danh mục local — tái dùng kết quả đọc trong một request khi server khai data_version.
               "reuse_tools": [f"fleet_{kind}_{domain}" for kind in ("describe", "export")
                               for domain in ("vehicles", "charging", "demand", "kpi")]
               + ["fleet_get_readiness", "fleet_list_unready_vehicles", "fleet_get_station_metrics",
                  "fleet_get_demand_fulfillment"],
               # R-03: export hẹp hơn dùng lại file đã export trong request.
               "reuse_cover_args": {"columns": "columns", "filters": "filters", "limit": "limit"}}
CONNECTOR_ID = "fleet-db"
PERSONAL_ID = "google-personal"
PERSONAL_ENTRY = {"auth_ref": "env:CAI_GOOGLE_MCP_SHARED_TOKEN", "user_oauth": True, "risk_tier": "RX",
                  "allow_write": True}
# Slice của bộ sinh: 8 ngày lịch sử KPI trước mốc MVP (cooldown, trung bình 7 ngày), ngày MVP 29/09 và tương lai tới
# hết đợt E1 (13/10, lỗi cổng ST05).
SLICE_FROM, SLICE_TO = date(2026, 9, 21), date(2026, 10, 14)


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def fleet_people():
    """Người demo với role GSM khi test cho một org chạy thẳng Template green_sm_fleet: role ở org gốc
    (`people-green-sm.yaml`, admin giữ org-admin) cộng role của họ trong space "Ban Quản lý đội xe" (`spaces-green-sm.yaml`).
    Từ 19/10/2026 org gốc chỉ chạy Template quản trị (Spec 087 §11) nên role GSM chỉ nằm ở file space."""
    from template.people import load_people_file

    people = load_people_file(FLEET_PEOPLE)
    (space,) = yaml.safe_load(FLEET_SPACES.read_text(encoding="utf-8"))["spaces"]
    roles = {member["member_id"]: tuple(member["role_ids"]) for member in space["members"]}
    return people.model_copy(update={"people": tuple(
        person.model_copy(update={"role_ids": (*person.role_ids, *roles.get(person.principal_id, ()))})
        for person in people.people)})


def load_fleet_db_server():
    return _load("cai_mcp_fleet_db_server", FLEET_SERVER_DIR / "server.py")


def load_fleet_db_tools():
    """Module `load_postgres` (bộ nạp) và `clock` của tools/fleet_db."""
    if str(FLEET_DB_DIR) not in sys.path:
        sys.path.insert(0, str(FLEET_DB_DIR))
    return _load("load_postgres", FLEET_DB_DIR / "load_postgres.py")


def fleet_db_name(database_url: str) -> str:
    return f"{urlsplit(database_url).path.lstrip('/')}_fleet"


def build_fleet_test_db(database_url: str, *, first_day: date = SLICE_FROM, last_day: date = SLICE_TO) -> dict:
    """Dựng lại (xóa nếu có) database fleet của phiên test; trả `admin_url` và `urls` theo miền (SET ROLE)."""
    lp = load_fleet_db_tools()
    from psycopg import sql

    plain = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    name = fleet_db_name(plain)
    with lp.connect(plain, autocommit=True) as admin:
        if lp.database_exists(admin, name):
            lp.drop_database(admin, name)
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(sql.Identifier(name)))
    url = lp.with_database(plain, name)
    result = lp.build_database(url, first_day=first_day, last_day=last_day, progress=lambda _message: None)
    server = load_fleet_db_server()
    urls = {domain.key: lp.with_database(plain, name, role=domain.role) for domain in server.DOMAINS.values()}
    return {"name": name, "admin_url": url, "urls": urls, "result": result}


def set_clock(admin_url: str, *, mode: str, at: str | None = None, speed: float | None = None) -> None:
    """Đặt đồng hồ mô phỏng của database test (giờ có múi giờ, ví dụ '2026-09-29 06:00+07')."""
    lp = load_fleet_db_tools()
    with lp.connect(admin_url, autocommit=True) as conn:
        if mode == "frozen":
            conn.execute("UPDATE sim.clock_control SET mode = 'frozen', frozen_at = %s, anchor_sim = NULL, "
                         "anchor_wall = NULL, speed = NULL WHERE id", (at,))
        elif mode == "accelerated":
            conn.execute("UPDATE sim.clock_control SET mode = 'accelerated', frozen_at = NULL, anchor_sim = %s, "
                         "anchor_wall = now(), speed = %s WHERE id", (at, speed))
        else:
            conn.execute("UPDATE sim.clock_control SET mode = 'real', frozen_at = NULL, anchor_sim = NULL, "
                         "anchor_wall = NULL, speed = NULL WHERE id")


def directory_with_fleet_db(fleet_url: str) -> str:
    """Danh mục phiên test hiện có (servicedesk, google) + mục `fleet-db`."""
    current = os.environ.get(DIRECTORY_FILE_ENV)
    connectors = []
    if current and Path(current).is_file():
        connectors = [entry for entry in (yaml.safe_load(Path(current).read_text(encoding="utf-8")) or {})
                      .get("connectors", []) if entry.get("connector_id") != CONNECTOR_ID]
    connectors.append({"connector_id": CONNECTOR_ID, "name": "DB mock đội xe (test)", "description": "fleet-db (test)",
                       "url": fleet_url, **FLEET_ENTRY})
    # Spec 057: A01 (lịch họp) bind tool `calendar_*` (server: `personal_calendar_*`) + calendar_find_free_slots qua mục
    # Google cá nhân (`user_oauth`, Spec 032) — cùng server Google fake của phiên test với mục `google-workspace`.
    google = next((entry for entry in connectors if entry.get("connector_id") == "google-workspace"), None)
    if google is not None and not any(entry.get("connector_id") == PERSONAL_ID for entry in connectors):
        connectors.append({"connector_id": PERSONAL_ID, "name": "Google cá nhân (test)",
                           "description": "google-personal (test)", "url": google["url"], **PERSONAL_ENTRY})
    return yaml.safe_dump({"connectors": connectors}, allow_unicode=True, sort_keys=False)


@contextmanager
def fleet_db_session(tmp_dir: Path, *, urls: dict[str, str] | None = None, call_log: Path | None = None,
                     max_bytes: int | None = None):
    server_module = load_fleet_db_server()
    saved = {name: os.environ.get(name) for name in (FLEET_TOKEN_ENV, DIRECTORY_FILE_ENV, SANDBOX_ENV)}
    os.environ[FLEET_TOKEN_ENV] = saved[FLEET_TOKEN_ENV] or f"test-fleet-db-{secrets.token_hex(8)}"
    os.environ[SANDBOX_ENV] = "openai_code_interpreter"
    server = server_module.start_in_thread(token=os.environ[FLEET_TOKEN_ENV], urls=urls or {}, call_log=call_log,
                                           max_bytes=max_bytes or server_module.DEFAULT_MAX_FILE_BYTES)
    directory = tmp_dir / "mcp-directory-fleet-db.yaml"
    directory.write_text(directory_with_fleet_db(server.url), encoding="utf-8")
    os.environ[DIRECTORY_FILE_ENV] = str(directory)
    try:
        yield server
    finally:
        server.stop()
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
