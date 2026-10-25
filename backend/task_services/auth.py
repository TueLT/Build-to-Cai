"""Đăng nhập bằng Google và phiên cookie (Spec 057 §1).

- **Bắt đầu** (`start`): state + nonce ngẫu nhiên một lần, chỉ lưu hash (`google_signin_states`, TTL 10 phút); PKCE S256
  với verifier suy ra từ state (`integrations.google_signin`). `next` chỉ nhận đường dẫn tương đối của web.
- **Callback**: state phải khớp cookie `cai_signin_state` của chính trình duyệt đã bắt đầu (chống login CSRF) và còn hạn,
  tiêu thụ đúng một lần; đổi code, xác minh ID token (chữ ký JWKS, `iss`, `aud`, `exp`, `nonce`), bắt buộc
  `email_verified`. Khớp người: theo `sub` đã lưu; chưa có `sub` → theo email admin đã nhập (không phân biệt hoa thường) và
  lưu `sub`. Không khớp / người bị tắt / dòng email đã gắn `sub` khác → về `/login?error=google_not_linked` (không lộ tồn
  tại), audit `auth.signin_denied` với email đã che một phần. Khớp → phiên mới 7 ngày (chỉ lưu HMAC của token), audit
  `auth.signed_in`.
- **Phiên**: cookie `cai_session` (httpOnly, `SameSite=Lax`, `Secure` khi `CAI_ENV` khác `local`). `resolve_session`
  (dùng ở `api.dev_identity.verified_user_id`) chỉ nhận phiên chưa thu hồi, chưa hết hạn, của principal user active.
- **Đăng xuất**: thu hồi phiên của cookie đang gửi, audit `auth.signed_out`; cookie lạ/hết hạn → chỉ xóa cookie.
- `me`: danh tính đã xác minh của request (`identity.read` trên chính mình, owner rule S2) + cách đăng nhập.
- **Kết nối Calendar ngay sau đăng nhập** (sửa 06/10/2026): đăng nhập thành công mà org đã bật tài khoản cá nhân
  (`user_oauth`) và người này chưa kết nối / cần kết nối lại → thay vì về `next`, chuyển trình duyệt tới màn đồng ý
  của Google với **cùng** email vừa đăng nhập (`ConnectorServices.chain_link_after_signin`); server MCP đưa trình duyệt
  về `GET /api/v1/auth/google/calendar-return?next=…` → `next` kèm `calendar=connected|skipped|error`
  (`calendar_return`). Không đủ điều kiện hoặc lỗi → về `next` như trước.
- **Tự đăng ký org** (Spec 098 §1): tài khoản Google chưa liên kết với ai (`google_account_not_linked`) khi
  `CAI_SIGNUP_DAILY_LIMIT` > 0 → cookie `cai_signup` (ký HMAC bằng `CAI_SESSION_SECRET`, 30 phút, chỉ gửi tới
  `/api/v1/auth/signup`) rồi về `/signup` thay vì `google_not_linked`; chưa tạo phiên. Form tạo org ở
  `task_services.signup`.
- **Nhận lời mời** (Spec 114): bắt đầu với `next=/invite` → tài khoản chưa liên kết luôn nhận cookie `cai_signup` và về
  `/invite` (kể cả khi tự đăng ký tắt); tài khoản đã thuộc một tổ chức đăng nhập như thường rồi về
  `/invite?account=member` (không nhận được lời mời, trang báo).

Token, code, secret không bao giờ vào log/audit/response.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, func, insert, select, update

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from integrations.google_signin import GoogleSigninClient, SigninError, authorization_url, default_client, sha256_hex
from persistence.audit import UNKNOWN_ORG_ID, append_audit
from persistence.google_identities import by_email, by_sub, identities_of, store_sub
from persistence.identity import user_memberships, working_orgs
from persistence.orgs import root_org
from persistence.rate_limits import FixedWindow
from persistence.schema import (
    google_signin_states, member_profiles, orgs, principals, role_memberships, template_current, user_sessions,
)
from runtime_config import (
    SESSION_TOUCH_SECONDS, SESSION_TTL_SECONDS, SIGNIN_STATE_TTL_SECONDS, SIGNUP_TICKET_TTL_SECONDS,
    GoogleSigninSettings, deployment_environment, google_signin_settings, session_idle_seconds, session_secret,
    signin_start_limit, signup_daily_limit,
)
from task_services.connectors import ConnectorServices
from task_services.org_context import requested_org, reset_requested_org, set_requested_org
from task_services.platform import PlatformServices, utcnow
from persistence.tenancy import bind_request_org, system_scope

SESSION_COOKIE = "cai_session"
STATE_COOKIE = "cai_signin_state"
STATE_COOKIE_PATH = "/api/v1/auth/google"
LOGIN_PATH = "/login"
MAX_NEXT_CHARS = 512
# Mã lỗi trả về trang đăng nhập của web (`/login?error=<mã>`).
ERROR_NOT_LINKED = "google_not_linked"
ERROR_CANCELLED = "google_cancelled"
ERROR_FAILED = "google_failed"
# Spec 112 §7: lần bắt đầu đăng nhập Google mỗi 10 phút theo IP rút gọn (bộ đếm bền dùng chung mọi instance).
SIGNIN_START_WINDOW = FixedWindow("signin-start", 600)
# Sửa 06/10/2026: trang MCP server đưa trình duyệt về sau bước kết nối Calendar nối tiếp đăng nhập (qua proxy của web,
# cùng origin với `CAI_GOOGLE_MCP_RETURN_URL`), và tham số đánh dấu kết quả gắn vào `next`.
CALENDAR_RETURN_PATH = "/api/v1/auth/google/calendar-return"
CALENDAR_PARAM = "calendar"
_CALENDAR_OUTCOMES = {"connected": "connected", "denied": "skipped"}
# Spec 098 §1: tài khoản Google chưa thuộc org nào → form tạo tổ chức của web, kèm cookie ký chỉ gửi tới route signup.
SIGNUP_PATH = "/signup"
# Spec 114: trang nhận lời mời của web (token ở phần `#`, không gửi lên server).
INVITE_PATH = "/invite"
SIGNUP_COOKIE = "cai_signup"
SIGNUP_COOKIE_PATH = "/api/v1/auth/signup"
MAX_SIGNUP_TICKET_CHARS = 2048
_SIGNUP_TICKET_DOMAIN = b"cai-signup-v1."
_CONNECTOR_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_REASON_RE = re.compile(r"^[a-z0-9_]{1,64}$")


class GoogleSigninDisabled(Exception):
    """Thiếu cấu hình đăng nhập Google (API trả 404 `google_signin_disabled`)."""


@dataclass(frozen=True)
class SigninStart:
    authorization_url: str
    state: str


@dataclass(frozen=True)
class SigninResult:
    """Kết quả callback: `redirect` (đường dẫn web tương đối, hoặc authorization URL của bước kết nối Calendar nối
    tiếp); `session_token` chỉ có khi đăng nhập thành công; `signup_ticket` khi chuyển tới form tạo tổ chức (Spec 098)."""

    redirect: str
    session_token: str | None = None
    signup_ticket: str | None = None


@dataclass(frozen=True)
class SignupTicket:
    """Tài khoản Google đã xác minh (ID token) chưa thuộc org nào, giữ giữa callback và form tạo tổ chức (Spec 098)."""

    sub: str
    email: str
    name: str | None
    expires_at: int


@dataclass(frozen=True)
class Device:
    """Thiết bị mở phiên (Spec 112 §2): User-Agent đã cắt 256 ký tự, IP rút gọn (/24, /48). Chỉ để hiển thị."""

    user_agent: str | None = None
    ip_hint: str | None = None


@dataclass(frozen=True)
class ResolvedSession:
    session_id: str
    org_id: str
    principal_id: str


def secure_cookies() -> bool:
    """`Secure` cho cookie phiên ở mọi môi trường trừ `local` (http://localhost)."""
    return deployment_environment() != "local"


def session_token_hash(secret: str, token: str) -> str:
    return hmac.new(secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def safe_next(value: str | None) -> str:
    """Chỉ đường dẫn tương đối của web (`/…`, không `//`, không `\\`, không vào `/api/`); khác → `/`."""
    if not value or len(value) > MAX_NEXT_CHARS or not value.startswith("/") or value.startswith("//"):
        return "/"
    if "\\" in value or any(ord(char) < 32 for char in value) or value.startswith("/api/") or value == "/api":
        return "/"
    return value


def mask_email(email: str) -> str:
    """`an.nguyen@example.test` → `an***@example.test` (audit của lần đăng nhập bị từ chối không giữ email đầy đủ)."""
    local, _, domain = email.partition("@")
    return f"{local[:2]}***@{domain}" if domain else "***"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _ticket_signature(secret: str, payload: str) -> str:
    return _b64(hmac.new(secret.encode("utf-8"), _SIGNUP_TICKET_DOMAIN + payload.encode("ascii"),
                         hashlib.sha256).digest())


def issue_signup_ticket(secret: str, *, sub: str, email: str, name: str | None, now: float) -> str:
    """`<payload base64url>.<HMAC-SHA256 base64url>`; payload `{sub, email, name, exp}` (Spec 098 §1)."""
    payload = _b64(json.dumps({"sub": sub, "email": email, "name": name, "exp": int(now) + SIGNUP_TICKET_TTL_SECONDS},
                              separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_ticket_signature(secret, payload)}"


def read_signup_ticket(secret: str | None, token: str | None, *, now: float) -> SignupTicket | None:
    """Ticket hợp lệ (đúng chữ ký, chưa hết hạn, đủ field) hoặc None."""
    if secret is None or not token or len(token) > MAX_SIGNUP_TICKET_CHARS or token.count(".") != 1:
        return None
    payload, signature = token.split(".")
    if not hmac.compare_digest(signature, _ticket_signature(secret, payload)):
        return None
    try:
        data = json.loads(_unb64(payload))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    sub, email, name, expires_at = data.get("sub"), data.get("email"), data.get("name"), data.get("exp")
    if not (isinstance(sub, str) and sub and isinstance(email, str) and email and isinstance(expires_at, int)):
        return None
    if expires_at <= now:
        return None
    return SignupTicket(sub=sub, email=email, name=name if isinstance(name, str) else None, expires_at=expires_at)


def login_redirect(error: str) -> str:
    return f"{LOGIN_PATH}?{urlencode({'error': error})}"


def _with_query(path: str, params: dict[str, str]) -> str:
    parts = urlsplit(path)
    query = "&".join(item for item in (parts.query, urlencode(params)) if item)
    return f"{parts.path}?{query}" + (f"#{parts.fragment}" if parts.fragment else "")


def calendar_return(next_path: str | None, *, oauth: str | None, reason: str | None, connector: str | None) -> str:
    """Kết quả bước kết nối Calendar nối tiếp đăng nhập (tham số `oauth`/`reason`/`connector` server MCP gắn) → `next`
    kèm `calendar=connected|skipped|error` (+ `connector`, `reason` khi lỗi, ví dụ `account_mismatch`). Hủy/từ chối ở
    Google (`oauth=denied`) = `skipped`: người dùng vẫn vào cAI."""
    outcome = _CALENDAR_OUTCOMES.get(oauth or "", "error")
    params = {CALENDAR_PARAM: outcome}
    if connector and _CONNECTOR_RE.match(connector):
        params["connector"] = connector
    if outcome == "error" and reason and _REASON_RE.match(reason):
        params["reason"] = reason
    return _with_query(safe_next(next_path), params)


def resolve_session(engine, token: str) -> ResolvedSession | None:
    """Phiên còn hiệu lực của cookie: chưa thu hồi, chưa hết hạn tuyệt đối, chưa quá hạn không dùng
    (`CAI_SESSION_IDLE_SECONDS`, Spec 112 §1), principal user active. Thiếu `CAI_SESSION_SECRET` → None (không chấp nhận
    phiên nào). Phiên hợp lệ thì kéo `last_seen_at`, tối đa một lần ghi mỗi `SESSION_TOUCH_SECONDS`."""
    secret = session_secret()
    if secret is None or not token or len(token) > 256:
        return None
    idle = timedelta(seconds=session_idle_seconds())
    with engine.connect() as conn:
        row = conn.execute(
            select(user_sessions.c.session_id, user_sessions.c.org_id, user_sessions.c.principal_id)
            .join(principals, (principals.c.org_id == user_sessions.c.org_id)
                  & (principals.c.principal_id == user_sessions.c.principal_id))
            .where(user_sessions.c.token_hash == session_token_hash(secret, token),
                   user_sessions.c.revoked_at.is_(None), user_sessions.c.expires_at > func.now(),
                   user_sessions.c.last_seen_at > func.now() - idle,
                   principals.c.status == "active", principals.c.kind == "user")
        ).one_or_none()
        if row is None:
            return None
        touched = conn.execute(
            update(user_sessions)
            .where(user_sessions.c.session_id == row.session_id,
                   user_sessions.c.last_seen_at < func.now() - timedelta(seconds=SESSION_TOUCH_SECONDS))
            .values(last_seen_at=func.now())
        ).rowcount
        if touched:
            conn.commit()
    return ResolvedSession(session_id=row.session_id, org_id=row.org_id, principal_id=row.principal_id)


def dev_personas(engine) -> list[dict[str, Any]]:
    """Người mẫu cho màn đăng nhập (chỉ gọi khi dev identity bật): người (kind `user`, active) của mỗi org gốc active,
    nhóm theo org, kèm tên Template và tên role theo version hiện hành; org chưa có Template bị bỏ qua. Space không
    liệt kê riêng: thành viên space luôn là thành viên org gốc (Spec 087 Q2) và chọn space bằng bộ chuyển org sau khi
    đăng nhập."""
    from template.repository import load_template

    out: list[dict[str, Any]] = []
    with system_scope("dev identity: người mẫu của mọi org gốc (chỉ local/test/demo)"), engine.connect() as conn:
        roots = conn.execute(
            select(orgs.c.org_id, orgs.c.name, template_current.c.version)
            .outerjoin(template_current, template_current.c.org_id == orgs.c.org_id)
            .where(orgs.c.parent_org_id.is_(None), orgs.c.status == "active")
            .order_by(orgs.c.created_at, orgs.c.org_id)
        ).all()
        for org_id, org_name, version in roots:
            if version is None:
                continue
            # Chỉ người có trong Template hiện hành (hồ sơ thành viên của version này): bỏ principal cũ còn sót khi
            # people file đổi (vd gateway Telegram đã thành legacy).
            people = conn.execute(
                select(principals.c.principal_id, principals.c.display_name)
                .join(member_profiles, (member_profiles.c.org_id == principals.c.org_id)
                      & (member_profiles.c.principal_id == principals.c.principal_id)
                      & (member_profiles.c.template_version == version))
                .where(principals.c.org_id == org_id, principals.c.kind == "user", principals.c.status == "active")
                .order_by(principals.c.created_at, principals.c.principal_id)
            ).all()
            if not people:
                continue
            template = load_template(conn, org_id, version)
            titles = {role.role_id: role.title for role in template.roles}
            roles: dict[str, list[str]] = {}
            for principal_id, role_id in conn.execute(
                    select(role_memberships.c.principal_id, role_memberships.c.role_id)
                    .where(role_memberships.c.org_id == org_id, role_memberships.c.template_version == version)
                    .order_by(role_memberships.c.role_id)):
                roles.setdefault(principal_id, []).append(titles.get(role_id, role_id))
            out.append({"org_id": org_id, "org_name": org_name or org_id, "template_name": template.name,
                        "people": [{"principal_id": row.principal_id, "display_name": row.display_name or row.principal_id,
                                    "roles": roles.get(row.principal_id, [])} for row in people]})
    return out


class AuthServices:
    def __init__(self, services: PlatformServices, *, client: GoogleSigninClient | None = None,
                 device: Device | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._client = client
        self._device = device or Device()

    @property
    def client(self) -> GoogleSigninClient:
        return self._client or default_client()

    @staticmethod
    def _settings() -> GoogleSigninSettings:
        settings = google_signin_settings()
        if settings is None:
            raise GoogleSigninDisabled()
        return settings

    # --- Luồng đăng nhập ---

    def start(self, next_path: str | None) -> SigninStart:
        """Quá `CAI_SIGNIN_START_PER_10_MIN` lần trong cửa sổ 10 phút của IP rút gọn → `RateLimited("rate_limited")`
        (Spec 112 §7); lần bị chặn không ghi state, không đếm."""
        settings = self._settings()
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = utcnow()
        with self.engine.begin() as conn:
            SIGNIN_START_WINDOW.consume(conn, self._device.ip_hint or "unknown", now, limit=signin_start_limit(),
                                        code="rate_limited")
            conn.execute(delete(google_signin_states).where(google_signin_states.c.expires_at < now))
            conn.execute(insert(google_signin_states).values(
                state_hash=sha256_hex(state), nonce_hash=sha256_hex(nonce), next_path=safe_next(next_path),
                expires_at=now + timedelta(seconds=SIGNIN_STATE_TTL_SECONDS)))
        return SigninStart(authorization_url=authorization_url(settings, state=state, nonce=nonce), state=state)

    def callback(self, *, state: str | None, code: str | None, error: str | None,
                 state_cookie: str | None) -> SigninResult:
        settings = self._settings()
        if not state or len(state) > 256 or not state_cookie or not hmac.compare_digest(state, state_cookie):
            return SigninResult(login_redirect(ERROR_FAILED))
        with self.engine.begin() as conn:
            row = conn.execute(
                update(google_signin_states)
                .where(google_signin_states.c.state_hash == sha256_hex(state),
                       google_signin_states.c.consumed_at.is_(None), google_signin_states.c.expires_at > func.now())
                .values(consumed_at=func.now())
                .returning(google_signin_states.c.nonce_hash, google_signin_states.c.next_path)
            ).one_or_none()
        if row is None:
            return SigninResult(login_redirect(ERROR_FAILED))
        if error:
            return SigninResult(login_redirect(ERROR_CANCELLED if error == "access_denied" else ERROR_FAILED))
        if not code or len(code) > 2048:
            return SigninResult(login_redirect(ERROR_FAILED))
        try:
            id_token = self.client.exchange_code(settings, code=code, state=state)
            profile = self.client.verify_id_token(id_token, client_id=settings.client_id, nonce_hash=row.nonce_hash)
        except SigninError as failure:
            with system_scope("auth: audit đăng nhập bị từ chối trước khi biết org"):
                self._denied(UNKNOWN_ORG_ID, "google", failure.code)
            return SigninResult(login_redirect(ERROR_NOT_LINKED if failure.code == "email_unverified"
                                               else ERROR_FAILED))
        with system_scope("auth: tìm người theo tài khoản Google trước khi biết org"):
            principal = self._match(profile.sub, profile.email)
        invite = row.next_path == INVITE_PATH
        if isinstance(principal, str):
            if principal == "google_account_not_linked" and (invite or signup_daily_limit() > 0):
                # Spec 114: đang nhận lời mời → quay lại trang `/invite` (kể cả khi tự đăng ký tắt); trang đó gửi
                # token lời mời cùng cookie này để vào tổ chức đã mời.
                # Spec 098 §1: chưa thuộc org nào → form tạo tổ chức; chưa tạo phiên, chưa mời kết nối Calendar.
                ticket = issue_signup_ticket(settings.session_secret, sub=profile.sub, email=profile.email,
                                             name=profile.name, now=utcnow().timestamp())
                return SigninResult(INVITE_PATH if invite else SIGNUP_PATH, signup_ticket=ticket)
            return SigninResult(login_redirect(ERROR_NOT_LINKED))
        org_id, principal_id = principal
        # Spec 110: danh tính đã xác minh → phần còn lại của request (phiên, mời kết nối Calendar) trong tenant của nó.
        bind_request_org(org_id)
        token = self.new_session(org_id, principal_id)
        if invite:
            # Spec 114: tài khoản đã thuộc một tổ chức không nhận được lời mời (email Google là duy nhất); vẫn đăng nhập
            # vào tổ chức của mình, trang `/invite` báo và cho chọn tài khoản khác.
            return SigninResult(redirect=f"{INVITE_PATH}?{urlencode({'account': 'member'})}", session_token=token)
        # Sửa 06/10/2026: mời kết nối Calendar bằng cùng tài khoản vừa đăng nhập; không đủ điều kiện → về `next`.
        chained = ConnectorServices(self.services).chain_link_after_signin(
            principal_id, expected_email=profile.email.lower(),
            return_path=f"{CALENDAR_RETURN_PATH}?{urlencode({'next': row.next_path})}")
        return SigninResult(redirect=chained or row.next_path, session_token=token)

    def _match(self, sub: str, email: str) -> tuple[str, str] | str:
        """(org, principal) của tài khoản Google: theo `sub`, rồi theo email chưa gắn `sub` (lưu `sub`). Không khớp →
        mã lý do đã audit (`google_account_not_linked` = không có email nào liên kết, Spec 098 §1)."""
        with self.engine.begin() as conn:
            identity = by_sub(conn, sub)
            if identity is None:
                identity = by_email(conn, email)
                if identity is None:
                    return self._denied(UNKNOWN_ORG_ID, mask_email(email), "google_account_not_linked", conn=conn)
                if identity.sub is not None:
                    # Email này đã gắn một tài khoản Google khác (sub khác): không chiếm chỗ.
                    return self._denied(identity.org_id, mask_email(email), "google_sub_mismatch", conn=conn)
                if not store_sub(conn, identity, sub):
                    return self._denied(identity.org_id, mask_email(email), "google_identity_changed", conn=conn)
            active = conn.execute(select(principals.c.principal_id).where(
                principals.c.org_id == identity.org_id, principals.c.principal_id == identity.principal_id,
                principals.c.kind == "user", principals.c.status == "active")).scalar_one_or_none()
            if active is None:
                return self._denied(identity.org_id, mask_email(email), "principal_disabled", conn=conn)
        return identity.org_id, identity.principal_id

    def new_session(self, org_id: str, principal_id: str) -> str:
        secret = session_secret()
        assert secret is not None  # đã kiểm ở `google_signin_settings`
        token = secrets.token_urlsafe(32)
        session_id = f"ses_{uuid.uuid4().hex}"
        now = utcnow()
        with self.engine.begin() as conn:
            # Dọn phiên đã hết hạn của chính người này (không giữ token, chỉ hash).
            conn.execute(delete(user_sessions).where(user_sessions.c.org_id == org_id,
                                                     user_sessions.c.principal_id == principal_id,
                                                     user_sessions.c.expires_at < now))
            conn.execute(insert(user_sessions).values(
                session_id=session_id, token_hash=session_token_hash(secret, token), org_id=org_id,
                principal_id=principal_id, auth_method="google",
                expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS), last_seen_at=now,
                user_agent=self._device.user_agent, ip_hint=self._device.ip_hint))
            append_audit(conn, org_id=org_id, actor_id=principal_id, event="auth.signed_in", resource_type="session",
                         resource_id=session_id, decision="allow", reason_code="google")
        return token

    def _denied(self, org_id: str, resource_id: str, reason: str, *, conn=None) -> str:
        values = dict(org_id=org_id, actor_id="anonymous", event="auth.signin_denied", resource_type="google_account",
                      resource_id=resource_id, decision="deny", reason_code=reason)
        if conn is not None:
            append_audit(conn, **values)
            return reason
        with self.engine.begin() as own:
            append_audit(own, **values)
        return reason

    # --- Danh tính hiện tại + đăng xuất ---

    def me(self, caller: str, *, auth_method: str) -> dict[str, Any]:
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.IDENTITY_READ, ResourceType.IDENTITY, context.initiator_user_id)
        with self.engine.connect() as conn:
            name = conn.execute(select(principals.c.display_name).where(
                principals.c.org_id == context.org_id,
                principals.c.principal_id == context.initiator_user_id)).scalar_one()
            # Tài khoản Google chỉ ghi ở org gốc của người đó (Spec 087 §7).
            identity = identities_of(conn, root_org(conn, context.org_id),
                                     [context.initiator_user_id]).get(context.initiator_user_id)
        return {"principal_id": context.initiator_user_id, "org_id": context.org_id, "display_name": name,
                "auth_method": auth_method, "google_email": identity.email if identity is not None else None}

    def memberships(self, caller: str) -> dict[str, Any]:
        """Các org người dùng là thành viên active (org gốc và space, Spec 087 §7) cho bộ chuyển org của web; org gốc
        trước. Chỉ liệt kê org người đó giữ role (`working_orgs`): người chỉ làm việc trong space không thấy org gốc, và
        phần tử đầu là org mặc định của request không có header. `current` = org của request này (header `X-CAI-Org`).

        Org trong header không còn hợp lệ (người đã rời space) không làm route này lỗi: web cần danh sách để quay về
        org gốc. Quyền đọc kiểm ở org gốc; `current` chỉ đúng với org header khi người còn là thành viên."""
        requested = requested_org()
        token = set_requested_org(None)
        try:
            context = self.services.viewer(caller)
        finally:
            reset_requested_org(token)
        self.services.authorize(context, Action.IDENTITY_READ, ResourceType.IDENTITY, context.initiator_user_id)
        # Một người có thể thuộc nhiều org gốc (Spec 087 §7): danh sách org của chính người đó, đi qua mọi tenant.
        with system_scope("auth: org mà người đã xác minh là thành viên (mọi tenant)"), self.engine.connect() as conn:
            rows = working_orgs(user_memberships(conn, context.initiator_user_id))
        return {"items": [{"org_id": row.org_id, "name": row.name or row.org_id, "parent_org_id": row.parent_org_id,
                           "current": row.org_id == (requested or context.org_id)} for row in rows]}

    def logout(self, token: str | None) -> bool:
        """Thu hồi phiên của cookie (nếu còn hiệu lực); True = có phiên bị thu hồi."""
        if not token:
            return False
        with system_scope("auth: tra phiên đăng nhập theo cookie trước khi biết org"):
            resolved = resolve_session(self.engine, token)
        if resolved is None:
            return False
        bind_request_org(resolved.org_id)
        context = self.services.viewer(resolved.principal_id, resolved.org_id)
        digest = content_digest({"operation": "auth.logout", "session_id": resolved.session_id,
                                 "requester": resolved.principal_id})
        self.services.authorize(context, Action.IDENTITY_LINK, ResourceType.IDENTITY, resolved.principal_id,
                                payload_digest=digest)
        with self.engine.begin() as conn:
            conn.execute(update(user_sessions).where(user_sessions.c.session_id == resolved.session_id,
                                                     user_sessions.c.revoked_at.is_(None))
                         .values(revoked_at=func.now()))
            append_audit(conn, org_id=resolved.org_id, actor_id=resolved.principal_id, event="auth.signed_out",
                         resource_type="session", resource_id=resolved.session_id, decision="allow",
                         payload_digest=digest)
        return True
