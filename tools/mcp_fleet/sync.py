"""Đồng bộ mock data Green SM từ thư mục Google Drive (link-share công khai) về máy: `npm run fleet:sync`.

Không dùng credential Google: chỉ gọi các endpoint export công khai của file được chia sẻ bằng link.

- Thư mục: `https://drive.google.com/embeddedfolderview?id=<id>` (duyệt đệ quy thư mục con).
- Google Sheets: mỗi sheet (tab) một file CSV qua `export?format=csv&gid=<gid>`; danh sách tab đọc từ
  `htmlview`. Spreadsheet chỉ có một tab → `<tên>.csv`; nhiều tab → `<tên>__<tab>.csv`.
- Google Docs: `export?format=md` → `<tên>.md`.
- File thường (csv/md/txt tải lên Drive): tải nguyên, giữ tên.

Dữ liệu ghi vào thư mục tạm rồi thay thư mục đích (mặc định `.local/fleet_data`, gitignored) trong một bước,
nên lỗi giữa chừng không để lại bộ dữ liệu nửa cũ nửa mới. `_sync_manifest.json` ghi file nào lấy từ đâu.

Phần duyệt và tải (`fetch_folder`: thư mục cùng tầng và từng file tải song song, tối đa `MAX_WORKERS`) dùng chung với
nguồn `drive` của MCP server (`drive_source.py`). HTTP 429/5xx được thử lại với thời gian chờ tăng dần (`with_retry`); export
Sheets/Docs trả trang HTML (file chưa chia sẻ bằng link) bị coi là lỗi.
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
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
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
MAX_WORKERS = 10  # số request song song tới Google
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RETRY_ATTEMPTS = 3
RETRY_BASE_SECONDS = 1.0
RETRY_MAX_SECONDS = 10.0

ENTRY_RE = re.compile(r'href="([^"]+)" target="_blank">.*?flip-entry-title">([^<]+)<', re.S)
SHEET_TAB_RE = re.compile(r'items\.push\(\{name: "((?:[^"\\]|\\.)*)", pageUrl: "[^"]*", gid: "(\d+)"')
FILE_ID_RE = re.compile(r"/(?:d|folders)/([A-Za-z0-9_-]+)")
SAFE_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

Fetch = Callable[[str], bytes]


class SyncError(Exception):
    pass


def http_fetch(url: str, timeout: float = TIMEOUT_SECONDS) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — URL cố định của Google
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SyncError(f"file vượt {MAX_BYTES} byte: {url}")
    return data


def with_retry(fetch: Fetch, *, attempts: int = RETRY_ATTEMPTS, base: float = RETRY_BASE_SECONDS,
               sleep: Callable[[float], None] = time.sleep) -> Fetch:
    """Thử lại khi Google trả 429/5xx: chờ `Retry-After` nếu có, không thì `base × 2^lần` (tối đa RETRY_MAX_SECONDS)."""
    def fetch_retrying(url: str) -> bytes:
        for attempt in range(attempts - 1):
            try:
                return fetch(url)
            except urllib.error.HTTPError as error:
                if error.code not in RETRY_STATUSES:
                    raise
                sleep(min(_retry_after(error) or base * 2 ** attempt, RETRY_MAX_SECONDS))
        return fetch(url)
    return fetch_retrying


def _retry_after(error: urllib.error.HTTPError) -> float | None:
    try:
        return max(0.0, float((error.headers or {}).get("Retry-After", "")))
    except (TypeError, ValueError):
        return None


def _parallel(fn: Callable, items: list, workers: int) -> list:
    """`fn` trên từng mục, song song tối đa `workers`, giữ thứ tự; lỗi đầu tiên hủy các việc chưa chạy và ném ra."""
    if not items:
        return []
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))), thread_name_prefix="fleet-drive")
    try:
        futures = [pool.submit(fn, item) for item in items]
        return [future.result() for future in futures]
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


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


@dataclass(frozen=True)
class Entry:
    """Một file sẽ tải: đường dẫn tương đối (posix) theo layout đồng bộ, loại, id Drive, URL export."""
    path: str
    kind: str  # sheet | document | file
    file_id: str
    url: str
    tab: str = ""
    gid: str = ""

    def manifest(self) -> dict[str, str]:
        item = {"path": self.path, "kind": self.kind, "file_id": self.file_id}
        return item | ({"tab": self.tab, "gid": self.gid} if self.kind == "sheet" else {})


def _walk(folder_id: str, fetch: Fetch, keep: Callable[[str], bool], workers: int) -> list[Entry | tuple[str, str]]:
    """Duyệt cây thư mục theo từng tầng (các thư mục cùng tầng đọc song song). Spreadsheet trả dạng (đường dẫn gốc, id)
    vì tên file phụ thuộc số tab; `keep` loại sớm file không cần."""
    found: list[Entry | tuple[str, str]] = []
    level: list[tuple[str, Path]] = [(folder_id, Path())]
    while level:
        listings = _parallel(lambda item: list_folder(item[0], fetch), level, workers)
        next_level: list[tuple[str, Path]] = []
        for (_, rel), listing in zip(level, listings):
            for href, title in listing:
                name = safe_name(title)
                if "/folders/" in href:
                    next_level.append((_file_id(href), rel / name))
                    continue
                file_id, base = _file_id(href), (rel / name).as_posix()
                if "/spreadsheets/d/" in href:
                    if keep(f"{base}.csv"):
                        found.append((base, file_id))
                elif "/document/d/" in href:
                    if keep(f"{base}.md"):
                        found.append(Entry(f"{base}.md", "document", file_id,
                                           f"https://docs.google.com/document/d/{file_id}/export?format=md"))
                elif keep(base):
                    found.append(Entry(base, "file", file_id,
                                       f"https://drive.google.com/uc?export=download&id={file_id}"))
        level = next_level
    return found


def _sheet_entries(base: str, file_id: str, fetch: Fetch) -> list[Entry]:
    tabs = sheet_tabs(file_id, fetch) or [("", "")]
    entries = []
    for tab, gid in tabs:
        suffix = "" if len(tabs) == 1 else f"__{safe_name(tab)}"
        url = f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv" + (f"&gid={gid}" if gid else "")
        entries.append(Entry(f"{base}{suffix}.csv", "sheet", file_id, url, tab, gid))
    return entries


def _download(entry: Entry, fetch: Fetch) -> bytes:
    data = fetch(entry.url)
    head = data[:512].lstrip().lower()
    if entry.kind != "file" and head.startswith((b"<!doctype html", b"<html")):
        raise SyncError(f"{entry.path}: Drive trả trang HTML thay vì dữ liệu (file chưa chia sẻ bằng link?)")
    return data


def fetch_folder(folder_id: str, fetch: Fetch, wanted: set[str] | None = None,
                 workers: int = MAX_WORKERS) -> tuple[list[Entry], dict[str, bytes]]:
    """Duyệt và tải cả cây thư mục: (các file theo thứ tự duyệt, nội dung theo đường dẫn). `wanted` = chỉ tải các đường
    dẫn này. Mỗi file (spreadsheet: danh sách tab rồi export) là một việc, chạy song song tối đa `workers`. Export
    Sheets/Docs trả HTML → SyncError; không có file nào → SyncError; lỗi bất kỳ file nào → ném ra (không trả bộ thiếu)."""
    def keep(path: str) -> bool:
        return wanted is None or path in wanted

    def load(item: Entry | tuple[str, str]) -> list[tuple[Entry, bytes]]:
        entries = _sheet_entries(*item, fetch) if isinstance(item, tuple) else [item]
        return [(entry, _download(entry, fetch)) for entry in entries if keep(entry.path)]

    pairs = [pair for group in _parallel(load, _walk(folder_id, fetch, keep, workers), workers) for pair in group]
    if not pairs:
        raise SyncError("thư mục Drive rỗng hoặc chưa chia sẻ bằng link")
    return [entry for entry, _ in pairs], {entry.path: data for entry, data in pairs}


def sync_folder(folder_id: str, out_dir: Path, fetch: Fetch = http_fetch) -> list[dict[str, str]]:
    """Tải cả cây thư mục vào `out_dir` (đã tồn tại, rỗng). Trả danh sách mục manifest."""
    entries, contents = fetch_folder(folder_id, fetch)
    for path, data in contents.items():
        target = out_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return [entry.manifest() for entry in entries]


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
        entries = sync(args.folder, out, with_retry(http_fetch))
    except (SyncError, OSError) as error:
        raise SystemExit(f"[fleet-sync] lỗi: {error}") from None
    for entry in entries:
        print(f"[fleet-sync] {entry['kind']:<8} {entry['path']}")
    print(f"[fleet-sync] {len(entries)} file → {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
