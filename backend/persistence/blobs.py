"""Kho blob nội dung file của platform (Spec 064): byte lớn, bất biến nằm ngoài PostgreSQL; PostgreSQL giữ metadata.

- `BlobStore`: interface theo org, khóa là digest sha256 (hex) của nội dung — `put` trả digest (`put_file` cho file lớn
  trên đĩa, không nạp vào bộ nhớ: archive xuất dữ liệu của Spec 113), `get`/`open`, `exists`,
  `touch`, `delete`, `iter_digests`/`iter_blobs`, `orgs`. `LocalBlobStore` (đĩa local / Docker named volume, mặc định)
  và `S3BlobStore` (Spec 101, `CAI_BLOB_STORE=s3`: nhiều task/host dùng chung một bucket).
- Bố cục: `<CAI_DATA_DIR>/blobs/<org_id>/<sha[:2]>/<sha>` (S3: `<prefix><org_id>/<sha[:2]>/<sha>`). Nội dung trùng chỉ
  lưu một lần **trong một org**; không dedup
  khác org (xóa/xuất dữ liệu theo org không đụng org khác). Ghi vào file tạm cùng thư mục rồi rename nguyên tử: không
  bao giờ có blob ghi dở dưới tên digest.
- Thứ tự ghi: blob trước, dòng DB sau (trong transaction của dòng). Blob không có dòng nào trỏ tới = mồ côi (transaction
  rollback, xóa hội thoại…), `BlobGarbageCollector` xóa khi đã cũ hơn thời gian chờ (`GC_GRACE`) để ghi đang dở không bị
  xóa. `put` trùng nội dung đã có thì làm mới mtime (`touch`) để GC không xóa blob ngay trước khi dòng mới commit.
- Bảng trỏ tới blob: `blob_references()` (`run_files.digest`, `conversation_files.sha256`, `template_blobs.digest` — file
  `scripts/`/`assets/` của skill và `artifacts/` mà một Template version tham chiếu, Spec 063 §3 / Spec 068 §2;
  `artifact_versions.html_sha256` — artifact của từng người, Spec 068 §1; `org_exports.archive_digest` — bản xuất dữ
  liệu còn hạn, Spec 113 §2; cùng `org_id`). Loại file mới dùng kho
  thêm một dòng vào đây để GC thấy.
"""

import base64
import hashlib
import os
import re
import shutil
import uuid
from persistence.tenancy import system_entry
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from sqlalchemy import Engine, Table, select, union

from runtime_config import ConfigurationError, data_dir

BLOBS_DIR = "blobs"
TMP_PREFIX = ".tmp-"
# Blob mồ côi phải cũ hơn ngần này mới bị GC xóa: ghi blob → commit dòng DB không bao giờ lâu tới vậy.
GC_GRACE = timedelta(hours=1)
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_ORG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_CHUNK = 500
_FILE_BLOCK = 1024 * 1024


class BlobNotFound(LookupError):
    """Không có blob của (org, digest) trong kho."""


@dataclass(frozen=True)
class BlobInfo:
    digest: str
    size: int
    modified_at: datetime


class BlobStore(Protocol):
    def put(self, org_id: str, content: bytes) -> str: ...

    def put_file(self, org_id: str, path: str | os.PathLike[str]) -> str: ...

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


def file_digest(path: str | os.PathLike[str]) -> str:
    """sha256 của file, đọc theo khối (không nạp cả file vào bộ nhớ)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(_FILE_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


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

    def put_file(self, org_id: str, path: str | os.PathLike[str]) -> str:
        """Như `put` cho file trên đĩa: chép theo khối vào file tạm rồi rename nguyên tử."""
        digest = file_digest(path)
        target = self._path(org_id, digest)
        if self.touch(org_id, digest):
            return digest
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.parent / f"{TMP_PREFIX}{uuid.uuid4().hex}"
        try:
            with open(path, "rb") as source, open(temp, "xb") as handle:
                shutil.copyfileobj(source, handle, _FILE_BLOCK)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, target)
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


class S3BlobStore:
    """Blob trong một bucket S3 (Spec 101): cùng bố cục và ngữ nghĩa với `LocalBlobStore`.

    - `put`: ghi có điều kiện `If-None-Match: *` kèm checksum SHA-256 (S3 kiểm nội dung khi nhận); hai task ghi cùng
      digest cùng lúc thì một bên nhận 412 — nội dung như nhau nên coi là đã có.
    - `touch`: copy đè chính object (đổi metadata) để làm mới `LastModified`, mốc GC tính thời gian chờ.
    - `delete(older_than=...)`: xóa có điều kiện `If-Match: <ETag>` của lần đọc metadata ngay trước đó; bucket bật
      versioning nên bản bị xóa vẫn khôi phục được trong cửa sổ PITR (`scripts/restore_blobs.py`).
    - Không có file tạm: upload dở do S3 lifecycle hủy, nên `sweep_temp` luôn trả 0.

    `compat="basic"` (Spec 105 §6) cho kho tương thích S3 không bảo đảm ghi/xóa có điều kiện và checksum (bucket của
    Railway): put không gửi `If-None-Match`/checksum (nội dung theo digest nên ghi đè cùng digest là cùng byte), delete
    không gửi `If-Match` (GC chỉ xóa blob không còn dòng nào trỏ tới và đã quá thời gian chờ, nên chỉ còn khe hẹp giữa lần
    đọc metadata và lần xóa). `addressing` chọn kiểu URL của bucket (`virtual` | `path`; không đặt = mặc định của boto3).
    """

    def __init__(self, bucket: str, *, prefix: str = "blobs/", client=None, region: str | None = None,
                 compat: str = "aws", addressing: str | None = None) -> None:
        if not bucket:
            raise ConfigurationError("Chưa đặt CAI_BLOB_S3_BUCKET cho CAI_BLOB_STORE=s3")
        if compat not in S3_COMPAT_MODES:
            raise ConfigurationError(f"{BLOB_S3_COMPAT_ENV} phải là {' hoặc '.join(S3_COMPAT_MODES)}")
        if addressing not in (None, *S3_ADDRESSING_STYLES):
            raise ConfigurationError(f"{BLOB_S3_ADDRESSING_ENV} phải là {' hoặc '.join(S3_ADDRESSING_STYLES)}")
        if prefix and not prefix.endswith("/"):
            prefix += "/"
        self._bucket = bucket
        self._prefix = prefix
        self._conditional = compat == "aws"
        if client is None:
            import boto3
            from botocore.config import Config

            options: dict = {"retries": {"mode": "standard", "max_attempts": 5}}
            if addressing:
                options["s3"] = {"addressing_style": addressing}
            if not self._conditional:
                # Checksum mặc định của boto3 (CRC32 trong trailer) không phải kho tương thích S3 nào cũng nhận.
                options |= {"request_checksum_calculation": "when_required",
                            "response_checksum_validation": "when_required"}
            client = boto3.client("s3", region_name=region, config=Config(**options))
        self._client = client

    @property
    def root(self) -> str:
        return f"s3://{self._bucket}/{self._prefix}"

    @property
    def bucket(self) -> str:
        return self._bucket

    @property
    def prefix(self) -> str:
        return self._prefix

    @property
    def client(self):
        return self._client

    def key(self, org_id: str, digest: str) -> str:
        return f"{self._prefix}{_check_org(org_id)}/{_check_digest(digest)[:2]}/{digest}"

    @staticmethod
    def _code(error) -> str:
        return str(error.response.get("Error", {}).get("Code", ""))

    def _missing(self, error) -> bool:
        return self._code(error) in ("404", "NoSuchKey", "NotFound")

    def put(self, org_id: str, content: bytes) -> str:
        from botocore.exceptions import ClientError

        digest = digest_of(content)
        key = self.key(org_id, digest)
        if self.touch(org_id, digest):
            return digest
        if not self._conditional:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=content)
            return digest
        try:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=content, IfNoneMatch="*",
                                    ChecksumSHA256=base64.b64encode(bytes.fromhex(digest)).decode("ascii"))
        except ClientError as error:
            # 412: task khác vừa ghi cùng digest (cùng nội dung); 409: đang có ghi có điều kiện song song.
            if self._code(error) not in ("PreconditionFailed", "412", "ConditionalRequestConflict", "409"):
                raise
            self.touch(org_id, digest)
        return digest

    def put_file(self, org_id: str, path: str | os.PathLike[str]) -> str:
        """Như `put` cho file lớn: upload nhiều phần (multipart) của boto3, S3 tính checksum SHA-256 từng phần. Digest
        tính trước từ file nên khóa vẫn là sha256 của nội dung; đã có thì chỉ làm mới."""
        digest = file_digest(path)
        if self.touch(org_id, digest):
            return digest
        self._client.upload_file(str(path), self._bucket, self.key(org_id, digest),
                                 ExtraArgs={"ChecksumAlgorithm": "SHA256"} if self._conditional else None)
        return digest

    def get(self, org_id: str, digest: str) -> bytes:
        with self.open(org_id, digest) as body:
            return body.read()

    def open(self, org_id: str, digest: str) -> BinaryIO:
        from botocore.exceptions import ClientError

        try:
            return self._client.get_object(Bucket=self._bucket, Key=self.key(org_id, digest))["Body"]
        except ClientError as error:
            if self._missing(error):
                raise BlobNotFound(f"{org_id}/{digest}") from None
            raise

    def _head(self, org_id: str, digest: str) -> dict | None:
        from botocore.exceptions import ClientError

        try:
            return self._client.head_object(Bucket=self._bucket, Key=self.key(org_id, digest))
        except ClientError as error:
            if self._missing(error):
                return None
            raise

    def exists(self, org_id: str, digest: str) -> bool:
        return self._head(org_id, digest) is not None

    def touch(self, org_id: str, digest: str) -> bool:
        from botocore.exceptions import ClientError

        key = self.key(org_id, digest)
        try:
            self._client.copy_object(Bucket=self._bucket, Key=key, CopySource={"Bucket": self._bucket, "Key": key},
                                     MetadataDirective="REPLACE",
                                     Metadata={"touched": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")})
        except ClientError as error:
            if self._missing(error):
                return False
            raise
        return True

    def delete(self, org_id: str, digest: str, *, older_than: datetime | None = None) -> bool:
        from botocore.exceptions import ClientError

        head = self._head(org_id, digest)
        if head is None:
            return False
        if older_than is not None and head["LastModified"] > older_than:
            return False
        condition = {"IfMatch": head["ETag"]} if self._conditional else {}
        try:
            self._client.delete_object(Bucket=self._bucket, Key=self.key(org_id, digest), **condition)
        except ClientError as error:
            # 412: object vừa được ghi/touch lại sau lần đọc metadata — giữ; 404: đã bị xóa.
            if self._code(error) in ("PreconditionFailed", "412") or self._missing(error):
                return False
            raise
        return True

    def iter_blobs(self, org_id: str) -> Iterator[BlobInfo]:
        base = f"{self._prefix}{_check_org(org_id)}/"
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=base):
            for item in page.get("Contents", []):
                parts = item["Key"][len(base):].split("/")
                if len(parts) != 2 or not _DIGEST.match(parts[1]) or parts[1][:2] != parts[0]:
                    continue
                yield BlobInfo(digest=parts[1], size=int(item["Size"]), modified_at=item["LastModified"])

    def iter_digests(self, org_id: str) -> Iterator[str]:
        return (info.digest for info in self.iter_blobs(org_id))

    def orgs(self) -> Iterator[str]:
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=self._prefix, Delimiter="/"):
            for common in page.get("CommonPrefixes", []):
                name = common["Prefix"][len(self._prefix):].rstrip("/")
                if _ORG.match(name):
                    yield name

    def sweep_temp(self, older_than: datetime) -> int:
        return 0


BLOB_STORE_ENV = "CAI_BLOB_STORE"
BLOB_S3_BUCKET_ENV = "CAI_BLOB_S3_BUCKET"
BLOB_S3_PREFIX_ENV = "CAI_BLOB_S3_PREFIX"
# Spec 105 §6: `aws` (mặc định: ghi/xóa có điều kiện + checksum SHA-256) | `basic` (kho tương thích S3 khác, ví dụ Railway).
BLOB_S3_COMPAT_ENV = "CAI_BLOB_S3_COMPAT"
S3_COMPAT_MODES = ("aws", "basic")
# Kiểu URL bucket cho endpoint ngoài AWS (`AWS_ENDPOINT_URL_S3`); không đặt = mặc định của boto3.
BLOB_S3_ADDRESSING_ENV = "CAI_BLOB_S3_ADDRESSING"
S3_ADDRESSING_STYLES = ("virtual", "path")


@lru_cache(maxsize=8)
def _store_at(root: str) -> LocalBlobStore:
    return LocalBlobStore(root)


@lru_cache(maxsize=8)
def _s3_store(bucket: str, prefix: str, region: str | None, compat: str, addressing: str | None) -> S3BlobStore:
    return S3BlobStore(bucket, prefix=prefix, region=region, compat=compat, addressing=addressing)


def s3_options_from_env() -> dict[str, str | None]:
    """`compat` và `addressing` của kho S3 theo env (dùng cả cho lệnh chép blob lên bucket)."""
    return {"compat": os.environ.get(BLOB_S3_COMPAT_ENV, "").strip().lower() or "aws",
            "addressing": os.environ.get(BLOB_S3_ADDRESSING_ENV, "").strip().lower() or None}


def default_blob_store() -> BlobStore:
    """Kho blob theo cấu hình: `CAI_BLOB_STORE=s3` → bucket `CAI_BLOB_S3_BUCKET` (tiền tố `CAI_BLOB_S3_PREFIX`, mặc định
    `blobs/`; `CAI_BLOB_S3_COMPAT`, `CAI_BLOB_S3_ADDRESSING`; endpoint ngoài AWS qua `AWS_ENDPOINT_URL_S3` chuẩn của
    boto3); không đặt hoặc `local` → `<CAI_DATA_DIR>/blobs`."""
    kind = os.environ.get(BLOB_STORE_ENV, "local").strip().lower() or "local"
    if kind == "s3":
        options = s3_options_from_env()
        return _s3_store(os.environ.get(BLOB_S3_BUCKET_ENV, "").strip(),
                         os.environ.get(BLOB_S3_PREFIX_ENV, "blobs/").strip(),
                         os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or None,
                         options["compat"], options["addressing"])
    if kind != "local":
        raise ConfigurationError(f"{BLOB_STORE_ENV} phải là local hoặc s3")
    return _store_at(os.path.join(data_dir(), BLOBS_DIR))


# --- Bảng trỏ tới blob + GC ---


def blob_references() -> tuple[tuple[Table, str, str], ...]:
    """(bảng, cột org, cột digest) của mọi dòng trỏ tới blob. Loại file mới dùng kho thêm dòng ở đây."""
    from persistence.schema import (
        artifact_versions, computer_actions, computer_profiles, conversation_files, org_exports, run_files,
        template_blobs, template_def_blobs,
    )

    # Spec 068 §1: artifact ghim vào workspace giữ blob HTML kể cả khi file hội thoại nguồn (cùng sha256) bị xoá.
    # Spec 087 §2: định nghĩa Template giữ byte trong kho của org sở hữu.
    # Spec 169: chữ rút từ PDF/DOCX là blob riêng của dòng `conversation_files`.
    # Spec 113 §2: archive của bản xuất dữ liệu còn hạn (hết hạn thì cột về NULL và blob bị xóa).
    return ((run_files, "org_id", "digest"), (conversation_files, "org_id", "sha256"),
            (conversation_files, "org_id", "text_sha256"), (template_blobs, "org_id", "digest"),
            (artifact_versions, "org_id", "html_sha256"), (template_def_blobs, "owner_org_id", "digest"),
            # Spec 170 §4, §7, Spec 172 §7: hồ sơ máy tính đã mã hoá, ảnh chụp trace và ảnh trả model.
            (computer_profiles, "org_id", "digest"), (computer_actions, "org_id", "screenshot_digest"),
            (computer_actions, "org_id", "image_digest"),
            (org_exports, "org_id", "archive_digest"))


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

    @system_entry("blob gc: tìm blob mồ côi của mọi org")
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
