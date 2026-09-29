"""`npm run fleet:sync` (tools/mcp_fleet/sync.py) với lớp HTTP giả: không gọi Google/Drive.

Kiểm: duyệt thư mục con, Sheets → CSV theo từng tab (một tab → `<tên>.csv`, nhiều tab → `<tên>__<tab>.csv`), Docs →
Markdown, manifest, thay thư mục đích trong một bước (lỗi giữa chừng giữ nguyên dữ liệu cũ), thư mục rỗng báo lỗi.
"""

import json

import pytest

from tests.fleet_support import load_fleet

load_fleet()
import sync  # noqa: E402 — tools/mcp_fleet/sync.py

ROOT, SUB = "root-folder", "sub-folder"


def entry(href: str, title: str) -> str:
    return (f'<div class="flip-entry"><a href="{href}" target="_blank"><div class="flip-entry-info">'
            f'<div class="flip-entry-title">{title}</div></div></a></div>')


PAGES = {
    f"https://drive.google.com/embeddedfolderview?id={ROOT}": "".join([
        entry(f"https://drive.google.com/drive/folders/{SUB}", "00_shared"),
        entry("https://docs.google.com/document/d/doc-readme/edit?usp=drive_web", "README &amp; ghi chú"),
    ]),
    f"https://drive.google.com/embeddedfolderview?id={SUB}": "".join([
        entry("https://docs.google.com/spreadsheets/d/sheet-one/edit?usp=drive_web", "kpi_snapshot"),
        entry("https://docs.google.com/spreadsheets/d/sheet-two/edit?usp=drive_web", "calendar"),
        entry("https://drive.google.com/file/d/file-csv/view?usp=drive_web", "raw.csv"),
    ]),
    "https://docs.google.com/spreadsheets/d/sheet-one/htmlview":
        'items.push({name: "Untitled", pageUrl: "x", gid: "11"});',
    "https://docs.google.com/spreadsheets/d/sheet-two/htmlview":
        'items.push({name: "Năm 2026", pageUrl: "x", gid: "21"});items.push({name: "Ghi chú", pageUrl: "y", gid: "22"});',
    "https://docs.google.com/spreadsheets/d/sheet-one/export?format=csv&gid=11": "ts,diem_id,ca,kpi,gia_tri\n",
    "https://docs.google.com/spreadsheets/d/sheet-two/export?format=csv&gid=21": "ngay,thu\n2026-12-28,T2\n",
    "https://docs.google.com/spreadsheets/d/sheet-two/export?format=csv&gid=22": "ghi_chu\nx\n",
    "https://docs.google.com/document/d/doc-readme/export?format=md": "# README\n",
    "https://drive.google.com/uc?export=download&id=file-csv": "a,b\n1,2\n",
}


def fake_fetch(calls: list[str], fail_on: str | None = None):
    def fetch(url: str) -> bytes:
        calls.append(url)
        if fail_on and fail_on in url:
            raise OSError("mạng giả lỗi")
        if url not in PAGES:
            raise AssertionError(f"URL không mong đợi: {url}")
        return PAGES[url].encode("utf-8")
    return fetch


def test_sync_downloads_tree_sheets_per_tab_docs_and_manifest(tmp_path):
    calls: list[str] = []
    out = tmp_path / "fleet_data"
    entries = sync.sync(ROOT, out, fake_fetch(calls))
    files = sorted(path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file())
    assert files == ["00_shared/calendar__Ghi chú.csv", "00_shared/calendar__Năm 2026.csv", "00_shared/kpi_snapshot.csv",
                     "00_shared/raw.csv", "README & ghi chú.md", "_sync_manifest.json"]
    assert (out / "00_shared" / "kpi_snapshot.csv").read_text(encoding="utf-8").startswith("ts,diem_id")
    manifest = json.loads((out / "_sync_manifest.json").read_text(encoding="utf-8"))
    assert manifest["folder_id"] == ROOT and len(manifest["files"]) == len(entries) == 5
    assert {item["kind"] for item in manifest["files"]} == {"sheet", "document", "file"}
    assert all(url.startswith(("https://drive.google.com/", "https://docs.google.com/")) for url in calls)


def test_sync_failure_keeps_previous_data(tmp_path):
    out = tmp_path / "fleet_data"
    out.mkdir()
    (out / "old.csv").write_text("cũ", encoding="utf-8")
    with pytest.raises(OSError):
        sync.sync(ROOT, out, fake_fetch([], fail_on="gid=22"))
    assert [path.name for path in out.iterdir()] == ["old.csv"]
    assert [path.name for path in tmp_path.iterdir()] == ["fleet_data"]  # không để lại thư mục tạm


def test_sync_replaces_previous_data_and_rejects_empty_folder(tmp_path):
    out = tmp_path / "fleet_data"
    out.mkdir()
    (out / "old.csv").write_text("cũ", encoding="utf-8")
    sync.sync(ROOT, out, fake_fetch([]))
    assert not (out / "old.csv").exists() and (out / "00_shared" / "kpi_snapshot.csv").is_file()
    empty = {f"https://drive.google.com/embeddedfolderview?id={ROOT}": b"<html></html>"}
    with pytest.raises(sync.SyncError):
        sync.sync(ROOT, tmp_path / "other", lambda url: empty[url])


def test_safe_names_strip_path_characters():
    assert sync.safe_name("a/b:c") == "a_b_c"
    with pytest.raises(sync.SyncError):
        sync.safe_name(" .. ")
