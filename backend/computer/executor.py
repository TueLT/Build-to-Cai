"""Executor của tool `browser` / `computer` (Spec 170 §5–§6, Spec 172 §1–§7).

Mỗi lời gọi: kiểm member và đối số → lease phiên → kiểm domain (trước điều hướng) → đọc DOM thật và phân loại → chặn /
từ chối (`handoff`) / dừng chờ duyệt (`consequential`, domain `ask`) / chạy → kiểm domain sau hành động → nhận file tải
xuống → chụp màn hình vào trace → kết quả cho model. Phân loại không bao giờ dựa vào lời model hay chữ trên trang.

Duyệt (Spec 172 §3): lần đầu tạo dòng trace `pending` kèm ảnh và **dấu vân tay** (URL, phần tử đích); người duyệt xong,
lời gọi chạy lại với `approval` (do graph đưa vào, model không đặt được) — trang hoặc phần tử đã đổi thì không chạy.
"""

import base64
import contextlib
import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit

from computer.browser import BrowserDriver, BrowserError, Inspection, SubmitGate
from computer.cdp import CDPConnection, CDPError
from computer.classify import (
    BLOCKED,
    CONSEQUENTIAL,
    DEVICE_SITE,
    HANDOFF,
    INTERACT,
    Classification,
    classify_browser,
    classify_desktop_app,
)
from computer.client import SessiondError
from computer.desktop import DesktopDriver
from computer.devices import site_allowed, site_of
from computer.members import BROWSER_MEMBERS, DESKTOP_MEMBERS, HUMAN_MEMBERS
from computer.netpolicy import HostDecision, PolicyError, parse_navigation_url, url_host
from computer.service import ComputerError, ComputerSessions, Lease, SessionKey
from harness.runtime.messages import platform_message

logger = logging.getLogger("cai.computer")

TEXT_LIMIT = 5000
ARG_TEXT_LIMIT = 500


@dataclass
class ComputerCall:
    tool: Literal["browser", "computer"]
    member: str
    args: dict[str, Any]
    call_id: str
    run_id: str
    key: SessionKey
    agent_name: str = ""
    # Spec 172 §2: kiểm an toàn của provider cho lời gọi (OpenAI `pending_safety_checks`: `{id, code, message}`) —
    # không rỗng thì hành động luôn chờ người duyệt, dù luật của cAI cho chạy.
    provider_checks: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ComputerOutcome:
    status: Literal["ok", "error", "approval", "human"]
    text: str
    images: list[bytes] = field(default_factory=list)
    code: str | None = None
    action_id: str | None = None
    session_id: str | None = None
    classification: dict[str, Any] | None = None
    url: str = ""
    title: str = ""
    tabs: list[dict] = field(default_factory=list)
    state_changes: list[dict] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    # Thẻ duyệt / giao bước: kind, mô tả, lý do, domain, phần tử, khung đỏ, dấu vân tay.
    approval: dict[str, Any] | None = None


class ComputerFiles:
    """File hội thoại cho upload / import (đọc) và file tải xuống / export (ghi). Port của harness cài đặt."""

    def read(self, call: ComputerCall, name: str, *, limit: int) -> tuple[str, str, bytes]:  # (tên, mime, byte)
        raise LookupError(name)

    def save(self, call: ComputerCall, name: str, mime: str, content: bytes, *, origin: str) -> dict[str, Any]:
        raise RuntimeError("không lưu được file")


def args_digest(member: str, args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({"m": member, "a": args}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


TARGET_NAME_LIMIT = 80


def redact_args(member: str, args: dict[str, Any], *, sensitive: bool = False) -> dict[str, Any]:
    """Args vào trace: chữ gõ vào ô nhạy cảm thay `•••`; chữ thường tối đa 500 ký tự (Spec 172 §7)."""
    out: dict[str, Any] = {}
    for name, value in args.items():
        if isinstance(value, str):
            if sensitive and name in ("text", "value"):
                out[name] = "•••"
            else:
                out[name] = value if len(value) <= ARG_TEXT_LIMIT else value[:ARG_TEXT_LIMIT] + "…"
        elif name == "value" and sensitive:
            out[name] = "•••"
        else:
            out[name] = value
    return out


def _origin(url: str) -> str:
    parts = urlsplit(url or "")
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme in ("http", "https") and parts.netloc else ""


def _same_page(a: str, b: str) -> bool:
    return (a or "").split("#", 1)[0].rstrip("/") == (b or "").split("#", 1)[0].rstrip("/")


class _Connection:
    """Driver trên phiên đã lease, mở cho một lời gọi."""

    def __init__(self, lease: Lease) -> None:
        self.lease = lease
        self.cdp: CDPConnection | None = None
        self.rpc = None
        self.browser: BrowserDriver | None = None
        self.desktop: DesktopDriver | None = None

    def __enter__(self) -> "_Connection":
        backend, handle = self.lease.backend, self.lease.handle
        try:
            url, headers = backend.cdp_endpoint(handle)
            self.cdp = CDPConnection(url, headers)
            self.cdp.__enter__()
            if backend.has_sessiond:
                self.rpc = backend.rpc(handle)
                self.rpc.__enter__()
        except Exception:
            self.__exit__(None, None, None)
            raise
        state = (lambda: self.rpc.call("state", timeout=10)) if self.rpc is not None else None
        if handle.kind == "desktop":
            self.desktop = DesktopDriver(self.rpc, self.cdp, viewport=self.lease.viewport)
        else:
            self.browser = BrowserDriver(self.cdp, viewport=self.lease.viewport,
                                         active_target=self.lease.active_target_id, observer_state=state)
        return self

    def __exit__(self, *exc) -> None:
        for item in (self.rpc, self.cdp):
            if item is not None:
                try:
                    item.__exit__(None, None, None)
                except Exception:
                    pass

    def state(self) -> dict[str, Any]:
        if self.rpc is None:
            return {}
        try:
            return self.rpc.call("state", timeout=10)
        except SessiondError:
            return {}

    def submit_gate(self) -> SubmitGate:
        return SubmitGate(self.cdp)

    def page_browser(self) -> BrowserDriver | None:
        """Driver CDP của trang đang hiện (desktop: trình duyệt trong desktop)."""
        if self.browser is not None:
            return self.browser
        if self.cdp is None:
            return None
        return BrowserDriver(self.cdp, viewport=self.lease.viewport)

    def screenshot(self) -> bytes | None:
        try:
            if self.desktop is not None:
                return self.desktop.screenshot()
            return self.browser.capture() if self.browser is not None else None
        except (BrowserError, CDPError, SessiondError, StopIteration, KeyError):
            return None


class ComputerExecutor:
    def __init__(self, sessions: ComputerSessions, *, files: ComputerFiles | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.sessions = sessions
        self.files = files or ComputerFiles()
        self._clock = clock

    # --- vào ---

    def run(self, call: ComputerCall, *, approval: dict[str, Any] | None = None) -> ComputerOutcome:
        members = BROWSER_MEMBERS if call.tool == "browser" else DESKTOP_MEMBERS
        if call.member not in members:
            return _error("bad_input", f"{call.tool} không có member {call.member}.")
        problem = _check_args(call.member, call.args)
        if problem:
            return _error("bad_input", problem)
        settings = self.sessions.settings
        if approval is None and self.sessions.actions_in_run(call.key.org_id, call.run_id) >= \
                settings.max_actions_per_run:
            return _error("computer_action_limit", f"Đã đạt trần {settings.max_actions_per_run} hành động máy tính "
                                                   "của run này; trả lời người dùng với phần đã làm được.")
        if approval is not None:
            pending = self._pending(call, approval)
            if pending is None:
                return _error("bad_input", "Không có bước đang chờ duyệt khớp lời gọi này; gọi lại hành động.")
        destination = None
        if call.member in ("navigate", "new_tab") and call.args.get("url") not in (None, "", "back", "forward",
                                                                                  "reload"):
            try:
                call.args = {**call.args, "url": parse_navigation_url(str(call.args["url"]))}
            except PolicyError as exc:
                return _error("bad_input", f"URL không dùng được: {exc}")
            destination = self.sessions.rules_for(call.key.org_id).evaluate_host(url_host(call.args["url"]) or "")
        try:
            lease = self.sessions.acquire(call.key, run_id=call.run_id)
        except ComputerError as exc:
            return _error(exc.code, exc.message)
        try:
            with _Connection(lease) as conn:
                outcome = self._run(call, lease, conn, destination, approval)
        except ComputerError as exc:
            outcome = _error(exc.code, exc.message)
        except (CDPError, SessiondError, OSError, ConnectionError) as exc:
            logger.warning("computer: phiên %s lỗi khi chạy %s: %s", lease.session_id, call.member, exc)
            if not lease.backend.alive(lease.handle):
                self.sessions.end(lease.session_id, reason="lost")
                outcome = _error("computer_session_lost", "Máy tính bị mất kết nối và đã đóng; gọi lại để mở phiên mới "
                                                          "(trang đang mở không còn).")
            else:
                outcome = _error("computer_unavailable", "Máy tính không trả lời lời gọi này; thử lại.")
        outcome.session_id = lease.session_id
        if lease.notes:
            outcome.text = "\n".join([*lease.notes, outcome.text])
        return outcome

    def _pending(self, call: ComputerCall, approval: dict[str, Any]) -> dict[str, Any] | None:
        if approval.get("args_digest") != args_digest(call.member, call.args):
            return None
        return self.sessions.pending_action(call.key.org_id, str(approval.get("action_id", "")), run_id=call.run_id,
                                            member=call.member)

    # --- chạy trên phiên ---

    def _run(self, call: ComputerCall, lease: Lease, conn: _Connection, destination, approval) -> ComputerOutcome:
        started = self._clock()
        if call.member in HUMAN_MEMBERS:
            return self._human(call, lease, conn, approval)
        if call.member in ("export_file", "import_file"):
            return self._files(call, lease, conn, started)
        rules = self.sessions.rules_for(call.key.org_id)
        inspection, page_url, page_title = self._inspect(call, conn)
        current = rules.evaluate_host(url_host(page_url) or "") if page_url.startswith("http") else None
        if call.key.device_id is not None:
            sites = self.sessions.approved_sites(lease.session_id)
            destination = _device_site(destination, url_host(call.args.get("url", "")) if destination else "", sites)
            current = _device_site(current, url_host(page_url) or "" if current else "", sites)
        if conn.desktop is not None and inspection is None:
            classification = classify_desktop_app(call.member)  # ứng dụng không phải trình duyệt (Spec 172 §2)
        else:
            classification = classify_browser(call.member, call.args, inspection, destination=destination,
                                              current=current, recent_approval=approval is not None)
        if call.provider_checks and classification.level not in (BLOCKED, HANDOFF):
            messages = "; ".join(str(check.get("message") or check.get("code") or "")[:200]
                                 for check in call.provider_checks[:3])
            classification = Classification(level=CONSEQUENTIAL, reason="provider_safety_check",
                                            detail=f"Model báo cần kiểm tra: {messages}".strip(),
                                            target_name=classification.target_name)
        detail = classification.to_json()
        sensitive = classification.level == HANDOFF
        safe_args = redact_args(call.member, call.args, sensitive=sensitive)
        if classification.target_name:
            safe_args["ref_name"] = classification.target_name[:TARGET_NAME_LIMIT]  # trace nói "Bấm “Gửi”", không "ref_47"

        if classification.level == BLOCKED:
            shot = conn.screenshot()
            action_id = self._record(lease, call, safe_args, detail, "blocked", "navigation_blocked", page_url,
                                     page_title, shot, started)
            return _error("navigation_blocked", f"cAI chặn trang này ({classification.reason}); không mở được. "
                                                "Báo người dùng nếu việc cần trang này.", action_id=action_id,
                          classification=detail)
        if classification.level == HANDOFF:
            shot = conn.screenshot()
            action_id = self._record(lease, call, safe_args, detail, "refused", "action_refused", page_url,
                                     page_title, shot, started)
            guide = ("gọi browser_request_sign_in" if classification.reason in ("password_field", "one_time_code_field")
                     else "gọi browser_handoff" if call.tool == "browser" else "gọi computer_handoff")
            return _error("action_refused", f"Không thao tác: {classification.detail}. Để người dùng tự làm bước này — "
                                            f"{guide} với lý do ngắn.", action_id=action_id, classification=detail)
        if classification.needs_approval and approval is None:
            return self._ask(call, lease, conn, inspection, classification, safe_args, page_url, page_title, started)
        if approval is not None and not self._unchanged(approval, inspection, page_url):
            self._decide(approval["action_id"], "failed", "page_changed", None)
            return _error("page_changed", "Trang đã đổi sau khi xin duyệt nên hành động không chạy. Đọc lại trang rồi "
                                          "xin lại nếu vẫn cần.", classification=detail)

        upload = None
        if call.member == "file_upload":
            upload = []
            for name in call.args.get("files") or []:
                try:
                    file_name, mime, content = self.files.read(call, str(name),
                                                               limit=self.sessions.settings.max_upload_bytes)
                except LookupError:
                    return _error("bad_input", f"Không có file {name} trong hội thoại (hoặc file quá lớn).")
                upload.append({"name": file_name, "mime": mime, "content": content})
        # Chốt gửi form (Spec 172 §2): hành động `interact` chưa duyệt mà làm trang gửi form → huỷ request, xin duyệt.
        gated = approval is None and classification.level == INTERACT
        gate = conn.submit_gate() if gated else None
        try:
            with gate if gate is not None else contextlib.nullcontext():
                result = self._execute(call, conn, upload)
        except BrowserError as exc:
            shot = conn.screenshot()
            if approval is not None:
                self._decide(approval["action_id"], "failed", exc.code, shot)
            else:
                self._record(lease, call, safe_args, detail, "failed", exc.code, page_url, page_title, shot, started)
            return _error(exc.code, exc.message, classification=detail)

        if gate is not None and gate.blocked:
            first = gate.blocked[0]
            host = url_host(first["url"]) or ""
            submit = Classification(CONSEQUENTIAL, "submit_detected", f"trang gửi dữ liệu ({first['method']}) tới {host}",
                                    classification.target_name)
            return self._ask(call, lease, conn, inspection, submit, safe_args, page_url, page_title, started)

        # Sau hành động: trang (kể cả popup/redirect) phải vẫn được phép (AgentCore không có proxy theo org).
        after_url = result.url or page_url
        after = rules.evaluate_host(url_host(after_url) or "") if after_url.startswith("http") else None
        if after is not None and after.verdict == "deny" and conn.browser is not None:
            try:
                conn.browser.run("navigate", {"url": "about:blank"})
            except BrowserError:
                pass
            result.is_error, result.error_code = True, "navigation_blocked"
            result.text = f"Trang chuyển tới domain bị chặn ({after.reason}); cAI đã đóng trang đó."
        files = self._downloads(call, conn, result.state_changes)
        shot = conn.screenshot()
        images = list(result.images)
        if conn.desktop is not None and not images and shot:
            images = [shot]  # desktop: mỗi kết quả kết thúc bằng ảnh màn hình (Spec 170 §6)
        outcome_text = result.text
        if files:
            outcome_text += "\n" + "\n".join(f"Đã tải {item['name']} ({_size(item['size'])}) vào file của hội thoại "
                                             f"({item['file_id']})." for item in files)
        decision = "failed" if result.is_error else ("approved" if approval is not None else "allowed")
        if approval is not None and approval.get("reason") == DEVICE_SITE and approval.get("domain"):
            try:  # người cho agent dùng site này trên máy của họ trong phiên (Spec 173 §6)
                self.sessions.approve_site(lease.session_id, site_of(str(approval["domain"])))
            except PolicyError:
                pass
        blocked = conn.state().get("blocked")
        self.sessions.touch(lease, url=after_url or None, title=result.title or page_title or None,
                            active_target_id=result.active_target, blocked=blocked)
        if approval is not None:
            self._decide(approval["action_id"], decision, outcome_text[:500], shot, url=after_url,
                         title=result.title, duration_ms=int((self._clock() - started) * 1000))
            action_id = approval["action_id"]
        else:
            action_id = self._record(lease, call, safe_args, detail, decision, outcome_text, after_url,
                                     result.title or page_title, shot, started)
        if result.is_error:
            return _error(result.error_code or "bad_input", result.text, action_id=action_id, classification=detail)
        return ComputerOutcome(status="ok", text=outcome_text, images=images, action_id=action_id,
                               classification=detail, url=after_url, title=result.title, tabs=result.tabs,
                               state_changes=result.state_changes, files=files)

    def _inspect(self, call: ComputerCall, conn: _Connection) -> tuple[Inspection | None, str, str]:
        member = "hover" if call.member == "mouse_move" and conn.browser is not None else call.member
        try:
            if conn.browser is not None:
                inspection = conn.browser.inspect(member, call.args)
                return inspection, inspection.url, inspection.title
            desk = conn.desktop.inspect(member, call.args)
            page = desk.page
            if page is not None and desk.page_point is not None:
                page = Inspection(url=page.url, title=page.title, target=page.target, focused=page.focused,
                                  point=desk.page_point, dialog=page.dialog)
            return page, page.url if page else "", page.title if page else (desk.window or {}).get("title", "")
        except (BrowserError, StopIteration) as exc:
            logger.info("computer: không đọc được trang trước %s: %s", call.member, exc)
            return None, "", ""

    def _execute(self, call: ComputerCall, conn: _Connection, upload):
        if conn.desktop is not None:
            result = conn.desktop.run(call.member, call.args)
            page = conn.page_browser()
            url = title = ""
            if page is not None:
                try:
                    tabs = page.tabs()
                    active = next((tab for tab in tabs if tab.active), None)
                    url, title = (active.url, active.title) if active else ("", "")
                except (BrowserError, CDPError, StopIteration):
                    pass
            from computer.browser import ActionResult
            return ActionResult(text=result.text, images=list(result.images), url=url, title=title,
                                is_error=result.is_error, error_code=result.error_code)
        member = "hover" if call.member == "mouse_move" else call.member
        return conn.browser.run(member, call.args, upload=upload)

    def _unchanged(self, approval: dict[str, Any], inspection: Inspection | None, page_url: str) -> bool:
        if not _same_page(approval.get("url", ""), page_url):
            return False
        expected = approval.get("target") or {}
        if not expected:
            return True
        target = (inspection.target or inspection.focused) if inspection else None
        if target is None:
            return False
        if expected.get("backend_node_id") and target.backend_node_id != expected["backend_node_id"]:
            return False
        return (target.name or "") == (expected.get("name") or "")

    # --- duyệt và giao bước ---

    def _ask(self, call, lease, conn, inspection, classification: Classification, safe_args, page_url, page_title,
             started) -> ComputerOutcome:
        shot = conn.screenshot()
        detail = classification.to_json()
        target = (inspection.target or inspection.focused) if inspection else None
        action_id = self._record(lease, call, safe_args, detail, "pending", None, page_url, page_title, shot, started)
        self.sessions.hold(lease.session_id)
        domain = url_host(call.args.get("url", "")) if call.member in ("navigate", "new_tab") else url_host(page_url)
        highlight = None
        if target is not None and target.rect and len(target.rect) == 4:
            x, y, width, height = target.rect
            if conn.desktop is not None and inspection is not None and inspection.point is not None:
                ox, oy = _desktop_offset(call.args, inspection.point)
                x, y = x + ox, y + oy
            highlight = {"x": round(x), "y": round(y), "width": round(width), "height": round(height)}
        name = classification.target_name or (target.name if target else "") or ""
        what = _describe(call.member, call.args, name)
        approval = {
            "kind": "action", "action_id": action_id, "session_id": lease.session_id, "tool": call.tool,
            "member": call.member, "args_digest": args_digest(call.member, call.args), "url": page_url,
            "title": page_title, "domain": domain or "", "target_name": name[:200],
            "target": {"backend_node_id": target.backend_node_id, "name": target.name or ""} if target else {},
            "highlight": highlight, "reason": classification.reason, "reason_detail": classification.detail,
            "viewport": list(lease.viewport), "description": what,
        }
        if call.key.device_id:  # Spec 173 §6: thẻ duyệt cho "luôn cho phép site này trên máy này"
            approval["device_id"] = call.key.device_id
        return ComputerOutcome(status="approval", text=what, action_id=action_id, session_id=lease.session_id,
                               classification=detail, url=page_url, title=page_title, approval=approval)

    def _human(self, call: ComputerCall, lease: Lease, conn: _Connection, approval) -> ComputerOutcome:
        if approval is not None:
            self._decide(approval["action_id"], "approved", "user_done", None)
            what = ("Người dùng đã đăng nhập (hoặc đã gửi form đăng nhập)." if call.member == "request_sign_in"
                    else "Người dùng đã làm xong bước được giao.")
            shot = conn.screenshot()
            page = conn.page_browser()
            url = title = ""
            if page is not None:
                try:
                    active = next(tab for tab in page.tabs() if tab.active)
                    url, title = active.url, active.title
                except (BrowserError, CDPError, StopIteration):
                    pass
            self.sessions.touch(lease, url=url or None, title=title or None)
            images = [shot] if shot and conn.desktop is not None else []
            return ComputerOutcome(status="ok", text=f"{what} Chụp màn hình để xem trạng thái rồi làm tiếp.",
                                   images=images, action_id=approval["action_id"], url=url, title=title)
        started = self._clock()
        shot = conn.screenshot()
        page = conn.page_browser()
        url = title = ""
        if page is not None:
            try:
                active = next(tab for tab in page.tabs() if tab.active)
                url, title = active.url, active.title
            except (BrowserError, CDPError, StopIteration):
                pass
        kind = "sign_in" if call.member == "request_sign_in" else "handoff"
        reason = str(call.args.get("reason") or "")[:300]
        classification = {"level": HANDOFF, "reason": "agent_request", "detail": "agent nhờ người"}
        action_id = self._record(lease, call, redact_args(call.member, call.args), classification, "pending", None,
                                 url, title, shot, started)
        self.sessions.hold(lease.session_id)
        site = str(call.args.get("site") or "") or url_host(url) or ""
        approval_data = {
            "kind": kind, "action_id": action_id, "session_id": lease.session_id, "tool": call.tool,
            "member": call.member, "args_digest": args_digest(call.member, call.args), "url": url, "title": title,
            "domain": site, "reason_detail": reason, "handoff_kind": str(call.args.get("kind") or "other"),
            "viewport": list(lease.viewport), "origin": _origin(url),
            "description": (f"Đăng nhập vào {site}" if kind == "sign_in" else f"Làm giúp một bước trên {site or 'máy tính'}"),
        }
        return ComputerOutcome(status="human", text=approval_data["description"], action_id=action_id,
                               session_id=lease.session_id, classification=classification, url=url, title=title,
                               approval=approval_data)

    # --- file ---

    def _files(self, call: ComputerCall, lease: Lease, conn: _Connection, started: float) -> ComputerOutcome:
        settings = self.sessions.settings
        detail = {"level": "interact", "reason": call.member, "detail": "file của desktop"}
        if call.member == "export_file":
            path = str(call.args.get("path") or "")
            try:
                content = conn.desktop.read_file(path, limit=settings.max_download_bytes)
            except (BrowserError, SessiondError) as exc:
                return _error("bad_input", f"Không đọc được {path}: {getattr(exc, 'message', exc)}")
            name = path.rsplit("/", 1)[-1]
            saved = self.files.save(call, name, _mime(name), content, origin="computer_export")
            text = f"Đã chép {name} ({_size(len(content))}) vào file của hội thoại ({saved['file_id']})."
        else:
            try:
                name, _mime_type, content = self.files.read(call, str(call.args.get("file") or ""),
                                                            limit=settings.max_upload_bytes)
            except LookupError:
                return _error("bad_input", "Không có file đó trong hội thoại (hoặc file quá lớn).")
            path = conn.desktop.write_file(name, content, limit=settings.max_upload_bytes)
            saved = {"name": name, "size": len(content)}
            text = f"Đã chép {name} vào {path} trên máy tính."
        shot = conn.screenshot()
        action_id = self._record(lease, call, redact_args(call.member, call.args), detail, "allowed", text, "", "",
                                 shot, started)
        self.sessions.touch(lease)
        return ComputerOutcome(status="ok", text=text, images=[shot] if shot else [], action_id=action_id,
                               files=[saved] if call.member == "export_file" else [])

    def _downloads(self, call: ComputerCall, conn: _Connection, changes: list[dict]) -> list[dict]:
        if conn.rpc is None:
            return []
        state = conn.state()
        saved, acked = [], []
        for item in state.get("downloads") or []:
            if item.get("acked"):
                continue
            if item.get("state") == "completed":
                try:
                    data = base64.b64decode(conn.rpc.call("file.read", {"area": "Downloads", "name": item["guid"],
                                                                        "limit": self.sessions.settings.max_download_bytes},
                                                          timeout=60)["data"])
                    stored = self.files.save(call, item["name"], _mime(item["name"]), data, origin="computer_download")
                    saved.append({**stored, "name": item["name"], "size": len(data)})
                    changes.append({"type": "download_completed", "download_id": item["guid"], "name": item["name"],
                                    "url": str(item.get("url") or ""), "path": item["name"], "size_bytes": len(data)})
                except Exception as exc:  # file quá cỡ/không đọc được: báo model, không làm hỏng lời gọi
                    logger.warning("computer: không nhận được file tải xuống %s: %s", item.get("name"), exc)
                    changes.append({"type": "download_failed", "download_id": item["guid"], "name": item["name"],
                                    "url": str(item.get("url") or ""), "error": "not_saved"})
                acked.append(item["guid"])
            elif item.get("state") == "canceled":
                changes.append({"type": "download_failed", "download_id": item["guid"], "name": item["name"],
                                "url": str(item.get("url") or ""), "error": item.get("error") or "canceled"})
                acked.append(item["guid"])
            elif item.get("state") == "inProgress":
                changes.append({"type": "download_started", "download_id": item["guid"], "name": item["name"],
                                "url": str(item.get("url") or "")})
        if acked:
            try:
                conn.rpc.call("downloads.ack", {"guids": acked}, timeout=10)
            except SessiondError:
                pass
        return saved

    # --- trace ---

    def _record(self, lease, call, args, classification, decision, outcome, url, title, shot, started) -> str:
        return self.sessions.record_action(
            lease, run_id=call.run_id, call_id=call.call_id, member=call.member, args=args,
            classification=classification.get("level", "interact") if isinstance(classification, dict) else "interact",
            reason=classification.get("reason") if isinstance(classification, dict) else None, decision=decision,
            outcome=outcome, url=url, title=title, screenshot=shot, duration_ms=int((self._clock() - started) * 1000))

    def _decide(self, action_id: str, decision: str, outcome: str | None, shot: bytes | None, *, url: str | None = None,
                title: str | None = None, duration_ms: int | None = None) -> None:
        self.sessions.decide_action(action_id, decision=decision, outcome=outcome, screenshot=shot, url=url,
                                    title=title, duration_ms=duration_ms)

    def decline(self, org_id: str, action_id: str, *, reason: str = "denied") -> None:
        """Người từ chối / bỏ qua bước (graph gọi khi quyết định không phải duyệt)."""
        self.sessions.decide_action(action_id, decision="denied", outcome=reason, org_id=org_id)


def _check_args(member: str, args: dict[str, Any]) -> str | None:
    text = args.get("text")
    if text is not None and (not isinstance(text, str) or len(text) > TEXT_LIMIT):
        return f"text phải là chuỗi tối đa {TEXT_LIMIT} ký tự"
    for name in ("duration",):
        if name in args and args[name] is not None:
            try:
                value = float(args[name])
            except (TypeError, ValueError):
                return f"{name} phải là số giây"
            if not 0 <= value <= 30:
                return f"{name} trong 0–30 giây"
    if member == "type" and not text:
        return "type cần text"
    if member == "navigate" and not str(args.get("url") or "").strip():
        return "navigate cần url"
    if member in ("request_sign_in", "handoff") and not str(args.get("reason") or "").strip():
        return f"{member} cần reason"
    if member == "file_upload" and not args.get("files"):
        return "file_upload cần files (tên file trong hội thoại)"
    return None


def _describe(member: str, args: dict[str, Any], name: str) -> str:
    """Bước chờ duyệt, cho câu hỏi duyệt trong hội thoại và cho model: theo ngôn ngữ của requester (Spec 140 §8e)."""
    label = f"“{name[:80]}”" if name else ""
    if member in ("navigate", "new_tab"):
        return platform_message("computer.describe.open", url=str(args.get("url", ""))[:200])
    if member == "file_upload":
        return platform_message("computer.describe.upload",
                                files=", ".join(str(item) for item in args.get("files") or [])[:200])
    if member in ("key", "hold_key"):
        keys = str(args.get("text", ""))[:40]
        return (platform_message("computer.describe.key_in", keys=keys, target=label) if label
                else platform_message("computer.describe.key", keys=keys))
    if member in ("type", "form_input"):
        return (platform_message("computer.describe.type", target=label) if label
                else platform_message("computer.describe.type_focused"))
    if member == "handle_dialog":
        return platform_message("computer.describe.dialog")
    return (platform_message("computer.describe.click", target=label) if label
            else platform_message("computer.describe.other", member=member))


def _desktop_offset(args: dict[str, Any], page_point: tuple[int, int]) -> tuple[int, int]:
    point = args.get("start_coordinate") or args.get("coordinate")
    if isinstance(point, (list, tuple)) and len(point) == 2:
        return int(point[0]) - page_point[0], int(point[1]) - page_point[1]
    return 0, 0


def _device_site(decision, host: str, sites: list[str]):
    """Máy của chính người dùng: host org cho phép mà người chưa cho phép trên máy → `ask` lý do `device_site`."""
    if decision is None or decision.verdict != "allow" or not host or site_allowed(host, sites):
        return decision
    return HostDecision("ask", DEVICE_SITE)


def _error(code: str, text: str, *, action_id: str | None = None,
           classification: dict | None = None) -> ComputerOutcome:
    return ComputerOutcome(status="error", text=text, code=code, action_id=action_id, classification=classification)


def _size(size: int) -> str:
    return f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{max(1, size // 1024)} KB"


def _mime(name: str) -> str:
    import mimetypes
    return mimetypes.guess_type(name)[0] or "application/octet-stream"
