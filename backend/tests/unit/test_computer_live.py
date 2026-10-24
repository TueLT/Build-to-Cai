"""Live view (Spec 171 §2): kiểm input của người, giới hạn người xem, vé websocket. Không cần DB hay trình duyệt."""

import base64
import json
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from computer import live
from computer.live import ViewerLimit, parse_input, viewer_slot
from computer.service import SessionInfo
from task_services import computer as computer_services
from task_services.computer import ComputerServices
from task_services.platform import Denied

SESSION = "cs_" + "a" * 32


def test_parse_input_validates_and_clamps():
    viewport = (1280, 800)
    click = parse_input(json.dumps({"type": "mouse", "action": "down", "x": 5000, "y": -3, "button": "left",
                                    "clicks": 9, "ctrl": 1}), viewport)
    assert click == {"type": "mouse", "action": "down", "x": 1279, "y": 0, "button": "left", "clicks": 3,
                     "dx": 0.0, "dy": 0.0, "ctrl": True, "alt": False, "shift": False, "meta": False}
    assert parse_input(json.dumps({"type": "key", "action": "down", "key": "Enter", "code": "Enter"}), viewport)
    assert parse_input(json.dumps({"type": "text", "text": "Đà Nẵng"}), viewport) == {"type": "text", "text": "Đà Nẵng"}
    for bad in ({"type": "mouse", "action": "drag", "x": 1, "y": 1}, {"type": "mouse", "action": "down", "x": "a",
                "y": 1}, {"type": "mouse", "action": "down", "x": 1, "y": 1, "button": "back"},
                {"type": "key", "action": "press", "key": "a"}, {"type": "key", "action": "down", "key": "x" * 40},
                {"type": "text", "text": ""}, {"type": "text", "text": "x" * (live.MAX_TEXT + 1)},
                {"type": "script", "code": "rm"}, ["not", "an", "object"]):
        assert parse_input(json.dumps(bad), viewport) is None, bad
    assert parse_input("không phải json", viewport) is None
    assert parse_input("x" * 9000, viewport) is None


def test_viewer_slot_limits_viewers_per_session():
    with viewer_slot(SESSION, limit=2), viewer_slot(SESSION, limit=2):
        with pytest.raises(ViewerLimit):
            with viewer_slot(SESSION, limit=2):
                pass
        with viewer_slot("cs_" + "b" * 32, limit=2):  # phiên khác không bị tính
            pass
    with viewer_slot(SESSION, limit=1):  # trả chỗ khi người xem rời
        pass
    assert SESSION not in live._viewers


def _info(**changes) -> SessionInfo:
    now = datetime.now(UTC)
    values = dict(session_id=SESSION, org_id="org-a", agent_id="agent", principal_id="u-an", kind="browser",
                  backend="local", status="ready", controller="agent", controller_principal_id=None,
                  control_since=None, current_url=None, current_title=None, viewport=(1280, 800), blocked_hosts={},
                  created_at=now, last_active_at=now, expires_at=now, ended_at=None, end_reason=None,
                  driver_run_id=None, hold_until=None)
    return SessionInfo(**{**values, **changes})


class Sessions:
    def __init__(self, info: SessionInfo) -> None:
        self.info = info

    def session(self, session_id: str):
        return self.info if session_id == self.info.session_id else None


class Platform:
    def viewer(self, caller):
        return SimpleNamespace(org_id="org-a", initiator_user_id=caller)

    def authorize(self, *args, **kwargs):
        return None


@pytest.fixture
def services(monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", base64.b64encode(os.urandom(32)).decode())
    sessions = Sessions(_info())
    return ComputerServices(Platform(), sessions=sessions), sessions


@pytest.mark.goal("G3")
def test_live_ticket_is_bound_to_session_person_org_and_time(services, monkeypatch):
    computer, sessions = services
    ticket = computer.live_ticket("u-an", SESSION)["ticket"]
    grant = computer.open_live(SESSION, ticket, cookie_principal=None)
    assert grant.principal_id == "u-an" and grant.session.session_id == SESSION
    assert computer.open_live(SESSION, ticket, cookie_principal="u-an").principal_id == "u-an"
    with pytest.raises(Denied):  # cookie của người khác trên cùng trình duyệt
        computer.open_live(SESSION, ticket, cookie_principal="u-binh")
    with pytest.raises(Denied):  # vé của phiên khác
        computer.open_live("cs_" + "b" * 32, ticket, cookie_principal=None)
    with pytest.raises(Denied):
        computer.open_live(SESSION, ticket[:-4] + "AAAA", cookie_principal=None)
    sessions.info = _info(principal_id="u-binh")  # phiên đổi chủ (không xảy ra, nhưng vé không theo)
    with pytest.raises(Denied):
        computer.open_live(SESSION, ticket, cookie_principal=None)
    sessions.info = _info()
    real_time = computer_services.time.time
    monkeypatch.setattr(computer_services.time, "time", lambda: real_time() + computer_services.LIVE_TICKET_SECONDS + 1)
    with pytest.raises(Denied):  # hết hạn
        computer.open_live(SESSION, ticket, cookie_principal=None)


def test_live_ticket_needs_a_live_session(services):
    computer, sessions = services
    sessions.info = _info(status="ended")
    with pytest.raises(Exception) as ended:
        computer.live_ticket("u-an", SESSION)
    assert getattr(ended.value, "code", "") == "computer_session_lost"
    sessions.info = _info()
    with pytest.raises(Exception) as other:
        computer.live_ticket("u-binh", SESSION)  # không phải chủ phiên → che như không có
    assert getattr(other.value, "status_code", 0) == 404


@pytest.mark.goal("G3", "G4")
def test_trace_rows_show_page_and_element_but_never_typed_text():
    base = {"action_id": "ca_1", "session_id": SESSION, "run_id": None, "agent_id": "agent-web", "classification": "interact",
            "reason": "input", "decision": "allowed", "outcome": "ok", "url": "https://shop.example/contact", "title": "Liên hệ",
            "has_screenshot": True, "actor": "agent", "started_at": datetime.now(UTC), "duration_ms": 5, "seq": 1}
    typed = computer_services._action_view({**base, "member": "type",
                                            "args": {"text": "địa chỉ nhà riêng", "ref_name": "Địa chỉ", "target": {}}})
    assert typed["args"] == {"ref_name": "Địa chỉ"}
    opened = computer_services._action_view({**base, "member": "navigate", "args": {"url": "https://shop.example/"}})
    assert opened["args"] == {"url": "https://shop.example/"}
    keys = computer_services._action_view({**base, "member": "key", "args": {"text": "ctrl+a"}})
    assert keys["args"] == {"text": "ctrl+a"}
