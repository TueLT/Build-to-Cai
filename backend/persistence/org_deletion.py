"""Xóa tổ chức: lịch xóa có ân hạn và job xóa vĩnh viễn cả tenant, org gốc và mọi space (Spec 113 §3).

- Lên lịch (`schedule_deletion`) ghi một dòng `org_deletions` `scheduled` ở org gốc, hạn = lúc đó +
  `CAI_ORG_DELETION_GRACE_DAYS` ngày; mỗi org gốc một lịch `scheduled`/`purging` (unique một phần) → `DeletionScheduled`.
  Hủy (`cancel_deletion`) khóa dòng rồi chuyển `cancelled`; dòng đã `purging` → `DeletionInProgress`. Lên lịch và hủy báo
  mọi thành viên (người) của tenant (`notify_members`).
- Job (`claim_deletion` + `run_purge`, thread riêng của worker): nhận lịch tới hạn bằng `FOR UPDATE SKIP LOCKED`, lease 30
  phút, `attempts` là fence như bản xuất. Các bước, bước nào cũng chạy lại được (lọc theo org) nên job chết giữa chừng thì
  lần sau làm lại từ đầu:
  1. Chốt danh sách org của tenant (gộp với danh sách lúc lên lịch: space tạo trong ân hạn cũng bị xóa), xóa mọi phiên
     đăng nhập và khóa mọi người (`principals.status = disabled`) để không ai làm việc tiếp.
  2. Thu hồi token connector: `forget_org` cho từng org (Spec 130). Server lỗi không chặn các bước sau; leader thử lại theo
     `retry_connector_forgets` (lùi dần, tối đa `CONNECTOR_RETRY_LIMIT` lần).
  3. Xóa checkpoint LangGraph của mọi run (`thread_id` = `run_id`).
  4. Xóa dòng: mọi bảng có cột org (trừ `KEPT_TABLES` và `orgs`), theo thứ tự khóa ngoại đảo ngược, mỗi bảng một
     transaction dưới `tenant_scope(org gốc)` và `cai.purge_org` (trigger append-only cho xóa dòng của org đang `purging`,
     migration 0093). Kiểm lại không còn dòng nào (lượt chạy dở của worker có thể vừa ghi thêm) → còn thì lỗi, thử lại sau.
  5. Xóa mọi blob của từng org (`iter_digests` → `delete`), kể cả bản xuất.
  6. Xóa dòng `orgs`: space trước, org gốc sau.
  7. `purged`: số dòng/blob/checkpoint đã xóa, `requested_by`/`cancelled_by` = NULL (bản ghi không còn id người). Log
     `org.purged`; không ghi audit vào org vừa xóa.
"""

import logging
import uuid
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, Engine, Table, delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError

from harness.runtime.messages import normalize_locale, platform_message
from persistence.audit import append_audit
from persistence.blobs import BlobStore
from persistence.notifications import next_notification_sequence
from persistence.org_export import org_column_of, tenant_orgs
from persistence.outbox import append_event
from persistence.schema import metadata, notifications, org_deletions, orgs, principals, runs, user_sessions
from persistence.tenancy import system_scope, tenant_scope
from persistence.user_preferences import user_locale

logger = logging.getLogger("cai.org_deletion")

LEASE = timedelta(minutes=30)
# Lượt lỗi chờ ngần này rồi mới nhận lại (lượt chạy dở của tenant có thể còn ghi vài giây).
RETRY_DELAY = timedelta(minutes=5)
MAX_ATTEMPTS = 5
PURGE_FAILED = "purge_failed"
CONNECTOR_RETRY_LIMIT = 10
CONNECTOR_RETRY_BASE = timedelta(hours=1)
CONNECTOR_RETRY_CAP = timedelta(hours=24)
CHECKPOINT_TABLES = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
_CHECKPOINT_BATCH = 500

# Bảng có cột org không bị xóa khi xóa tổ chức, kèm lý do (Spec 113 §3.5). Mọi bảng có cột org khác đều bị xóa; test kiểm
# không còn dòng nào của tenant ở mọi bảng của database ngoài các bảng này.
KEPT_TABLES: dict[str, str] = {
    "org_deletions": "Chính bản ghi xóa (§3.4): id org, ngày, số lượng; không có id người.",
    "model_usage_hourly": "Sổ chi phí model theo giờ của nền tảng (org, giờ, model, token, chi phí; không có dữ liệu cá"
                          " nhân) để đối soát chi phí khóa nền tảng.",
}


class DeletionScheduled(Exception):
    """Org gốc đã có lịch xóa `scheduled`/`purging`."""


class NoDeletionScheduled(Exception):
    """Không có lịch xóa nào để hủy."""


class DeletionInProgress(Exception):
    """Job đã bắt đầu xóa (`purging`): không hủy được nữa."""


class DeletionLeaseLost(Exception):
    """Worker khác đã nhận lại lịch xóa này (lease hết hạn); lượt hiện tại dừng."""


class PurgeIncomplete(Exception):
    """Sau khi xóa vẫn còn dòng của tenant (lượt chạy dở vừa ghi thêm): thử lại ở lượt sau."""


@dataclass(frozen=True)
class ClaimedDeletion:
    deletion_id: str
    org_id: str
    attempts: int


@dataclass(frozen=True)
class ConnectorForget:
    """Kết quả thu hồi token ở một server connector cho một org (`integrations.mcp_account.ForgetResult`)."""

    org_id: str
    origin: str
    connector_ids: tuple[str, ...]
    removed: int = 0
    revoked: int = 0
    error_code: str | None = None


Forget = Callable[[str], list[ConnectorForget]]


def default_forget(org_id: str) -> list[ConnectorForget]:
    """`forget_org` của Spec 130 trên danh mục connector hiện hành; không raise (server lỗi → `error_code`)."""
    from integrations.mcp_account import forget_org
    from integrations.mcp_directory import load_directory

    return [ConnectorForget(org_id=org_id, origin=item.origin, connector_ids=item.connector_ids, removed=item.removed,
                            revoked=item.revoked, error_code=item.error_code)
            for item in forget_org(org_id, load_directory())]


def purged_tables() -> list[tuple[Table, str]]:
    """Bảng bị xóa dòng, theo thứ tự xóa (bảng tham chiếu trước bảng được tham chiếu), kèm cột org."""
    out = []
    for table in reversed(metadata.sorted_tables):
        column = org_column_of(table)
        if column is None or table.name in KEPT_TABLES or table is orgs:
            continue
        out.append((table, column))
    return out


# --- Lịch xóa (gọi từ API, phạm vi tenant của request) ---


def active_deletion(conn: Connection, root: str, *, lock: bool = False):
    query = select(org_deletions).where(org_deletions.c.org_id == root,
                                        org_deletions.c.status.in_(("scheduled", "purging")))
    if lock:
        query = query.with_for_update()
    return conn.execute(query).mappings().first()


def deletion_view(row) -> dict[str, Any]:
    """`status` là `scheduled` cả khi job đang xóa (`purging`): tổ chức đang biến mất, không hủy được nữa."""
    if row is None:
        return {"status": "none", "scheduled_for": None, "requested_by": None, "requested_at": None}
    return {"status": "scheduled", "scheduled_for": row["scheduled_for"], "requested_by": row["requested_by"],
            "requested_at": row["created_at"]}


def schedule_deletion(conn: Connection, *, root: str, requested_by: str, grace_days: int) -> dict[str, Any]:
    deletion_id = f"del_{uuid.uuid4().hex}"
    tenant = [row["org_id"] for row in tenant_orgs(conn, root)]
    try:
        with conn.begin_nested():
            row = conn.execute(insert(org_deletions).values(
                deletion_id=deletion_id, org_id=root, org_ids=tenant, status="scheduled", requested_by=requested_by,
                scheduled_for=text(f"now() + make_interval(days => {int(grace_days)})"),
            ).returning(*org_deletions.c)).mappings().one()
    except IntegrityError as error:
        if "uq_org_deletions_org_id_active" in str(error.orig):
            raise DeletionScheduled(root) from None
        raise
    return dict(row)


def cancel_deletion(conn: Connection, *, root: str, cancelled_by: str) -> dict[str, Any]:
    row = active_deletion(conn, root, lock=True)
    if row is None:
        raise NoDeletionScheduled(root)
    if row["status"] == "purging":
        raise DeletionInProgress(root)
    return dict(conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
        status="cancelled", cancelled_by=cancelled_by, cancelled_at=text("now()"),
    ).returning(*org_deletions.c)).mappings().one())


def tenant_members(conn: Connection, tenant: Iterable[str]) -> list[tuple[str, str]]:
    """(org, principal) của mọi người đang hoạt động trong các org của tenant."""
    rows = conn.execute(select(principals.c.org_id, principals.c.principal_id).where(
        principals.c.org_id.in_(list(tenant)), principals.c.kind == "user", principals.c.status == "active",
    ).order_by(principals.c.org_id, principals.c.principal_id)).all()
    return [(row.org_id, row.principal_id) for row in rows]


def notify_members(conn: Connection, *, root: str, tenant: Iterable[str], kind: str, ref: str,
                   summary: Callable[[str], str]) -> int:
    """Một thông báo cho mỗi người của tenant, ở org của người đó; `target_ref` = org gốc. `summary(locale)` viết chữ theo
    ngôn ngữ tài khoản của người nhận ở org đó (Spec 140 §8e; chưa chọn = tiếng Việt)."""
    sent = 0
    for org_id, recipient in tenant_members(conn, tenant):
        notification_id = f"ntf:{kind}:{ref}:{org_id}:{recipient}"
        sequence = next_notification_sequence(conn, org_id, recipient)
        conn.execute(insert(notifications).values(
            notification_id=notification_id, org_id=org_id, recipient_id=recipient, sequence=sequence, kind=kind,
            target_ref=root, summary=summary(normalize_locale(user_locale(conn, org_id, recipient)))))
        append_event(conn, org_id=org_id, aggregate_type="notification", aggregate_id=notification_id,
                     event_type="notification.created", payload={"notification_id": notification_id,
                                                                 "sequence": sequence},
                     audience={"user_ids": [recipient]}, correlation_id=ref)
        sent += 1
    return sent


def scheduled_message(scheduled_for: datetime, locale: str = "vi") -> str:
    # Tiếng Anh ghi năm-tháng-ngày: 07/11 đọc theo kiểu Mỹ thành 11 tháng 7.
    when = f"{scheduled_for:%Y-%m-%d %H:%M}" if locale == "en" else f"{scheduled_for:%d/%m/%Y %H:%M}"
    return platform_message("org.deletion_scheduled", locale=locale, date=f"{when} UTC")


def cancelled_message(locale: str = "vi") -> str:
    return platform_message("org.deletion_cancelled", locale=locale)


# --- Job của worker ---


_CLAIM = text("""
    UPDATE org_deletions SET status = 'purging', attempts = attempts + 1, started_at = coalesce(started_at, now()),
        lease_until = now() + make_interval(secs => :lease), error_code = NULL
    WHERE deletion_id = (
        SELECT deletion_id FROM org_deletions
        WHERE (status = 'scheduled' AND scheduled_for <= now())
           OR (status = 'purging' AND lease_until < now() AND attempts < :max_attempts)
        ORDER BY scheduled_for FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING deletion_id, org_id, attempts
""")


def claim_deletion(engine: Engine) -> ClaimedDeletion | None:
    """Nhận một lịch xóa tới hạn (hoặc của worker đã chết). Hết `MAX_ATTEMPTS` lượt thì không nhận nữa (`purge_failed`,
    chờ người vận hành: `python -m task_services.org_deletion_admin retry`)."""
    with system_scope("org deletion: nhận lịch xóa tổ chức tới hạn"), engine.begin() as conn:
        row = conn.execute(_CLAIM, {"lease": LEASE.total_seconds(), "max_attempts": MAX_ATTEMPTS}).mappings().first()
    return None if row is None else ClaimedDeletion(row["deletion_id"], row["org_id"], row["attempts"])


def _fenced(claimed: ClaimedDeletion):
    return (org_deletions.c.deletion_id == claimed.deletion_id, org_deletions.c.status == "purging",
            org_deletions.c.attempts == claimed.attempts)


def renew_lease(engine: Engine, claimed: ClaimedDeletion) -> None:
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        renewed = conn.execute(update(org_deletions).where(*_fenced(claimed)).values(
            lease_until=text(f"now() + make_interval(secs => {int(LEASE.total_seconds())})"))).rowcount
    if not renewed:
        raise DeletionLeaseLost(claimed.deletion_id)


def _release_after_error(engine: Engine, claimed: ClaimedDeletion, error: Exception) -> None:
    final = claimed.attempts >= MAX_ATTEMPTS
    code = PURGE_FAILED if final else type(error).__name__
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        conn.execute(update(org_deletions).where(*_fenced(claimed)).values(
            lease_until=text(f"now() + make_interval(secs => {int(RETRY_DELAY.total_seconds())})"), error_code=code))
    if final:
        logger.error("xóa tổ chức %s (%s) thất bại sau %s lượt; cần người vận hành xem log rồi chạy lại",
                     claimed.org_id, claimed.deletion_id, MAX_ATTEMPTS)


def _purge_scope(conn: Connection, tenant: list[str]) -> None:
    conn.execute(text("SELECT set_config('cai.purge_org', :orgs, true)"), {"orgs": ",".join(tenant)})


def _lock_tenant(engine: Engine, claimed: ClaimedDeletion) -> list[str]:
    """Bước 1: chốt danh sách org (org gốc trước), đăng xuất mọi người và khóa tài khoản của họ trong tenant."""
    root = claimed.org_id
    with tenant_scope(root), engine.begin() as conn:
        stored = conn.execute(select(org_deletions.c.org_ids).where(*_fenced(claimed)).with_for_update()).scalar()
        if stored is None:
            raise DeletionLeaseLost(claimed.deletion_id)
        current = [row["org_id"] for row in tenant_orgs(conn, root)]
        tenant = [root] + sorted((set(stored) | set(current)) - {root})
        conn.execute(update(org_deletions).where(*_fenced(claimed)).values(org_ids=tenant))
        conn.execute(delete(user_sessions).where(user_sessions.c.org_id.in_(tenant)))
        conn.execute(update(principals).where(principals.c.org_id.in_(tenant), principals.c.kind == "user")
                     .values(status="disabled"))
    return tenant


def _forget_connectors(engine: Engine, claimed: ClaimedDeletion, tenant: list[str], forget: Forget) -> list[dict]:
    """Bước 2: thu hồi token connector của từng org; lỗi được ghi lại để leader thử lại, không chặn các bước sau."""
    results: list[dict] = []
    for org_id in tenant:
        try:
            results += [asdict(item) for item in forget(org_id)]
        except Exception:  # danh mục hỏng/không đọc được: ghi lỗi, thử lại sau
            logger.exception("thu hồi token connector của %s lỗi", org_id)
            results.append(asdict(ConnectorForget(org_id=org_id, origin="*", connector_ids=(),
                                                  error_code="directory_error")))
    pending = any(item["error_code"] for item in results)
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        done = conn.execute(update(org_deletions).where(*_fenced(claimed)).values(
            connectors=results, connectors_pending=pending, connectors_attempts=0,
            connectors_next_at=text(f"now() + make_interval(secs => {int(CONNECTOR_RETRY_BASE.total_seconds())})")
            if pending else None)).rowcount
    if not done:
        raise DeletionLeaseLost(claimed.deletion_id)
    return results


def _checkpoint_tables(conn: Connection) -> list[str]:
    return [name for name in CHECKPOINT_TABLES
            if conn.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": name}).scalar()]


def _delete_checkpoints(engine: Engine, claimed: ClaimedDeletion, tenant: list[str]) -> int:
    """Bước 3: checkpoint LangGraph (bảng của PostgresSaver, không có cột org) của mọi run trong tenant."""
    with tenant_scope(claimed.org_id), engine.connect() as conn:
        run_ids = list(conn.execute(select(runs.c.run_id).where(runs.c.org_id.in_(tenant))).scalars())
        tables = _checkpoint_tables(conn)
    removed = 0
    for start in range(0, len(run_ids), _CHECKPOINT_BATCH):
        batch = run_ids[start:start + _CHECKPOINT_BATCH]
        with tenant_scope(claimed.org_id), engine.begin() as conn:
            for name in tables:
                result = conn.execute(text(f"DELETE FROM {name} WHERE thread_id = ANY(:ids)"), {"ids": batch})
                if name == "checkpoints":
                    removed += result.rowcount
        renew_lease(engine, claimed)
    return removed


def _delete_rows(engine: Engine, claimed: ClaimedDeletion, tenant: list[str]) -> dict[str, int]:
    """Bước 4: mọi bảng có cột org, mỗi bảng một transaction. Pin Template của org được gỡ trước để xóa được
    `template_defs` (org tham chiếu định nghĩa của chính tenant)."""
    root = claimed.org_id
    with tenant_scope(root), engine.begin() as conn:
        conn.execute(update(orgs).where(orgs.c.org_id.in_(tenant), orgs.c.template_id.is_not(None)).values(
            template_owner_org_id=None, template_id=None, template_version=None))
    counts: dict[str, int] = {}
    for table, column in purged_tables():
        with tenant_scope(root), engine.begin() as conn:
            _purge_scope(conn, tenant)
            counts[table.name] = conn.execute(delete(table).where(table.c[column].in_(tenant))).rowcount
        renew_lease(engine, claimed)
    return counts


def remaining_rows(conn: Connection, tenant: list[str]) -> dict[str, int]:
    """Số dòng còn lại của tenant ở mọi bảng bị xóa (trừ `orgs`); rỗng = sạch."""
    left = {}
    for table, column in purged_tables():
        count = conn.execute(select(func.count()).select_from(table).where(table.c[column].in_(tenant))).scalar()
        if count:
            left[table.name] = count
    return left


def _delete_blobs(store: BlobStore, tenant: list[str]) -> int:
    """Bước 5: mọi file của từng org trong kho blob, kể cả archive của bản xuất."""
    removed = 0
    for org_id in tenant:
        for digest in list(store.iter_digests(org_id)):
            if store.delete(org_id, digest):
                removed += 1
    return removed


def _delete_orgs(engine: Engine, claimed: ClaimedDeletion, tenant: list[str]) -> int:
    """Bước 6: dòng `orgs` của space rồi của org gốc (space tham chiếu org gốc qua `parent_org_id`)."""
    root = claimed.org_id
    with tenant_scope(root), engine.begin() as conn:
        spaces = conn.execute(delete(orgs).where(orgs.c.org_id.in_([o for o in tenant if o != root]))).rowcount
        return spaces + conn.execute(delete(orgs).where(orgs.c.org_id == root)).rowcount


def _finish(engine: Engine, claimed: ClaimedDeletion, summary: dict[str, Any]) -> bool:
    with tenant_scope(claimed.org_id), engine.begin() as conn:
        if not conn.execute(update(org_deletions).where(*_fenced(claimed)).values(
                status="purged", purged_at=text("now()"), lease_until=None, error_code=None, summary=summary,
                requested_by=None, cancelled_by=None)).rowcount:
            return False
        # Lịch đã hủy trước đó của cùng tổ chức cũng không giữ id người (§3.4).
        conn.execute(update(org_deletions).where(org_deletions.c.org_id == claimed.org_id).values(
            requested_by=None, cancelled_by=None))
        return True


def run_purge(engine: Engine, store: BlobStore, claimed: ClaimedDeletion, *, forget: Forget = default_forget) -> str:
    """Một lượt xóa cả tenant. Trả "purged" | "lease_lost" | "error"."""
    try:
        tenant = _lock_tenant(engine, claimed)
        connectors = _forget_connectors(engine, claimed, tenant, forget)
        checkpoints = _delete_checkpoints(engine, claimed, tenant)
        rows = _delete_rows(engine, claimed, tenant)
        with tenant_scope(claimed.org_id), engine.connect() as conn:
            left = remaining_rows(conn, tenant)
        if left:
            raise PurgeIncomplete(", ".join(f"{name}={count}" for name, count in sorted(left.items())))
        blobs = _delete_blobs(store, tenant)
        org_rows = _delete_orgs(engine, claimed, tenant)
        summary = {"orgs": tenant, "org_rows": org_rows, "rows": {k: v for k, v in rows.items() if v},
                   "row_total": sum(rows.values()), "blobs": blobs, "checkpoints": checkpoints,
                   "connector_errors": sum(1 for item in connectors if item["error_code"])}
        if not _finish(engine, claimed, summary):
            return "lease_lost"
        logger.info("org.purged %s (%s): %s dòng, %s blob, %s checkpoint, %s org", claimed.org_id,
                    claimed.deletion_id, summary["row_total"], blobs, checkpoints, org_rows)
        return "purged"
    except DeletionLeaseLost:
        logger.warning("lịch xóa %s đã được worker khác nhận lại", claimed.deletion_id)
        return "lease_lost"
    except Exception as error:
        logger.exception("xóa tổ chức %s lỗi ở lượt %s", claimed.org_id, claimed.attempts)
        _release_after_error(engine, claimed, error)
        return "error"


def run_next_purge(engine: Engine, store: BlobStore, *, forget: Forget = default_forget) -> str | None:
    claimed = claim_deletion(engine)
    return None if claimed is None else run_purge(engine, store, claimed, forget=forget)


def retry_connector_forgets(engine: Engine, *, forget: Forget = default_forget, limit: int = 5) -> int:
    """Leader: thử lại thu hồi token ở các server đã lỗi (chỉ org có lỗi), lùi dần 1 giờ → tối đa 24 giờ. Hết
    `CONNECTOR_RETRY_LIMIT` lần thì thôi và log lỗi cho người vận hành. Trả số lịch đã thử lại."""
    with system_scope("org deletion: thử lại thu hồi token connector của tổ chức đã xóa"), engine.connect() as conn:
        due = conn.execute(select(org_deletions.c.deletion_id, org_deletions.c.org_id, org_deletions.c.connectors,
                                  org_deletions.c.connectors_attempts).where(
            org_deletions.c.connectors_pending, org_deletions.c.status == "purged",
            org_deletions.c.connectors_next_at <= text("now()")).order_by(org_deletions.c.connectors_next_at)
            .limit(limit)).mappings().all()
    for row in due:
        previous = list(row["connectors"] or [])
        failed = sorted({item["org_id"] for item in previous if item.get("error_code")})
        results = [item for item in previous if item["org_id"] not in failed]
        for org_id in failed:
            try:
                results += [asdict(item) for item in forget(org_id)]
            except Exception:
                logger.exception("thử lại thu hồi token connector của %s lỗi", org_id)
                results.append(asdict(ConnectorForget(org_id=org_id, origin="*", connector_ids=(),
                                                      error_code="directory_error")))
        attempts = row["connectors_attempts"] + 1
        pending = any(item["error_code"] for item in results)
        if pending and attempts >= CONNECTOR_RETRY_LIMIT:
            logger.error("thu hồi token connector của tổ chức đã xóa %s vẫn lỗi sau %s lần: %s", row["org_id"],
                         attempts, [(i["org_id"], i["origin"], i["error_code"]) for i in results if i["error_code"]])
            pending = False
        delay = min(CONNECTOR_RETRY_BASE * (2 ** attempts), CONNECTOR_RETRY_CAP)
        with tenant_scope(row["org_id"]), engine.begin() as conn:
            conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
                connectors=results, connectors_pending=pending, connectors_attempts=attempts,
                connectors_next_at=text(f"now() + make_interval(secs => {int(delay.total_seconds())})")
                if pending else None))
    return len(due)


def record_audit(conn: Connection, *, root: str, actor: str, event: str, deletion_id: str, digest: str | None,
                 reason: str) -> None:
    append_audit(conn, org_id=root, actor_id=actor, event=event, resource_type="org", resource_id=deletion_id,
                 decision="allow", payload_digest=digest, reason_code=reason)
