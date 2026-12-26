"""Kiểm tra nhanh showcase GSM trước khi trình diễn; không ghi dữ liệu hay in secret/ID Drive."""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
SLOT_ENVS = (
    "GSM_DRIVE_ROOT",
    "GSM_DRIVE_QUY_DINH_CHUNG",
    "GSM_DRIVE_DOI_XE",
    "GSM_DRIVE_KY_THUAT",
    "GSM_DRIVE_TRAM_SAC",
    "GSM_DRIVE_DIEU_PHOI",
    "GSM_DRIVE_CANH_BAO",
    "GSM_DRIVE_KE_HOACH",
    "GSM_DRIVE_PHUONG_AN",
    "GSM_DRIVE_BAO_CAO",
)


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


def get_json(url: str, user: str | None = None) -> dict:
    headers = {"Accept": "application/json"}
    if user:
        headers["X-Dev-User"] = user
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preflight showcase GSM")
    parser.add_argument("--origin", default="http://127.0.0.1:5173", help="origin web đang chạy")
    parser.add_argument("--allow-offline-drive", action="store_true",
                        help="không fail khi Google chưa kết nối (demo chỉ Fleet DB)")
    args = parser.parse_args(argv)
    failures: list[str] = []
    warnings: list[str] = []

    missing = [name for name in SLOT_ENVS if not os.environ.get(name, "").strip()]
    if missing:
        failures.append(f"thiếu {len(missing)}/10 biến slot Drive")
    else:
        print("[ĐẠT] 10/10 slot Google Drive đã cấu hình ngoài repo")

    for port, label in ((5173, "web"), (8766, "Google MCP"), (8768, "Fleet MCP")):
        if port_open(port):
            print(f"[ĐẠT] {label} đang nghe ở cổng {port}")
        else:
            failures.append(f"{label} chưa chạy ở cổng {port}")

    origin = args.origin.rstrip("/")
    try:
        ready = get_json(f"{origin}/api/health/ready")
        if ready.get("status") == "ready":
            print("[ĐẠT] API và migration database sẵn sàng")
        else:
            failures.append(f"API chưa ready: {ready}")
    except (OSError, ValueError, urllib.error.URLError) as error:
        failures.append(f"không đọc được API readiness: {error}")

    try:
        accounts = get_json(f"{origin}/api/v1/connectors/my/google-workspace/accounts", "user-fleet-manager")
        if accounts.get("accounts"):
            print(f"[ĐẠT] Google Workspace đã kết nối ({len(accounts['accounts'])} tài khoản)")
        else:
            warnings.append("Google Workspace chưa có tài khoản của Quản lý phụ trách đội xe")
    except (OSError, ValueError, urllib.error.URLError) as error:
        warnings.append(f"không kiểm tra được tài khoản Google: {error}")

    try:
        consents = get_json(f"{origin}/api/v1/connectors/my/consents", "user-fleet-manager")
        matching = [item for item in consents.get("items", []) if item.get("connector_id") == "google-workspace"]
        if matching:
            print(f"[ĐẠT] Agent đã được consent dùng Google Workspace ({len(matching)} grant)")
        else:
            warnings.append("chưa consent agent dùng tài khoản Google Workspace")
    except (OSError, ValueError, urllib.error.URLError) as error:
        warnings.append(f"không kiểm tra được consent Google: {error}")

    sys.path.insert(0, str(REPO))
    try:
        from tools.mcp_fleet_db.server import Database, fleet_get_readiness, urls_from_env

        metric = fleet_get_readiness(Database(urls_from_env()), moc_so_sanh="khong").payload
        current = metric["moc"]
        print("[ĐẠT] Fleet DB: "
              f"{current['so_xe_san_sang']}/{current['tong_xe']} xe sẵn sàng "
              f"({current['ty_le_san_sang']}%), quality={metric['quality_flag']}")
        if metric["quality_flag"] != "ok":
            failures.append(f"Fleet DB quality={metric['quality_flag']}")
    except Exception as error:  # preflight cần gom mọi lỗi cấu hình thành một báo cáo ngắn
        failures.append(f"Fleet DB không đọc được: {type(error).__name__}: {error}")

    for warning in warnings:
        print(f"[CẦN THAO TÁC] {warning}")
    for failure in failures:
        print(f"[LỖI] {failure}")

    if failures:
        return 1
    if warnings and not args.allow_offline_drive:
        print("Preflight chưa hoàn tất: kết nối và consent Google, hoặc dùng --allow-offline-drive.")
        return 2
    print("PREFLIGHT ĐẠT" + (" (Drive offline)" if warnings else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
