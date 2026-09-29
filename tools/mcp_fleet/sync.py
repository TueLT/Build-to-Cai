"""Đồng bộ mock data Green SM từ thư mục Google Drive (link-share công khai) về máy: `npm run fleet:sync`.

Không dùng credential Google: chỉ gọi các endpoint export công khai của file được chia sẻ bằng link.

- Thư mục: `https://drive.google.com/embeddedfolderview?id=<id>` (duyệt đệ quy thư mục con).
- Google Sheets: mỗi sheet (tab) một file CSV qua `export?format=csv&gid=<gid>`; danh sách tab đọc từ
  `htmlview`. Spreadsheet chỉ có một tab → `<tên>.csv`; nhiều tab → `<tên>__<tab>.csv`.
- Google Docs: `export?format=md` → `<tên>.md`.
- File thường (csv/md/txt tải lên Drive): tải nguyên, giữ tên.

Dữ liệu ghi vào thư mục tạm rồi thay thư mục đích (mặc định `.local/fleet_data`, gitignored) trong một bước,
nên lỗi giữa chừng không để lại bộ dữ liệu nửa cũ nửa mới. `_sync_manifest.json` ghi file nào lấy từ đâu.
CSV giữ nguyên giá trị hiển thị của Sheets; lỗi locale (dấu phẩy thập phân, lat/lon mất dấu chấm) do
MCP server fleet xử lý và báo qua `quality_flag`/`limitations`, không sửa ở đây.

Chạy: `npm run fleet:sync [-- --folder <id> --out <dir>]`.
"""

import argparse
import html
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FOLDER_ID = "1i6UU_kutZleQpach23anB_MU_zVexJua"
FOLDER_ENV = "CAI_FLEET_DRIVE_FOLDER_ID"
DEFAULT_OUT = REPO_ROOT / ".local" / "fleet_data"
MANIFEST = "_sync_manifest.json"
USER_AGENT = "Mozilla/5.0 (cai-fleet-sync)"
TIMEOUT_SECONDS = 60
MAX_BYTES = 20_000_000

ENTRY_RE = re.compile(r'href="([^"]+)" target="_blank">.*?flip-entry-title">([^<]+)<', re.S)
SHEET_TAB_RE = re.compile(r'items\.push\(\{name: "((?:[^"\\]|\\.)*)", pageUrl: "[^"]*", gid: "(\d+)"')
FILE_ID_RE = re.compile(r"/(?:d|folders)/([A-Za-z0-9_-]+)")
SAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

Fetch = Callable[[str], bytes]


class SyncError(Exception):
    pass


def http_fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 — URL cố định của Google
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SyncError(f"file vượt {MAX_BYTES} byte: {url}")
    return data


def safe_name(title: str) -> str:
    name = SAFE_NAME_RE.sub("_", html.unescape(title)).strip().strip(".")
    if not name:
        raise SyncError(f"tên file không hợp lệ: {title!r}")
    return name


def list_folder(folder_id: str, fetch: Fetch) -> list[tuple[str, str]]:
    """(href, tiêu đề) các mục trong một thư mục Drive link-share."""
    page = fetch(f"https://drive.google.com/embeddedfolderview?id={folder_id}").decode("utf-8")
    return [(html.unescape(href), html.unescape(title).strip()) for href, title in ENTRY_RE.findall(page)]


def sheet_tabs(sheet_id: str, fetch: Fetch) -> list[tuple[str, str]]:
    """(tên tab, gid) của một spreadsheet; rỗng khi không đọc được danh sách (khi đó export tab đầu)."""
    page = fetch(f"https://docs.google.com/spreadsheets/d/{sheet_id}/htmlview").decode("utf-8", "replace")
    tabs = []
    for raw_name, gid in SHEET_TAB_RE.findall(page):
        name = json.loads(f'"{raw_name}"')
        if (name, gid) not in tabs:
            tabs.append((name, gid))
    return tabs


def _file_id(href: str) -> str:
    match = FILE_ID_RE.search(href) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", href)
    if not match:
        raise SyncError(f"không đọc được file id từ {href}")
    return match.group(1)


def sync_folder(folder_id: str, out_dir: Path, fetch: Fetch = http_fetch) -> list[dict[str, str]]:
    """Tải cả cây thư mục vào `out_dir` (đã tồn tại, rỗng). Trả danh sách mục manifest."""
    manifest: list[dict[str, str]] = []

    def walk(current_id: str, rel: Path) -> None:
        for href, title in list_folder(current_id, fetch):
            name = safe_name(title)
            if "/folders/" in href:
                (out_dir / rel / name).mkdir(parents=True, exist_ok=True)
                walk(_file_id(href), rel / name)
                continue
            file_id = _file_id(href)
            target_dir = out_dir / rel
            target_dir.mkdir(parents=True, exist_ok=True)
            if "/spreadsheets/d/" in href:
                tabs = sheet_tabs(file_id, fetch) or [("", "")]
                for tab, gid in tabs:
                    suffix = "" if len(tabs) == 1 else f"__{safe_name(tab)}"
                    url = f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv"
                    url += f"&gid={gid}" if gid else ""
                    path = target_dir / f"{name}{suffix}.csv"
                    path.write_bytes(fetch(url))
                    manifest.append({"path": (rel / path.name).as_posix(), "kind": "sheet", "file_id": file_id,
                                     "tab": tab, "gid": gid})
            elif "/document/d/" in href:
                path = target_dir / f"{name}.md"
                path.write_bytes(fetch(f"https://docs.google.com/document/d/{file_id}/export?format=md"))
                manifest.append({"path": (rel / path.name).as_posix(), "kind": "document", "file_id": file_id})
            else:
                path = target_dir / name
                path.write_bytes(fetch(f"https://drive.google.com/uc?export=download&id={file_id}"))
                manifest.append({"path": (rel / path.name).as_posix(), "kind": "file", "file_id": file_id})

    walk(folder_id, Path())
    if not manifest:
        raise SyncError("thư mục Drive rỗng hoặc chưa chia sẻ bằng link")
    return manifest


def sync(folder_id: str, out: Path, fetch: Fetch = http_fetch, now: datetime | None = None) -> list[dict[str, str]]:
    """Tải vào thư mục tạm cạnh `out` rồi thay `out` bằng một lần đổi tên."""
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        entries = sync_folder(folder_id, staging, fetch)
        stamp = (now or datetime.now(UTC)).isoformat(timespec="seconds")
        (staging / MANIFEST).write_text(json.dumps({"folder_id": folder_id, "synced_at": stamp, "files": entries},
                                                   ensure_ascii=False, indent=2), encoding="utf-8")
        backup = out.with_name(f".{out.name}-old")
        if backup.exists():
            shutil.rmtree(backup)
        if out.exists():
            out.rename(backup)
        staging.rename(out)
        if backup.exists():
            shutil.rmtree(backup)
        return entries
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Tải mock data Green SM (Drive link-share) về .local/fleet_data")
    parser.add_argument("--folder", default=os.environ.get(FOLDER_ENV, "").strip() or DEFAULT_FOLDER_ID,
                        help=f"id thư mục Drive (mặc định {FOLDER_ENV} hoặc thư mục seed)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="thư mục đích (mặc định .local/fleet_data)")
    args = parser.parse_args()
    out = Path(args.out)
    if not out.is_absolute():
        out = (Path(os.environ["INIT_CWD"]) if os.environ.get("INIT_CWD") else REPO_ROOT) / out
    try:
        entries = sync(args.folder, out)
    except (SyncError, OSError) as error:
        raise SystemExit(f"[fleet-sync] lỗi: {error}") from None
    for entry in entries:
        print(f"[fleet-sync] {entry['kind']:<8} {entry['path']}")
    print(f"[fleet-sync] {len(entries)} file → {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
