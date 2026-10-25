"""Phiên Google cho E2E (Spec 112 §4, north-star ST-5), không qua Google: chèn một dòng `user_sessions` cho người của org
gốc rồi in token cookie `cai_session` ra stdout.

Chỉ dùng trên DB E2E (tên kết thúc bằng `_e2e`) và khóa phiên ngẫu nhiên của lần chạy mà `tools/e2e/start-backend.mjs`
ghi ở `<thư mục trạng thái>/session-secret` (`CAI_E2E_STATE_DIR`, mặc định `.local/e2e`). Gọi từ test Playwright:
`uv run --directory backend python ../tools/e2e/seed_session.py <org_id> <principal_id> <user_agent> [ip_hint]`.
"""

import os
import secrets
import sys
import uuid
from datetime import timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from sqlalchemy import insert  # noqa: E402 — phải chèn backend vào sys.path trước
from sqlalchemy.engine import make_url  # noqa: E402

from persistence.db import app_engine, normalize_url  # noqa: E402
from persistence.schema import user_sessions  # noqa: E402
from persistence.tenancy import tenant_scope  # noqa: E402
from runtime_config import SESSION_TTL_SECONDS  # noqa: E402
from task_services.auth import session_token_hash  # noqa: E402
from task_services.platform import utcnow  # noqa: E402

DEFAULT_DATABASE_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_e2e"
STATE_DIR = Path(os.environ["CAI_E2E_STATE_DIR"]) if os.environ.get("CAI_E2E_STATE_DIR") else REPO_ROOT / ".local" / "e2e"
SECRET_FILE = STATE_DIR / "session-secret"


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(__doc__, file=sys.stderr)
        return 2
    org_id, principal_id, user_agent, *rest = argv
    url = make_url(normalize_url(os.environ.get("CAI_E2E_DATABASE_URL") or DEFAULT_DATABASE_URL))
    if not (url.database or "").endswith("_e2e"):
        print(f"Từ chối: database E2E phải có tên kết thúc bằng _e2e (đang là {url.database!r})", file=sys.stderr)
        return 2
    secret = SECRET_FILE.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(32)
    now = utcnow()
    engine = app_engine(url.render_as_string(hide_password=False))
    with tenant_scope(org_id), engine.begin() as conn:
        conn.execute(insert(user_sessions).values(
            session_id=f"ses_{uuid.uuid4().hex}", token_hash=session_token_hash(secret, token), org_id=org_id,
            principal_id=principal_id, auth_method="google", expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
            last_seen_at=now, user_agent=user_agent[:256], ip_hint=rest[0] if rest else None))
    engine.dispose()
    print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
