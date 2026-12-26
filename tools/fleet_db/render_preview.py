"""Render $0 entrypoint for the GSM showcase (Spec 179).

The platform API, worker, Google MCP and Fleet MCP share one container because Render free has no background worker.
Synthetic Fleet data uses a separate database in the same Render Postgres instance. The filesystem holds only
ephemeral generated credentials. This is a preview topology, not production.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Mapping, MutableMapping
from pathlib import Path

import uvicorn
from sqlalchemy.engine import make_url

from scripts.render_preview import (
    GOOGLE_MCP_PORT,
    PreviewConfigurationError,
    configure_environment,
    migrate,
    process_commands as platform_process_commands,
    run_checked,
    run_processes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
# Docker sets PYTHONPATH to /app/backend. Add /app so the two connector
# modules copied under /app/tools can share this interpreter as namespace
# packages on the memory-constrained preview instance.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FLEET_MCP_PORT = 8768
FLEET_CREDENTIALS = "/tmp/cai-data/fleet-db/credentials.env"
PUBLIC_OPERATORS = frozenset({"user-fleet-director", "user-fleet-manager", "user-fleet-workshop"})
DEMO_ACCESS_TOKEN_ENV = "CAI_GSM_DEMO_ACCESS_TOKEN"


def create_api():
    from api.render_preview import create_app

    return create_app(
        allowed_dev_users=PUBLIC_OPERATORS,
        gated_dev_users=frozenset({"user-fleet-admin"}),
        demo_access_token=os.environ.get(DEMO_ACCESS_TOKEN_ENV, "").strip(),
    )


def configure_gsm_environment(environ: MutableMapping[str, str] | None = None) -> None:
    """Configure Fleet cluster and ephemeral-file paths without storing credentials in the repository."""
    target = os.environ if environ is None else environ
    admin = make_url(target["CAI_ADMIN_DATABASE_URL"])
    fleet_admin = admin.set(drivername="postgresql", database="postgres")
    target.setdefault("CAI_FLEET_DB_ADMIN_URL", fleet_admin.render_as_string(hide_password=False))
    target["CAI_SIGNUP_DAILY_LIMIT"] = "0"
    target.setdefault("CAI_FLEET_DB_CREDENTIALS_FILE", FLEET_CREDENTIALS)
    target.setdefault("CAI_FLEET_DB_SQLITE_FILE", "/tmp/cai-data/fleet-db/green_sm_fleet_mock.sqlite")
    target.setdefault("CAI_FLEET_DB_REFERENCE_DIR", "/tmp/cai-data/fleet-db/reference")


def fleet_bootstrap_commands() -> list[list[str]]:
    """Build the synthetic Fleet slice and move its scenario clock to today."""
    return [
        [sys.executable, str(REPO_ROOT / "tools/fleet_db/load_postgres.py"), "prepare",
         "--slice-from", "2026-09-21", "--slice-to", "2026-10-14", "--yes"],
        [sys.executable, str(REPO_ROOT / "tools/fleet_db/shift_dates.py"), "--yes"],
    ]


def gsm_seed_commands() -> list[list[str]]:
    """Create demo people, seed the GSM definition and open its space through existing CLIs."""
    people = REPO_ROOT / "configs/environments/local/people-green-sm.yaml"
    template = REPO_ROOT / "templates/green_sm_fleet"
    spaces = REPO_ROOT / "configs/environments/local/spaces-green-sm.yaml"
    return [
        [sys.executable, "-m", "template.cli", "create-org", "--org", "org-green-sm", "--name",
         "Green SM Showcase", "--people", str(people), "--skip-existing"],
        [sys.executable, "-m", "template.cli", "seed", str(template), "--org", "org-green-sm",
         "--definition-only"],
        [sys.executable, "-m", "scripts.open_spaces", str(spaces), "--skip-existing", "--upgrade"],
    ]


def process_commands(environ: Mapping[str, str] | None = None) -> list[list[str]]:
    platform = platform_process_commands(environ)
    fleet = [sys.executable, "/app/tools/mcp_fleet_db/server.py", "--host", "127.0.0.1", "--port",
             str(FLEET_MCP_PORT)]
    return [platform[0], fleet, *platform[1:]]


def run_free_instance() -> int:
    """Run both MCP apps in threads so the 512 MiB free instance does not duplicate Python runtimes."""
    from tools.mcp_fleet_db import server as fleet_mcp
    from tools.mcp_google import server as google_mcp

    # Người mẫu công khai không được chạy connector bằng tài khoản Google thật.
    # Đăng nhập Google của cAI là một luồng độc lập và vẫn dùng OAuth thật.
    google_mode = "fake"
    google_mcp.check_runtime(fake=google_mode == "fake")
    google = google_mcp.GoogleServer(
        google_mcp.workspace_from_env(google_mode, port=GOOGLE_MCP_PORT),
        port=GOOGLE_MCP_PORT,
        token=os.environ[google_mcp.SHARED_TOKEN_ENV],
        return_url=os.environ.get(google_mcp.RETURN_URL_ENV, "").strip() or google_mcp.DEFAULT_RETURN_URL,
        ledger=google_mcp.ledger_from_env(),
    ).start()
    fleet = fleet_mcp.FleetDbServer(
        port=FLEET_MCP_PORT,
        token=os.environ[fleet_mcp.SHARED_TOKEN_ENV],
        urls=fleet_mcp.urls_from_env(),
        max_bytes=fleet_mcp.max_file_bytes_from_env(),
        call_log=fleet_mcp.call_log_from_env().path,
    ).start()
    worker: subprocess.Popen | None = None
    api: uvicorn.Server | None = None
    stopping = threading.Event()
    try:
        run_checked(gsm_seed_commands())
        worker = subprocess.Popen(platform_process_commands()[1])
        port = int(os.environ.get("PORT", "10000"))
        api = uvicorn.Server(uvicorn.Config(
            create_api,
            factory=True,
            host="0.0.0.0",
            port=port,
            proxy_headers=True,
            forwarded_allow_ips="*",
            timeout_graceful_shutdown=25,
            server_header=False,
        ))

        def watch_worker() -> None:
            assert worker is not None
            code = worker.wait()
            if not stopping.is_set():
                print(f"render-preview: worker exited early with code {code}", file=sys.stderr)
                assert api is not None
                api.should_exit = True

        threading.Thread(target=watch_worker, name="render-worker-watch", daemon=True).start()
        api.run()
        return worker.poll() or 0
    finally:
        stopping.set()
        if worker is not None and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=25)
            except subprocess.TimeoutExpired:
                worker.kill()
        fleet.stop()
        google.stop()


def main() -> int:
    try:
        configure_environment()
        configure_gsm_environment()
        migrate()
        run_checked(fleet_bootstrap_commands())
        return run_free_instance()
    except PreviewConfigurationError as error:
        print(f"render-preview: {error}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        print(f"render-preview: bootstrap failed (exit {error.returncode})", file=sys.stderr)
        return error.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())
