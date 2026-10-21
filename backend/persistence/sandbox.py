"""Lưu trữ cho sandbox chạy code (Spec 024): file của run, container, lần chạy code, dọn trên provider.

Spec 064: byte của file nằm trong kho blob (`persistence.blobs`, khóa (org, `run_files.digest`)), ghi **trước** dòng
`run_files`; PostgreSQL giữ metadata. Dòng cũ còn byte trong `run_files.content` vẫn đọc từ DB; ghi mới để NULL. Dòng
`reused`/`attachment` trỏ cùng digest với file gốc nên không chép byte.

- `PgRunFiles.store_tool_result`: kết quả tool `result: file` thành file của run (blob theo digest),
  kiểm trần byte của file, trần số file của run (`CAI_SANDBOX_MAX_FILES_PER_RUN`) và của cả cây run
  (`MAX_FILES_PER_TREE`). Spec 052 B1: dòng file mang lời gọi đã sinh ra nó (`tool_id`, args
  đã chuẩn hóa, `meta`), tên file = tool + digest ngắn của (args, nội dung) (cùng lời gọi, cùng dữ liệu → cùng tên), kèm
  dòng `<tên>.meta.json` (`origin = meta`: tool, args, meta, source_id) cho code trong sandbox đọc mốc dữ liệu.
- `PgRunFiles.reuse_file` (Spec 052 B2): kết quả `result: file` tái dùng trong cùng request → dòng `reused` trỏ tới file
  gốc (và `.meta.json` của nó) cho run mới thấy; cùng tên, cùng nội dung. Dòng `meta`/`reused` không tính vào
  trần số file.
- `PgSandboxStore.attach_passed_files` (R-03): file của cây run mà cha truyền cho run con qua `input_refs` của assignment
  (`rf_<id>`, ví dụ `file_id` trong `files` của kết quả con) — chỉ file cha đang thấy — thành dòng `reused` của run con
  (không tính trần), để vòng xác nhận/giao lại đọc file đã export thay vì export lại.
- `run_tree_files` (Spec 052 B3): file của cây con đã xong (tool, args, meta rút gọn, số dòng, nguồn) cho `ChildResult`.
- `PgSandboxStore`: `SandboxStore` của `harness.runtime.sandbox.runtime` (file run được thấy, container, audit
  `sandbox.exec` cùng transaction với dòng `sandbox_executions`). File người dùng đính kèm hội thoại được đưa cho run
  (Spec 026) được chép một lần thành file của run (`origin = attachment`, nguồn `file:<file_id>`) trước khi liệt kê.
  File đính kèm không tính vào `CAI_SANDBOX_MAX_FILES_PER_RUN` và không áp `CAI_SANDBOX_MAX_FILE_BYTES` (đã qua trần
  `CAI_UPLOAD_MAX_BYTES` lúc tải lên).
- `SandboxCleaner`: job dọn của worker. Cây run kết thúc (run gốc succeeded/failed/cancelled) quá
  `CAI_SANDBOX_FILE_RETENTION_HOURS` → xóa container và file đã upload trên provider; container bị thay (`retired`)
  xóa ngay. Lỗi dọn ghi audit `sandbox.cleanup_failed` và thử lại ở lượt sau. Backend docker còn dọn ngay khi request
  xong (`clean_request`, Q12 08/10/2026); job định kỳ là lưới an toàn. Backend docker còn hủy container **idle** của cây
  run chưa kết thúc (`sweep_idle`, Spec 031 §2): quá `CAI_SANDBOX_IDLE_TTL_SECONDS` không có lần chạy (`touch_container`
  bump `updated_at` ở mỗi lần gọi) → `docker rm -f`, giữ run files area và dòng `sandbox_containers` giữ `active` để dọn
  khi cây kết thúc xóa nốt; lần chạy sau tạo lại container. Spec 064: backend docker còn dọn **mồ côi** —
  thư mục run files area và container `cai-sbx-*` (label `cai.sandbox=1`, mount trong gốc run files area của chính
  deployment này) mà run gốc không còn dòng trong `runs` (vd sau `dev:clear-chats`).
- `PgRunConversationFiles` (Spec 031 §1, Project Lead 08/10/2026 Q9/Q16–Q19): phía agent của file hội thoại — liệt kê
  file của hội thoại chứa run, **lấy** một file vào run (chép thành dòng `run_files` `origin = attachment`, nên file nằm
  trong `/work` và được tính là "được đưa cho run"), và **lưu** file agent chủ động giữ lại (`origin = agent` trong
  `conversation_files`, kèm agent, run và nguồn run đã dùng làm gốc). Không có lưu tự động: file export, `.meta.json`, file
  code sinh ra chỉ thành file hội thoại khi agent gọi `write`/`keep`.
"""

import hashlib
import json
import logging
import re
import unicodedata
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, and_, func, insert, or_, select, text, update

from domain.sources import file_source_id
from harness.runtime.sandbox import (
    ProducedFile, RunFile, SandboxBackend, SandboxExecution, SandboxHandle, describe_table, short_meta,
)
from harness.runtime.sandbox.config import MAX_FILES_PER_TREE
from persistence.audit import append_audit
from persistence.blobs import BlobStore, default_blob_store
from persistence.conversation_files import META_COLUMNS, ConversationFileContent, file_rows, visible_file_ids
from persistence.schema import (
    assignments, conversation_files, run_files, runs, sandbox_containers, sandbox_executions,
)
from persistence.tenancy import system_entry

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
# Mọi run của cây (kể cả đang chạy).
_TREE_RUNS = text(
    """
    WITH RECURSIVE tree AS (
        SELECT run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.org_id, t.depth + 1
        FROM runs r JOIN tree t ON r.parent_run_id = t.run_id AND r.org_id = t.org_id
        WHERE t.depth < 64
    )
    SELECT run_id FROM tree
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


# Trần số file của cây run chỉ đếm file tool/sandbox sinh ra: file đính kèm hội thoại (Spec 026), `.meta.json` và dòng
# tái dùng (Spec 052) không tính.
_COUNTED = run_files.c.origin.in_(("tool_call", "sandbox"))
# Spec 052 B3: file của cây con đưa vào `ChildResult.files` (không gồm file đính kèm và `.meta.json`).
_CHILD_FILE_ORIGINS = ("tool_call", "sandbox", "reused")
# R-03: ref file của cây run trong `input_refs` của assignment (`rf_<hex>`; chấp nhận cả `file:rf_<hex>`).
_RUN_FILE_REF = re.compile(r"^(?:file:)?(rf_[0-9a-f]{32})$")
REUSE_HINT = ("Không export lại dữ liệu đã có: dùng file sẵn có trong sandbox (danh sách file, `.meta.json`, `files` "
              "của kết quả con, file được giao qua input_refs) và lọc/tính trên file đó.")


def run_file_refs(input_refs: Any) -> list[str]:
    """`file_id` file của cây run trong `input_refs` (bỏ trùng, giữ thứ tự)."""
    out: list[str] = []
    for ref in input_refs or []:
        match = _RUN_FILE_REF.match(ref.strip()) if isinstance(ref, str) else None
        if match and match.group(1) not in out:
            out.append(match.group(1))
    return out


def _run_file(row: Any) -> RunFile:
    return RunFile(file_id=row.file_id, run_id=row.run_id, name=row.name, mime_type=row.mime_type,
                   size_bytes=int(row.size_bytes), digest=row.digest, origin_source_id=row.origin_source_id,
                   row_count=row.row_count, columns=tuple(row.columns or ()), remote_file_id=row.remote_file_id,
                   origin=row.origin, tool_id=row.tool_id, args=row.args, meta=row.meta)


_FILE_COLUMNS = (run_files.c.file_id, run_files.c.run_id, run_files.c.name, run_files.c.mime_type,
                 run_files.c.size_bytes, run_files.c.digest, run_files.c.origin_source_id, run_files.c.row_count,
                 run_files.c.columns, run_files.c.remote_file_id, run_files.c.origin, run_files.c.tool_id,
                 run_files.c.args, run_files.c.meta, run_files.c.reused_from)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _dedupe_reused(rows: Sequence[Any]) -> list[Any]:
    """Dòng `reused` trỏ tới file gốc cũng thấy được (hoặc trùng dòng `reused` khác) → bỏ (một file một lần)."""
    present = {row.file_id for row in rows if row.reused_from is None}
    seen: set[str] = set()
    out = []
    for row in rows:
        if row.reused_from is not None:
            if row.reused_from in present or row.reused_from in seen:
                continue
            seen.add(row.reused_from)
        out.append(row)
    return out


class PgRunFiles:
    """File của cây run trong PostgreSQL. `max_file_bytes`/`max_files` (mỗi run) theo `CAI_SANDBOX_*` (Spec 024 §2,
    R-03); `max_tree_files` là trần của cả cây run."""

    def __init__(self, engine: Engine, *, max_file_bytes: int, max_files: int,
                 max_tree_files: int = MAX_FILES_PER_TREE, blobs: BlobStore | None = None) -> None:
        self._engine = engine
        self._max_file_bytes = max_file_bytes
        self._max_files = max_files
        self._max_tree_files = max_tree_files
        self._blobs = blobs

    @property
    def max_file_bytes(self) -> int:
        return self._max_file_bytes

    @property
    def blobs(self) -> BlobStore:
        return self._blobs or default_blob_store()

    def _root(self, conn, run_id: str) -> Any:
        root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
        if root is None:
            raise LookupError(f"run {run_id} không nối được về run gốc")
        return root

    def root_run_id(self, run_id: str) -> str:
        with self._engine.connect() as conn:
            return self._root(conn, run_id).run_id

    def _counts(self, conn, root_run_id: str, run_id: str) -> tuple[int, int]:
        """(số file đã đếm của run, của cả cây run)."""
        row = conn.execute(select(func.count().filter(run_files.c.run_id == run_id), func.count()).where(
            run_files.c.root_run_id == root_run_id, _COUNTED)).one()
        return int(row[0]), int(row[1])

    def _room(self, conn, root_run_id: str, run_id: str) -> int:
        mine, tree = self._counts(conn, root_run_id, run_id)
        return max(min(self._max_files - mine, self._max_tree_files - tree), 0)

    def _check_room(self, conn, root_run_id: str, run_id: str) -> None:
        mine, tree = self._counts(conn, root_run_id, run_id)
        if mine >= self._max_files:
            raise RunFileRejected("not_allowed", f"run này đã tạo {mine} file, tối đa CAI_SANDBOX_MAX_FILES_PER_RUN="
                                                 f"{self._max_files} file mỗi run. {REUSE_HINT}")
        if tree >= self._max_tree_files:
            raise RunFileRejected("not_allowed", f"yêu cầu này (cây run) đã có {tree} file, tối đa "
                                                 f"{self._max_tree_files}. {REUSE_HINT}")

    def _insert(self, conn, *, run_id: str, agent_id: str, origin: str, origin_source_id: str, tool_id: str,
                call_id: str, name: str, content: bytes, container_file_id: str | None = None,
                args: dict[str, Any] | None = None, meta: dict[str, Any] | None = None) -> RunFile:
        if len(content) > self._max_file_bytes:
            raise RunFileRejected("response_too_large",
                                  f"file {len(content)} byte vượt CAI_SANDBOX_MAX_FILE_BYTES={self._max_file_bytes}")
        root = self._root(conn, run_id)
        # Khóa dòng run gốc: đếm + chèn trong cùng transaction để các nhánh song song không vượt trần số file.
        conn.execute(select(runs.c.run_id).where(runs.c.run_id == root.run_id).with_for_update())
        self._check_room(conn, root.run_id, run_id)
        mime, extension, rows, columns = describe_table(content)
        file_id = f"rf_{uuid.uuid4().hex}"
        stem = _safe_name(name)
        digest = self.blobs.put(root.org_id, content)  # Spec 064: blob trước, dòng sau (rollback → blob mồ côi, GC dọn)
        # Spec 052 B1: hậu tố = digest ngắn của (args, nội dung) khi biết lời gọi — cùng lời gọi + cùng dữ liệu → cùng
        # tên, khác dữ liệu → khác tên; mốc nằm ở danh sách file, cột của CSV và `.meta.json`, không ở tên.
        suffix = (hashlib.sha256(f"{_canonical(args)}\n{digest}".encode()).hexdigest()[:8] if args is not None
                  else file_id[-8:])
        filename = stem if "." in stem else f"{stem}-{suffix}.{extension}"
        values = dict(file_id=file_id, org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
                      agent_id=agent_id, origin=origin, origin_source_id=origin_source_id, tool_id=tool_id,
                      call_id=call_id, name=filename, mime_type=mime, size_bytes=len(content),
                      digest=digest, row_count=rows, columns=list(columns),
                      container_file_id=container_file_id, args=args, meta=meta)
        conn.execute(insert(run_files).values(**values))
        return RunFile(file_id=file_id, run_id=run_id, name=filename, mime_type=mime, size_bytes=len(content),
                       digest=values["digest"], origin_source_id=origin_source_id, row_count=rows, columns=columns,
                       origin=origin, tool_id=tool_id, args=args, meta=meta)

    def store_tool_result(self, *, run_id: str, agent_id: str, tool_id: str, call_id: str, source_id: str,
                          content: bytes, args: dict[str, Any] | None = None,
                          meta: dict[str, Any] | None = None) -> RunFile:
        """Kết quả tool `result: file` (Spec 024 §2): tên file theo tool + đuôi theo nội dung (csv/json/txt). Spec 052:
        dòng file mang args + meta của lời gọi, kèm `<tên>.meta.json` (không tính trần số file)."""
        with self._engine.begin() as conn:
            stored = self._insert(conn, run_id=run_id, agent_id=agent_id, origin="tool_call",
                                  origin_source_id=source_id, tool_id=tool_id, call_id=call_id,
                                  name=tool_id.replace("_", "-"), content=content, args=args or {}, meta=meta)
            sidecar = json.dumps({"file": stored.name, "tool": tool_id, "args": args or {}, "meta": meta,
                                  "source_id": source_id}, ensure_ascii=False, indent=2, default=str).encode("utf-8")
            root = self._root(conn, run_id)
            conn.execute(insert(run_files).values(
                file_id=f"rf_{uuid.uuid4().hex}", org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
                agent_id=agent_id, origin="meta", origin_source_id=source_id, tool_id=tool_id, call_id=call_id,
                name=f"{stored.name}.meta.json", mime_type="application/json", size_bytes=len(sidecar),
                digest=self.blobs.put(root.org_id, sidecar), row_count=None, columns=[],
                args=args or {}, meta=meta))
            return stored

    def _link(self, conn, original: Any, *, run_id: str, agent_id: str) -> None:
        """Dòng `reused` (+ `.meta.json`) của `run_id` trỏ tới file gốc; run đã thấy file thì không thêm."""
        mine = conn.execute(select(run_files.c.file_id).where(
            run_files.c.run_id == run_id,
            or_(run_files.c.file_id == original.file_id, run_files.c.reused_from == original.file_id))).first()
        if mine is not None:
            return
        sidecars = conn.execute(select(run_files).where(
            run_files.c.run_id == original.run_id, run_files.c.origin == "meta",
            run_files.c.call_id == original.call_id)).all()
        for row in [original, *sidecars]:
            conn.execute(insert(run_files).values(
                file_id=f"rf_{uuid.uuid4().hex}", org_id=row.org_id, root_run_id=row.root_run_id,
                run_id=run_id, agent_id=agent_id, origin="reused" if row is original else "meta",
                origin_source_id=row.origin_source_id, tool_id=row.tool_id, call_id=row.call_id,
                name=row.name, mime_type=row.mime_type, size_bytes=row.size_bytes, digest=row.digest,
                row_count=row.row_count, columns=list(row.columns or []), content=None,
                reused_from=row.file_id, args=row.args, meta=row.meta))

    def reuse_file(self, *, run_id: str, agent_id: str, file_id: str) -> RunFile | None:
        """Spec 052 B2: file gốc (kết quả `result: file` đã tái dùng) thấy được ở `run_id` — thêm dòng `reused` trỏ tới
        file gốc và `.meta.json` của nó (cùng tên, cùng nội dung; không tính trần). Run đã thấy file (của chính nó hoặc
        đã có dòng tái dùng) thì không thêm. None = file gốc không còn."""
        with self._engine.begin() as conn:
            original = conn.execute(select(run_files).where(run_files.c.file_id == file_id)).first()
            if original is None:
                return None
            root = self._root(conn, run_id)
            if original.root_run_id != root.run_id or original.org_id != root.org_id:
                return None  # memo không qua cây run (request) khác
            conn.execute(select(runs.c.run_id).where(runs.c.run_id == root.run_id).with_for_update())
            self._link(conn, original, run_id=run_id, agent_id=agent_id)
        return RunFile(file_id=original.file_id, run_id=original.run_id, name=original.name,
                       mime_type=original.mime_type, size_bytes=int(original.size_bytes), digest=original.digest,
                       origin_source_id=original.origin_source_id, row_count=original.row_count,
                       columns=tuple(original.columns or ()), origin=original.origin, tool_id=original.tool_id,
                       args=original.args, meta=original.meta)


def _insert_attachment(conn, root: Any, *, run_id: str, agent_id: str, row: dict[str, Any],
                       blobs: BlobStore) -> RunFile:
    """Chép một file hội thoại thành file của run (`origin = attachment`, nguồn `file:<file_id>`, `call_id` = file_id);
    không tính trần số file của run (đã qua trần lúc tải lên/lưu). Spec 064: dòng mới trỏ cùng blob (org, sha256) với
    file hội thoại — không chép byte; file cũ còn byte trong DB thì blob được ghi trước."""
    ConversationFileContent(blobs).ensure_blob(conn, file_id=row["file_id"])
    meta = row["table_meta"] or {}
    file_id = f"rf_{uuid.uuid4().hex}"
    source_id = file_source_id(row["file_id"])
    name = _ascii_name(row["name"])
    columns = list(meta.get("columns") or [])
    conn.execute(insert(run_files).values(
        file_id=file_id, org_id=root.org_id, root_run_id=root.run_id, run_id=run_id,
        agent_id=agent_id, origin="attachment", origin_source_id=source_id,
        tool_id="attachment", call_id=row["file_id"], name=name,
        mime_type=row["mime_type"], size_bytes=row["size_bytes"], digest=row["sha256"],
        row_count=meta.get("row_count"), columns=columns))
    return RunFile(file_id=file_id, run_id=run_id, name=name, mime_type=row["mime_type"],
                   size_bytes=int(row["size_bytes"]), digest=row["sha256"], origin_source_id=source_id,
                   row_count=meta.get("row_count"), columns=tuple(columns), origin="attachment", tool_id="attachment")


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
            for row in file_rows(conn, root.org_id, missing):
                _insert_attachment(conn, root, run_id=run_id, agent_id=agent_id, row=row, blobs=self.blobs)

    def attach_passed_files(self, run_id: str) -> None:
        """R-03: file của cây run cha truyền qua `input_refs` của assignment (`rf_<id>`) → dòng `reused` của run con. Chỉ
        nhận file cha đang thấy (của chính cha hoặc của run con/cháu đã kết thúc, kể cả file cha nhận được theo cách này):
        giao việc không mở rộng file được thấy. Quyền đọc kiểm như file khác (`source.read` trên nguồn tạo ra file, mỗi
        lượt ở `SandboxRuntime`). Ref không hợp lệ/không thấy được thì bỏ qua."""
        with self._engine.begin() as conn:
            passed = conn.execute(select(assignments.c.parent_run_id, assignments.c.input_refs).where(
                assignments.c.child_run_id == run_id)).first()
            wanted = run_file_refs(passed.input_refs) if passed is not None else []
            if not wanted:
                return
            parent_sees = list(conn.execute(_VISIBLE_RUNS, {"run_id": passed.parent_run_id}).scalars())
            seen = conn.execute(select(run_files.c.file_id, run_files.c.reused_from).where(
                run_files.c.run_id.in_(parent_sees), run_files.c.origin.in_(_CHILD_FILE_ORIGINS),
                or_(run_files.c.file_id.in_(wanted), run_files.c.reused_from.in_(wanted)))).all()
            originals = list(dict.fromkeys(row.reused_from or row.file_id for row in seen))
            if not originals:
                return
            root = self._root(conn, run_id)
            conn.execute(select(runs.c.run_id).where(runs.c.run_id == root.run_id).with_for_update())
            agent_id = conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()
            for row in conn.execute(select(run_files).where(
                    run_files.c.file_id.in_(originals), run_files.c.root_run_id == root.run_id,
                    run_files.c.org_id == root.org_id)).all():
                self._link(conn, row, run_id=run_id, agent_id=agent_id)

    def visible_files(self, run_id: str) -> list[RunFile]:
        self.attach_conversation_files(run_id)
        self.attach_passed_files(run_id)
        with self._engine.connect() as conn:
            visible = list(conn.execute(_VISIBLE_RUNS, {"run_id": run_id}).scalars())
            rows = conn.execute(select(*_FILE_COLUMNS).where(run_files.c.run_id.in_(visible))
                                .order_by(run_files.c.created_at, run_files.c.file_id)).all()
        return [_run_file(row) for row in _dedupe_reused(rows)]

    def file_content(self, file_id: str) -> bytes:
        """Nội dung file: byte cũ trong DB nếu còn, dòng `reused` (Spec 052) đọc từ file gốc, còn lại blob (org, digest)
        trong kho (Spec 064)."""
        with self._engine.connect() as conn:
            for _ in range(4):
                row = conn.execute(select(run_files.c.content, run_files.c.reused_from, run_files.c.org_id,
                                          run_files.c.digest).where(run_files.c.file_id == file_id)).one()
                if row.content is not None:
                    return bytes(row.content)
                if row.reused_from is None:
                    return self.blobs.get(row.org_id, row.digest)
                file_id = row.reused_from
        raise LookupError("dòng file tái dùng không trỏ tới nội dung")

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

    def touch_container(self, container_id: str) -> None:
        """Idle TTL (Spec 031 §2): bump `updated_at` — mốc lần dùng cuối mà job dọn (`SandboxCleaner.sweep_idle`)
        tính container quá lâu không dùng. Gọi trước khi chuẩn bị/chạy nên lần chạy đang thực hiện không bao giờ bị coi
        là rảnh (TTL ≥ exec timeout, chặn ở cấu hình)."""
        with self._engine.begin() as conn:
            conn.execute(update(sandbox_containers).where(
                sandbox_containers.c.container_id == container_id).values(updated_at=func.now()))

    def known_produced(self, run_id: str) -> set[str]:
        """`container_file_id` đã lưu trong **cả cây run** (Spec 031 §2, Q14 08/10/2026): backend docker dùng một thư mục
        `/work` cho cả cây, nên file run khác đã harvest không được lưu lại thành file của run này."""
        with self._engine.connect() as conn:
            root = self._root(conn, run_id).run_id
            return set(conn.execute(select(run_files.c.container_file_id).where(
                run_files.c.root_run_id == root, run_files.c.container_file_id.is_not(None))).scalars())

    def tree_digests(self, run_id: str) -> set[str]:
        """Digest mọi file của cây run (file đầu vào đã materialize cho run bất kỳ trong cây, file các run đã tạo):
        harvest của backend docker bỏ qua (Q14 08/10/2026) — file đã thuộc cây không thành file mới của run khác."""
        with self._engine.connect() as conn:
            root = self._root(conn, run_id).run_id
            return set(conn.execute(select(run_files.c.digest).where(run_files.c.root_run_id == root)).scalars())

    def produced_budget(self, run_id: str) -> int:
        with self._engine.connect() as conn:
            return self._room(conn, self._root(conn, run_id).run_id, run_id)

    def save_produced(self, *, run_id: str, agent_id: str, call_id: str, container_id: str,
                      produced: ProducedFile) -> RunFile:
        with self._engine.begin() as conn:
            return self._insert(conn, run_id=run_id, agent_id=agent_id, origin="sandbox",
                                origin_source_id=f"sandbox:{call_id}", tool_id="sandbox_run", call_id=call_id,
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
                         resource_type="tool", resource_id="sandbox_run", decision="allow", run_id=run_id,
                         agent_id=agent_id, reason_code=execution.status,
                         payload_digest=hashlib.sha256(execution.code.encode("utf-8")).hexdigest(),
                         call_id=execution.call_id, connector=backend, duration_ms=duration_ms)


# Audit khi agent lưu file vào hội thoại (Spec 031 §1): không chứa nội dung, `payload_digest` = `sha256:<hex>`.
AGENT_FILE_SAVED_EVENT = "file.agent_saved"
# Nguồn không phải dữ liệu: nút "báo cáo của agent con" (Spec 050) — không lưu vào `sources` của file.
_NOT_A_SOURCE = ("report:",)


class PgRunConversationFiles:
    """File của hội thoại chứa run, phía agent (Spec 031 §1; Project Lead 08/10/2026 Q9, Q16–Q19).

    Hội thoại của run = hội thoại của run gốc. `max_file_bytes` (`CAI_SANDBOX_MAX_FILE_BYTES`) chặn byte của file agent
    lưu; `max_saved_per_run` (`CAI_SANDBOX_MAX_FILES_PER_RUN`) chặn số file một run được lưu vào hội thoại. Quyền dùng
    file (membership + câu trả lời đã chia sẻ, Q20) do caller kiểm qua `PlatformServices` trước khi lấy/đọc."""

    def __init__(self, engine: Engine, *, max_file_bytes: int, max_saved_per_run: int,
                 blobs: BlobStore | None = None) -> None:
        self._engine = engine
        self._max_file_bytes = max_file_bytes
        self._max_saved = max_saved_per_run
        self._blobs = blobs

    @property
    def blobs(self) -> BlobStore:
        return self._blobs or default_blob_store()

    def _root_row(self, conn, run_id: str) -> Any:
        root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
        if root is None:
            return None
        return conn.execute(select(runs.c.run_id, runs.c.org_id, runs.c.conversation_id, runs.c.initiator_id,
                                   runs.c.created_at, runs.c.request_id).where(runs.c.run_id == root.run_id)).one()

    def conversation(self, run_id: str) -> dict[str, Any] | None:
        """`org_id`, `conversation_id`, `root_run_id`, `initiator_id`, `started_at` (run gốc) — None khi run không thuộc
        hội thoại nào."""
        with self._engine.connect() as conn:
            root = self._root_row(conn, run_id)
        if root is None or root.conversation_id is None:
            return None
        return {"org_id": root.org_id, "conversation_id": root.conversation_id, "root_run_id": root.run_id,
                "initiator_id": root.initiator_id, "started_at": root.created_at}

    def files(self, run_id: str) -> list[dict[str, Any]]:
        """Metadata file chưa xóa của hội thoại (người tải lên + agent lưu), mới nhất trước, kèm `uploader_name`."""
        from persistence.schema import principals

        conversation = self.conversation(run_id)
        if conversation is None:
            return []
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(select(*META_COLUMNS).where(
                conversation_files.c.org_id == conversation["org_id"],
                conversation_files.c.conversation_id == conversation["conversation_id"],
                conversation_files.c.deleted_at.is_(None)).order_by(conversation_files.c.created_seq.desc())).all()]
            ids = sorted({row["uploader_ref"] for row in rows})
            names = dict(conn.execute(select(principals.c.principal_id, principals.c.display_name).where(
                principals.c.org_id == conversation["org_id"], principals.c.principal_id.in_(ids))).all()) if ids else {}
        for row in rows:
            row["uploader_name"] = names.get(row["uploader_ref"]) or row["uploader_ref"]
        return rows

    def offered(self, run_id: str) -> list[str]:
        """File hội thoại đã được đưa cho run (đính kèm, `input_refs`, đã lấy)."""
        with self._engine.connect() as conn:
            return visible_file_ids(conn, run_id)

    def tree_run_ids(self, run_id: str) -> set[str]:
        """Mọi run của cây run chứa `run_id` (file agent lưu trong chính yêu cầu này không phải "file từ yêu cầu trước")."""
        with self._engine.connect() as conn:
            root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
            if root is None:
                return set()
            return set(conn.execute(_TREE_RUNS, {"run_id": root.run_id}).scalars())

    def tree_tool_calls(self, run_id: str) -> list[tuple[str, dict[str, Any]]]:
        """Kết quả tool connector của các run con đã giao về trong cây run chứa `run_id` (Spec 068 §7, `artifact_render
        data`): `(agent của run đã gọi tool, kết quả)`, mỗi lời gọi một mục.

        Đọc `assignments.result` như `EvidenceServices._tool_result_source`. Kết quả của cha chứa luôn kết quả của mọi cháu
        (`ChildResult.tool_results` gộp cả nhánh dưới) nên mỗi lời gọi quy về assignment sâu nhất chứa nó — đúng run đã
        gọi, không phải tổ tiên. Kết quả của chính run đang chạy chưa nằm ở DB (state của graph): caller tự nối."""
        with self._engine.connect() as conn:
            root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
            if root is None:
                return []
            tree = list(conn.execute(_TREE_RUNS, {"run_id": root.run_id}).scalars())
            rows = conn.execute(select(
                assignments.c.parent_run_id, assignments.c.child_run_id, assignments.c.target_agent_id,
                assignments.c.result).where(
                assignments.c.org_id == root.org_id, assignments.c.parent_run_id.in_(tree),
                assignments.c.assignee_kind == "agent", assignments.c.result.is_not(None))).all()
        depth = {root.run_id: 0}
        for _ in range(len(tree)):  # cây run nông (≤ 64 tầng): lặp tới khi hết run mới
            for row in rows:
                if row.parent_run_id in depth and row.child_run_id and row.child_run_id not in depth:
                    depth[row.child_run_id] = depth[row.parent_run_id] + 1
        best: dict[tuple[str, bool], tuple[int, str, dict[str, Any]]] = {}
        for row in rows:
            level = depth.get(row.child_run_id or "", 0)
            for result in (row.result or {}).get("tool_results", []):
                key = (str(result.get("call_id")), bool(result.get("reused_from_call")))  # tái dùng: cùng call_id gốc
                if key not in best or level > best[key][0]:
                    best[key] = (level, row.target_agent_id, result)
        return [(agent_id, result) for _, agent_id, result in best.values()]

    def request_attachments(self, run_id: str) -> set[str]:
        """File đính kèm tin nhắn tạo request của cây run (đã có trong `attachments` của context, không liệt kê lại)."""
        from persistence.schema import messages, turn_requests

        with self._engine.connect() as conn:
            root = self._root_row(conn, run_id)
            if root is None or root.request_id is None:
                return set()
            refs = conn.execute(select(messages.c.attachment_refs).select_from(
                turn_requests.join(messages, turn_requests.c.message_id == messages.c.message_id)).where(
                turn_requests.c.org_id == root.org_id, turn_requests.c.request_id == root.request_id)).scalar()
        return {item for item in refs or [] if isinstance(item, str)}

    def content(self, file_id: str) -> bytes:
        with self._engine.connect() as conn:
            return ConversationFileContent(self.blobs).read(conn, file_id=file_id)

    def text(self, file_id: str) -> str:
        """Chữ để agent đọc (Spec 169: chữ rút từ PDF/DOCX nếu có)."""
        with self._engine.connect() as conn:
            return ConversationFileContent(self.blobs).read_text(conn, file_id=file_id)

    def pull(self, run_id: str, file_id: str) -> RunFile | None:
        """Lấy file hội thoại vào run: dòng `run_files` `origin = attachment` (một lần mỗi run; gọi lại trả dòng cũ). None
        = file không thuộc hội thoại của run hoặc đã xóa. Caller đã kiểm quyền."""
        with self._engine.begin() as conn:
            root = self._root_row(conn, run_id)
            if root is None or root.conversation_id is None:
                return None
            rows = file_rows(conn, root.org_id, [file_id])
            if not rows or rows[0]["conversation_id"] != root.conversation_id or rows[0]["deleted_at"] is not None:
                return None
            conn.execute(select(runs.c.run_id).where(runs.c.run_id == run_id).with_for_update())
            existing = conn.execute(select(*_FILE_COLUMNS).where(
                run_files.c.run_id == run_id, run_files.c.origin == "attachment",
                run_files.c.call_id == file_id)).first()
            if existing is not None:
                return _run_file(existing)
            agent_id = conn.execute(select(runs.c.agent_id).where(runs.c.run_id == run_id)).scalar_one()
            return _insert_attachment(conn, root, run_id=run_id, agent_id=agent_id, row=rows[0], blobs=self.blobs)

    def run_sources(self, run_id: str) -> list[str]:
        """Nguồn của file run thấy (file của run + run con đã xong, nguồn tạo ra từng file) và file hội thoại được đưa
        cho run — phần nguồn platform biết từ DB; caller nối thêm evidence trong state của run."""
        with self._engine.connect() as conn:
            visible = list(conn.execute(_VISIBLE_RUNS, {"run_id": run_id}).scalars())
            sources = list(conn.execute(select(run_files.c.origin_source_id).where(
                run_files.c.run_id.in_(visible)).distinct()).scalars())
            sources += [file_source_id(item) for item in visible_file_ids(conn, run_id)]
        return sources

    def save(self, *, run_id: str, agent_id: str, name: str, content: bytes, sources: Sequence[str]) -> dict[str, Any]:
        """Lưu file agent vào hội thoại của run (`origin = agent`) + audit `file.agent_saved`, một transaction. `sources`
        trải phẳng: nguồn `file:` trỏ tới file agent khác được thay bằng nguồn của file đó. Vượt trần → `RunFileRejected`."""
        import mimetypes

        from domain.uploads import UploadRejected, inspect_upload, sanitize_name
        from persistence.conversation_files import new_file_id

        if not content:
            raise RunFileRejected("invalid_args", "file rỗng, không lưu")
        if len(content) > self._max_file_bytes:
            raise RunFileRejected("response_too_large",
                                  f"file {len(content)} byte vượt CAI_SANDBOX_MAX_FILE_BYTES={self._max_file_bytes}")
        clean = sanitize_name(name)
        try:
            inspected = inspect_upload(clean, content)
            mime, kind, meta = inspected.mime_type, inspected.kind, inspected.table_meta
            if inspected.document:
                # Spec 169: chữ PDF/DOCX chỉ rút lúc người dùng tải lên; file agent sinh ra giữ như file thường.
                kind = "file"
        except UploadRejected:
            # Không thuộc loại tải lên được (vd .docx code sinh ra) hoặc nội dung không khớp đuôi: lưu như file thường.
            mime, kind, meta = mimetypes.guess_type(clean)[0] or "application/octet-stream", "file", None
        sha256 = hashlib.sha256(content).hexdigest()
        with self._engine.begin() as conn:
            root = self._root_row(conn, run_id)
            if root is None or root.conversation_id is None:
                raise RunFileRejected("not_allowed", "run không thuộc hội thoại nào: không có nơi lưu file")
            conn.execute(select(runs.c.run_id).where(runs.c.run_id == run_id).with_for_update())
            saved = conn.execute(select(func.count()).select_from(conversation_files).where(
                conversation_files.c.source_run_id == run_id)).scalar_one()
            if saved >= self._max_saved:
                raise RunFileRejected("not_allowed", f"run này đã lưu {saved} file vào hội thoại, tối đa "
                                                     f"CAI_SANDBOX_MAX_FILES_PER_RUN={self._max_saved}")
            flat = _flatten_sources(conn, root.org_id, sources)
            file_id = new_file_id()
            self.blobs.put(root.org_id, content)  # Spec 064: blob trước, dòng sau
            conn.execute(insert(conversation_files).values(
                file_id=file_id, org_id=root.org_id, conversation_id=root.conversation_id,
                uploader_ref=root.initiator_id, name=clean, mime_type=mime, kind=kind, size_bytes=len(content),
                sha256=sha256, table_meta=meta, origin="agent", agent_id=agent_id,
                source_run_id=run_id, sources=flat))
            append_audit(conn, org_id=root.org_id, actor_id=root.initiator_id, event=AGENT_FILE_SAVED_EVENT,
                         resource_type="file", resource_id=file_id, decision="allow", run_id=run_id,
                         agent_id=agent_id, reason_code=kind, payload_digest=f"sha256:{sha256}")
            row = conn.execute(select(*META_COLUMNS).where(conversation_files.c.file_id == file_id)).one()
        return dict(row._mapping)


def _flatten_sources(conn, org_id: str, sources: Sequence[str]) -> list[str]:
    """Nguồn của file agent: bỏ trùng/nút báo cáo; `file:` của file agent khác → nguồn của file đó (không lồng)."""
    from domain.sources import parse_file_source_id

    wanted = [item for item in dict.fromkeys(sources)
              if isinstance(item, str) and item and not item.startswith(_NOT_A_SOURCE)]
    ids = [file_id for item in wanted if (file_id := parse_file_source_id(item))]
    agent_files: dict[str, list[str]] = {}
    if ids:
        agent_files = {row.file_id: list(row.sources or []) for row in conn.execute(select(
            conversation_files.c.file_id, conversation_files.c.sources).where(
            conversation_files.c.org_id == org_id, conversation_files.c.file_id.in_(ids),
            conversation_files.c.origin == "agent")).all()}
    out: list[str] = []
    for item in wanted:
        file_id = parse_file_source_id(item)
        for source in agent_files.get(file_id, [item]) if file_id else [item]:
            if source not in out:
                out.append(source)
    return out


def run_tree_files(engine: Engine, run_id: str) -> list[dict[str, Any]]:
    """Spec 052 B3: file của run con và các run bên dưới đã xong (kết quả tool `result: file`, file sandbox sinh ra, file
    tái dùng) — dữ liệu cho `ChildResult.files`, do platform dựng (không do model viết): file_id, tên, tool, args, meta
    rút gọn, số dòng, nguồn. Không hash nội dung."""
    with engine.connect() as conn:
        visible = list(conn.execute(_VISIBLE_RUNS, {"run_id": run_id}).scalars())
        rows = conn.execute(select(*_FILE_COLUMNS).where(
            run_files.c.run_id.in_(visible), run_files.c.origin.in_(_CHILD_FILE_ORIGINS))
            .order_by(run_files.c.created_at, run_files.c.file_id)).all()
    return [{"file_id": row.reused_from or row.file_id, "name": row.name, "tool_id": row.tool_id, "args": row.args,
             "meta": short_meta(row.meta), "row_count": row.row_count, "source_id": row.origin_source_id}
            for row in _dedupe_reused(rows)]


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
    """Xóa container/file trên provider khi hết hạn giữ (Spec 024 §3, Q1). Mỗi lượt xử lý tối đa `batch` cây run.
    Backend docker kèm idle TTL (`idle_ttl_seconds`, Spec 031 §2): hủy container quá lâu không dùng của cây run chưa
    kết thúc; backend hosted bỏ qua (provider tự hết hạn container 20 phút idle)."""

    def __init__(self, engine: Engine, backend: SandboxBackend, *, retention_hours: int, idle_ttl_seconds: int = 0,
                 batch: int = 20) -> None:
        self._engine = engine
        self._backend = backend
        self._retention = timedelta(hours=retention_hours)
        self._idle_ttl = timedelta(seconds=idle_ttl_seconds) if idle_ttl_seconds > 0 else None
        # Cặp (container_id, updated_at) đã hủy do idle trong process này: dòng giữ `active` nên không có bộ nhớ này
        # job sẽ chọn lại container đã hủy mỗi nhịp (rm -f no-op lặp, đếm sai). Run chạy lại → `touch_container` đổi
        # `updated_at` → cặp khác bộ nhớ → hủy đúng khi idle lần nữa. Restart worker: một lượt rm -f no-op thêm — vô hại.
        self._idle_stopped: dict[str, Any] = {}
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

    def sweep_orphans(self) -> int:
        """Spec 064: thư mục run files area + container `cai-sbx-*` của cây run không còn dòng trong `runs` (xóa hội
        thoại, `dev:clear-chats`) → xóa. Chỉ backend có `sandbox_roots`/`remove_roots` (docker). Trả số cây đã dọn."""
        roots_of = getattr(self._backend, "sandbox_roots", None)
        if roots_of is None:
            return 0
        present = set(roots_of())
        if not present:
            return 0
        with self._engine.connect() as conn:
            alive = set(conn.execute(select(runs.c.run_id).where(runs.c.run_id.in_(sorted(present)))).scalars())
        missing = sorted(present - alive)
        if not missing:
            return 0
        failures = dict(self._backend.remove_roots(missing))
        if failures:
            logger.warning("dọn sandbox mồ côi: %s cây lỗi, thử lại lượt sau", len(failures))
        return len(missing) - len(failures)

    def _idle_containers(self, conn, now: datetime) -> list[Any]:
        """Container `active` của cây run **chưa kết thúc** mà `updated_at` cũ hơn idle TTL (Spec 031 §2), mới idle trước
        (DESC — container đã hủy có `updated_at` cũ nhất, không chiếm batch của container idle mới). Cây đã kết thúc
        không nằm đây — thuộc `clean_request`/`_due_roots` (xóa cả container lẫn run files area)."""
        if self._idle_ttl is None:
            return []
        return conn.execute(select(
            sandbox_containers.c.container_id, sandbox_containers.c.updated_at, sandbox_containers.c.org_id,
            sandbox_containers.c.root_run_id, runs.c.initiator_id)
            .select_from(sandbox_containers.join(runs, and_(
                sandbox_containers.c.org_id == runs.c.org_id,
                sandbox_containers.c.root_run_id == runs.c.run_id,
                runs.c.parent_run_id.is_(None))))
            .where(sandbox_containers.c.status == "active",
                   sandbox_containers.c.updated_at <= now - self._idle_ttl,
                   runs.c.status.not_in(TERMINAL_RUN_STATUSES))
            .order_by(sandbox_containers.c.updated_at.desc()).limit(self._batch)).all()

    def sweep_idle(self, now: datetime | None = None) -> int:
        """Idle TTL backend docker (Spec 031 §2): container `cai-sbx-*` của cây run chưa kết thúc quá
        `CAI_SANDBOX_IDLE_TTL_SECONDS` không có lần chạy → `docker rm -f` để trả CPU/RAM, **giữ run files area** — run
        pause chờ duyệt hay worker chết giữa chừng vẫn chạy lại được (lần chạy sau tạo lại container, file materialize
        lại). Dòng `sandbox_containers` giữ `active`: dọn khi cây kết thúc (`clean_request`/`_due_roots`) vẫn thấy và
        xóa nốt container lẫn thư mục; container đã hủy trong process này không chọn lại (đếm đúng số đã hủy). Lỗi hủy →
        audit `sandbox.cleanup_failed`, thử lại lượt sau. Backend không có `stop_containers` (hosted) thì bỏ qua. Trả số
        container đã hủy."""
        stop = getattr(self._backend, "stop_containers", None)
        if self._idle_ttl is None or stop is None:
            return 0
        now = now or datetime.now(UTC)
        with self._engine.connect() as conn:
            rows = self._idle_containers(conn, now)
        rows = [row for row in rows if self._idle_stopped.get(row.container_id) != row.updated_at]
        if not rows:
            return 0
        failures = dict(stop([row.container_id for row in rows]))
        for row in rows:
            if row.container_id not in failures:
                self._idle_stopped[row.container_id] = row.updated_at
        if failures:
            with self._engine.begin() as conn:
                for row in rows:
                    if row.container_id in failures:
                        append_audit(conn, org_id=row.org_id, actor_id=row.initiator_id,
                                     event=SANDBOX_CLEANUP_FAILED_EVENT, resource_type="tool",
                                     resource_id="sandbox_run", decision="error", run_id=row.root_run_id,
                                     reason_code=failures[row.container_id], call_id=row.container_id,
                                     connector=self._backend.name)
            logger.warning("hủy container idle: %s lỗi, thử lại lượt sau", len(failures))
        return len(rows) - len(failures)

    @system_entry("sandbox cleanup: container/file hết hạn của mọi org")
    def run_once(self, now: datetime | None = None) -> int:
        """Số mục (container + file + cây mồ côi) đã xóa trong lượt này."""
        now = now or datetime.now(UTC)
        removed = 0
        try:
            removed += self.sweep_orphans()
        except Exception:  # noqa: BLE001 — dọn mồ côi lỗi không chặn phần dọn theo DB
            logger.exception("dọn sandbox mồ côi lỗi; thử lại lượt sau")
        try:
            removed += self.sweep_idle(now)
        except Exception:  # noqa: BLE001 — idle TTL lỗi không chặn phần dọn còn lại
            logger.exception("hủy container idle lỗi; thử lại lượt sau")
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

    def clean_request(self, request_id: str) -> int:
        """Backend docker (Spec 031 §2, Q12 08/10/2026): cây run của request vừa kết thúc → xóa ngay container và thư mục
        file của cây, không chờ lượt dọn định kỳ (lượt định kỳ vẫn là lưới an toàn khi worker chết giữa chừng). Run gốc
        chưa kết thúc → không làm gì."""
        with self._engine.connect() as conn:
            root = conn.execute(select(runs.c.run_id, runs.c.org_id).where(
                runs.c.request_id == request_id, runs.c.parent_run_id.is_(None),
                runs.c.status.in_(TERMINAL_RUN_STATUSES))).first()
            if root is None:
                return 0
            containers = list(conn.execute(select(sandbox_containers.c.container_id).where(
                sandbox_containers.c.root_run_id == root.run_id,
                sandbox_containers.c.status != "deleted")).scalars())
        if not containers:
            return 0
        return self._clean(root.org_id, root.run_id, containers, [])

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
                                 resource_type="tool", resource_id="sandbox_run", decision="error",
                                 run_id=root_run_id, reason_code=error, call_id=item, connector=self._backend.name)
        if failures:
            logger.warning("dọn sandbox của cây %s: %s mục lỗi, thử lại lượt sau", root_run_id, len(failures))
        return len(done_containers) + len(done_files)
