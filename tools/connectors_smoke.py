"""Smoke sống theo connector (Spec 130 §10, check D5): `npm run connectors:smoke -- --connector <id> [--report file]`.

Kế hoạch lấy từ `smoke.py` của từng server connector (`PLANS`); thiếu biến `CAI_SMOKE_*` thì báo `skipped`, exit 0.
"""

import importlib.util
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from connector_kit.smoke import SmokePlan, main  # noqa: E402

SERVERS = ("mcp_google", "mcp_google_marketing", "mcp_meta", "mcp_tiktok")


def plans() -> dict[str, SmokePlan]:
    found: dict[str, SmokePlan] = {}
    for server in SERVERS:
        spec = importlib.util.spec_from_file_location(f"{server}_smoke", TOOLS / server / "smoke.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found.update(module.PLANS)
    return found


if __name__ == "__main__":
    main(plans())
