"""Máy của chính người dùng (Spec 173, ADR 033; PC-11): helper thật, relay thật, Chromium thật.

API chạy trên uvicorn thật (loopback); `cai-helper.pyz` dựng bằng `helper_bundle()` chạy như trên máy người: `pair` bằng
mã tạo trong Cài đặt, `run` nối websocket điều khiển ra API, mở `sessiond` local khi agent cần trình duyệt. Worker
(executor ở test) đi tới phiên qua relay của API. Kiểm: ghép một lần, phiên trên máy người qua relay (đọc trang, ảnh,
live view), site chưa cho phép trên máy thì chờ người duyệt, "luôn cho phép" theo máy, thu hồi máy thì helper xoá token và
hồ sơ, máy không nối thì báo `computer_device_offline`, websocket từ trang web hoặc token sai bị từ chối. Bỏ qua khi máy
không có Chromium.
"""

import json
import os
import stat
import subprocess
import sys
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, update
from test_computer_api import receive_until, serving, who
from test_template_platform import ADMIN, CONFIG, MANAGER, NO_ROLE, ORCH, ORG, seed
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect as ws_connect

from api.main import create_app
from computer.devices import ComputerDevices
from computer.executor import ComputerCall, ComputerExecutor
from computer.helper_bundle import helper_bundle
from computer.service import ComputerSessions, SessionKey
from computer.settings import computer_settings
from persistence.schema import conversations, execution_scopes, principals, runs
from task_services import computer_devices as device_services
from task_services.platform import PlatformServices
from template.repository import policy_repository
from tests.computer_support import (  # noqa: F401
    chromium_or_none,
    computer_env,
    fixture_site,
    requires_chromium,
)

pytestmark = requires_chromium

V1 = "/api/v1/computer"


class Helper:
    """`cai-helper.pyz` trên "máy người dùng" (thư mục helper riêng trong tmp)."""

    def __init__(self, tmp_path, server: str) -> None:
        self.home = tmp_path / "helper-home"
        self.server = server
        self.archive = tmp_path / "cai-helper.pyz"
        self.archive.write_bytes(helper_bundle())
        self.process: subprocess.Popen | None = None
        self.log = tmp_path / "helper.log"

    def env(self) -> dict[str, str]:
        return {**os.environ, "CAI_HELPER_HOME": str(self.home), "PYTHONUNBUFFERED": "1"}

    def command(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-I", str(self.archive), *args], env=self.env(), capture_output=True,
                              text=True, timeout=60)

    def start(self) -> None:
        log = open(self.log, "ab")  # noqa: SIM115 — process con giữ file
        self.process = subprocess.Popen([sys.executable, "-I", str(self.archive), "run", "--chromium",
                                         chromium_or_none()], env=self.env(), stdout=log, stderr=log)
        log.close()

    def wait_exit(self, timeout: float = 30) -> int:
        assert self.process is not None
        return self.process.wait(timeout=timeout)

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.process.kill()


@pytest.fixture
def world(engine, computer_env, fixture_site, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    seed(engine)
    device_services._FAILURES.clear()
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    sessions = ComputerSessions(engine, settings=computer_settings())
    with TestClient(app) as client, serving(app) as ws_base:
        server = "http://" + ws_base.removeprefix("ws://")
        monkeypatch.setenv("CAI_COMPUTER_RELAY_URL", server)
        helper = Helper(tmp_path, server)
        try:
            yield client, sessions, helper, ws_base
        finally:
            helper.stop()
            for info in sessions.list_sessions(ORG):
                sessions.end(info.session_id, reason="test")


def pair(client, helper: Helper, name: str = "Laptop của An") -> str:
    pairing = client.post(f"{V1}/devices/pairings", headers=who(MANAGER))
    assert pairing.status_code == 200, pairing.text
    code = pairing.json()["code"]
    paired = helper.command("pair", "--server", helper.server, "--code", code.lower(), "--name", name)
    assert paired.returncode == 0, paired.stdout + paired.stderr
    return code


def wait_online(engine, device_id: str, timeout: float = 30) -> None:
    devices = ComputerDevices(engine)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = devices.get(ORG, device_id)
        if info is not None and info.online:
            return
        time.sleep(0.2)
    raise AssertionError("helper không nối")


def run_row(engine) -> str:
    run_id = f"run-dev-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-{run_id}", org_id=ORG,
                                                     initiator_user_id=MANAGER))
        conn.execute(insert(runs).values(run_id=run_id, org_id=ORG, initiator_id=MANAGER, agent_id=ORCH,
                                         execution_scope_ref=f"scope-{run_id}", objective="việc web",
                                         status="running"))
    return run_id


@pytest.mark.goal("PC-11")
def test_helper_runs_the_agent_browser_on_the_users_computer(world, engine, fixture_site):  # noqa: F811
    client, sessions, helper, ws_base = world
    code = pair(client, helper)
    config_path = helper.home / "config.json"
    assert stat.S_IMODE(config_path.stat().st_mode) == 0o600
    device_id = json.loads(config_path.read_text())["device_id"]
    # Mã một lần: dùng lại → 400, không lộ gì.
    again = client.post(f"{V1}/helper/pair", json={"code": code})
    assert again.status_code == 400 and again.json()["code"] == "pairing_invalid"
    mine = client.get(f"{V1}/devices", headers=who(MANAGER)).json()["items"]
    assert [(d["device_id"], d["name"], d["online"]) for d in mine] == [(device_id, "Laptop của An", False)]
    assert client.get(f"{V1}/devices", headers=who(NO_ROLE)).json()["items"] == []
    assert client.get(f"{V1}/devices/{device_id}/sites", headers=who(NO_ROLE)).status_code == 404
    assert client.delete(f"{V1}/devices/{device_id}", headers=who(NO_ROLE)).status_code == 404
    org = client.get(f"{V1}/devices", params={"scope": "org"}, headers=who(ADMIN)).json()["items"]
    assert device_id in [d["device_id"] for d in org]

    helper.start()
    wait_online(engine, device_id)

    # "Dùng máy của tôi" cho một hội thoại của chính mình.
    conversation_id = f"conv-dev-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=conversation_id, org_id=ORG, created_by=MANAGER,
                                                  target_agent_id=ORCH))
    assert client.get(f"{V1}/conversations/{conversation_id}/device", headers=who(MANAGER)).json()["device"] is None
    chosen = client.put(f"{V1}/conversations/{conversation_id}/device", json={"device_id": device_id},
                        headers=who(MANAGER))
    assert chosen.status_code == 200 and chosen.json()["device"]["device_id"] == device_id, chosen.text
    assert client.put(f"{V1}/conversations/{conversation_id}/device", json={"device_id": device_id},
                      headers=who(NO_ROLE)).status_code == 403
    assert ComputerDevices(engine).conversation_device(ORG, conversation_id, MANAGER).device_id == device_id

    run_id = run_row(engine)
    executor = ComputerExecutor(sessions)
    key = SessionKey(ORG, ORCH, MANAGER, "browser", device_id=device_id)
    counter = iter(range(1000))

    def call(member, approval=None, **args):
        return executor.run(ComputerCall(tool="browser", member=member, args=args, call_id=f"d{next(counter)}",
                                         run_id=run_id, key=key), approval=approval)

    # Site org cho phép nhưng người chưa cho phép trên máy → chờ duyệt, chưa mở trang.
    asked = call("navigate", url=fixture_site.url + "/contact")
    assert asked.status == "approval", asked.text
    assert asked.approval["reason"] == "device_site" and asked.classification["reason"] == "device_site"
    assert not [r for r in fixture_site.requests if r.path == "/contact"]
    done = call("navigate", approval=asked.approval, url=fixture_site.url + "/contact")
    assert done.status == "ok", done.text
    session_id = done.session_id
    assert sessions.approved_sites(session_id) == ["127.0.0.1"]
    page = call("read_page")
    assert page.status == "ok" and "Họ tên" in page.text
    shot = call("screenshot")
    assert shot.status == "ok" and shot.images[0][:3] == b"\xff\xd8\xff"
    assert call("navigate", url=fixture_site.url + "/").status == "ok"  # site đã duyệt trong phiên: không hỏi lại
    listed = client.get(f"{V1}/sessions", headers=who(MANAGER)).json()["items"]
    assert [(s["session_id"], s["device_id"]) for s in listed] == [(session_id, device_id)]
    # Hồ sơ ở lại máy người: thư mục theo hash, không chứa org/agent.
    profiles = list((helper.home / "profiles").iterdir())
    assert len(profiles) == 1 and ORG not in profiles[0].name and ORCH not in profiles[0].name

    # Live view của người dùng đi qua relay tới `sessiond` trên máy.
    ticket = client.post(f"{V1}/sessions/{session_id}/live-ticket", headers=who(MANAGER)).json()
    with ws_connect(f"{ws_base}{ticket['path']}?ticket={ticket['ticket']}", proxy=None, open_timeout=10) as ws:
        frame = receive_until(ws, lambda m: isinstance(m, bytes))
        assert frame[:3] == b"\xff\xd8\xff"

    # "Luôn cho phép site này trên máy": phiên mới không hỏi lại.
    added = client.post(f"{V1}/devices/{device_id}/sites", json={"site": "127.0.0.1"}, headers=who(MANAGER))
    assert added.status_code == 200 and [s["site"] for s in added.json()["items"]] == ["127.0.0.1"], added.text
    sessions.end(session_id, reason="test")
    fresh = call("navigate", url=fixture_site.url + "/contact")
    assert fresh.status == "ok" and fresh.session_id != session_id, fresh.text

    # Thu hồi máy: helper bị đóng kết nối, dừng trình duyệt, xoá token và hồ sơ; agent không còn dùng được máy.
    revoked = client.delete(f"{V1}/devices/{device_id}", headers=who(MANAGER))
    assert revoked.status_code == 200 and revoked.json() == {"device_id": device_id, "revoked": True}
    assert helper.wait_exit() == 3, helper.log.read_text()
    assert not config_path.exists() and not (helper.home / "profiles").exists()
    ended = sessions.session(fresh.session_id)
    assert ended is not None and (ended.status, ended.end_reason) == ("ended", "device_revoked")
    offline = call("navigate", url=fixture_site.url + "/contact")
    assert offline.status == "error" and offline.code == "computer_device_offline", offline.text
    assert client.get(f"{V1}/devices", headers=who(MANAGER)).json()["items"] == []


@pytest.mark.goal("PC-11")
def test_device_that_is_not_connected_is_reported_offline(world, engine, fixture_site):  # noqa: F811
    client, sessions, helper, _ws_base = world
    pair(client, helper)
    device_id = json.loads((helper.home / "config.json").read_text())["device_id"]
    run_id = run_row(engine)
    outcome = ComputerExecutor(sessions).run(ComputerCall(
        tool="browser", member="navigate", args={"url": fixture_site.url + "/"}, call_id="off", run_id=run_id,
        key=SessionKey(ORG, ORCH, MANAGER, "browser", device_id=device_id)))
    assert outcome.status == "error" and outcome.code == "computer_device_offline"
    assert "cai-helper" in outcome.text


def test_helper_websockets_refuse_web_pages_and_unknown_tokens(world):
    _client, _sessions, _helper, ws_base = world

    def closed(path: str, headers: dict[str, str]) -> tuple[int, str]:
        with ws_connect(f"{ws_base}{path}", additional_headers=headers, proxy=None, open_timeout=10) as ws:
            with pytest.raises(ConnectionClosed) as info:
                ws.recv(timeout=10)
        return info.value.rcvd.code, info.value.rcvd.reason

    # Trang web luôn gửi `Origin`: mọi websocket của helper/relay từ chối (cả khi token đúng định dạng).
    for path in ("/api/v1/computer/helper/connect", f"/api/v1/computer/helper/streams/{'0' * 32}",
                 f"/api/v1/computer/relay/cs_{'0' * 32}/rpc", f"/api/v1/computer/relay/cs_{'0' * 32}/control"):
        assert closed(path, {"Origin": "https://evil.example", "Authorization": "Bearer cdt_x"}) == (
            4403, "origin_not_allowed")
    assert closed("/api/v1/computer/helper/connect", {"Authorization": "Bearer cdt_khong-co"}) == (4401, "invalid_token")
    assert closed(f"/api/v1/computer/relay/cs_{'0' * 32}/control", {"Authorization": "Bearer abc"}) == (
        4401, "ticket_invalid")
    assert closed(f"/api/v1/computer/relay/cs_{'0' * 32}/rpc", {"Authorization": "Bearer abc"}) == (
        4503, "device_offline")
    with pytest.raises(InvalidStatus):  # route lạ không nâng cấp
        ws_connect(f"{ws_base}/api/v1/computer/relay", proxy=None, open_timeout=10)


def test_wrong_pairing_codes_are_limited_per_address(world):
    client, _sessions, _helper, _ws_base = world
    for _ in range(device_services.PAIR_FAILURES):
        wrong = client.post(f"{V1}/helper/pair", json={"code": "ZZZZ-ZZZZ"})
        assert wrong.status_code == 400 and wrong.json()["code"] == "pairing_invalid"
    limited = client.post(f"{V1}/helper/pair", json={"code": "ZZZZ-ZZZZ"})
    assert limited.status_code == 429 and limited.json()["code"] == "pairing_rate_limited"
    # Mã đúng cũng chờ hết cửa sổ: người đoán mã không thử tiếp được.
    code = client.post(f"{V1}/devices/pairings", headers=who(MANAGER)).json()["code"]
    assert client.post(f"{V1}/helper/pair", json={"code": code}).status_code == 429


def test_device_of_a_person_who_left_is_revoked_at_the_next_heartbeat(world, engine):
    client, _sessions, _helper, _ws_base = world
    devices = ComputerDevices(engine)
    code = client.post(f"{V1}/devices/pairings", headers=who(MANAGER)).json()["code"]
    paired = client.post(f"{V1}/helper/pair", json={"code": code, "name": "PC"}).json()
    assert devices.heartbeat(ORG, paired["device_id"]) == ("active", [])
    with engine.begin() as conn:
        conn.execute(update(principals).where(principals.c.org_id == ORG, principals.c.principal_id == MANAGER)
                     .values(status="disabled"))
    try:
        assert devices.heartbeat(ORG, paired["device_id"]) == ("revoked", [])
        assert devices.get(ORG, paired["device_id"]).status == "revoked"
    finally:
        with engine.begin() as conn:
            conn.execute(update(principals).where(principals.c.org_id == ORG, principals.c.principal_id == MANAGER)
                         .values(status="active"))
