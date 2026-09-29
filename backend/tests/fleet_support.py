"""Trợ giúp test cho MCP server fleet (`tools/mcp_fleet`, Template green_sm_fleet).

- `load_fleet()` nạp các module của server (thêm `tools/mcp_fleet` vào `sys.path`; server nạp dưới tên riêng để không
  trùng `server.py` của MCP server khác).
- `fleet_session()` chạy server trong thread trên cổng trống với token chia sẻ tổng hợp, dữ liệu = bản seed đóng băng
  (hoặc `provider` truyền vào, ví dụ nguồn drive với HTTP giả), và trỏ `CAI_MCP_DIRECTORY_FILE` tới danh mục có mục
  `fleet` (kèm servicedesk/google của phiên test). Khôi phục env khi thoát. Test không gọi mạng ngoài loopback, không gọi model thật.
"""

import importlib.util
import os
import secrets
import sys
from contextlib import contextmanager
from pathlib import Path

import yaml

from integrations.mcp_directory import DIRECTORY_FILE_ENV

REPO = Path(__file__).resolve().parents[2]
FLEET_DIR = REPO / "tools" / "mcp_fleet"
FLEET_TOKEN_ENV = "CAI_FLEET_MCP_SHARED_TOKEN"
FLEET_TEMPLATE = REPO / "templates" / "green_sm_fleet"
FLEET_ENTRY = {"auth_ref": f"env:{FLEET_TOKEN_ENV}", "risk_tier": "R"}


def load_fleet():
    """Module server của fleet (các module khác import được sau khi gọi hàm này)."""
    if str(FLEET_DIR) not in sys.path:
        sys.path.insert(0, str(FLEET_DIR))
    name = "cai_mcp_fleet_server"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, FLEET_DIR / "server.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def directory_with_fleet(fleet_url: str) -> str:
    """Danh mục phiên test hiện có (servicedesk, google) + mục `fleet`."""
    current = os.environ.get(DIRECTORY_FILE_ENV)
    connectors = []
    if current and Path(current).is_file():
        connectors = [entry for entry in (yaml.safe_load(Path(current).read_text(encoding="utf-8")) or {})
                      .get("connectors", []) if entry.get("connector_id") != "fleet"]
    connectors.append({"connector_id": "fleet", "name": "Đội xe Green SM (test)", "description": "fleet (test)",
                       "url": fleet_url, **FLEET_ENTRY})
    return yaml.safe_dump({"connectors": connectors}, allow_unicode=True, sort_keys=False)


@contextmanager
def fleet_session(tmp_dir: Path, *, call_log: Path | None = None, provider=None):
    server_module = load_fleet()
    saved = {name: os.environ.get(name) for name in (FLEET_TOKEN_ENV, DIRECTORY_FILE_ENV)}
    os.environ[FLEET_TOKEN_ENV] = saved[FLEET_TOKEN_ENV] or f"test-fleet-{secrets.token_hex(8)}"
    server = server_module.start_in_thread(token=os.environ[FLEET_TOKEN_ENV], data_dir=FLEET_DIR / "fixtures" / "seed",
                                           call_log=call_log, provider=provider)
    directory = tmp_dir / "mcp-directory-fleet.yaml"
    directory.write_text(directory_with_fleet(server.url), encoding="utf-8")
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
