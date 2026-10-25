"""Route máy tính của agent qua HTTP và websocket thật (Spec 171 §2–§4, §6; Spec 172 §4; G3, PC-2, PC-4, PC-8, AD-7, AD-10).

Org `org-sample` (Template `_sample` + people file), phiên trình duyệt thật (`sessiond` + Chromium) của `user-sample-manager`
với agent điều phối, site fixture trên loopback. Kiểm: chỉ chủ phiên xem/tiếp quản/đăng nhập, admin xem phiên của org và
trace nhưng không lấy được vé live view; live view gửi khung hình và trạng thái, input chỉ tới máy khi chính người đó đang
điều khiển; vé sai/của phiên khác bị đóng 4401; đăng nhập riêng gõ đúng ô, giá trị không có trong trace, audit, log hay
bảng mật khẩu đã lưu (bản mã); mật khẩu đã lưu chỉ dùng khi người chọn; chính sách mạng theo version; đặt lại máy.

Websocket chạy qua uvicorn thật (cùng app, cổng ngẫu nhiên): request websocket không qua middleware phạm vi DB như fetch,
nên test đi đúng đường của production dưới row-level security. Bỏ qua khi máy không có Chromium.
"""

import contextlib
import json
import logging
import socket
import threading
import time
import uuid
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_template_platform import ADMIN, CONFIG, MANAGER, NO_ROLE, ORCH, ORG, seed
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect as ws_connect

from api.main import create_app
from computer.browser import BrowserDriver
from computer.cdp import CDPConnection
from computer.service import ComputerSessions, SessionKey
from computer.settings import computer_settings
from persistence.schema import (
    audit_events,
    computer_actions,
    computer_saved_logins,
    computer_sessions,
)
from task_services.computer import ComputerServices
from task_services.platform import Conflict, NotFound, PlatformServices
from template.repository import policy_repository
from tests.computer_support import (  # noqa: F401
    computer_env,
    fixture_site,
    requires_chromium,
)

pytestmark = requires_chromium

V1 = "/api/v1/computer"
SECRET = "dung-mat-khau"
EMAIL = "an.nguyen@example.com"


def who(user: str) -> dict[str, str]:
    return {"X-Dev-User": user}


@contextlib.contextmanager
def serving(app):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, name="computer-api-test", daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn không khởi động"
        time.sleep(0.05)
    try:
        yield f"ws://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=15)


class World:
    def __init__(self, engine, client, ws_base, site):
        self.engine, self.client, self.ws_base, self.site = engine, client, ws_base, site
        self.sessions = ComputerSessions(engine, settings=computer_settings())
        self.leases = {}

    def open(self, user: str = MANAGER, agent: str = ORCH) -> str:
        run_id = f"run-api-{uuid.uuid4().hex[:8]}"
        lease = self.sessions.acquire(SessionKey(ORG, agent, user, "browser"), run_id=run_id)
        self.sessions.release(lease.session_id, run_id)
        self.leases[lease.session_id] = lease
        return lease.session_id

    def page(self, session_id: str, work):
        backend, handle, info = self.sessions.connect_info(session_id)
        url, headers = backend.cdp_endpoint(handle)
        with CDPConnection(url, headers) as conn:
            return work(BrowserDriver(conn, viewport=info.viewport, active_target=info.active_target_id))

    def go(self, session_id: str, path: str) -> None:
        self.page(session_id, lambda driver: driver.run("navigate", {"url": self.site.url + path}))

    def js(self, session_id: str, expression: str):
        def work(driver):
            _tab, sid = driver._active_sid({})
            result = driver._conn.call("Runtime.evaluate", {"expression": expression, "returnByValue": True},
                                       session_id=sid)
            return (result.get("result") or {}).get("value")
        return self.page(session_id, work)

    def ask_sign_in(self, session_id: str) -> str:
        return self.sessions.record_action(
            self.leases[session_id], run_id=None, call_id=f"call-{uuid.uuid4().hex[:6]}", member="request_sign_in",
            args={"reason": "Trang cần đăng nhập"}, classification="handoff", reason="agent_request",
            decision="pending", outcome=None, url=self.site.url + "/login", title="Đăng nhập", screenshot=None)

    def ticket(self, session_id: str, user: str = MANAGER) -> dict:
        response = self.client.post(f"{V1}/sessions/{session_id}/live-ticket", headers=who(user))
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def world(engine, computer_env, fixture_site, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(CONFIG))
    seed(engine)
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    with TestClient(app) as client, serving(app) as ws_base:
        world = World(engine, client, ws_base, fixture_site)
        try:
            yield world
        finally:
            for info in world.sessions.list_sessions(ORG):
                world.sessions.end(info.session_id, reason="test")


def receive_until(ws, predicate, *, limit: int = 60):
    """Tin kế tiếp thoả `predicate` (khung hình là bytes, còn lại JSON)."""
    for _ in range(limit):
        raw = ws.recv(timeout=10)
        message = raw if isinstance(raw, bytes) else json.loads(raw)
        if predicate(message):
            return message
    raise AssertionError("không nhận được tin mong đợi")


def is_state(**expected):
    return lambda m: isinstance(m, dict) and m.get("type") == "state" and all(m.get(k) == v for k, v in expected.items())


def test_session_routes_are_for_the_owner_and_admin_sees_org_sessions(world):
    session_id = world.open()
    client = world.client
    mine = client.get(f"{V1}/sessions", headers=who(MANAGER)).json()["items"]
    assert [s["session_id"] for s in mine] == [session_id]
    assert mine[0]["status"] == "ready" and mine[0]["controller"] == "agent" and mine[0]["kind"] == "browser"
    assert client.get(f"{V1}/sessions", headers=who(NO_ROLE)).json()["items"] == []
    hidden = client.get(f"{V1}/sessions/{session_id}", headers=who(NO_ROLE))
    assert hidden.status_code == 404 and hidden.json()["code"] == "computer_session_not_found"
    assert client.get(f"{V1}/sessions", params={"scope": "org"}, headers=who(NO_ROLE)).status_code == 403
    org = client.get(f"{V1}/sessions", params={"scope": "org"}, headers=who(ADMIN))
    assert org.status_code == 200 and session_id in [s["session_id"] for s in org.json()["items"]]
    # Admin xem trace nhưng không xem màn hình, không điều khiển phiên của người khác.
    assert client.get(f"{V1}/sessions/{session_id}/actions", headers=who(ADMIN)).status_code == 200
    assert client.get(f"{V1}/sessions/{session_id}/actions", headers=who(NO_ROLE)).status_code == 404
    assert client.post(f"{V1}/sessions/{session_id}/live-ticket", headers=who(ADMIN)).status_code == 404
    assert client.post(f"{V1}/sessions/{session_id}/control", json={"action": "take"},
                       headers=who(ADMIN)).status_code == 404
    # Tiếp quản và trả quyền (PC-2): theo trạng thái, gọi lại không đổi gì; trace ghi thao tác của người.
    for action, controller in (("take", "user"), ("take", "user"), ("return", "agent"), ("return", "agent")):
        response = client.post(f"{V1}/sessions/{session_id}/control", json={"action": action}, headers=who(MANAGER))
        assert response.status_code == 200 and response.json()["controller"] == controller, response.text
    rows = client.get(f"{V1}/sessions/{session_id}/actions", headers=who(MANAGER)).json()["items"]
    assert [(r["member"], r["actor"], r["classification"]) for r in rows] == [
        ("take_over", "user", "control"), ("take_over", "user", "control"), ("return_control", "user", "control")]
    assert client.post(f"{V1}/sessions/{session_id}/control", json={"action": "grab"},
                       headers=who(MANAGER)).status_code == 422


@pytest.mark.goal("G3")
def test_live_view_streams_frames_and_only_the_controller_types(world):
    session_id = world.open()
    world.go(session_id, "/contact")
    world.js(session_id, "document.querySelector('input[name=name]').focus()")
    ticket = world.ticket(session_id)
    assert ticket["expires_in"] == 60 and ticket["path"] == f"{V1}/sessions/{session_id}/live"
    with ws_connect(f"{world.ws_base}{ticket['path']}?ticket={ticket['ticket']}", proxy=None, open_timeout=10) as ws:
        seen = []
        receive_until(ws, lambda m: seen.append(m) or (any(isinstance(x, bytes) for x in seen)
                                                       and any(is_state(status="ready", controller="agent")(x)
                                                               for x in seen)))
        assert next(x for x in seen if isinstance(x, bytes))[:3] == b"\xff\xd8\xff"  # JPEG
        # Agent đang điều khiển: input của người bị bỏ, báo một lần.
        ws.send(json.dumps({"type": "text", "text": "Không được gõ"}))
        error = receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "error")
        assert error["code"] == "not_in_control"
        assert world.js(session_id, "document.querySelector('input[name=name]').value") == ""
        taken = world.client.post(f"{V1}/sessions/{session_id}/control", json={"action": "take"}, headers=who(MANAGER))
        assert taken.status_code == 200
        # Gõ ngay sau Tiếp quản, trước nhịp trạng thái kế: máy đọc lại trạng thái, không bỏ chữ.
        # Chữ đi bằng sự kiện `text` (gõ tiếng Việt như IME), phím điều khiển bằng sự kiện `key`.
        ws.send(json.dumps({"type": "text", "text": "Nguyễn Ann"}))
        ws.send(json.dumps({"type": "key", "action": "down", "key": "Backspace", "code": "Backspace"}))
        ws.send(json.dumps({"type": "key", "action": "up", "key": "Backspace", "code": "Backspace"}))
        ws.send("không phải json")  # bỏ qua, không đóng kết nối
        receive_until(ws, is_state(controller="user"))
        deadline = time.monotonic() + 10
        while world.js(session_id, "document.querySelector('input[name=name]').value") != "Nguyễn An":
            assert time.monotonic() < deadline, world.js(session_id, "document.querySelector('input[name=name]').value")
            time.sleep(0.1)
        # Tab chuyển đúng một ô (Họ tên → Email), như người nhấn Tab.
        ws.send(json.dumps({"type": "key", "action": "down", "key": "Tab", "code": "Tab"}))
        ws.send(json.dumps({"type": "key", "action": "up", "key": "Tab", "code": "Tab"}))
        deadline = time.monotonic() + 10
        while world.js(session_id, "document.activeElement.name") != "email":
            assert time.monotonic() < deadline, world.js(session_id, "document.activeElement.name")
            time.sleep(0.1)
        # Người tự mở trang khác lúc tiếp quản: trạng thái live view theo trang đang hiện, không theo bước cuối của agent.
        world.js(session_id, "setTimeout(() => { location.href = '/search?q=live' }, 0)")
        receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "state"
                      and str(m.get("url", "")).endswith("/search?q=live") and m.get("title") == "Kết quả tìm kiếm")
        world.client.post(f"{V1}/sessions/{session_id}/control", json={"action": "return"}, headers=who(MANAGER))
        receive_until(ws, is_state(controller="agent"))
        world.client.post(f"{V1}/sessions/{session_id}/end", headers=who(MANAGER))
        receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "state" and m["status"] != "ready")
        with pytest.raises(ConnectionClosed) as closed:
            receive_until(ws, lambda m: False)
        assert closed.value.rcvd.code == 4404


@pytest.mark.goal("G3")
def test_live_view_waits_while_the_computer_is_starting(world):
    # Người mở khung lúc agent vừa gọi máy (phiên còn `starting`): live view báo "đang khởi động" rồi chiếu khi máy sẵn
    # sàng, không đóng 4404 như phiên đã mất.
    session_id = world.open()
    ticket = world.ticket(session_id)
    with world.engine.begin() as conn:
        conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id)
                     .values(status="starting"))
    with ws_connect(f"{world.ws_base}{ticket['path']}?ticket={ticket['ticket']}", proxy=None, open_timeout=10) as ws:
        receive_until(ws, is_state(status="starting"))
        with world.engine.begin() as conn:
            conn.execute(update(computer_sessions).where(computer_sessions.c.session_id == session_id)
                         .values(status="ready"))
        assert receive_until(ws, lambda m: isinstance(m, bytes))[:3] == b"\xff\xd8\xff"


@pytest.mark.parametrize("case", ["garbage", "other_session"])
@pytest.mark.goal("G3")
def test_live_view_rejects_bad_tickets(world, case):
    session_id = world.open()
    ticket = world.ticket(session_id)["ticket"]
    path = f"{V1}/sessions/{session_id}/live"
    if case == "garbage":
        ticket = "x" * 40
    else:
        path = f"{V1}/sessions/cs_{'1' * 32}/live"
    with ws_connect(f"{world.ws_base}{path}?ticket={ticket}", proxy=None, open_timeout=10) as ws, \
            pytest.raises(ConnectionClosed) as closed:
        ws.recv(timeout=10)
    assert closed.value.rcvd.code == 4401


def test_live_view_rejects_a_foreign_origin(world):
    session_id = world.open()
    ticket = world.ticket(session_id)
    url = f"{world.ws_base}{ticket['path']}?ticket={ticket['ticket']}"
    with ws_connect(url, proxy=None, open_timeout=10, origin="https://evil.example") as ws, \
            pytest.raises(ConnectionClosed) as closed:
        ws.recv(timeout=10)
    assert closed.value.rcvd.code == 4403
    host = world.ws_base.split("://", 1)[1]
    with ws_connect(url, proxy=None, open_timeout=10, origin=f"http://{host}") as ws:
        assert ws.recv(timeout=10)  # cùng host: được xem


@pytest.mark.goal("G1", "G3")
def test_private_sign_in_fills_the_page_and_values_stay_out_of_trace_audit_and_logs(world, caplog):
    caplog.set_level(logging.DEBUG)
    session_id = world.open()
    client = world.client
    world.go(session_id, "/login")
    fields_url = f"{V1}/sessions/{session_id}/sign-in/fields"
    refused = client.post(fields_url, headers=who(MANAGER))
    assert refused.status_code == 409 and refused.json()["code"] == "no_sign_in_request"
    world.ask_sign_in(session_id)
    assert client.post(fields_url, headers=who(NO_ROLE)).status_code == 404
    page = client.post(fields_url, headers=who(MANAGER)).json()
    assert page["origin"] == world.site.url and page["saved_logins"] == []
    kinds = {f["kind"]: f for f in page["fields"]}
    assert set(kinds) == {"username", "password"}
    assert kinds["username"]["label"] == "Email" and kinds["password"]["label"] == "Mật khẩu"
    values = {kinds["username"]["field_id"]: EMAIL, kinds["password"]["field_id"]: SECRET}
    stale = client.post(f"{V1}/sessions/{session_id}/sign-in", headers=who(MANAGER),
                        json={"origin": "https://other.example", "values": values})
    assert stale.status_code == 409 and stale.json()["code"] == "page_changed"
    assert client.post(f"{V1}/sessions/{session_id}/sign-in", headers=who(NO_ROLE),
                       json={"origin": page["origin"], "values": values}).status_code == 404
    signed = client.post(f"{V1}/sessions/{session_id}/sign-in", headers=who(MANAGER),
                         json={"origin": page["origin"], "values": values, "submit": True, "save": True})
    assert signed.status_code == 200, signed.text
    receipt = signed.json()
    assert receipt["filled"] == 2 and receipt["submitted"] is True
    assert receipt["saved_login"]["username_hint"] == "an•••@example.com"
    assert receipt["saved_login"]["origin"] == world.site.url
    assert [post.form.get("password") for post in world.site.posts("/login")] == [SECRET]
    assert "Xin chào" in world.js(session_id, "document.body.innerText")

    # Lần sau: mật khẩu đã lưu chỉ hiện cho đúng origin, chỉ điền khi người chọn.
    world.go(session_id, "/login")
    again = client.post(fields_url, headers=who(MANAGER)).json()
    assert [login["login_id"] for login in again["saved_logins"]] == [receipt["saved_login"]["login_id"]]
    login_id = receipt["saved_login"]["login_id"]
    assert client.post(f"{V1}/sessions/{session_id}/sign-in/saved", headers=who(NO_ROLE),
                       json={"login_id": login_id}).status_code == 404
    reused = client.post(f"{V1}/sessions/{session_id}/sign-in/saved", headers=who(MANAGER),
                         json={"login_id": login_id})
    assert reused.status_code == 200 and reused.json()["filled"] == 2, reused.text
    assert [post.form.get("password") for post in world.site.posts("/login")] == [SECRET, SECRET]

    # Giá trị không nằm ở đâu ngoài bản mã: trace, audit, response liệt kê, log.
    with world.engine.connect() as conn:
        trace = conn.execute(select(computer_actions).where(computer_actions.c.session_id == session_id)
                             .order_by(computer_actions.c.created_seq)).all()
        audit = conn.execute(select(audit_events).where(audit_events.c.org_id == ORG)).all()
        sealed = conn.execute(select(computer_saved_logins.c.sealed).where(
            computer_saved_logins.c.login_id == login_id)).scalar_one()
    sign_ins = [row for row in trace if row.member == "sign_in"]
    assert [(row.actor, row.classification, row.args) for row in sign_ins] == [
        ("user", "control", {"how": "private", "fields": 2, "submitted": True}),
        ("user", "control", {"how": "saved", "fields": 2, "submitted": True})]
    for text in ([str(tuple(row)) for row in trace] + [str(tuple(row)) for row in audit] + [str(sealed), caplog.text,
                 client.get(f"{V1}/saved-logins", headers=who(MANAGER)).text,
                 client.get(f"{V1}/sessions/{session_id}/actions", headers=who(MANAGER)).text]):
        assert SECRET not in text and EMAIL not in text
    events = {row.event for row in audit if row.resource_id in (session_id, login_id)}
    assert {"computer.sign_in", "computer.saved_login_saved", "computer.saved_login_used"} <= events

    assert len(client.get(f"{V1}/saved-logins", headers=who(MANAGER)).json()["items"]) == 1
    assert client.get(f"{V1}/saved-logins", headers=who(NO_ROLE)).json()["items"] == []
    assert client.delete(f"{V1}/saved-logins/{login_id}", headers=who(NO_ROLE)).status_code == 404
    assert client.delete(f"{V1}/saved-logins/{login_id}", headers=who(MANAGER)).json() == {"deleted": True}
    assert client.get(f"{V1}/saved-logins", headers=who(MANAGER)).json()["items"] == []


@pytest.mark.goal("G5")
def test_network_policy_is_versioned_and_resets_end_sessions(world):
    client = world.client
    assert client.get(f"{V1}/policy", headers=who(MANAGER)).status_code == 403
    current = client.get(f"{V1}/policy", headers=who(ADMIN)).json()
    assert current["mode"] == "allow_all" and current["deny"] == [] and isinstance(current["deployment_deny"], list)
    saved = client.put(f"{V1}/policy", headers=who(ADMIN), json={
        "mode": "allow_all", "deny": ["Evil.Example"], "ask": ["*.bank.example"], "expected_version": current["version"]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["deny"] == ["evil.example"] and saved.json()["version"] == current["version"] + 1
    conflict = client.put(f"{V1}/policy", headers=who(ADMIN), json={"mode": "allow_all",
                                                                   "expected_version": current["version"]})
    assert conflict.status_code == 409 and conflict.json()["code"] == "version_conflict"
    invalid = client.put(f"{V1}/policy", headers=who(ADMIN), json={"mode": "allowlist", "allow": ["10.0.0.1"],
                                                                  "expected_version": saved.json()["version"]})
    assert invalid.status_code == 422 and invalid.json()["code"] == "invalid_policy"

    # Chủ phiên đặt lại máy của chính mình (PC-8); admin kết thúc phiên và đặt lại máy của agent (AD-10).
    first = world.open()
    reset = client.post(f"{V1}/agents/{ORCH}/reset", headers=who(MANAGER), json={"logins": True})
    assert reset.status_code == 200 and reset.json()["sessions"] == 1, reset.text
    assert client.get(f"{V1}/sessions", headers=who(MANAGER)).json()["items"] == []
    assert world.sessions.session(first).status == "ended"
    second = world.open()
    ended = client.post(f"{V1}/sessions/{second}/end", headers=who(ADMIN))
    assert ended.status_code == 200 and ended.json()["ended"] is True
    assert ended.json()["session"]["status"] == "ended" and ended.json()["session"]["end_reason"] == "user_ended"
    world.open()
    admin = client.post(f"{V1}/admin/reset", headers=who(ADMIN), json={"agent_id": ORCH, "principal_id": MANAGER})
    assert admin.status_code == 200 and admin.json()["sessions"] == 1 and admin.json()["profiles"] >= 1
    assert client.post(f"{V1}/admin/reset", headers=who(MANAGER), json={"agent_id": ORCH}).status_code == 403


def test_citation_of_a_read_page_opens_the_stored_text(world):
    """Nguồn `browser:<action_id>` của citation (Spec 170 §7): source viewer trình bày đúng nội dung đã trả model."""
    session_id = world.open()
    action_id = world.sessions.record_action(
        world.leases[session_id], run_id=None, call_id="call-read", member="read_page", args={}, classification="read",
        reason=None, decision="allowed", outcome="ok", url=world.site.url + "/", title="Cửa hàng", screenshot=None)
    world.sessions.attach_evidence(ORG, action_id, "Giá áo: 120.000đ", "sha256:abc")
    computer = ComputerServices(world.client.app.state.services)
    viewer = SimpleNamespace(org_id=ORG)
    source = computer.source(viewer, f"browser:{action_id}", ("browser", action_id), "sha256:abc")
    assert source["body"] == "Giá áo: 120.000đ" and source["title"] == "Cửa hàng" and source["kind"] == "tool"
    assert source["source_ref"]["source_id"] == f"browser:{action_id}" and source["source_ref"]["provider"] == "computer"
    with pytest.raises(Conflict):
        computer.source(viewer, f"browser:{action_id}", ("browser", action_id), "sha256:other")
    with pytest.raises(NotFound):
        computer.source(viewer, "browser:ca_" + "0" * 32, ("browser", "ca_" + "0" * 32), "sha256:abc")
    with pytest.raises(NotFound):  # org khác không thấy
        computer.source(SimpleNamespace(org_id="org-other"), f"browser:{action_id}", ("browser", action_id),
                        "sha256:abc")
