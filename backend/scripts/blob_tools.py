"""Công cụ kho blob cho chuyển lên AWS và khôi phục (Spec 101 §1, runbook docs/deployment/aws/restore.md).

    python -m scripts.blob_tools copy-to-s3 --source <thư mục blobs> --bucket <bucket> [--prefix blobs/] [--dry-run]
        Chép mọi blob của kho local (VPS, máy dev) lên S3. Băm lại từng file: nội dung không khớp tên digest thì bỏ qua
        và báo (mã thoát 1). Blob đã có trên S3 thì không ghi lại. Chạy lại an toàn.

    python -m scripts.blob_tools verify
        Đếm blob mà DB còn trỏ tới nhưng kho (theo cấu hình `CAI_BLOB_STORE`) không có. Mã thoát 1 nếu thiếu.

    python -m scripts.blob_tools undelete [--dry-run]
        Sau khi khôi phục DB về một thời điểm: blob DB trỏ tới mà đã bị GC xóa trên S3 được lấy lại bằng cách xóa delete
        marker (bucket bật versioning, bản cũ giữ bằng cửa sổ PITR). Chỉ chạy với `CAI_BLOB_STORE=s3`.

    python -m scripts.blob_tools probe-s3
        Kiểm bucket đang cấu hình (`CAI_BLOB_STORE=s3`) có giữ ghi/xóa có điều kiện và checksum SHA-256 không, bằng một
        object thử dưới tiền tố `_probe/` (xóa ngay sau đó), rồi in chế độ nên đặt cho `CAI_BLOB_S3_COMPAT` (Spec 105 §6).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import sys
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from persistence.blobs import (
    BLOB_S3_COMPAT_ENV, BlobNotFound, BlobStore, LocalBlobStore, S3BlobStore, default_blob_store, digest_of,
    s3_options_from_env,
)
from persistence.tenancy import system_entry


@dataclass
class CopyReport:
    copied: int = 0
    present: int = 0
    bytes: int = 0
    mismatched: list[str] = field(default_factory=list)


def copy_to(source: LocalBlobStore, target: BlobStore, *, dry_run: bool = False) -> CopyReport:
    report = CopyReport()
    for org_id in source.orgs():
        for info in source.iter_blobs(org_id):
            if target.exists(org_id, info.digest):
                report.present += 1
                continue
            content = source.get(org_id, info.digest)
            if digest_of(content) != info.digest:
                report.mismatched.append(f"{org_id}/{info.digest}")
                continue
            if not dry_run:
                target.put(org_id, content)
            report.copied += 1
            report.bytes += len(content)
    return report


def referenced_blobs(engine) -> Iterator[tuple[str, str]]:
    """(org, digest) mà mọi bảng trong `blob_references()` đang trỏ tới, không trùng."""
    from sqlalchemy import select, union

    from persistence.blobs import blob_references

    query = union(*(select(table.c[org].label("org_id"), table.c[digest].label("digest"))
                    .where(table.c[digest].is_not(None)) for table, org, digest in blob_references()))
    with engine.connect() as conn:
        for org_id, digest in conn.execute(query):
            yield org_id, digest


def missing(store: BlobStore, references: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(org_id, digest) for org_id, digest in references if not store.exists(org_id, digest)]


@dataclass
class UndeleteReport:
    restored: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)


def undelete(store: S3BlobStore, client, references: Iterable[tuple[str, str]], *,
             dry_run: bool = False) -> UndeleteReport:
    """Xóa delete marker hiện hành của blob bị thiếu để bản trước trở lại làm bản hiện hành."""
    report = UndeleteReport()
    for org_id, digest in missing(store, references):
        key = store.key(org_id, digest)
        listed = client.list_object_versions(Bucket=store.bucket, Prefix=key)
        markers = [m for m in listed.get("DeleteMarkers", []) if m["Key"] == key and m.get("IsLatest")]
        versions = [v for v in listed.get("Versions", []) if v["Key"] == key]
        if not markers or not versions:
            report.lost.append(f"{org_id}/{digest}")
            continue
        if not dry_run:
            client.delete_object(Bucket=store.bucket, Key=key, VersionId=markers[0]["VersionId"])
            try:
                if digest_of(store.get(org_id, digest)) != digest:
                    report.lost.append(f"{org_id}/{digest}")
                    continue
            except BlobNotFound:
                report.lost.append(f"{org_id}/{digest}")
                continue
        report.restored.append(f"{org_id}/{digest}")
    return report


def probe_s3(client, bucket: str, prefix: str) -> dict[str, bool]:
    """Ba khả năng mà chế độ `aws` của `S3BlobStore` dựa vào; mỗi khả năng True khi kho làm đúng như S3."""
    from botocore.exceptions import ClientError

    def code(error: ClientError) -> str:
        return str(error.response.get("Error", {}).get("Code", ""))

    key = f"{prefix}_probe/{uuid.uuid4().hex}"
    body = b"cai blob probe"
    checksum = base64.b64encode(hashlib.sha256(body).digest()).decode("ascii")
    results: dict[str, bool] = {}
    try:
        client.put_object(Bucket=bucket, Key=key, Body=body)
        try:
            client.put_object(Bucket=bucket, Key=key, Body=body, IfNoneMatch="*")
            results["conditional_put"] = False
        except ClientError as error:
            results["conditional_put"] = code(error) in ("PreconditionFailed", "412")
        try:
            client.delete_object(Bucket=bucket, Key=key, IfMatch='"00000000000000000000000000000000"')
            results["conditional_delete"] = False
        except ClientError as error:
            results["conditional_delete"] = code(error) in ("PreconditionFailed", "412")
        try:
            client.put_object(Bucket=bucket, Key=key, Body=body, ChecksumSHA256=checksum)
            accepted = True
        except ClientError:
            accepted = False
        try:
            client.put_object(Bucket=bucket, Key=key, Body=b"other bytes", ChecksumSHA256=checksum)
            rejected = False
        except ClientError:
            rejected = True
        results["sha256_checksum"] = accepted and rejected
    finally:
        client.delete_object(Bucket=bucket, Key=key)
    return results


def _engine():
    # Spec 110: lệnh vận hành đọc mọi org bằng vai trò quản trị (`CAI_ADMIN_DATABASE_URL`).
    from persistence.db import create_admin_engine_from_env

    return create_admin_engine_from_env()


@system_entry("cli: blob mà DB của mọi org trỏ tới")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Công cụ kho blob (Spec 101).")
    commands = parser.add_subparsers(dest="command", required=True)
    copy = commands.add_parser("copy-to-s3", help="chép kho blob local lên S3")
    copy.add_argument("--source", required=True, help="thư mục blobs của kho local (<CAI_DATA_DIR>/blobs)")
    copy.add_argument("--bucket", required=True)
    copy.add_argument("--prefix", default="blobs/")
    copy.add_argument("--dry-run", action="store_true")
    commands.add_parser("verify", help="đếm blob DB trỏ tới mà kho không có")
    commands.add_parser("probe-s3", help="kiểm bucket có ghi/xóa có điều kiện và checksum không")
    restore = commands.add_parser("undelete", help="lấy lại blob bị xóa sau khi khôi phục DB")
    restore.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    if args.command == "copy-to-s3":
        source = Path(args.source)
        if not source.is_dir():
            print(f"Không có thư mục {source}", file=sys.stderr)
            return 2
        report = copy_to(LocalBlobStore(source), S3BlobStore(args.bucket, prefix=args.prefix, **s3_options_from_env()),
                         dry_run=args.dry_run)
        verb = "sẽ chép" if args.dry_run else "đã chép"
        print(f"{verb} {report.copied} blob ({report.bytes} byte), đã có sẵn {report.present}, "
              f"nội dung lệch digest {len(report.mismatched)}")
        for item in report.mismatched:
            print(f"  lệch: {item}")
        return 1 if report.mismatched else 0

    store = default_blob_store()
    if args.command == "probe-s3":
        if not isinstance(store, S3BlobStore):
            print("probe-s3 chỉ dùng với CAI_BLOB_STORE=s3", file=sys.stderr)
            return 2
        results = probe_s3(store.client, store.bucket, store.prefix)
        for name, ok in results.items():
            print(f"{name}: {'có' if ok else 'không'}")
        print(f"đặt {BLOB_S3_COMPAT_ENV}={'aws' if all(results.values()) else 'basic'}")
        return 0
    references = list(referenced_blobs(_engine()))
    if args.command == "verify":
        gone = missing(store, references)
        print(f"DB trỏ tới {len(references)} blob, kho thiếu {len(gone)}")
        for org_id, digest in gone[:50]:
            print(f"  thiếu: {org_id}/{digest}")
        return 1 if gone else 0

    if not isinstance(store, S3BlobStore):
        print("undelete chỉ dùng với CAI_BLOB_STORE=s3", file=sys.stderr)
        return 2
    report = undelete(store, store.client, references, dry_run=args.dry_run)
    verb = "sẽ lấy lại" if args.dry_run else "đã lấy lại"
    print(f"{verb} {len(report.restored)} blob, không lấy lại được {len(report.lost)}")
    for item in report.lost[:50]:
        print(f"  mất: {item}")
    return 1 if report.lost else 0


if __name__ == "__main__":
    sys.exit(main())
