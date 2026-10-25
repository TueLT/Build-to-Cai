"""Gõ chữ trên desktop: tên phím xdotool, chia chữ và gán sẵn phím cho chữ có dấu (Spec 170 §6).

Phần gán phím chạy trên một Xvfb thật khi máy có Xvfb (bỏ qua nếu không).
"""

import ctypes
import os
import secrets
import shutil
import subprocess
import time

import pytest

# `sessiond` chạy trong container Linux (flock, process group); máy Windows không import được nên bỏ cả file.
pytest.importorskip("fcntl", reason="sessiond của máy tính agent chỉ chạy trên Linux (Spec 170 §3)")

from computer.sessiond import RpcError, _type_segments, xdotool_key
from computer.xkeys import KeyBinder, _lib, key_pair, keysym


def test_keysyms_and_case_pairs():
    assert keysym("a") == ord("a") and keysym("á") == 0xE1  # Latin-1 giữ mã
    assert keysym("ầ") == 0x01000000 | 0x1EA7 and keysym("đ") == 0x01000111
    assert key_pair("Á") == key_pair("á") == (0xE1, 0xC1)
    assert key_pair("ầ") == (0x01001EA7, 0x01001EA6)
    assert key_pair("€") == (0x010020AC, 0x010020AC)  # không có cặp hoa/thường


def test_xdotool_key_names_and_segments():
    assert xdotool_key("ctrl+Enter") == "ctrl+Return" and xdotool_key("F5") == "F5" and xdotool_key("a") == "a"
    with pytest.raises(RpcError):
        xdotool_key("ctrl+;rm")
    assert _type_segments("Báo cáo") == [("type", "Báo cáo")]
    assert _type_segments("Ánh") == [("key", "shift+U00C1"), ("type", "nh")]
    assert [len(chunk) for _kind, chunk in _type_segments("x" * 450)] == [200, 200, 50]


@pytest.fixture
def xvfb(tmp_path):
    if not shutil.which("Xvfb") or not shutil.which("xauth"):
        pytest.skip("cần Xvfb và xauth")
    number = next(n for n in range(500, 600) if not os.path.exists(f"/tmp/.X11-unix/X{n}")
                  and not os.path.exists(f"/tmp/.X{n}-lock"))
    auth = str(tmp_path / "xauth")
    subprocess.run(["xauth", "-f", auth, "add", f":{number}", ".", secrets.token_hex(16)], check=True,
                   capture_output=True)
    proc = subprocess.Popen(["Xvfb", f":{number}", "-screen", "0", "320x240x24", "-nolisten", "tcp", "-auth", auth,
                             "-noreset"],  # như sessiond: không đặt lại bàn phím khi client cuối ngắt
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if os.path.exists(f"/tmp/.X11-unix/X{number}"):
            break
        time.sleep(0.05)
    yield f":{number}", auth
    proc.terminate()
    proc.wait(timeout=10)


def _mapping(display, auth):
    binder = KeyBinder(display, auth)
    lib = _lib()
    handle = binder._open(lib)
    try:
        first, last, per = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        lib.XDisplayKeycodes(handle, ctypes.byref(first), ctypes.byref(last))
        count = last.value - first.value + 1
        rows = lib.XGetKeyboardMapping(handle, first.value, count, ctypes.byref(per))
        syms = {rows[i] for i in range(count * per.value)}
        lib.XFree(rows)
        return syms
    finally:
        lib.XCloseDisplay(handle)


def test_binder_keeps_accented_letters_on_the_keyboard(xvfb):
    display, auth = xvfb
    binder = KeyBinder(display, auth)
    text = "Báo cáo tuần: doanh thu tăng 12% — Đà Nẵng"
    pairs = {key_pair(ch) for ch in text if ord(ch) >= 0x80}
    assert binder.prepare(text) == len(pairs)
    present = _mapping(display, auth)
    assert all(a in present and b in present for a, b in pairs)
    assert binder.prepare(text) == 0  # đã có sẵn: không đổi bàn phím nữa
    assert binder.prepare("plain ascii") == 0


def test_binder_reuses_oldest_keycodes_when_full(xvfb):
    display, auth = xvfb
    binder = KeyBinder(display, auth)
    binder.prepare("á")
    binder._spare = list(binder._ours)  # chỉ còn một keycode để gán
    assert binder.prepare("ầ") == 1
    present = _mapping(display, auth)
    assert key_pair("ầ")[0] in present and key_pair("á")[0] not in present
    assert binder.prepare("áầ") == 0 and len(binder._ours) == 1  # hết chỗ: phần còn lại để xdotool tự gán
