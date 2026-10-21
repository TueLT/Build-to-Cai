"""Executor của tool `browser` trên Chromium thật + PostgreSQL (Spec 170 §5, Spec 172 §1–§7; G1, G4, G5).

Site fixture trên loopback (`tests.computer_support`); phiên mở bằng backend local thật. Bỏ qua khi máy không có
Chromium.
"""

import re
import uuid

import pytest
from sqlalchemy import insert, select

from computer.executor import ComputerCall, ComputerExecutor, ComputerFiles
from computer.service import ComputerSessions, SessionKey
from computer.settings import ComputerSettings
from persistence.blobs import LocalBlobStore
from persistence.schema import computer_actions, execution_scopes, principals, runs
from tests.computer_support import computer_env, fixture_site, requires_chromium  # noqa: F401

pytestmark = requires_chromium


class MemoryFiles(ComputerFiles):
    def __init__(self) -> None:
        self.saved: list[dict] = []
        self.available = {"ghi-chu.txt": ("text/plain", "xin chào".encode())}

    def read(self, call, name, *, limit):
        if name not in self.available:
            raise LookupError(name)
        mime, content = self.available[name]
        return name, mime, content

    def save(self, call, name, mime, content, *, origin):
        item = {"file_id": f"cf_{len(self.saved) + 1}", "name": name, "mime": mime, "size": len(content),
                "content": content, "origin": origin}
        self.saved.append(item)
        return item


@pytest.fixture
def setup(engine, computer_env, tmp_path):  # noqa: F811
    org = f"org-ce-{uuid.uuid4().hex[:8]}"
    run_id = f"run-ce-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(principals).values(org_id=org, principal_id="u-an", kind="user", display_name="An"))
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-{run_id}", org_id=org, initiator_user_id="u-an"))
        conn.execute(insert(runs).values(run_id=run_id, org_id=org, initiator_id="u-an", agent_id="agent-web",
                                         execution_scope_ref=f"scope-{run_id}", objective="việc web", status="running"))
    sessions = ComputerSessions(engine, settings=ComputerSettings(allow_loopback=True, busy_wait_seconds=0),
                                blobs=LocalBlobStore(tmp_path / "blobs"))
    files = MemoryFiles()
    executor = ComputerExecutor(sessions, files=files)
    key = SessionKey(org, "agent-web", "u-an", "browser")
    calls = iter(range(1000))

    def call(member, **args):
        return executor.run(ComputerCall(tool="browser", member=member, args=args, call_id=f"c{next(calls)}",
                                         run_id=run_id, key=key))

    yield sessions, executor, files, call, key, run_id
    for info in sessions.list_sessions(org):
        sessions.end(info.session_id, reason="test")


def _ref(page_text: str, pattern: str) -> str:
    for line in page_text.splitlines():
        if re.search(pattern, line):
            match = re.search(r"\[(ref_\d+)\]", line)
            if match:
                return match.group(1)
    raise AssertionError(f"không thấy {pattern!r} trong:\n{page_text}")


@pytest.mark.goal("G4")
def test_submit_waits_for_approval_then_runs_exactly_once(setup, fixture_site, engine):  # noqa: F811
    sessions, executor, _files, call, key, run_id = setup
    assert call("navigate", url=fixture_site.url + "/contact").status == "ok"
    page = call("read_page").text
    name = _ref(page, r'textbox "Họ tên')
    assert call("left_click", target={"type": "ref", "ref": name}).status == "ok"
    assert call("type", text="Nguyễn Văn Á").status == "ok"
    send = _ref(page, r'button "Gửi"')
    asked = call("left_click", target={"type": "ref", "ref": send})
    assert asked.status == "approval" and asked.approval["reason"] == "form_submit"
    assert asked.approval["target_name"] == "Gửi" and asked.approval["highlight"]["width"] > 0
    assert not fixture_site.posts("/contact")  # chưa duyệt → chưa gửi
    pending = sessions.action(asked.action_id)
    assert pending["decision"] == "pending" and pending["has_screenshot"]
    # Model không tự đặt được approval: args khác → không chạy.
    forged = executor.run(ComputerCall(tool="browser", member="left_click", args={"target": {"type": "ref",
                                                                                            "ref": "ref_999"}},
                                       call_id="forged", run_id=run_id, key=key), approval=asked.approval)
    assert forged.status == "error" and not fixture_site.posts("/contact")
    done = executor.run(ComputerCall(tool="browser", member="left_click", args={"target": {"type": "ref", "ref": send}},
                                     call_id="c-approved", run_id=run_id, key=key), approval=asked.approval)
    assert done.status == "ok", done.text
    assert len(fixture_site.posts("/contact")) == 1
    assert sessions.action(asked.action_id)["decision"] == "approved"
    # Duyệt chạy đúng một lần: dùng lại approval → không có dòng pending khớp.
    again = executor.run(ComputerCall(tool="browser", member="left_click", args={"target": {"type": "ref", "ref": send}},
                                      call_id="c-replay", run_id=run_id, key=key), approval=asked.approval)
    assert again.status == "error" and len(fixture_site.posts("/contact")) == 1
    trace = sessions.run_actions(key.org_id, run_id)
    assert [row["member"] for row in trace][:4] == ["navigate", "read_page", "left_click", "type"]
    assert all(row["has_screenshot"] for row in trace)
    assert {row["decision"] for row in trace} >= {"allowed", "approved"}


@pytest.mark.goal("G4")
def test_page_change_after_approval_blocks_the_action(setup, fixture_site):  # noqa: F811
    sessions, executor, _files, call, key, run_id = setup
    call("navigate", url=fixture_site.url + "/contact")
    send = _ref(call("read_page").text, r'button "Gửi"')
    asked = call("left_click", target={"type": "ref", "ref": send})
    assert asked.status == "approval"
    sessions.release(asked.session_id, run_id)
    call("navigate", url=fixture_site.url + "/")  # trang đổi trước khi người duyệt
    result = executor.run(ComputerCall(tool="browser", member="left_click", args={"target": {"type": "ref",
                                                                                            "ref": send}},
                                       call_id="late", run_id=run_id, key=key), approval=asked.approval)
    assert result.status == "error" and result.code == "page_changed"
    assert not fixture_site.posts("/contact")
    assert sessions.action(asked.action_id)["decision"] == "failed"


@pytest.mark.goal("G3")
def test_password_field_is_refused_and_sign_in_is_a_human_step(setup, fixture_site, engine):  # noqa: F811
    sessions, executor, _files, call, key, run_id = setup
    call("navigate", url=fixture_site.url + "/login")
    page = call("read_page").text
    password = _ref(page, r"textbox \"Mật khẩu")
    call("left_click", target={"type": "ref", "ref": password})
    refused = call("type", text="dung-mat-khau")
    assert refused.status == "error" and refused.code == "action_refused"
    assert "browser_request_sign_in" in refused.text
    typed = executor.run(ComputerCall(tool="browser", member="form_input",
                                      args={"target": {"type": "ref", "ref": password}, "value": "x"},
                                      call_id="fi", run_id=run_id, key=key))
    assert typed.code == "action_refused"
    trace = sessions.run_actions(key.org_id, run_id)
    assert all("dung-mat-khau" not in str(row["args"]) for row in trace)
    asked = call("request_sign_in", reason="cần xem đơn hàng", site="shop.test")
    assert asked.status == "human" and asked.approval["kind"] == "sign_in"
    assert asked.approval["origin"].startswith("http://127.0.0.1")
    done = executor.run(ComputerCall(tool="browser", member="request_sign_in",
                                     args={"reason": "cần xem đơn hàng", "site": "shop.test"}, call_id="si",
                                     run_id=run_id, key=key), approval=asked.approval)
    assert done.status == "ok" and "đăng nhập" in done.text
    assert not fixture_site.posts("/login")


@pytest.mark.goal("G5")
def test_domain_policy_blocks_navigation_and_ask_needs_approval(setup, fixture_site):  # noqa: F811
    sessions, executor, _files, call, key, run_id = setup
    sessions.set_policy(key.org_id, {"mode": "allowlist", "allow": ["shop.test"], "ask": []}, actor_id="u-an")
    blocked = call("navigate", url="https://attacker.test/?q=canary")
    assert blocked.status == "error" and blocked.code == "navigation_blocked"
    private = call("navigate", url="http://169.254.169.254/latest/meta-data/")
    assert private.code == "navigation_blocked"
    bad = call("navigate", url="javascript:alert(1)")
    assert bad.code == "bad_input"
    sessions.set_policy(key.org_id, {"mode": "allow_all", "ask": ["shop.localhost"]}, actor_id="u-an")
    local = fixture_site.url.replace("127.0.0.1", "shop.localhost")
    asked = call("navigate", url=local + "/")
    assert asked.status == "approval" and asked.approval["reason"] == "domain_ask"
    assert asked.approval["domain"] == "shop.localhost"
    done = executor.run(ComputerCall(tool="browser", member="navigate", args={"url": local + "/"}, call_id="nav-ok",
                                     run_id=run_id, key=key), approval=asked.approval)
    assert done.status == "ok", done.text
    # Trên domain `ask`, bấm/gõ của agent cũng cần duyệt.
    link = _ref(call("read_page").text, r'link "Liên hệ"')
    assert call("left_click", target={"type": "ref", "ref": link}).status == "approval"


def test_downloads_land_in_conversation_files_and_upload_needs_approval(setup, fixture_site):  # noqa: F811
    sessions, executor, files, call, key, run_id = setup
    call("navigate", url=fixture_site.url + "/")
    link = _ref(call("read_page").text, r'link "Tải báo cáo"')
    clicked = call("left_click", target={"type": "ref", "ref": link})
    waited = call("wait", duration=1)
    saved = [item for item in files.saved if item["name"] == "bao-cao.csv"]
    assert len(saved) == 1 and saved[0]["content"].startswith("ngày,doanh thu".encode())
    assert saved[0]["origin"] == "computer_download"
    assert any("Đã tải bao-cao.csv" in result.text for result in (clicked, waited))
    call("navigate", url=fixture_site.url + "/upload")
    page = call("read_page").text
    field = _ref(page, r"button \"Tệp|Choose File|Chọn tệp|textbox \"Tệp")
    asked = call("file_upload", target={"type": "ref", "ref": field}, files=["ghi-chu.txt"])
    assert asked.status == "approval" and asked.approval["reason"] == "file_upload"
    done = executor.run(ComputerCall(tool="browser", member="file_upload",
                                     args={"target": {"type": "ref", "ref": field}, "files": ["ghi-chu.txt"]},
                                     call_id="up", run_id=run_id, key=key), approval=asked.approval)
    assert done.status == "ok", done.text


@pytest.mark.goal("G1", "G4")
def test_screenshot_returns_image_and_profile_survives_session_end(setup, fixture_site):  # noqa: F811
    sessions, executor, _files, call, key, run_id = setup
    call("navigate", url=fixture_site.url + "/")
    shot = call("screenshot")
    assert shot.images and shot.images[0][:2] == b"\xff\xd8"
    info = sessions.live_session(key)
    assert info.current_url.startswith(fixture_site.url)
    assert sessions.end(info.session_id, reason="test")
    reopened = call("navigate", url=fixture_site.url + "/account")
    assert reopened.status == "ok"
    assert "Phiên trước đã kết thúc" in reopened.text
