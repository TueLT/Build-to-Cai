"""Dựng database riêng cho kiểm tải A7 (Spec 150): tạo DB nếu chưa có, xóa sạch schema, migrate, seed N org.

Gọi từ `tools/load/run.py` (qua `npm run test:load`), không chạy tay trên DB dev:
`uv run --directory backend python ../tools/load/prepare_db.py --orgs 100`. Migration, checkpoint và seed chạy bằng vai trò
chủ bảng `CAI_ADMIN_DATABASE_URL`; vai trò app của `CAI_DATABASE_URL` (API, worker dưới row-level security như production,
Spec 110) được tạo nếu chưa có. Tên database bắt buộc kết thúc bằng `_load` để lệnh không bao giờ xóa DB local/test khác.

Mỗi org `org-load-001`… chạy Template fixture test `_sample` (backend/tests/fixtures) với bốn người tổng hợp sinh ra ở
`.local/load/people.yaml`: giám đốc, trưởng vận hành (người gửi yêu cầu trong kiểm tải), chuyên viên rà soát, admin.
"""

import argparse
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from alembic import command  # noqa: E402 — phải chèn backend vào sys.path trước
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from persistence.app_role import ensure_app_role  # noqa: E402
from persistence.checkpoint import setup_checkpoint_schema  # noqa: E402
from persistence.db import normalize_url  # noqa: E402
from template import cli  # noqa: E402

TEMPLATE = REPO_ROOT / "backend" / "tests" / "fixtures" / "templates" / "_sample"
LOCAL_DIR = REPO_ROOT / ".local" / "load"


def org_id(index: int) -> str:
    return f"org-load-{index:03d}"


def requester_id(index: int) -> str:
    """Người gửi yêu cầu và xem workspace của org thứ `index` (role ops-manager của `_sample`)."""
    return f"user-load-{index:03d}-manager"


def people_yaml(orgs: int) -> str:
    lines = ["# Người tổng hợp của kiểm tải A7 (Spec 150), sinh bởi tools/load/prepare_db.py. Không chứa người thật.",
             "people:"]
    for index in range(1, orgs + 1):
        org, prefix = org_id(index), f"user-load-{index:03d}"
        for suffix, name, role, reports_to in (
            ("director", "Giám đốc khu vực", "area-director", None),
            ("manager", "Trưởng vận hành kho", "ops-manager", f"{prefix}-director"),
            ("reviewer", "Chuyên viên rà soát", "reviewer", f"{prefix}-manager"),
            ("admin", "Quản trị org", "org-admin", None),
        ):
            lines += [f"  - principal_id: {prefix}-{suffix}", f"    display_name: {name} {index:03d}",
                      f"    org_id: {org}", f"    role_ids: [{role}]",
                      f"    reports_to: {reports_to or 'null'}", "    availability: available"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--orgs", type=int, default=100)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    url = make_url(normalize_url(os.environ.get("CAI_ADMIN_DATABASE_URL") or os.environ["CAI_DATABASE_URL"]))
    name = url.database or ""
    if not name.endswith("_load"):
        print(f"Từ chối: database kiểm tải phải có tên kết thúc bằng _load (đang là {name!r})", file=sys.stderr)
        return 2
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}).first() is None:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    config = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    config.attributes["database_url"] = url.render_as_string(hide_password=False)
    command.upgrade(config, "head")
    admin_url = url.render_as_string(hide_password=False)
    setup_checkpoint_schema(admin_url)
    ensure_app_role(admin_url, normalize_url(os.environ["CAI_DATABASE_URL"]))

    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    people = LOCAL_DIR / "people.yaml"
    people.write_text(people_yaml(args.orgs), encoding="utf-8")
    started = time.monotonic()
    for index in range(1, args.orgs + 1):
        code = cli.main(["seed", str(TEMPLATE), "--org", org_id(index), "--people", str(people)])
        if code:
            return code
    print(f"Database kiểm tải {name} sẵn sàng: {args.orgs} org seed trong {time.monotonic() - started:.0f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
