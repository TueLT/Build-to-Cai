"""Route máy tính của agent `/api/v1/computer` (Spec 171 §6, Spec 172 §4/§7; north star PC-1..PC-8, AD-7, AD-10).

Quyền (mọi quyết định qua `PlatformServices.authorize`, có audit):
- **Chủ phiên** (người mà agent làm việc cho): `identity.read` (xem) / `identity.link` (điều khiển, đăng nhập, kết thúc,
  đặt lại) trên principal của chính mình (owner rule S2). Phiên phải của chính họ; phiên của người khác → 404 (che
  sự tồn tại, như item riêng khác).
- **Admin org**: `connector.manage` trên org — danh sách phiên của org, kết thúc phiên, trace, chính sách mạng, đặt lại
  máy của agent. Admin không xem khung hình (có thể chứa dữ liệu riêng của người dùng).

Đăng nhập riêng chỉ khi phiên có thẻ đăng nhập đang mở (agent đã gọi `request_sign_in`). Giá trị người nhập không
log, không trace; chỉ mã hoá vào DB khi người chọn lưu.
"""

import base64
import json
import time
from dataclasses import dataclass
from typing import Any, Literal

from api.errors import ApiError
from computer.browser import BrowserDriver, BrowserError
from computer.cdp import CDPConnection, CDPError
from computer.netpolicy import PolicyError
from computer.service import ComputerError, ComputerSessions, SessionInfo, SessionKey
from computer.settings import computer_settings
from computer.signin import PageFields, fill, read_fields, saved_values
from governance import crypto
from governance.auth.actions import Action, ResourceType
from harness.runtime.types import SourceRef
from task_services.org_context import acting_in_org
from task_services.platform import Conflict, Denied, NotFound

LIVE_TICKET_PURPOSE = "computer.live"
LIVE_TICKET_SECONDS = 60
_ERROR_STATUS = {"computer_session_lost": 409, "computer_busy": 409, "computer_user_control": 409, "computer_starting": 409,
                 "computer_capacity": 503, "computer_unavailable": 503}


@dataclass(frozen=True)
class LiveGrant:
    session: SessionInfo
    principal_id: str


def _not_found() -> ApiError:
    return ApiError(404, "computer_session_not_found", "Không có phiên máy tính này.")


def _computer_error(exc: ComputerError) -> ApiError:
    return ApiError(_ERROR_STATUS.get(exc.code, 409), exc.code, str(exc), retryable=exc.code != "computer_session_lost")


def _require_crypto() -> None:
    """Vé live view và mật khẩu đã lưu cần khóa chủ của deployment; thiếu thì báo 503 trước khi làm gì trên trang."""
    try:
        crypto.default_envelope()
    except crypto.CryptoUnavailable:
        raise ApiError(503, "computer_unavailable", "Deployment chưa cấu hình khóa mã hóa cho máy tính của agent.",
                       retryable=False) from None


def _browser_error(exc: BrowserError) -> ApiError:
    status = 409 if exc.code in ("page_changed", "computer_session_lost") else 422
    return ApiError(status, exc.code, exc.message)


def session_view(info: SessionInfo) -> dict[str, Any]:
    data = info.to_json()
    data["title"] = data.pop("current_title")
    data["url"] = data.pop("current_url")
    data.pop("blocked_hosts", None)
    data["blocked"] = [{"host": host, "count": count} for host, count in info.blocked_hosts.items()][:50]
    return data


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class ComputerServices:
    def __init__(self, services: Any, sessions: ComputerSessions | None = None) -> None:
        self.services = services
        self._sessions = sessions

    @property
    def sessions(self) -> ComputerSessions:
        if self._sessions is None:
            self._sessions = ComputerSessions(self.services.engine, settings=computer_settings())
        return self._sessions

    # --- quyền ---

    def _self(self, caller: str, action: Action, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, action, ResourceType.IDENTITY, context.initiator_user_id,
                                payload_digest=digest)
        return context

    def _admin(self, caller: str, digest: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                payload_digest=digest)
        return context

    def _owned(self, caller: str, session_id: str, action: Action, digest: str) -> tuple[Any, SessionInfo]:
        context = self._self(caller, action, digest)
        info = self.sessions.session(session_id)
        if info is None or info.org_id != context.org_id or info.principal_id != context.initiator_user_id:
            raise _not_found()
        return context, info

    def _owned_or_admin(self, caller: str, session_id: str, digest: str) -> tuple[Any, SessionInfo, bool]:
        """Chủ phiên, hoặc admin org (chỉ khi người gọi không phải chủ phiên)."""
        context = self.services.viewer(caller)
        info = self.sessions.session(session_id)
        if info is None or info.org_id != context.org_id:
            raise _not_found()
        if info.principal_id == context.initiator_user_id:
            self.services.authorize(context, Action.IDENTITY_READ, ResourceType.IDENTITY, context.initiator_user_id,
                                    payload_digest=digest)
            return context, info, False
        try:
            self.services.authorize(context, Action.CONNECTOR_MANAGE, ResourceType.CONNECTOR, context.org_id,
                                    payload_digest=digest)
        except Denied:
            raise _not_found() from None  # phiên của người khác: che sự tồn tại như phiên không có
        return context, info, True

    # --- phiên ---

    def list_sessions(self, caller: str, scope: Literal["mine", "org"]) -> dict[str, Any]:
        if scope == "org":
            context = self._admin(caller, "computer.sessions:org")
            items = self.sessions.list_sessions(context.org_id)
        else:
            context = self._self(caller, Action.IDENTITY_READ, "computer.sessions:mine")
            items = self.sessions.list_sessions(context.org_id, principal_id=context.initiator_user_id)
        return {"items": [session_view(info) for info in items]}

    def get_session(self, caller: str, session_id: str) -> dict[str, Any]:
        _context, info = self._owned(caller, session_id, Action.IDENTITY_READ, f"computer.session:{session_id}")
        return session_view(info)

    def control(self, caller: str, session_id: str, action: Literal["take", "return"]) -> dict[str, Any]:
        context, _info = self._owned(caller, session_id, Action.IDENTITY_LINK, f"computer.control:{action}")
        try:
            if action == "take":
                info = self.sessions.take_control(session_id, principal_id=context.initiator_user_id)
            else:
                info = self.sessions.return_control(session_id, principal_id=context.initiator_user_id)
        except ComputerError as exc:
            raise _computer_error(exc) from None
        return session_view(info)

    def end(self, caller: str, session_id: str) -> dict[str, Any]:
        context, _info, _admin = self._owned_or_admin(caller, session_id, f"computer.end:{session_id}")
        ended = self.sessions.end(session_id, reason="user_ended", actor_id=context.initiator_user_id)
        info = self.sessions.session(session_id)
        return {"ended": ended, "session": session_view(info) if info else None}

    def actions(self, caller: str, session_id: str, after_seq: int | None, limit: int) -> dict[str, Any]:
        context, _info, _admin = self._owned_or_admin(caller, session_id, f"computer.actions:{session_id}")
        rows = self.sessions.list_actions(context.org_id, session_id, after_seq=after_seq, limit=limit)
        return {"items": [_action_view(row) for row in rows]}

    def screenshot(self, caller: str, action_id: str) -> bytes:
        context = self.services.viewer(caller)
        row = self.sessions.action(action_id)
        if row is None or row["org_id"] != context.org_id or not row.get("screenshot_digest"):
            raise ApiError(404, "computer_screenshot_not_found", "Không có ảnh chụp này.")
        self._owned_or_admin(caller, row["session_id"], f"computer.screenshot:{action_id}")
        return self.sessions.screenshot(context.org_id, row["screenshot_digest"])

    def source(self, context: Any, source_id: str, parsed: tuple[str, str], expected_hash: str) -> dict[str, Any]:
        """Nguồn `browser:`/`computer:<action_id>` của citation (caller đã authorize `source.read` trên nguồn này)."""
        tool, action_id = parsed
        stored = self.sessions.evidence(context.org_id, action_id)
        if stored is None:
            raise NotFound("Không tìm thấy trang đã đọc cho citation này (trace có thể đã được dọn).")
        if stored["hash"] != expected_hash:
            raise Conflict("Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.")
        ref = SourceRef(source_id=source_id, connection_ref=f"computer:{tool}", provider="computer",
                        locator=stored["url"] or f"{tool}://{stored['session_id']}", source_version=f"action:{action_id}",
                        content_hash=stored["hash"], citation_ref=(stored["title"] or stored["url"] or source_id)[:300],
                        synthetic=False, access_ref=f"tool:{tool}")
        return {"source_ref": ref.model_dump(mode="json"), "kind": "tool",
                "title": stored["title"] or stored["url"] or tool, "body": stored["text"], "rows": [],
                "passage_locator": stored["url"]}

    # --- live view (Spec 171 §2) ---

    def live_ticket(self, caller: str, session_id: str) -> dict[str, Any]:
        """Vé một phút cho websocket live view: websocket không mang header danh tính/org như fetch, nên quyền kiểm ở
        đây (fetch có Idempotency-Key, trang khác không lấy được vé) rồi vé mã hoá gắn với phiên + người + org."""
        context, info = self._owned(caller, session_id, Action.IDENTITY_READ, f"computer.live:{session_id}")
        if info.status not in ("starting", "ready"):
            raise _computer_error(ComputerError("computer_session_lost", "Phiên đã kết thúc."))
        _require_crypto()
        payload = {"s": session_id, "p": context.initiator_user_id, "e": int(time.time()) + LIVE_TICKET_SECONDS}
        sealed = crypto.seal_text(context.org_id, LIVE_TICKET_PURPOSE, json.dumps(payload, separators=(",", ":")))
        ticket = _b64(json.dumps({"o": context.org_id, "t": sealed}, separators=(",", ":")).encode())
        return {"ticket": ticket, "expires_in": LIVE_TICKET_SECONDS,
                "path": f"/api/v1/computer/sessions/{session_id}/live"}

    def open_live(self, session_id: str, ticket: str, *, cookie_principal: str | None) -> LiveGrant:
        try:
            outer = json.loads(_unb64(ticket))
            org_id = str(outer["o"])
            data = json.loads(crypto.open_text(org_id, LIVE_TICKET_PURPOSE, outer["t"]))
        except (ValueError, KeyError, TypeError, crypto.CryptoError):
            raise Denied("live_ticket_invalid") from None
        if data.get("s") != session_id or int(data.get("e", 0)) < time.time():
            raise Denied("live_ticket_invalid")
        principal = str(data.get("p"))
        if cookie_principal is not None and cookie_principal != principal:
            raise Denied("live_ticket_invalid")
        # Websocket không qua middleware phạm vi của request: org lấy từ vé đã giải mã bằng khoá của chính org đó.
        with acting_in_org(org_id):
            info = self.sessions.session(session_id)
        if info is None or info.org_id != org_id or info.principal_id != principal:
            raise Denied("live_ticket_invalid")
        return LiveGrant(session=info, principal_id=principal)

    def live_connect(self, grant: LiveGrant):
        """(backend, handle, phiên) để nối màn hình của phiên trong vé."""
        with acting_in_org(grant.session.org_id):
            return self.sessions.connect_info(grant.session.session_id)

    def live_state(self, grant: LiveGrant) -> dict[str, Any] | None:
        with acting_in_org(grant.session.org_id):
            info = self.sessions.session(grant.session.session_id)
        if info is None:
            return None
        return {"status": info.status, "controller": info.controller, "url": info.current_url,
                "title": info.current_title, "waiting_for_user": info.hold_until is not None,
                "controller_principal_id": info.controller_principal_id, "active_target_id": info.active_target_id}

    # --- đăng nhập riêng (Spec 171 §3–§4) ---

    def _sign_in_step(self, caller: str, session_id: str, digest: str) -> tuple[Any, SessionInfo]:
        context, info = self._owned(caller, session_id, Action.IDENTITY_LINK, digest)
        if self.sessions.open_human_step(session_id) is None:
            raise ApiError(409, "no_sign_in_request", "Agent chưa xin đăng nhập trong phiên này.")
        return context, info

    def _with_page(self, session_id: str, work):
        try:
            backend, handle, info = self.sessions.connect_info(session_id)
        except ComputerError as exc:
            raise _computer_error(exc) from None
        url, headers = backend.cdp_endpoint(handle)
        try:
            with CDPConnection(url, headers) as conn:
                driver = BrowserDriver(conn, viewport=info.viewport, active_target=info.active_target_id)
                return work(driver)
        except BrowserError as exc:
            raise _browser_error(exc) from None
        except CDPError:
            raise _computer_error(ComputerError("computer_session_lost", "Mất kết nối tới máy tính.")) from None

    def sign_in_fields(self, caller: str, session_id: str) -> dict[str, Any]:
        context, info = self._sign_in_step(caller, session_id, f"computer.sign_in_fields:{session_id}")
        page = self._with_page(session_id, read_fields)
        saved = self.sessions.logins(context.org_id, context.initiator_user_id, agent_id=info.agent_id,
                                     origin=page.origin) if page.origin else []
        return {"url": page.url, "origin": page.origin, "fields": [f.to_json() for f in page.fields],
                "saved_logins": [login.to_json() for login in saved]}

    def sign_in(self, caller: str, session_id: str, values: dict[str, str], *, submit: bool, save: bool,
                origin: str) -> dict[str, Any]:
        # Không đưa giá trị vào digest/audit: chỉ số ô.
        context, info = self._sign_in_step(caller, session_id, f"computer.sign_in:{session_id}:{len(values)}")
        if save:
            _require_crypto()

        def work(driver: BrowserDriver) -> tuple[PageFields, int]:
            page = read_fields(driver)
            if page.origin != origin:
                raise BrowserError("page_changed", "Trang đã đổi; làm mới danh sách ô.")
            known = {f.field_id for f in page.fields}
            if not set(values) <= known:
                raise BrowserError("page_changed", "Ô không còn trên trang; làm mới danh sách ô.")
            return page, fill(driver, values, submit=submit, expected_origin=origin)

        page, count = self._with_page(session_id, work)
        saved = None
        if save:
            kinds = {f.field_id: f.kind for f in page.fields}
            username = next((v for k, v in values.items() if kinds.get(k) == "username"), "")
            password = next((v for k, v in values.items() if kinds.get(k) == "password"), "")
            if not username or not password:
                raise ApiError(422, "saved_login_incomplete", "Cần cả tài khoản và mật khẩu để lưu.")
            key = SessionKey(info.org_id, info.agent_id, info.principal_id, info.kind)
            saved = self.sessions.save_login(key, origin=page.origin, username=username, password=password).to_json()
        self.sessions.record_sign_in(info, actor_id=context.initiator_user_id, how="private", origin=page.origin,
                                     fields=count, submitted=submit)
        return {"filled": count, "submitted": submit, "saved_login": saved}

    def sign_in_saved(self, caller: str, session_id: str, login_id: str, *, submit: bool) -> dict[str, Any]:
        context, info = self._sign_in_step(caller, session_id, f"computer.sign_in_saved:{login_id}")
        _require_crypto()
        key = SessionKey(info.org_id, info.agent_id, info.principal_id, info.kind)

        def work(driver: BrowserDriver) -> tuple[str, int]:
            page = read_fields(driver)
            try:
                username, password = self.sessions.use_login(key, login_id=login_id, origin=page.origin)
            except LookupError:
                raise ApiError(404, "saved_login_not_found", "Không có mật khẩu đã lưu cho trang này.") from None
            values = saved_values(page.fields, username, password)
            if not values:
                raise BrowserError("page_changed", "Trang không có ô đăng nhập; làm mới danh sách ô.")
            return page.origin, fill(driver, values, submit=submit, expected_origin=page.origin)

        origin, count = self._with_page(session_id, work)
        self.sessions.record_sign_in(info, actor_id=context.initiator_user_id, how="saved", origin=origin,
                                     fields=count, submitted=submit)
        return {"filled": count, "submitted": submit, "saved_login": None}

    # --- mật khẩu đã lưu, đặt lại máy (PC-4, PC-8) ---

    def saved_logins(self, caller: str) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_READ, "computer.saved_logins")
        items = self.sessions.logins(context.org_id, context.initiator_user_id)
        return {"items": [login.to_json() for login in items]}

    def delete_saved_login(self, caller: str, login_id: str) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_LINK, f"computer.saved_login_delete:{login_id}")
        if not self.sessions.delete_login(context.org_id, context.initiator_user_id, login_id):
            raise ApiError(404, "saved_login_not_found", "Không có mật khẩu đã lưu này.")
        return {"deleted": True}

    def reset_mine(self, caller: str, agent_id: str, *, logins: bool) -> dict[str, Any]:
        context = self._self(caller, Action.IDENTITY_LINK, f"computer.reset:{agent_id}")
        return self.sessions.reset(context.org_id, agent_id=agent_id, principal_id=context.initiator_user_id,
                                   actor_id=context.initiator_user_id, logins=logins)

    # --- quản trị (AD-7, AD-10) ---

    def can_manage_policy(self, caller: str) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với `policy` (Cài đặt › Mạng máy tính)."""
        try:
            self._admin(caller, "computer.policy:read")
        except Denied:
            return False
        return True

    def policy(self, caller: str) -> dict[str, Any]:
        context = self._admin(caller, "computer.policy:read")
        policy, version = self.sessions.policy(context.org_id)
        return {**policy.to_json(), "version": version, "deployment_deny": list(self.sessions.settings.deny_domains)}

    def set_policy(self, caller: str, body: dict[str, Any], expected_version: int) -> dict[str, Any]:
        context = self._admin(caller, f"computer.policy:{expected_version}")
        try:
            policy, version = self.sessions.set_policy(context.org_id, body, actor_id=context.initiator_user_id,
                                                       expected_version=expected_version)
        except PolicyError as exc:
            raise ApiError(422, "invalid_policy", str(exc)) from None
        except ValueError:  # version_conflict
            raise ApiError(409, "version_conflict", "Chính sách vừa được người khác sửa; tải lại rồi thử lại.",
                           retryable=True) from None
        return {**policy.to_json(), "version": version, "deployment_deny": list(self.sessions.settings.deny_domains)}

    def admin_reset(self, caller: str, agent_id: str, principal_id: str | None, *, logins: bool) -> dict[str, Any]:
        context = self._admin(caller, f"computer.admin_reset:{agent_id}:{principal_id or '*'}")
        return self.sessions.reset(context.org_id, agent_id=agent_id, principal_id=principal_id,
                                   actor_id=context.initiator_user_id, logins=logins)


# Args của trace mà người xem thấy (Spec 172 §7): trang mở, tên phần tử, site cần đăng nhập, cách đăng nhập riêng. Chữ agent
# gõ (`text`, `value`) không ra API; phím tắt (`key`) là tổ hợp phím, không phải nội dung.
_VISIBLE_ARGS = ("url", "ref_name", "site", "how", "submitted")


def _action_view(row: dict[str, Any]) -> dict[str, Any]:
    view = {key: row.get(key) for key in ("action_id", "session_id", "run_id", "agent_id", "member", "classification",
                                          "reason", "decision", "outcome", "url", "title", "has_screenshot", "actor",
                                          "started_at", "duration_ms", "seq")}
    args = row.get("args") or {}
    visible = {key: args[key] for key in _VISIBLE_ARGS if key in args}
    if row.get("member") in ("key", "hold_key") and isinstance(args.get("text"), str):
        visible["text"] = args["text"][:40]
    view["args"] = visible
    return view
