"""Byte của file trong kho blob, metadata trong PostgreSQL (Spec 064) — PostgreSQL thật, kho blob trong thư mục tạm.

- Tải lên → `content` NULL, blob trên đĩa; file vào run (đính kèm) và vào run files area của sandbox; kết quả tool và
  file code sinh ra; agent lưu (keep) → tải về qua API đều đọc từ kho.
- Dòng cũ còn byte trong `content` (trước migration 0059) vẫn đọc/tải về được; `storage:migrate-blobs` chuyển sang kho,
  idempotent, digest lệch thì giữ nguyên.
- GC blob mồ côi theo thời gian chờ; `dev:clear-chats` xóa blob + thư mục/container sandbox của hội thoại đã xóa; job dọn
  sandbox xóa mồ côi (cây run không còn trong DB), không đụng container ngoài gốc run files area của mình.

Dữ liệu tổng hợp; Docker CLI là runner giả (không gọi daemon).
"""

import hashlib
import os
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, insert, select, update

from harness.coordination.runner import _DockerCleanerBackend
from harness.runtime.sandbox import ProducedFile
from harness.runtime.sandbox import docker_backend
from harness.runtime.sandbox.docker_backend import DockerExecBackend
from persistence.blobs import BlobGarbageCollector, LocalBlobStore, default_blob_store, digest_of
from persistence.sandbox import PgRunConversationFiles, PgSandboxStore, SandboxCleaner
from persistence.schema import conversation_files, run_files, runs
from scripts import migrate_blobs
from test_conversation_files_store import seed_conversation, seed_run
from test_effect_routing import api  # noqa: F401  (fixture của `files_api`)
from test_file_upload_flow import ORG as FILES_ORG, OWNER, files_api, new_conversation, upload  # noqa: F401

CSV = b"kho,so_luong\nkho-a,10\nkho-b,7\n"


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def stores(engine):
    store = PgSandboxStore(engine, max_file_bytes=100_000, max_files=10)
    files = PgRunConversationFiles(engine, max_file_bytes=100_000, max_saved_per_run=5)
    return store, files


def db_content(engine, table, file_id):
    with engine.connect() as conn:
        return conn.execute(select(table.c.content).where(table.c.file_id == file_id)).scalar_one()


def mismatched_conversation_files(engine) -> int:
    """Dòng `conversation_files` còn `content` mà digest lệch nội dung, của mọi test cùng database (vd.
    test_batch_authorization chèn sha256 giả); script quét cả bảng nên đếm và giữ nguyên cả các dòng đó."""
    with engine.connect() as conn:
        rows = conn.execute(select(conversation_files.c.sha256, conversation_files.c.content)
                            .where(conversation_files.c.content.is_not(None))).all()
    return sum(1 for digest, content in rows if digest_of(bytes(content)) != digest)


class FakeDocker:
    """`docker` CLI giả: `ps -a --filter label=cai.sandbox=1` trả các dòng cài sẵn; ghi lại mọi lệnh."""

    def __init__(self, lines=()):
        self.lines = list(lines)
        self.calls: list[list[str]] = []

    def __call__(self, args, *, timeout=None):
        self.calls.append(list(args))
        if args[0] == "ps":
            return subprocess.CompletedProcess(args, 0, "\n".join(self.lines).encode(), b"")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    def removed(self) -> list[str]:
        return [args[2] for args in self.calls if args[:2] == ["rm", "-f"]]


def docker(tmp_path: Path, runner) -> DockerExecBackend:
    return DockerExecBackend(image="cai-sandbox-python:latest", workspace_root=str(tmp_path / "ws"), cpu=1.0,
                             memory_mb=512, exec_timeout_seconds=10, max_output_chars=100, runner=runner,
                             user="10001:10001")


def test_upload_run_sandbox_keep_download_all_from_blob_store(files_api, engine, tmp_path):  # noqa: F811
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    uploaded = upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv").json()
    blobs = default_blob_store()
    # Tải lên: byte trong kho theo org, cột `content` NULL.
    assert db_content(engine, conversation_files, uploaded["file_id"]) is None
    assert (blobs.root / FILES_ORG / sha(CSV)[:2] / sha(CSV)).read_bytes() == CSV
    assert client.get(f"/api/v1/files/{uploaded['file_id']}/content", headers=headers(OWNER)).content == CSV

    # File vào run (lấy file hội thoại): dòng `attachment` trỏ cùng blob, không chép byte.
    scope = f"scope-blob-{uuid.uuid4().hex[:8]}"
    from persistence.schema import execution_scopes
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=FILES_ORG, initiator_user_id=OWNER))
    run_id = seed_run(engine, {"org": FILES_ORG, "user": OWNER, "scope": scope, "conversation": conversation_id},
                      agent="file-lead")
    store, files = stores(engine)
    attached = files.pull(run_id, uploaded["file_id"])
    assert attached.digest == sha(CSV) and db_content(engine, run_files, attached.file_id) is None
    assert store.file_content(attached.file_id) == CSV

    # Kết quả tool `result: file` + `.meta.json`: blob, không byte trong DB.
    exported = store.store_tool_result(run_id=run_id, agent_id="file-lead", tool_id="export_ton_kho", call_id="c1",
                                       source_id="mcp:export_ton_kho:c1", content=b"kho,ton\nkho-a,13\n")
    assert store.file_content(exported.file_id) == b"kho,ton\nkho-a,13\n"
    with engine.connect() as conn:
        contents = conn.execute(select(run_files.c.content).where(run_files.c.run_id == run_id)).scalars().all()
    assert len(contents) == 3 and all(item is None for item in contents)

    # Sandbox docker: file của run materialize vào run files area từ kho; file code sinh ra lưu vào kho.
    backend = docker(tmp_path, FakeDocker())
    synced = backend.sync_files(run_id, store.visible_files(run_id), store.file_content)
    assert (tmp_path / "ws" / run_id / synced[attached.file_id]).read_bytes() == CSV
    produced = store.save_produced(run_id=run_id, agent_id="file-lead", call_id="call9", container_id="cai-sbx-x",
                                   produced=ProducedFile(remote_id="bao-cao.md:1", name="bao-cao.md",
                                                         content=b"# 13 thung\n"))
    assert db_content(engine, run_files, produced.file_id) is None

    # Keep: file agent lưu vào hội thoại → tải về qua API từ kho.
    saved = files.save(run_id=run_id, agent_id="file-lead", name="bao-cao.md",
                       content=store.file_content(produced.file_id), sources=["sandbox:call9"])
    assert db_content(engine, conversation_files, saved["file_id"]) is None
    download = client.get(f"/api/v1/files/{saved['file_id']}/content", headers=headers(OWNER))
    assert download.status_code == 200 and download.content == b"# 13 thung\n"

    # Blob mất (volume bị xóa tay): 410 có mã, không 500.
    blobs.delete(FILES_ORG, sha(b"# 13 thung\n"))
    missing = client.get(f"/api/v1/files/{saved['file_id']}/content", headers=headers(OWNER))
    assert (missing.status_code, missing.json()["code"]) == (410, "file_content_missing")
    blobs.put(FILES_ORG, b"# 13 thung\n")  # trả lại: test hạ migration 0059 cùng worker cần mọi blob còn dòng trỏ tới


def test_old_rows_with_db_content_still_readable_and_migrate_script_is_idempotent(files_api, engine):  # noqa: F811
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    old_csv = f"kho,so_luong\nkho-cu,{uuid.uuid4().int % 1000}\n".encode()
    uploaded = upload(client, headers, conversation_id, "cu.csv", old_csv, "text/csv").json()
    blobs = default_blob_store()
    seeded = seed_conversation(engine)
    run_id = seed_run(engine, seeded)
    store, _ = stores(engine)
    old_export = f"a,b\n{uuid.uuid4().hex},1\n".encode()
    exported = store.store_tool_result(run_id=run_id, agent_id="lead", tool_id="export_x", call_id="c1",
                                       source_id="mcp:export_x:c1", content=old_export)
    # Giả lập dòng trước migration 0059: byte trong `content`, kho chưa có blob.
    with engine.begin() as conn:
        conn.execute(update(conversation_files).where(conversation_files.c.file_id == uploaded["file_id"])
                     .values(content=old_csv))
        conn.execute(update(run_files).where(run_files.c.file_id == exported.file_id).values(content=old_export))
    blobs.delete(FILES_ORG, sha(old_csv))
    blobs.delete(seeded["org"], sha(old_export))
    assert client.get(f"/api/v1/files/{uploaded['file_id']}/content", headers=headers(OWNER)).content == old_csv
    assert store.file_content(exported.file_id) == old_export

    # Dòng hỏng (digest lệch nội dung): script giữ nguyên, báo lệch. Dòng lệch sẵn có của test khác cùng database
    # (thứ tự file trên worker xdist) được đếm và giữ như vậy.
    others = mismatched_conversation_files(engine)
    broken_id = f"cf_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(insert(conversation_files).values(
            file_id=broken_id, org_id=FILES_ORG, conversation_id=conversation_id, uploader_ref=OWNER, name="hong.txt",
            mime_type="text/plain", kind="text", size_bytes=3, sha256="0" * 64, content=b"abc"))
    try:
        before = migrate_blobs.pending(engine)
        assert before["conversation_files"][0] >= 2 and before["run_files"][0] >= 1
        first = migrate_blobs.migrate(engine, blobs)
        assert first["conversation_files"]["mismatched"] == 1 + others
        assert first["conversation_files"]["moved"] >= 1 and first["run_files"]["moved"] >= 1
        assert db_content(engine, conversation_files, uploaded["file_id"]) is None
        assert db_content(engine, run_files, exported.file_id) is None
        assert blobs.get(FILES_ORG, sha(old_csv)) == old_csv and blobs.get(seeded["org"], sha(old_export)) == old_export
        assert bytes(db_content(engine, conversation_files, broken_id)) == b"abc"
        # Lần hai: không còn gì để chuyển (trừ dòng lệch, vẫn giữ nguyên).
        second = migrate_blobs.migrate(engine, blobs)
        assert (second["conversation_files"]["moved"], second["run_files"]["moved"]) == (0, 0)
        assert migrate_blobs.pending(engine)["conversation_files"][0] == 1 + others
        # Đọc sau khi chuyển: từ kho.
        assert client.get(f"/api/v1/files/{uploaded['file_id']}/content", headers=headers(OWNER)).content == old_csv
        assert store.file_content(exported.file_id) == old_export
    finally:
        with engine.begin() as conn:
            conn.execute(delete(conversation_files).where(conversation_files.c.file_id == broken_id))


def test_attachment_of_old_row_copies_bytes_to_blob_store(files_api, engine):  # noqa: F811
    """File hội thoại cũ (byte trong DB) được đưa cho run: blob được ghi trước khi dòng `attachment` trỏ tới."""
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    content = f"kho,so_luong\nkho-x,{uuid.uuid4().int % 1000}\n".encode()
    uploaded = upload(client, headers, conversation_id, "x.csv", content, "text/csv").json()
    with engine.begin() as conn:
        conn.execute(update(conversation_files).where(conversation_files.c.file_id == uploaded["file_id"])
                     .values(content=content))
    blobs = default_blob_store()
    blobs.delete(FILES_ORG, sha(content))
    from persistence.schema import execution_scopes
    scope = f"scope-blob-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=FILES_ORG, initiator_user_id=OWNER))
    run_id = seed_run(engine, {"org": FILES_ORG, "user": OWNER, "scope": scope, "conversation": conversation_id},
                      agent="file-lead")
    store, files = stores(engine)
    attached = files.pull(run_id, uploaded["file_id"])
    assert blobs.get(FILES_ORG, sha(content)) == content
    assert store.file_content(attached.file_id) == content


def test_blob_gc_respects_grace_period_and_references(engine, tmp_path):
    blobs = LocalBlobStore(tmp_path / "blobs")
    seeded = seed_conversation(engine)
    run_id = seed_run(engine, seeded)
    store = PgSandboxStore(engine, max_file_bytes=100_000, max_files=10, blobs=blobs)
    kept = store.store_tool_result(run_id=run_id, agent_id="lead", tool_id="export_y", call_id="c1",
                                   source_id="mcp:export_y:c1", content=b"giu,lai\n1,2\n")
    orphan = blobs.put(seeded["org"], b"mo coi")  # vd transaction rollback sau khi ghi blob
    gc = BlobGarbageCollector(engine, blobs, grace=timedelta(hours=1))
    # Blob mồ côi còn mới (có thể là ghi đang dở): giữ.
    assert gc.run_once() == 0 and blobs.exists(seeded["org"], orphan)
    # Quá thời gian chờ: xóa mồ côi; blob có dòng trỏ tới (file + `.meta.json`) giữ.
    later = datetime.now(UTC) + timedelta(hours=2)
    assert gc.run_once(later) == 1
    assert not blobs.exists(seeded["org"], orphan)
    assert blobs.exists(seeded["org"], kept.digest) and len(list(blobs.iter_digests(seeded["org"]))) == 2
    # Dòng bị xóa → blob thành mồ côi → lượt sau xóa.
    with engine.begin() as conn:
        conn.execute(delete(run_files).where(run_files.c.run_id == run_id))
    assert gc.run_once(later) == 2 and list(blobs.iter_digests(seeded["org"])) == []


def test_sandbox_cleaner_sweeps_orphan_trees_only(engine, tmp_path):
    seeded = seed_conversation(engine)
    alive = seed_run(engine, seeded)
    gone = f"run-gone-{uuid.uuid4().hex[:8]}"
    ws = (tmp_path / "ws").resolve()
    for root in (alive, gone):
        (ws / root / ".cai-exec").mkdir(parents=True)
    foreign = (tmp_path / "khac" / "run-foreign").resolve()
    runner = FakeDocker([f"cai-sbx-{alive}\t{alive}\t{ws / alive}", f"cai-sbx-{gone}\t{gone}\t{ws / gone}",
                         f"cai-sbx-run-ghost\trun-ghost\t{ws / 'run-ghost'}",
                         f"cai-sbx-run-foreign\trun-foreign\t{foreign}"])
    cleaner = SandboxCleaner(engine, _DockerCleanerBackend(docker(tmp_path, runner)), retention_hours=0)
    assert cleaner.sweep_orphans() == 2
    assert sorted(runner.removed()) == sorted([f"cai-sbx-{gone}", "cai-sbx-run-ghost"])
    assert (ws / alive).is_dir() and not (ws / gone).exists()
    # Backend không có `sandbox_roots` (OpenAI hosted): không dọn mồ côi.

    class Hosted:
        name = "openai"

        def cleanup(self, *, container_ids, remote_file_ids):
            return []

    assert SandboxCleaner(engine, Hosted(), retention_hours=0).sweep_orphans() == 0


def test_clear_chats_removes_blobs_and_sandbox_of_deleted_conversation(engine, database_url, monkeypatch, tmp_path):
    from scripts import clear_conversations

    blobs = default_blob_store()
    seeded = seed_conversation(engine)
    other = seed_conversation(engine)
    run_id = seed_run(engine, seeded)
    other_run = seed_run(engine, other)
    store, _ = stores(engine)
    unique = f"rieng,{uuid.uuid4().hex}\n".encode()
    shared = f"chung,{uuid.uuid4().hex}\n".encode()
    mine = store.store_tool_result(run_id=run_id, agent_id="lead", tool_id="export_z", call_id="c1",
                                   source_id="mcp:export_z:c1", content=unique)
    store.store_tool_result(run_id=run_id, agent_id="lead", tool_id="export_z", call_id="c2",
                            source_id="mcp:export_z:c2", content=shared)
    store.store_tool_result(run_id=other_run, agent_id="lead", tool_id="export_z", call_id="c3",
                            source_id="mcp:export_z:c3", content=shared)
    ws = tmp_path / "ws"
    (ws / run_id).mkdir(parents=True)
    (ws / other_run).mkdir(parents=True)
    runner = FakeDocker([f"cai-sbx-{run_id}\t{run_id}\t{(ws / run_id).resolve()}"])
    monkeypatch.setattr(docker_backend, "cli_runner", runner)
    monkeypatch.setenv("CAI_SANDBOX_WORKSPACE_DIR", str(ws))
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)

    # Dry run: không xóa gì.
    assert clear_conversations.main(["--conversation", seeded["conversation"], "--force"]) == 0
    assert blobs.exists(seeded["org"], mine.digest) and (ws / run_id).is_dir() and runner.removed() == []

    assert clear_conversations.main(["--conversation", seeded["conversation"], "--yes", "--force"]) == 0
    with engine.connect() as conn:
        assert conn.execute(select(runs.c.run_id).where(runs.c.run_id == run_id)).first() is None
    # Blob chỉ của hội thoại đã xóa: mất; blob hội thoại khác còn trỏ tới (cùng org): giữ.
    assert not blobs.exists(seeded["org"], mine.digest)
    assert blobs.exists(seeded["org"], sha(shared))
    # Sandbox của cây run đã xóa: container + thư mục; cây run còn sống: giữ.
    assert runner.removed() == [f"cai-sbx-{run_id}"]
    assert not (ws / run_id).exists() and (ws / other_run).is_dir()
    assert os.environ["CAI_SANDBOX_WORKSPACE_DIR"] == str(ws)


@pytest.fixture(autouse=True)
def _no_real_docker(monkeypatch):
    """Không test nào ở đây được gọi Docker CLI thật (container của máy dev dùng chung daemon)."""

    def refuse(args, *, timeout=None):
        raise AssertionError(f"gọi docker thật: {args}")

    monkeypatch.setattr(docker_backend, "cli_runner", refuse)
