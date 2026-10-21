"""Chuyển byte file cũ từ PostgreSQL sang kho blob (Spec 064): `npm run storage:migrate-blobs`.

Dòng `run_files` / `conversation_files` còn `content` (ghi trước migration 0059): ghi blob (org, digest) vào kho theo
`CAI_DATA_DIR`, kiểm digest của nội dung khớp cột digest của dòng (`run_files.digest`, `conversation_files.sha256`), rồi
đặt `content = NULL`. Mỗi dòng một transaction, chỉ cập nhật khi `content` vẫn còn (chạy song song/lặp lại an toàn).
Idempotent: dòng đã chuyển (`content` NULL) bỏ qua; blob đã có thì không ghi lại. Digest lệch (dữ liệu hỏng) → giữ nguyên
dòng, báo ở cuối.

Không xóa dữ liệu nào ngoài cột `content` đã có bản trong kho. PostgreSQL không trả dung lượng cho hệ điều hành sau khi
NULL cột; thêm `--vacuum` để chạy `VACUUM (FULL, ANALYZE)` hai bảng (khóa bảng trong lúc chạy — dừng API/worker trước).

Chạy (từ root):
    npm run storage:migrate-blobs -- --dry-run     # chỉ đếm
    npm run storage:migrate-blobs
    npm run storage:migrate-blobs -- --vacuum
"""

import argparse
import sys

from sqlalchemy import Engine, select, text, update

from persistence.blobs import BlobStore, default_blob_store, digest_of
from persistence.db import create_admin_engine_from_env
from persistence.schema import conversation_files, run_files
from persistence.tenancy import system_entry

BATCH = 100
# (bảng, cột digest)
TABLES = ((run_files, "digest"), (conversation_files, "sha256"))


def pending(engine: Engine) -> dict[str, tuple[int, int]]:
    """Bảng → (số dòng còn `content`, tổng byte)."""
    out = {}
    with engine.connect() as conn:
        for table, _ in TABLES:
            row = conn.execute(select(text("count(*)"), text("coalesce(sum(octet_length(content)), 0)"))
                               .select_from(table).where(table.c.content.is_not(None))).one()
            out[table.name] = (int(row[0]), int(row[1]))
    return out


def migrate(engine: Engine, store: BlobStore, *, batch: int = BATCH) -> dict[str, dict[str, int]]:
    """Chuyển mọi dòng còn `content`; trả thống kê theo bảng (`moved`, `bytes`, `mismatched`)."""
    stats: dict[str, dict[str, int]] = {}
    for table, digest_column in TABLES:
        key = table.c.file_id
        counts = {"moved": 0, "bytes": 0, "mismatched": 0}
        skipped: set[str] = set()
        while True:
            conditions = [table.c.content.is_not(None)]
            if skipped:
                conditions.append(key.not_in(sorted(skipped)))
            with engine.connect() as conn:
                ids = list(conn.execute(select(key).where(*conditions).order_by(key).limit(batch)).scalars())
            if not ids:
                break
            for file_id in ids:
                with engine.begin() as conn:
                    row = conn.execute(select(table.c.org_id, table.c[digest_column].label("digest"), table.c.content)
                                       .where(key == file_id).with_for_update()).one_or_none()
                    if row is None or row.content is None:
                        continue
                    content = bytes(row.content)
                    if digest_of(content) != row.digest:
                        counts["mismatched"] += 1
                        skipped.add(file_id)
                        continue
                    store.put(row.org_id, content)
                    conn.execute(update(table).where(key == file_id, table.c.content.is_not(None)).values(content=None))
                    counts["moved"] += 1
                    counts["bytes"] += len(content)
        stats[table.name] = counts
    return stats


def vacuum(engine: Engine) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for table, _ in TABLES:
            conn.execute(text(f'VACUUM (FULL, ANALYZE) "{table.name}"'))


@system_entry("cli: chuyển blob sang kho mới cho mọi org")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chuyển byte file cũ từ PostgreSQL sang kho blob (Spec 064).")
    parser.add_argument("--dry-run", action="store_true", help="chỉ đếm dòng/byte còn trong PostgreSQL")
    parser.add_argument("--vacuum", action="store_true", help="sau khi chuyển, VACUUM FULL hai bảng để trả dung lượng")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # console Windows (cp1252) không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    engine = create_admin_engine_from_env()
    store = default_blob_store()
    for name, (rows, size) in pending(engine).items():
        print(f"  {name}: {rows} dòng còn byte trong PostgreSQL ({size} byte)")
    if args.dry_run:
        print("Dry run — bỏ --dry-run để chuyển.")
        return 0
    print(f"Kho blob: {store.root}")
    mismatched = 0
    for name, counts in migrate(engine, store).items():
        mismatched += counts["mismatched"]
        print(f"  {name}: đã chuyển {counts['moved']} dòng ({counts['bytes']} byte), digest lệch {counts['mismatched']}")
    if args.vacuum:
        print("VACUUM FULL…")
        vacuum(engine)
    print("Xong." if not mismatched else "Xong, còn dòng digest lệch (giữ nguyên trong PostgreSQL).")
    return 0 if not mismatched else 1


if __name__ == "__main__":
    raise SystemExit(main())
