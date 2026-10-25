"""cai-helper: cho agent của cAI dùng một trình duyệt riêng trên máy của chính người dùng (Spec 173, ADR 033).

    python cai-helper.pyz pair --server https://<cAI> --code ABCD-EFGH [--name "Laptop"]
    python cai-helper.pyz run [--show-browser] [--chromium <đường dẫn>]
    python cai-helper.pyz status
    python cai-helper.pyz forget

- Chỉ nối ra: websocket điều khiển tới API bằng token máy; không nghe cổng nào ngoài 127.0.0.1.
- Mỗi phiên là một `computer.sessiond` local (cùng module với máy cloud), nghe 127.0.0.1 cổng ngẫu nhiên, kiểm token
  phiên. Luồng `rpc`/`cdp`/`frames`: API gửi `open`, helper nối websocket local tới `sessiond` và websocket mới tới
  `helper/streams/<id>`, rồi chuyển tin hai chiều.
- Hồ sơ trình duyệt ở `<thư mục helper>/profiles/<id>` (id là hash, không lộ org/agent), không gửi lên cAI. Máy bị ngắt
  (đóng 4401 `revoked`) → xoá token và hồ sơ.

Thư mục helper: `CAI_HELPER_HOME`, hoặc `%APPDATA%\\cai-helper` (Windows), `~/.cai-helper` (macOS/Linux).
"""

import argparse
import asyncio
import contextlib
import json
import logging
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus, InvalidURI

VERSION = "1"
PAIR_PATH = "/api/v1/computer/helper/pair"
CONNECT_PATH = "/api/v1/computer/helper/connect"
STREAM_PATH = "/api/v1/computer/helper/streams/"
LOCAL_MAX_BYTES = 160 * 1024 * 1024
REMOTE_MAX_BYTES = 32 * 1024 * 1024
READY_TIMEOUT = 30.0
STOP_TIMEOUT = 15.0
CHANNELS = ("rpc", "cdp", "frames")
_PROFILE_ID = re.compile(r"^[0-9a-f]{32}$")
_STREAM_ID = re.compile(r"^[0-9a-f]{32}$")
_SESSION_ID = re.compile(r"^cs_[0-9a-f]{32}$")

log = logging.getLogger("cai.helper")


class HelperError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def say(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


# --- cấu hình ---


def helper_home() -> str:
    override = os.environ.get("CAI_HELPER_HOME", "").strip()
    if override:
        return override
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "cai-helper")
    return os.path.expanduser("~/.cai-helper")


def _config_path() -> str:
    return os.path.join(helper_home(), "config.json")


def load_config() -> dict | None:
    try:
        with open(_config_path(), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("token") and data.get("server") else None


def save_config(data: dict) -> None:
    home = helper_home()
    os.makedirs(home, mode=0o700, exist_ok=True)
    temp = _config_path() + ".tmp"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle)
    os.replace(temp, _config_path())


def forget_all() -> None:
    """Xoá token và mọi hồ sơ trình duyệt của helper trên máy này."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(_config_path())
    shutil.rmtree(os.path.join(helper_home(), "profiles"), ignore_errors=True)


def platform_label() -> str:
    system = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}.get(platform.system(), platform.system())
    return f"{system}-{platform.machine().lower()}"[:40]


def check_server(server: str) -> str:
    """HTTPS bắt buộc (token máy đi trong header), trừ máy local khi thử nghiệm."""
    parts = urlsplit(server.strip())
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme not in ("https", "http") or not parts.netloc or (parts.scheme == "http" and not local):
        raise HelperError("bad_server", "Địa chỉ cAI phải là https://… / The cAI address must start with https://")
    return f"{parts.scheme}://{parts.netloc}"


def _ws_base(server: str) -> str:
    return "wss://" + server[len("https://"):] if server.startswith("https://") else "ws://" + server[len("http://"):]


def self_command() -> list[str]:
    """Lệnh chạy lại chính helper (zipapp hoặc module) để mở `sessiond`."""
    archive = getattr(globals().get("__loader__"), "archive", None)
    if archive:
        return [sys.executable, archive]
    return [sys.executable, "-m", "computer.helper"]


# --- ghép ---


def pair(server: str, code: str, name: str | None) -> int:
    server = check_server(server)
    body = json.dumps({"code": code, "name": (name or platform.node() or "Máy tính")[:80],
                       "platform": platform_label(), "version": VERSION}).encode()
    request = urllib.request.Request(server + PAIR_PATH, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": f"cai-helper/{VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("message") or ""
        except (ValueError, AttributeError):
            detail = ""
        say(f"Không ghép được ({exc.code}). {detail}".strip())
        return 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        say(f"Không nối được {server}: {exc}")
        return 1
    save_config({"server": server, "device_id": data["device_id"], "token": data["token"], "name": data["name"]})
    say(f"Đã ghép máy “{data['name']}” với {server}. Chạy tiếp: cai-helper run")
    say(f"Paired “{data['name']}” with {server}. Next: cai-helper run")
    return 0


# --- phiên local ---


@dataclass
class LocalSession:
    session_id: str
    profile_id: str
    token_sha256: str
    directory: str
    process: subprocess.Popen
    port: int


class Helper:
    def __init__(self, config: dict, *, show_browser: bool = False, chromium: str | None = None) -> None:
        self.server = check_server(config["server"])
        self.token = str(config["token"])
        self.name = str(config.get("name") or "")
        self.show_browser = show_browser
        self.chromium = chromium
        self.sessions: dict[str, LocalSession] = {}
        self._tasks: set[asyncio.Task] = set()
        self._send_lock = asyncio.Lock()
        self._ws: ClientConnection | None = None

    @property
    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}", "User-Agent": f"cai-helper/{VERSION}"}

    # -- vòng nối --

    async def run_forever(self) -> int:
        delay = 1.0
        announced = False
        while True:
            try:
                async with connect(_ws_base(self.server) + CONNECT_PATH, additional_headers=self._auth,
                                   max_size=REMOTE_MAX_BYTES, compression=None, ping_interval=20, ping_timeout=60,
                                   open_timeout=20) as ws:
                    self._ws = ws
                    await self._send({"op": "hello", "version": VERSION, "platform": platform_label(),
                                      "sessions": [{"session_id": s.session_id, "token_sha256": s.token_sha256}
                                                   for s in self._live()]})
                    if not announced:
                        say(f"Đã nối tới {self.server} (máy “{self.name}”). Agent chỉ dùng máy này trong hội thoại "
                            "bạn chọn “Dùng máy của tôi”. Ctrl+C để dừng.")
                        say(f"Connected to {self.server}. Agents use this computer only in conversations where you "
                            "pick “Use my computer”. Press Ctrl+C to stop.")
                        announced = True
                    delay = 1.0
                    async for raw in ws:
                        if isinstance(raw, str):
                            self._spawn(self._handle(raw))
            except ConnectionClosed as exc:
                code = exc.rcvd.code if exc.rcvd else None
                reason = exc.rcvd.reason if exc.rcvd else ""
                if code == 4401:
                    if reason == "revoked":
                        await self.stop_all()
                        forget_all()
                        say("Máy này đã bị ngắt khỏi cAI; đã xoá token và hồ sơ trình duyệt. / This computer was "
                            "disconnected from cAI; its token and browser data were removed.")
                        return 3
                    say("Token của máy không còn hợp lệ; ghép lại bằng cai-helper pair. / Pair again.")
                    return 2
                if code == 4409:
                    say("Một helper khác vừa nối bằng cùng máy này; helper này dừng. / Another helper took over.")
                    return 4
                say(f"Mất kết nối ({code or 'mạng'}); nối lại sau {int(delay)} giây.")
            except InvalidStatus as exc:
                if exc.response.status_code in (401, 403):
                    say("cAI từ chối token của máy; ghép lại bằng cai-helper pair. / Pair again.")
                    return 2
                say(f"cAI trả lỗi {exc.response.status_code}; thử lại sau {int(delay)} giây.")
            except (OSError, InvalidHandshake, InvalidURI, TimeoutError) as exc:
                say(f"Chưa nối được {self.server} ({type(exc).__name__}); thử lại sau {int(delay)} giây.")
            finally:
                self._ws = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, message: dict) -> None:
        ws = self._ws
        if ws is None:
            return
        async with self._send_lock:
            with contextlib.suppress(ConnectionClosed):
                await ws.send(json.dumps(message, separators=(",", ":")))

    async def _handle(self, raw: str) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if not isinstance(message, dict) or not isinstance(message.get("id"), int):
            return
        op = message.get("op")
        try:
            if op == "start":
                result = await self.start(message.get("session_id"), message.get("config") or {})
            elif op == "stop":
                result = await self.stop(str(message.get("session_id") or ""))
            elif op == "open":
                result = await self.open_stream(str(message.get("stream_id") or ""),
                                                str(message.get("session_id") or ""),
                                                str(message.get("channel") or ""),
                                                str(message.get("authorization") or ""))
            elif op == "forget_profiles":
                result = self.forget_profiles(message.get("profile_ids") or [])
            else:
                raise HelperError("unknown_op", f"lệnh không hỗ trợ: {op}")
        except HelperError as exc:
            await self._send({"id": message["id"], "error": {"code": exc.code, "message": exc.message}})
            return
        except Exception as exc:  # noqa: BLE001 — lỗi lạ của một lệnh không làm helper dừng
            log.exception("helper: lệnh %s lỗi", op)
            await self._send({"id": message["id"], "error": {"code": "helper_error", "message": type(exc).__name__}})
            return
        await self._send({"id": message["id"], "result": result})

    # -- lệnh --

    def _live(self) -> list[LocalSession]:
        return [s for s in self.sessions.values() if s.process.poll() is None]

    async def start(self, session_id, config: dict) -> dict:
        if not isinstance(session_id, str) or not _SESSION_ID.match(session_id):
            raise HelperError("bad_input", "session id không hợp lệ")
        if session_id in self.sessions and self.sessions[session_id].process.poll() is None:
            return {"ok": True}
        profile = str(config.get("profile_id") or "")
        token_sha256 = str(config.get("token_sha256") or "")
        if not _PROFILE_ID.match(profile) or not re.fullmatch(r"[0-9a-f]{64}", token_sha256):
            raise HelperError("bad_input", "cấu hình phiên không hợp lệ")
        if config.get("kind") != "browser":
            raise HelperError("unsupported_kind", "helper chỉ chạy phiên trình duyệt")
        if any(s.profile_id == profile for s in self._live()):
            raise HelperError("profile_busy", "hồ sơ đang dùng ở phiên khác")
        directory = os.path.join(helper_home(), "profiles", profile)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        shutil.rmtree(os.path.join(directory, "home", "Downloads"), ignore_errors=True)
        ready = os.path.join(directory, "ready.json")
        with contextlib.suppress(FileNotFoundError):
            os.unlink(ready)
        from computer import sandbox as sb
        try:
            chromium = self.chromium or sb.find_chromium()
        except sb.SandboxUnavailable:
            raise HelperError("no_browser", "Không tìm thấy Chrome/Chromium/Edge; chạy với --chromium <đường dẫn>")
        sandbox = "bwrap" if sys.platform.startswith("linux") and sb.bubblewrap_available() else "none"
        sessiond_config = {
            "kind": "browser", "token_sha256": token_sha256, "session_dir": directory,
            "viewport": config.get("viewport") or [1280, 800], "rules": config.get("rules") or {"policy": {}},
            "sandbox": sandbox, "chromium": chromium, "max_seconds": int(config.get("max_seconds") or 3600),
            "ready_file": ready, "max_download_bytes": int(config.get("max_download_bytes") or 10 * 1024 * 1024),
            "max_downloads": int(config.get("max_downloads") or 20), "headless": not self.show_browser,
            "chromium_sandbox": True,
        }
        config_path = os.path.join(directory, "config.json")
        fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(sessiond_config, handle)
        log_file = open(os.path.join(directory, "sessiond.err"), "ab")  # noqa: SIM115 — process con giữ file
        options: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": log_file,
                         "close_fds": True}
        if os.name == "nt":
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True
        try:
            process = subprocess.Popen([*self_command(), "sessiond", "--config-file", config_path], **options)
        except OSError as exc:
            raise HelperError("spawn_failed", f"không chạy được trình duyệt: {type(exc).__name__}") from None
        finally:
            log_file.close()
        port = await self._wait_ready(process, ready)
        session = LocalSession(session_id=session_id, profile_id=profile, token_sha256=token_sha256,
                               directory=directory, process=process, port=port)
        self.sessions[session_id] = session
        self._spawn(self._watch(session))
        say("Agent vừa mở trình duyệt trên máy này. / An agent opened a browser on this computer.")
        return {"ok": True}

    async def _wait_ready(self, process: subprocess.Popen, ready: str) -> int:
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
            if os.path.exists(ready):
                with open(ready, encoding="utf-8") as handle:
                    return int(json.load(handle)["port"])
            if process.poll() is not None:
                break
            await asyncio.sleep(0.05)
        with contextlib.suppress(OSError):
            process.kill()
        raise HelperError("start_failed", "trình duyệt không khởi động được")

    async def _watch(self, session: LocalSession) -> None:
        await asyncio.to_thread(session.process.wait)
        if self.sessions.get(session.session_id) is session:
            del self.sessions[session.session_id]
            await self._send({"op": "event", "event": "session_ended", "session_id": session.session_id})
            say("Agent đã đóng trình duyệt. / The agent closed the browser.")

    async def stop(self, session_id: str) -> dict:
        session = self.sessions.get(session_id)
        if session is None:
            return {"ok": True}
        await self._terminate(session)
        return {"ok": True}

    async def _terminate(self, session: LocalSession) -> None:
        process = session.process
        if process.poll() is not None:
            return
        with contextlib.suppress(OSError, ValueError):
            if os.name == "nt":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                process.terminate()
        try:
            await asyncio.wait_for(asyncio.to_thread(process.wait), STOP_TIMEOUT)
        except TimeoutError:
            with contextlib.suppress(OSError):
                process.kill()

    async def stop_all(self) -> None:
        await asyncio.gather(*(self._terminate(s) for s in list(self.sessions.values())), return_exceptions=True)

    def forget_profiles(self, profile_ids) -> dict:
        removed = 0
        busy = {s.profile_id for s in self._live()}
        for profile in profile_ids if isinstance(profile_ids, list) else []:
            if isinstance(profile, str) and _PROFILE_ID.match(profile) and profile not in busy:
                path = os.path.join(helper_home(), "profiles", profile)
                if os.path.isdir(path):
                    shutil.rmtree(path, ignore_errors=True)
                    removed += 1
        return {"removed": removed}

    async def open_stream(self, stream_id: str, session_id: str, channel: str, authorization: str) -> dict:
        session = self.sessions.get(session_id)
        if session is None or session.process.poll() is not None:
            raise HelperError("session_gone", "phiên không còn trên máy này")
        if channel not in CHANNELS or not _STREAM_ID.match(stream_id) or not authorization.startswith("Bearer "):
            raise HelperError("bad_input", "luồng không hợp lệ")
        try:
            local = await connect(f"ws://127.0.0.1:{session.port}/{channel}",
                                  additional_headers={"Authorization": authorization}, max_size=LOCAL_MAX_BYTES,
                                  proxy=None, compression=None, ping_interval=20, ping_timeout=60, open_timeout=10)
        except (OSError, InvalidHandshake, TimeoutError) as exc:
            raise HelperError("session_unavailable", f"không nối được trình duyệt: {type(exc).__name__}") from None
        try:
            remote = await connect(_ws_base(self.server) + STREAM_PATH + stream_id, additional_headers=self._auth,
                                   max_size=REMOTE_MAX_BYTES, compression=None, ping_interval=20, ping_timeout=60,
                                   open_timeout=15)
        except (OSError, InvalidHandshake, TimeoutError) as exc:
            await local.close()
            raise HelperError("stream_failed", f"không mở được luồng tới cAI: {type(exc).__name__}") from None
        self._spawn(_pipe(local, remote))
        return {"ok": True}


async def _forward(source: ClientConnection, target: ClientConnection) -> None:
    with contextlib.suppress(ConnectionClosed):
        async for message in source:
            await target.send(message)


async def _pipe(left: ClientConnection, right: ClientConnection) -> None:
    tasks = [asyncio.create_task(_forward(left, right)), asyncio.create_task(_forward(right, left))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for side in (left, right):
            with contextlib.suppress(Exception):
                await side.close()


# --- dòng lệnh ---


async def _run(helper: Helper) -> int:
    try:
        return await helper.run_forever()
    finally:
        await helper.stop_all()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["sessiond"]:  # process con của helper (một phiên)
        from computer.sessiond import main as sessiond_main
        return sessiond_main(args[1:])
    parser = argparse.ArgumentParser(prog="cai-helper", description="Cho agent của cAI dùng trình duyệt riêng trên "
                                                                    "máy này (Spec 173).")
    commands = parser.add_subparsers(dest="command", required=True)
    pair_cmd = commands.add_parser("pair", help="ghép máy này với cAI bằng mã trong Cài đặt")
    pair_cmd.add_argument("--server", required=True)
    pair_cmd.add_argument("--code", required=True)
    pair_cmd.add_argument("--name")
    run_cmd = commands.add_parser("run", help="nối với cAI và chờ agent")
    run_cmd.add_argument("--show-browser", action="store_true", help="mở cửa sổ trình duyệt thật trên máy này")
    run_cmd.add_argument("--chromium", help="đường dẫn Chrome/Chromium/Edge")
    commands.add_parser("status", help="máy này đã ghép với cAI nào")
    commands.add_parser("forget", help="xoá token và hồ sơ trình duyệt của helper trên máy này")
    options = parser.parse_args(args)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if options.command == "pair":
            return pair(options.server, options.code, options.name)
        if options.command == "forget":
            forget_all()
            say("Đã xoá token và hồ sơ trình duyệt của helper. / Removed the helper token and browser data.")
            return 0
        config = load_config()
        if config is None:
            say("Máy này chưa ghép; chạy cai-helper pair --server … --code … trước. / Pair this computer first.")
            return 2
        if options.command == "status":
            say(f"Đã ghép với {config['server']} (máy “{config.get('name', '')}”, {config.get('device_id', '')}).")
            return 0
        helper = Helper(config, show_browser=options.show_browser, chromium=options.chromium)
        try:
            return asyncio.run(_run(helper))
        except KeyboardInterrupt:
            say("Đã dừng helper. / Helper stopped.")
            return 0
    except HelperError as exc:
        say(exc.message)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
