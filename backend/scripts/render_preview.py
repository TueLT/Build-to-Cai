"""Entrypoint preview $0 trên Render: migrate rồi chạy API, một worker và Google MCP cùng container.

Đây không phải topology production. Render free không có background worker/persistent disk, nên gom process để owner có
một preview dùng thử. PostgreSQL vẫn dùng hai role: URL Render là role migration, URL ``cai_app`` do script dựng cho
API/worker để row-level security có hiệu lực.
"""

from __future__ import annotations

import os
import base64
import hashlib
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url

from persistence.db import libpq_url, normalize_url

APP_ROLE = "cai_app"
GOOGLE_MCP_PORT = 8766
DEFAULT_API_PORT = 10000


class PreviewConfigurationError(RuntimeError):
    """Cấu hình Render/Vercel thiếu hoặc không an toàn."""


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name, "").strip()
    if not value:
        raise PreviewConfigurationError(f"Chưa đặt {name}")
    return value


def _public_origin(environ: Mapping[str, str]) -> str:
    value = _required(environ, "CAI_PUBLIC_APP_ORIGIN").rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
        raise PreviewConfigurationError("CAI_PUBLIC_APP_ORIGIN phải là origin HTTPS, ví dụ https://cai-preview.vercel.app")
    return value


def _fernet_key(value: str) -> str:
    """Render sinh secret base64 thường; connector cần đúng khóa Fernet base64url 32 byte."""
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii")


def configure_environment(environ: MutableMapping[str, str] | None = None) -> None:
    """Dựng URL role app và các URL public mà Blueprint không nội suy được."""
    target = os.environ if environ is None else environ
    admin = make_url(normalize_url(_required(target, "CAI_RENDER_DATABASE_URL")))
    app = admin.set(username=APP_ROLE, password=_required(target, "CAI_DB_APP_PASSWORD"))
    target["CAI_ADMIN_DATABASE_URL"] = admin.render_as_string(hide_password=False)
    target["CAI_DATABASE_URL"] = app.render_as_string(hide_password=False)

    origin = _public_origin(target)
    target.setdefault("CAI_APP_BASE_URL", origin)
    origins = {item.strip().rstrip("/") for item in target.get("CAI_ALLOWED_ORIGINS", "").split(",") if item.strip()}
    origins.add(origin)
    target["CAI_ALLOWED_ORIGINS"] = ",".join(sorted(origins))
    target.setdefault("CAI_GOOGLE_SIGNIN_REDIRECT_URI", f"{origin}/api/v1/auth/google/callback")
    target.setdefault("CAI_GOOGLE_MCP_REDIRECT_URI", f"{origin}/oauth/callback")
    target.setdefault("CAI_GOOGLE_MCP_RETURN_URL", f"{origin}/connections")
    for name in ("CAI_CONNECTOR_STATE_KEY", "CAI_GOOGLE_MCP_STORE_KEY"):
        target[name] = _fernet_key(_required(target, name))
    # Token connector sống trong PostgreSQL vì filesystem của Render free mất khi sleep/redeploy.
    target.setdefault("CAI_CONNECTOR_VAULT", "postgres")
    connector_dsn = libpq_url(target["CAI_ADMIN_DATABASE_URL"])
    target.setdefault("CAI_CONNECTOR_LEDGER_DSN", connector_dsn)
    target.setdefault("CAI_CONNECTOR_VAULT_DSN", connector_dsn)
    target.setdefault("CAI_COMPUTER_RELAY_URL", "http://127.0.0.1:8000")


def migrate() -> None:
    from scripts.db_migrate import main as migrate_main

    if migrate_main(["--wait", "600"]):
        raise RuntimeError("Không migrate được database Render")


def process_commands(environ: Mapping[str, str] | None = None) -> list[list[str]]:
    source = os.environ if environ is None else environ
    api_port = int(source.get("PORT", str(DEFAULT_API_PORT)))
    return [
        [sys.executable, "/app/tools/mcp_google/server.py", "--host", "127.0.0.1", "--port", str(GOOGLE_MCP_PORT)],
        [sys.executable, "-m", "harness.coordination.runner"],
        [sys.executable, "-m", "uvicorn", "--factory", "api.render_preview:create_app", "--host", "0.0.0.0",
         "--port", str(api_port), "--proxy-headers", "--forwarded-allow-ips", "*", "--timeout-graceful-shutdown",
         "25", "--no-server-header"],
    ]


def run_checked(commands: Sequence[Sequence[str]]) -> None:
    for command in commands:
        subprocess.run(command, check=True)


def wait_for_ports(children: Sequence[subprocess.Popen], ports: Sequence[int], timeout: float = 90.0) -> None:
    """Wait for bootstrap processes to listen; fail when one exits early or the ports time out."""
    waiting = set(ports)
    deadline = time.monotonic() + timeout
    while waiting:
        for child in children:
            code = child.poll()
            if code is not None:
                raise RuntimeError(f"Connector preview exited early with code {code}")
        for port in tuple(waiting):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                    waiting.remove(port)
            except OSError:
                pass
        if waiting and time.monotonic() >= deadline:
            raise RuntimeError(f"Preview connectors did not become ready on ports {sorted(waiting)}")
        time.sleep(0.1)


def run_processes(
    commands: Sequence[Sequence[str]],
    *,
    bootstrap_processes: int = 0,
    bootstrap_ports: Sequence[int] = (),
    after_bootstrap: Callable[[], None] | None = None,
) -> int:
    """Supervise preview processes, optionally starting an initial group to bootstrap the deployment."""
    first = bootstrap_processes or len(commands)
    children = [subprocess.Popen(command) for command in commands[:first]]
    stopping = False

    def stop(_signum=None, _frame=None) -> None:
        nonlocal stopping
        if stopping:
            return
        stopping = True
        for child in children:
            if child.poll() is None:
                child.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        if bootstrap_processes:
            wait_for_ports(children, bootstrap_ports)
            if after_bootstrap is not None:
                after_bootstrap()
            children.extend(subprocess.Popen(command) for command in commands[first:])
        while True:
            for child in children:
                code = child.poll()
                if code is not None:
                    stop()
                    return code
            time.sleep(0.5)
    finally:
        stop()
        deadline = time.monotonic() + 25
        for child in children:
            if child.poll() is None:
                try:
                    child.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    child.kill()


def main() -> int:
    try:
        configure_environment()
        migrate()
        return run_processes(process_commands())
    except PreviewConfigurationError as error:
        print(f"render-preview: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
