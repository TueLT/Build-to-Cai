"""Nguồn `drive` của MCP server fleet (tools/mcp_fleet/drive_source.py) với lớp HTTP giả: không gọi Google/Drive.

Drive giả dựng từ bản seed đóng băng (mỗi CSV một spreadsheet một tab, mỗi MD một Google Doc, mỗi thư mục con một folder).
Kiểm: contract giống hệt nguồn sync trên cùng nội dung (trừ `dataset`), chỉ tải file cần, cache TTL và làm mới, mỗi lượt
gọi một Dataset (không trộn hai lần làm mới), lỗi làm mới → bản cũ + `stale`, chưa từng nạp → contract FAILED, thử lại
khi 429, version đổi khi nội dung đổi, chọn nguồn qua env.
"""

import json
import threading
import time
import urllib.error
from datetime import datetime, timedelta, timezone
from email.message import Message

import pytest

from integrations.mcp_client import McpSettings, call_tool, resolve_server, result_text
from template.connectors import McpParams
from tests.fleet_support import FLEET_TOKEN_ENV, fleet_session, load_fleet

server_module = load_fleet()
import drive_source  # noqa: E402 — cần sys.path của load_fleet
import fleet_data  # noqa: E402
import fleet_tools  # noqa: E402
import sync  # noqa: E402

SEED = fleet_data.FIXTURE_DIR
SYNC_DS = fleet_data.load_dataset(SEED, "sync")
ROOT = "root-folder"
DRIVE = "https://drive.google.com/"
DOCS = "https://docs.google.com/"
VN = timezone(timedelta(hours=7))
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=1_000_000, max_output_chars=8000)
KPI = "00_shared/kpi_snapshot.csv"


def entry(href: str, title: str) -> str:
    return (f'<div class="flip-entry"><a href="{href}" target="_blank"><div class="flip-entry-info">'
            f'<div class="flip-entry-title">{title}</div></div></a></div>')


class FakeDrive:
    """Thư mục Drive link-share giả từ bản seed. `files[rel]` sửa được để giả lập team AI sửa sheet."""

    def __init__(self) -> None:
        self.files = {path.relative_to(SEED).as_posix(): path.read_bytes()
                      for path in sorted(SEED.rglob("*")) if path.is_file() and path.suffix in {".csv", ".md"}}
        self.calls: list[str] = []
        self.fail: dict[str, Exception] = {}  # đoạn URL → lỗi ném ra (mỗi lần gọi)
        self.fail_once: dict[str, list[Exception]] = {}  # đoạn URL → các lỗi ném lần lượt rồi thôi
        self.delay = 0.0
        self._lock = threading.Lock()

    @staticmethod
    def file_id(rel: str) -> str:
        return rel.replace("/", "--").replace(".", "-").replace(" ", "_")

    def pages(self) -> dict[str, bytes]:
        pages: dict[str, bytes] = {}
        folders: dict[str, list[str]] = {"": []}
        for rel in self.files:
            parts = rel.split("/")
            for depth in range(1, len(parts)):
                folder, parent = "/".join(parts[:depth]), "/".join(parts[:depth - 1])
                if folder not in folders:
                    folders[folder] = []
                    folders[parent].append(entry(f"{DRIVE}drive/folders/{self.file_id(folder)}", parts[depth - 1]))
            parent, name = "/".join(parts[:-1]), parts[-1]
            fid = self.file_id(rel)
            if rel.endswith(".csv"):
                folders[parent].append(entry(f"{DOCS}spreadsheets/d/{fid}/edit?usp=drive_web", name[:-4]))
                pages[f"{DOCS}spreadsheets/d/{fid}/htmlview"] = b'items.push({name: "Untitled", pageUrl: "x", gid: "0"});'
                pages[f"{DOCS}spreadsheets/d/{fid}/export?format=csv&gid=0"] = self.files[rel]
            else:
                folders[parent].append(entry(f"{DOCS}document/d/{fid}/edit?usp=drive_web", name[:-3]))
                pages[f"{DOCS}document/d/{fid}/export?format=md"] = self.files[rel]
        for folder, items in folders.items():
            fid = ROOT if folder == "" else self.file_id(folder)
            pages[f"{DRIVE}embeddedfolderview?id={fid}"] = "".join(items).encode("utf-8")
        return pages

    def fetch(self, url: str) -> bytes:
        with self._lock:
            self.calls.append(url)
            for fragment, errors in self.fail_once.items():
                if fragment in url and errors:
                    raise errors.pop(0)
            for fragment, error in self.fail.items():
                if fragment in url:
                    raise error
        if self.delay:
            time.sleep(self.delay)
        pages = self.pages()
        if url not in pages:
            raise AssertionError(f"URL không mong đợi: {url}")
        return pages[url]

    def export_url(self, rel: str) -> str:
        return f"{DOCS}spreadsheets/d/{self.file_id(rel)}/export"


class Clock:
    def __init__(self) -> None:
        self.value = 1000.0
        self.moment = datetime(2026, 12, 28, 6, 0, tzinfo=VN)

    def __call__(self) -> float:
        return self.value

    def now(self) -> datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.value += seconds
        self.moment += timedelta(seconds=seconds)


def http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://docs.google.com/x", code, "lỗi giả", headers, None)


@pytest.fixture
def drive():
    return FakeDrive()


@pytest.fixture
def clock():
    return Clock()


def provider_for(drive: FakeDrive, clock: Clock, ttl: float = 60) -> "drive_source.DriveDatasetProvider":
    return drive_source.DriveDatasetProvider(ROOT, ttl=ttl, fetch=drive.fetch, clock=clock, now=clock.now)


def without_dataset(text: str) -> dict:
    body = json.loads(text)
    body.pop("dataset")
    return body


CALLS = {
    "alert": lambda ds: fleet_tools.evaluate_alert_rules(ds, "2026-12-28T06:00"),
    "vehicle": lambda ds: fleet_tools.get_vehicle_snapshot(ds, "KV02", "2026-12-28T06:00"),
    "charging": lambda ds: fleet_tools.get_charging_snapshot(ds, "ST02", "2026-12-28T05:00/2026-12-28T08:00"),
    "demand": lambda ds: fleet_tools.get_regional_demand(ds, "D01", "2026-12-28 dem"),
    "maintenance": lambda ds: fleet_tools.get_maintenance_snapshot(ds, "ALL", "2026-12-28/2027-01-03"),
}


# --- Nạp, contract giống sync ---


def test_drive_contracts_equal_sync_for_same_content_and_only_needed_files_fetched(drive, clock):
    ds = provider_for(drive, clock).get()
    assert (ds.source, ds.version, ds.fetched_at) == ("drive", SYNC_DS.version, "2026-12-28T06:00:00+07:00")
    for name, call in CALLS.items():
        text = call(ds)
        assert without_dataset(text) == without_dataset(call(SYNC_DS)), name
        assert json.loads(text)["dataset"] == {"source": "drive", "version": SYNC_DS.version,
                                               "fetched_at": "2026-12-28T06:00:00+07:00"}
    vehicle = json.loads(CALLS["vehicle"](ds))["readiness_ratio"]
    assert (vehicle["numerator"], vehicle["denominator"], vehicle["pct"]) == (3, 8, 37.5)
    exports = [url for url in drive.calls if "/export" in url]
    assert len(exports) == len(fleet_data.REQUIRED)  # không tải file không cần (definitions_kpi.md, README...)
    assert not any("definitions_kpi" in url for url in drive.calls)
    assert all(url.startswith((DRIVE, DOCS)) for url in drive.calls)


def test_multi_tab_sheet_is_missing_like_sync_and_html_export_is_rejected(drive, clock):
    provider = provider_for(drive, clock)
    original = drive.pages

    def pages_with_extra_tab():
        pages = original()
        pages[f"{DOCS}spreadsheets/d/{drive.file_id('00_shared/geo.csv')}/htmlview"] += (
            b'items.push({name: "Ghi chu", pageUrl: "y", gid: "7"});')
        return pages

    drive.pages = pages_with_extra_tab
    with pytest.raises(fleet_data.DataError, match="00_shared/geo.csv"):
        provider.get()
    drive.pages = original
    drive.files[KPI] = b"<!DOCTYPE html><html>Sign in</html>"
    clock.advance(1)
    with pytest.raises(fleet_data.DataError, match="HTML"):
        drive_source.DriveDatasetProvider(ROOT, ttl=0, fetch=drive.fetch, clock=clock, now=clock.now).get()


# --- Cache, làm mới, version ---


def test_cache_ttl_refresh_and_version_follow_content(drive, clock):
    provider = provider_for(drive, clock, ttl=60)
    first = provider.get()
    requests = len(drive.calls)
    clock.advance(59)
    assert provider.get() is first and len(drive.calls) == requests  # trong TTL: không gọi Drive
    clock.advance(1)
    same = provider.get()
    assert len(drive.calls) == 2 * requests  # hết TTL: làm mới cả bộ
    assert same.version == first.version and same.tables is first.tables  # nội dung không đổi: giữ Dataset
    assert same.fetched_at == "2026-12-28T06:01:00+07:00"
    drive.files[KPI] = drive.files[KPI].replace(b"D01,sang,ty_le_san_sang,100", b"D01,sang,ty_le_san_sang,40")
    assert provider.get() is same  # sửa sheet trong TTL: chưa thấy
    clock.advance(60)
    changed = provider.get()
    assert changed.version != first.version
    alerts = json.loads(fleet_tools.evaluate_alert_rules(changed, "2026-12-28T06:00"))["alerts"]
    assert ("R01", "diem:D01") in {(item["rule_id"], item["scope"]) for item in alerts}
    before = json.loads(fleet_tools.evaluate_alert_rules(first, "2026-12-28T06:00"))["alerts"]
    assert ("R01", "diem:D01") not in {(item["rule_id"], item["scope"]) for item in before}
    assert CALLS["vehicle"](changed) == CALLS["vehicle"](changed)  # cùng input + cùng version → cùng output


def test_ttl_zero_reads_drive_every_call(drive, clock):
    provider = provider_for(drive, clock, ttl=0)
    provider.get()
    requests = len(drive.calls)
    provider.get()
    assert len(drive.calls) == 2 * requests


def test_one_dataset_per_call_never_mixes_two_refreshes(drive, clock):
    provider = provider_for(drive, clock, ttl=60)
    held = provider.get()  # một lượt gọi đang tính trên bản này
    old_kpi = held.rows("kpi_snapshot")
    drive.files[KPI] = drive.files[KPI].replace(b"D01,sang,ty_le_san_sang,100", b"D01,sang,ty_le_san_sang,40")
    calendar = "00_shared/calendar.csv"
    drive.files[calendar] = drive.files[calendar].replace(b"2026-12-26,T7", b"2026-12-26,T7x")
    drive.fail[drive.export_url(calendar)] = OSError("mạng giả lỗi")  # kpi mới tải được, calendar lỗi
    clock.advance(60)
    stale = provider.get()
    assert stale.version == held.version and stale.rows("kpi_snapshot") is old_kpi  # không lẫn kpi mới
    assert held.stale_note is None and held.rows("kpi_snapshot") is old_kpi  # bản đang dùng không bị đổi
    del drive.fail[drive.export_url(calendar)]
    clock.advance(60)
    fresh = provider.get()
    assert fresh.version != held.version and fresh.stale_note is None
    assert {row["thu"] for row in fresh.rows("calendar")} >= {"T7x"}
    assert any(row["gia_tri"] == "40" and row["diem_id"] == "D01" for row in fresh.rows("kpi_snapshot"))
    assert held.rows("kpi_snapshot") is old_kpi


def test_concurrent_calls_share_one_refresh(drive, clock):
    provider = provider_for(drive, clock)
    drive.delay = 0.002
    results, errors = [], []

    def call():
        try:
            results.append(provider.get())
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=call) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors and len({id(ds) for ds in results}) == 1
    assert sum(url.startswith(f"{DRIVE}embeddedfolderview?id={ROOT}") for url in drive.calls) == 1


# --- Lỗi làm mới ---


def test_refresh_failure_serves_last_good_marked_stale_then_recovers(drive, clock):
    provider = provider_for(drive, clock, ttl=60)
    good = provider.get()
    assert json.loads(CALLS["vehicle"](good))["quality_flag"] == "ok"
    drive.fail["embeddedfolderview"] = http_error(503)
    clock.advance(60)
    stale = provider.get()
    requests = len(drive.calls)
    body = json.loads(CALLS["vehicle"](stale))
    assert body["status"] == "OK" and body["quality_flag"] == "stale"
    assert body["limitations"][0].startswith("dữ liệu Drive chưa làm mới được (HTTP Error 503")
    assert body["limitations"][0].endswith("dùng bản lúc 2026-12-28T06:00:00+07:00")
    assert body["dataset"] == {"source": "drive", "version": good.version, "fetched_at": "2026-12-28T06:00:00+07:00"}
    assert without_dataset(CALLS["alert"](stale))["quality_flag"] == "stale"
    clock.advance(30)
    provider.get()
    assert len(drive.calls) == requests  # không gọi lại Drive tới hết chu kỳ cache
    del drive.fail["embeddedfolderview"]
    clock.advance(30)
    recovered = provider.get()
    body = json.loads(CALLS["vehicle"](recovered))
    assert body["quality_flag"] == "ok" and not any("Drive" in note for note in body["limitations"])
    assert body["dataset"]["fetched_at"] == "2026-12-28T06:02:00+07:00"


def test_worse_quality_flag_is_kept_when_stale(drive, clock):
    provider = provider_for(drive, clock, ttl=60)
    provider.get()
    drive.fail["embeddedfolderview"] = OSError("mất mạng")
    clock.advance(60)
    stale = provider.get()
    body = json.loads(fleet_tools.get_vehicle_snapshot(stale, "D03", "2026-12-28T22:00"))
    sync_body = json.loads(fleet_tools.get_vehicle_snapshot(SYNC_DS, "D03", "2026-12-28T22:00"))
    assert sync_body["quality_flag"] in {"stale", "inconsistent"}
    assert body["quality_flag"] == sync_body["quality_flag"]
    assert body["limitations"][1:] == sync_body["limitations"]


def test_never_loaded_is_data_error(drive, clock):
    drive.fail["embeddedfolderview"] = OSError("mất mạng")
    provider = provider_for(drive, clock)
    with pytest.raises(fleet_data.DataError, match="chưa nạp được dữ liệu Drive lần nào"):
        provider.get()
    del drive.fail["embeddedfolderview"]
    assert provider.get().version == SYNC_DS.version  # lần gọi sau thử lại ngay


# --- 429 ---


def test_background_mode_calls_never_fetch_and_refresh_swaps_atomically(drive, clock):
    provider = provider_for(drive, clock, ttl=60)
    first = provider.get()  # nạp lúc khởi động (server gọi trước start_background)
    provider._thread = object()  # giả thread nền đang chạy, không cần thread thật
    requests = len(drive.calls)
    clock.advance(600)  # quá TTL: lượt gọi vẫn không tải Drive
    assert provider.get() is first and len(drive.calls) == requests
    drive.files[KPI] = drive.files[KPI].replace(b"D01,sang,ty_le_san_sang,100", b"D01,sang,ty_le_san_sang,40")
    provider.refresh_now()  # việc của thread nền
    fresh = provider.get()
    assert fresh.version != first.version and fresh.stale_note is None
    drive.fail["embeddedfolderview"] = OSError("mất mạng")
    provider.refresh_now()
    stale = provider.get()
    assert stale.version == fresh.version and "chưa làm mới được" in stale.stale_note


def test_background_mode_never_loaded_fails_fast_then_recovers(drive, clock):
    drive.fail["embeddedfolderview"] = OSError("mất mạng")
    provider = provider_for(drive, clock, ttl=60)
    provider.refresh_now()
    provider._thread = object()
    requests = len(drive.calls)
    with pytest.raises(fleet_data.DataError, match="chưa nạp được"):
        provider.get()
    assert len(drive.calls) == requests  # không chờ Drive trong lượt gọi
    del drive.fail["embeddedfolderview"]
    provider.refresh_now()
    assert provider.get().version == SYNC_DS.version


def test_start_background_thread_refreshes_and_stops(drive, clock):
    provider = provider_for(drive, clock, ttl=0)
    provider.start_background(min_interval=0.05)
    try:
        deadline = time.monotonic() + 5
        while provider._good is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert provider.get().version == SYNC_DS.version
    finally:
        provider.stop_background()
    assert not provider.background


def test_with_retry_backs_off_on_429_and_honours_retry_after():
    sleeps: list[float] = []
    attempts = {"n": 0}
    errors = [http_error(429), http_error(429, retry_after="3")]

    def flaky(url: str) -> bytes:
        attempts["n"] += 1
        if errors:
            raise errors.pop(0)
        return b"ok"

    assert sync.with_retry(flaky, attempts=3, base=0.5, sleep=sleeps.append)("u") == b"ok"
    assert (attempts["n"], sleeps) == (3, [0.5, 3.0])
    with pytest.raises(urllib.error.HTTPError):
        sync.with_retry(lambda url: (_ for _ in ()).throw(http_error(429)), attempts=2, sleep=sleeps.append)("u")
    sleeps.clear()
    with pytest.raises(urllib.error.HTTPError):
        sync.with_retry(lambda url: (_ for _ in ()).throw(http_error(404)), sleep=sleeps.append)("u")
    assert sleeps == []  # lỗi khác không thử lại


def test_drive_load_survives_429_with_backoff(drive, clock):
    sleeps: list[float] = []
    drive.fail_once[drive.export_url(KPI)] = [http_error(429), http_error(429)]
    provider = drive_source.DriveDatasetProvider(ROOT, ttl=60, clock=clock, now=clock.now,
                                                 fetch=sync.with_retry(drive.fetch, sleep=sleeps.append))
    assert provider.get().version == SYNC_DS.version and sleeps == [1.0, 2.0]


# --- Chọn nguồn, server ---


def test_make_provider_by_env_and_cache_validation(monkeypatch, tmp_path):
    monkeypatch.delenv(server_module.SOURCE_ENV, raising=False)
    assert isinstance(server_module.make_provider(), fleet_data.DatasetProvider)  # mặc định sync
    monkeypatch.setenv(server_module.SOURCE_ENV, "seed")
    assert server_module.make_provider().get().source == "fixture"
    monkeypatch.setenv(server_module.SOURCE_ENV, "drive")
    monkeypatch.setenv(sync.FOLDER_ENV, "folder-x")
    monkeypatch.setenv(drive_source.CACHE_ENV, "5")
    provider = server_module.make_provider()
    assert isinstance(provider, drive_source.DriveDatasetProvider)
    assert (provider.folder_id, provider.ttl) == ("folder-x", 5.0)
    assert isinstance(server_module.make_provider(SEED), fleet_data.DatasetProvider)  # --data-dir thắng env
    monkeypatch.setenv(drive_source.CACHE_ENV, "-1")
    with pytest.raises(ValueError):
        server_module.make_provider()
    monkeypatch.setenv(server_module.SOURCE_ENV, "sheets")
    with pytest.raises(ValueError):
        server_module.make_provider()


def target(tool):
    params = McpParams(server_ref="directory:fleet", remote_tool=tool, risk_tier="R", auth_ref=f"env:{FLEET_TOKEN_ENV}")
    return resolve_server(params, environment="test")


def test_server_in_drive_mode_serves_same_contract_and_failed_payload(drive, clock, tmp_path):
    drive.fail["embeddedfolderview"] = OSError("mất mạng")
    provider = drive_source.DriveDatasetProvider(ROOT, ttl=0, fetch=drive.fetch, clock=clock, now=clock.now)
    with fleet_session(tmp_path, provider=provider):
        args = {"scope": "KV02", "at": "2026-12-28T06:00"}
        result = call_tool(target("get_vehicle_snapshot"), SETTINGS, "get_vehicle_snapshot", args)
        text, _ = result_text(result)
        body = json.loads(text)
        assert not result.is_error
        assert (body["contract"], body["status"], body["dataset"]) == ("VehicleSnapshot", "FAILED", None)
        assert body["errors"][0]["code"] == "data_unavailable" and "Drive" in body["errors"][0]["message"]
        del drive.fail["embeddedfolderview"]
        result = call_tool(target("get_vehicle_snapshot"), SETTINGS, "get_vehicle_snapshot", args)
        text, _ = result_text(result)
        assert without_dataset(text) == without_dataset(CALLS["vehicle"](SYNC_DS))
        assert json.loads(text)["dataset"]["source"] == "drive"
