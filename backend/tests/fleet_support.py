"""Trợ giúp test không cần PostgreSQL cho connector fleet-db của showcase GSM."""

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FLEET_DB_DIR = REPO / "tools" / "fleet_db"
FLEET_SERVER_DIR = REPO / "tools" / "mcp_fleet_db"
FLEET_TEMPLATE = REPO / "templates" / "green_sm_fleet"


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Không nạp được module test {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_fleet_db_server():
    return _load("cai_mcp_fleet_db_server", FLEET_SERVER_DIR / "server.py")


def load_fleet_db_tools():
    if str(FLEET_DB_DIR) not in sys.path:
        sys.path.insert(0, str(FLEET_DB_DIR))
    return _load("load_postgres", FLEET_DB_DIR / "load_postgres.py")
