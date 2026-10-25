"""Driver desktop (Spec 170 §6): member của tool `computer` qua RPC màn hình của `sessiond`.

Phân loại (Spec 172 §2): điểm bấm/ô focus nằm trong trang của trình duyệt do cAI quản lý → đổi sang toạ độ trang và
kiểm DOM thật qua CDP như tool `browser`; ứng dụng khác (soạn thảo) là `interact`.
"""

import base64
import re
from dataclasses import dataclass, field

from computer.browser import BrowserDriver, BrowserError, Inspection
from computer.cdp import CDPConnection, CDPError
from computer.client import SessiondClient, SessiondError

SCREEN_MEMBERS = frozenset({
    "screenshot", "zoom", "left_click", "right_click", "middle_click", "double_click", "triple_click",
    "left_click_drag", "mouse_move", "left_mouse_down", "left_mouse_up", "cursor_position", "scroll", "type", "key",
    "hold_key", "wait",
})
POINTER_MEMBERS = frozenset({"left_click", "right_click", "middle_click", "double_click", "triple_click", "scroll",
                             "mouse_move", "left_click_drag"})
KEYBOARD_MEMBERS = frozenset({"type", "key", "hold_key"})
_BROWSER_CLASS = re.compile(r"chrom", re.IGNORECASE)
_PAGE_INFO_JS = ("[window.screenX, window.screenY, window.outerWidth, window.outerHeight, window.innerWidth, "
                 "window.innerHeight, document.visibilityState]")


@dataclass
class DesktopInspection:
    window: dict = field(default_factory=dict)
    in_browser: bool = False
    page: Inspection | None = None  # khi điểm/ô focus nằm trong trang của trình duyệt
    page_point: tuple[int, int] | None = None


@dataclass
class DesktopResult:
    text: str
    images: list[bytes] = field(default_factory=list)
    is_error: bool = False
    error_code: str | None = None


class DesktopDriver:
    def __init__(self, client: SessiondClient, cdp: CDPConnection | None = None, *,
                 viewport: tuple[int, int] = (1280, 800)) -> None:
        self._client = client
        self._cdp = cdp
        self.viewport = viewport

    # --- màn hình ---

    def screenshot(self, *, quality: int = 80) -> bytes:
        return base64.b64decode(self._client.call("screen.shot", {"quality": quality}, timeout=30)["data"])

    def run(self, member: str, args: dict) -> DesktopResult:
        if member not in SCREEN_MEMBERS:
            raise BrowserError("bad_input", f"member không hỗ trợ: {member}")
        if member == "screenshot":
            return DesktopResult(text="Ảnh chụp màn hình.", images=[self.screenshot()])
        if member == "zoom":
            region = args.get("region")
            if not isinstance(region, (list, tuple)) or len(region) != 4:
                raise BrowserError("bad_input", "region phải là [x0, y0, x1, y1]")
            data = self._call("screen.shot", {"quality": 85, "region": [int(v) for v in region]})["data"]
            return DesktopResult(text="Ảnh phóng to.", images=[base64.b64decode(data)])
        params = dict(args)
        if member in ("type",) and len(str(params.get("text", ""))) > 5000:
            raise BrowserError("bad_input", "text tối đa 5000 ký tự")
        text = self._call("screen.action", {"member": member, "args": params}, timeout=90)["text"]
        return DesktopResult(text=text if member == "cursor_position" else _done(member, args))

    def _call(self, method: str, params: dict, *, timeout: float = 30) -> dict:
        try:
            return self._client.call(method, params, timeout=timeout)
        except SessiondError as exc:
            if exc.code in ("bad_input", "too_large", "not_found"):
                raise BrowserError("bad_input", exc.message) from None
            raise

    # --- file trong ~/Documents ---

    def list_files(self) -> list[dict]:
        return self._client.call("file.list", {"area": "Documents"})["files"]

    def read_file(self, path: str, *, limit: int) -> bytes:
        data = self._call("file.read", {"area": "Documents", "name": path, "limit": limit})["data"]
        return base64.b64decode(data)

    def write_file(self, name: str, content: bytes, *, limit: int) -> str:
        return self._call("file.write", {"area": "Documents", "name": name, "limit": limit,
                                         "data": base64.b64encode(content).decode()})["path"]

    # --- kiểm tra trước khi phân loại ---

    def inspect(self, member: str, args: dict) -> DesktopInspection:
        if member in POINTER_MEMBERS:
            point = args.get("start_coordinate") if member == "left_click_drag" else args.get("coordinate")
            if point is None:
                window = self._client.call("screen.active_window", timeout=10)
                point = None
            else:
                x, y = (int(round(float(v))) for v in point)
                window = self._client.call("screen.window_at", {"x": x, "y": y}, timeout=10)
        elif member in KEYBOARD_MEMBERS:
            window, point = self._client.call("screen.active_window", timeout=10), None
        else:
            return DesktopInspection()
        info = DesktopInspection(window=window or {})
        if not window or not _BROWSER_CLASS.search(str(window.get("class", ""))) or self._cdp is None:
            return info
        info.in_browser = True
        page = self._visible_page()
        if page is None:
            return info
        target_id, origin, inner = page
        driver = BrowserDriver(self._cdp, viewport=inner, active_target=target_id)
        try:
            if member in KEYBOARD_MEMBERS:
                info.page = driver.inspect("type", {})
                return info
            if point is None:
                return info
            px, py = int(point[0]) - origin[0], int(point[1]) - origin[1]
            if not (0 <= px < inner[0] and 0 <= py < inner[1]):
                return info  # thanh công cụ/khung cửa sổ của trình duyệt
            info.page_point = (px, py)
            info.page = driver.inspect("left_click", {"target": {"type": "coordinate", "x": px, "y": py}})
        except (BrowserError, CDPError):
            return info
        return info

    def _visible_page(self) -> tuple[str, tuple[int, int], tuple[int, int]] | None:
        """(target, gốc vùng trang trên màn hình, cỡ vùng trang) của tab đang hiện."""
        try:
            targets = self._cdp.call("Target.getTargets").get("targetInfos", [])
        except CDPError:
            return None
        for info in targets:
            if info.get("type") != "page":
                continue
            try:
                sid = self._cdp.call("Target.attachToTarget", {"targetId": info["targetId"], "flatten": True})[
                    "sessionId"]
                value = self._cdp.call("Runtime.evaluate", {"expression": _PAGE_INFO_JS, "returnByValue": True},
                                       session_id=sid).get("result", {}).get("value")
                self._cdp.call("Target.detachFromTarget", {"sessionId": sid})
            except (CDPError, KeyError):
                continue
            if not isinstance(value, list) or value[6] != "visible":
                continue
            sx, sy, ow, oh, iw, ih = (int(v) for v in value[:6])
            border = max(0, (ow - iw) // 2)
            return info["targetId"], (sx + border, sy + max(0, oh - ih - border)), (iw, ih)
        return None


def _done(member: str, args: dict) -> str:
    point = args.get("coordinate")
    where = f" tại ({point[0]}, {point[1]})" if isinstance(point, (list, tuple)) and len(point) == 2 else ""
    labels = {"left_click": "Đã bấm", "right_click": "Đã bấm chuột phải", "middle_click": "Đã bấm chuột giữa",
              "double_click": "Đã bấm đúp", "triple_click": "Đã bấm ba lần", "mouse_move": "Đã di chuột",
              "left_click_drag": "Đã kéo", "left_mouse_down": "Đã nhấn giữ chuột", "left_mouse_up": "Đã thả chuột",
              "scroll": "Đã cuộn", "type": "Đã gõ", "key": "Đã nhấn", "hold_key": "Đã giữ phím", "wait": "Đã chờ"}
    if member == "type":
        return f"Đã gõ {len(str(args.get('text', '')))} ký tự."
    if member == "key":
        return f"Đã nhấn {str(args.get('text', ''))[:60]}."
    return labels.get(member, "Xong") + where + "."
