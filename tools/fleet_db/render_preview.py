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
from sqlalchemy import create_engine, select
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
PUBLIC_SHOWCASE_USERS = frozenset({"user-fleet-admin", "user-fleet-director", "user-fleet-manager", "user-fleet-workshop"})
GUEST_SHOWCASE_USERS = PUBLIC_SHOWCASE_USERS - {"user-fleet-admin"}
CALENDAR_DEMO_PEOPLE = (
    ("user-fleet-manager", "CAI_GSM_PREVIEW_MANAGER_EMAIL"),
    ("user-fleet-workshop", "CAI_GSM_PREVIEW_WORKSHOP_EMAIL"),
)


def create_api():
    from api.render_preview import create_app

    key = os.environ.get("CAI_PREVIEW_PROXY_KEY", "").strip() or None
    code = os.environ.get("CAI_PREVIEW_ACCESS_CODE", "").strip() or None
    origin = os.environ.get("CAI_PUBLIC_APP_ORIGIN", "").strip().rstrip("/") or None
    guests = GUEST_SHOWCASE_USERS if os.environ.get("CAI_PREVIEW_PUBLIC_DEMO") == "1" else frozenset()
    return create_app(allowed_dev_users=PUBLIC_SHOWCASE_USERS, proxy_key=key, access_code=code, access_origin=origin,
                      guest_users=guests)


def configure_gsm_environment(environ: MutableMapping[str, str] | None = None) -> None:
    """Configure Fleet cluster and ephemeral-file paths without storing credentials in the repository."""
    target = os.environ if environ is None else environ
    admin = make_url(target["CAI_ADMIN_DATABASE_URL"])
    fleet_admin = admin.set(drivername="postgresql", database="postgres")
    target.setdefault("CAI_FLEET_DB_ADMIN_URL", fleet_admin.render_as_string(hide_password=False))
    target["CAI_SIGNUP_DAILY_LIMIT"] = "0"
    google_mode = target.get("CAI_GOOGLE_MCP_AUTH", "fake").strip().lower()
    if google_mode not in {"fake", "oauth"}:
        raise PreviewConfigurationError("CAI_GOOGLE_MCP_AUTH phải là fake hoặc oauth cho preview GSM")
    target["CAI_GOOGLE_MCP_AUTH"] = google_mode
    if not target.get("CAI_PREVIEW_PROXY_KEY", "").strip():
        raise PreviewConfigurationError("Preview GSM cần CAI_PREVIEW_PROXY_KEY từ Vercel")
    if len(target.get("CAI_PREVIEW_ACCESS_CODE", "").strip()) < 20:
        raise PreviewConfigurationError("Preview GSM cần CAI_PREVIEW_ACCESS_CODE ngẫu nhiên, ít nhất 20 ký tự")
    if google_mode == "oauth":
        # Render cũng có URL công khai riêng, nên phải xác thực tại API ngoài lớp bảo vệ Vercel.
        target["CAI_DEV_IDENTITY"] = "0"
        target["CAI_PREVIEW_PUBLIC_DEMO"] = "0"
        for name in (
            "CAI_GOOGLE_SIGNIN_CLIENT_ID",
            "CAI_GOOGLE_SIGNIN_CLIENT_SECRET",
            "CAI_GOOGLE_MCP_CLIENT_ID",
            "CAI_GOOGLE_MCP_CLIENT_SECRET",
            "CAI_GSM_PREVIEW_MANAGER_EMAIL",
        ):
            if not target.get(name, "").strip():
                raise PreviewConfigurationError(f"Chưa đặt {name} cho preview GSM dùng Google OAuth")
    else:
        # Bản showcase dùng lịch mô phỏng chỉ đăng nhập bằng người mẫu.
        target.pop("CAI_GOOGLE_SIGNIN_CLIENT_ID", None)
        target.pop("CAI_GOOGLE_SIGNIN_CLIENT_SECRET", None)
        if target.get("CAI_PREVIEW_PUBLIC_DEMO") == "1":
            target["CAI_EMAIL_BACKEND"] = "disabled"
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


def seed_calendar_demo_identities(environ: Mapping[str, str] | None = None) -> None:
    """Gắn Gmail demo ở org gốc trước khi API chỉ cho đăng nhập Google."""
    from pydantic import ValidationError

    from api.schemas.views import SetGoogleIdentityCommand
    from persistence.google_identities import normalize_email
    from persistence.schema import google_identities
    from template.org_create import link_google_identity

    source = os.environ if environ is None else environ
    if source["CAI_GOOGLE_MCP_AUTH"] != "oauth":
        return
    org_id = "org-green-sm"
    engine = create_engine(source["CAI_ADMIN_DATABASE_URL"], hide_parameters=True)
    try:
        with engine.begin() as conn:
            for principal, setting in CALENDAR_DEMO_PEOPLE:
                address = source.get(setting, "").strip()
                if not address:
                    continue
                try:
                    email = normalize_email(SetGoogleIdentityCommand(email=address).email)
                except ValidationError:
                    raise PreviewConfigurationError(f"{setting} phải là một địa chỉ email hợp lệ") from None
                current = conn.execute(
                    select(google_identities.c.email).where(
                        google_identities.c.org_id == org_id,
                        google_identities.c.principal_id == principal,
                    )
                ).scalar_one_or_none()
                if current is None:
                    existing_principal = conn.execute(
                        select(google_identities.c.principal_id).where(google_identities.c.email == email)
                    ).scalar_one_or_none()
                    if existing_principal is not None:
                        raise PreviewConfigurationError(f"{setting} đã được liên kết cho một vai khác")
                    link_google_identity(
                        conn, org_id=org_id, principal_id=principal, email=email, actor="user-fleet-admin"
                    )
                elif current != email:
                    raise PreviewConfigurationError(f"{setting} khác email Google đã liên kết cho vai demo")
    finally:
        engine.dispose()


def process_commands(environ: Mapping[str, str] | None = None) -> list[list[str]]:
    platform = platform_process_commands(environ)
    fleet = [sys.executable, "/app/tools/mcp_fleet_db/server.py", "--host", "127.0.0.1", "--port",
             str(FLEET_MCP_PORT)]
    return [platform[0], fleet, *platform[1:]]


def run_free_instance() -> int:
    """Run both MCP apps in threads so the 512 MiB free instance does not duplicate Python runtimes."""
    from tools.mcp_fleet_db import server as fleet_mcp
    from tools.mcp_google import server as google_mcp

    google_mode = os.environ["CAI_GOOGLE_MCP_AUTH"]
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
        seed_calendar_demo_identities()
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
