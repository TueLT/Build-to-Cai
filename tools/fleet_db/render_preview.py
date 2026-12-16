"""Render $0 entrypoint for the GSM showcase (Spec 179).

The platform API, worker, Google MCP and Fleet MCP share one container because Render free has no background worker.
Synthetic Fleet data uses a separate database in the same Render Postgres instance. The filesystem holds only
ephemeral generated credentials. This is a preview topology, not production.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Mapping, MutableMapping
from pathlib import Path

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
FLEET_MCP_PORT = 8768
FLEET_CREDENTIALS = "/tmp/cai-data/fleet-db/credentials.env"


def configure_gsm_environment(environ: MutableMapping[str, str] | None = None) -> None:
    """Configure Fleet cluster and ephemeral-file paths without storing credentials in the repository."""
    target = os.environ if environ is None else environ
    admin = make_url(target["CAI_ADMIN_DATABASE_URL"])
    fleet_admin = admin.set(drivername="postgresql", database="postgres")
    target.setdefault("CAI_FLEET_DB_ADMIN_URL", fleet_admin.render_as_string(hide_password=False))
    target.setdefault("CAI_FLEET_DB_CREDENTIALS_FILE", FLEET_CREDENTIALS)
    target.setdefault("CAI_FLEET_DB_SQLITE_FILE", "/tmp/cai-data/fleet-db/green_sm_fleet_mock.sqlite")
    target.setdefault("CAI_FLEET_DB_REFERENCE_DIR", "/tmp/cai-data/fleet-db/reference")


def fleet_bootstrap_commands() -> list[list[str]]:
    """Build the synthetic Fleet slice and move its scenario clock to today."""
    return [
        [sys.executable, str(REPO_ROOT / "tools/fleet_db/load_postgres.py"), "setup",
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


def main() -> int:
    try:
        configure_environment()
        configure_gsm_environment()
        migrate()
        run_checked(fleet_bootstrap_commands())
        return run_processes(
            process_commands(),
            bootstrap_processes=2,
            bootstrap_ports=(GOOGLE_MCP_PORT, FLEET_MCP_PORT),
            after_bootstrap=lambda: run_checked(gsm_seed_commands()),
        )
    except PreviewConfigurationError as error:
        print(f"render-preview: {error}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as error:
        print(f"render-preview: bootstrap failed (exit {error.returncode})", file=sys.stderr)
        return error.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())
