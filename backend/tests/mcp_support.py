"""Trợ giúp test cho danh mục connector MCP (Spec 016 §2): ghi file danh mục tạm và trỏ env vào đó."""

import importlib.util
import sys
from pathlib import Path

import yaml

from integrations.mcp_directory import DIRECTORY_FILE_ENV

GOOGLE_SERVER = Path(__file__).resolve().parents[2] / "tools" / "mcp_google" / "server.py"
NAMES = {"servicedesk": "Bàn dịch vụ (fixture)", "google-workspace": "Google Drive và Sheets"}


def directory_yaml(urls: dict[str, str], **extra: dict) -> str:
    """YAML danh mục: mỗi connector_id → URL; `extra[connector_id]` thêm field (auth_ref, risk_tier...)."""
    return yaml.safe_dump({"connectors": [
        {"connector_id": key, "name": NAMES.get(key, key), "description": f"{key} (test)", "url": url,
         **extra.get(key, {})}
        for key, url in urls.items()]}, allow_unicode=True, sort_keys=False)


def use_directory(monkeypatch, tmp_path: Path, urls: dict[str, str], **extra: dict) -> Path:
    """Đặt `CAI_MCP_DIRECTORY_FILE` tới danh mục mới cho riêng một test (monkeypatch tự khôi phục)."""
    path = tmp_path / "mcp-directory.yaml"
    path.write_text(directory_yaml(urls, **extra), encoding="utf-8")
    monkeypatch.setenv(DIRECTORY_FILE_ENV, str(path))
    return path


def load_google_server():
    """Nạp `tools/mcp_google/server.py` dưới tên riêng (tránh trùng module `server`)."""
    name = "cai_mcp_google_server"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, GOOGLE_SERVER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


__all__ = ["DIRECTORY_FILE_ENV", "directory_yaml", "load_google_server", "use_directory"]
