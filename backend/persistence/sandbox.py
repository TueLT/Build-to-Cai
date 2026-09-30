"""Lưu trữ PostgreSQL cho sandbox chạy code (Spec 024): file của run, container, lần chạy code, dọn trên provider.

- `PgRunFiles.store_tool_result`: kết quả tool `result: file` thành file của run (blob trong `run_files.content`),
  kiểm trần byte của file và trần số file của cây run.
- `PgSandboxStore`: `SandboxStore` của `harness.runtime.sandbox.runtime` (file run được thấy, container, audit
  `sandbox.exec` cùng transaction với dòng `sandbox_executions`). File người dùng đính kèm hội thoại được đưa cho run
  (Spec 026) được chép một lần thành file của run (`origin = attachment`, nguồn `file:<file_id>`) trước khi liệt kê.
  File đính kèm không tính vào `CAI_SANDBOX_MAX_FILES_PER_RUN` và không áp `CAI_SANDBOX_MAX_FILE_BYTES` (đã qua trần
  `CAI_UPLOAD_MAX_BYTES` lúc tải lên).
- `SandboxCleaner`: job dọn của worker. Cây run kết thúc (run gốc succeeded/failed/cancelled) quá
  `CAI_SANDBOX_FILE_RETENTION_HOURS` → xóa container và file đã upload trên provider; container bị thay (`retired`)
  xóa ngay. Lỗi dọn ghi audit `sandbox.cleanup_failed` và thử lại ở lượt sau.
"""

import hashlib
import logging
import re
import unicodedata
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, and_, func, insert, or_, select, text, update

from domain.sources import file_source_id
from harness.runtime.sandbox import ProducedFile, RunFile, SandboxBackend, SandboxExecution, SandboxHandle, describe_table
from persistence.audit import append_audit
from persistence.conversation_files import PgFileContentStore, file_rows, visible_file_ids
from persistence.schema import run_files, runs, sandbox_containers, sandbox_executions

logger = logging.getLogger("cai.sandbox")

SANDBOX_EXEC_EVENT = "sandbox.exec"
SANDBOX_CLEANUP_FAILED_EVENT = "sandbox.cleanup_failed"
TERMINAL_RUN_STATUSES = ("succeeded", "failed", "cancelled")
_NAME_SAFE = re.compile(r"[^A-Za-z0-9._-]+")

_ROOT_OF = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT run_id, org_id FROM chain WHERE parent_run_id IS NULL
    """
)
# Run và các run con/cháu đã kết thúc (kết quả đã giao về cha): file của các run này là file run thấy được.
_VISIBLE_RUNS = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.org_id, t.depth + 1
        FROM runs r JOIN tree t ON r.parent_run_id = t.run_id AND r.org_id = t.org_id
        WHERE t.depth < 64 AND r.status IN ('succeeded', 'failed', 'cancelled')
    )
    SELECT run_id FROM tree
    """
)


class RunFileRejected(Exception):
    """File không lưu được vì vượt trần; `code` theo mã lỗi tool (`response_too_large`, `not_allowed`)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _safe_name(name: str) -> str:
    cleaned = _NAME_SAFE.sub("-", name).strip("-.") or "file"
    return cleaned[:120]


def _ascii_name(name: str) -> str:
    """Tên file ASCII cho container (bỏ dấu tiếng Việt, `đ` → `d`), giữ đuôi."""
    folded = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    return _safe_name("".join(char for char in folded if not unicodedata.combining(char)))


# File đính kèm hội thoại (Spec 026) không tính vào trần số file của cây run (trần đó cho file tool/sandbox sinh ra).
_COUNTED = run_files.c.origin != "attachment"


def _run_file(row: Any) -> RunFile:
    return RunFile(file_id=row.file_id, run_id=row.run_id, name=row.name, mime_type=row.mime_type,
                   size_bytes=int(row.size_bytes), digest=row.digest, origin_source_id=row.origin_source_id,
                   row_count=row.row_count, columns=tuple(row.columns or ()), remote_file_id=row.remote_file_id)


_FILE_COLUMNS = (run_files.c.file_id, run_files.c.run_id, run_files.c.name, run_files.c.mime_type,
                 run_files.c.size_bytes, run_files.c.digest, run_files.c.origin_source_id, run_files.c.row_count,
                 run_files.c.columns, run_files.c.remote_file_id)


class PgRunFiles:
    """File của cây run trong PostgreSQL. `max_file_bytes`/`max_files` theo `CAI_SANDBOX_*` (Spec 024 §2)."""

    def __init__(self, engine: Engine, *, max_file_bytes: int, max_files: int) -> None:
        self._engine = engine
        self._max_file_bytes = max_file_bytes
        self._max_files = max_files

    @property
    def max_file_bytes(self) -> int:
        return self._max_file_bytes

    def _root(self, conn, run_id: str) -> Any:
        root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
        if root is None:
            raise LookupError(f"run {run_id} không nối được về run gốc")
        return root

    def root_run_id(self, run_id: str) -> str:
        with self._engine.connect() as conn:
            return self._root(conn, run_id).run_id

    def _insert(self, conn, *, run_id: str, agent_id: str, origin: str, origin_source_id: str, tool_id: str,
                call_id: str, name: str, content: bytes, container_file_id: str | None = None) -> RunFile:
        if len(content) > self._max_file_bytes:
            raise RunFileRejected("response_too_large",
                                  f"file {len(content)} byte vượt CAI_SANDBOX_MAX_FILE_BYTES={self._max_file_bytes}")
        root = self._root(conn, run_id)
        # Khóa dòng run gốc: đếm + chèn trong cùng transaction để các nhánh song song không vượt trần số file.
        conn.execute(select(runs.c.run_id).where(runs.c.run_id == root.run_id).with_for_update())
        count = conn.execute(select(func.count()).select_from(run_files).where(
            run_files.c.root_run_id == root.run_id, _COUNTED)).scalar_one()
        if count >= self._max_files:
            raise RunFileRejected("not_allowed", f"cây run đã có {count} file, tối đa CAI_SANDBOX_MAX_FILES_PER_RUN="
                                                 f"{self._max_files}")
        mime, extension, rows, columns = describe_table(content)
        file_id = f"rf_{uuid.uuid4().hex}"
        stem = _safe_name(name)
        filename = stem if "." in stem else f"{stem}-{file_id[-8:]}.{extension}"
        values = dict(file_id=file_id, org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
                      agent_id=agent_id, origin=origin, origin_source_id=origin_source_id, tool_id=tool_id,
                      call_id=call_id, name=filename, mime_type=mime, size_bytes=len(content),
                      digest=hashlib.sha256(content).hexdigest(), row_count=rows, columns=list(columns),
                      content=content, container_file_id=container_file_id)
        conn.execute(insert(run_files).values(**values))
        return RunFile(file_id=file_id, run_id=run_id, name=filename, mime_type=mime, size_bytes=len(content),
                       digest=values["digest"], origin_source_id=origin_source_id, row_count=rows, columns=columns)

    def store_tool_result(self, *, run_id: str, agent_id: str, tool_id: str, call_id: str, source_id: str,
                          content: bytes) -> RunFile:
        """Kết quả tool `result: file` (Spec 024 §2): tên file theo tool + đuôi theo nội dung (csv/json/txt)."""
        with self._engine.begin() as conn:
            return self._insert(conn, run_id=run_id, agent_id=agent_id, origin="tool_call", origin_source_id=source_id,
                                tool_id=tool_id, call_id=call_id, name=tool_id.replace("_", "-"), content=content)


class PgSandboxStore(PgRunFiles):
    """`SandboxStore` trên PostgreSQL (Spec 024 §2–§4)."""

    def attach_conversation_files(self, run_id: str) -> None:
        """Chép file hội thoại được đưa cho run (chưa xóa, chưa chép) thành file của run `origin = attachment`."""
        with self._engine.begin() as conn:
            offered = visible_file_ids(conn, run_id)
            if not offered:
                return
            root = self._root(conn, run_id)
            conn.execute(select(runs.c.run_id).where(runs.c.run_id == run_id).with_for_update())
            done = set(conn.execute(select(run_files.c.call_id).where(
                run_files.c.run_id == run_id, run_files.c.origin == "attachment")).scalars())
            missing = [item for item in offered if item not in done]
            if not missing:
                return
            agent_id = conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()
            store = PgFileContentStore()
            for row in file_rows(conn, root.org_id, missing):
                meta = row["table_meta"] or {}
                conn.execute(insert(run_files).values(
                    file_id=f"rf_{uuid.uuid4().hex}", org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
                    agent_id=agent_id, origin="attachment", origin_source_id=file_source_id(row["file_id"]),
                    tool_id="attachment", call_id=row["file_id"], name=_ascii_name(row["name"]),
                    mime_type=row["mime_type"], size_bytes=row["size_bytes"], digest=row["sha256"],
                    row_count=meta.get("row_count"), columns=list(meta.get("columns") or []),
                    content=store.read(conn, file_id=row["file_id"])))

    def visible_files(self, run_id: str) -> list[RunFile]:
        self.attach_conversation_files(run_id)
        with self._engine.connect() as conn:
            visible = list(conn.execute(_VISIBLE_RUNS, {"run_id": run_id}).scalars())
            rows = conn.execute(select(*_FILE_COLUMNS).where(run_files.c.run_id.in_(visible))
                                .order_by(run_files.c.created_at, run_files.c.file_id)).all()
        return [_run_file(row) for row in rows]

    def file_content(self, file_id: str) -> bytes:
        with self._engine.connect() as conn:
            return bytes(conn.execute(select(run_files.c.content).where(run_files.c.file_id == file_id)).scalar_one())

    def mark_uploaded(self, uploaded: dict[str, str]) -> None:
        with self._engine.begin() as conn:
            for file_id, remote_id in uploaded.items():
                conn.execute(update(run_files).where(run_files.c.file_id == file_id).values(
                    remote_file_id=remote_id, uploaded_at=func.now()))

    def active_container(self, run_id: str) -> SandboxHandle | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(sandbox_containers.c.container_id, sandbox_containers.c.attached).where(
                sandbox_containers.c.run_id == run_id, sandbox_containers.c.status == "active")
                .order_by(sandbox_containers.c.created_at.desc()).limit(1)).first()
        return SandboxHandle(container_id=row.container_id, attached=dict(row.attached or {})) if row else None

    def save_container(self, *, run_id: str, handle: SandboxHandle, backend: str, replaced: str | None) -> None:
        with self._engine.begin() as conn:
            root = self._root(conn, run_id)
            conn.execute(update(sandbox_containers).where(
                sandbox_containers.c.run_id == run_id, sandbox_containers.c.status == "active",
                sandbox_containers.c.container_id != handle.container_id).values(status="retired", updated_at=func.now()))
            existing = conn.execute(select(sandbox_containers.c.container_id).where(
                sandbox_containers.c.container_id == handle.container_id)).first()
            if existing is None:
                conn.execute(insert(sandbox_containers).values(
                    container_id=handle.container_id, org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
                    backend=backend, attached=dict(handle.attached), status="active"))
            else:
                conn.execute(update(sandbox_containers).where(
                    sandbox_containers.c.container_id == handle.container_id).values(
                    attached=dict(handle.attached), status="active", updated_at=func.now()))

    def known_produced(self, run_id: str) -> set[str]:
        with self._engine.connect() as conn:
            return set(conn.execute(select(run_files.c.container_file_id).where(
                run_files.c.run_id == run_id, run_files.c.container_file_id.is_not(None))).scalars())

    def produced_budget(self, run_id: str) -> int:
        with self._engine.connect() as conn:
            root = self._root(conn, run_id)
            count = conn.execute(select(func.count()).select_from(run_files).where(
                run_files.c.root_run_id == root.run_id, _COUNTED)).scalar_one()
        return max(self._max_files - count, 0)

    def save_produced(self, *, run_id: str, agent_id: str, call_id: str, container_id: str,
                      produced: ProducedFile) -> RunFile:
        with self._engine.begin() as conn:
            return self._insert(conn, run_id=run_id, agent_id=agent_id, origin="sandbox",
                                origin_source_id=f"sandbox:{call_id}", tool_id="code_sandbox", call_id=call_id,
                                name=f"sandbox-{_safe_name(produced.name)}", content=produced.content,
                                container_file_id=produced.remote_id)

    def record_execution(self, *, run_id: str, agent_id: str, execution: SandboxExecution, backend: str,
                         files: Sequence[RunFile], produced: Sequence[RunFile], duration_ms: int,
                         content_hash: str) -> None:
        with self._engine.begin() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id).where(runs.c.run_id == run_id)).one()
            root = self._root(conn, run_id)
            conn.execute(insert(sandbox_executions).values(
                call_id=execution.call_id, org_id=run.org_id, root_run_id=root.run_id, run_id=run_id,
                agent_id=agent_id, container_id=execution.container_id, backend=backend, code=execution.code,
                outputs=list(execution.outputs),
                files=[{"file_id": item.file_id, "name": item.name, "digest": item.digest,
                        "origin_source_id": item.origin_source_id} for item in files],
                produced_files=[{"file_id": item.file_id, "name": item.name, "digest": item.digest}
                                for item in produced],
                status=execution.status, duration_ms=duration_ms, content_hash=content_hash))
            # Audit (Spec 024 §4): ID, digest code, trạng thái, thời lượng; code/output đầy đủ nằm ở sandbox_executions.
            append_audit(conn, org_id=run.org_id, actor_id=run.initiator_id, event=SANDBOX_EXEC_EVENT,
                         resource_type="tool", resource_id="code_sandbox", decision="allow", run_id=run_id,
                         agent_id=agent_id, reason_code=execution.status,
                         payload_digest=hashlib.sha256(execution.code.encode("utf-8")).hexdigest(),
                         call_id=execution.call_id, connector=backend, duration_ms=duration_ms)


def executions_for_run(conn, org_id: str, run_id: str) -> list[dict[str, Any]]:
    """Các lần chạy code của một run theo thứ tự chạy (trace/admin, Spec 024 §4)."""
    rows = conn.execute(select(sandbox_executions).where(
        sandbox_executions.c.org_id == org_id, sandbox_executions.c.run_id == run_id)
        .order_by(sandbox_executions.c.created_seq)).mappings().all()
    return [dict(row) for row in rows]


def execution_by_call(conn, org_id: str, call_id: str) -> dict[str, Any] | None:
    row = conn.execute(select(sandbox_executions).where(
        sandbox_executions.c.org_id == org_id, sandbox_executions.c.call_id == call_id)).mappings().first()
    return dict(row) if row else None


def has_executions(conn, org_id: str, run_id: str) -> bool:
    return conn.execute(select(sandbox_executions.c.call_id).where(
        sandbox_executions.c.org_id == org_id, sandbox_executions.c.run_id == run_id).limit(1)).first() is not None


class SandboxCleaner:
    """Xóa container/file trên provider khi hết hạn giữ (Spec 024 §3, Q1). Mỗi lượt xử lý tối đa `batch` cây run."""

    def __init__(self, engine: Engine, backend: SandboxBackend, *, retention_hours: int, batch: int = 20) -> None:
        self._engine = engine
        self._backend = backend
        self._retention = timedelta(hours=retention_hours)
        self._batch = batch

    def _due_roots(self, conn, now: datetime) -> list[Any]:
        pending_files = select(run_files.c.file_id).where(
            run_files.c.root_run_id == runs.c.run_id, run_files.c.remote_file_id.is_not(None),
            run_files.c.remote_deleted_at.is_(None)).exists()
        pending_containers = select(sandbox_containers.c.container_id).where(
            sandbox_containers.c.root_run_id == runs.c.run_id,
            sandbox_containers.c.status != "deleted").exists()
        return conn.execute(select(runs.c.run_id, runs.c.org_id, runs.c.initiator_id).where(
            runs.c.parent_run_id.is_(None), runs.c.status.in_(TERMINAL_RUN_STATUSES),
            runs.c.updated_at <= now - self._retention, or_(pending_files, pending_containers))
            .order_by(runs.c.updated_at).limit(self._batch)).all()

    def run_once(self, now: datetime | None = None) -> int:
        """Số mục (container + file) đã xóa trong lượt này."""
        now = now or datetime.now(UTC)
        removed = 0
        with self._engine.connect() as conn:
            roots = self._due_roots(conn, now)
            retired = conn.execute(select(sandbox_containers.c.container_id, sandbox_containers.c.org_id,
                                          sandbox_containers.c.root_run_id).where(
                sandbox_containers.c.status == "retired").limit(self._batch)).all()
        for row in retired:
            removed += self._clean(row.org_id, row.root_run_id, [row.container_id], [])
        for root in roots:
            with self._engine.connect() as conn:
                containers = list(conn.execute(select(sandbox_containers.c.container_id).where(
                    sandbox_containers.c.root_run_id == root.run_id,
                    sandbox_containers.c.status != "deleted")).scalars())
                files = list(conn.execute(select(run_files.c.remote_file_id).where(
                    run_files.c.root_run_id == root.run_id, run_files.c.remote_file_id.is_not(None),
                    run_files.c.remote_deleted_at.is_(None))).scalars())
            removed += self._clean(root.org_id, root.run_id, containers, files)
        return removed

    def _clean(self, org_id: str, root_run_id: str, containers: list[str], files: list[str]) -> int:
        failures = dict(self._backend.cleanup(container_ids=containers, remote_file_ids=files))
        done_containers = [item for item in containers if item not in failures]
        done_files = [item for item in files if item not in failures]
        with self._engine.begin() as conn:
            if done_containers:
                conn.execute(update(sandbox_containers).where(
                    sandbox_containers.c.container_id.in_(done_containers)).values(
                    status="deleted", deleted_at=func.now(), updated_at=func.now()))
            if done_files:
                conn.execute(update(run_files).where(and_(
                    run_files.c.root_run_id == root_run_id, run_files.c.remote_file_id.in_(done_files))).values(
                    remote_deleted_at=func.now()))
            if failures:
                initiator = conn.execute(select(runs.c.initiator_id).where(runs.c.run_id == root_run_id)).scalar_one()
                for item, error in sorted(failures.items()):
                    append_audit(conn, org_id=org_id, actor_id=initiator, event=SANDBOX_CLEANUP_FAILED_EVENT,
                                 resource_type="tool", resource_id="code_sandbox", decision="error",
                                 run_id=root_run_id, reason_code=error, call_id=item, connector=self._backend.name)
        if failures:
            logger.warning("dọn sandbox của cây %s: %s mục lỗi, thử lại lượt sau", root_run_id, len(failures))
        return len(done_containers) + len(done_files)
