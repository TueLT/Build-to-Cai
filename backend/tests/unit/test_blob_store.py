"""Kho blob nội dung file (Spec 064): put/get/dedup theo org, ghi nguyên tử, xóa, liệt kê; cấu hình `CAI_DATA_DIR`;
dọn sandbox mồ côi phía backend docker (runner giả, không cần daemon)."""

import hashlib
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from harness.runtime.sandbox.config import sandbox_settings
from harness.runtime.sandbox.docker_backend import DockerExecBackend
from persistence.blobs import TMP_PREFIX, BlobNotFound, LocalBlobStore, default_blob_store
from runtime_config import ConfigurationError, data_dir

ORG, OTHER = "org-a", "org-b"


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def test_put_get_layout_and_dedup_within_org(tmp_path):
    store = LocalBlobStore(tmp_path / "blobs")
    digest = store.put(ORG, b"a,b\n1,2\n")
    assert digest == sha(b"a,b\n1,2\n")
    path = tmp_path / "blobs" / ORG / digest[:2] / digest
    assert path.read_bytes() == b"a,b\n1,2\n"
    assert store.get(ORG, digest) == b"a,b\n1,2\n" and store.exists(ORG, digest)
    with store.open(ORG, digest) as handle:
        assert handle.read() == b"a,b\n1,2\n"
    # Cùng nội dung trong cùng org: một blob; org khác: blob riêng (không dedup khác org).
    assert store.put(ORG, b"a,b\n1,2\n") == digest
    assert list(store.iter_digests(ORG)) == [digest]
    assert not store.exists(OTHER, digest)
    store.put(OTHER, b"a,b\n1,2\n")
    assert (tmp_path / "blobs" / OTHER / digest[:2] / digest).is_file()
    assert sorted(store.orgs()) == [ORG, OTHER]


def test_atomic_write_leaves_no_temp_file_and_temp_files_are_not_blobs(tmp_path):
    store = LocalBlobStore(tmp_path)
    digest = store.put(ORG, b"x" * 10_000)
    folder = tmp_path / ORG / digest[:2]
    assert sorted(path.name for path in folder.iterdir()) == [digest]
    # File tạm sót (process chết giữa lúc ghi) không phải blob; sweep_temp xóa khi đủ cũ.
    stale = folder / f"{TMP_PREFIX}dead"
    stale.write_bytes(b"half")
    assert list(store.iter_digests(ORG)) == [digest]
    assert store.sweep_temp(datetime.now(UTC) - timedelta(hours=1)) == 0
    old = (datetime.now(UTC) - timedelta(hours=2)).timestamp()
    os.utime(stale, (old, old))
    assert store.sweep_temp(datetime.now(UTC) - timedelta(hours=1)) == 1 and not stale.exists()


def test_failed_write_removes_temp_file(tmp_path, monkeypatch):
    store = LocalBlobStore(tmp_path)

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.put(ORG, b"payload")
    assert [path for path in tmp_path.rglob("*") if path.is_file()] == []
    assert list(store.iter_digests(ORG)) == []


def test_delete_missing_and_iter(tmp_path):
    store = LocalBlobStore(tmp_path)
    first, second = store.put(ORG, b"one"), store.put(ORG, b"two")
    assert sorted(store.iter_digests(ORG)) == sorted([first, second])
    assert store.delete(ORG, first) and not store.delete(ORG, first)
    with pytest.raises(BlobNotFound):
        store.get(ORG, first)
    with pytest.raises(BlobNotFound):
        store.open(ORG, first)
    assert list(store.iter_digests(ORG)) == [second]
    assert list(store.iter_digests("org-empty")) == []


def test_touch_refreshes_mtime_and_delete_respects_older_than(tmp_path):
    """`put` trùng nội dung làm mới mtime: GC (xóa có `older_than`) không xóa blob vừa được dùng lại."""
    store = LocalBlobStore(tmp_path)
    digest = store.put(ORG, b"reused")
    path = tmp_path / ORG / digest[:2] / digest
    old = (datetime.now(UTC) - timedelta(hours=3)).timestamp()
    os.utime(path, (old, old))
    cutoff = datetime.now(UTC) - timedelta(hours=1)
    assert next(store.iter_blobs(ORG)).modified_at <= cutoff
    store.put(ORG, b"reused")
    assert next(store.iter_blobs(ORG)).modified_at > cutoff
    assert not store.delete(ORG, digest, older_than=cutoff) and path.exists()
    os.utime(path, (old, old))
    assert store.delete(ORG, digest, older_than=cutoff) and not path.exists()
    assert not store.touch(ORG, digest)


@pytest.mark.parametrize("org_id", ["", "..", "../x", "a/b", "a\\b", ".hidden"])
def test_rejects_unsafe_org(tmp_path, org_id):
    with pytest.raises(ValueError):
        LocalBlobStore(tmp_path).put(org_id, b"x")


@pytest.mark.parametrize("digest", ["", "abc", "../" + "0" * 61, "A" * 64, "g" * 64])
def test_rejects_bad_digest(tmp_path, digest):
    with pytest.raises(ValueError):
        LocalBlobStore(tmp_path).get(ORG, digest)


def test_data_dir_config(monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path / "data"))
    assert data_dir() == os.path.abspath(tmp_path / "data")
    assert default_blob_store().root == Path(os.path.abspath(tmp_path / "data")) / "blobs"
    monkeypatch.delenv("CAI_DATA_DIR")
    assert data_dir() == os.path.abspath("var/data")
    # NUL không đặt được vào environment thật trên Windows: thay `os.environ` bằng dict để kiểm validation.
    monkeypatch.setattr(os, "environ", {"CAI_DATA_DIR": "bad\x00dir"})
    with pytest.raises(ConfigurationError):
        data_dir()


def test_sandbox_workspace_defaults_under_data_dir_and_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CAI_SANDBOX_WORKSPACE_DIR", raising=False)
    assert sandbox_settings().workspace_dir == os.path.join(os.path.abspath(tmp_path / "data"), "sandbox")
    monkeypatch.setenv("CAI_SANDBOX_WORKSPACE_DIR", str(tmp_path / "custom"))
    assert sandbox_settings().workspace_dir == str(tmp_path / "custom")


class ListingRunner:
    """`docker` giả cho dọn mồ côi: `ps -a --filter label=cai.sandbox=1` trả các dòng cài sẵn."""

    def __init__(self, lines: list[str], *, available: bool = True) -> None:
        self.lines = lines
        self.available = available
        self.calls: list[list[str]] = []

    def __call__(self, args, *, timeout=None):
        self.calls.append(list(args))
        if not self.available:
            from harness.runtime.sandbox.docker_backend import SandboxUnavailable
            raise SandboxUnavailable("không có Docker CLI")
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, "\n".join(self.lines).encode(), b"")
        return subprocess.CompletedProcess(args, 0, b"", b"")


def backend_with(tmp_path: Path, runner) -> DockerExecBackend:
    return DockerExecBackend(image="cai-sandbox-python:latest", workspace_root=str(tmp_path / "ws"), cpu=1.0,
                             memory_mb=512, exec_timeout_seconds=10, max_output_chars=100, runner=runner,
                             user="10001:10001")


def test_sandbox_roots_only_own_containers_and_folders(tmp_path):
    ws = (tmp_path / "ws").resolve()
    (ws / "run_folder").mkdir(parents=True)
    (ws / ".hidden").mkdir()
    foreign = (tmp_path / "other-ws" / "run_foreign").resolve()
    runner = ListingRunner([
        f"cai-sbx-run_mine\trun_mine\t{ws / 'run_mine'}",
        f"cai-sbx-run_foreign\trun_foreign\t{foreign}",       # deployment/phiên test khác cùng daemon
        f"not-ours\trun_x\t{ws / 'run_x'}",
    ])
    assert backend_with(tmp_path, runner).sandbox_roots() == {"run_folder", "run_mine"}


def test_remove_roots_kills_container_and_folder_even_without_docker(tmp_path):
    ws = tmp_path / "ws"
    (ws / "run_gone" / ".cai-exec").mkdir(parents=True)
    runner = ListingRunner([])
    backend = backend_with(tmp_path, runner)
    assert backend.remove_roots(["run_gone"]) == []
    assert ["rm", "-f", "cai-sbx-run_gone"] in runner.calls and not (ws / "run_gone").exists()
    (ws / "run_offline").mkdir()
    offline = backend_with(tmp_path, ListingRunner([], available=False))
    assert offline.sandbox_roots() == {"run_offline"}
    assert offline.remove_roots(["run_offline", "../escape"]) == [("../escape", "invalid_root")]
    assert not (ws / "run_offline").exists()
