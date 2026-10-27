"""Trợ giúp test cho danh mục connector MCP (Spec 016 §2): ghi file danh mục tạm và trỏ env vào đó.

MCP server Google (Spec 018) bắt buộc bearer token chia sẻ: test đặt `CAI_GOOGLE_MCP_SHARED_TOKEN` một giá trị tổng hợp
(conftest) và mục `google-workspace` của danh mục khai `auth_ref` tới biến đó + `org_oauth: true` (`GOOGLE_ENTRY`).
`link_fake_account` đi hết luồng OAuth giả qua HTTP (start → callback với state một lần) cho một org hoặc một người.
"""

import importlib.util
import sys
import urllib.parse
from pathlib import Path

import httpx2
import yaml

from integrations.mcp_directory import DIRECTORY_FILE_ENV

GOOGLE_SERVER = Path(__file__).resolve().parents[2] / "tools" / "mcp_google" / "server.py"
NAMES = {"servicedesk": "Bàn dịch vụ (fixture)", "google-workspace": "Google Drive và Sheets"}
GOOGLE_TOKEN_ENV = "CAI_GOOGLE_MCP_SHARED_TOKEN"
GOOGLE_ENTRY = {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "org_oauth": True, "allow_write": True,
                "preview_tool": "sheets_preview_write", "max_output_chars": 30000,
                # Spec 039: phạm vi thư mục theo agent (`connector_scopes`) đi trong header server Google tự kiểm.
                "resource_scope": {"kind": "folders", "header": "X-Cai-Allowed-Folders"}}
SERVICEDESK_ENTRY = {"allow_write": True}
# Spec 175: mục Google như danh mục thật — hai chế độ tài khoản, mặc định Của từng người (tool tên thường dùng tài khoản của
# người hỏi khi org chưa chọn Dùng chung).
GOOGLE_TWO_MODES = {**GOOGLE_ENTRY, "user_oauth": True, "default_account_mode": "personal"}
# Spec 032: mục Google tài khoản cá nhân cũ (tool `personal_*`); Spec 175 ẩn nó (`listed: false`) trong danh mục thật.
PERSONAL_ID = "google-personal"
PERSONAL_ENTRY = {"auth_ref": f"env:{GOOGLE_TOKEN_ENV}", "user_oauth": True, "risk_tier": "RX", "allow_write": True}


def directory_yaml(urls: dict[str, str], **extra: dict) -> str:
    """YAML danh mục: mỗi connector_id → URL; `extra[connector_id]` thêm field (auth_ref, risk_tier...).

    Mục `google-workspace` mặc định có `GOOGLE_ENTRY` (bearer + org_oauth, Spec 018; `allow_write`, Spec 023); mục
    `servicedesk` mặc định `allow_write: true` (`_sample_b` bind tool ghi của fixture, Spec 022).
    """
    defaults = {"google-workspace": GOOGLE_ENTRY, "servicedesk": SERVICEDESK_ENTRY}
    return yaml.safe_dump({"connectors": [
        {"connector_id": key, "name": NAMES.get(key, key), "description": f"{key} (test)", "url": url,
         **extra.get(key, defaults.get(key, {}))}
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


def link_fake_account(server, org_id: str, *, subject: str | None = None, hint: str = "google-workspace",
                      email: str | None = None, write: bool = True) -> httpx2.Response:
    """Luồng OAuth giả của server Google chế độ fake cho `(org_id, subject)` (Spec 032, Spec 131): start (bearer) →
    callback với state một lần và code của màn đồng ý giả.

    subject None = tài khoản của org; subject không None = tài khoản cá nhân của user đó. `email` = danh tính Google giả
    (mặc định tài khoản demo); `write=False` = người dùng bỏ chọn quyền ghi trên màn đồng ý."""
    headers = {"Authorization": f"Bearer {server.token}", "X-Cai-Org-Id": org_id}
    body: dict[str, str] = {"return_hint": hint}
    if subject is not None:
        body["subject"] = subject
    started = httpx2.post(f"{server.origin}/admin/oauth/start", json=body, headers=headers)
    assert started.status_code == 200, started.text
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(started.json()["authorization_url"]).query)["state"][0]
    code = server.workspace.code_for(email, write=write, subject=subject)
    return httpx2.get(f"{server.origin}/oauth/callback", params={"state": state, "code": code})


__all__ = ["DIRECTORY_FILE_ENV", "GOOGLE_ENTRY", "GOOGLE_TWO_MODES", "SERVICEDESK_ENTRY", "GOOGLE_TOKEN_ENV", "directory_yaml", "link_fake_account",
           "load_google_server", "use_directory"]
