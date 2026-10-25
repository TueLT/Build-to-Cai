"""Kho blob S3 (Spec 101 §1) trên S3 giả lập (moto): cùng ngữ nghĩa với `LocalBlobStore` — put/get/dedup theo org,
ghi có điều kiện, touch làm mới mốc GC, xóa có điều kiện, liệt kê, chọn kho theo cấu hình; GC dùng được kho S3."""

import base64
import hashlib
from datetime import UTC, datetime, timedelta

import boto3
import pytest
from moto import mock_aws

from persistence import blobs
from persistence.blobs import BlobNotFound, S3BlobStore, default_blob_store
from runtime_config import ConfigurationError

ORG, OTHER = "org-a", "org-b"
BUCKET = "cai-test-files"


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def s3(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-1")
    with mock_aws():
        client = boto3.client("s3", region_name="ap-southeast-1")
        client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "ap-southeast-1"})
        client.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
        yield client


@pytest.fixture
def store(s3):
    return S3BlobStore(BUCKET, prefix="blobs", client=s3)


def test_put_get_layout_and_dedup_within_org(store, s3):
    digest = store.put(ORG, b"a,b\n1,2\n")
    assert digest == sha(b"a,b\n1,2\n")
    key = f"blobs/{ORG}/{digest[:2]}/{digest}"
    assert s3.get_object(Bucket=BUCKET, Key=key)["Body"].read() == b"a,b\n1,2\n"
    assert store.get(ORG, digest) == b"a,b\n1,2\n" and store.exists(ORG, digest)
    with store.open(ORG, digest) as handle:
        assert handle.read() == b"a,b\n1,2\n"
    assert store.put(ORG, b"a,b\n1,2\n") == digest
    assert list(store.iter_digests(ORG)) == [digest]
    assert not store.exists(OTHER, digest)
    store.put(OTHER, b"a,b\n1,2\n")
    assert sorted(store.orgs()) == [ORG, OTHER]
    assert store.root == f"s3://{BUCKET}/blobs/"


def test_missing_blob_and_invalid_keys(store):
    missing = sha(b"nope")
    with pytest.raises(BlobNotFound):
        store.get(ORG, missing)
    with pytest.raises(BlobNotFound):
        store.open(ORG, missing)
    assert not store.exists(ORG, missing)
    assert store.touch(ORG, missing) is False
    assert store.delete(ORG, missing) is False
    with pytest.raises(ValueError):
        store.put("../escape", b"x")
    with pytest.raises(ValueError):
        store.get(ORG, "ABC")


def test_put_sends_sha256_checksum_and_survives_concurrent_writer(store, s3, monkeypatch):
    sent = []
    s3.meta.events.register("provide-client-params.s3.PutObject", lambda params, **_: sent.append(dict(params)))
    digest = store.put(ORG, b"payload")
    assert sent[-1]["IfNoneMatch"] == "*"
    assert sent[-1]["ChecksumSHA256"] == base64.b64encode(hashlib.sha256(b"payload").digest()).decode()
    # Task khác ghi cùng digest giữa lúc kiểm và lúc ghi: S3 trả 412, put coi là đã có.
    monkeypatch.setattr(store, "touch", lambda org_id, value: False)
    assert store.put(ORG, b"payload") == digest
    assert store.get(ORG, digest) == b"payload"


def test_put_of_existing_blob_only_refreshes_it(store, s3):
    digest = store.put(ORG, b"same")
    before = len(s3.list_object_versions(Bucket=BUCKET, Prefix=store.key(ORG, digest))["Versions"])
    assert store.put(ORG, b"same") == digest
    after = len(s3.list_object_versions(Bucket=BUCKET, Prefix=store.key(ORG, digest))["Versions"])
    assert after == before + 1  # copy-in-place của touch
    assert store.get(ORG, digest) == b"same"


def test_touch_refreshes_last_modified_and_delete_respects_cutoff(store):
    digest = store.put(ORG, b"old")
    first = next(store.iter_blobs(ORG)).modified_at
    cutoff_before_write = first - timedelta(seconds=1)
    assert store.delete(ORG, digest, older_than=cutoff_before_write) is False  # mới hơn mốc: giữ
    assert store.touch(ORG, digest) is True
    assert next(store.iter_blobs(ORG)).modified_at >= first
    assert store.delete(ORG, digest, older_than=datetime.now(UTC) + timedelta(seconds=5)) is True
    assert not store.exists(ORG, digest)
    assert store.delete(ORG, digest) is False


def test_deleted_blob_keeps_noncurrent_version_for_restore(store, s3):
    digest = store.put(ORG, b"keep me")
    assert store.delete(ORG, digest)
    listed = s3.list_object_versions(Bucket=BUCKET, Prefix=store.key(ORG, digest))
    assert listed.get("DeleteMarkers") and listed.get("Versions")


def test_iter_blobs_ignores_foreign_keys(store, s3):
    digest = store.put(ORG, b"real")
    s3.put_object(Bucket=BUCKET, Key=f"blobs/{ORG}/zz/not-a-digest", Body=b"x")
    s3.put_object(Bucket=BUCKET, Key=f"blobs/{ORG}/{digest[:2]}/nested/{digest}", Body=b"x")
    s3.put_object(Bucket=BUCKET, Key="other/thing", Body=b"x")
    infos = list(store.iter_blobs(ORG))
    assert [info.digest for info in infos] == [digest] and infos[0].size == 4
    assert list(store.orgs()) == [ORG]
    assert store.sweep_temp(datetime.now(UTC)) == 0


def test_basic_mode_sends_no_conditions_or_checksums(s3):
    """Spec 105 §6: kho tương thích S3 không bảo đảm điều kiện/checksum (Railway) vẫn dùng được, cùng bố cục khóa."""
    store = S3BlobStore(BUCKET, prefix="blobs", client=s3, compat="basic")
    sent: list[tuple[str, dict]] = []
    for operation in ("PutObject", "DeleteObject"):
        s3.meta.events.register(f"provide-client-params.s3.{operation}",
                                lambda params, operation=operation, **_: sent.append((operation, dict(params))))
    digest = store.put(ORG, b"plain")
    assert sent[-1][0] == "PutObject" and "IfNoneMatch" not in sent[-1][1] and "ChecksumSHA256" not in sent[-1][1]
    assert store.get(ORG, digest) == b"plain" and store.put(ORG, b"plain") == digest
    assert store.delete(ORG, digest, older_than=datetime.now(UTC) + timedelta(seconds=5)) is True
    assert sent[-1][0] == "DeleteObject" and "IfMatch" not in sent[-1][1]
    assert not store.exists(ORG, digest)
    with pytest.raises(ConfigurationError, match="CAI_BLOB_S3_COMPAT"):
        S3BlobStore(BUCKET, client=s3, compat="r2")
    with pytest.raises(ConfigurationError, match="CAI_BLOB_S3_ADDRESSING"):
        S3BlobStore(BUCKET, client=s3, addressing="dns")


def test_default_store_reads_compat_and_addressing(s3, monkeypatch):
    blobs._s3_store.cache_clear()
    monkeypatch.setenv("CAI_BLOB_STORE", "s3")
    monkeypatch.setenv("CAI_BLOB_S3_BUCKET", BUCKET)
    monkeypatch.setenv("CAI_BLOB_S3_COMPAT", "basic")
    monkeypatch.setenv("CAI_BLOB_S3_ADDRESSING", "path")
    store = default_blob_store()
    assert store._conditional is False and store.client.meta.config.s3["addressing_style"] == "path"
    assert store.client.meta.config.request_checksum_calculation == "when_required"
    digest = store.put(ORG, b"via basic config")
    assert s3.get_object(Bucket=BUCKET, Key=store.key(ORG, digest))["Body"].read() == b"via basic config"
    monkeypatch.setenv("CAI_BLOB_S3_COMPAT", "nope")
    with pytest.raises(ConfigurationError):
        default_blob_store()
    blobs._s3_store.cache_clear()


def test_default_store_follows_configuration(s3, monkeypatch, tmp_path):
    blobs._s3_store.cache_clear()
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CAI_BLOB_STORE", raising=False)
    assert isinstance(default_blob_store(), blobs.LocalBlobStore)
    monkeypatch.setenv("CAI_BLOB_STORE", "s3")
    monkeypatch.setenv("CAI_BLOB_S3_BUCKET", BUCKET)
    monkeypatch.setenv("CAI_BLOB_S3_PREFIX", "files/")
    store = default_blob_store()
    assert isinstance(store, S3BlobStore) and store.root == f"s3://{BUCKET}/files/"
    digest = store.put(ORG, b"via config")
    assert s3.get_object(Bucket=BUCKET, Key=f"files/{ORG}/{digest[:2]}/{digest}")["Body"].read() == b"via config"
    monkeypatch.setenv("CAI_BLOB_S3_BUCKET", "")
    with pytest.raises(ConfigurationError):
        default_blob_store()
    monkeypatch.setenv("CAI_BLOB_STORE", "gcs")
    with pytest.raises(ConfigurationError):
        default_blob_store()
    blobs._s3_store.cache_clear()


def test_garbage_collector_works_with_s3_store(store):
    kept = store.put(ORG, b"kept")
    orphan = store.put(ORG, b"orphan")

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeEngine:
        def connect(self):
            return FakeConn()

    collector = blobs.BlobGarbageCollector(FakeEngine(), store, grace=timedelta(0))
    original = blobs.referenced_digests
    blobs.referenced_digests = lambda conn, org_id, digests: {kept} & set(digests)
    try:
        removed = collector.run_once(now=datetime.now(UTC) + timedelta(seconds=5))
    finally:
        blobs.referenced_digests = original
    assert removed == 1
    assert store.exists(ORG, kept) and not store.exists(ORG, orphan)
