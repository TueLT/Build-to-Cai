"""Gán sẵn phím cho chữ ngoài bàn phím US trước khi gõ trên desktop (Spec 170 §6).

`xdotool type` gõ ký tự không có trên bàn phím (chữ có dấu tiếng Việt…) bằng cách gán tạm keysym vào một keycode rồi
trả lại ngay sau khi nhả phím; ứng dụng đang bận (GTK) đọc bàn phím sau khi keycode đã bị trả nên chữ mất. `KeyBinder`
gán trước — và giữ — keysym của các ký tự cần gõ vào keycode trống hoặc keycode của phím đa phương tiện (XF86; Xvfb
không có phím thật), mỗi keycode một cặp thường/hoa. Lúc gõ xdotool thấy sẵn keysym nên không đổi bàn phím nữa.

Hết keycode thì dùng lại keycode cũ nhất không cần cho lần gõ này; ký tự còn lại để xdotool tự gán như trước.
"""

import ctypes
import ctypes.util
import logging
import os
import threading
from collections import OrderedDict

log = logging.getLogger(__name__)

_XF86_FIRST, _XF86_LAST = 0x1008FF00, 0x1008FFFF
_ENV_LOCK = threading.Lock()
_LIB: ctypes.CDLL | None = None


def _lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is None:
        name = ctypes.util.find_library("X11")
        if not name:
            raise OSError("không có libX11")
        lib = ctypes.CDLL(name)
        lib.XOpenDisplay.restype = ctypes.c_void_p
        lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        lib.XDisplayKeycodes.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        lib.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
        lib.XGetKeyboardMapping.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int,
                                            ctypes.POINTER(ctypes.c_int)]
        lib.XChangeKeyboardMapping.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                               ctypes.POINTER(ctypes.c_ulong), ctypes.c_int]
        lib.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.XFree.argtypes = [ctypes.c_void_p]
        _LIB = lib
    return _LIB


def keysym(ch: str) -> int:
    """Keysym của một ký tự: Latin-1 giữ mã, còn lại là keysym Unicode (`0x01000000 + codepoint`)."""
    code = ord(ch)
    return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else 0x01000000 | code


def key_pair(ch: str) -> tuple[int, int]:
    """(mức 1, mức 2) của keycode cho ký tự: cặp thường/hoa khi có, không thì cùng một keysym ở cả hai mức."""
    lower, upper = ch.lower(), ch.upper()
    if len(lower) == 1 and len(upper) == 1 and lower != upper:
        return keysym(lower), keysym(upper)
    return keysym(ch), keysym(ch)


class KeyBinder:
    def __init__(self, display: str, xauthority: str) -> None:
        self._display = display.encode()
        self._xauthority = xauthority
        self._ours: OrderedDict[int, tuple[int, int]] = OrderedDict()  # keycode → cặp đã gán, cũ nhất trước
        self._spare: list[int] | None = None

    def prepare(self, text: str) -> int:
        """Gán keysym cho các ký tự ngoài ASCII của `text`; trả số keycode vừa đổi. Lỗi X chỉ ghi log (xdotool tự lo)."""
        wanted = list(dict.fromkeys(key_pair(ch) for ch in text if ord(ch) >= 0x80 and ch.isprintable()))
        if not wanted:
            return 0
        try:
            return self._bind(wanted)
        except OSError as exc:
            log.warning("xkeys: không gán được phím: %s", exc)
            return 0

    def _open(self, lib: ctypes.CDLL) -> int:
        with _ENV_LOCK:  # libX11 đọc XAUTHORITY lúc nối
            previous = os.environ.get("XAUTHORITY")
            os.environ["XAUTHORITY"] = self._xauthority
            try:
                handle = lib.XOpenDisplay(self._display)
            finally:
                if previous is None:
                    os.environ.pop("XAUTHORITY", None)
                else:
                    os.environ["XAUTHORITY"] = previous
        if not handle:
            raise OSError(f"không mở được display {self._display.decode()}")
        return handle

    def _bind(self, wanted: list[tuple[int, int]]) -> int:
        lib = _lib()
        handle = self._open(lib)
        try:
            first, last = ctypes.c_int(), ctypes.c_int()
            lib.XDisplayKeycodes(handle, ctypes.byref(first), ctypes.byref(last))
            count = last.value - first.value + 1
            per = ctypes.c_int()
            mapping = lib.XGetKeyboardMapping(handle, first.value, count, ctypes.byref(per))
            if not mapping:
                raise OSError("không đọc được bàn phím")
            try:
                width = per.value
                rows = {first.value + i: tuple(mapping[i * width + j] for j in range(width)) for i in range(count)}
            finally:
                lib.XFree(mapping)
            if width < 2:
                raise OSError("bàn phím không có mức 2")
            if self._spare is None:
                self._spare = [code for code, syms in rows.items()
                               if all(sym == 0 or _XF86_FIRST <= sym <= _XF86_LAST for sym in syms)]
            present = {sym for syms in rows.values() for sym in syms[:2]}
            keep = {code for code, pair in self._ours.items() if pair in wanted}
            changed = 0
            for pair in wanted:
                if pair[0] in present and pair[1] in present:
                    continue
                code = self._take(keep)
                if code is None:
                    break
                syms = (ctypes.c_ulong * width)(*pair, *([0] * (width - 2)))
                lib.XChangeKeyboardMapping(handle, code, width, syms, 1)
                self._ours[code] = pair
                keep.add(code)
                present.update(pair)
                changed += 1
            for code in keep:
                self._ours.move_to_end(code)
            lib.XSync(handle, 0)
            return changed
        finally:
            lib.XCloseDisplay(handle)

    def _take(self, keep: set[int]) -> int | None:
        for code in self._spare or ():
            if code not in self._ours:
                return code
        for code in self._ours:
            if code not in keep:
                self._ours.pop(code)
                return code
        return None
