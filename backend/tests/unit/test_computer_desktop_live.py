"""Desktop thật (Xvfb + openbox + l3afpad + Chromium) qua backend local (Spec 170 §6, G2).

Bỏ qua khi máy thiếu Xvfb, openbox, xdotool, ImageMagick, l3afpad hoặc bubblewrap.
"""

import asyncio
import time

import pytest

from computer.cdp import CDPConnection
from computer.classify import CONSEQUENTIAL, INTERACT, classify_browser, classify_desktop_app
from computer.desktop import DesktopDriver
from computer.live import DesktopScreen
from tests.computer_support import computer_env, fixture_site, local_session, requires_desktop  # noqa: F401

pytestmark = [requires_desktop, pytest.mark.goal("G2")]


def _wait(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError("hết thời gian chờ")


def test_text_editor_task_saves_a_document(computer_env):
    with local_session("desktop") as (backend, handle):
        with backend.rpc(handle) as client:
            driver = DesktopDriver(client)
            first = driver.screenshot()
            assert first[:2] == b"\xff\xd8"
            driver.run("key", {"text": "super+e"})  # openbox: mở trình soạn thảo
            window = _wait(lambda: (lambda w: w if w.get("class") == "L3afpad" else None)(
                client.call("screen.active_window")))
            assert classify_desktop_app("type").level == INTERACT
            inspection = driver.inspect("type", {})
            assert inspection.window["class"] == "L3afpad" and not inspection.in_browser
            driver.run("type", {"text": "Báo cáo tuần: doanh thu tăng 12%"})
            driver.run("key", {"text": "ctrl+s"})
            _wait(lambda: "Save" in client.call("screen.active_window").get("title", "")
                  or "Lưu" in client.call("screen.active_window").get("title", ""))
            driver.run("wait", {"duration": 1})  # hộp chọn file cần một nhịp để focus ô tên (agent thật chụp màn hình)
            driver.run("type", {"text": "bao-cao-tuan.txt"})
            driver.run("wait", {"duration": 1})  # gợi ý tự hoàn thành của GTK nuốt Enter gõ ngay sau tên
            driver.run("key", {"text": "Return"})
            files = _wait(lambda: [f for f in driver.list_files() if f["name"] == "bao-cao-tuan.txt"])
            assert files[0]["size"] > 0
            content = driver.read_file("bao-cao-tuan.txt", limit=1024 * 1024)
            assert content.decode("utf-8").startswith("Báo cáo tuần: doanh thu tăng 12%")
            assert window["width"] > 0
        snapshot = backend.snapshot_profile(handle, close=True)
    assert snapshot.archive  # Documents được lưu cùng hồ sơ


def test_clicks_on_the_desktop_browser_are_classified_from_the_page(computer_env, fixture_site):
    with local_session("desktop") as (backend, handle):
        url, headers = backend.cdp_endpoint(handle)
        with backend.rpc(handle) as client, CDPConnection(url, headers) as conn:
            pages = _wait(lambda: [t for t in conn.call("Target.getTargets")["targetInfos"] if t["type"] == "page"])
            sid = conn.call("Target.attachToTarget", {"targetId": pages[0]["targetId"], "flatten": True})["sessionId"]
            conn.call("Page.enable", session_id=sid)
            conn.call("Page.navigate", {"url": fixture_site.url + "/contact"}, session_id=sid)
            _wait(lambda: conn.call("Runtime.evaluate", {"expression": "document.readyState", "returnByValue": True},
                                    session_id=sid)["result"]["value"] == "complete")
            box = conn.call("Runtime.evaluate", {"expression": (
                "(() => { const r = document.querySelector('button[type=submit]').getBoundingClientRect();"
                " const t = document.querySelector('input[name=name]').getBoundingClientRect();"
                " return [r.x + r.width / 2, r.y + r.height / 2, t.x + 5, t.y + t.height / 2,"
                " screenX, screenY, outerWidth - innerWidth, outerHeight - innerHeight]; })()"),
                "returnByValue": True}, session_id=sid)["result"]["value"]
            bx, by, tx, ty, sx, sy, dw, dh = box
            origin = (sx + dw // 2, sy + dh - dw // 2)
            driver = DesktopDriver(client, conn)
            button = driver.inspect("left_click", {"coordinate": [origin[0] + bx, origin[1] + by]})
            assert button.in_browser and button.page and button.page.target, button
            assert classify_browser("left_click", {}, button.page).level == CONSEQUENTIAL
            field = driver.inspect("left_click", {"coordinate": [origin[0] + tx, origin[1] + ty]})
            assert classify_browser("left_click", {}, field.page).level == INTERACT
            driver.run("left_click", {"coordinate": [origin[0] + tx, origin[1] + ty]})
            driver.run("type", {"text": "Nguyễn Văn Á"})
            # X server vẽ và giao phím bất đồng bộ với Chromium: đợi ô nhận đủ chữ (máy bận thì chậm hơn).
            _wait(lambda: conn.call("Runtime.evaluate", {"expression": "document.querySelector('input[name=name]').value",
                                                         "returnByValue": True},
                                    session_id=sid)["result"]["value"] == "Nguyễn Văn Á")
    assert not fixture_site.posts()


def test_live_frames_and_user_input_reach_the_desktop(computer_env):
    """Live view desktop (Spec 171 §2): luồng `/frames` gửi khung JPEG; input của người (chữ có dấu, phím) tới ứng dụng."""
    with local_session("desktop") as (backend, handle):
        with backend.rpc(handle) as client:
            driver = DesktopDriver(client)
            driver.run("key", {"text": "super+e"})
            _wait(lambda: client.call("screen.active_window").get("class") == "L3afpad")
            url, headers = backend.frames_endpoint(handle)

            async def watch() -> bytes:
                screen = await DesktopScreen.open(url, headers)
                try:
                    frame = await asyncio.wait_for(screen.next_frame(), 10)
                    await screen.send_input({"type": "text", "text": "Ghi chú: Đà Nẵng"})
                    await screen.send_input({"type": "key", "action": "down", "key": "Enter", "code": "Enter",
                                             "ctrl": False, "alt": False, "shift": False, "meta": False})
                    await screen.send_input({"type": "text", "text": "xong"})
                    await asyncio.sleep(1)
                    return frame
                finally:
                    await screen.close()

            assert asyncio.run(watch())[:2] == b"\xff\xd8"
            driver.run("key", {"text": "ctrl+s"})
            _wait(lambda: "Save" in client.call("screen.active_window").get("title", "")
                  or "Lưu" in client.call("screen.active_window").get("title", ""))
            driver.run("wait", {"duration": 1})
            driver.run("type", {"text": "ghi-chu.txt"})
            driver.run("wait", {"duration": 1})
            driver.run("key", {"text": "Return"})
            _wait(lambda: [f for f in driver.list_files() if f["name"] == "ghi-chu.txt" and f["size"] > 0])
            content = driver.read_file("ghi-chu.txt", limit=1024 * 1024).decode("utf-8")
            assert content.startswith("Ghi chú: Đà Nẵng\nxong"), content
