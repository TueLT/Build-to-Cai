"""Bản xuất dữ liệu của cả tenant: org gốc và mọi space (Spec 113 §2).

- Yêu cầu (`request_export`) ghi một dòng `org_exports` `queued` ở org gốc; mỗi org chỉ một bản `queued`/`running`
  (unique một phần) → `ExportInProgress`.
- Worker nhận việc bằng `claim_export` (`FOR UPDATE SKIP LOCKED`, lease 30 phút, `attempts` tăng mỗi lần nhận và là fence:
  lần gia hạn/kết thúc của worker cũ không ghi được nữa). Worker chết thì lease hết hạn, worker khác nhận lại; quá
  `MAX_ATTEMPTS` lần → `failed` (`export_failed`) + thông báo `org.export_failed`.
- `build_archive` dựng zip dưới `tenant_scope(org gốc)` (RLS chặn thêm một lớp ngoài điều kiện `WHERE`): `manifest.json`,
  `README.txt`, `tables/<bảng>.jsonl` (mọi bảng có cột org, trừ `SKIPPED_TABLES`, bỏ `SKIPPED_COLUMNS` và cột vector),
  `files/<org>/<sha256>` (mọi blob của từng org, trừ archive của các bản xuất và `SKIPPED_FILES`). Archive vào kho blob của org gốc bằng
  `BlobStore.put_file`; `ready` kèm hạn tải `CAI_ORG_EXPORT_RETENTION_DAYS` ngày + thông báo `org.export_ready`.
- `expire_exports`: bản hết hạn → `expired`, xóa blob archive.

Không có secret trong archive: khóa provider đã mã hóa, hash token phiên, hash khóa webhook, mã liên kết một lần, token
và mật khẩu đã lưu của máy tính agent, hồ sơ trình duyệt đều bị bỏ (test tìm chuỗi secret đã gieo). Thêm bảng có cột org mới thì test phân loại kiểm cột có tên giống secret phải được
khai ở đây.
"""

import base64
import json
import logging
import os
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, Engine, Table, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from harness.runtime.messages import platform_message
from persistence.audit import append_audit
from persistence.blobs import BlobNotFound, BlobStore
from persistence.notifications import next_notification_sequence
from persistence.outbox import append_event
from persistence.schema import (
    PgVector, computer_profiles, metadata, notifications, org_exports, orgs,
)
from persistence.tenancy import system_scope, tenant_scope
from persistence.user_preferences import user_locale
from runtime_config import org_export_retention_days

logger = logging.getLogger("cai.org_export")

EXPORT_FORMAT = "cai-org-export"
EXPORT_FORMAT_VERSION = 1
LEASE = timedelta(minutes=30)
MAX_ATTEMPTS = 3
LIST_LIMIT = 20
EXPORT_FAILED = "export_failed"
ORG_COLUMNS = ("org_id", "owner_org_id")
# Gia hạn lease sau mỗi ngần này file (và sau mỗi bảng).
RENEW_EVERY_FILES = 200
_ROW_BATCH = 1000
_COPY_BLOCK = 1024 * 1024

# Bảng có cột org không xuất, kèm lý do (Spec 113 §2). Mọi bảng có cột org khác đều được xuất.
SKIPPED_TABLES: dict[str, str] = {
    "identity_link_codes": "Mã liên kết định danh dùng một lần (secret, chỉ lưu hash).",
    "computer_device_pairings": "Mã ghép máy của người dùng dùng một lần, 10 phút (secret, chỉ lưu hash; Spec 173).",
    "idempotency_keys": "Khóa chống gửi trùng của API: dữ liệu vận hành, không phải dữ liệu của khách.",
    "outbox_events": "Hàng phát sự kiện realtime nội bộ.",
    "email_outbox": "Hàng gửi email (có thể chứa liên kết dùng một lần); dọn theo Spec 102.",
    "tool_call_memos": "Bộ nhớ đệm kết quả tool trong một run.",
    "org_exports": "Chính các bản xuất (archive cũ không nằm trong archive mới).",
    "org_deletions": "Lịch xóa tổ chức và bản ghi còn lại sau khi xóa (Spec 113 §3.4): dữ liệu vận hành.",
    "principal_presence": "Nhịp hiện diện của tab đang mở (Spec 168): dữ liệu vận hành, tự hết hạn sau vài phút.",
}
# Cột không xuất trong bảng được xuất: secret, hoặc dữ liệu tính lại được. Cột kiểu vector luôn bị bỏ (tính lại được từ
# văn bản đi kèm).
SKIPPED_COLUMNS: dict[str, dict[str, str]] = {
    "org_provider_keys": {
        "ciphertext": "Khóa API của provider đã mã hóa (secret).",
        "wrapped_key": "Khóa dữ liệu đã bọc bằng KMS (secret).",
        "kms_key_id": "Định danh khóa KMS của hạ tầng.",
        "key_fingerprint": "Dấu vân tay của khóa API (dò ngược được khi đoán khóa).",
    },
    "user_sessions": {"token_hash": "Hash của token phiên đăng nhập."},
    "routines": {"webhook_token_hash": "Hash SHA-256 của khóa webhook routine (Spec 165)."},
    # Máy tính của agent (Spec 170–172).
    "computer_sessions": {
        "token_sealed": "Token nối tới máy tính của agent, đã mã hóa (secret).",
        "endpoint": "Địa chỉ nội bộ của máy tính agent (hạ tầng).",
    },
    "computer_saved_logins": {"sealed": "Mật khẩu đã lưu cho site, mã hóa phong bì (secret)."},
    "computer_profiles": {"digest": "Hồ sơ trình duyệt (cookie, đăng nhập) đã mã hóa; file không xuất (SKIPPED_FILES)."},
    # Máy của người dùng (Spec 173): hồ sơ trình duyệt ở lại máy người, không có trên platform.
    "computer_devices": {
        "token_hash": "Hash SHA-256 của token máy của helper.",
        "relay_url": "Địa chỉ nội bộ của instance API mà helper đang nối (hạ tầng).",
    },
    # Spec 168: endpoint của dịch vụ push là capability URL (ai có nó gửi được tới thiết bị), `auth` là bí mật xác thực.
    "push_subscriptions": {
        "endpoint": "URL đăng ký của dịch vụ push trình duyệt (capability URL).",
        "p256dh": "Khóa công khai của thiết bị để mã hóa payload.",
        "auth": "Bí mật xác thực của thiết bị (RFC 8291).",
    },
    "org_invites": {"token_hash": "Hash SHA-256 của token trong link mời (Spec 114)."},
}
# Blob không xuất (theo bảng trỏ tới nó): secret hoặc vô dụng ngoài platform.
SKIPPED_FILES: dict[str, str] = {
    "computer_profiles": "Hồ sơ trình duyệt của agent (cookie, đăng nhập đã giữ), mã hóa bằng khóa của platform.",
}


class ExportInProgress(Exception):
    """Org đã có một bản xuất `queued`/`running`."""


class ExportLeaseLost(Exception):
    """Worker khác đã nhận lại bản xuất này (lease hết hạn); lượt hiện tại dừng, không ghi kết quả."""


@dataclass(frozen=True)
class ClaimedExport:
    export_id: str
    org_id: str
    requested_by: str
    attempts: int


@dataclass(frozen=True)
class ExportedTable:
    table: Table
    org_column: str
    columns: tuple[str, ...]


def org_column_of(table: Table) -> str | None:
    return next((name for name in ORG_COLUMNS if name in table.c), None)


def exported_tables() -> list[ExportedTable]:
    """Bảng xuất theo thứ tự phụ thuộc (bảng được tham chiếu trước), cột đã bỏ secret và vector."""
    out = []
    for table in metadata.sorted_tables:
        org_column = org_column_of(table)
        if org_column is None or table.name in SKIPPED_TABLES:
            continue
        skipped = SKIPPED_COLUMNS.get(table.name, {})
        columns = tuple(column.name for column in table.columns
                        if column.name not in skipped and not isinstance(column.type, PgVector))
        out.append(ExportedTable(table, org_column, columns))
    return out


def tenant_orgs(conn: Connection, root: str) -> list[dict[str, Any]]:
    """Org gốc trước, rồi các space theo id."""
    rows = conn.execute(select(orgs.c.org_id, orgs.c.name, orgs.c.parent_org_id).where(
        (orgs.c.org_id == root) | (orgs.c.parent_org_id == root))).mappings().all()
    return sorted((dict(row) for row in rows), key=lambda row: (row["parent_org_id"] is not None, row["org_id"]))


# --- Yêu cầu và danh sách (gọi từ API, phạm vi tenant của request) ---


def request_export(conn: Connection, *, root: str, requested_by: str) -> dict[str, Any]:
    export_id = f"exp_{uuid.uuid4().hex}"
    try:
        with conn.begin_nested():
            conn.execute(insert(org_exports).values(export_id=export_id, org_id=root, status="queued",
                                                    requested_by=requested_by))
    except IntegrityError as error:
        if "uq_org_exports_org_id_in_progress" in str(error.orig):
            raise ExportInProgress(root) from None
        raise
    return {"export_id": export_id, "status": "queued"}


def list_exports(conn: Connection, root: str) -> list[dict[str, Any]]:
    rows = conn.execute(select(org_exports).where(org_exports.c.org_id == root)
                        .order_by(org_exports.c.created_seq.desc()).limit(LIST_LIMIT)).mappings().all()
    return [export_view(row) for row in rows]


def export_view(row) -> dict[str, Any]:
    ready = row["status"] == "ready"
    return {
        "export_id": row["export_id"], "status": row["status"], "requested_by": row["requested_by"],
        "created_at": row["created_at"], "finished_at": row["finished_at"], "size_bytes": row["size_bytes"],
        "download_url": f"/api/v1/org/exports/{row['export_id']}/download" if ready else None,
        "expires_at": row["expires_at"], "error_code": row["error_code"],
    }


def export_row(conn: Connection, root: str, export_id: str):
    return conn.execute(select(org_exports).where(org_exports.c.org_id == root,
                                                  org_exports.c.export_id == export_id)).mappings().first()


# --- Job của worker ---


_CLAIM = text("""
    UPDATE org_exports SET status = 'running', attempts = attempts + 1, started_at = now(),
        lease_until = now() + make_interval(secs => :lease)
    WHERE export_id = (
        SELECT export_id FROM org_exports
        WHERE status = 'queued' OR (status = 'running' AND lease_until < now())
        ORDER BY created_seq FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING export_id, org_id, requested_by, attempts
""")


def claim_export(engine: Engine) -> ClaimedExport | None:
    """Nhận một bản xuất (mới, hoặc của worker đã chết). Quá `MAX_ATTEMPTS` → `failed` ngay, trả None."""
    with system_scope("org export: nhận việc xuất dữ liệu"), engine.begin() as conn:
        row = conn.execute(_CLAIM, {"lease": LEASE.total_seconds()}).mappings().first()
        if row is None:
            return None
        claimed = ClaimedExport(row["export_id"], row["org_id"], row["requested_by"], row["attempts"])
        if claimed.attempts > MAX_ATTEMPTS:
            _fail(conn, claimed)
            return None
        return claimed


def _fenced(claimed: ClaimedExport):
    return (org_exports.c.export_id == claimed.export_id, org_exports.c.status == "running",
            org_exports.c.attempts == claimed.attempts)


def renew_lease(engine: Engine, claimed: ClaimedExport) -> None:
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        renewed = conn.execute(update(org_exports).where(*_fenced(claimed)).values(
            lease_until=text(f"now() + make_interval(secs => {int(LEASE.total_seconds())})"))).rowcount
    if not renewed:
        raise ExportLeaseLost(claimed.export_id)


def release_after_error(engine: Engine, claimed: ClaimedExport) -> None:
    """Lượt lỗi: hết lease ngay để lượt sau (worker này hoặc khác) nhận lại; `attempts` đã tính lượt này."""
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        conn.execute(update(org_exports).where(*_fenced(claimed)).values(lease_until=text("now()")))


def _notify(conn: Connection, claimed: ClaimedExport, kind: str, **params: str) -> None:
    # Chữ thông báo theo ngôn ngữ tài khoản của người yêu cầu (Spec 140 §8e); `kind` cũng là key của chữ.
    summary = platform_message(kind, locale=user_locale(conn, claimed.org_id, claimed.requested_by), **params)
    notification_id = f"ntf:{kind}:{claimed.export_id}"
    sequence = next_notification_sequence(conn, claimed.org_id, claimed.requested_by)
    conn.execute(insert(notifications).values(
        notification_id=notification_id, org_id=claimed.org_id, recipient_id=claimed.requested_by, sequence=sequence,
        kind=kind, target_ref=claimed.export_id, summary=summary))
    append_event(conn, org_id=claimed.org_id, aggregate_type="notification", aggregate_id=notification_id,
                 event_type="notification.created", payload={"notification_id": notification_id, "sequence": sequence},
                 audience={"user_ids": [claimed.requested_by]}, correlation_id=claimed.export_id)


def _fail(conn: Connection, claimed: ClaimedExport) -> None:
    conn.execute(update(org_exports).where(org_exports.c.export_id == claimed.export_id).values(
        status="failed", finished_at=text("now()"), lease_until=None, error_code=EXPORT_FAILED))
    append_audit(conn, org_id=claimed.org_id, actor_id=claimed.requested_by, event="org.export_failed",
                 resource_type="org", resource_id=claimed.export_id, decision="failed", reason_code=EXPORT_FAILED)
    _notify(conn, claimed, "org.export_failed")
    logger.error("bản xuất %s của %s thất bại sau %s lần", claimed.export_id, claimed.org_id, MAX_ATTEMPTS)


def _default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, uuid.UUID):
        return str(value)
    raise TypeError(f"không ghi được kiểu {type(value).__name__}")


def _rows(conn: Connection, item: ExportedTable, tenant: list[str]) -> Iterator[dict[str, Any]]:
    table = item.table
    order = list(table.primary_key.columns) or [table.c[item.columns[0]]]
    query = select(*(table.c[name] for name in item.columns)).where(table.c[item.org_column].in_(tenant)).order_by(*order)
    result = conn.execution_options(stream_results=True, yield_per=_ROW_BATCH).execute(query)
    for row in result.mappings():
        yield dict(row)


def _readme(root: str, export_id: str) -> str:
    return (
        f"cAI — bản xuất dữ liệu của tổ chức {root} ({export_id})\n\n"
        "manifest.json   danh sách org (org gốc và các space), số dòng mỗi bảng, số file, phần bị bỏ và lý do\n"
        "tables/*.jsonl  mỗi dòng là một bản ghi JSON của bảng cùng tên; thời gian theo ISO 8601 (UTC), dữ liệu nhị phân"
        " mã hóa base64\n"
        "files/<org>/<sha256>  nội dung file (tên file gốc nằm ở dòng tương ứng trong tables/, ví dụ"
        " conversation_files.name)\n\n"
        f"cAI organization data export for {root} ({export_id})\n\n"
        "manifest.json   orgs (root and spaces), row count per table, file count, omitted parts with reasons\n"
        "tables/*.jsonl  one JSON record per line for the table of the same name; times in ISO 8601 (UTC), binary data"
        " base64-encoded\n"
        "files/<org>/<sha256>  file contents (the original file name is in the matching row under tables/, for example"
        " conversation_files.name)\n"
    )


def build_archive(engine: Engine, store: BlobStore, claimed: ClaimedExport, path: str) -> dict[str, Any]:
    """Ghi zip của cả tenant vào `path`; trả manifest. Gia hạn lease sau mỗi bảng và mỗi `RENEW_EVERY_FILES` file."""
    root = claimed.org_id
    started = datetime.now(UTC)
    with tenant_scope(root), engine.connect() as conn:
        orgs_view = tenant_orgs(conn, root)
        tenant = [row["org_id"] for row in orgs_view]
        old_archives = set(conn.execute(select(org_exports.c.archive_digest).where(
            org_exports.c.org_id == root, org_exports.c.archive_digest.is_not(None))).scalars())
        skipped_files = {(row.org_id, row.digest) for row in conn.execute(
            select(computer_profiles.c.org_id, computer_profiles.c.digest).where(
                computer_profiles.c.org_id.in_(tenant), computer_profiles.c.digest.is_not(None)))}
    tables: dict[str, int] = {}
    files = 0
    file_bytes = 0
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for item in exported_tables():
            count = 0
            with tenant_scope(root), engine.connect() as conn:
                with archive.open(f"tables/{item.table.name}.jsonl", "w", force_zip64=True) as out:
                    for row in _rows(conn, item, tenant):
                        out.write(json.dumps(row, default=_default, ensure_ascii=False).encode("utf-8") + b"\n")
                        count += 1
            tables[item.table.name] = count
            renew_lease(engine, claimed)
        for org_id in tenant:
            for digest in sorted(store.iter_digests(org_id)):
                if (org_id == root and digest in old_archives) or (org_id, digest) in skipped_files:
                    continue
                try:
                    source = store.open(org_id, digest)
                except BlobNotFound:  # GC vừa xóa blob mồ côi giữa lúc liệt kê và lúc đọc
                    continue
                with source, archive.open(f"files/{org_id}/{digest}", "w", force_zip64=True) as out:
                    while block := source.read(_COPY_BLOCK):
                        out.write(block)
                        file_bytes += len(block)
                files += 1
                if files % RENEW_EVERY_FILES == 0:
                    renew_lease(engine, claimed)
        manifest = {
            "format": EXPORT_FORMAT, "version": EXPORT_FORMAT_VERSION, "export_id": claimed.export_id,
            "root_org_id": root, "orgs": orgs_view, "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(), "tables": tables, "files": files, "file_bytes": file_bytes,
            "skipped_tables": SKIPPED_TABLES, "skipped_files": SKIPPED_FILES,
            "skipped_columns": {**SKIPPED_COLUMNS, **{
                item.table.name: {column.name: "Vector embedding, tính lại được từ văn bản."
                                  for column in item.table.columns if isinstance(column.type, PgVector)}
                for item in exported_tables() if any(isinstance(c.type, PgVector) for c in item.table.columns)}},
        }
        archive.writestr("manifest.json", json.dumps(manifest, default=_default, ensure_ascii=False, indent=2))
        archive.writestr("README.txt", _readme(root, claimed.export_id))
    return manifest


def finish_export(engine: Engine, claimed: ClaimedExport, *, digest: str, size: int, manifest: dict[str, Any]) -> bool:
    """`ready` + thông báo + audit trong một transaction; False khi đã mất lease (blob mồ côi, GC dọn sau)."""
    summary = {"tables": manifest["tables"], "files": manifest["files"], "orgs": [o["org_id"] for o in manifest["orgs"]]}
    days = org_export_retention_days()
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        done = conn.execute(update(org_exports).where(*_fenced(claimed)).values(
            status="ready", finished_at=text("now()"), lease_until=None, archive_digest=digest, size_bytes=size,
            expires_at=text(f"now() + make_interval(days => {days})"), manifest=summary,
            error_code=None)).rowcount
        if not done:
            return False
        append_audit(conn, org_id=claimed.org_id, actor_id=claimed.requested_by, event="org.exported",
                     resource_type="org", resource_id=claimed.export_id, decision="allow",
                     reason_code=f"rows={sum(manifest['tables'].values())};files={manifest['files']};bytes={size}")
        _notify(conn, claimed, "org.export_ready", days=str(days))
    return True


def run_export(engine: Engine, store: BlobStore, claimed: ClaimedExport) -> str:
    """Một lượt: dựng archive, đưa vào kho, ghi `ready`. Trả "ready" | "lease_lost" | "error"."""
    handle, path = tempfile.mkstemp(prefix="cai-export-", suffix=".zip")
    os.close(handle)
    try:
        manifest = build_archive(engine, store, claimed, path)
        digest = store.put_file(claimed.org_id, path)
        if not finish_export(engine, claimed, digest=digest, size=os.path.getsize(path), manifest=manifest):
            return "lease_lost"
        logger.info("bản xuất %s của %s xong (%s byte)", claimed.export_id, claimed.org_id, os.path.getsize(path))
        return "ready"
    except ExportLeaseLost:
        logger.warning("bản xuất %s đã được worker khác nhận lại", claimed.export_id)
        return "lease_lost"
    except Exception:
        logger.exception("bản xuất %s lỗi ở lần %s", claimed.export_id, claimed.attempts)
        release_after_error(engine, claimed)
        return "error"
    finally:
        os.unlink(path)


def run_next_export(engine: Engine, store: BlobStore) -> str | None:
    claimed = claim_export(engine)
    return None if claimed is None else run_export(engine, store, claimed)


def expire_exports(engine: Engine, store: BlobStore) -> int:
    """Bản `ready` quá hạn → `expired`, xóa archive. Trả số bản đã cho hết hạn."""
    with system_scope("org export: cho bản xuất hết hạn"), engine.begin() as conn:
        due = conn.execute(select(org_exports.c.export_id, org_exports.c.org_id, org_exports.c.archive_digest).where(
            org_exports.c.status == "ready", org_exports.c.expires_at <= text("now()"),
        ).with_for_update(skip_locked=True)).all()
        for row in due:
            conn.execute(update(org_exports).where(org_exports.c.export_id == row.export_id).values(
                status="expired", archive_digest=None))
    for row in due:
        if row.archive_digest:
            store.delete(row.org_id, row.archive_digest)
    return len(due)
