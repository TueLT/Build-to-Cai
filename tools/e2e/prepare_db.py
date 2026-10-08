"""Dựng database riêng cho E2E (Spec 011 §5): tạo DB nếu chưa có, xóa sạch schema, migrate, seed Template fixture test.

Gọi từ `tools/e2e/start-backend.mjs` (qua `npm run test:e2e`), không chạy tay trên DB dev:
`uv run --directory backend python ../tools/e2e/prepare_db.py`. URL lấy từ `CAI_DATABASE_URL`; tên
database bắt buộc kết thúc bằng `_e2e` để lệnh không bao giờ xóa DB local/test khác.
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from alembic import command  # noqa: E402 — phải chèn backend vào sys.path trước
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from persistence.db import normalize_url  # noqa: E402
from template import cli  # noqa: E402

# Template fixture test và người tổng hợp của chúng (backend/tests/fixtures; `templates/` chỉ chứa Template thật).
FIXTURES = REPO_ROOT / "backend" / "tests" / "fixtures"
PEOPLE_FILE = FIXTURES / "people" / "people.yaml"
# `_sample_debate` (Spec 019): Template test riêng cho tranh luận có điều phối; không đổi hai mẫu kia.
SAMPLES = (("_sample", "org-sample"), ("_sample_b", "org-sample-b"), ("_sample_debate", "org-sample-debate"))


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    url =make_url(normalize_url(os.environ["CAI_DATABASE_URL"]))
    name = url.database or ""
    if not name.endswith("_e2e"):
        print(f"Từ chối: database E2E phải có tên kết thúc bằng _e2e (đang là {name!r})", file=sys.stderr)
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

    for template_id, org_id in SAMPLES:
        code = cli.main(["seed", str(FIXTURES / "templates" / template_id), "--org", org_id,
                         "--people", str(PEOPLE_FILE)])
        if code:
            return code
    print(f"Database E2E {name} sẵn sàng (migrate head, seed {', '.join(t for t, _ in SAMPLES)}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
