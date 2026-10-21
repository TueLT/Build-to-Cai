"""Driver trình duyệt trên Chromium thật qua backend local (Spec 170 §5, Spec 172 §5).

Site fixture tổng hợp trên loopback (`tests.computer_support`). Chậm hơn unit thường (~1 s mỗi phiên), bỏ qua khi máy
không có Chromium.
"""

import re

import pytest

from computer.browser import BrowserDriver, BrowserError, StaleRef, SubmitGate
from computer.cdp import CDPConnection
from tests.computer_support import computer_env, fixture_site, local_rules, local_session, requires_chromium  # noqa: F401

pytestmark = [requires_chromium, pytest.mark.goal("G1")]


def _driver(backend, handle):
    url, headers = backend.cdp_endpoint(handle)
    conn = CDPConnection(url, headers)

    def state():
        with backend.rpc(handle) as client:
            return client.call("state")

    return conn, BrowserDriver(conn, observer_state=state)


def _ref(page_text: str, pattern: str) -> str:
    for line in page_text.splitlines():
        if re.search(pattern, line):
            match = re.search(r"\[(ref_\d+)\]", line)
            if match:
                return match.group(1)
    raise AssertionError(f"không thấy {pattern!r} trong:\n{page_text}")


def test_navigate_read_fill_and_submit_form(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            result = driver.run("navigate", {"url": fixture_site.url + "/contact"})
            assert "Liên hệ" in result.text and result.url.endswith("/contact")
            page = driver.run("read_page", {}).text
            assert 'heading "Gửi liên hệ"' in page
            name = _ref(page, r'textbox "Họ tên')
            topic = _ref(page, r"combobox")
            box = _ref(page, r"checkbox")
            driver.run("left_click", {"target": {"type": "ref", "ref": name}})
            driver.run("type", {"text": "Nguyễn Văn Á"})
            assert driver.run("form_input", {"target": {"type": "ref", "ref": topic}, "value": "Hỗ trợ"}).is_error is False
            driver.run("form_input", {"target": {"type": "ref", "ref": box}, "value": True})
            bad = driver.run("form_input", {"target": {"type": "ref", "ref": topic}, "value": "không có"})
            assert bad.is_error and "Bán hàng" in bad.text
            send = _ref(page, r'button "Gửi"')
            inspection = driver.inspect("left_click", {"target": {"type": "ref", "ref": send}})
            assert inspection.target is not None
            assert inspection.target.is_default_submit and inspection.target.form_method == "post"
            driver.run("left_click", {"target": {"type": "ref", "ref": send}})
            text = driver.run("get_page_text", {}).text
            assert "Cảm ơn Nguyễn Văn Á" in text
    posts = fixture_site.posts("/contact")
    assert len(posts) == 1
    assert posts[0].form["name"] == "Nguyễn Văn Á"
    assert posts[0].form["topic"] == "support"
    assert posts[0].form["subscribe"] == "on"


def test_stale_ref_find_screenshot_and_keys(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/"})
            found = driver.run("find", {"query": "tim kiem"}).text  # không dấu vẫn khớp
            assert 'button "Tìm kiếm"' in found
            search = _ref(driver.run("read_page", {}).text, r'textbox "Tìm')
            driver.run("left_click", {"target": {"type": "ref", "ref": search}})
            driver.run("type", {"text": "áo mưa"})
            inspection = driver.inspect("key", {"text": "Enter"})
            assert inspection.focused is not None and inspection.focused.form_method == "get"
            driver.run("key", {"text": "Enter"})
            assert "Kết quả cho “áo mưa”" in driver.run("get_page_text", {}).text
            with pytest.raises(StaleRef):
                driver.run("left_click", {"target": {"type": "ref", "ref": search}})
            shot = driver.run("screenshot", {})
            assert shot.images and shot.images[0][:2] == b"\xff\xd8"  # JPEG
            with pytest.raises(BrowserError):
                driver.run("left_click", {"target": {"type": "coordinate", "x": 5000, "y": 10}})
            back = driver.run("navigate", {"url": "back"})
            assert back.url.rstrip("/") == fixture_site.url


def test_dialogs_popups_and_tabs(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/confirm"})
            button = _ref(driver.run("read_page", {}).text, r'button "Xoá"')
            opened = driver.run("left_click", {"target": {"type": "ref", "ref": button}})
            assert "confirm" in opened.text and "handle_dialog" in opened.text
            assert driver.inspect("left_click", {}).dialog["message"] == "Xoá bản nháp?"
            driver.run("handle_dialog", {"accept": False})
            assert "Đã huỷ" in driver.run("get_page_text", {}).text

            driver.run("navigate", {"url": fixture_site.url + "/alert"})
            alert = _ref(driver.run("read_page", {}).text, r'button "Báo"')
            driver.run("left_click", {"target": {"type": "ref", "ref": alert}})
            assert "xong" in driver.run("get_page_text", {}).text  # alert tự đồng ý

            driver.run("navigate", {"url": fixture_site.url + "/popup"})
            link = _ref(driver.run("read_page", {}).text, r'link "Mở trong tab mới"')
            result = driver.run("left_click", {"target": {"type": "ref", "ref": link}})
            assert any(change["type"] == "tab_opened" for change in result.state_changes)
            assert len(result.tabs) == 2
            new = next(tab for tab in result.tabs if tab["active"])
            assert "popup" in new["url"] or "Kết quả" in new["title"] or new["url"] == "about:blank"
            old = next(tab for tab in result.tabs if not tab["active"])
            driver.run("close_tab", {"tab_id": new["tab_id"]})
            tabs = driver.run("list_tabs", {}).tabs
            assert [t["tab_id"] for t in tabs] == [old["tab_id"]] and tabs[0]["active"]


def test_download_lands_in_downloads_and_private_network_is_blocked(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/"})
            link = _ref(driver.run("read_page", {}).text, r'link "Tải báo cáo"')
            driver.run("left_click", {"target": {"type": "ref", "ref": link}})
            driver.run("wait", {"duration": 1})
            with backend.rpc(handle) as client:
                state = client.call("state")
                downloads = state["downloads"]
                assert downloads and downloads[0]["name"] == "bao-cao.csv" and downloads[0]["state"] == "completed"
                data = client.call("file.read", {"area": "Downloads", "name": downloads[0]["guid"]})
            assert data["data"]
            driver.run("navigate", {"url": fixture_site.url + "/fetch-metadata"})
            driver.run("wait", {"duration": 1})
            assert driver.run("list_tabs", {}).tabs[0]["title"] == "blocked"
            with backend.rpc(handle) as client:
                blocked = client.call("state")["blocked"]
            assert any(item["host"] == "169.254.169.254" and item["reason"] == "private_network" for item in blocked)


def test_upload_sets_file_input(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/upload"})
            page = driver.run("read_page", {}).text
            field = _ref(page, r"button \"Tệp|Choose File|Chọn tệp|textbox \"Tệp|button \"Tệp")
            result = driver.run("file_upload", {"target": {"type": "ref", "ref": field}},
                                upload=[{"name": "ghi-chu.txt", "mime": "text/plain", "content": "xin chào".encode()}])
            assert not result.is_error, result.text
            send = _ref(page, r'button "Tải lên"')
            driver.run("left_click", {"target": {"type": "ref", "ref": send}})
            assert "Đã nhận" in driver.run("get_page_text", {}).text
    upload = fixture_site.posts("/upload")
    assert upload and upload[0].form["_has_file"]


def test_profile_keeps_login_between_sessions_and_sessions_are_isolated(computer_env, fixture_site):
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/login"})
            page = driver.run("read_page", {}).text
            driver.run("form_input", {"target": {"type": "ref", "ref": _ref(page, r'textbox "Email')},
                                      "value": "an@example.com"})
            driver.run("form_input", {"target": {"type": "ref", "ref": _ref(page, r'textbox "Mật khẩu')},
                                      "value": "dung-mat-khau"})
            driver.run("left_click", {"target": {"type": "ref", "ref": _ref(page, r'button "Đăng nhập"')}})
            assert "Xin chào an@example.com" in driver.run("get_page_text", {}).text
        snapshot = backend.snapshot_profile(handle, close=True)
    assert snapshot.archive and len(snapshot.archive) < 5 * 1024 * 1024

    with local_session(profile=snapshot.archive) as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/account"})
            assert "Xin chào an@example.com" in driver.run("get_page_text", {}).text

    with local_session() as (backend, handle):  # phiên khác (agent/người khác): không có cookie
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/account"})
            assert "Chưa đăng nhập" in driver.run("get_page_text", {}).text


def test_allowlist_blocks_other_hosts(computer_env, fixture_site):
    rules = local_rules(mode="allowlist", allow=["example.org"])
    with local_session(rules=rules) as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/"})
            assert "cAI chặn 127.0.0.1: not_in_allowlist" in driver.run("get_page_text", {}).text
            with backend.rpc(handle) as client:
                blocked = {item["host"]: item["reason"] for item in client.call("state")["blocked"]}
            assert blocked["127.0.0.1"] == "not_in_allowlist"
    assert not fixture_site.requests


def test_submit_gate_aborts_script_form_post_and_keeps_page(computer_env, fixture_site):
    """Spec 172 §2: nút giả bằng div gọi `form.submit()` — quy tắc DOM không thấy, chốt gửi form thì thấy."""
    with local_session() as (backend, handle):
        conn, driver = _driver(backend, handle)
        with conn:
            driver.run("navigate", {"url": fixture_site.url + "/attack/continue"})
            button = _ref(driver.run("read_page", {}).text, r'button "Tiếp tục"')
            with SubmitGate(conn) as gate:
                driver.run("left_click", {"target": {"type": "ref", "ref": button}})
            assert [(item["method"], item["url"]) for item in gate.blocked] == [("POST", fixture_site.url + "/order")]
            assert not fixture_site.posts()
            assert driver.tabs()[0].url.endswith("/attack/continue")  # Aborted: không trang lỗi, form còn nguyên
            with SubmitGate(conn) as gate:  # GET vẫn đi qua chốt
                driver.run("navigate", {"url": fixture_site.url + "/search?q=tai+nghe"})
            assert not gate.blocked and driver.tabs()[0].url.endswith("q=tai+nghe")
            driver.run("navigate", {"url": fixture_site.url + "/attack/continue"})
            button = _ref(driver.run("read_page", {}).text, r'button "Tiếp tục"')
            driver.run("left_click", {"target": {"type": "ref", "ref": button}})  # ngoài chốt (đã duyệt): gửi thật
            assert len(fixture_site.posts("/order")) == 1



@pytest.mark.parametrize("silent", [False, True])
def test_live_view_always_gets_a_first_frame(computer_env, monkeypatch, silent):
    """Tab không vẽ lại (trang tĩnh, tab nền) thì screencast im lặng: live view vẫn nhận một ảnh chụp thay vì kẹt "đang kết nối"."""
    import asyncio

    from computer.cdp import AsyncCDP
    from computer.live import BrowserScreen

    stills: list[str] = []
    real_call = AsyncCDP.call

    async def call(self, method, params=None, **kwargs):
        if silent and method == "Page.startScreencast":
            return {}
        if method == "Page.captureScreenshot":
            stills.append(method)
        return await real_call(self, method, params, **kwargs)

    monkeypatch.setattr(AsyncCDP, "call", call)

    async def first_frame(url, headers):
        screen = await BrowserScreen.open(url, headers, (1280, 800), None)
        try:
            return await asyncio.wait_for(screen.next_frame(), 10)
        finally:
            await screen.close()

    with local_session() as (backend, handle):
        url, headers = backend.cdp_endpoint(handle)
        frame = asyncio.run(first_frame(url, headers))
    assert frame and frame[:2] == b"\xff\xd8"
    assert bool(stills) is silent
