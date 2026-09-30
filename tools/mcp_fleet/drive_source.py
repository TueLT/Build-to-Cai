"""Chế độ `drive` của MCP server fleet: đọc mock data Green SM thẳng từ thư mục Google Drive (link-share), cache ngắn.

Chỉ dùng cho mock data tổng hợp: đọc qua endpoint export công khai của file chia sẻ bằng link, không credential. Dữ liệu
thật phải chuyển sang nguồn có xác thực (D02) trước khi dùng chế độ này.

- Duyệt thư mục và tải dùng chung code của `sync.py` (`fetch_folder`, `with_retry`): cùng layout, cùng tên
  file, cùng parse (`fleet_data.dataset_from_files`) nên contract giống hệt chế độ `sync` trên cùng nội dung, và
  `dataset.version` (hash nội dung) cũng trùng. Chỉ tải các file server cần (`fleet_data.REQUIRED`), song song có giới
  hạn; 429/5xx thử lại với thời gian chờ tăng dần.
- Cache trong bộ nhớ `CAI_FLEET_DRIVE_CACHE_SECONDS` giây (mặc định 60; 0 = đọc lại mỗi lượt gọi). Hết hạn thì lượt gọi
  kế tiếp làm mới cả bộ dữ liệu rồi mới tính; một lượt làm mới tại một thời điểm (các lượt gọi khác chờ).
- Server chạy `start_background()`: một thread làm mới theo chu kỳ cache, tải ngoài lock rồi mới đổi tham chiếu, nên
  lượt gọi tool chỉ đọc bản trong bộ nhớ và không bao giờ chờ Drive (một lượt tải đủ mất khoảng 9–17 giây, sát
  `CAI_MCP_TIMEOUT_SECONDS`). Chưa nạp được lần nào → `DataError` ngay (không chờ), thread vẫn thử lại.
- Một lượt gọi tool = một `Dataset`: provider chỉ thay tham chiếu sang Dataset mới sau khi tải và parse xong TOÀN BỘ file,
  nên tool không bao giờ trộn dữ liệu của hai lần làm mới. Nội dung không đổi → giữ Dataset cũ (cùng version), chỉ cập
  nhật `fetched_at`.
- Làm mới lỗi (mạng, 429 hết lượt thử, thiếu sheet, export không đọc được) → dùng bản tốt gần nhất, gắn `stale_note`
  (contract: `quality_flag` ≥ `stale` + ghi chú đầu `limitations`); thử lại sau một chu kỳ cache. Chưa từng nạp được →
  `DataError` (server trả contract `status: FAILED`, không crash).
"""

import os
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from functools import partial

import sync
from fleet_data import REQUIRED, DataError, Dataset, dataset_from_files

CACHE_ENV = "CAI_FLEET_DRIVE_CACHE_SECONDS"
DEFAULT_CACHE_SECONDS = 60.0
REQUEST_TIMEOUT_SECONDS = 15  # dưới timeout gọi MCP của cAI (mặc định 30 giây) kể cả khi phải thử lại
VN_TZ = timezone(timedelta(hours=7))
MAX_REASON_CHARS = 160


def cache_seconds_from_env() -> float:
    raw = os.environ.get(CACHE_ENV, "").strip()
    if not raw:
        return DEFAULT_CACHE_SECONDS
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{CACHE_ENV} phải là số giây ≥ 0, nhận {raw!r}") from None
    if value < 0:
        raise ValueError(f"{CACHE_ENV} phải là số giây ≥ 0, nhận {raw!r}")
    return value


def folder_id_from_env() -> str:
    return os.environ.get(sync.FOLDER_ENV, "").strip() or sync.DEFAULT_FOLDER_ID


def _reason(error: BaseException) -> str:
    text = " ".join(str(error).split()) or type(error).__name__
    return text if len(text) <= MAX_REASON_CHARS else text[: MAX_REASON_CHARS - 1] + "…"


class DriveDatasetProvider:
    """`get()` → Dataset từ Drive (cache TTL). `fetch`, `clock`, `now` thay được trong test (không gọi mạng)."""

    def __init__(self, folder_id: str | None = None, *, ttl: float | None = None,
                 fetch: sync.Fetch | None = None, workers: int = sync.MAX_WORKERS,
                 clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] | None = None) -> None:
        self.folder_id = folder_id or folder_id_from_env()
        self.ttl = cache_seconds_from_env() if ttl is None else ttl
        self._fetch = fetch or sync.with_retry(partial(sync.http_fetch, timeout=REQUEST_TIMEOUT_SECONDS))
        self._workers = workers
        self._clock = clock
        self._now = now or (lambda: datetime.now(VN_TZ))
        self._lock = threading.Lock()
        self._good: Dataset | None = None
        self._attempted_at: float | None = None  # lần làm mới gần nhất (thành công hay lỗi), theo clock
        self._error: str | None = None  # lỗi của lần làm mới gần nhất; None nếu thành công
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def root(self) -> str:
        return f"drive:{self.folder_id}"

    @property
    def background(self) -> bool:
        return self._thread is not None

    def start_background(self, min_interval: float = 5.0) -> None:
        """Làm mới trong thread nền mỗi `max(ttl, min_interval)` giây; `get()` không còn làm mới trong lượt gọi."""
        if self._thread is not None:
            return
        interval = max(self.ttl, min_interval)

        def loop() -> None:
            while not self._stop.wait(interval):
                self.refresh_now()

        self._thread = threading.Thread(target=loop, name="fleet-drive-refresh", daemon=True)
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._thread = None

    def refresh_now(self) -> None:
        """Tải + parse ngoài lock (lượt gọi tool vẫn đọc bản cũ), rồi đổi tham chiếu trong lock."""
        attempted_at = self._clock()
        try:
            fresh = self._load()
        except Exception as error:  # noqa: BLE001 — giữ bản tốt gần nhất
            with self._lock:
                self._attempted_at, self._error = attempted_at, _reason(error)
            return
        with self._lock:
            self._apply(fresh, attempted_at)

    def get(self) -> Dataset:
        with self._lock:
            stale = self._good is None or self._attempted_at is None or self._clock() - self._attempted_at >= self.ttl
            if stale and not self.background:
                self._refresh()
            if self._good is None:
                raise DataError(f"chưa nạp được dữ liệu Drive lần nào ({self._error}); kiểm tra mạng/quyền chia sẻ "
                                f"thư mục {self.folder_id}")
            if self._error:
                return replace(self._good, stale_note=(
                    f"dữ liệu Drive chưa làm mới được ({self._error}); dùng bản lúc {self._good.fetched_at}"))
            return self._good

    def _load(self) -> Dataset:
        _, files = sync.fetch_folder(self.folder_id, self._fetch, wanted=set(REQUIRED), workers=self._workers)
        fetched_at = self._now().isoformat(timespec="seconds")
        return dataset_from_files(files, self.root, "drive", fetched_at=fetched_at)

    def _apply(self, fresh: Dataset, attempted_at: float) -> None:
        self._attempted_at = attempted_at
        if self._good is not None and fresh.version == self._good.version:
            fresh = replace(self._good, fetched_at=fresh.fetched_at)  # cùng nội dung: giữ cache tra cứu đã tính
        self._good, self._error = fresh, None

    def _refresh(self) -> None:
        attempted_at = self._clock()
        try:
            fresh = self._load()
        except Exception as error:  # noqa: BLE001 — mọi lỗi làm mới (mạng, HTTP, parse) đều giữ bản tốt gần nhất
            self._attempted_at, self._error = attempted_at, _reason(error)
            return
        self._apply(fresh, attempted_at)
