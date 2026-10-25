"""Công cụ kho blob (Spec 101 §1): chép local → S3 có kiểm digest, đếm blob thiếu, lấy lại blob bị GC xóa sau khi
khôi phục DB (xóa delete marker trên bucket có versioning)."""

import boto3
import pytest
from moto import mock_aws

from persistence.blobs import LocalBlobStore, S3BlobStore
from scripts.blob_tools import copy_to, missing, probe_s3, undelete

BUCKET = "cai-test-files"


@pytest.fixture
def s3_store(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    with mock_aws():
        client = boto3.client("s3", region_name="ap-southeast-1")
        client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-southeast-1"})
        client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
        yield S3BlobStore(BUCKET, client=client)


def test_copy_to_s3_is_idempotent_and_skips_corrupt_files(tmp_path, s3_store):
    local = LocalBlobStore(tmp_path / "blobs")
    a = local.put("org-a", b"alpha")
    b = local.put("org-b", b"beta")
    corrupt = local.put("org-a", b"will be corrupted")
    (tmp_path / "blobs" / "org-a" / corrupt[:2] / corrupt).write_bytes(b"tampered")

    dry = copy_to(local, s3_store, dry_run=True)
    assert (dry.copied, dry.present, dry.mismatched) == (2, 0, [f"org-a/{corrupt}"])
    assert not s3_store.exists("org-a", a)

    first = copy_to(local, s3_store)
    assert first.copied == 2 and first.bytes == len(b"alpha") + len(b"beta")
    assert s3_store.get("org-a", a) == b"alpha" and s3_store.get("org-b", b) == b"beta"
    assert not s3_store.exists("org-a", corrupt)

    again = copy_to(local, s3_store)
    assert (again.copied, again.present) == (0, 2)


def test_undelete_restores_blobs_the_restored_db_points_to(s3_store):
    kept = s3_store.put("org-a", b"kept")
    collected = s3_store.put("org-a", b"collected by GC")
    never = "f" * 64
    assert s3_store.delete("org-a", collected)
    references = [("org-a", kept), ("org-a", collected), ("org-a", never)]
    assert missing(s3_store, references) == [("org-a", collected), ("org-a", never)]

    preview = undelete(s3_store, s3_store.client, references, dry_run=True)
    assert preview.restored == [f"org-a/{collected}"] and not s3_store.exists("org-a", collected)

    report = undelete(s3_store, s3_store.client, references)
    assert report.restored == [f"org-a/{collected}"] and report.lost == [f"org-a/{never}"]
    assert s3_store.get("org-a", collected) == b"collected by GC"
    assert missing(s3_store, references) == [("org-a", never)]


@pytest.mark.parametrize("kind", ["local", "s3"])
def test_put_file_streams_a_large_file_under_its_sha256(tmp_path, s3_store, kind):
    """Spec 113 §2: archive xuất dữ liệu đi vào kho bằng `put_file` (S3: multipart khi lớn), khóa vẫn là sha256."""
    import hashlib
    import os

    store = LocalBlobStore(tmp_path / "blobs") if kind == "local" else s3_store
    path = tmp_path / "archive.zip"
    content = os.urandom(9 * 1024 * 1024)  # trên ngưỡng multipart 8 MB của boto3
    path.write_bytes(content)
    digest = store.put_file("org-a", path)
    assert digest == hashlib.sha256(content).hexdigest()
    assert store.get("org-a", digest) == content
    assert store.put_file("org-a", path) == digest  # đã có: chỉ làm mới
    assert list(store.iter_digests("org-a")) == [digest]


def test_probe_s3_reports_capabilities_and_cleans_up(s3_store):
    client = s3_store.client
    results = probe_s3(client, BUCKET, "blobs/")
    assert set(results) == {"conditional_put", "conditional_delete", "sha256_checksum"}
    assert results["conditional_put"] is True  # S3 (moto) trả 412 cho If-None-Match trên object đã có
    listed = client.list_objects_v2(Bucket=BUCKET, Prefix="blobs/_probe/")
    assert listed.get("KeyCount", 0) == 0
