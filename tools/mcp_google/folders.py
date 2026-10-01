"""Giới hạn thư mục cho tool Google theo binding (Spec 032 §2).

cAI gửi header `X-Cai-Allowed-Folders: <id>,<id>` (danh sách thư mục binding khai `allowed_folders`, đã resolve
`env:NAME`) trên mọi request MCP của binding đó. Model chỉ điều khiển đối số tool, không điều khiển header, nên không
nới được giới hạn. Không có header = không giới hạn (hành vi trước Spec 032). Header có mà rỗng = không thư mục nào.

- File được phép khi chính nó là thư mục được phép hoặc có tổ tiên (theo `parents`, mọi nhánh) là thư mục được phép.
  Duyệt ngược tối đa `MAX_DEPTH` cấp / `MAX_VISITED` nút; hết trần mà chưa gặp → từ chối (fail closed).
- `parents()` của từng file cache theo (org, file) `CACHE_TTL_SECONDS` giây (đề xuất khởi điểm): file bị chuyển ra khỏi
  thư mục được phép vẫn đọc được tối đa chừng đó giây. Danh sách thư mục con (cho `drive_search`) cache cùng TTL.
- `drive_search`: Google chỉ lọc được theo cha trực tiếp, nên server liệt kê cây thư mục con (tối đa
  `MAX_SUBTREE_FOLDERS`) để lọc trong truy vấn; vượt trần thì tìm rộng hơn rồi lọc lại từng kết quả. Kết quả luôn qua
  kiểm tổ tiên.
- Vi phạm → lỗi có cấu trúc `folder_not_allowed` (không nói file nằm ở đâu).
"""

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from google_backend import FOLDER_MIME, BackendError, check_file_id

ALLOWED_FOLDERS_HEADER = "x-cai-allowed-folders"
MAX_ALLOWED_FOLDERS = 20
MAX_DEPTH = 32
MAX_VISITED = 200
MAX_SUBTREE_FOLDERS = 100
CACHE_TTL_SECONDS = 60.0
CACHE_MAX_ENTRIES = 5000
_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")

NOT_ALLOWED = "file hoặc thư mục nằm ngoài các thư mục được phép của tool này"


def parse_allowed_folders(raw: str | None) -> frozenset[str] | None:
    """Giá trị header → tập id; None khi không có header. Sai dạng → `invalid_argument`."""
    if raw is None:
        return None
    ids = [part.strip() for part in raw.split(",") if part.strip()]
    if len(ids) > MAX_ALLOWED_FOLDERS or not all(_ID.match(item) for item in ids):
        raise BackendError("invalid_argument", f"header {ALLOWED_FOLDERS_HEADER} sai dạng")
    return frozenset(ids)


class AncestryCache:
    """Cache (org, khóa) → giá trị có hạn; dùng cho `parents()` và danh sách thư mục con."""

    def __init__(self, *, ttl_seconds: float = CACHE_TTL_SECONDS, max_entries: int = CACHE_MAX_ENTRIES,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._entries: OrderedDict[tuple[str, str, str], tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock

    def get(self, org: str, kind: str, key: str, load: Callable[[], Any]) -> Any:
        slot = (org, kind, key)
        now = self._clock()
        with self._lock:
            entry = self._entries.get(slot)
            if entry is not None and entry[0] > now:
                return entry[1]
        value = load()
        with self._lock:
            self._entries[slot] = (now + self._ttl, value)
            self._entries.move_to_end(slot)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return value

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


class FolderScope:
    """Thư mục được phép của một lời gọi tool; `allowed is None` = không giới hạn."""

    def __init__(self, allowed: frozenset[str] | None, source: Any, cache: AncestryCache, org: str) -> None:
        self.allowed = allowed
        self._source = source
        self._cache = cache
        self._org = org

    @property
    def limited(self) -> bool:
        return self.allowed is not None

    def _parents(self, file_id: str) -> list[str]:
        return self._cache.get(self._org, "parents", file_id, lambda: list(self._source.parents(file_id)))

    def contains(self, file_id: str) -> bool:
        if self.allowed is None:
            return True
        if file_id in self.allowed:
            return True
        frontier, seen = [file_id], {file_id}
        for _ in range(MAX_DEPTH):
            next_frontier = []
            for current in frontier:
                for parent in self._parents(current):
                    if parent in self.allowed:
                        return True
                    if parent not in seen and len(seen) < MAX_VISITED:
                        seen.add(parent)
                        next_frontier.append(parent)
            if not next_frontier:
                return False
            frontier = next_frontier
        return False

    def check(self, file_id: str) -> None:
        if not self.contains(file_id):
            raise BackendError("folder_not_allowed", NOT_ALLOWED)

    def check_target_folder(self, folder_id: str | None) -> None:
        """Thư mục đích (tạo file, liệt kê): rỗng (My Drive) không được phép khi có giới hạn."""
        if self.allowed is None:
            return
        if not folder_id:
            raise BackendError("folder_not_allowed", "tool này chỉ được tạo/liệt kê file trong thư mục được phép; "
                                                     "cần folder_id của một thư mục được phép")
        self.check(check_file_id(folder_id))

    def search_parents(self) -> list[str] | None:
        """Thư mục được phép + mọi thư mục con (để lọc `drive_search`); None khi không giới hạn hoặc cây quá lớn."""
        if self.allowed is None:
            return None
        found = list(sorted(self.allowed))
        queue = list(found)

        def subfolders(folder: str) -> list[str]:
            try:
                return [item["file_id"] for item in self._source.list_folder(folder)
                        if item["mime_type"] == FOLDER_MIME]
            except BackendError:
                return []  # id không phải thư mục / không truy cập được: không có con

        while queue:
            folder = queue.pop(0)
            children = self._cache.get(self._org, "subfolders", folder, lambda folder=folder: subfolders(folder))
            for child in children:
                if child not in found:
                    if len(found) >= MAX_SUBTREE_FOLDERS:
                        return None
                    found.append(child)
                    queue.append(child)
        return found
