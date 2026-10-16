"""Kho blob nội dung file của platform (Spec 064): byte lớn, bất biến nằm ngoài PostgreSQL; PostgreSQL giữ metadata.

- `BlobStore`: interface theo org, khóa là digest sha256 (hex) của nội dung — `put` trả digest, `get`/`open`, `exists`,
  `touch`, `delete`, `iter_digests`/`iter_blobs`, `orgs`. Hiện chỉ có `LocalBlobStore` (đĩa local / Docker named
  volume); S3/MinIO sau này là một lớp khác cùng interface (chưa làm — cần khi chạy nhiều host).
- Bố cục: `<CAI_DATA_DIR>/blobs/<org_id>/<sha[:2]>/<sha>`. Nội dung trùng chỉ lưu một lần **trong một org**; không dedup
  khác org (xóa/xuất dữ liệu theo org không đụng org khác). Ghi vào file tạm cùng thư mục rồi rename nguyên tử: không
  bao giờ có blob ghi dở dưới tên digest.
- Thứ tự ghi: blob trước, dòng DB sau (trong transaction của dòng). Blob không có dòng nào trỏ tới = mồ côi (transaction
  rollback, xóa hội thoại…), `BlobGarbageCollector` xóa khi đã cũ hơn thời gian chờ (`GC_GRACE`) để ghi đang dở không bị
  xóa. `put` trùng nội dung đã có thì làm mới mtime (`touch`) để GC không xóa blob ngay trước khi dòng mới commit.
- Bảng trỏ tới blob: `blob_references()` (`run_files.digest`, `conversation_files.sha256`, `template_blobs.digest` — file
  `scripts/`/`assets/` của skill và `artifacts/` mà một Template version tham chiếu, Spec 063 §3 / Spec 068 §2;
  `artifact_versions.html_sha256` — artifact của từng người, Spec 068 §1; cùng `org_id`). Loại file mới dùng kho
  thêm một dòng vào đây để GC thấy.
"""

import hashlib
import os
import re
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from sqlalchemy import Engine, Table, select, union

from runtime_config import data_dir

BLOBS_DIR = "blobs"
TMP_PREFIX = ".tmp-"
# Blob mồ côi phải cũ hơn ngần này mới bị GC xóa: ghi blob → commit dòng DB không bao giờ lâu tới vậy.
GC_GRACE = timedelta(hours=1)
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_ORG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CHUNK = 500


class BlobNotFound(LookupError):
    """Không có blob của (org, digest) trong kho."""


@dataclass(frozen=True)
class BlobInfo:
    digest: str
    size: int
    modified_at: datetime


class BlobStore(Protocol):
    def put(self, org_id: str, content: bytes) -> str: ...

    def get(self, org_id: str, digest: str) -> bytes: ...

    def open(self, org_id: str, digest: str) -> BinaryIO: ...

    def exists(self, org_id: str, digest: str) -> bool: ...

    def touch(self, org_id: str, digest: str) -> bool: ...

    def delete(self, org_id: str, digest: str, *, older_than: datetime | None = None) -> bool: ...

    def iter_digests(self, org_id: str) -> Iterator[str]: ...

    def iter_blobs(self, org_id: str) -> Iterator[BlobInfo]: ...

    def orgs(self) -> Iterator[str]: ...

    def sweep_temp(self, older_than: datetime) -> int: ...


def digest_of(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _check_org(org_id: str) -> str:
    if not isinstance(org_id, str) or not _ORG.match(org_id) or org_id in (".", ".."):
        raise ValueError("org_id không hợp lệ cho kho blob")
    return org_id


def _check_digest(digest: str) -> str:
    if not isinstance(digest, str) or not _DIGEST.match(digest):
        raise ValueError("digest phải là sha256 hex (64 ký tự thường)")
    return digest


class LocalBlobStore:
    """Blob trên đĩa local (thư mục thường hoặc Docker named volume). An toàn với nhiều process cùng ghi một digest:
    mỗi lần ghi dùng file tạm riêng, rename nguyên tử; nội dung cùng digest nên ai thắng cũng đúng."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self._root = Path(root)

    @property
    def root(self) -> Path:
        return self._root

    def _path(self, org_id: str, digest: str) -> Path:
        return self._root / _check_org(org_id) / _check_digest(digest)[:2] / digest

    def put(self, org_id: str, content: bytes) -> str:
        digest = digest_of(content)
        target = self._path(org_id, digest)
        if self.touch(org_id, digest):
            return digest
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.parent / f"{TMP_PREFIX}{uuid.uuid4().hex}"
        try:
            with open(temp, "xb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.replace(temp, target)
            except PermissionError:
                # Windows: đích đang được mở (process khác vừa ghi cùng digest) — nội dung như nhau, giữ bản đã có.
                if not target.exists():
                    raise
        finally:
            temp.unlink(missing_ok=True)
        return digest

    def get(self, org_id: str, digest: str) -> bytes:
        try:
            return self._path(org_id, digest).read_bytes()
        except FileNotFoundError:
            raise BlobNotFound(f"{org_id}/{digest}") from None

    def open(self, org_id: str, digest: str) -> BinaryIO:
        try:
            return open(self._path(org_id, digest), "rb")
        except FileNotFoundError:
            raise BlobNotFound(f"{org_id}/{digest}") from None

    def exists(self, org_id: str, digest: str) -> bool:
        return self._path(org_id, digest).is_file()

    def touch(self, org_id: str, digest: str) -> bool:
        """Làm mới mtime của blob đã có (GC tính thời gian chờ từ đây); False khi chưa có."""
        path = self._path(org_id, digest)
        try:
            os.utime(path)
        except FileNotFoundError:
            return False
        return True

    def delete(self, org_id: str, digest: str, *, older_than: datetime | None = None) -> bool:
        """Xóa blob; `older_than`: chỉ xóa khi mtime vẫn cũ hơn mốc (GC kiểm lại ngay trước khi xóa — `put` trùng nội
        dung vừa `touch` thì giữ)."""
        path = self._path(org_id, digest)
        try:
            if older_than is not None and datetime.fromtimestamp(path.stat().st_mtime, UTC) > older_than:
                return False
            path.unlink()
        except FileNotFoundError:
            return False
        try:
            path.parent.rmdir()  # thư mục tiền tố rỗng thì bỏ; còn blob khác thì OSError, để nguyên
        except OSError:
            pass
        return True

    def iter_blobs(self, org_id: str) -> Iterator[BlobInfo]:
        base = self._root / _check_org(org_id)
        if not base.is_dir():
            return
        for prefix in sorted(base.iterdir()):
            if not prefix.is_dir():
                continue
            for path in sorted(prefix.iterdir()):
                if not _DIGEST.match(path.name) or path.name[:2] != prefix.name:
                    continue
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
                yield BlobInfo(digest=path.name, size=stat.st_size,
                               modified_at=datetime.fromtimestamp(stat.st_mtime, UTC))

    def iter_digests(self, org_id: str) -> Iterator[str]:
        return (info.digest for info in self.iter_blobs(org_id))

    def orgs(self) -> Iterator[str]:
        if not self._root.is_dir():
            return
        for path in sorted(self._root.iterdir()):
            if path.is_dir() and _ORG.match(path.name):
                yield path.name

    def sweep_temp(self, older_than: datetime) -> int:
        """Xóa file tạm sót lại (process chết giữa lúc ghi) cũ hơn `older_than`."""
        removed = 0
        if not self._root.is_dir():
            return 0
        for path in self._root.glob(f"*/*/{TMP_PREFIX}*"):
            try:
                if datetime.fromtimestamp(path.stat().st_mtime, UTC) <= older_than:
                    path.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        return removed


@lru_cache(maxsize=8)
def _store_at(root: str) -> LocalBlobStore:
    return LocalBlobStore(root)


def default_blob_store() -> LocalBlobStore:
    """Kho blob theo `CAI_DATA_DIR` hiện hành (`<data>/blobs`)."""
    return _store_at(os.path.join(data_dir(), BLOBS_DIR))


# --- Bảng trỏ tới blob + GC ---


def blob_references() -> tuple[tuple[Table, str, str], ...]:
    """(bảng, cột org, cột digest) của mọi dòng trỏ tới blob. Loại file mới dùng kho thêm dòng ở đây."""
    from persistence.schema import artifact_versions, conversation_files, run_files, template_blobs, template_def_blobs

    # Spec 068 §1: artifact ghim vào workspace giữ blob HTML kể cả khi file hội thoại nguồn (cùng sha256) bị xoá.
    # Spec 087 §2: định nghĩa Template giữ byte trong kho của org sở hữu.
    return ((run_files, "org_id", "digest"), (conversation_files, "org_id", "sha256"),
            (template_blobs, "org_id", "digest"), (artifact_versions, "org_id", "html_sha256"),
            (template_def_blobs, "owner_org_id", "digest"))


def referenced_digests(conn, org_id: str, digests: Iterable[str]) -> set[str]:
    """Các digest trong `digests` còn được một dòng của org trỏ tới."""
    wanted = sorted(set(digests))
    found: set[str] = set()
    for start in range(0, len(wanted), _CHUNK):
        part = wanted[start:start + _CHUNK]
        query = union(*(select(table.c[digest].label("digest")).where(table.c[org] == org_id, table.c[digest].in_(part))
                        for table, org, digest in blob_references()))
        found.update(conn.execute(query).scalars())
    return found


class BlobGarbageCollector:
    """Xóa blob mồ côi (không dòng nào của org trỏ tới) cũ hơn `grace`. Chạy ở leader của worker cùng nhịp dọn sandbox."""

    def __init__(self, engine: Engine, store: BlobStore | None = None, *, grace: timedelta = GC_GRACE) -> None:
        self._engine = engine
        self._store = store
        self._grace = grace

    @property
    def store(self) -> BlobStore:
        return self._store or default_blob_store()

    def run_once(self, now: datetime | None = None) -> int:
        """Số blob (và file tạm sót) đã xóa trong lượt này."""
        cutoff = (now or datetime.now(UTC)) - self._grace
        store = self.store
        removed = store.sweep_temp(cutoff)
        for org_id in list(store.orgs()):
            old = [info.digest for info in store.iter_blobs(org_id) if info.modified_at <= cutoff]
            if old:
                removed += self._delete_unreferenced(org_id, set(old), cutoff)
        return removed

    def collect(self, org_id: str, digests: Iterable[str]) -> int:
        """Xóa ngay (không chờ) các blob trong `digests` của org không còn dòng nào trỏ tới — cho caller vừa xóa các dòng
        trỏ tới chúng (`dev:clear-chats`, chỉ local/test). Blob trùng nội dung với một ghi đang dở (chưa commit dòng)
        có thể bị xóa: chấp nhận ở local/test, job GC định kỳ luôn có thời gian chờ."""
        return self._delete_unreferenced(org_id, set(digests), None)

    def _delete_unreferenced(self, org_id: str, candidates: set[str], cutoff: datetime | None) -> int:
        store = self.store
        if not candidates:
            return 0
        with self._engine.connect() as conn:
            alive = referenced_digests(conn, org_id, candidates)
        return sum(1 for digest in sorted(candidates - alive) if store.delete(org_id, digest, older_than=cutoff))
