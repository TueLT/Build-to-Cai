"""Tạo principal demo trong database cho org của `configs/policies/<org>.json`.

Chạy: `npm run seed:demo` (cần CAI_DATABASE_URL và CAI_ORG_ID trong .env).
Script idempotent: chạy lại không tạo trùng. Grant nằm trong file policy, không nằm ở đây.
Tài khoản/grant demo giữ trong configs, không hardcode vào runtime (T04).
"""

import json
import os
import sys
from pathlib import Path

# Console Windows mặc định cp1252, không in được tiếng Việt.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from persistence.db import create_engine_from_env  # noqa: E402
from persistence.identity import PgIdentityStore  # noqa: E402



def main() -> int:
    org_id = os.environ.get("CAI_ORG_ID")
    if not org_id:
        print("Chưa đặt CAI_ORG_ID", file=sys.stderr)
        return 1
    config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
    policy_file = Path(os.environ.get("CAI_POLICY_DIR", config_dir / "policies")) / f"{org_id}.json"
    if not policy_file.is_file():
        print(f"Không có policy cho org {org_id}: {policy_file}", file=sys.stderr)
        return 1

    engine = create_engine_from_env()
    identities = PgIdentityStore(engine)
    users = json.loads((config_dir / "demo-users.json").read_text(encoding="utf-8"))["users"]
    for user in users:
        principal_id, display_name = user["principal_id"], user["display_name"]
        identities.ensure_principal(
            org_id=org_id, principal_id=principal_id, kind="user", display_name=display_name
        )
        print(f"user   {principal_id}")
    for path in sorted((config_dir / "agents").glob("*.json")):
        config = json.loads(path.read_text(encoding="utf-8"))
        identities.ensure_principal(
            org_id=org_id,
            principal_id=config["agent_id"],
            kind="agent",
            display_name=config["display_name"],
        )
        print(f"agent  {config['agent_id']}")
    engine.dispose()
    print(f"\nĐã seed org {org_id}. Gọi API với header 'X-Dev-User: user-van-hanh'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
